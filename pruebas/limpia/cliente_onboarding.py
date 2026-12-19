#!/usr/bin/env python3
"""Hace de app contra el enlace del contenedor (pruebas/limpia/onboarding-issues.sh).

    cliente_onboarding.py <orden> [args]   # con LASECRE_TOKEN (el del dispositivo emparejado)

Órdenes: get <ruta> | post <ruta> <json> | put <ruta> <json> | emparejar <código> |
sse-espera <evento> <segundos> <orden-al-abrir…>   (abre el SSE, lanza la orden y espera el evento)

Imprime una línea JSON: {"codigo": …, "datos": …}.
"""

from __future__ import annotations

import http.client
import json
import os
import subprocess
import sys
import time

BASE = ("127.0.0.1", 8649)


def pedir(metodo: str, ruta: str, cuerpo=None) -> tuple[int, object]:
    c = http.client.HTTPConnection(*BASE, timeout=30)
    cab = {"Accept": "application/json", "X-Lasecre-Api": "1"}
    token = os.environ.get("LASECRE_TOKEN")
    if token:
        cab["Authorization"] = f"Bearer {token}"
    datos = None
    if cuerpo is not None:
        datos = json.dumps(cuerpo).encode()
        cab["Content-Type"] = "application/json"
    c.request(metodo, ruta, body=datos, headers=cab)
    r = c.getresponse()
    texto = r.read().decode()
    c.close()
    try:
        return r.status, json.loads(texto)
    except ValueError:
        return r.status, texto


def sse_espera(evento: str, segundos: float, orden: list[str]) -> dict:
    c = http.client.HTTPConnection(*BASE, timeout=segundos + 5)
    c.request("GET", "/api/chat/eventos", headers={"Authorization": f"Bearer {os.environ['LASECRE_TOKEN']}"})
    r = c.getresponse()
    if r.status != 200:
        return {"codigo": r.status}
    r.fp.readline()  # el primer ping: el SSE ya está abierto
    inicio = time.monotonic()
    subprocess.run(orden, check=False, capture_output=True)
    actual = None
    while time.monotonic() - inicio < segundos:
        linea = r.fp.readline().decode().strip()
        if linea.startswith("event: "):
            actual = linea[7:]
        elif linea.startswith("data: ") and actual == evento:
            return {"codigo": 200, "datos": json.loads(linea[6:]), "segundos": round(time.monotonic() - inicio, 1)}
    return {"codigo": 408, "datos": None}


def main(argv: list[str]) -> int:
    orden = argv[0]
    if orden == "get":
        codigo, datos = pedir("GET", argv[1])
    elif orden in ("post", "put"):
        codigo, datos = pedir(orden.upper(), argv[1], json.loads(argv[2]) if len(argv) > 2 else {})
    elif orden == "emparejar":
        codigo, datos = pedir("POST", "/api/emparejar", {"codigo": argv[1], "nombre": "iPhone de prueba",
                                                         "plataforma": "ios"})
    elif orden == "sse-espera":
        print(json.dumps(sse_espera(argv[1], float(argv[2]), argv[3:]), ensure_ascii=False))
        return 0
    else:
        print(__doc__, file=sys.stderr)
        return 2
    print(json.dumps({"codigo": codigo, "datos": datos}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
