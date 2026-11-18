"""Genera el token de respaldo y lo escribe en php/config.local.php.

El mismo token se pega en Render, en la variable RESPALDO_TOKEN del servicio
``actividades-app``. No se guarda en Git: config.local.php esta fuera del
repositorio.

Uso:
    python tools/configurar_respaldo.py
"""

import re
import secrets
from pathlib import Path

CONFIG = Path(__file__).resolve().parent.parent / "php" / "config.local.php"


def main():
    if not CONFIG.exists():
        raise SystemExit("No se encontro php/config.local.php")

    texto = CONFIG.read_text(encoding="utf-8")
    existente = re.search(r"'respaldo'\s*=>\s*array\s*\((.*?)\)\s*,", texto, re.S)
    if existente and re.search(r"'token'\s*=>\s*'[^']+'", existente.group(1)):
        print("El token de respaldo ya esta configurado en php/config.local.php")
        print("Si necesita cambiarlo, edite la linea 'token' a mano.")
        return

    token = secrets.token_urlsafe(32)
    bloque = (
        "\n    // Respaldo entre Render (Neon) y esta copia en MySQL.\n"
        "    // El token debe ser el mismo que RESPALDO_TOKEN en Render.\n"
        "    'respaldo' => array(\n"
        "        'url' => 'https://actividad-0c88.onrender.com',\n"
        "        'urls' => array(),\n"
        "        'token' => '%s',\n"
        "        'timeout' => 180,\n"
        "    ),\n"
    ) % token

    cierre = texto.rfind(");")
    if cierre == -1:
        raise SystemExit("php/config.local.php no termina con ');'")

    CONFIG.write_text(texto[:cierre] + bloque + texto[cierre:], encoding="utf-8")

    print("Token generado y guardado en php/config.local.php")
    print("")
    print(token)
    print("")
    print("Copielo en Render > actividades-app > Environment > RESPALDO_TOKEN")


if __name__ == "__main__":
    main()
