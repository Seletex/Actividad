"""Conecta el bot de Telegram con la mesa de ayuda.

Sirve para:

1. Verificar si el token del bot funciona.
2. Descubrir el chat_id de un grupo o de un chat privado.
3. Enviar un mensaje de prueba.
4. Guardar el token y el chat_id en php/config.local.php (con respaldo previo).

Uso recomendado, sin argumentos:

    python tools/telegram_conectar.py

Uso directo:

    python tools/telegram_conectar.py --listar
    python tools/telegram_conectar.py --probar --chat -1001234567890
    python tools/telegram_conectar.py --token NUEVO_TOKEN --listar

El token nunca se muestra completo en pantalla. Si se guarda en
php/config.local.php, primero se crea una copia .bak del archivo.
"""

import argparse
import getpass
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent.parent
CONFIG = BASE_DIR / "php" / "config.local.php"
API = "https://api.telegram.org/bot{token}/{metodo}"


def _utf8():
    for salida in (sys.stdout, sys.stderr):
        try:
            salida.reconfigure(encoding="utf-8")
        except Exception:
            pass


def _texto(valor, limite=120):
    valor = "" if valor is None else str(valor)
    valor = re.sub(r"\s+", " ", valor).strip()
    return valor if len(valor) <= limite else valor[: limite - 1] + "…"


def _limpiar_token(token):
    """Quita espacios y caracteres de control que se cuelan al pegar."""
    return re.sub(r"[\x00-\x1f\x7f]", "", str(token or "")).strip()


def _enmascarar(token):
    token = _limpiar_token(token)
    if len(token) <= 10:
        return "(token corto)"
    return token[:6] + "…" + token[-4:]


def leer_token_archivo(ruta):
    """Lee el token desde un archivo de texto (primera línea no vacía)."""
    try:
        for linea in Path(ruta).read_text(encoding="utf-8-sig").splitlines():
            if linea.strip():
                return _limpiar_token(linea)
    except Exception as error:
        print("No se pudo leer el archivo del token: %s" % _texto(error, 200))
    return ""


def leer_portapapeles():
    """Devuelve el texto que hay ahora en el portapapeles de Windows."""
    intentos = [
        [
            "powershell",
            "-NoProfile",
            "-Command",
            "[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-Clipboard -Raw",
        ],
        ["pwsh", "-NoProfile", "-Command", "Get-Clipboard -Raw"],
    ]
    for comando in intentos:
        try:
            resultado = subprocess.run(
                comando, capture_output=True, timeout=15, check=False
            )
            texto = resultado.stdout.decode("utf-8", "ignore")
            texto = _limpiar_token(texto)
            if texto:
                return texto
        except Exception:
            continue
    try:
        import tkinter

        ventana = tkinter.Tk()
        ventana.withdraw()
        texto = _limpiar_token(ventana.clipboard_get())
        ventana.destroy()
        return texto
    except Exception:
        return ""


FORMATO_TOKEN = re.compile(r"^\d{6,12}:[A-Za-z0-9_-]{20,}$")


def _parece_token(token):
    return bool(FORMATO_TOKEN.match(_limpiar_token(token)))


def leer_config():
    """Devuelve el texto, el token y el chat_id configurados en PHP."""
    if not CONFIG.exists():
        return "", "", ""
    texto = CONFIG.read_text(encoding="utf-8")
    bloque = re.search(
        r"['\"]telegram['\"]\s*=>\s*array\((?P<cuerpo>.*?)\n\s*\),",
        texto,
        re.S,
    )
    if not bloque:
        return texto, "", ""
    cuerpo = bloque.group("cuerpo")
    token = re.search(r"['\"]token['\"]\s*=>\s*['\"]([^'\"]*)['\"]", cuerpo)
    chat = re.search(r"['\"]chat_id['\"]\s*=>\s*['\"]([^'\"]*)['\"]", cuerpo)
    return (
        texto,
        token.group(1) if token else "",
        chat.group(1) if chat else "",
    )


