#!/usr/bin/env python3
"""Composio falso (v3/v3.1) para la pasada e2e, vía `SECRE_COMPOSIO_URL`.

Lo que usan `lasecre/setup.py` (`secre setup composio/apps`) y
`lasecre/composio.py`. La única clave válida es `CLAVE` (cabecera
`x-api-key`). Gmail y Google Calendar salen ya conectados para el usuario
`default`; `link` devuelve un enlace de consentimiento falso.

`POST /api/v3.1/tools/execute/<slug>`: Google Calendar (`GOOGLECALENDAR_*`)
devuelve hoy un «Dentista» a las 10:00 y una «Cena con Ana» a las 21:00;
Gmail (`GMAIL_*`), dos correos. `GOOGLECALENDAR_CREATE_EVENT` devuelve el
evento creado. Lo demás, `data` vacío.

`GET /e2e/ejecutadas`: cuántas veces se ejecutó cada slug (para comprobar que
una aprobación deshecha no ejecutó nada y una aprobada, una sola vez).

Para el onboarding en directo (pruebas/limpia/onboarding-issues.sh): con
`FALSO_COMPOSIO_SIN=gmail,googlecalendar` esas apps empiezan sin conectar, y
`POST /e2e/conectar/<app>` hace como que la persona aceptó en Google. Con
`FALSO_COMPOSIO_WEB=http://host:puerto`, el enlace de consentimiento es una página de aquí
que acepta sola y vuelve a la app (`callback_url`), para probarlo en el simulador.
"""
from __future__ import annotations

import json
import os
import sys
import threading
from collections import Counter
from datetime import date, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, urlsplit

CLAVE = "clave-falsa-composio"
APPS = ("gmail", "googlecalendar")
_SIN = {a for a in os.environ.get("FALSO_COMPOSIO_SIN", "").split(",") if a}
CONECTADAS = [a for a in APPS if a not in _SIN]
WEB = os.environ.get("FALSO_COMPOSIO_WEB", "").rstrip("/")
EJECUTADAS: Counter = Counter()
_CERROJO = threading.Lock()


def cuenta(app: str) -> dict:
    # Una cuenta conectada con `link` no trae alias.
    alias = None
    return {"id": f"ca_{app}", "status": "ACTIVE", "user_id": "default", "alias": alias,
            "toolkit": {"slug": app}, "auth_config": {"id": f"ac_{app}"}}


def eventos_de_hoy() -> list[dict]:
    hoy, zona = date.today().isoformat(), datetime.now().astimezone().strftime("%z")
    zona = f"{zona[:3]}:{zona[3:]}"
    return [{"id": "ev_dentista", "summary": "Dentista", "status": "confirmed",
             "start": {"dateTime": f"{hoy}T10:00:00{zona}"}, "end": {"dateTime": f"{hoy}T11:00:00{zona}"}},
            {"id": "ev_cena", "summary": "Cena con Ana", "status": "confirmed",
             "start": {"dateTime": f"{hoy}T21:00:00{zona}"}, "end": {"dateTime": f"{hoy}T23:00:00{zona}"}}]


def correos() -> list[dict]:
    return [{"messageId": "m1", "threadId": "t1", "sender": "Ana <ana@example.com>",
             "subject": "Cena del viernes", "messageText": "¿Te va bien a las 21:00?",
             "messageTimestamp": datetime.now().astimezone().isoformat(), "labelIds": ["INBOX", "UNREAD"]},
            {"messageId": "m2", "threadId": "t2", "sender": "Banco <avisos@banco.example>",
             "subject": "Tu extracto de noviembre", "messageText": "Ya está disponible.",
             "messageTimestamp": datetime.now().astimezone().isoformat(), "labelIds": ["INBOX"]}]


def ejecutar(slug: str, datos: dict | None = None) -> dict:
    with _CERROJO:
        EJECUTADAS[slug] += 1
    datos = datos or {}
    if slug == "GOOGLECALENDAR_CREATE_EVENT":
        return {"id": "ev_creado", "summary": datos.get("summary") or "", "status": "confirmed",
                "start": {"dateTime": datos.get("start_datetime") or ""},
                "end": {"dateTime": datos.get("end_datetime") or ""}}
    if slug.startswith("GOOGLECALENDAR_"):
        return {"kind": "calendar#events", "items": eventos_de_hoy()}
    if slug.startswith("GMAIL_"):
        return {"messages": correos(), "resultSizeEstimate": 2}
    return {}


