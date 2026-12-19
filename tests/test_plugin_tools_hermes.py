"""El plugin pone los esquemas compactos de `lasecre.tools_hermes` encima de los de
Hermes (M24), con el mismo handler, toolset y comprobaciones."""
from __future__ import annotations

import importlib.util
import json
import sys
import types
from pathlib import Path

import pytest
from tests import privado

from lasecre import contrato_modelo as cm
from lasecre import tools_hermes as th

PLUGIN = Path(__file__).resolve().parents[1] / "plugin" / "lasecre" / "__init__.py"


@pytest.fixture
def modulo():
    spec = importlib.util.spec_from_file_location("secretaria_upc_plugin_tools", PLUGIN)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class Entrada:
    def __init__(self, name, toolset, schema, handler, check_fn=None, requires_env=None, is_async=False,
                 description="", emoji="", max_result_size_chars=None, dynamic_schema_overrides=None):
        self.name, self.toolset, self.schema, self.handler = name, toolset, schema, handler
        self.check_fn, self.requires_env, self.is_async = check_fn, requires_env or [], is_async
        self.description, self.emoji = description, emoji
        self.max_result_size_chars, self.dynamic_schema_overrides = max_result_size_chars, dynamic_schema_overrides


class RegistroFalso:
    def __init__(self):
        self.tools = {}

    def get_entry(self, nombre):
        return self.tools.get(nombre)

    def register(self, **kw):
        self.tools[kw["name"]] = Entrada(**{k: v for k, v in kw.items() if k != "override"})


class Ctx:
    def __init__(self, registro, permitido=True):
        self.registro, self.permitido, self.llamadas = registro, permitido, []

    def register_tool(self, name, toolset, schema, handler, check_fn=None, requires_env=None,
                      is_async=False, description="", emoji="", override=False):
        self.llamadas.append({"name": name, "override": override})
        if override and not self.permitido:
            raise PermissionError(f"no se puede sustituir {name}")
        self.registro.register(name=name, toolset=toolset, schema=schema, handler=handler,
                               check_fn=check_fn, requires_env=requires_env, is_async=is_async,
                               description=description, emoji=emoji, override=override)


def _volcadas():
    return {t["function"]["name"]: t["function"]
            for t in json.loads(cm.HERMES_TOOLS_NUCLEO.read_text(encoding="utf-8"))["tools"]}


@pytest.fixture
def registro(monkeypatch):
    reg = RegistroFalso()
    toolsets = {"clarify": "clarify", "memory": "memory", "session_search": "session_search",
                "web_search": "web", "web_extract": "web"}
    for nombre, esquema in _volcadas().items():
        reg.tools[nombre] = Entrada(nombre, toolsets[nombre], esquema, handler=lambda a, n=nombre, **kw: n,
                                    check_fn=len, requires_env=["X"] if nombre.startswith("web") else [],
                                    is_async=nombre == "web_extract", emoji="?",
                                    max_result_size_chars=100_000 if nombre == "web_search" else None)
    reg.tools["terminal"] = Entrada("terminal", "terminal", {"name": "terminal", "description": "larga " * 99,
                                                              "parameters": {}}, handler=print)
    paquete = types.ModuleType("tools")
    modreg = types.ModuleType("tools.registry")
    modreg.registry = reg
    paquete.registry = modreg
    monkeypatch.setitem(sys.modules, "tools", paquete)
    monkeypatch.setitem(sys.modules, "tools.registry", modreg)
    return reg


def test_sustituye_los_esquemas_y_conserva_lo_demas(modulo, registro):
    antes = {n: registro.tools[n] for n in th.NOMBRES}
    ctx = Ctx(registro)
    assert sorted(modulo._compactar_tools_hermes(ctx)) == sorted(th.NOMBRES)
    for nombre, viejo in antes.items():
        nuevo = registro.tools[nombre]
        assert nuevo.schema == th.compactar_esquema(viejo.schema)
        assert th.diferencias_de_contrato(viejo.schema, nuevo.schema) == []
        for attr in ("toolset", "handler", "check_fn", "requires_env", "is_async", "emoji",
                     "max_result_size_chars"):
            assert getattr(nuevo, attr) == getattr(viejo, attr), (nombre, attr)
    assert all(llamada["override"] for llamada in ctx.llamadas)
    assert registro.tools["terminal"].schema["description"].startswith("larga")


def test_sin_permiso_de_sustituir_deja_las_de_hermes_y_lo_dice(modulo, registro, caplog):
    antes = {n: registro.tools[n].schema for n in th.NOMBRES}
    with caplog.at_level("WARNING"):
        assert modulo._compactar_tools_hermes(Ctx(registro, permitido=False)) == []
    assert {n: registro.tools[n].schema for n in th.NOMBRES} == antes
    assert any("allow_tool_override" in r.getMessage() for r in caplog.records)


def test_una_tool_que_no_esta_se_salta(modulo, registro):
    del registro.tools["session_search"]
    assert "session_search" not in modulo._compactar_tools_hermes(Ctx(registro))


def test_sin_registro_de_hermes_no_hace_nada(modulo, monkeypatch):
    monkeypatch.setitem(sys.modules, "tools.registry", None)
    assert modulo._compactar_tools_hermes(Ctx(RegistroFalso())) == []


def test_register_lo_llama(modulo):
    fuente = PLUGIN.read_text(encoding="utf-8")
    cuerpo = fuente[fuente.index("def register(ctx) -> None:"):]
    assert "_compactar_tools_hermes(ctx)" in cuerpo


@pytest.mark.parametrize("plantilla", ["config/nucleo/config.yaml.in", "config/profile-config.yaml",
                                       "config/secre-core/perfil-local-bonsai.yaml"])
def test_los_perfiles_autorizan_la_sustitucion(plantilla):
    privado.saltar_sin(plantilla)
    import yaml

    texto = (Path(__file__).resolve().parents[1] / plantilla).read_text(encoding="utf-8")
    import re

    # Un marcador solo en su línea es un bloque entero (@MODELO_RESPALDO@): fuera.
    cfg = yaml.safe_load(re.sub(r"(?m)^@[A-Z0-9_]+@\n", "", texto).replace("@", "x"))
    assert cfg["plugins"]["entries"]["lasecre"]["allow_tool_override"] is True


def test_lo_que_el_perfil_deja_fuera_no_se_registra(modulo, registro, monkeypatch):
    # Registrar `memory` encima de la de Hermes la vuelve una toolset de plugin, y Hermes la
    # monta aunque el perfil no la liste (encontrado el miércoles 16 de diciembre de 2026: el
    # núcleo sin `memory` seguía ofreciéndola). El núcleo la deja fuera (M31).
    monkeypatch.setattr(modulo, "_config_actual", lambda: {
        "plugins": {"entries": {"lasecre": {"tools_hermes_fuera": ["memory"]}}}})
    antes = registro.tools["memory"]
    hechas = modulo._compactar_tools_hermes(Ctx(registro))
    assert "memory" not in hechas and "session_search" in hechas
    assert registro.tools["memory"] is antes
