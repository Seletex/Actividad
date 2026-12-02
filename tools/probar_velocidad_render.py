"""Prueba simple de velocidad para el servicio en Render.

Mide tiempos de respuesta (solo GET, sin crear datos).
Uso:
    python tools/probar_velocidad_render.py https://tu-servicio.onrender.com

Recomendaciones:
- En Render (plan gratuito), la primera petición puede ser lenta por "arranque en frío".
- Ejecute pocas repeticiones (5 por defecto) para no sobrecargar el servicio.
- No mide POST /ticket porque crearía tickets reales.
"""

from __future__ import annotations

import argparse
import statistics
import sys
import time

try:
    import requests
except Exception:  # pragma: no cover
    print("Falta la dependencia 'requests'. Instale con: pip install requests")
    sys.exit(2)


def medir(sesion: requests.Session, url: str, n: int, timeout: int):
    tiempos = []
    codigos = []
    for i in range(n):
        inicio = time.perf_counter()
        try:
            r = sesion.get(url, timeout=timeout, allow_redirects=True)
            dt_ms = (time.perf_counter() - inicio) * 1000
            tiempos.append(dt_ms)
            codigos.append(r.status_code)
            print(f"  {i + 1}/{n}: {dt_ms:.0f} ms - HTTP {r.status_code}")
        except Exception as e:
            dt_ms = (time.perf_counter() - inicio) * 1000
            tiempos.append(dt_ms)
            codigos.append("ERR")
            print(f"  {i + 1}/{n}: {dt_ms:.0f} ms - ERROR: {e}")
    return tiempos, codigos


def resumen(nombre: str, tiempos: list[float], codigos: list):
    ok = [t for t, c in zip(tiempos, codigos) if isinstance(c, int) and 200 <= c < 400]
    print(f"\n== {nombre} ==")
    print(f"Respuestas: {codigos}")
    if ok:
        promedio = statistics.mean(ok)
        print(f"Min: {min(ok):.0f} ms | Promedio: {promedio:.0f} ms | Max: {max(ok):.0f} ms")
        if len(ok) > 1:
            calientes = ok[1:]
            print(f"Promedio sin 1ra petición (caliente): {statistics.mean(calientes):.0f} ms")
        if tiempos and ok and tiempos[0] > promedio * 1.5 and isinstance(codigos[0], int):
            print("Nota: la primera petición fue más lenta; posible arranque en frío de Render.")
    else:
        print("Sin respuestas exitosas.")


def main() -> int:
    parser = argparse.ArgumentParser(description="Prueba simple de velocidad en Render (GET)")
    parser.add_argument("base_url", help="URL base, ej: https://actividad-0c88.onrender.com")
    parser.add_argument("--repeticiones", "-n", type=int, default=5, help="Peticiones por ruta (default: 5)")
    parser.add_argument("--timeout", type=int, default=90, help="Timeout en segundos (default: 90)")
    parser.add_argument(
        "--endpoints",
        default="/salud,/ticket,/",
        help="Rutas GET separadas por coma (default: /salud,/ticket,/)",
    )
    args = parser.parse_args()

    base = args.base_url.rstrip("/")
    rutas = [r.strip() for r in args.endpoints.split(",") if r.strip()]
    rutas = [r if r.startswith("/") else "/" + r for r in rutas]

    sesion = requests.Session()
    sesion.headers.update({"User-Agent": "PruebaVelocidadRender/1.0"})

    print(f"Probando {base}")
    print(f"Repeticiones por ruta: {args.repeticiones} | Timeout: {args.timeout}s")
    print("Nota: en Render gratuito la primera petición puede tardar por arranque en frío.\n")

    for ruta in rutas:
        url = base + ruta
        print(f"-- {url}")
        tiempos, codigos = medir(sesion, url, args.repeticiones, args.timeout)
        resumen(url, tiempos, codigos)
        print()

    print("Interpretación rápida:")
    print("- Primera petición muy alta y las demás bajas: normal en arranque en frío.")
    print("- Todas altas (>3000 ms): revisar plan/recursos de Render, tamaño de respuesta o BD.")
    print("- Errores/timeouts: revisar logs de Render y estado del servicio.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
