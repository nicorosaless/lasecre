"""Utillaje compartido por los tests del carril E: un cua-driver de mentira.

Vive fuera de `conftest.py` porque también lo usa el test que arranca el
servidor MCP como subproceso de verdad: allí el stub tiene que ser un fichero
ejecutable en disco, no una fixture.
"""

from __future__ import annotations

import base64
import json
import os
import stat
from pathlib import Path

# --- Datos ficticios (docs/proyecto-abierto/plan.md, sección 1.2) ----------
# Ningún test lleva el id de Telegram, el correo, el teléfono ni el host de una
# persona real. Estos valores son inventados y estables: si un test necesita
# un dueño, una cuenta o un host, los saca de aquí.
ID_TELEGRAM_FALSO = 4242424242
ID_TELEGRAM_OTRO = 99
CORREO_PERSONAL_FALSO = "duena@example.test"
CORREO_ESTUDIOS_FALSO = "estudiante@example.test"
HOST_FALSO = "secre-demo.example.test"

PNG_FALSO = b"\x89PNG\r\n\x1a\n" + b"pixeles de mentira" * 4

VENTANAS = {
    "windows": [
        {
            "app_name": "Google-chrome",
            "pid": 4242,
            "window_id": 50331652,
            "title": "Raco — La meva intranet - Google Chrome",
            "is_on_screen": True,
            "z_index": 2,
        }
    ]
}

RESPUESTAS_NORMALES = {
    "list_windows": VENTANAS,
    "bring_to_front": {"platform": "linux", "window_id": 50331652},
    "click": {"delivery": {"mode": "background"}, "effect": "unverifiable"},
    "type_text": {"delivery": {"mode": "background"}, "effect": "unverifiable"},
    "press_key": {"delivery": {"mode": "background"}, "effect": "unverifiable"},
    "get_window_state": {
        "elements": [{"role": "entry", "label": "Código", "element_token": "s1:3",
                      "in_web_content": True}],
        "screenshot_png_b64": base64.b64encode(PNG_FALSO).decode(),
        "screenshot_mime_type": "image/png",
        "screenshot_width": 630,
        "screenshot_height": 440,
    },
}

# Un `cua-driver mcp` de mentira: JSON-RPC por stdio, como el de verdad. Registra
# cada `tools/call` con su argv y sus argumentos (que llegan por stdin) y
# devuelve la captura como contenido `image`.
_STUB = """#!/usr/bin/env python3
import json, os, sys

respuestas = json.loads(os.environ["STUB_RESPUESTAS"])
for linea in sys.stdin:
    msg = json.loads(linea)
    if msg.get("method") == "initialize":
        print(json.dumps({"jsonrpc": "2.0", "id": msg["id"], "result": {}}), flush=True)
    elif msg.get("method") == "tools/call":
        herramienta = msg["params"]["name"]
        args = msg["params"].get("arguments", {})
        with open(os.environ["STUB_REGISTRO"], "a") as fh:
            fh.write(json.dumps({"tool": herramienta, "argv": sys.argv[1:], "stdin": json.dumps(args)}) + "\\n")
        r = dict(respuestas.get(herramienta, {}))
        contenido = [{"type": "text", "text": "ok"}]
        if "screenshot_png_b64" in r:
            contenido.append({"type": "image", "mimeType": "image/png", "data": r.pop("screenshot_png_b64")})
        print(json.dumps({"jsonrpc": "2.0", "id": msg["id"],
                          "result": {"content": contenido, "structuredContent": r}}), flush=True)
"""


def instalar_stub(
    tmp_path: Path, respuestas: dict | None = None
) -> tuple[Path, Path, dict[str, str]]:
    """Escribe el stub y devuelve (binario, registro, variables de entorno)."""
    stub = tmp_path / "cua-driver-falso"
    registro = tmp_path / "cua-llamadas.jsonl"
    stub.write_text(_STUB, encoding="utf-8")
    stub.chmod(stub.stat().st_mode | stat.S_IEXEC)
    entorno = {
        "STUB_RESPUESTAS": json.dumps(respuestas or RESPUESTAS_NORMALES),
        "STUB_REGISTRO": str(registro),
        "SECRETARIA_CUA_DRIVER": str(stub),
    }
    return stub, registro, entorno


