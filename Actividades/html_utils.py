"""
Módulo de utilidades HTML para generar opciones de selects y formularios.
Solo genera fragmentos HTML, no páginas completas.
"""

import html as _html
from database import (
    cargar_actividades, cargar_actividades_globales, cargar_ubicaciones,
    cargar_tipos_solicitud, cargar_medios_solicitud, cargar_usuarios,
    usuario_tiene_contrasena, obtener_bitacora
)
from activity_service import obtener_actividades_personales
from utils import medir_tiempo

# =============================================================================
# GENERACIÓN DE OPTIONS PARA SELECTS
# =============================================================================

def _generar_opciones(items, truncar=False, max_len=80):
    """Helper genérico para generar <option> HTML escapando el contenido."""
    opciones = ""
    for item in items:
        value = _html.escape(str(item or ""), quote=True)
        texto = str(item or "")
        display = texto if not truncar or len(texto) <= max_len else texto[:max_len-3] + "..."
        opciones += f'<option value="{value}" title="{value}">{_html.escape(display)}</option>\n'
    return opciones

@medir_tiempo
def generar_opciones_con_seleccion(items, seleccionado, truncar=False, max_len=80):
    """Genera opciones para un select con un valor pre-seleccionado."""
    opciones = ""
    for item in items:
        value = _html.escape(str(item or ""), quote=True)
        texto = str(item or "")
        display = texto if not truncar or len(texto) <= max_len else texto[:max_len-3] + "..."
        selected = 'selected' if str(item) == str(seleccionado) else ''
        opciones += f'<option value="{value}" title="{value}" {selected}>{_html.escape(display)}</option>\n'
    return opciones

@medir_tiempo
def generar_opciones_actividades(usuario=None):
    """Genera opciones para el select de actividades"""
    return _generar_opciones(cargar_actividades(usuario), truncar=True)

@medir_tiempo
def generar_opciones_ubicaciones():
    """Genera opciones para el select de ubicaciones"""
    return _generar_opciones(cargar_ubicaciones())

@medir_tiempo
def generar_opciones_tipos_solicitud():
    """Genera opciones para el select de tipos de solicitud"""
    return _generar_opciones(cargar_tipos_solicitud())

@medir_tiempo
def generar_opciones_medios_solicitud():
    """Genera opciones para el select de medios de solicitud"""
    return _generar_opciones(cargar_medios_solicitud())

@medir_tiempo
def generar_opciones_usuarios():
    """Genera opciones para el select de usuarios"""
    usuarios = cargar_usuarios().get("usuarios", [])
    return _generar_opciones(usuarios)

# =============================================================================
# GENERACIÓN DE INTERFACES DE GESTIÓN
# =============================================================================

@medir_tiempo
def generar_gestion_actividades_globales():
    """Genera HTML para la gestión de actividades globales (solo admin)"""
    return _generar_gestion_lista_simple(
        titulo="🎨 Actividades Globales",
        item_label="actividad global",
        items=cargar_actividades_globales(),
        action_add="/agregar_actividad_global",
        action_del="/eliminar_actividad_global",
        field_name="actividad"
    )

@medir_tiempo
def generar_gestion_ubicaciones():
    """Genera HTML para la gestión de ubicaciones"""
    return _generar_gestion_lista_simple(
        titulo="📍 Gestión de Ubicaciones",
        item_label="ubicación",
        items=cargar_ubicaciones(),
        action_add="/agregar_ubicacion",
        action_del="/eliminar_ubicacion",
        field_name="ubicacion"
    )

@medir_tiempo
def generar_gestion_tipos_solicitud():
    """Genera HTML para la gestión de tipos de solicitud"""
    return _generar_gestion_lista_simple(
        titulo="📝 Tipos de Solicitud",
        item_label="tipo de solicitud",
        items=cargar_tipos_solicitud(),
        action_add="/agregar_tipo_solicitud",
        action_del="/eliminar_tipo_solicitud",
        field_name="tipo"
    )

