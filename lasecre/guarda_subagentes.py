"""Un subagente de la secre solo lee (fase 9 de `docs/plan-secre-una/plan.md`).

La secre reparte con `delegate_task` de Hermes las lecturas anchas: tres o
más consultas independientes que no caben en sus 15 llamadas. Hermes no deja
estrechar desde la config las herramientas de un hijo: el `delegate_task`
que ve el modelo no lleva `toolsets` y el hijo hereda todos los toolsets del
padre salvo `delegation`, `clarify`, `memory`, `send_message` y `cronjob`
(`tools/delegate_tool.py`, `DELEGATE_BLOCKED_TOOLS` y `_build_child_agent`).
Un hijo tendría `terminal`, `cua`, `lanzar_hilo` o `calendario_borrar`.

Esta guarda lo cierra en el `pre_tool_call` del plugin, que Hermes dispara
también dentro de un hijo: los hooks son del proceso y el hijo ejecuta sus
herramientas por el mismo `resolve_pre_tool_block`. Dentro de un hijo pasa
solo lo de `LECTURAS`, con lista blanca: una herramienta nueva queda fuera
hasta que alguien la añada. Fuera de un hijo no hace nada.

Lo que queda fuera aunque lea, y por qué:

- las herramientas de navegador de los módulos y todo `cua`: comparten
  la pestaña o la pantalla, y tres hijos a la vez se pisarían
  (`docs/minibench/informe.md`, 2026-11-18).
- `descargar_fichero`: escribe en disco.
- `terminal`, `process`, `execute_code`: con ellas se hace cualquier cosa.
- `t3_pending_request` y `t3_queue`: leen y también responden o cancelan.

Cómo sabe que está en un hijo lo decide quien la crea (`en_subagente`); el
plugin mira la variable de contexto de Hermes. Además se apunta las sesiones
de los hijos que anuncia `subagent_start`, por si esa variable desapareciera
en una versión nueva de Hermes.
"""
from __future__ import annotations

import threading
from typing import Callable

# Herramientas de Hermes que solo leen.
_HERMES = ("read_file", "search_files", "web_search", "web_extract")

# Del MCP `secretaria`: correo, calendario, Todoist, memoria, casos, los hilos
# de T3 en lectura y lo que los módulos declaran `solo_lectura`.
_SECRETARIA = (
    "consultar_calendario", "calendario_buscar", "todoist_tareas",
    "correo_buscar", "correo_leer",
    "memoria_buscar", "memoria_leer",
    "casos_buscar", "casos_leer",
)

# Del MCP `t3`: solo lo que no cambia nada.
_T3 = ("t3_environment_read", "orchestrator_capabilities")

LECTURAS = frozenset(
    _HERMES
    + tuple(f"mcp__secretaria__{n}" for n in _SECRETARIA)
    + tuple(f"mcp__t3__{n}" for n in _T3)
)


def motivo(herramienta: str) -> str | None:
    """None si un subagente puede usarla; si no, lo que leerá el hijo."""
    from lasecre import modulo

    if herramienta in LECTURAS or herramienta in {f"mcp__secretaria__{n}" for n in modulo.union("solo_lectura")}:
        return None
    return (f"{herramienta} no está disponible en un subagente: los subagentes de la secre "
            "solo leen (web, ficheros, correo, calendario, casos, hilos de T3 y las consultas "
            "de solo lectura de los módulos). No lo intentes por otro camino: devuelve lo que has averiguado y di qué "
            "haría falta hacer; lo decide la secre.")


class GuardaSubagentes:
    """`pre_tool_call`: dentro de un hijo, solo `LECTURAS`."""

    def __init__(self, en_subagente: Callable[[], bool] | None = None) -> None:
        self.en_subagente = en_subagente or (lambda: False)
        self._hijos: set[str] = set()
        self._cerrojo = threading.Lock()

    def al_empezar_hijo(self, child_session_id=None, **_otros) -> None:
        """`subagent_start`: apunta la sesión del hijo."""
        if child_session_id:
            with self._cerrojo:
                self._hijos.add(str(child_session_id))

    def al_acabar_hijo(self, child_session_id=None, **_otros) -> None:
        """`subagent_stop`: el hijo ya no ejecuta nada."""
        if child_session_id:
            with self._cerrojo:
                self._hijos.discard(str(child_session_id))

    def es_hijo(self, session_id=None) -> bool:
        try:
            if self.en_subagente():
                return True
        except Exception:  # noqa: BLE001 — sin la variable, queda el registro de sesiones
            pass
        if not session_id:
            return False
        with self._cerrojo:
            return str(session_id) in self._hijos

    def revisar(self, tool_name: str = "", args=None, session_id=None, **_otros):
        if not self.es_hijo(session_id):
            return None
        razon = motivo(tool_name or "")
        return None if razon is None else {"action": "block", "message": razon}