def llamadas_cua(registro: Path) -> list[dict]:
    if not registro.exists():
        return []
    return [json.loads(l) for l in registro.read_text().splitlines() if l.strip()]


def tecleado(registro: Path) -> list[str]:
    """Lo que el stub recibió como `type_text`. La prueba de que se tecleó."""
    return [
        json.loads(c["stdin"]).get("text", "")
        for c in llamadas_cua(registro)
        if c["tool"] == "type_text"
    ]


def entorno_del_perfil(tmp_path: Path, propietario: int = 7, intervalo: str = "0.02") -> dict:
    """Variables que aíslan un Servicio de $HOME por completo."""
    _stub, registro, entorno = instalar_stub(tmp_path)
    entorno.update(
        {
            "SECRETARIA_RAIZ_ESTADO": str(tmp_path / "estado"),
            "SECRETARIA_RAIZ_UPC": str(tmp_path / "upc"),
            "SECRETARIA_PROPIETARIO": str(propietario),
            "SECRETARIA_INTERVALO_SONDEO": intervalo,
        }
    )
    entorno["STUB_REGISTRO"] = str(registro)
    return entorno


def entorno_completo(extra: dict[str, str]) -> dict[str, str]:
    """`os.environ` + `extra`, sin nada de Telegram heredado del proceso."""
    entorno = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith("TELEGRAM_") and not k.startswith("SECRETARIA_")
    }
    entorno.update(extra)
    return entorno


class ClarifyGatewayFalso:
    """Doble de `tools.clarify_gateway` con el ciclo de vida de verdad.

    El detalle que importa, y que un doble ingenuo se salta:
    `resolve_gateway_clarify` (clarify_gateway.py:164-176) **no borra** la
    entrada, solo le pone la respuesta y despierta el evento. Quien la saca del
    índice es `wait_for_response` o `clear_session`. Si nadie las llama, la
    sesión se queda con un clarify pendiente para siempre y a partir de ahí
    todo mensaje de la persona lo absorbe el gateway (run.py:14596-14640).
    """

    def __init__(self) -> None:
        self.entradas: dict[str, dict] = {}
        self.indice: dict[str, list[str]] = {}
        self.registrados: list[tuple] = []
        self.resueltos: list[tuple] = []
        self.limpiados: list[str] = []

    def register(self, clarify_id, session_key, question, choices, multi_select=False):
        entrada = {
            "clarify_id": clarify_id,
            "session_key": session_key,
            "question": question,
            "response": None,
            "awaiting_text": not bool(choices),
        }
        self.entradas[clarify_id] = entrada
        self.indice.setdefault(session_key, []).append(clarify_id)
        self.registrados.append((clarify_id, session_key, question))
        return entrada

    def get_pending_for_session(self, session_key, include_choice_prompts=False):
        for clarify_id in self.indice.get(session_key, []):
            entrada = self.entradas.get(clarify_id)
            if entrada is not None:
                return entrada
        return None

    def has_pending(self, session_key):
        return self.get_pending_for_session(session_key) is not None

    def resolve_gateway_clarify(self, clarify_id, response):
        entrada = self.entradas.get(clarify_id)
        if entrada is None:
            return False
        entrada["response"] = response  # NO se borra: es el bug que se prueba
        return True

    def resolve_text_response_for_session(self, session_key, response):
        entrada = self.get_pending_for_session(session_key, include_choice_prompts=True)
        if entrada is None:
            return False
        self.resueltos.append((session_key, response))
        return self.resolve_gateway_clarify(entrada["clarify_id"], response)

    def clear_session(self, session_key):
        ids = self.indice.pop(session_key, [])
        for clarify_id in ids:
            self.entradas.pop(clarify_id, None)
        self.limpiados.append(session_key)
        return len(ids)


def abrir_tarea(almacen, descripcion: str, ahora) -> dict:
    """La tarea del turno, trabajando, como la abre el plugin en cada mensaje de
    la persona (`papeleo.Papeleo.empezar_turno`). Era la herramienta `tarea_iniciar`,
    que salió del catálogo (plan de reducción, paso 3)."""
    from lasecre.estados import Estado, Razon

    tarea = almacen.crear_tarea(descripcion, ahora)
    tarea = almacen.transicionar(tarea.id, Estado.TRABAJANDO, Razon.INICIO, ahora)
    return {"ok": True, "id": tarea.id, "estado": tarea.estado.value}