@medir_tiempo
def generar_gestion_medios_solicitud():
    """Genera HTML para la gestión de medios de solicitud"""
    return _generar_gestion_lista_simple(
        titulo="📞 Medios de Solicitud",
        item_label="medio de solicitud",
        items=cargar_medios_solicitud(),
        action_add="/agregar_medio_solicitud",
        action_del="/eliminar_medio_solicitud",
        field_name="medio"
    )

def _generar_gestion_lista_simple(titulo, item_label, items, action_add, action_del, field_name):
    """Helper genérico para generar una sección de gestión de lista (Añadir/Eliminar)"""
    id_prefix = action_add.strip('/').replace('_', '-')
    contenido = f"""
    <div class="mb-5 p-4 border rounded-3 bg-white shadow-sm">
        <h6 class="text-uppercase text-primary fw-bold mb-3 small d-flex align-items-center">
            {titulo}
        </h6>
        <form action="{action_add}" method="POST" class="row g-2 mb-4">
            <div class="col-md-9">
                <input type="text" name="nuevo_item"
                       placeholder="Añadir {item_label}..." class="form-control" required>
            </div>
            <div class="col-md-3">
                <button type="submit" class="btn btn-primary w-100">
                    <i class="fas fa-plus me-2"></i>Añadir
                </button>
            </div>
        </form>
        <div class="list-group list-group-flush border-top">
    """

    if items:
        for item in items:
            valor = _html.escape(str(item or ""), quote=True)
            contenido += f"""
            <div class="list-group-item d-flex justify-content-between align-items-center py-3 px-2 border-bottom">
                <div class="text-dark small"><i class="fas fa-chevron-right me-3 text-muted opacity-50"></i>{_html.escape(str(item or ""))}</div>
                <form action="{action_del}" method="POST" class="ms-2">
                    <input type="hidden" name="{field_name}" value="{valor}">
                    <button type="submit" class="btn btn-outline-danger btn-sm border-0"
                            onclick="return confirm('¿Eliminar esta {item_label}?')">
                        <i class="fas fa-trash-alt"></i>
                    </button>
                </form>
            </div>
            """
    else:
        contenido += f"""
            <div class="list-group-item text-center text-muted py-4">
                No hay {item_label} configuradas
            </div>
        """

    contenido += "</div></div>"
    return contenido


