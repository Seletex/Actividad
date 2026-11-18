"""Genera la copia de datos de Neon para la versión PHP.

Uso:
    set DATABASE_URL=postgresql://...
    python tools/exportar_datos_php.py

Escribe:
    php/datos/datos_iniciales.json   (para instalar.php)
    php/sql/datos_iniciales.sql      (para phpMyAdmin)

Solo copia registros activos (borrado = 0). No modifica Neon.
"""

from __future__ import annotations

import json
import os
import sys
import unicodedata
from pathlib import Path

try:
    import psycopg2
    from psycopg2.extras import RealDictCursor
except ImportError:  # pragma: no cover
    print("Falta psycopg2. Instale con: pip install psycopg2-binary", file=sys.stderr)
    raise SystemExit(1)

RAIZ = Path(__file__).resolve().parent.parent
DESTINO_JSON = RAIZ / "php" / "datos" / "datos_iniciales.json"
DESTINO_SQL = RAIZ / "php" / "sql" / "datos_iniciales.sql"


def normalizar(texto: object) -> str:
    """Minúsculas, sin tildes y con espacios colapsados (igual que la app)."""
    if texto is None:
        return ""
    valor = unicodedata.normalize("NFKD", str(texto))
    valor = "".join(c for c in valor if not unicodedata.combining(c))
    valor = " ".join(valor.casefold().split())
    return valor


def texto(valor: object) -> str:
    if valor is None:
        return ""
    if hasattr(valor, "strftime"):
        return valor.strftime("%Y-%m-%d %H:%M:%S")
    return str(valor)


def sql_literal(valor: object) -> str:
    if valor is None:
        return "NULL"
    if isinstance(valor, bool):
        return "1" if valor else "0"
    if isinstance(valor, (int, float)):
        return str(valor)
    return "'" + str(valor).replace("\\", "\\\\").replace("'", "''") + "'"


