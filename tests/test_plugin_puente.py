"""Con el transporte diferido, las guardas del plugin ven siempre la tool real, también
cuando el modelo la llama por el puente `mcp__secretaria__usar_herramienta`."""
from __future__ import annotations

import importlib.util
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

from lasecre import puente as pu

PLUGIN = Path(__file__).resolve().parents[1] / "plugin" / "lasecre" / "__init__.py"
DUENO = 4242


@pytest.fixture
def modulo():
    spec = importlib.util.spec_from_file_location("secretaria_upc_plugin_puente", PLUGIN)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _por_puente(nombre: str, args: dict) -> dict:
    return {"tool_name": pu.PUENTE_MCP, "args": {"nombre": nombre, "argumentos": args}}


def _directo(nombre: str, args: dict) -> dict:
    return {"tool_name": pu.PREFIJO_MCP + nombre, "args": args}


def test_el_envoltorio_pasa_la_tool_real_y_deja_lo_demas(modulo):
    vistos = []
    cb = modulo._con_nombre_real(lambda **kw: vistos.append((kw["tool_name"], kw["args"], kw["session_id"])) or "r")
    assert cb(**_por_puente("todoist_borrar", {"id": 1}), session_id="s") == "r"
    cb(tool_name="terminal", args={"command": "ls"}, session_id="s")
    cb(tool_name=pu.PUENTE_MCP, args={"argumentos": {}}, session_id="s")  # sin nombre: tal cual
    assert vistos == [("mcp__secretaria__todoist_borrar", {"id": 1}, "s"), ("terminal", {"command": "ls"}, "s"),
                      (pu.PUENTE_MCP, {"argumentos": {}}, "s")]
    assert modulo._con_nombre_real(cb) is cb  # no se envuelve dos veces


class Ctx:
    def __init__(self):
        self.hooks, self.otros = [], []

    def register_hook(self, nombre, cb):
        self.hooks.append((nombre, cb))

    def register_middleware(self, tipo, cb):
        self.otros.append(("middleware:" + tipo, cb))


def test_el_ctx_envuelve_todos_los_hooks_de_tool_y_solo_esos(modulo):
    ctx = Ctx()
    envuelto = modulo._CtxConNombreReal(ctx)
    for nombre in ("pre_tool_call", "post_tool_call", "transform_tool_result", "pre_llm_call"):
        envuelto.register_hook(nombre, lambda **kw: kw["tool_name"] if "tool_name" in kw else None)
    envuelto.register_middleware("llm_request", print)
    envuelto_por = {n: getattr(cb, "_nombre_real", False) for n, cb in ctx.hooks}
    assert envuelto_por == {"pre_tool_call": True, "post_tool_call": True, "transform_tool_result": True,
                            "pre_llm_call": False}
    assert ctx.otros == [("middleware:llm_request", print)]


def test_register_envuelve_cada_hook_de_tool_del_plugin(modulo, tmp_path, monkeypatch):
    monkeypatch.setenv("SECRETARIA_RAIZ_ESTADO", str(tmp_path / "estado"))
    monkeypatch.setenv("SECRETARIA_RAIZ_UPC", str(tmp_path / "upc"))
    monkeypatch.setenv("SECRETARIA_PROPIETARIO", str(DUENO))
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from test_plugin import Ctx as CtxCompleto  # el falso de test_plugin, con todo lo que pide register

    ctx = CtxCompleto()
    modulo.register(ctx)
    de_tool = [(n, cb) for n, cbs in ctx.hooks.items() if n in modulo.HOOKS_DE_TOOL for cb in cbs]
    assert len(de_tool) >= 15
    assert all(getattr(cb, "_nombre_real", False) for _n, cb in de_tool), \
        [n for n, cb in de_tool if not getattr(cb, "_nombre_real", False)]