@medir_tiempo
def generar_gestion_usuarios(usuario_actual):
    """Genera HTML para la gestión de usuarios (admin: asigna contraseñas)"""
    data_usuarios = cargar_usuarios()
    usuarios = data_usuarios.get("usuarios", [])
    estado_claves = data_usuarios.get("estado_claves", {})

    if usuario_actual != "admin":
        return """
        <div class='text-center py-5'>
            <i class='fas fa-lock fa-3x text-muted mb-3 opacity-25'></i>
            <p class='text-muted'>Solo administradores pueden gestionar usuarios.</p>
        </div>
        """

    contenido = """
    <div class="mb-4">
        <h6 class="text-uppercase text-muted fw-bold mb-3 small">➕ Registro de Usuarios</h6>
        <form action="/agregar_usuario" method="POST" class="mb-4">
            <div class="input-group">
                <span class="input-group-text bg-white border-end-0"><i class="fas fa-user text-muted"></i></span>
                <input type="text" name="nuevo_usuario" class="form-control border-start-0"
                       placeholder="Ej: nombre.apellido" required>
                <button type="submit" class="btn btn-success">Añadir</button>
            </div>
        </form>
        <h6 class="text-uppercase text-muted fw-bold mb-3 small">👥 Usuarios Registrados</h6>
        <div class="list-group shadow-sm">
    """

    for usuario in usuarios:
        is_admin = usuario == "admin"
        usuario_escaped = _html.escape(str(usuario), quote=True)
        badge = '<span class="badge bg-warning text-dark small">Administrador</span>' if is_admin else '<span class="text-muted small">Usuario Estándar</span>'

        # Estado de contraseña
        est = estado_claves.get(usuario, {})
        tiene_clave = est.get('tiene_contrasena', False)
        debe_cambiar = est.get('debe_cambiar', False)
        if is_admin:
            estado_clave_html = '<span class="badge bg-light text-dark small">Clave: —</span>'
        elif tiene_clave and debe_cambiar:
            estado_clave_html = '<span class="badge bg-warning text-dark small">🔑 Debe cambiar</span>'
        elif tiene_clave:
            estado_clave_html = '<span class="badge bg-success text-white small">🔑 Configurada</span>'
        else:
            estado_clave_html = '<span class="badge bg-danger text-white small">Sin contraseña</span>'

        delete_btn = "" if is_admin else f'''
            <form action="/eliminar_usuario" method="POST">
                <input type="hidden" name="usuario" value="{usuario_escaped}">
                <button type="submit" class="btn btn-outline-danger btn-sm border-0"
                        onclick="return confirm('¿Eliminar este usuario?')">
                    <i class="fas fa-user-minus"></i>
                </button>
            </form>
        '''

        # Formulario de asignación de contraseña (para todos, incluido admin)
        clave_form = f"""
        <form action="/asignar_contrasena" method="POST" class="d-flex align-items-center gap-1 mt-1">
            <input type="hidden" name="usuario" value="{usuario_escaped}">
            <input type="password" name="nueva_contrasena" class="form-control form-control-sm"
                   style="max-width:150px" placeholder="Nueva clave (mín. 8, Aa1)" minlength="8" required autocomplete="new-password">
            <label class="small text-muted mb-0 ms-1 text-nowrap">
                <input type="checkbox" name="forzar_cambio" value="1" class="me-1">Forzar
            </label>
            <button type="submit" class="btn btn-sm btn-outline-primary border-0 ms-1" title="Asignar contraseña">
                <i class="fas fa-key"></i>
            </button>
        </form>
        """

        contenido += f"""
        <div class="list-group-item py-3">
            <div class="d-flex justify-content-between align-items-center">
                <div class="d-flex align-items-center">
                    <div class="rounded-circle bg-light p-2 me-3">
                        <i class="fas fa-user-circle text-primary"></i>
                    </div>
                    <div>
                        <div class="fw-bold text-dark">{_html.escape(str(usuario))}</div>
                        {badge}
                        <div class="mt-1">{estado_clave_html}</div>
                    </div>
                </div>
                {delete_btn}
            </div>
            <div class="mt-2">{clave_form}</div>
        </div>
        """

    contenido += "</div></div>"
    return contenido


