"""Tope de aclaraciones: que la secre no pregunte en bucle.

Fase 1 (2026-11-28): Bonsai 2.5 hizo tres `clarify` seguidos para el mismo
«el viernes» y topó la tarea. Con `max_seguidas` preguntas sin otra
herramienta en medio, o `max_sesion` en la conversación, la siguiente se
bloquea con un mensaje que le pide decidir con lo que sabe.

`pre_tool_call` de Hermes: `revisar(tool_name, args, session_id)` devuelve
`{"action": "block", ...}` o None. Sin estado fuera del proceso.
"""

from __future__ import annotations

import threading

HERRAMIENTA = "clarify"
MAX_SEGUIDAS = 2
MAX_SESION = 3


class TopeAclaraciones:
    def __init__(self, max_seguidas: int = MAX_SEGUIDAS, max_sesion: int = MAX_SESION) -> None:
        self.max_seguidas = max_seguidas
        self.max_sesion = max_sesion
        self._seguidas: dict[str, int] = {}
        self._total: dict[str, int] = {}
        self._cerrojo = threading.Lock()

    def revisar(self, tool_name: str = "", args=None, session_id=None, **_otros):
        sid = str(session_id or "")
        with self._cerrojo:
            if tool_name != HERRAMIENTA:
                self._seguidas[sid] = 0
                return None
            seguidas, total = self._seguidas.get(sid, 0), self._total.get(sid, 0)
            if seguidas >= self.max_seguidas or total >= self.max_sesion:
                return {"action": "block", "message": (
                    f"Ya has preguntado {total} veces en esta conversación: no vuelvas a preguntar. "
                    "Decide lo razonable con lo que tienes, dilo en la respuesta y deja lo que dependa "
                    "de la persona como pendiente.")}
            self._seguidas[sid] = seguidas + 1
            self._total[sid] = total + 1
            return None
