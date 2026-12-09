
"""
Aplicación Web (Flask) de Gestión de Actividades.
Versión segura y funcional: usa el mismo backend (database.py, html_utils.py, export_service.py)
que la versión LAN (app_web.py), pero con framework Flask, autenticación por contraseña,
protección CSRF, rate limiting y bitácora de auditoría.

Despliegue: gunicorn app:app (ver render.yaml / Procfile)
"""
from flask import Flask, request, redirect, url_for, session, render_template_string, send_file
from werkzeug.middleware.proxy_fix import ProxyFix
import os
import io
import json
import html
import re
import secrets
import tempfile
import unicodedata
from datetime import datetime
from functools import wraps

from config import logger
from actividades_pendientes_service import (
    generar_excel_pendientes,
    leer_archivo_pendientes,
    guardar_registros_pendientes,
)
from database import (
    cargar_usuarios, guardar_usuarios,
    cargar_actividades, cargar_actividades_globales, guardar_actividades,
    cargar_ubicaciones, guardar_ubicaciones,
    cargar_tipos_solicitud, guardar_tipos_solicitud,
    cargar_medios_solicitud, guardar_medios_solicitud,
    cargar_registros, guardar_registro, actualizar_registro, eliminar_registro,
    importar_desde_excel,
    obtener_configuracion_usuario, guardar_configuracion_usuario,
    verificar_credenciales, establecer_contrasena, usuario_tiene_contrasena,
    usuario_debe_cambiar_contrasena, marcar_debe_cambiar_contrasena,
    registrar_auditoria, obtener_bitacora, limpiar_bitacora,
    validar_politica_contrasena as db_validar_politica_contrasena,
    registrar_sesion, sesion_es_valida, revocar_sesiones, revocar_token_sesion,
    listar_sesiones, purgar_sesiones_antiguas,
    ticket_crear, ticket_obtener_por_radicado, ticket_obtener_por_id,
    ticket_listar, ticket_contar_estados, ticket_conteo_pendientes,
    ticket_tomar, ticket_resolver
)
from ticket_notifications import (
    notificar_ticket_nuevo, notificar_ticket_resuelto
)
from ticket_templates import (
    DEPENDENCIAS_OFICIALES, TIPOS_SOLICITUD_MESA_AYUDA, PRIORIDADES_MESA_AYUDA,
    render_portal_tickets, render_gestion_tickets, TICKETS_PAGE
)
from web_security import (
    generar_csrf_token, csrf_protect, login_bloqueado,
    registrar_intento_fallido, registrar_intento_exitoso,
    sanitizar, configurar_cookies, seguridad_headers
)
from activity_service import agregar_actividad_personal, eliminar_actividad_personal
from admin_bootstrap import aplicar_password_admin_inicial
from excel_import_service import reemplazar_registros_desde_excel
from user_data_service import sincronizar_datos_usuarios
from backup_service import crear_respaldo_completo
from respaldo_service import (
    aplicar_respaldo, construir_respaldo, token_configurado, token_valido
)
from export_service import (
    exportar_registros_filtrados, obtener_estadisticas_exportacion,
    generar_informe_template, preparar_dataframe_exportable
)
from html_utils import (
    generar_opciones_actividades, generar_opciones_ubicaciones,
    generar_opciones_tipos_solicitud, generar_opciones_medios_solicitud,
    generar_opciones_usuarios, generar_gestion_usuarios,
    generar_gestion_actividades_globales, generar_gestion_actividades_personales,
    generar_gestion_ubicaciones, generar_gestion_tipos_solicitud,
    generar_gestion_medios_solicitud, generar_tabla_registros_recientes,
    generar_tabla_actividades_completa, generar_opciones_con_seleccion,
    generar_gestion_actividades_personales_por_usuario,
    generar_gestion_contrasena, generar_gestion_auditoria
)
from templates import (
    LOGIN_TEMPLATE, MAIN_TEMPLATE, GESTION_TEMPLATE, LISTADO_TEMPLATE,
    EXPORTAR_TEMPLATE, ESTADISTICAS_TEMPLATE, FORMULARIO_REGISTRO,
    EDIT_REGISTRO_TEMPLATE, ACCESO_GRANTED_TEMPLATE, CAMBIAR_CONTRASENA_TEMPLATE,
    SHELL_SESIONES_TEMPLATE
)

app = Flask(__name__)
_secret_key = os.environ.get("FLASK_SECRET_KEY")
if not _secret_key and os.environ.get("DATABASE_URL"):
    raise RuntimeError("FLASK_SECRET_KEY es obligatoria cuando DATABASE_URL está configurada")
app.config['SECRET_KEY'] = _secret_key or secrets.token_hex(32)
configurar_cookies(app)
app.config['MAX_CONTENT_LENGTH'] = 16 * 1024 * 1024
if os.environ.get("TRUST_PROXY", "true" if os.environ.get("DATABASE_URL") else "false").lower() in ("1", "true", "yes", "on"):
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)


def _ip_cliente():
    return (request.headers.get('X-Forwarded-For', request.remote_addr or '')
            .split(',')[0].strip())


def _json_para_html(valor):
    """Serializa JSON para insertarlo dentro de un bloque <script>."""
    return (
        json.dumps(valor, ensure_ascii=False)
        .replace("&", r"\u0026")
        .replace("<", r"\u003c")
        .replace(">", r"\u003e")
    )


def _inyectar_csrf(html_page):
    """Inyecta el token CSRF real en cada formulario de la página renderizada.
    Reemplaza marcadores __CSRF_TOKEN__ y agrega el campo a formularios sin token."""
    token = generar_csrf_token()
    html_page = html_page.replace('__CSRF_TOKEN__', token)
    # Añadir token a formularios POST que aún no lo tienen
    def _add(m):
        form_tag = m.group(0)
        if 'csrf_token' in form_tag:
            return form_tag
        hidden = f'<input type="hidden" name="csrf_token" value="{token}">'
        return form_tag.rstrip('>') + f'>{hidden}'
    html_page = re.sub(r'<form[^>]*method=["\']POST["\'][^>]*>', _add, html_page, flags=re.IGNORECASE)
    html_page = re.sub(r'<form[^>]*method=["\']post["\'][^>]*>', _add, html_page, flags=re.IGNORECASE)

    # Badge de tickets pendientes en el menú (paridad con PHP).
    badge_sidebar = ''
    badge_nav = ''
    if '__BADGE_TICKETS__' in html_page or '__BADGE_TICKETS_NAV__' in html_page:
        try:
            pendientes = ticket_conteo_pendientes()
        except Exception:
            pendientes = 0
        if pendientes > 0:
            badge_sidebar = (
                ' <span class="badge bg-danger rounded-pill float-end">'
                + str(int(pendientes))
                + '</span>'
            )
            badge_nav = (
                ' <span class="badge bg-danger rounded-pill ms-1">'
                + str(int(pendientes))
                + '</span>'
            )
    html_page = html_page.replace('__BADGE_TICKETS_NAV__', badge_nav)
    html_page = html_page.replace('__BADGE_TICKETS__', badge_sidebar)
    return html_page


@app.before_request
def _validar_sesion():
    """Comprueba en el servidor que la sesión siga vigente.

    La cookie de sesión de Flask está firmada, pero no se puede revocar: sin
    esta comprobación, cambiar la contraseña o eliminar un usuario no cortaría
    las sesiones ya abiertas. Aquí se compara el token de la sesión con la tabla
    `sesiones`, cuya revisión se rota en cada revocación.
    """
    usuario = session.get('usuario')
    if not usuario:
        return None
    token = session.get('sesion_token')
    if not token or not sesion_es_valida(token, usuario):
        # Sesión cerrada desde el servidor: limpiarla y echar al usuario.
        session.clear()
        registrar_auditoria(
            usuario, "SESION_REVOCADA", "Sesión invalidada desde el servidor", _ip_cliente()
        )
        return redirect(url_for('index', aviso='Su sesión se cerró. Ingrese de nuevo.'))
    return None


@app.after_request
def _after(resp):
    return seguridad_headers(resp)


# =============================================================================
# DECORADORES
# =============================================================================

def login_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if 'usuario' not in session:
            return redirect(url_for('index', error='Debe iniciar sesión'))
        return f(*args, **kwargs)
    return wrapper


def admin_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if session.get('usuario') != 'admin':
            return redirect(url_for('gestion', error='Acceso denegado'))
        return f(*args, **kwargs)
    return wrapper


def cambio_requerido(f):
    """Bloquea las rutas hasta que el usuario cambie su contraseña (primer acceso)."""
    @wraps(f)
    def wrapper(*args, **kwargs):
        if session.get('debe_cambiar'):
            return redirect(url_for('cambiar_contrasena_pagina'))
        return f(*args, **kwargs)
    return wrapper


# =============================================================================
# AUTENTICACIÓN
# =============================================================================

@app.route('/', methods=['GET'])
@cambio_requerido
def index():
    usuario_actual = session.get('usuario')

    if not usuario_actual:
        error_login = ""
        if request.args.get('error'):
            error_login = ('<div class="alert alert-danger">'
                           + html.escape(str(request.args.get('error')))
                           + '</div>')
        page = LOGIN_TEMPLATE.format(error_login=error_login)
        return _inyectar_csrf(page)

    alertas = ""
    if request.args.get('success'):
        alertas = '<div class="alert alert-success alert-dismissible fade show">✅ Registro guardado<button type="button" class="btn-close" data-bs-dismiss="alert"></button></div>'
    elif request.args.get('deleted'):
        alertas = '<div class="alert alert-info alert-dismissible fade show">🗑️ Registro eliminado<button type="button" class="btn-close" data-bs-dismiss="alert"></button></div>'
    elif request.args.get('error'):
        alertas = ('<div class="alert alert-danger alert-dismissible fade show">❌ '
                   + html.escape(str(request.args.get('error')))
                   + '<button type="button" class="btn-close" data-bs-dismiss="alert"></button></div>')

    df = cargar_registros(None if usuario_actual == 'admin' else usuario_actual)
    tabla_html = generar_tabla_registros_recientes(df, usuario_actual)

    # Sección de registro para usuarios no admin (admin sólo gestiona)
    seccion_registro = ""
    if usuario_actual != 'admin':
        seccion_registro = FORMULARIO_REGISTRO.format(
            opciones_actividades=generar_opciones_actividades(usuario_actual),
            opciones_ubicaciones=generar_opciones_ubicaciones(),
            opciones_tipos=generar_opciones_tipos_solicitud(),
            opciones_medios=generar_opciones_medios_solicitud(),
            fecha_hoy=datetime.now().strftime('%Y-%m-%d')
        )

    importar_html = _html_importacion(usuario_actual)

    page = MAIN_TEMPLATE.format(
        usuario_actual=usuario_actual,
        seccion_registro=seccion_registro,
        alertas=alertas,
        tabla_registros=tabla_html,
        importar_html=importar_html
    )
    return _inyectar_csrf(page)