@medir_tiempo
def generar_gestion_actividades_personales(usuario_actual):
    """Genera HTML para gestión de actividades personales"""
    if not usuario_actual:
        return ""

    try:
        actividades_personales = obtener_actividades_personales(usuario_actual)

        contenido = f"""
        <div class="mb-4">
            <h6 class="text-uppercase text-muted fw-bold mb-3 small">✨ Mis Actividades Propias</h6>
            <div class="card mb-4 border-info">
                <div class="card-header bg-info bg-gradient text-white">
                  <h6 class="mb-0"><i class="fas fa-file-excel me-2"></i> Registrar varias actividades de una vez</h6>
                </div>
                <div class="card-body">
                  <p class="text-muted small mb-3">
                    Descarga el Excel con las actividades de tu contrato que a&uacute;n no
                    tienen registro, ll&eacute;nalas y vuelve a subirlo. Se guardan todas
                    juntas, con tu usuario.
                  </p>
                  <a href="/descargar_actividades_pendientes" class="btn btn-outline-info btn-sm me-2">
                    <i class="fas fa-download me-1"></i> Descargar Excel con mis pendientes
                  </a>
                  <form action="/importar_mis_actividades" method="POST" enctype="multipart/form-data"
                        class="d-inline">
                    <input type="file" name="archivo" accept=".xlsx" required
                           class="form-control form-control-sm d-inline-block w-auto me-2">
                    <button type="submit" class="btn btn-info btn-sm">
                      <i class="fas fa-upload me-1"></i> Subir Excel llenado
                    </button>
                  </form>
                </div>
              </div>
            <form action="/agregar_actividad_personal" method="POST" class="row g-2 mb-4">
                <input type="hidden" name="usuario" value="{_html.escape(str(usuario_actual), quote=True)}">
                <div class="col-md-9">
                    <input type="text" name="nueva_actividad"
                           placeholder="Agrega algo específico de tu cargo..." class="form-control" required>
                </div>
                <div class="col-md-3">
                    <button type="submit" class="btn btn-outline-primary w-100">A&ntilde;adir</button>
                </div>
            </form>
            <div class="list-group shadow-sm rounded-3">
        """

        if actividades_personales:
            for actividad in actividades_personales:
                actividad_escaped = _html.escape(str(actividad), quote=True)
                contenido += f"""
                <div class="list-group-item d-flex justify-content-between align-items-center py-3">
                    <div class="text-dark small"><i class="fas fa-user-tag me-2 text-info"></i>{actividad_escaped}</div>
                    <form action="/eliminar_actividad_personal" method="POST">
                        <input type="hidden" name="usuario" value="{_html.escape(str(usuario_actual), quote=True)}">
                        <input type="hidden" name="actividad" value="{actividad_escaped}">
                        <button type="submit" class="btn btn-link text-danger p-0 ms-2"
                                onclick="return confirm('¿Eliminar actividad personal?')">
                            <i class="fas fa-times"></i>
                        </button>
                    </form>
                </div>
                """
        else:
            contenido += """
                <div class="list-group-item text-center text-muted py-4 border-dashed"
                     style="border: 2px dashed #e2e8f0; background: #f8fafc;">
                    No tienes actividades personales.
                </div>
            """

        contenido += "</div></div>"
        return contenido
    except Exception as e:
        return "<div class='alert alert-danger'>Error cargando actividades personales</div>"


@medir_tiempo
def generar_gestion_actividades_personales_por_usuario():
    """Muestra un resumen de actividades personales de todos los usuarios."""
    try:
        data = cargar_usuarios()
        usuarios = data.get("usuarios", []) or []
        actividades = data.get("actividades", {}) or {}
        nombres = sorted(set(usuarios) | set(actividades))
        contenido = """
        <div class="mt-4">
            <h6 class="text-uppercase text-muted fw-bold mb-3 small">✨ Actividades Personales por Usuario</h6>
            <div class="list-group shadow-sm rounded-3">
        """
        for usuario in nombres:
            items = actividades.get(usuario, []) or []
            contenido += (
                '<div class="list-group-item py-3">'
                f'<div class="fw-bold text-dark mb-2">{_html.escape(str(usuario))} '
                f'<span class="badge bg-secondary">{len(items)}</span></div>'
            )
            if items:
                contenido += '<ul class="list-unstyled small mb-0">'
                for actividad in items:
                    contenido += (
                        '<li class="mb-1"><i class="fas fa-circle text-info me-2" '
                        'style="font-size:0.4rem"></i>'
                        f'{_html.escape(str(actividad))}</li>'
                    )
                contenido += '</ul>'
            else:
                contenido += '<div class="small text-muted">Sin actividades personales</div>'
            contenido += '</div>'
        contenido += '</div></div>'
        return contenido
    except Exception:
        return "<div class='alert alert-danger'>Error cargando actividades personales</div>"



def _ordenar_por_fecha(df, ascending=False):
    """Ordena por fecha de forma robusta aunque venga como texto o datetime."""
    if df is None or df.empty or 'FECHA' not in df.columns:
        return df
    ordenado = df.copy()
    ordenado['_FECHA_ORD'] = pd.to_datetime(ordenado['FECHA'], errors='coerce')
    if 'ID' in ordenado.columns:
        ordenado['_ID_ORD'] = pd.to_numeric(ordenado['ID'], errors='coerce')
        ordenado = ordenado.sort_values(
            by=['_FECHA_ORD', '_ID_ORD'],
            ascending=[ascending, ascending],
            na_position='last',
        )
    else:
        ordenado = ordenado.sort_values(
            by=['_FECHA_ORD'],
            ascending=[ascending],
            na_position='last',
        )
    return ordenado.drop(columns=['_FECHA_ORD', '_ID_ORD'], errors='ignore')
