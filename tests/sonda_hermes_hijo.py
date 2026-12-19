"""Sonda para el Python de Hermes: ¿disparan los `pre_tool_call` del plugin dentro de un hijo?

    ~/.hermes/hermes-agent/venv/bin/python -I tests/sonda_hermes_hijo.py <repo> <hermes>

La lanza `tests/test_plugin.py` (fase 9). Carga el plugin como Hermes, sin
propietario y con estado en un directorio temporal, pone sus `pre_tool_call`
en el `PluginManager` real y pide el veredicto por `resolve_pre_tool_block`,
la misma función que usan todos los caminos de Hermes que ejecutan una
herramienta (`agent/tool_executor.py`, `agent/agent_runtime_helpers.py`,
`model_tools.py`). Lo hace fuera de un hijo, dentro de
`delegated_child_context` (como `tools/delegate_tool.py` corre al hijo) y en
un hilo con `propagate_context_to_thread` (como `tool_executor` reparte las
herramientas en paralelo). Imprime una línea `SONDA{json}` con el bloqueo y
lo que devolvió cada gancho. No toca el perfil vivo ni la red.
"""
from __future__ import annotations

import importlib.util
import json
import os
import sys
import tempfile
import threading
from pathlib import Path

ENVIO = {"command": "composio execute GMAIL_SEND_EMAIL -d '{\"recipient_email\": \"a@b.example\"}'"}
CASOS = (("terminal", ENVIO), ("read_file", {"path": "/tmp/x"}),
         ("mcp__secretaria__lanzar_hilo", {}), ("mcp__cua__click", {}))


class Ctx:
    def __init__(self) -> None:
        self.hooks: dict[str, list] = {}

    def register_hook(self, nombre, callback) -> None:
        self.hooks.setdefault(nombre, []).append(callback)

    def __getattr__(self, _nombre):
        return lambda *_a, **_k: None


def main() -> None:
    repo, hermes = Path(sys.argv[1]), Path(sys.argv[2])
    sys.path[:0] = [str(hermes), str(repo)]
    tmp = Path(tempfile.mkdtemp(prefix="sonda-hijo-"))
    (tmp / "home").mkdir()
    os.environ.update(HERMES_HOME=str(tmp / "home"), SECRETARIA_RAIZ_ESTADO=str(tmp / "estado"),
                      SECRETARIA_RAIZ_UPC=str(tmp / "upc"))
    for clave in ("SECRETARIA_PROPIETARIO", "TELEGRAM_ALLOWED_USERS"):
        os.environ.pop(clave, None)

    spec = importlib.util.spec_from_file_location("secretaria_upc_plugin",
                                                  repo / "plugin/lasecre/__init__.py")
    plugin = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(plugin)
    ctx = Ctx()
    plugin.register(ctx)

    from agent.delegation_context import delegated_child_context
    from hermes_cli.plugins import get_plugin_manager, resolve_pre_tool_block
    from tools.thread_context import propagate_context_to_thread

    visto: list = []

    def grabar(callback):
        clase = type(getattr(callback, "__self__", None)).__name__

        def envuelto(**kw):
            veredicto = callback(**kw)
            visto.append([clase, (veredicto or {}).get("action")])
            return veredicto
        return envuelto

    get_plugin_manager()._hooks["pre_tool_call"] = [grabar(cb) for cb in ctx.hooks["pre_tool_call"]]

    def caso(nombre, args) -> dict:
        del visto[:]
        return {"bloqueo": resolve_pre_tool_block(nombre, args, session_id="sesion"), "hooks": list(visto)}

    salida = {"padre": {n: caso(n, a) for n, a in CASOS}, "hijo": {}}

    def hijo() -> None:
        with delegated_child_context("hijo-1"):
            salida["hijo"].update({n: caso(n, a) for n, a in CASOS})
            hilo = threading.Thread(target=propagate_context_to_thread(
                lambda: salida["hijo"].update(hilo=caso("mcp__cua__click", {}))))
            hilo.start()
            hilo.join()

    hilo = threading.Thread(target=hijo)
    hilo.start()
    hilo.join()
    print("SONDA" + json.dumps(salida, ensure_ascii=False), flush=True)
    os._exit(0)  # hilos del plugin: no esperar a que acaben


if __name__ == "__main__":
    main()