def _alertas_listado():
    """Construye los mensajes de resultado de las rutas de listado."""
    success = request.args.get('success', '')
    if success.startswith('importados_'):
        try:
            total = max(0, int(success.split('_', 1)[1]))
        except (TypeError, ValueError):
            total = 0
        mensaje = (
            f'Importación completada: {total} registro(s) nuevo(s) '
            'agregados a PostgreSQL.'
        )
    elif success.startswith('reemplazados_'):
        try:
            total = max(0, int(success.split('_', 1)[1]))
        except (TypeError, ValueError):
            total = 0
        mensaje = (
            f'Reemplazo completado: la tabla quedó con {total} registro(s). '
            'Se creó un respaldo antes de reemplazar.'
        )
    elif success:
        mensaje = 'Registro actualizado correctamente'
    else:
        mensaje = ''

    if mensaje:
        return (
            '<div class="alert alert-success alert-dismissible fade show">✅ '
            + html.escape(mensaje)
            + '<button type="button" class="btn-close" data-bs-dismiss="alert"></button>'
            '</div>'
        )
    if request.args.get('error'):
        return (
            '<div class="alert alert-danger alert-dismissible fade show">❌ '
            + html.escape(str(request.args['error']))
            + '<button type="button" class="btn-close" data-bs-dismiss="alert"></button>'
            '</div>'
        )
    return ""


def _opciones_con_valor_actual(items, valor_actual):
    """Genera opciones y conserva el valor aunque ya no esté en el catálogo."""
    opciones = list(items or [])
    if valor_actual and valor_actual not in opciones:
        opciones.append(valor_actual)
    return generar_opciones_con_seleccion(opciones, valor_actual)


def _fecha_valida(valor):
    """Normaliza una fecha de formulario a YYYY-MM-DD."""
    valor = sanitizar(valor or "", 10)
    if not valor:
        return ""
    try:
        return datetime.strptime(valor, "%Y-%m-%d").strftime("%Y-%m-%d")
    except ValueError:
        return ""


def _hora_actual():
    """Hora actual HH:MM:SS, para acompañar a la fecha en el campo FECHA."""
    return datetime.now().strftime("%H:%M:%S")


# Columnas en las que busca el buscador del historial. Incluye la descripcion y
# las observaciones, que es donde de verdad esta escrito el detalle de la
# actividad (la tabla solo muestra el tipo).
_COLUMNAS_BUSQUEDA = (
    "USUARIO",
    "TIPO DE ACTIVIDAD",
    "FECHA",
    "DEPENDENCIA",
    "SOLICITANTE",
    "TIPO DE SOLICITUD",
    "MEDIO DE SOLICITUD",
    "DESCRIPCIÓN",
    "CUMPLIDO",
    "FECHA ATENCIÓN",
    "OBSERVACIONES",
)


def _normalizar_busqueda(texto):
    """Minúsculas y sin tildes, para que 'revision' encuentre 'revisión'."""
    sin_tildes = unicodedata.normalize("NFKD", str(texto or ""))
    sin_tildes = "".join(c for c in sin_tildes if not unicodedata.combining(c))
    return sin_tildes.casefold().strip()


def _filtrar_registros_por_texto(df, texto):
    """Filtra las filas que contienen TODAS las palabras buscadas.

    La búsqueda es insensible a mayúsculas y tildes y recorre todas las
    columnas de texto, incluida la descripción y las observaciones. Con varias
    palabras no hace falta que estén juntas: cada una puede aparecer en
    cualquier columna.
    """
    terminos = _normalizar_busqueda(texto).split()
    if not terminos or df.empty:
        return df

    columnas = [c for c in _COLUMNAS_BUSQUEDA if c in df.columns]
    if not columnas:
        return df

    contenido = (
        df[columnas].astype(str).agg(" ".join, axis=1).map(_normalizar_busqueda)
    )
    mascara = contenido.str.contains(terminos[0], regex=False)
    for termino in terminos[1:]:
        mascara &= contenido.str.contains(termino, regex=False)
    return df[mascara]


def _html_importacion(usuario_actual):
    """Muestra el formulario de carga de Excel únicamente al administrador."""
    if usuario_actual != "admin":
        return ""
    return """
    <div class="card mb-4 border-warning">
        <div class="card-header bg-warning text-dark">
            <h5 class="mb-0"><i class="fas fa-file-import"></i> Importar registros desde Excel</h5>
        </div>
        <div class="card-body">
            <form method="POST" action="/importar_excel" enctype="multipart/form-data">
                <input type="hidden" name="csrf_token" value="__CSRF_TOKEN__">
                <div class="row g-3 align-items-end">
                    <div class="col-md-8">
                        <label class="form-label">Archivo .xlsx</label>
                        <input type="file" name="archivo" class="form-control" accept=".xlsx" required>
                        <div class="form-text">
                            Solo se agregan registros que no existan. No se eliminan datos actuales.
                        </div>
                    </div>
                    <div class="col-md-4">
                        <button type="submit" class="btn btn-warning w-100">
                            <i class="fas fa-upload"></i> Importar a PostgreSQL
                        </button>
                    </div>
                </div>
            </form>
        </div>
    </div>

    <div class="card mb-4 border-danger">
        <div class="card-header bg-danger text-white">
            <h5 class="mb-0"><i class="fas fa-database"></i> Reemplazar todos los registros</h5>
        </div>
        <div class="card-body">
            <p class="small text-danger">
                Esta opción crea un respaldo y luego deja la tabla exactamente con
                los registros del archivo. Úsela solo con el Excel de migración validado.
            </p>
            <form method="POST" action="/reemplazar_registros" enctype="multipart/form-data">
                <input type="hidden" name="csrf_token" value="__CSRF_TOKEN__">
                <input type="hidden" name="confirmacion" value="REEMPLAZAR_DATOS">
                <div class="row g-3 align-items-end">
                    <div class="col-md-8">
                        <label class="form-label">Archivo .xlsx de migración</label>
                        <input type="file" name="archivo" class="form-control" accept=".xlsx" required>
                    </div>
                    <div class="col-md-4">
                        <button type="submit" class="btn btn-danger w-100"
                                onclick="return confirm('Se respaldarán los datos actuales y se reemplazarán por los del archivo. ¿Continuar?')">
                            <i class="fas fa-exchange-alt"></i> Respaldar y reemplazar
                        </button>
                    </div>
                </div>
            </form>
        </div>
    </div>

    <div class="card mb-4 border-info">
        <div class="card-header bg-info text-white">
            <h5 class="mb-0"><i class="fas fa-users-cog"></i> Sincronizar usuarios y configuraciones</h5>
        </div>
        <div class="card-body">
            <p class="small mb-3">
                Carga usuarios, actividades personales y datos de contrato desde
                <code>usuarios.json</code>. Puedes seleccionar un JSON migrado más completo.
                Las contraseñas existentes no se modifican.
            </p>
            <form method="POST" action="/sincronizar_usuarios" enctype="multipart/form-data">
                <input type="hidden" name="csrf_token" value="__CSRF_TOKEN__">
                <input type="file" name="archivo" class="form-control mb-2" accept=".json">
                <button type="submit" class="btn btn-info">
                    <i class="fas fa-sync-alt"></i> Sincronizar datos de usuarios
                </button>
            </form>
        </div>
    </div>

    <div class="card mb-4 border-success">
        <div class="card-header bg-success text-white">
            <h5 class="mb-0"><i class="fas fa-download"></i> Descargar respaldo completo</h5>
        </div>
        <div class="card-body">
            <p class="small mb-3">
                Genera un ZIP con registros, usuarios, actividades personales,
                configuraciones y listas globales. No incluye contraseñas.
            </p>
            <form method="POST" action="/descargar_respaldo">
                <input type="hidden" name="csrf_token" value="__CSRF_TOKEN__">
                <button type="submit" class="btn btn-success">
                    <i class="fas fa-file-archive"></i> Descargar respaldo ZIP
                </button>
            </form>
        </div>
    </div>
    """


def _es_error_de_base_datos(error):
    """Distingue un fallo de conexión de un error de la aplicación."""
    modulo = type(error).__module__ or ""
    nombre = type(error).__name__ or ""
    if modulo.startswith("psycopg2"):
        return True
    if modulo.startswith("sqlite3") and "Error" in nombre:
        return True
    return False


_PAGINA_SERVICIO_CAIDO = """
<!DOCTYPE html>
<html lang="es">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Servicio no disponible - Sistema de Actividades</title>
    <link href="https://cdn.jsdelivr.net/npm/bootstrap@5.1.3/dist/css/bootstrap.min.css" rel="stylesheet">
    <style>
        body { background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
               min-height: 100vh; display: flex; align-items: center; justify-content: center; }
        .aviso { width: 100%; max-width: 520px; margin: 20px; background: white;
                 padding: 30px; border-radius: 15px; box-shadow: 0 10px 25px rgba(0,0,0,0.1); }
    </style>
</head>
<body>
    <div class="container">
        <div class="aviso">
            <h4 class="text-center mb-3">⚠️ Servicio temporalmente no disponible</h4>
            <p class="text-center mb-4">
                No se pudo comunicar con la base de datos de la aplicación.
                <strong>Sus datos no se han perdido ni modificado.</strong>
            </p>
            <p class="text-center text-muted small mb-0">
                Espere unos minutos y vuelva a intentar. Si el problema continúa,
                avise al administrador de sistemas.
            </p>
        </div>
    </div>
</body>
</html>
"""


@app.errorhandler(Exception)
def _manejar_error_inesperado(error):
    """Ante un fallo de base de datos se muestra un aviso, no un error 500.

    Sin esto, una caída de la base aparecía como un error técnico sin
    explicación, que es lo que hizo tan difícil entender la caída de octubre.
    """
    from werkzeug.exceptions import HTTPException

    if isinstance(error, HTTPException):
        return error
    if _es_error_de_base_datos(error):
        logger.error("Fallo de base de datos atendiendo una petición: %s", error)
        return _PAGINA_SERVICIO_CAIDO, 503
    logger.exception("Error no controlado")
    return "Error interno del servidor", 500


@app.route('/salud', methods=['GET'])
def salud():
    """Estado del servicio y de la base de datos, sin información sensible.

    Sirve para confirmar en un vistazo si la aplicación está viva y si la
    base de datos responde. Devuelve 503 cuando la base no está disponible.
    """
    estado = {
        "servicio": "ok",
        "base_datos": "ok",
        "registros": 0,
        # En Render permite confirmar qué commit está desplegado.
        "version": (os.environ.get("RENDER_GIT_COMMIT") or "local")[:7],
        # Solo indica si las variables existen, nunca su valor.
        "telegram": (
            "configurado"
            if (os.environ.get("TELEGRAM_TOKEN") or "").strip()
            and (os.environ.get("TELEGRAM_CHAT_ID") or "").strip()
            else "no configurado"
        ),
        "respaldo": (
            "configurado"
            if (os.environ.get("RESPALDO_TOKEN") or "").strip()
            else "no configurado"
        ),
    }
    codigo = 200
    try:
        from database import get_db_connection, get_cursor
        conn = get_db_connection()
        try:
            cursor = get_cursor(conn)
            cursor.execute("SELECT COUNT(*) AS total FROM registros")
            fila = cursor.fetchone()
            estado["registros"] = int(fila["total"]) if fila else 0
        finally:
            conn.close()
    except Exception as exc:
        logger.error("Comprobación de salud fallida: %s", exc)
        estado["servicio"] = "degradado"
        estado["base_datos"] = "no disponible"
        codigo = 503
    respuesta = json.dumps(estado, ensure_ascii=False)
    return respuesta, codigo, {"Content-Type": "application/json; charset=utf-8"}


# ---------------------------------------------------------------------------
# Respaldo entre Neon y la copia en MySQL del hosting 260mb.net.
# ---------------------------------------------------------------------------

def _respuesta_json(datos, codigo=200):
    return (
        json.dumps(datos, ensure_ascii=False),
        codigo,
        {
            "Content-Type": "application/json; charset=utf-8",
            "Cache-Control": "no-store",
        },
    )