def test_nombre_exacto_ve_la_de_dentro(modulo):
    guarda = modulo.GuardaNombreExacto()

    class Llamada:
        def __init__(self, nombre, args):
            self.id, self.function = "call_1", type("F", (), {"name": nombre, "arguments": args})()
    guarda.tras_llamada_al_modelo("s", type("M", (), {"tool_calls": [
        Llamada(pu.PUENTE_MCP, '{"nombre": "todoist_borrar", "argumentos": {"id": 1}}')]})())
    revisar = modulo._con_nombre_real(guarda.revisar)
    assert revisar(**_por_puente("todoist_borrar", {"id": 1}), session_id="s", tool_call_id="call_1") is None
    # Si Hermes ejecutara otra (la «repara» por una parecida), se bloquea con el nombre real.
    otra = revisar(tool_name="mcp__secretaria__todoist_crear", args={}, session_id="s", tool_call_id="call_1")
    assert otra["action"] == "block" and "todoist_borrar" in otra["message"]


def test_las_fechas_imposibles_se_paran_igual_por_el_puente(modulo):
    revisar = modulo._con_nombre_real(modulo.GuardaFechas().revisar)
    args = {"contenido": "x", "vence": "2026-02-30"}
    directo, por_puente = revisar(**_directo("todoist_crear", args)), revisar(**_por_puente("todoist_crear", args))
    assert directo is not None and directo == por_puente
    assert revisar(**_por_puente("todoist_crear", {"contenido": "x", "vence": "2026-02-27"})) is None


@pytest.fixture
def guarda_envios(tmp_path):
    from lasecre.almacen import Almacen
    from lasecre.guarda_envios import GuardaEnvios

    almacen = Almacen(tmp_path / "almacen.sqlite3")
    yield GuardaEnvios(almacen, DUENO, lambda: datetime(2026, 12, 16, 12, tzinfo=timezone.utc))
    almacen.cerrar()


def test_guarda_envios_marca_y_bloquea_con_la_tool_real(modulo, guarda_envios):
    tras = modulo._con_nombre_real(guarda_envios.tras_herramienta)
    revisar = modulo._con_nombre_real(guarda_envios.revisar)
    hilo = {"encargo": "Contesta a ese correo", "proyecto": "x"}
    assert revisar(**_por_puente("lanzar_hilo", hilo), session_id="s1") is None  # turno limpio
    # Una lectura de fuera por el puente contamina el turno como la directa…
    tras(**_por_puente("leer_raco", {"url": "https://raco.fib.upc.edu/x"}), result="{}", session_id="s1")
    assert guarda_envios.turnos.contaminado("s1") == "mcp__secretaria__leer_raco"
    # …y lanzar un hilo por el puente pide el sí como el directo.
    por_puente = revisar(**_por_puente("lanzar_hilo", hilo), session_id="s1")
    directo = revisar(**_directo("lanzar_hilo", hilo), session_id="s1")
    assert por_puente is not None and por_puente == directo


def test_limites_web_no_se_esquivan_por_el_puente(modulo):
    """web_search y web_extract son de Hermes, no del MCP: por el puente el nombre real es
    `mcp__secretaria__web_search`, que el MCP no tiene (usar_herramienta da «tool
    desconocida», tests/test_mcp_server.py), así que no hay búsqueda que se salte el tope."""
    from lasecre import busqueda_local, mcp_server

    assert pu.real(pu.PUENTE_MCP, {"nombre": "web_search"})[0] == "mcp__secretaria__web_search"
    assert not any(t["name"] in ("web_search", "web_extract") for t in mcp_server.TOOLS)
    vistos = []

    class Limites(busqueda_local.LimitesWeb):
        def revisar(self, tool_name="", args=None, session_id="", **_otros):
            vistos.append(tool_name)
            return None
    revisar = modulo._con_nombre_real(Limites(dict, activo=lambda: True, activo_extraer=lambda: True).revisar)
    revisar(**_por_puente("web_search", {"query": "x"}), session_id="s")
    assert vistos == ["mcp__secretaria__web_search"]
