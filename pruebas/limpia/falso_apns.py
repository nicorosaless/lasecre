#!/usr/bin/env python3
"""APNs falso para el escáner (pruebas/limpia/escaner.sh): acepta cualquier envío
y apunta en un fichero lo que llegó, sin la firma del JWT ni el texto cifrado.

    falso_apns.py <puerto> <registro.jsonl>

Por cada `POST /3/device/<token>` escribe una línea JSON: token, cabeceras
`apns-*`, la cabecera y los datos del JWT (kid, alg, iss, iat), las claves del
cuerpo y si trae `e` (lo cifrado). Contesta 200 como APNs.
"""

from __future__ import annotations

import base64
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def _parte(texto: str) -> dict:
    try:
        return json.loads(base64.urlsafe_b64decode(texto + "=" * (-len(texto) % 4)))
    except ValueError:
        return {}


class Manejador(BaseHTTPRequestHandler):
    registro = ""

    def do_POST(self) -> None:  # noqa: N802
        largo = int(self.headers.get("Content-Length") or 0)
        cuerpo = self.rfile.read(largo)
        jwt = (self.headers.get("authorization") or "").removeprefix("bearer ").strip()
        trozos = jwt.split(".")
        try:
            datos = json.loads(cuerpo or b"{}")
        except ValueError:
            datos = {}
        linea = {"ruta": self.path, "token": self.path.rsplit("/", 1)[-1],
                 "cabeceras": {k.lower(): v for k, v in self.headers.items() if k.lower().startswith("apns-")},
                 "jwt_cabecera": _parte(trozos[0]) if len(trozos) == 3 else {},
                 "jwt_datos": _parte(trozos[1]) if len(trozos) == 3 else {},
                 "firma_bytes": len(base64.urlsafe_b64decode(trozos[2] + "==")) if len(trozos) == 3 else 0,
                 "claves": sorted(datos) if isinstance(datos, dict) else [],
                 "cifrado": isinstance(datos, dict) and bool(datos.get("e"))}
        with open(self.registro, "a", encoding="utf-8") as f:
            f.write(json.dumps(linea) + "\n")
        self.send_response(200)
        self.send_header("apns-id", "00000000-0000-0000-0000-000000000000")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *_args) -> None:
        pass


if __name__ == "__main__":
    Manejador.registro = sys.argv[2]
    ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), Manejador).serve_forever()