def _token_de_respaldo():
    """El token viaja en una cabecera; tambien se acepta en la URL.

    La URL se usa solo para probar desde el navegador. El script de 260mb.net
    siempre lo envia en la cabecera X-Respaldo-Token.
    """
    return (
        request.headers.get("X-Respaldo-Token")
        or request.args.get("token")
        or ""
    )


@app.route('/respaldo/exportar', methods=['GET'])
def respaldo_exportar():
    """Entrega una copia de las tablas para la version PHP de 260mb.net."""
    if not token_configurado():
        return _respuesta_json({
            "error": "El respaldo no esta configurado en Render. "
                     "Falta la variable RESPALDO_TOKEN."
        }, 503)
    if not token_valido(_token_de_respaldo()):
        return _respuesta_json({"error": "Token de respaldo incorrecto."}, 403)
    try:
        datos = construir_respaldo()
    except Exception:
        logger.exception("No se pudo generar el respaldo para 260mb.net")
        return _respuesta_json({
            "error": "No se pudo leer la base de datos de Render."
        }, 500)
    return _respuesta_json(datos, 200)


@app.route('/respaldo/importar', methods=['POST'])
def respaldo_importar():
    """Recibe los cambios hechos en 260mb.net y los aplica a Neon.

    Solo se usa despues de una caida, cuando se trabajo en la copia. Exige
    ``confirmar: true`` en el cuerpo para que no se dispare por accidente.
    """
    if not token_configurado():
        return _respuesta_json({
            "error": "El respaldo no esta configurado en Render. "
                     "Falta la variable RESPALDO_TOKEN."
        }, 503)
    if not token_valido(_token_de_respaldo()):
        return _respuesta_json({"error": "Token de respaldo incorrecto."}, 403)

    datos = request.get_json(silent=True)
    if not isinstance(datos, dict):
        return _respuesta_json({"error": "El cuerpo debe ser un JSON valido."}, 400)
    if datos.get("confirmar") is not True:
        return _respuesta_json({
            "error": "Falta la confirmacion. Envie 'confirmar': true solo "
                     "despues de una caida real."
        }, 400)

    try:
        resumen = aplicar_respaldo(datos)
    except ValueError as error:
        return _respuesta_json({"error": str(error)}, 400)
    except Exception:
        logger.exception("No se pudo aplicar el respaldo a Neon")
        return _respuesta_json({
            "error": "No se pudo aplicar el respaldo. Neon quedo sin cambios."
        }, 500)
    return _respuesta_json({"ok": True, "resumen": resumen}, 200)



@app.route('/listado', methods=['GET'])
@login_required
@cambio_requerido
def listado():
    """Muestra el historial completo de actividades del usuario.

    Admite una búsqueda de texto (``q``) y los filtros por fecha y estado. El
    usuario busca solo dentro de sus propias actividades; el administrador
    busca en las de todos.
    """
    usuario_actual = session.get('usuario')
    busqueda = sanitizar(request.args.get('q', ''), 100)
    fecha_inicio = _fecha_valida(request.args.get('fecha_inicio', ''))
    fecha_fin = _fecha_valida(request.args.get('fecha_fin', ''))
    estado = request.args.get('estado', 'Todos').strip()
    if estado not in ('Todos', 'Sí', 'No'):
        estado = 'Todos'

    df = cargar_registros(None if usuario_actual == 'admin' else usuario_actual)
    df = _filtrar_registros_por_texto(df, busqueda)

    if not df.empty:
        columna_fecha = None
        if 'FECHA ATENCIÓN' in df.columns:
            columna_fecha = df['FECHA ATENCIÓN']
        elif 'FECHA' in df.columns:
            columna_fecha = df['FECHA']

        if columna_fecha is not None:
            fechas = columna_fecha.fillna('').astype(str).str.slice(0, 10)
            if fecha_inicio:
                df = df[fechas >= fecha_inicio]
                fechas = fechas.loc[df.index]
            if fecha_fin:
                df = df[fechas <= fecha_fin]

        if estado != 'Todos' and 'CUMPLIDO' in df.columns:
            df = df[df['CUMPLIDO'].fillna('').astype(str) == estado]

    aviso_busqueda = ""
    if busqueda:
        cantidad = len(df)
        coincidencias = (
            "1 actividad coincide" if cantidad == 1
            else f"{cantidad} actividades coinciden"
        )
        aviso_busqueda = (
            '<div class="alert alert-info border-0 rounded-4">'
            '<i class="fas fa-search me-2"></i>'
            f'{coincidencias} con «{html.escape(busqueda)}».'
            '</div>'
        )

    tabla_html = generar_tabla_actividades_completa(df, usuario_actual)
    page = LISTADO_TEMPLATE.format(
        usuario_actual=usuario_actual,
        titulo_listado=(
            "Todas las Actividades" if usuario_actual == 'admin'
            else "Todas mis Actividades"
        ),
        alertas=_alertas_listado(),
        tabla_registros=tabla_html,
        aviso_busqueda=aviso_busqueda,
        val_busqueda=html.escape(busqueda, quote=True),
        val_fecha_inicio=fecha_inicio,
        val_fecha_fin=fecha_fin,
        sel_todos='selected' if estado == 'Todos' else '',
        sel_si='selected' if estado == 'Sí' else '',
        sel_no='selected' if estado == 'No' else '',
        importar_html=_html_importacion(usuario_actual),
    )
    return _inyectar_csrf(page)


@app.route('/editar_registro', methods=['GET'])
@login_required
@cambio_requerido
def editar_registro():
    """Muestra el formulario de edición de un registro."""
    usuario_actual = session.get('usuario')
    id_registro = request.args.get('id_registro', '').strip()
    if not id_registro.isdigit():
        return redirect(url_for('listado', error='Identificador de registro inválido'))

    df = cargar_registros(None if usuario_actual == 'admin' else usuario_actual)
    if df.empty or 'ID' not in df.columns:
        return redirect(url_for('listado', error='Registro no encontrado'))

    identificadores = df['ID'].fillna('').astype(str).str.replace(
        r'\.0$', '', regex=True
    )
    coincidencias = df[identificadores == id_registro]
    if coincidencias.empty:
        return redirect(url_for('listado', error='Registro no encontrado'))

    registro = coincidencias.iloc[0]
    actividad = str(registro.get('TIPO DE ACTIVIDAD', '') or '')
    ubicacion = str(registro.get('DEPENDENCIA', '') or '')
    tipo_solicitud = str(registro.get('TIPO DE SOLICITUD', '') or '')
    medio_solicitud = str(registro.get('MEDIO DE SOLICITUD', '') or '')
    fecha_atencion = str(registro.get('FECHA ATENCIÓN', '') or '')[:10]
    cumplido = str(registro.get('CUMPLIDO', '') or '')

    page = EDIT_REGISTRO_TEMPLATE.format(
        usuario_actual=usuario_actual,
        id_reg=id_registro,
        opciones_actividades=_opciones_con_valor_actual(
            cargar_actividades(usuario_actual), actividad
        ),
        opciones_ubicaciones=_opciones_con_valor_actual(
            cargar_ubicaciones(), ubicacion
        ),
        opciones_tipos=_opciones_con_valor_actual(
            cargar_tipos_solicitud(), tipo_solicitud
        ),
        opciones_medios=_opciones_con_valor_actual(
            cargar_medios_solicitud(), medio_solicitud
        ),
        val_solicitante=html.escape(
            str(registro.get('SOLICITANTE', '') or '')
        ),
        sel_cumplido_si='selected' if cumplido == 'Sí' else '',
        sel_cumplido_no='selected' if cumplido == 'No' else '',
        val_fecha_atencion=fecha_atencion,
        val_observaciones=html.escape(
            str(registro.get('OBSERVACIONES', '') or '')
        ),
    )
    return _inyectar_csrf(page)


@app.route('/actualizar_registro_accion', methods=['POST'])
@login_required
@cambio_requerido
@csrf_protect
def actualizar_registro_accion():
    """Guarda los cambios enviados desde la edición de un registro."""
    usuario_actual = session.get('usuario')
    ip = _ip_cliente()
    id_registro = request.form.get('id_registro', '').strip()
    if not id_registro.isdigit():
        return redirect(url_for('listado', error='Identificador de registro inválido'))

    cumplido = sanitizar(request.form.get('cumplido', 'No'), 20)
    if cumplido not in ('Sí', 'No'):
        return redirect(url_for('listado', error='Estado de cumplimiento inválido'))

    fecha_atencion = _fecha_valida(request.form.get('fecha_atencion', ''))

    datos = {
        'TIPO DE ACTIVIDAD': sanitizar(request.form.get('actividad'), 2000),
        'DEPENDENCIA': sanitizar(request.form.get('ubicacion'), 120),
        'SOLICITANTE': sanitizar(request.form.get('solicitante'), 120),
        'TIPO DE SOLICITUD': sanitizar(request.form.get('tipo_solicitud'), 120),
        'MEDIO DE SOLICITUD': sanitizar(request.form.get('medio_solicitud'), 120),
        'CUMPLIDO': cumplido,
        'FECHA ATENCIÓN': fecha_atencion,
        'OBSERVACIONES': sanitizar(request.form.get('observaciones'), 1000),
    }

    # La fecha de atención manda: se escribe también en FECHA para que ambos
    # campos coincidan y los filtros por fecha sean coherentes.
    if fecha_atencion:
        datos['FECHA'] = f"{fecha_atencion} {_hora_actual()}"

    if actualizar_registro(int(id_registro), datos, usuario_actual):
        registrar_auditoria(
            usuario_actual,
            "ACTUALIZAR_REGISTRO",
            f"Registro ID {id_registro}",
            ip,
        )
        return redirect(url_for('listado', success=1))

    return redirect(url_for('listado', error='No se pudo actualizar el registro'))


@app.route('/importar_excel', methods=['POST'])
@login_required
@admin_required
@csrf_protect
def importar_excel():
    """Importa un archivo Excel enviado por el administrador."""
    archivo = request.files.get('archivo')
    if not archivo or not archivo.filename:
        return redirect(url_for('listado', error='Seleccione un archivo Excel'))

    nombre = archivo.filename.lower()
    if not nombre.endswith('.xlsx'):
        return redirect(url_for('listado', error='El archivo debe tener extensión .xlsx'))

    ruta_temporal = None
    try:
        descriptor, ruta_temporal = tempfile.mkstemp(suffix='.xlsx')
        os.close(descriptor)
        archivo.save(ruta_temporal)

        if os.path.getsize(ruta_temporal) == 0:
            return redirect(url_for('listado', error='El archivo Excel está vacío'))

        insertados = importar_desde_excel(ruta_temporal)
        registrar_auditoria(
            session.get('usuario'),
            "IMPORTAR_EXCEL",
            f"Registros agregados: {insertados}",
            _ip_cliente(),
        )
        return redirect(url_for('listado', success=f'importados_{insertados}'))
    except Exception:
        logger.exception("Error importando archivo Excel")
        return redirect(url_for('listado', error='No se pudo importar el archivo Excel'))
    finally:
        if ruta_temporal and os.path.exists(ruta_temporal):
            try:
                os.remove(ruta_temporal)
            except Exception:
                pass