def llamar(token, metodo, parametros=None, post=False):
    """Llama a la API de Telegram sin imprimir nunca la URL con el token."""
    token = _limpiar_token(token)
    url = API.format(token=token, metodo=metodo)
    datos = None
    if parametros:
        if post:
            datos = urllib.parse.urlencode(parametros).encode("utf-8")
        else:
            url += "?" + urllib.parse.urlencode(parametros)
    peticion = urllib.request.Request(url, data=datos, method="POST" if datos else "GET")
    if datos:
        peticion.add_header("Content-Type", "application/x-www-form-urlencoded")
    try:
        with urllib.request.urlopen(peticion, timeout=25) as respuesta:
            return json.loads(respuesta.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        try:
            return json.loads(error.read().decode("utf-8"))
        except Exception:
            return {"ok": False, "description": "HTTP %s" % error.code}
    except Exception as error:
        return {
            "ok": False,
            "description": "%s: %s" % (type(error).__name__, _texto(error, 200)),
        }


def verificar_token(token):
    respuesta = llamar(token, "getMe")
    if respuesta.get("ok"):
        return respuesta["result"]
    motivo = respuesta.get("description") or "Token inválido."
    return {"error": motivo}


def listar_chats(token):
    """Devuelve los chats que aparecen en getUpdates, sin repetirlos."""
    respuesta = llamar(
        token,
        "getUpdates",
        {
            "timeout": 0,
            "limit": 100,
            "allowed_updates": json.dumps(
                ["message", "my_chat_member", "chat_member"]
            ),
        },
    )
    if not respuesta.get("ok"):
        return None, respuesta.get("description") or "No se pudo consultar getUpdates."

    chats = {}
    for actualizacion in respuesta.get("result") or []:
        mensaje = (
            actualizacion.get("message")
            or actualizacion.get("edited_message")
            or actualizacion.get("channel_post")
            or actualizacion.get("my_chat_member")
            or actualizacion.get("chat_member")
        )
        if not mensaje:
            continue
        chat = mensaje.get("chat")
        if not chat or "id" not in chat:
            continue
        chats[str(chat["id"])] = chat
    return list(chats.values()), ""


def describir_chat(chat):
    tipo = chat.get("type", "")
    if tipo == "private":
        nombre = " ".join(
            parte for parte in (chat.get("first_name"), chat.get("last_name")) if parte
        ) or "Chat privado"
    else:
        nombre = chat.get("title") or "Chat sin título"
    usuario = chat.get("username")
    if usuario:
        nombre += " (@%s)" % usuario
    etiquetas = {
        "private": "privado",
        "group": "grupo",
        "supergroup": "supergrupo",
        "channel": "canal",
    }
    return "%s - %s" % (nombre, etiquetas.get(tipo, tipo or "desconocido"))


def elegir_chat(chats):
    if not chats:
        return None
    if len(chats) == 1:
        return chats[0]
    print("\nChats encontrados:")
    for indice, chat in enumerate(chats, 1):
        print("  %d) %s" % (indice, describir_chat(chat)))
    while True:
        try:
            eleccion = input("\nElige el número del chat: ").strip()
        except EOFError:
            return chats[0]
        if eleccion.isdigit() and 1 <= int(eleccion) <= len(chats):
            return chats[int(eleccion) - 1]
        print("Escribe un número de la lista.")


def enviar_prueba(token, chat_id):
    texto = (
        "<b>Prueba de conexión</b>\n"
        "La mesa de ayuda ya puede enviar avisos a este chat.\n"
        "<i>Fecha: %s</i>" % datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    )
    respuesta = llamar(
        token,
        "sendMessage",
        {
            "chat_id": chat_id,
            "text": texto,
            "parse_mode": "HTML",
            "disable_web_page_preview": "false",
        },
        post=True,
    )
    if respuesta.get("ok"):
        return True, respuesta.get("result", {}).get("message_id")
    return False, respuesta.get("description") or "No se pudo enviar."


def _php_texto(valor):
    """Representa un valor como cadena simple de PHP."""
    return "'" + str(valor).replace("\\", "\\\\").replace("'", "\\'") + "'"


def guardar_config(token, chat_id):
    """Actualiza solo el bloque telegram de php/config.local.php."""
    texto, _, _ = leer_config()
    if not texto:
        return False, "No se encontró php/config.local.php."

    bloque = re.search(
        r"(?P<inicio>['\"]telegram['\"]\s*=>\s*array\()(?P<cuerpo>.*?)(?P<fin>\n\s*\),)",
        texto,
        re.S,
    )
    if not bloque:
        return False, "No se encontró el bloque 'telegram' en config.local.php."

    cuerpo = bloque.group("cuerpo")
    cuerpo_nuevo, reemplazos_token = re.subn(
        r"(['\"]token['\"]\s*=>\s*)['\"][^'\"]*['\"]",
        lambda m: m.group(1) + _php_texto(token),
        cuerpo,
        count=1,
    )
    cuerpo_nuevo, reemplazos_chat = re.subn(
        r"(['\"]chat_id['\"]\s*=>\s*)['\"][^'\"]*['\"]",
        lambda m: m.group(1) + _php_texto(str(chat_id)),
        cuerpo_nuevo,
        count=1,
    )
    if reemplazos_token != 1 or reemplazos_chat != 1:
        return False, "No se encontraron las líneas token y chat_id dentro de 'telegram'."

    nuevo = (
        texto[: bloque.start("cuerpo")]
        + cuerpo_nuevo
        + texto[bloque.end("cuerpo") :]
    )
    respaldo = CONFIG.with_suffix(
        CONFIG.suffix + ".bak-" + datetime.now().strftime("%Y%m%d-%H%M%S")
    )
    shutil.copy2(CONFIG, respaldo)
    CONFIG.write_text(nuevo, encoding="utf-8")
    return True, str(respaldo)


def pedir_token():
    """Pide el token sin mostrarlo y cae al portapapeles si el pegado falla."""
    print("\nPega el token nuevo del bot (no se mostrará en pantalla).")
    print("Lo entrega @BotFather en Telegram con /newbot o /token.")
    try:
        token = _limpiar_token(getpass.getpass("Token (Enter vacío = leer portapapeles): "))
    except (EOFError, KeyboardInterrupt):
        token = ""
    if not token:
        print("No se escribió nada. Leyendo el portapapeles…")
        token = leer_portapapeles()
        if not token:
            print(
                "El portapapeles está vacío o la consola no permite pegar.\n"
                "Copia el token en Telegram (BotFather -> API Token -> Copiar)\n"
                "y vuelve a ejecutar este programa."
            )
            return ""
    if not _parece_token(token):
        print(
            "Eso no parece un token de Telegram (debe ser 123456789:ABC...).\n"
            "Revisa que copiaste el token completo y no otra cosa."
        )
        return ""
    return token


def main():
    _utf8()
    analizador = argparse.ArgumentParser(
        description="Verifica el bot de Telegram, obtiene el chat_id y envía una prueba."
    )
    analizador.add_argument(
        "--token",
        help="Token del bot. Si no se indica, se lee de config.local.php.",
    )
    analizador.add_argument(
        "--token-file",
        help="Archivo de texto con el token (primera línea). Evita pegarlo en la consola.",
    )
    analizador.add_argument(
        "--portapapeles",
        "--clipboard",
        dest="portapapeles",
        action="store_true",
        help="Leer el token del portapapeles de Windows, sin pegarlo en la consola.",
    )
    analizador.add_argument("--chat", help="chat_id al que se enviará la prueba.")
    analizador.add_argument(
        "--buscar",
        action="store_true",
        help="Buscar chats aunque ya haya un chat_id guardado.",
    )
    analizador.add_argument(
        "--listar", action="store_true", help="Solo listar los chats encontrados."
    )
    analizador.add_argument(
        "--probar", action="store_true", help="Enviar un mensaje de prueba."
    )
    analizador.add_argument(
        "--guardar",
        action="store_true",
        help="Guardar token y chat_id en php/config.local.php.",
    )
    argumentos = analizador.parse_args()

    _, token_config, chat_config = leer_config()
    if argumentos.portapapeles:
        token = leer_portapapeles()
        if not token:
            print("No se pudo leer el portapapeles o está vacío.")
            print("Copia el token de @BotFather y vuelve a intentar.")
            return 1
        if not _parece_token(token):
            print("El portapapeles no contiene un token de Telegram válido.")
            print("Copia el token completo en @BotFather -> API Token -> Copiar.")
            return 1
    elif argumentos.token_file:
        token = leer_token_archivo(argumentos.token_file)
        if not token:
            return 1
    else:
        token = _limpiar_token(
            argumentos.token or os.environ.get("TELEGRAM_TOKEN") or token_config
        )

    print("Conexión de Telegram - Mesa de Ayuda")
    print("=" * 42)

    # Si se pasan opciones concretas (--listar, --probar, --guardar), no se
    # piden datos a mitad de camino: se informa el error y se sale.
    modo_automatico = bool(
        argumentos.listar or argumentos.probar or argumentos.guardar
    )
    puede_preguntar = sys.stdin.isatty() and not modo_automatico

    if not token:
        if not puede_preguntar:
            print("No hay token configurado. Usa --token o edita php/config.local.php.")
            return 1
        token = pedir_token()
        if not token:
            print("No se escribió ningún token.")
            return 1

    print("Token en uso: %s" % _enmascarar(token))
    token_cambio = token.strip() != (token_config or "").strip()
    bot = verificar_token(token)
    if bot.get("error"):
        print("El token NO funciona: %s" % bot["error"])
        if not puede_preguntar:
            return 1
        print("\nHay que crear un bot nuevo o copiar de nuevo el token desde @BotFather.")
        token = pedir_token()
        if not token:
            return 1
        bot = verificar_token(token)
        if bot.get("error"):
            print("El token nuevo tampoco funciona: %s" % bot["error"])
            return 1

    print(
        "Bot válido: %s (@%s)"
        % (bot.get("first_name", "sin nombre"), bot.get("username", "sin usuario"))
    )

    if argumentos.chat:
        chat_id = str(argumentos.chat).strip()
    elif chat_config and not token_cambio and not (argumentos.buscar or argumentos.listar):
        chat_id = str(chat_config).strip()
        print("\nUsando el chat_id ya guardado: %s" % chat_id)
        print("Si quieres buscar otro chat, ejecuta con --buscar.")
    else:
        print("\nBuscando chats donde está el bot…")
        chats, error = listar_chats(token)
        if error:
            print("No se pudo leer la lista de chats: %s" % error)
            return 1

        intentos = 0
        while not chats and intentos < 3:
            print("No aparecen chats todavía.")
            print("1. Agrega el bot al grupo de la mesa de ayuda.")
            print("2. Envía un mensaje en el grupo, por ejemplo: /start@TuBot")
            if not sys.stdin.isatty():
                return 1
            try:
                respuesta = input(
                    "\nPresiona Enter para buscar de nuevo, o escribe 'salir': "
                ).strip().lower()
            except EOFError:
                return 1
            if respuesta in ("salir", "s", "no", "n"):
                return 1
            print("\nBuscando otra vez…")
            chats, error = listar_chats(token)
            intentos += 1
            if error:
                print("No se pudo leer la lista de chats: %s" % error)
                return 1

        if not chats:
            print(
                "No aparecieron chats. Revisa que el bot esté en el grupo y vuelve a intentar."
            )
            return 1
        if argumentos.listar:
            print("\nChats encontrados:")
            for chat in chats:
                print("  %s  ->  %s" % (chat.get("id"), describir_chat(chat)))
            print("\nCopia el id que corresponda y úsalo con: --probar --chat ID")
            return 0
        elegido = elegir_chat(chats)
        chat_id = str(elegido["id"])
        print("Chat elegido: %s  ->  %s" % (chat_id, describir_chat(elegido)))

    if chat_config and str(chat_config) == str(chat_id):
        print("Ese chat_id ya está guardado en php/config.local.php.")
    else:
        print("Chat_id a configurar: %s" % chat_id)

    if argumentos.listar and not argumentos.probar:
        return 0

    if argumentos.probar or not argumentos.listar:
        print("\nEnviando mensaje de prueba…")
        ok, detalle = enviar_prueba(token, chat_id)
        if ok:
            print("Mensaje enviado correctamente (id %s). Revisa Telegram." % detalle)
        else:
            print("No se pudo enviar: %s" % detalle)
            bajo = str(detalle).lower()
            if "not a member" in bajo or "chat not found" in bajo or "forbidden" in bajo:
                print("Revisa que el bot esté agregado al grupo y vuelve a intentar.")
                print(
                    "Para buscar el chat de nuevo: python tools/telegram_conectar.py --buscar"
                )
            return 1

    guardar = argumentos.guardar
    if not guardar and sys.stdin.isatty():
        try:
            respuesta = input(
                "\n¿Guardar token y chat_id en php/config.local.php? (s/n): "
            ).strip().lower()
        except EOFError:
            respuesta = "n"
        guardar = respuesta in ("s", "si", "sí", "y", "yes")

    if guardar:
        ok, detalle = guardar_config(token, chat_id)
        if ok:
            print("\nGuardado en php/config.local.php")
            print("Respaldo anterior: %s" % detalle)
            print("Falta subir ese archivo a 260MB y configurar Render:")
            print("  Render -> actividades-app -> Environment")
            print("  TELEGRAM_TOKEN = el token del bot")
            print("  TELEGRAM_CHAT_ID = %s" % chat_id)
        else:
            print("\nNo se pudo guardar: %s" % detalle)
            return 1
    else:
        print("\nNo se guardó nada. Si quieres guardarlo después, usa --guardar.")

    print("\nListo. Si el mensaje de prueba llegó, el bot y el chat están bien.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