@medir_tiempo
def generar_tabla_registros_recientes(df, usuario_actual):
    """Genera el HTML para la tabla de registros recientes con acciones"""
    if df.empty:
        return '<tr><td colspan="7" class="text-center text-muted">No hay registros recientes</td></tr>'

    # Mostrar los 10 registros más recientes por fecha, no por orden de SQL.
    try:
        df_recientes = _ordenar_por_fecha(df, ascending=False).head(10)
    except Exception:
        df_recientes = df.head(10)

    html = ""
    for _, row in df_recientes.iterrows():
        id_reg = row.get('ID', '')
        es_propietario = (row.get('USUARIO') == usuario_actual) or (usuario_actual == "admin")

        acciones = ""
        if es_propietario:
            id_escaped_accion = _html.escape(str(id_reg), quote=True)
            acciones = f"""
                <form action="/eliminar_registro_accion" method="POST" style="display:inline;" onsubmit="return confirm('¿Eliminar este registro?')">
                    <input type="hidden" name="id_registro" value="{id_escaped_accion}">
                    <button type="submit" class="btn btn-sm btn-outline-danger border-0">
                        <i class="fas fa-trash-alt"></i>
                    </button>
                </form>
            """

        fecha = _html.escape(str(row.get('FECHA', ''))[:10])
        actividad = _html.escape(str(row.get('TIPO DE ACTIVIDAD', '')))
        dependencia = _html.escape(str(row.get('DEPENDENCIA', '')))
        tipo_solicitud = _html.escape(str(row.get('TIPO DE SOLICITUD', '')))
        cumplido = _html.escape(str(row.get('CUMPLIDO', '')))
        id_escaped = _html.escape(str(id_reg), quote=True)
        html += f"""
        <tr>
            <td>{fecha}</td>
            <td title="{actividad}">{actividad[:40]}...</td>
            <td>{dependencia}</td>
            <td>{tipo_solicitud}</td>
            <td>{cumplido}</td>
            <td class="text-end">
                <a href="/editar_registro?id_registro={id_escaped}" class="btn btn-sm btn-outline-primary border-0">
                    <i class="fas fa-edit"></i>
                </a>
                {acciones}
            </td>
        </tr>
        """
    return html

@medir_tiempo
def generar_tabla_actividades_completa(df, usuario_actual):
    """Genera el HTML para la tabla completa de registros con acciones y estados visuales"""
    if df.empty:
        return '<tr><td colspan="6" class="text-center text-muted py-5">No se encontraron actividades con los filtros seleccionados</td></tr>'

    # Ordenar cronológicamente por fecha real (más reciente primero), estable por ID.
    try:
        df_sorted = _ordenar_por_fecha(df, ascending=False)
    except Exception:
        df_sorted = df

    html = ""
    for _, row in df_sorted.iterrows():
        id_reg = row.get('ID', '')
        es_propietario = (row.get('USUARIO') == usuario_actual) or (usuario_actual == "admin")

        # Badge de estado
        cumplido = _html.escape(str(row.get('CUMPLIDO', 'No') or 'No'))
        status_class = "bg-cumplido" if row.get('CUMPLIDO', '') == 'Sí' else "bg-pendiente"
        badge_html = f'<span class="badge-status {status_class}">{cumplido}</span>'
        id_escaped = _html.escape(str(id_reg), quote=True)

        # Acciones
        acciones = ""
        if es_propietario:
            acciones = f"""
                <div class="d-flex justify-content-end gap-1">
                    <a href="/editar_registro?id_registro={id_escaped}" class="btn btn-sm btn-outline-primary border-0" title="Editar">
                        <i class="fas fa-edit"></i>
                    </a>
                    <form action="/eliminar_registro_accion" method="POST" class="d-inline" onsubmit="return confirm('¿Eliminar este registro?')">
                        <input type="hidden" name="csrf_token" value="__CSRF_TOKEN__">
                        <input type="hidden" name="id_registro" value="{id_escaped}">
                        <button type="submit" class="btn btn-sm btn-outline-danger border-0" title="Eliminar">
                            <i class="fas fa-trash-alt"></i>
                        </button>
                    </form>
                </div>
            """

        fecha = _html.escape(str(row.get('FECHA', ''))[:10])
        actividad = _html.escape(str(row.get('TIPO DE ACTIVIDAD', '')))
        dependencia = _html.escape(str(row.get('DEPENDENCIA', '')))
        solicitante = _html.escape(str(row.get('SOLICITANTE', '')))
        html += f"""
        <tr>
            <td class="ps-4 fw-bold">{fecha}</td>
            <td title="{actividad}">{actividad[:50]}</td>
            <td>{dependencia}</td>
            <td>{solicitante}</td>
            <td class="text-center">{badge_html}</td>
            <td class="pe-4">{acciones}</td>
        </tr>
        """
    return html