class Manejador(BaseHTTPRequestHandler):
    def log_message(self, formato, *args):
        print("composio:", formato % args, file=sys.stderr, flush=True)

    def _json(self, codigo: int, datos) -> None:
        cuerpo = json.dumps(datos).encode()
        self.send_response(codigo)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.end_headers()
        self.wfile.write(cuerpo)

    def _autorizado(self) -> bool:
        if self.headers.get("x-api-key") == CLAVE:
            return True
        self._json(401, {"error": {"message": "invalid api key"}})
        return False

    def _consentir(self, app: str, volver: str) -> None:
        with _CERROJO:
            if app not in CONECTADAS:
                CONECTADAS.append(app)
        self.send_response(302)
        self.send_header("Location", volver)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        url = urlsplit(self.path)
        consulta = parse_qs(url.query)
        if WEB and url.path.startswith("/e2e/consentir/"):
            self._consentir(url.path.rsplit("/", 1)[1], consulta["volver"][0])
            return
        if not self._autorizado():
            return
        if url.path == "/api/v3.1/auth_configs":
            app = (consulta.get("toolkit_slug") or [None])[0]
            apps = [app] if app else list(APPS)
            self._json(200, {"items": [{"id": f"ac_{a}", "status": "ENABLED", "toolkit": {"slug": a},
                                        "is_composio_managed": True} for a in apps],
                             "next_cursor": None})
        elif url.path == "/api/v3.1/connected_accounts":
            self._json(200, {"items": [cuenta(a) for a in CONECTADAS], "next_cursor": None})
        elif url.path == "/api/v3/org/consumer/project/resolve":
            self._json(200, {"id": "proj_e2e", "name": "naru-e2e"})
        elif url.path == "/e2e/ejecutadas":
            with _CERROJO:
                self._json(200, dict(EJECUTADAS))
        else:
            self._json(404, {"error": {"message": f"no existe {url.path}"}})

    def do_POST(self):
        if not self._autorizado():
            return
        largo = int(self.headers.get("Content-Length") or 0)
        try:
            cuerpo = json.loads(self.rfile.read(largo) or b"{}")
        except ValueError:
            cuerpo = {}
        ruta = urlsplit(self.path).path
        if not cuerpo and ruta.startswith("/api/v3.1/"):   # como el de verdad: con permiso, falta el cuerpo
            self._json(400, {"error": {"slug": "HTTP_BadRequest", "status": 400}})
        elif ruta == "/api/v3.1/auth_configs":
            app = ((cuerpo.get("toolkit") or {}).get("slug")) or "app"
            self._json(201, {"auth_config": {"id": f"ac_{app}"}, "toolkit": {"slug": app}})
        elif ruta == "/api/v3.1/connected_accounts/link":
            app = str(cuerpo.get("auth_config_id") or "ac_app").removeprefix("ac_")
            enlace = (f"{WEB}/e2e/consentir/{app}?volver={quote(str(cuerpo.get('callback_url') or ''), safe='')}"
                      if WEB else "https://connect.composio.invalid/link/e2e")
            self._json(201, {"redirect_url": enlace,
                             "connected_account_id": "ca_nueva"})
        elif ruta == "/api/v3/org/consumer/project/resolve":
            self._json(200, {"id": "proj_e2e", "name": "naru-e2e"})
        elif ruta.startswith("/e2e/conectar/") and ruta.rsplit("/", 1)[1] in APPS:
            app = ruta.rsplit("/", 1)[1]
            with _CERROJO:
                if app not in CONECTADAS:
                    CONECTADAS.append(app)
            self._json(200, {"ok": True, "conectadas": list(CONECTADAS)})
        elif ruta.startswith("/api/v3.1/tools/execute/"):
            slug = ruta.rsplit("/", 1)[1]
            argumentos = cuerpo.get("arguments") or cuerpo.get("input") or {}
            self._json(200, {"successful": True, "data": ejecutar(slug, argumentos), "error": None})
        else:
            self._json(404, {"error": {"message": f"no existe {ruta}"}})


if __name__ == "__main__":
    puerto = int(sys.argv[1]) if len(sys.argv) > 1 else 8598
    ThreadingHTTPServer(("127.0.0.1", puerto), Manejador).serve_forever()
