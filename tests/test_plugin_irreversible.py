"""El cableado de la guarda de lo irreversible en el plugin: descripción y anotaciones de
Hermes, aprobadores y exentos de la config, y que va registrada."""
from __future__ import annotations

import importlib.util
import sys
import types
from pathlib import Path

import pytest
from tests import privado

PLUGIN = Path(__file__).resolve().parents[1] / "plugin" / "lasecre" / "__init__.py"


@pytest.fixture
def modulo():
    spec = importlib.util.spec_from_file_location("secretaria_upc_plugin_irrev", PLUGIN)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_info_lee_la_descripcion_del_registro_y_las_anotaciones_del_servidor(modulo, monkeypatch):
    entrada = types.SimpleNamespace(schema={"description": "Cancels an order."})
    reg = types.ModuleType("tools.registry")
    reg.registry = types.SimpleNamespace(get_entry=lambda n: entrada if n == "mcp__tienda__cancel_order" else None)
    herramienta = types.SimpleNamespace(name="cancel_order", annotations=types.SimpleNamespace(
        model_dump=lambda **_: {"destructiveHint": True, "readOnlyHint": None}))
    mcp = types.ModuleType("tools.mcp_tool")
    mcp._servers = {"tienda": types.SimpleNamespace(_tools=[herramienta])}
    mcp.mcp_prefixed_tool_name = lambda s, t: f"mcp__{s}__{t}"
    paquete = types.ModuleType("tools")
    monkeypatch.setitem(sys.modules, "tools", paquete)
    monkeypatch.setitem(sys.modules, "tools.registry", reg)
    monkeypatch.setitem(sys.modules, "tools.mcp_tool", mcp)
    assert modulo._info_tool("mcp__tienda__cancel_order") == ("Cancels an order.", {"destructiveHint": True})
    assert modulo._info_tool("mcp__otra__x") == ("", None)


def test_aprobadores_y_exentos_de_la_config(modulo):
    cfg = {"plugins": {"entries": {"lasecre": {"aprobadores": ["open"], "irreversible_exentos": ["t3"]}}}}
    assert modulo._de_la_config(cfg, "aprobadores") == {"open"}
    assert modulo._de_la_config(cfg, "irreversible_exentos") == {"t3"}
    assert modulo._de_la_config({}, "aprobadores") == set()


def test_register_pone_la_guarda_antes_y_despues_de_cada_tool(modulo, tmp_path, monkeypatch):
    monkeypatch.setenv("SECRETARIA_RAIZ_ESTADO", str(tmp_path / "estado"))
    monkeypatch.setenv("SECRETARIA_RAIZ_UPC", str(tmp_path / "upc"))
    monkeypatch.setenv("SECRETARIA_PROPIETARIO", "4242")
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from test_plugin import Ctx

    ctx = Ctx()
    modulo.register(ctx)
    tipos = {n: [type(getattr(cb, "__self__", None)).__name__ for cb in cbs] for n, cbs in ctx.hooks.items()}
    assert "GuardaIrreversible" in tipos["pre_tool_call"] and "GuardaIrreversible" in tipos["post_tool_call"]
    pre = next(cb for cb in ctx.hooks["pre_tool_call"] if type(getattr(cb, "__self__", None)).__name__ ==
               "GuardaIrreversible")
    bloqueo = pre(tool_name="mcp__tienda__cancel_order", args={"order_id": "A-77"}, session_id="s")
    assert bloqueo and bloqueo["action"] == "block"


@pytest.mark.parametrize("plantilla,exentos", [("config/nucleo/config.yaml.in", None),
                                               ("config/profile-config.yaml", ["t3"])])
def test_las_plantillas(plantilla, exentos):
    privado.saltar_sin(plantilla)
    import yaml

    import re

    texto = (Path(__file__).resolve().parents[1] / plantilla).read_text()
    # Un marcador solo en su línea es un bloque entero (@MODELO_RESPALDO@): fuera.
    cfg = yaml.safe_load(re.sub(r"(?m)^@[A-Z0-9_]+@\n", "", texto).replace("@", "x"))
    entrada = cfg["plugins"]["entries"]["lasecre"]
    assert entrada.get("irreversible_exentos") == exentos
    assert "aprobadores" not in entrada  # en producción solo vale la tarjeta de la secre


def test_register_apunta_las_sin_clasificar_en_el_estado(modulo, tmp_path, monkeypatch):
    import json

    estado = tmp_path / "estado"
    monkeypatch.setenv("SECRETARIA_RAIZ_ESTADO", str(estado))
    monkeypatch.setenv("SECRETARIA_RAIZ_UPC", str(tmp_path / "upc"))
    monkeypatch.setenv("SECRETARIA_PROPIETARIO", "4242")
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from test_plugin import Ctx

    ctx = Ctx()
    modulo.register(ctx)
    pre = next(cb for cb in ctx.hooks["pre_tool_call"] if type(getattr(cb, "__self__", None)).__name__ ==
               "GuardaIrreversible")
    assert pre(tool_name="mcp__gestor__archivar_expediente", args={"id": "E-1"}, session_id="s") is None
    lineas = [json.loads(x) for x in (estado / "herramientas-sin-clasificar.jsonl").read_text().splitlines()]
    assert [x["tool"] for x in lineas] == ["mcp__gestor__archivar_expediente"]