def generar_gestion_contrasena(usuario):
    """Panel de cambio/establecimiento de contraseña (accesible para todos los usuarios)."""
    tiene = usuario_tiene_contrasena(usuario)
    if tiene:
        titulo = "🔑 Cambiar Contraseña"
        actual_html = """
            <div class="mb-3">
                <label class="form-label">Contraseña actual</label>
                <input type="password" name="contrasena_actual" class="form-control" required autocomplete="current-password">
            </div>
        """
        boton = "Actualizar Contraseña"
    else:
        titulo = "🔑 Configurar Contraseña (Primer Acceso)"
        actual_html = ""
        boton = "Configurar Contraseña"
    return f"""
    <div class="card mb-4">
      <div class="card-header">
        <h5 class="mb-0">{titulo}</h5>
      </div>
      <div class="card-body">
        <p class="text-muted small">La contraseña protege su cuenta en la plataforma web.</p>
        <form method="POST" action="/cambiar_contrasena">
          <input type="hidden" name="csrf_token" value="__CSRF_TOKEN__">
          <div class="row">
            <div class="col-md-4">{actual_html}
              <div class="mb-3">
                <label class="form-label">Nueva contraseña</label>
                <input type="password" name="nueva_contrasena" class="form-control" required minlength="8" autocomplete="new-password" title="Mínimo 8 caracteres, con mayúscula, minúscula y número">
              </div>
            </div>
            <div class="col-md-4">
              <div class="mb-3">
                <label class="form-label">Confirmar contraseña</label>
                <input type="password" name="confirmar_contrasena" class="form-control" required minlength="8" autocomplete="new-password" title="Mínimo 8 caracteres, con mayúscula, minúscula y número">
              </div>
            </div>
            <div class="col-md-4 d-flex align-items-end">
              <button type="submit" class="btn btn-primary"><i class="fas fa-key"></i> {boton}</button>
            </div>
          </div>
          <div class="form-text">Mínimo 6 caracteres.</div>
        </form>
      </div>
    </div>
    """


def generar_gestion_auditoria():
    """Acceso rápido al panel de auditoría (solo admin)."""
    return f"""
    <div class="card mb-4 border-secondary">
      <div class="card-header bg-secondary text-white">
        <h5 class="mb-0"><i class="fas fa-clipboard-list"></i> 📋 Auditoría del Sistema</h5>
      </div>
      <div class="card-body">
        <p class="text-muted small">Consulte el registro de inicios de sesión y acciones administrativas.</p>
        <a href="/auditoria" class="btn btn-outline-secondary">
          <i class="fas fa-eye"></i> Ver bitácora de auditoría
        </a>
        <a href="/sesiones" class="btn btn-outline-secondary">
          <i class="fas fa-user-clock"></i> Ver y cerrar sesiones activas
        </a>
      </div>
    </div>
    """
