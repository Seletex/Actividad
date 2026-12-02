"""Prueba de humo para la mesa de ayuda en Render.

Crea una solicitud de prueba en /ticket usando el flujo real (GET + CSRF + POST).
Uso:
    python tools/probar_mesa_ayuda_render.py https://tu-servicio.onrender.com

Notas:
- Crea un ticket REAL en la base de datos configurada por ese servicio.
- Marque la solicitud como PRUEBA y avise al administrador antes de ejecutarla.
- Si las notificaciones están activas, puede enviarse correo.
"""

from __future__ import annotations

import argparse
import re
import sys

try:
    import requests
except Exception:  # pragma: no cover
    print("Falta la dependencia 'requests'. Instale con: pip install requests")
    sys.exit(2)


def extraer_csrf(html: str) -> str | None:
    m = re.search(r'name=["\']csrf_token["\']\s+value=["\']([^"\']+)["\']', html)
    return m.group(1) if m else None


def extraer_error(html: str) -> str | None:
    m = re.search(r'alert-danger[^>]*>(.*?)</div>', html, re.S | re.I)
    if not m:
        return None
    texto = re.sub(r"<[^>]+>", " ", m.group(1))
    texto = re.sub(r"\s+", " ", texto).strip()
    return texto or None


def main() -> int:
    parser = argparse.ArgumentParser(description="Prueba de solicitud de mesa de ayuda en Render")
    parser.add_argument("base_url", help="URL base del servicio, ej: https://actividad-0c88.onrender.com")
    parser.add_argument("--dependencia", default="OFICINA DE SISTEMAS")
    parser.add_argument("--solicitante", default="PRUEBA - NO ATENDER")
    parser.add_argument("--tipo", default="Software", help="Uno de: Impresora, Scanner, No prende el equipo, Software, Aplicativos, Red (Internet o carpetas compartidas)")
    parser.add_argument("--prioridad", default="Baja", choices=["Baja", "Media", "Alta", "Alta interna - Hacienda", "Alta interna - Despacho Alcaldesa", "Alta interna - Reunión"])
    parser.add_argument("--telefono", default="")
    parser.add_argument("--correo", default="")
    parser.add_argument(
        "--descripcion",
        default="[PRUEBA AUTOMATICA] Solicitud de verificación de Render. Puede cerrarla/resolverla.",
    )
    parser.add_argument("--timeout", type=int, default=60, help="Segundos de espera (Render puede tardar en despertar)")
    args = parser.parse_args()

    base = args.base_url.rstrip("/")
    url = f"{base}/ticket"

    s = requests.Session()
    s.headers.update({"User-Agent": "PruebaMesaAyudaRender/1.0"})

    print(f"1) Consultando {url} ...")
    r = s.get(url, timeout=args.timeout)
    print(f"   HTTP GET: {r.status_code}")
    r.raise_for_status()

    csrf = extraer_csrf(r.text)
    if not csrf:
        print("ERROR: No se encontró csrf_token en la página /ticket.")
        print("Revise que la URL sea correcta y que el servicio esté desplegado.")
        return 1

    payload = {
        "accion": "crear_ticket",
        "csrf_token": csrf,
        "dependencia": args.dependencia,
        "solicitante": args.solicitante,
        "tipo_solicitud": args.tipo,
        "prioridad": args.prioridad,
        "telefono": args.telefono,
        "correo": args.correo,
        "descripcion": args.descripcion,
    }

    print("2) Enviando solicitud de prueba...")
    r2 = s.post(url, data=payload, timeout=args.timeout, allow_redirects=True)
    print(f"   HTTP POST: {r2.status_code}")
    r2.raise_for_status()

    radicado = re.search(r"TK-\d{6}-\d{4}", r2.text)
    error = extraer_error(r2.text)

    if radicado:
        print(f"OK: Ticket creado. Radicado: {radicado.group(0)}")
        print(f"Consulta: {base}/ticket?radicado={radicado.group(0)}")
        return 0

    if error:
        print(f"ERROR: El portal respondió con error: {error}")
        return 1

    print("AVISO: No se detectó radicado ni error claro en la respuesta.")
    print("Revise manualmente la mesa de ayuda o los logs de Render.")
    return 3


if __name__ == "__main__":
    raise SystemExit(main())