@app.route('/reemplazar_registros', methods=['POST'])
@login_required
@admin_required
@csrf_protect
def reemplazar_registros():
    """Reemplaza la tabla de registros con un Excel, creando un respaldo."""
    if request.form.get('confirmacion') != 'REEMPLAZAR_DATOS':
        return redirect(url_for('listado', error='Debe confirmar el reemplazo de datos'))

    archivo = request.files.get('archivo')
    if not archivo or not archivo.filename:
        return redirect(url_for('listado', error='Seleccione un archivo Excel'))
    if not archivo.filename.lower().endswith('.xlsx'):
        return redirect(url_for('listado', error='El archivo debe tener extensión .xlsx'))

    ruta_temporal = None
    try:
        descriptor, ruta_temporal = tempfile.mkstemp(suffix='.xlsx')
        os.close(descriptor)
        archivo.save(ruta_temporal)
        resultado = reemplazar_registros_desde_excel(ruta_temporal)
        registrar_auditoria(
            session.get('usuario'),
            "REEMPLAZAR_REGISTROS",
            (
                f"Total reemplazado: {resultado['total']}; "
                f"respaldo: {resultado['respaldo']}"
            ),
            _ip_cliente(),
        )
        return redirect(
            url_for('listado', success=f"reemplazados_{resultado['total']}")
        )
    except ValueError as exc:
        logger.warning("Archivo de reemplazo inválido: %s", exc)
        return redirect(url_for('listado', error=str(exc)))
    except Exception:
        logger.exception("Error reemplazando registros desde Excel")
        return redirect(url_for('listado', error='No se pudo reemplazar los registros'))
    finally:
        if ruta_temporal and os.path.exists(ruta_temporal):
            try:
                os.remove(ruta_temporal)
            except Exception:
                pass


@app.route('/sincronizar_usuarios', methods=['POST'])
@login_required
@admin_required
@csrf_protect
def sincronizar_usuarios():
    """Sincroniza usuarios y configuraciones desde usuarios.json."""
    ruta_temporal = None
    try:
        archivo = request.files.get('archivo')
        if archivo and archivo.filename:
            if not archivo.filename.lower().endswith('.json'):
                return redirect(url_for('gestion', error='El archivo debe ser un JSON .json'))
            descriptor, ruta_temporal = tempfile.mkstemp(suffix='.json')
            os.close(descriptor)
            archivo.save(ruta_temporal)

        resultado = sincronizar_datos_usuarios(ruta_temporal)
        resumen = resultado["resumen"]
        registrar_auditoria(
            session.get('usuario'),
            "SINCRONIZAR_USUARIOS",
            (
                f"Usuarios nuevos: {resumen['usuarios_nuevos']}; "
                f"actividades agregadas: {resumen['actividades']}; "
                f"actividades duplicadas eliminadas: {resumen['actividades_eliminadas']}; "
                f"configuraciones: {resumen['configuraciones']}; "
                f"listas: {resumen['listas']}"
            ),
            _ip_cliente(),
        )
        return redirect(url_for('gestion', msg='Usuarios y configuraciones sincronizados'))
    except FileNotFoundError:
        logger.exception("No se encontró usuarios.json")
        return redirect(url_for('gestion', error='No se encontró usuarios.json en el servidor'))
    except (ValueError, json.JSONDecodeError) as exc:
        logger.warning("JSON de usuarios inválido: %s", exc)
        return redirect(url_for('gestion', error='El archivo JSON de usuarios no es válido'))
    except Exception:
        logger.exception("Error sincronizando datos de usuarios")
        return redirect(url_for('gestion', error='No se pudieron sincronizar los usuarios'))
    finally:
        if ruta_temporal and os.path.exists(ruta_temporal):
            try:
                os.remove(ruta_temporal)
            except Exception:
                pass


@app.route('/descargar_respaldo', methods=['POST'])
@login_required
@admin_required
@csrf_protect
@cambio_requerido
def descargar_respaldo():
    """Descarga un ZIP con los datos operativos de la aplicación."""
    try:
        archivo, nombre, resumen = crear_respaldo_completo()
        registrar_auditoria(
            session.get('usuario'),
            "DESCARGAR_RESPALDO",
            (
                f"Archivo: {nombre}; registros: {resumen['registros']}; "
                f"usuarios: {resumen['usuarios']}"
            ),
            _ip_cliente(),
        )
        return send_file(
            archivo,
            as_attachment=True,
            download_name=nombre,
            mimetype="application/zip",
        )
    except Exception:
        logger.exception("Error generando respaldo completo")
        return redirect(url_for('gestion', error='No se pudo generar el respaldo'))


# =============================================================================
# ACTIVIDADES PENDIENTES (Excel por usuario)
# =============================================================================