def main() -> int:
    url = os.environ.get("DATABASE_URL", "").strip()
    if not url:
        print("Defina DATABASE_URL con la cadena de conexión de Neon.", file=sys.stderr)
        return 1

    conexion = psycopg2.connect(url, connect_timeout=60)
    cursor = conexion.cursor(cursor_factory=RealDictCursor)

    cursor.execute("SELECT * FROM usuarios ORDER BY username")
    usuarios = []
    for fila in cursor.fetchall():
        usuarios.append(
            {
                "username": fila["username"],
                "password_hash": fila["password_hash"] or "",
                "password_salt": fila["password_salt"] or "",
                "debe_cambiar_contrasena": int(fila.get("debe_cambiar_contrasena") or 0),
                "revision_sesion": int(fila.get("revision_sesion") or 0),
            }
        )

    cursor.execute("SELECT tipo, valor FROM listas_globales ORDER BY tipo, valor")
    listas = [{"tipo": f["tipo"], "valor": f["valor"]} for f in cursor.fetchall()]

    cursor.execute("SELECT username, actividad FROM actividades_personales ORDER BY username, actividad")
    actividades = [{"username": f["username"], "actividad": f["actividad"]} for f in cursor.fetchall()]

    cursor.execute("SELECT username, clave, valor FROM configuracion_usuario ORDER BY username, clave")
    configuracion = [
        {"username": f["username"], "clave": f["clave"], "valor": f["valor"]}
        for f in cursor.fetchall()
    ]

    cursor.execute(
        """
        SELECT id, usuario, tipo_actividad, fecha, dependencia, solicitante,
               tipo_solicitud, medio_solicitud, descripcion, cumplido,
               fecha_atencion, observaciones, sync_uid, updated_at
        FROM registros
        WHERE COALESCE(borrado, 0) = 0
        ORDER BY id
        """
    )
    registros = []
    for fila in cursor.fetchall():
        registro = {
            "usuario": texto(fila["usuario"]),
            "tipo_actividad": texto(fila["tipo_actividad"]),
            "fecha": texto(fila["fecha"]),
            "dependencia": texto(fila["dependencia"]),
            "solicitante": texto(fila["solicitante"]),
            "tipo_solicitud": texto(fila["tipo_solicitud"]),
            "medio_solicitud": texto(fila["medio_solicitud"]),
            "descripcion": texto(fila["descripcion"]),
            "cumplido": texto(fila["cumplido"]) or "No",
            "fecha_atencion": texto(fila["fecha_atencion"])[:10],
            "observaciones": texto(fila["observaciones"]),
            "sync_uid": texto(fila["sync_uid"]),
            "updated_at": texto(fila["updated_at"]),
        }
        registro["busqueda"] = normalizar(
            " ".join(
                [
                    registro["usuario"],
                    registro["tipo_actividad"],
                    registro["fecha"],
                    registro["dependencia"],
                    registro["solicitante"],
                    registro["tipo_solicitud"],
                    registro["medio_solicitud"],
                    registro["descripcion"],
                    registro["cumplido"],
                    registro["fecha_atencion"],
                    registro["observaciones"],
                ]
            )
        )
        registro["id_original"] = int(fila["id"])
        registro["id"] = int(fila["id"])
        registros.append(registro)

    cursor.close()
    conexion.close()

    DESTINO_JSON.parent.mkdir(parents=True, exist_ok=True)
    DESTINO_SQL.parent.mkdir(parents=True, exist_ok=True)

    paquete = {
        "generado": __import__("datetime").datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "usuarios": usuarios,
        "listas_globales": listas,
        "actividades_personales": actividades,
        "configuracion_usuario": configuracion,
        "registros": registros,
    }

    DESTINO_JSON.write_text(
        json.dumps(paquete, ensure_ascii=False, indent=1), encoding="utf-8"
    )

    lineas = [
        "-- Copia de datos para la versión PHP",
        f"-- Generado: {paquete['generado']}",
        "-- Importar con phpMyAdmin SOBRE UNA BASE VACÍA (después de instalar.php).",
        "SET NAMES utf8mb4;",
        "SET FOREIGN_KEY_CHECKS = 0;",
        "",
    ]

    lineas.append("-- Usuarios")
    for fila in usuarios:
        lineas.append(
            "INSERT INTO usuarios (username, password_hash, password_salt, "
            "debe_cambiar_contrasena, revision_sesion) VALUES ("
            + ", ".join(
                [
                    sql_literal(fila["username"]),
                    sql_literal(fila["password_hash"]),
                    sql_literal(fila["password_salt"]),
                    sql_literal(fila["debe_cambiar_contrasena"]),
                    sql_literal(fila["revision_sesion"]),
                ]
            )
            + ") ON DUPLICATE KEY UPDATE password_hash = VALUES(password_hash), "
            "password_salt = VALUES(password_salt), "
            "debe_cambiar_contrasena = VALUES(debe_cambiar_contrasena), "
            "revision_sesion = VALUES(revision_sesion);"
        )

    lineas.append("")
    lineas.append("-- Catálogos globales")
    for fila in listas:
        lineas.append(
            "INSERT IGNORE INTO listas_globales (tipo, valor) VALUES ("
            + sql_literal(fila["tipo"]) + ", " + sql_literal(fila["valor"]) + ");"
        )

    lineas.append("")
    lineas.append("-- Actividades personales")
    for fila in actividades:
        lineas.append(
            "INSERT IGNORE INTO actividades_personales (username, actividad) VALUES ("
            + sql_literal(fila["username"]) + ", " + sql_literal(fila["actividad"]) + ");"
        )

    lineas.append("")
    lineas.append("-- Configuración por usuario")
    for fila in configuracion:
        lineas.append(
            "INSERT INTO configuracion_usuario (username, clave, valor) VALUES ("
            + sql_literal(fila["username"]) + ", " + sql_literal(fila["clave"]) + ", "
            + sql_literal(fila["valor"])
            + ") ON DUPLICATE KEY UPDATE valor = VALUES(valor);"
        )

    lineas.append("")
    lineas.append("-- Registros activos")
    for fila in registros:
        lineas.append(
            "INSERT INTO registros (id, usuario, tipo_actividad, fecha, dependencia, "
            "solicitante, tipo_solicitud, medio_solicitud, descripcion, cumplido, "
            "fecha_atencion, observaciones, sync_uid, updated_at, borrado, busqueda) VALUES ("
            + ", ".join(
                [
                    sql_literal(fila["id_original"]),
                    sql_literal(fila["usuario"]),
                    sql_literal(fila["tipo_actividad"]),
                    sql_literal(fila["fecha"]),
                    sql_literal(fila["dependencia"]),
                    sql_literal(fila["solicitante"]),
                    sql_literal(fila["tipo_solicitud"]),
                    sql_literal(fila["medio_solicitud"]),
                    sql_literal(fila["descripcion"]),
                    sql_literal(fila["cumplido"]),
                    sql_literal(fila["fecha_atencion"]),
                    sql_literal(fila["observaciones"]),
                    sql_literal(fila["sync_uid"]),
                    sql_literal(fila["updated_at"]),
                    "0",
                    sql_literal(fila["busqueda"]),
                ]
            )
            + ");"
        )

    lineas.append("")
    lineas.append("SET FOREIGN_KEY_CHECKS = 1;")
    DESTINO_SQL.write_text("\n".join(lineas) + "\n", encoding="utf-8")

    print(f"Usuarios: {len(usuarios)}")
    print(f"Catálogos: {len(listas)}")
    print(f"Actividades personales: {len(actividades)}")
    print(f"Configuraciones: {len(configuracion)}")
    print(f"Registros activos: {len(registros)}")
    print(f"JSON: {DESTINO_JSON}")
    print(f"SQL:  {DESTINO_SQL}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