@app.route('/descargar_actividades_pendientes', methods=['GET'])
@login_required
@cambio_requerido
def descargar_actividades_pendientes():
    """Descarga el Excel con las actividades que al usuario le faltan.

    El archivo se arma para el usuario de la sesion. Cada fila trae la actividad
    ya escrita; la persona solo completa los datos de la labor.
    """
    usuario = session.get('usuario')
    try:
        contenido = generar_excel_pendientes(usuario)
    except Exception:
        logger.exception("Error generando actividades pendientes")
        return redirect(url_for('index', error='No se pudo generar la plantilla'))

    if contenido is None:
        return redirect(url_for('index', error='No se pudo generar la plantilla'))

    nombre = f"actividades_pendientes_{usuario}_{datetime.now().strftime('%Y%m%d')}.xlsx"
    return send_file(
        io.BytesIO(contenido),
        as_attachment=True,
        download_name=nombre,
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


@app.route('/importar_mis_actividades', methods=['POST'])
@login_required
@cambio_requerido
@csrf_protect
def importar_mis_actividades():
    """Sube el Excel de actividades pendientes que lleno el usuario.

    Los registros se atribuyen siempre al usuario de la sesion: la columna
    USUARIO del archivo se ignora a proposito, para que nadie registre labor
    ajena.
    """
    usuario = session.get('usuario')
    ip = _ip_cliente()

    if usuario == 'admin':
        return redirect(url_for('index', error='El administrador no registra actividades'))

    archivo = request.files.get('archivo')
    if not archivo or not archivo.filename:
        return redirect(url_for('index', error='Seleccione el archivo de actividades'))

    if not archivo.filename.lower().endswith('.xlsx'):
        return redirect(url_for('index', error='El archivo debe ser .xlsx'))

    ruta_temporal = None
    try:
        descriptor, ruta_temporal = tempfile.mkstemp(suffix='.xlsx')
        os.close(descriptor)
        archivo.save(ruta_temporal)

        if os.path.getsize(ruta_temporal) == 0:
            return redirect(url_for('index', error='El archivo está vacío'))

        lectura = leer_archivo_pendientes(ruta_temporal, usuario)
        if lectura.problemas and not lectura.validas:
            return redirect(url_for('index', error=(
                'No se encontró ningún registro válido. '
                + lectura.resumen_texto()
            )))

        resultado = guardar_registros_pendientes(usuario, lectura.validas)
        registrar_auditoria(
            usuario,
            "IMPORTAR_ACTIVIDADES_PROPIAS",
            f"Guardados: {resultado['guardados']}; descartados: {len(lectura.descartadas)}",
            ip,
        )

        if resultado['errores']:
            return redirect(url_for('index', error=(
                f"Se guardaron {resultado['guardados']} de {len(lectura.validas)}. "
                + "; ".join(resultado['errores'][:3])
            )))

        if lectura.descartadas:
            return redirect(url_for('index', msg=(
                f"Se guardaron {resultado['guardados']} actividades. "
                f"{len(lectura.descartadas)} fila(s) se descartaron: "
                + "; ".join(lectura.problemas[:3])
            )))

        if resultado['guardados'] == 0:
            return redirect(url_for('index', msg='No había registros nuevos en el archivo'))

        return redirect(url_for('index', success=f'subidas_{resultado["guardados"]}'))

    except ValueError as exc:
        return redirect(url_for('index', error=str(exc)))
    except Exception:
        logger.exception("Error importando actividades propias")
        return redirect(url_for('index', error='No se pudo leer el archivo de actividades'))
    finally:
        if ruta_temporal and os.path.exists(ruta_temporal):
            try:
                os.remove(ruta_temporal)
            except Exception:
                pass


@app.route('/agregar_registro', methods=['POST'])
@login_required
@csrf_protect
def agregar_registro():
    usuario_actual = session.get('usuario')
    ip = _ip_cliente()
    if usuario_actual == 'admin':
        return redirect(url_for('index', error='El administrador no crea registros de actividad'))

    ahora = datetime.now()
    fecha_ingresada = _fecha_valida(request.form.get('fecha_atencion'))
    if not fecha_ingresada:
        fecha_ingresada = ahora.strftime('%Y-%m-%d')
    fecha_con_hora = f"{fecha_ingresada} {_hora_actual()}"

    registro = {
        'USUARIO': usuario_actual,
        'FECHA': fecha_con_hora,
        'TIPO DE ACTIVIDAD': sanitizar(request.form.get('actividad'), 2000),
        'DEPENDENCIA': sanitizar(request.form.get('ubicacion'), 120),
        'SOLICITANTE': sanitizar(request.form.get('solicitante'), 120),
        'TIPO DE SOLICITUD': sanitizar(request.form.get('tipo_solicitud'), 120),
        'MEDIO DE SOLICITUD': sanitizar(request.form.get('medio_solicitud'), 120),
        'CUMPLIDO': sanitizar(request.form.get('cumplido'), 20) or 'Sí',
        'FECHA ATENCIÓN': fecha_ingresada,
        'DESCRIPCIÓN': sanitizar(request.form.get('descripcion'), 2000),
        'OBSERVACIONES': sanitizar(request.form.get('observaciones'), 1000)
    }

    if guardar_registro(registro):
        return redirect(url_for('index', success=1))
    return redirect(url_for('index', error='Error al guardar'))


@app.route('/login', methods=['POST'])
@csrf_protect
def login():
    ip = _ip_cliente()
    if login_bloqueado(ip):
        registrar_auditoria("?", "LOGIN_BLOQUEADO", "Múltiples intentos fallidos", ip)
        return redirect(url_for('index', error='Demasiados intentos. Espere unos minutos.'))

    usuario = sanitizar(request.form.get('usuario'), 50)
    contrasena = request.form.get('clave', request.form.get('contrasena', ''))

    if not usuario:
        return redirect(url_for('index', error='Ingrese su usuario'))

    ok, info = verificar_credenciales(usuario, contrasena)
    if not ok:
        # Si la base de datos está caída no es un error del usuario:
        # no se cuenta como intento fallido (evita bloquear su IP) y el
        # mensaje debe señalar el problema real del servicio.
        if info == 'error_bd':
            logger.error("Login no verificable: base de datos no disponible (%s)", ip)
            return redirect(
                url_for(
                    'index',
                    error='El servicio está temporalmente fuera de servicio '
                          '(problema de base de datos). Intente en unos minutos.',
                )
            )
        registrar_intento_fallido(ip)
        registrar_auditoria(usuario, "LOGIN_FALLIDO", f"Motivo: {info}", ip)
        if info == 'usuario_inexistente':
            msg = 'Usuario no encontrado'
        elif info == 'sin_contrasena':
            msg = 'Su cuenta aún no tiene contraseña. Solicítela al administrador.'
        else:
            msg = 'Contraseña incorrecta'
        return redirect(url_for('index', error=msg))

    # Regenerar sesión para evitar fijación de sesión
    session.clear()
    session['usuario'] = usuario
    session.permanent = True
    # Token de sesión en el servidor: permite revocarla si cambia la contraseña,
    # si se elimina el usuario o si el administrador fuerza el cierre.
    token_sesion = secrets.token_urlsafe(32)
    session['sesion_token'] = token_sesion
    registrar_sesion(token_sesion, usuario, ip)
    generar_csrf_token()
    registrar_intento_exitoso(ip)
    registrar_auditoria(usuario, "LOGIN", "Inicio de sesión", ip)

    # Forzar cambio de contraseña si está marcado
    if info.get('debe_cambiar'):
        session['debe_cambiar'] = True
        return redirect(url_for('cambiar_contrasena_pagina', aviso=1))
    return redirect(url_for('index'))


@app.route('/logout')
def logout():
    ip = _ip_cliente()
    user = session.get('usuario')
    token = session.get('sesion_token')
    if user:
        registrar_auditoria(user, "LOGOUT", "Cierre de sesión", ip)
    if token:
        # Borra solo este token: las demás sesiones del usuario siguen vivas.
        revocar_token_sesion(token)
    session.clear()
    return redirect(url_for('index'))


# =============================================================================
# SEGURIDAD DE CUENTA
# =============================================================================

@app.route('/cambiar_contrasena', methods=['GET', 'POST'])
@login_required
@csrf_protect
def cambiar_contrasena():
    usuario = session.get('usuario')
    ip = _ip_cliente()

    # GET: mostrar la página de cambio (usada también en el primer acceso forzado)
    if request.method == 'GET':
        forzado = bool(request.args.get('aviso') or session.get('debe_cambiar'))
        tiene = usuario_tiene_contrasena(usuario)
        titulo = "Cambiar Contraseña" if tiene else "Configurar Contraseña"
        campo_actual = ""
        if tiene and not session.get('debe_cambiar'):
            campo_actual = """
            <div class="mb-3">
                <label class="form-label">Contraseña actual</label>
                <input type="password" name="contrasena_actual" class="form-control" required autocomplete="current-password">
            </div>
            """
        aviso = ""
        if session.get('debe_cambiar') or request.args.get('aviso'):
            aviso = ('<div class="alert alert-warning">⚠️ Por seguridad, debe cambiar su contraseña '
                     'antes de continuar utilizando la plataforma.</div>')
        elif request.args.get('error'):
            aviso = ('<div class="alert alert-danger">❌ ' + html.escape(str(request.args.get('error'))) + '</div>')
        elif request.args.get('msg'):
            aviso = ('<div class="alert alert-success">✅ ' + html.escape(str(request.args.get('msg'))) + '</div>')

        page = CAMBIAR_CONTRASENA_TEMPLATE.format(
            titulo=titulo,
            usuario_actual=usuario,
            aviso=aviso,
            campo_actual=campo_actual,
            boton=titulo,
            enlace_salir=url_for('logout')
        )
        return _inyectar_csrf(page)

    # POST: procesar el cambio
    forzado = bool(session.get('debe_cambiar'))

    nueva = request.form.get('nueva_contrasena', '')
    confirmar = request.form.get('confirmar_contrasena', '')

    # En cambio forzado la contraseña actual ya fue validada en el login.
    if usuario_tiene_contrasena(usuario) and not forzado:
        actual = request.form.get('contrasena_actual', '')
        if not verificar_credenciales(usuario, actual)[0]:
            registrar_auditoria(usuario, "CAMBIO_CLAVE_RECHAZADO", "Contraseña actual incorrecta", ip)
            return redirect(url_for('cambiar_contrasena_pagina', error='La contraseña actual es incorrecta'))

    if nueva != confirmar:
        return redirect(url_for('cambiar_contrasena_pagina', error='Las contraseñas no coinciden'))

    ok_politica, msg_politica = db_validar_politica_contrasena(nueva, usuario=usuario)
    if not ok_politica:
        return redirect(url_for('cambiar_contrasena_pagina', error=msg_politica))

    ok, msg = establecer_contrasena(usuario, nueva, limpiar_debe_cambiar=True)
    accion = "CONTRASENA_INICIAL" if not usuario_tiene_contrasena(usuario) else "CAMBIO_CONTRASENA"
    registrar_auditoria(usuario, accion, msg, ip)

    if ok:
        # Cerrar el resto de sesiones del usuario (la de este navegador se
        # conserva renombrando su token) para que un dispositivo extraído no
        # siga operando con la clave anterior.
        token_actual = session.get('sesion_token')
        revocar_sesiones(usuario)
        nuevo_token = secrets.token_urlsafe(32)
        registrar_sesion(nuevo_token, usuario, ip)
        session['sesion_token'] = nuevo_token
        registrar_auditoria(
            usuario, "SESIONES_REVOCADAS", "Cierre de otras sesiones tras cambiar la contraseña", ip
        )

    # Limpiar flag de cambio forzado en la sesión
    session.pop('debe_cambiar', None)

    if not ok:
        return redirect(url_for('cambiar_contrasena_pagina', error=msg))
    if forzado:
        return redirect(url_for('cambiar_contrasena_pagina', msg='✅ Contraseña actualizada. Ya puede continuar. Bienvenido.'))
    return redirect(url_for('gestion', msg='Contraseña actualizada correctamente'))


@app.route('/cambiar_contrasena_pagina')
@login_required
def cambiar_contrasena_pagina():
    if request.args.get('aviso'):
        session['debe_cambiar'] = True
    args = {}
    if request.args.get('error'):
        args['error'] = request.args.get('error')
    if request.args.get('msg'):
        args['msg'] = request.args.get('msg')
    return redirect(url_for('cambiar_contrasena', **args))


# =============================================================================
# GESTIÓN
# =============================================================================

@app.route('/gestion')
@login_required
@cambio_requerido
def gestion():
    usuario_actual = session.get('usuario')
    es_admin = usuario_actual == 'admin'

    alertas = ""
    if request.args.get('msg'):
        alertas = ('<div class="alert alert-success alert-dismissible fade show">✅ '
                   + html.escape(str(request.args.get('msg')))
                   + '<button type="button" class="btn-close" data-bs-dismiss="alert"></button></div>')
    elif request.args.get('error'):
        alertas = ('<div class="alert alert-danger alert-dismissible fade show">❌ '
                   + html.escape(str(request.args.get('error')))
                   + '<button type="button" class="btn-close" data-bs-dismiss="alert"></button></div>')

    gestion_actividades = generar_gestion_actividades_globales() if es_admin else ""
    gestion_usuarios = generar_gestion_usuarios(usuario_actual) if es_admin else ""
    gestion_ubicaciones = generar_gestion_ubicaciones() if es_admin else ""
    gestion_tipos = generar_gestion_tipos_solicitud() if es_admin else ""
    gestion_medios = generar_gestion_medios_solicitud() if es_admin else ""
    if es_admin:
        gestion_personal = generar_gestion_actividades_personales_por_usuario()
    else:
        gestion_personal = generar_gestion_actividades_personales(usuario_actual)

    extra = generar_gestion_contrasena(usuario_actual)
    if es_admin:
        extra += generar_gestion_auditoria()

    contrato_vals = {}
    try:
        cfg = obtener_configuracion_usuario(usuario_actual)
        datos_contrato = cfg.get('datos_contrato', {}) if cfg else {}
        contrato_vals = {
            clave: html.escape(str(datos_contrato.get(clave, '') or ''))
            for clave in ('nro', 'objeto', 'nombre', 'cedula', 'supervisor')
        }
    except Exception:
        contrato_vals = {}

    page = GESTION_TEMPLATE.format(
        usuario_actual=usuario_actual,
        gestion_actividades=f"{gestion_actividades}{gestion_ubicaciones}{gestion_tipos}{gestion_medios}",
        gestion_usuarios=gestion_usuarios,
        gestion_personal=gestion_personal,
        alertas=alertas,
        datos_nro=contrato_vals.get('nro', ''),
        datos_objeto=contrato_vals.get('objeto', ''),
        datos_nombre=contrato_vals.get('nombre', ''),
        datos_cedula=contrato_vals.get('cedula', ''),
        datos_supervisor=contrato_vals.get('supervisor', '')
    )
    page = page.replace('<!-- EXTRA_GESTION -->', extra)
    return _inyectar_csrf(page)


@app.route('/auditoria')
@login_required
@admin_required
def auditoria():
    usuario_actual = session.get('usuario')
    eventos = obtener_bitacora(500)

    iconos = {
        'LOGIN': '🟢', 'LOGIN_FALLIDO': '🔴', 'LOGIN_BLOQUEADO': '⛔',
        'LOGOUT': '⚪', 'CAMBIO_CONTRASENA': '🔑', 'CONTRASENA_INICIAL': '🔑',
        'CAMBIO_CLAVE_RECHAZADO': '🔒', 'ELIMINAR_REGISTRO': '🗑️',
        'CREAR_USUARIO': '➕', 'ELIMINAR_USUARIO': '➖',
        'CREAR_UBICACION': '📍', 'ELIMINAR_UBICACION': '❌',
        'CONFIG_CONTRATO': '📄', 'LIMPIAR_BITACORA': '🧹',
    }

    filas = ""
    for ev in eventos:
        filas += (
            f"<tr><td class='small text-muted'>{html.escape(str(ev.get('fecha','')))}</td>"
            f"<td>{iconos.get(ev['accion'], '·')} <b>{html.escape(str(ev.get('usuario','')))}</b></td>"
            f"<td>{html.escape(str(ev.get('accion','')))}</td>"
            f"<td class='small'>{html.escape(str(ev.get('detalle','')))}</td>"
            f"<td class='small text-muted'>{html.escape(str(ev.get('ip','')))}</td></tr>"
        )
    if not filas:
        filas = "<tr><td colspan='5' class='text-center text-muted'>No hay eventos registrados</td></tr>"

    alertas = ""
    if request.args.get('msg'):
        alertas = ('<div class="alert alert-success alert-dismissible fade show">✅ '
                   + html.escape(str(request.args.get('msg')))
                   + '<button type="button" class="btn-close" data-bs-dismiss="alert"></button></div>')

    page = ACCESO_GRANTED_TEMPLATE.format(
        alertas=alertas,
        usuario_actual=usuario_actual,
        tabla_auditoria=filas
    )
    return _inyectar_csrf(page)


@app.route('/sesiones', methods=['GET'])
@login_required
@admin_required
@cambio_requerido
def sesiones_activas():
    """Panel de sesiones activas: permite cerrar accesos en cualquier momento."""
    filas_ses = listar_sesiones(limite=200)
    token_actual = session.get('sesion_token')

    if filas_ses:
        partes = []
        for s in filas_ses:
            propio = s['token'] == token_actual
            quien = html.escape(str(s.get('usuario') or ''))
            marca = ' <span class="badge bg-info text-dark">esta sesión</span>' if propio else ''
            celda_ip = html.escape(str(s.get('ip') or ''))
            celda_creado = html.escape(str(s.get('creado') or ''))
            celda_visto = html.escape(str(s.get('visto') or ''))
            token_esc = html.escape(str(s.get('token') or ''), quote=True)
            partes.append(
                '<tr>'
                f'<td>{quien}{marca}</td>'
                f'<td>{celda_ip}</td>'
                f'<td>{celda_creado}</td>'
                f'<td>{celda_visto}</td>'
                '<td class="text-end">'
                '<form action="/revocar_sesion" method="POST" style="display:inline;">'
                f'<input type="hidden" name="token" value="{token_esc}">'
                '<button class="btn btn-sm btn-outline-danger border-0" type="submit">Cerrar</button>'
                '</form></td></tr>'
            )
        tabla = ''.join(partes)
    else:
        tabla = "<tr><td colspan='5' class='text-center text-muted'>No hay sesiones activas</td></tr>"

    alertas = ""
    if request.args.get('msg'):
        alertas = ('<div class="alert alert-success alert-dismissible fade show">✅ '
                   + html.escape(str(request.args.get('msg')))
                   + '<button type="button" class="btn-close" data-bs-dismiss="alert"></button></div>')
    if request.args.get('error'):
        alertas = ('<div class="alert alert-danger alert-dismissible fade show">❌ '
                   + html.escape(str(request.args.get('error')))
                   + '<button type="button" class="btn-close" data-bs-dismiss="alert"></button></div>')

    cuerpo = f'''
    <div class="container py-4">
      {alertas}
      <div class="d-flex justify-content-between align-items-center mb-3">
        <h5 class="mb-0"><i class="fas fa-user-clock"></i> Sesiones activas</h5>
        <form action="/revocar_todas_sesiones" method="POST" onsubmit="return confirm('¿Cerrar TODAS las sesiones de todos los usuarios? Todos deberán volver a entrar.')">
          <button class="btn btn-outline-danger btn-sm" type="submit">
            <i class="fas fa-door-open"></i> Cerrar todas las sesiones
          </button>
        </form>
      </div>
      <p class="text-muted small">
        Cerrar una sesión termina el acceso de esa persona de inmediato, sin esperar
        a que expire la cookie. Si un usuario pierde su dispositivo, ciérrale la sesión aquí.
      </p>
      <div class="table-responsive">
        <table class="table table-sm align-middle">
          <thead class="table-light">
            <tr><th>Usuario</th><th>IP</th><th>Inicio</th><th>Última actividad</th><th></th></tr>
          </thead>
          <tbody>{tabla}</tbody>
        </table>
      </div>
      <a href="/gestion" class="btn btn-outline-secondary btn-sm mt-3">
        <i class="fas fa-arrow-left"></i> Volver
      </a>
    </div>
    '''

    # Sustitución por marcadores: la plantilla lleva CSS con llaves, que
    # str.format() interpretaría como campos.
    page = SHELL_SESIONES_TEMPLATE.replace('{contenido}', cuerpo)
    return _inyectar_csrf(page)


@app.route('/revocar_sesion', methods=['POST'])
@login_required
@admin_required
@csrf_protect
def revocar_sesion_route():
    ip = _ip_cliente()
    objetivo = request.form.get('token', '')
    if not objetivo:
        return redirect(url_for('sesiones_activas', error='Sesión no indicada'))
    sesiones = {s['token']: s for s in listar_sesiones(limite=500)}
    datos = sesiones.get(objetivo)
    revocar_token_sesion(objetivo)
    if datos:
        registrar_auditoria(
            session.get('usuario'), "REVOCAR_SESION",
            f"Sesión cerrada de {datos.get('usuario')} ({datos.get('ip')})", ip
        )
    return redirect(url_for('sesiones_activas', msg='Sesión cerrada'))


@app.route('/revocar_todas_sesiones', methods=['POST'])
@login_required
@admin_required
@csrf_protect
def revocar_todas_sesiones_route():
    ip = _ip_cliente()
    propio = session.get('usuario')
    revocar_sesiones()  # Sin usuario: expulsa a todos
    registrar_auditoria(propio, "REVOCAR_TODAS_SESIONES", "Cierre global de sesiones", ip)
    # El cierre global incluye la sesión de quien lo ordena: se emite un token
    # nuevo para que no se quede fuera a sí mismo.
    nuevo = secrets.token_urlsafe(32)
    registrar_sesion(nuevo, propio, ip)
    session['sesion_token'] = nuevo
    return redirect(url_for('sesiones_activas', msg='Todas las sesiones fueron cerradas'))


@app.route('/limpiar_auditoria', methods=['POST'])
@login_required
@admin_required
@csrf_protect
def limpiar_auditoria_route():
    ip = _ip_cliente()
    if limpiar_bitacora():
        registrar_auditoria(session.get('usuario'), "LIMPIAR_BITACORA", "Bitácora limpiada", ip)
        return redirect(url_for('auditoria', msg='Bitácora limpiada'))
    return redirect(url_for('auditoria', msg='No se pudo limpiar'))


# =============================================================================
# ACCIONES ADMINISTRATIVAS (listas y usuarios)
# =============================================================================

@app.route('/agregar_usuario', methods=['POST'])
@login_required
@admin_required
@csrf_protect
def agregar_usuario():
    ip = _ip_cliente()
    nuevo = sanitizar(request.form.get('nuevo_usuario'), 50)
    if nuevo and re.fullmatch(r'[A-Za-z0-9 ._@\-]{1,50}', nuevo):
        data = cargar_usuarios()
        usuarios = data.get("usuarios", [])
        if nuevo not in usuarios and nuevo.lower() != 'admin':
            usuarios.append(nuevo)
            data["usuarios"] = usuarios
            if guardar_usuarios(data):
                registrar_auditoria(session.get('usuario'), "CREAR_USUARIO", f"Nuevo usuario: {nuevo}", ip)
                return redirect(url_for('gestion', msg='Usuario agregado'))
    return redirect(url_for('gestion', error='Error al agregar usuario'))


@app.route('/eliminar_usuario', methods=['POST'])
@login_required
@admin_required
@csrf_protect
def eliminar_usuario():
    ip = _ip_cliente()
    usuario = sanitizar(request.form.get('usuario'), 50)
    if usuario and usuario != 'admin':
        data = cargar_usuarios()
        if usuario in data.get("usuarios", []):
            data["usuarios"].remove(usuario)
            if guardar_usuarios(data):
                # Sin esto, la cookie de sesión del usuario eliminado seguiría
                # valiendo hasta 12 horas aunque ya no exista en la base.
                revocar_sesiones(usuario)
                registrar_auditoria(session.get('usuario'), "ELIMINAR_USUARIO", f"Usuario eliminado: {usuario}", ip)
                registrar_auditoria(session.get('usuario'), "SESIONES_REVOCADAS", f"Sesiones cerradas de {usuario}", ip)
                return redirect(url_for('gestion', msg='Usuario eliminado'))
    return redirect(url_for('gestion', error='Error al eliminar usuario'))


@app.route('/asignar_contrasena', methods=['POST'])
@login_required
@admin_required
@csrf_protect
def asignar_contrasena():
    ip = _ip_cliente()
    target = sanitizar(request.form.get('usuario'), 50)
    nueva = request.form.get('nueva_contrasena', '')
    forzar = request.form.get('forzar_cambio') == '1'

    data = cargar_usuarios()
    if target not in data.get("usuarios", []):
        return redirect(url_for('gestion', error='Usuario no encontrado'))

    ok_politica, msg_politica = db_validar_politica_contrasena(nueva, usuario=target)
    if not ok_politica:
        return redirect(url_for('gestion', error=msg_politica))

    ok, msg = establecer_contrasena(target, nueva, limpiar_debe_cambiar=not forzar)
    if not ok:
        return redirect(url_for('gestion', error=msg))

    if forzar:
        marcar_debe_cambiar_contrasena(target, True)
        detalle = f"Contraseña asignada a {target} (requiere cambio)"
    else:
        detalle = f"Contraseña asignada a {target}"

    registrar_auditoria(session.get('usuario'), "ASIGNAR_CONTRASENA", detalle, ip)

    if target != session.get('usuario'):
        # Si el admin redefine la clave de otro usuario, ese usuario debe
        # volver a entrar con la nueva contraseña.
        revocar_sesiones(target)
        registrar_auditoria(
            session.get('usuario'), "SESIONES_REVOCADAS", f"Sesiones cerradas de {target}", ip
        )
    return redirect(url_for('gestion', msg=f'Contraseña actualizada para {target}'))


@app.route('/guardar_datos_contrato', methods=['POST'])
@login_required
@csrf_protect
def guardar_datos_contrato():
    ip = _ip_cliente()
    usuario = session.get('usuario')
    datos = {
        'nro': sanitizar(request.form.get('nro'), 100),
        'objeto': sanitizar(request.form.get('objeto'), 500),
        'nombre': sanitizar(request.form.get('nombre'), 150),
        'cedula': sanitizar(request.form.get('cedula'), 50),
        'supervisor': sanitizar(request.form.get('supervisor'), 150)
    }
    try:
        guardar_configuracion_usuario(usuario, {'datos_contrato': datos})
        registrar_auditoria(usuario, "CONFIG_CONTRATO", "Datos de contrato actualizados", ip)
        return redirect(url_for('gestion', msg='Datos de contrato guardados'))
    except Exception:
        return redirect(url_for('gestion', error='Error al guardar'))


# Rutas de listas globales
@app.route('/agregar_actividad_global', methods=['POST'])
@login_required
@admin_required
@csrf_protect
def agregar_actividad_global():
    ip = _ip_cliente()
    item = sanitizar(request.form.get('nuevo_item'), 2000)
    if item:
        act = cargar_actividades_globales()
        if item not in act:
            act.append(item)
            guardar_actividades(act)
            registrar_auditoria(session.get('usuario'), "CREAR_ACTIVIDAD_GLOBAL", f"Actividad: {item}", ip)
    return redirect(url_for('gestion', msg='Actividad agregada'))


@app.route('/eliminar_actividad_global', methods=['POST'])
@login_required
@admin_required
@csrf_protect
def eliminar_actividad_global():
    ip = _ip_cliente()
    item = sanitizar(request.form.get('actividad'), 2000)
    if item:
        act = cargar_actividades_globales()
        if item in act:
            act.remove(item)
            guardar_actividades(act)
            registrar_auditoria(session.get('usuario'), "ELIMINAR_ACTIVIDAD_GLOBAL", f"Actividad: {item}", ip)
    return redirect(url_for('gestion', msg='Actividad eliminada'))


@app.route('/agregar_ubicacion', methods=['POST'])
@login_required
@admin_required
@csrf_protect
def agregar_ubicacion():
    ip = _ip_cliente()
    item = sanitizar(request.form.get('nuevo_item'), 120)
    if item:
        lista = cargar_ubicaciones()
        if item not in lista:
            lista.append(item)
            guardar_ubicaciones(lista)
            registrar_auditoria(session.get('usuario'), "CREAR_UBICACION", f"Ubicación: {item}", ip)
    return redirect(url_for('gestion', msg='Ubicación agregada'))


@app.route('/eliminar_ubicacion', methods=['POST'])
@login_required
@admin_required
@csrf_protect
def eliminar_ubicacion():
    ip = _ip_cliente()
    item = sanitizar(request.form.get('ubicacion'), 120)
    if item:
        lista = cargar_ubicaciones()
        if item in lista:
            lista.remove(item)
            guardar_ubicaciones(lista)
            registrar_auditoria(session.get('usuario'), "ELIMINAR_UBICACION", f"Ubicación: {item}", ip)
    return redirect(url_for('gestion', msg='Ubicación eliminada'))


@app.route('/agregar_tipo_solicitud', methods=['POST'])
@login_required
@admin_required
@csrf_protect
def agregar_tipo_solicitud():
    ip = _ip_cliente()
    item = sanitizar(request.form.get('nuevo_item'), 120)
    if item:
        lista = cargar_tipos_solicitud()
        if item not in lista:
            lista.append(item)
            guardar_tipos_solicitud(lista)
            registrar_auditoria(session.get('usuario'), "CREAR_TIPO_SOLICITUD", f"Tipo: {item}", ip)
    return redirect(url_for('gestion', msg='Tipo agregado'))


@app.route('/eliminar_tipo_solicitud', methods=['POST'])
@login_required
@admin_required
@csrf_protect
def eliminar_tipo_solicitud():
    ip = _ip_cliente()
    item = sanitizar(request.form.get('tipo'), 120)
    if item:
        lista = cargar_tipos_solicitud()
        if item in lista:
            lista.remove(item)
            guardar_tipos_solicitud(lista)
            registrar_auditoria(session.get('usuario'), "ELIMINAR_TIPO_SOLICITUD", f"Tipo: {item}", ip)
    return redirect(url_for('gestion', msg='Tipo eliminado'))


@app.route('/agregar_medio_solicitud', methods=['POST'])
@login_required
@admin_required
@csrf_protect
def agregar_medio_solicitud():
    ip = _ip_cliente()
    item = sanitizar(request.form.get('nuevo_item'), 120)
    if item:
        lista = cargar_medios_solicitud()
        if item not in lista:
            lista.append(item)
            guardar_medios_solicitud(lista)
            registrar_auditoria(session.get('usuario'), "CREAR_MEDIO_SOLICITUD", f"Medio: {item}", ip)
    return redirect(url_for('gestion', msg='Medio agregado'))


@app.route('/eliminar_medio_solicitud', methods=['POST'])
@login_required
@admin_required
@csrf_protect
def eliminar_medio_solicitud():
    ip = _ip_cliente()
    item = sanitizar(request.form.get('medio'), 120)
    if item:
        lista = cargar_medios_solicitud()
        if item in lista:
            lista.remove(item)
            guardar_medios_solicitud(lista)
            registrar_auditoria(session.get('usuario'), "ELIMINAR_MEDIO_SOLICITUD", f"Medio: {item}", ip)
    return redirect(url_for('gestion', msg='Medio eliminado'))


# Actividades personales
@app.route('/agregar_actividad_personal', methods=['POST'])
@login_required
@csrf_protect
def agregar_act_personal():
    usuario = session.get('usuario')
    actividad = sanitizar(request.form.get('nueva_actividad'), 2000)
    if actividad:
        agregar_actividad_personal(usuario, actividad)
        return redirect(url_for('gestion', msg='Actividad personal agregada'))
    return redirect(url_for('gestion', error='Ingrese una actividad'))


@app.route('/eliminar_actividad_personal', methods=['POST'])
@login_required
@csrf_protect
def eliminar_act_personal():
    usuario = session.get('usuario')
    actividad = sanitizar(request.form.get('actividad'), 2000)
    if actividad:
        eliminar_actividad_personal(usuario, actividad)
        return redirect(url_for('gestion', msg='Actividad personal eliminada'))
    return redirect(url_for('gestion', error='Error'))


@app.route('/eliminar_registro_accion', methods=['POST'])
@login_required
@csrf_protect
def eliminar_registro_route():
    ip = _ip_cliente()
    id_registro = request.form.get('id_registro')
    if id_registro:
        try:
            if eliminar_registro(int(id_registro), session.get('usuario')):
                registrar_auditoria(session.get('usuario'), "ELIMINAR_REGISTRO", f"Registro ID {id_registro}", ip)
                return redirect(url_for('index', deleted=1))
        except ValueError:
            pass
    return redirect(url_for('index', error='Error al eliminar'))


# =============================================================================
# ESTADÍSTICAS
# =============================================================================

@app.route('/estadisticas')
@login_required
@cambio_requerido
def estadisticas():
    usuario_actual = session.get('usuario')
    fecha_inicio = request.args.get('fecha_inicio', '').strip() or None
    fecha_fin = request.args.get('fecha_fin', '').strip() or None

    stats = obtener_estadisticas_exportacion(usuario_actual, fecha_inicio, fecha_fin)
    total = stats.get('total_registros', 0)
    fecha_min = stats.get('fecha_min', 'N/A')
    promedio = "0.0"
    if total > 0 and (fecha_inicio or fecha_min != 'N/A'):
        try:
            base_date = datetime.strptime(fecha_inicio, "%Y-%m-%d") if fecha_inicio else datetime.strptime(fecha_min, "%Y-%m-%d")
            end_date = datetime.strptime(fecha_fin, "%Y-%m-%d") if fecha_fin else datetime.now()
            dias = (end_date - base_date).days + 1
            promedio = f"{total / max(1, dias):.1f}"
        except Exception:
            promedio = "N/A"

    tabla_stats = ""
    for u in stats.get('usuarios', []):
        admin_badge = '<span class="badge bg-soft-primary text-primary">Admin</span>' if u['usuario'] == 'admin' else ""
        tabla_stats += f"""
        <tr>
            <td><span class="fw-bold">{html.escape(str(u['usuario']))}</span> {admin_badge}</td>
            <td class="text-center"><span class="badge bg-light text-dark">{u['total']}</span></td>
            <td class="text-center">{html.escape(str(u['cumplimiento']))}</td>
            <td class="small text-muted">{html.escape(str(u['ultima']))}</td>
        </tr>
        """
    if not tabla_stats:
        tabla_stats = "<tr><td colspan='4' class='text-center text-muted'>No hay datos disponibles</td></tr>"

    actividad_stats = stats.get('actividades_stats', [])
    actividad_stats_html = ""
    for a in actividad_stats:
        actividad_stats_html += f"""
        <tr>
            <td class="small" title="{html.escape(str(a['actividad']))}">{html.escape(str(a['actividad'])[:70])}...</td>
            <td class="text-center"><span class="badge bg-light text-dark">{a['total']}</span></td>
            <td class="text-center"><span class="badge bg-success text-white">{a['cumplidos']}</span></td>
            <td class="text-center"><span class="badge bg-secondary">{a['pendientes']}</span></td>
            <td class="text-center">{html.escape(str(a['porcentaje']))}</td>
        </tr>
        """
    if not actividad_stats_html:
        actividad_stats_html = "<tr><td colspan='5' class='text-center text-muted'>No hay datos disponibles</td></tr>"

    page = ESTADISTICAS_TEMPLATE.format(
        usuario_actual=usuario_actual,
        total_registros=total,
        total_tipos_actividad=stats.get('total_tipos_actividad', 0),
        fecha_min=fecha_inicio if fecha_inicio else fecha_min,
        fecha_max=fecha_fin if fecha_fin else stats.get('fecha_max', 'N/A'),
        promedio_diario=promedio,
        data_actividades=_json_para_html(stats.get('chart_actividades', {'labels': [], 'data': []})),
        data_cumplimiento=_json_para_html(stats.get('chart_cumplimiento', {'labels': [], 'data': []})),
        data_linea=_json_para_html(stats.get('chart_linea', {'labels': [], 'data': []})),
        tabla_usuarios_stats=tabla_stats,
        tabla_actividades_stats=actividad_stats_html,
        val_fecha_inicio=fecha_inicio or "",
        val_fecha_fin=fecha_fin or ""
    )
    return page


# =============================================================================
# EXPORTACIÓN
# =============================================================================

@app.route('/exportar', methods=['GET', 'POST'])
@login_required
@cambio_requerido
def exportar():
    usuario_actual = session.get('usuario')

    if request.method == 'GET':
        stats = obtener_estadisticas_exportacion(usuario_actual)
        alertas = ""
        if request.args.get('error'):
            alertas = ('<div class="alert alert-danger">'
                       + html.escape(str(request.args.get('error'))) + '</div>')

        config = obtener_configuracion_usuario(usuario_actual)
        dc = config.get("datos_contrato", {})
        if not any(dc.get(k) for k in ['objeto', 'nro', 'nombre', 'cedula', 'supervisor']):
            try:
                admin_dc = obtener_configuracion_usuario('admin').get("datos_contrato", {})
                if any(admin_dc.get(k) for k in ['objeto', 'nro', 'nombre', 'cedula', 'supervisor']):
                    dc = admin_dc
            except Exception:
                pass

        filtro_usuario_html = ""
        importar_html = ""
        if usuario_actual == "admin":
            filtro_usuario_html = f"""
            <div class="col-md-3">
                <div class="mb-3">
                    <label class="form-label">Filtrar por Usuario</label>
                    <select class="form-select" name="usuario_filtro">
                        <option value="Todos" selected>Todos los usuarios</option>
                        {generar_opciones_usuarios()}
                    </select>
                </div>
            </div>
            """

        personales = cargar_actividades(usuario_actual)
        todas = sorted(set(personales))
        opciones = "\n".join(f'<option value="{a}">{a}</option>' for a in todas)

        page = EXPORTAR_TEMPLATE.format(
            usuario_actual=usuario_actual,
            opciones_actividades=opciones,
            alertas=alertas,
            fecha_min=stats.get('fecha_min', 'N/A'),
            fecha_max=stats.get('fecha_max', 'N/A'),
            total_registros=stats.get('total_registros', 0),
            total_tipos_actividad=stats.get('total_tipos_actividad', 0),
            ultima_exportacion=stats.get('ultima_exportacion', 'Nunca'),
            filtro_usuario_html=filtro_usuario_html,
            importar_html=importar_html,
            val_contrato_objeto=dc.get('objeto', ''),
            val_contrato_nro=dc.get('nro', ''),
            val_contrato_nombre=dc.get('nombre', ''),
            val_contrato_cedula=dc.get('cedula', ''),
            val_contrato_supervisor=dc.get('supervisor', '')
        )
        return _inyectar_csrf(page)

    # POST: generar exportación
    if not _csrf_ok():
        return redirect(url_for('exportar', error='Sesión expirada. Intente nuevamente.'))

    fecha_inicio = request.form.get('fecha_inicio', '').strip() or None
    fecha_fin = request.form.get('fecha_fin', '').strip() or None
    actividad = request.form.get('actividad', '').strip() or None
    formato = request.form.get('formato', 'excel').strip()
    tipo_reporte = request.form.get('tipo_reporte', 'detallado').strip()
    usuario_filtro = request.form.get('usuario_filtro', usuario_actual).strip()

    contrato_data = {
        'objeto': sanitizar(request.form.get('contrato_objeto'), 500),
        'nro': sanitizar(request.form.get('contrato_nro'), 100),
        'nombre': sanitizar(request.form.get('contrato_nombre'), 150),
        'cedula': sanitizar(request.form.get('contrato_cedula'), 50),
        'supervisor': sanitizar(request.form.get('contrato_supervisor'), 150)
    }
    try:
        config = obtener_configuracion_usuario(usuario_actual)
        config["datos_contrato"] = contrato_data
        guardar_configuracion_usuario(usuario_actual, config)
    except Exception:
        pass

    if usuario_actual != "admin":
        usuario_filtro = usuario_actual
    elif usuario_filtro == "Todos":
        usuario_filtro = None

    df, _ = exportar_registros_filtrados(
        fecha_inicio=fecha_inicio, fecha_fin=fecha_fin,
        usuario=usuario_filtro, actividad=actividad
    )
    if df.empty:
        return redirect(url_for('exportar', error='No hay datos para exportar'))

    tmp_path = None
    try:
        suffix = '.xlsx' if formato == 'excel' else '.csv'
        fd, tmp_path = tempfile.mkstemp(suffix=suffix)
        os.close(fd)

        if formato == 'excel':
            generado = False
            if tipo_reporte == 'final':
                from export_final_service import generar_informe_final_cantidades
                generado = generar_informe_final_cantidades(df, tmp_path, contrato_data=contrato_data, usuario=usuario_filtro)
            elif tipo_reporte == 'final_detallado':
                from export_final_service import generar_informe_final_resumen
                generado = generar_informe_final_resumen(df, tmp_path, contrato_data=contrato_data, usuario=usuario_filtro)
            else:
                generado = generar_informe_template(df, tmp_path, contrato_data=contrato_data)
            if not generado:
                return redirect(url_for('exportar', error='No se pudo generar el archivo Excel'))
            filename = f"Informe_{tipo_reporte}_{usuario_actual}_{datetime.now().strftime('%Y%m%d')}.xlsx"
            mimetype = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        else:
            # En el CSV la columna de trabajo del filtro no debe aparecer. En el
            # Excel si se necesita: de ella se calcula el rango de fechas que
            # encabezado del informe.
            preparar_dataframe_exportable(
                df.drop(columns=['_FECHA_FILTRO'], errors='ignore')
            ).to_csv(
                tmp_path, index=False, encoding='utf-8-sig'
            )
            filename = f"exportacion_{usuario_actual}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
            mimetype = 'text/csv; charset=utf-8-sig'

        import io
        with open(tmp_path, 'rb') as f:
            data = io.BytesIO(f.read())
        return send_file(data, as_attachment=True, download_name=filename, mimetype=mimetype)
    except Exception as e:
        logger.error(f"Error exportando: {e}")
        return redirect(url_for('exportar', error='Error al procesar la exportación'))
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except Exception:
                pass


# =============================================================================
# MESA DE AYUDA (PORTAL PÚBLICO Y GESTIÓN POR TÉCNICOS)
# =============================================================================

def _alertas_tickets():
    """Mensajes de resultado para la bandeja de tickets."""
    alertas = ""
    if request.args.get('msg'):
        alertas = (
            '<div class="alert alert-success alert-dismissible fade show">✅ '
            + html.escape(str(request.args.get('msg')))
            + '<button type="button" class="btn-close" data-bs-dismiss="alert"></button></div>'
        )
    elif request.args.get('error'):
        alertas = (
            '<div class="alert alert-danger alert-dismissible fade show">❌ '
            + html.escape(str(request.args.get('error')))
            + '<button type="button" class="btn-close" data-bs-dismiss="alert"></button></div>'
        )
    return alertas


def _lista_dependencias_tickets():
    valores = list(DEPENDENCIAS_OFICIALES)
    try:
        valores.extend(cargar_ubicaciones())
    except Exception:
        logger.warning("No se pudieron cargar las ubicaciones para la mesa de ayuda")
    vistos = set()
    limpias = []
    for valor in valores:
        texto = str(valor or "").strip()
        clave = texto.casefold()
        if texto and clave not in vistos:
            vistos.add(clave)
            limpias.append(texto)
    return sorted(limpias, key=lambda v: v.casefold())


def _lista_tipos_tickets():
    valores = list(TIPOS_SOLICITUD_MESA_AYUDA)
    try:
        valores.extend(cargar_tipos_solicitud())
    except Exception:
        logger.warning("No se pudieron cargar los tipos de solicitud para la mesa de ayuda")
    vistos = set()
    limpias = []
    for valor in valores:
        texto = str(valor or "").strip()
        clave = texto.casefold()
        if texto and clave not in vistos:
            vistos.add(clave)
            limpias.append(texto)
    return limpias


@app.route('/ticket', methods=['GET', 'POST'])
def ticket_portal():
    """Portal público: radicar una solicitud o consultar un radicado."""
    error = ""
    ticket_creado = None
    ticket_consultado = None
    radicado_buscado = sanitizar(request.args.get('radicado'), 40)
    pestana = 'consultar' if (radicado_buscado or request.args.get('consultar')) else 'radicar'

    if request.method == 'POST':
        accion = request.form.get('accion', '')
        if accion == 'crear_ticket':
            if not _csrf_ok():
                error = 'La sesión expiró por inactividad. Por favor intente nuevamente.'
            else:
                dependencia = sanitizar(request.form.get('dependencia'), 150)
                solicitante = sanitizar(request.form.get('solicitante'), 150)
                tipo_solicitud = sanitizar(request.form.get('tipo_solicitud'), 150)
                descripcion = sanitizar(request.form.get('descripcion'), 2000)
                prioridad = sanitizar(request.form.get('prioridad'), 60)
                prioridades_validas = {v for v, _ in PRIORIDADES_MESA_AYUDA}
                if not (dependencia and solicitante and tipo_solicitud and descripcion and prioridad):
                    error = 'Por favor complete todos los campos obligatorios (*).'
                elif prioridad not in prioridades_validas:
                    error = 'Seleccione una prioridad válida.'
                else:
                    try:
                        ticket_creado = ticket_crear({
                            'dependencia': dependencia,
                            'solicitante': solicitante,
                            'tipo_solicitud': tipo_solicitud,
                            'descripcion': descripcion,
                            'telefono': sanitizar(request.form.get('telefono'), 50),
                            'correo': sanitizar(request.form.get('correo'), 150),
                            'prioridad': prioridad,
                        })
                        registrar_auditoria(
                            solicitante or 'portal',
                            'TICKET_CREADO',
                            'Radicó el ticket ' + str(ticket_creado.get('radicado', '')),
                            _ip_cliente(),
                        )
                        try:
                            notificar_ticket_nuevo(ticket_creado)
                        except Exception:
                            logger.exception("Fallo notificando ticket nuevo")
                        pestana = 'resultado'
                    except Exception:
                        logger.exception("No se pudo radicar el ticket")
                        error = 'Ocurrió un error al guardar la solicitud. Por favor intente nuevamente.'

    if radicado_buscado:
        try:
            ticket_consultado = ticket_obtener_por_radicado(radicado_buscado)
            if not ticket_consultado and not error:
                error = 'No se encontró ninguna solicitud con el radicado: ' + radicado_buscado
        except Exception:
            logger.exception("Error consultando radicado %s", radicado_buscado)
            error = 'Error al consultar el radicado. Intente nuevamente.'
        pestana = 'consultar'

    page = render_portal_tickets(
        _lista_dependencias_tickets(),
        _lista_tipos_tickets(),
        error=error,
        ticket_creado=ticket_creado,
        ticket_consultado=ticket_consultado,
        radicado_buscado=radicado_buscado,
        pestana=pestana,
    )
    return _inyectar_csrf(page)


@app.route('/tickets', methods=['GET'])
@login_required
@cambio_requerido
def tickets():
    """Bandeja de la mesa de ayuda para los técnicos."""
    usuario_actual = session.get('usuario')
    filtro = request.args.get('estado', 'Todos')
    if filtro not in ('Todos', 'Pendiente', 'En proceso', 'Resuelto'):
        filtro = 'Todos'

    lista = ticket_listar(filtro, 200)
    resumen = ticket_contar_estados()
    usuarios = sorted(cargar_usuarios().get('usuarios', []), key=lambda v: str(v).casefold())

    actividades = cargar_actividades(usuario_actual)
    if not actividades:
        actividades = [
            'Soporte técnico y mantenimiento preventivo/correctivo',
            'Configuración de impresoras, escáneres y periféricos',
            'Soporte y configuración de redes e internet',
            'Gestión de usuarios, contraseñas y permisos de acceso',
            'Instalación y actualización de software y suites de oficina',
            'Atención a requerimientos de infraestructura tecnológica',
        ]

    contenido = render_gestion_tickets(
        lista, usuarios, usuario_actual, actividades, filtro, resumen
    )
    page = (
        TICKETS_PAGE.replace('__USUARIO__', html.escape(str(usuario_actual or '')))
        .replace('__ALERTAS__', _alertas_tickets())
        .replace('__CONTENIDO__', contenido)
    )
    return _inyectar_csrf(page)


@app.route('/ticket_tomar', methods=['POST'])
@login_required
@cambio_requerido
def ticket_tomar_route():
    """Asigna el ticket al técnico que lo toma."""
    if not _csrf_ok():
        return redirect(url_for('tickets', error='Sesión expirada o token inválido'))
    try:
        id_ticket = int(request.form.get('id', '0'))
    except (TypeError, ValueError):
        id_ticket = 0
    if id_ticket <= 0:
        return redirect(url_for('tickets', error='Ticket inválido'))

    usuario_actual = session.get('usuario')
    if ticket_tomar(id_ticket, usuario_actual, _ip_cliente()):
        return redirect(url_for('tickets', msg='Ha tomado el ticket. Ahora está en atención.'))
    return redirect(url_for('tickets', error='No se pudo tomar el ticket'))


@app.route('/ticket_resolver', methods=['POST'])
@login_required
@cambio_requerido
def ticket_resolver_route():
    """Resuelve el ticket y genera las actividades oficiales."""
    if not _csrf_ok():
        return redirect(url_for('tickets', error='Sesión expirada o token inválido'))
    try:
        id_ticket = int(request.form.get('id', '0'))
    except (TypeError, ValueError):
        id_ticket = 0
    if id_ticket <= 0:
        return redirect(url_for('tickets', error='Ticket inválido'))

    usuario_actual = session.get('usuario')
    solucion = sanitizar(request.form.get('solucion'), 4000)
    tipo_actividad = sanitizar(request.form.get('tipo_actividad'), 500)
    fecha_actividad = sanitizar(request.form.get('fecha_actividad'), 10)
    colaboradores = request.form.getlist('colaboradores')

    ok, mensaje = ticket_resolver(
        id_ticket,
        usuario_actual,
        {
            'solucion': solucion,
            'tipo_actividad': tipo_actividad,
            'fecha_actividad': fecha_actividad,
            'colaboradores': colaboradores,
        },
    )
    if not ok:
        return redirect(url_for('tickets', error=mensaje))

    try:
        ticket_actualizado = ticket_obtener_por_id(id_ticket) or {}
        todos = [usuario_actual] + [
            c for c in colaboradores if c and c != usuario_actual
        ]
        notificar_ticket_resuelto(ticket_actualizado, usuario_actual, todos, solucion)
    except Exception:
        logger.warning("No se pudo notificar el ticket resuelto", exc_info=True)

    return redirect(url_for('tickets', msg=mensaje))


def _csrf_ok():
    token = session.get('csrf_token')
    if not token:
        return False
    form_token = request.form.get('csrf_token', '')
    header_token = request.headers.get('X-CSRFToken', '')
    ok_f = form_token and secrets.compare_digest(token, form_token)
    ok_h = header_token and secrets.compare_digest(token, header_token)
    return bool(ok_f or ok_h)


# =============================================================================
# INICIALIZACIÓN (Render/Gunicorn)
# =============================================================================

def initialize_app():
    """Prepara la aplicación para atender peticiones.

    Si la base de datos no está disponible no se aborta el arranque: es
    preferible que la aplicación levante y muestre un aviso claro a que el
    servicio aparezca caído sin explicación (que fue lo que pasó cuando Render
    eliminó la base PostgreSQL gratuita).
    """
    try:
        from database import inicializar_usuarios, inicializar_config, inicializar_excel
        with app.app_context():
            inicializar_usuarios()
            inicializar_config()
            inicializar_excel()
            aplicar_password_admin_inicial()
            # Los tokens de sesión caducados no sirven para nada: se limpian al
            # arrancar para que la tabla no crezca sin control.
            purgar_sesiones_antiguas(horas=24)
        logger.info("Aplicación inicializada correctamente (Usuarios, Config, Excel)")
    except Exception:
        logger.exception(
            "La aplicación arrancó sin inicializar la base de datos. "
            "Seguirá funcionando y avisará cuando la base vuelva."
        )


initialize_app()

if __name__ == '__main__':
    print("Iniciando servidor Flask local...")
    port = int(os.environ.get("PORT", 8000))
    app.run(host='0.0.0.0', port=port, debug=True)
