"""El plugin y la búsqueda web local (M10b): con «No sacar nada de mi equipo»,
`secre-openai` no se usa nunca; `secre-local` busca y lee sin la nube; los
límites por petición solo valen en el camino local."""
from __future__ import annotations

import abc
import importlib.util
import sys
import types
from pathlib import Path

import pytest

from lasecre import instancia

PLUGIN = Path(__file__).resolve().parent.parent / "plugin" / "lasecre" / "__init__.py"


class Ctx:
    def __init__(self):
        self.proveedores = []
        self.hooks: dict[str, list] = {}

    def register_web_search_provider(self, p):
        self.proveedores.append(p)

    def register_hook(self, nombre, f):
        self.hooks.setdefault(nombre, []).append(f)


@pytest.fixture
def hermes(monkeypatch, tmp_path):
    """`agent.web_search_provider` y `hermes_cli.config` fingidos."""
    entorno: dict[str, str] = {}
    config: dict = {}

    class WebSearchProvider(abc.ABC):
        @property
        @abc.abstractmethod
        def name(self): ...

        @abc.abstractmethod
        def is_available(self): ...

        def supports_search(self):
            return True

        def supports_extract(self):
            return False

    wsp = types.ModuleType("agent.web_search_provider")
    wsp.WebSearchProvider = WebSearchProvider
    wsp.get_provider_env = lambda nombre: entorno.get(nombre, "")
    agent = types.ModuleType("agent")
    agent.web_search_provider = wsp
    cfg = types.ModuleType("hermes_cli.config")
    cfg.load_config = lambda: config
    hc = types.ModuleType("hermes_cli")
    hc.config = cfg
    for nombre, mod in (("agent", agent), ("agent.web_search_provider", wsp),
                        ("hermes_cli", hc), ("hermes_cli.config", cfg)):
        monkeypatch.setitem(sys.modules, nombre, mod)
    monkeypatch.setenv("SECRETARIA_RAIZ_ESTADO", str(tmp_path / "estado"))
    monkeypatch.setenv("SECRETARIA_RAIZ_UPC", str(tmp_path / "upc"))
    return types.SimpleNamespace(entorno=entorno, config=config, raiz=tmp_path / "estado")


@pytest.fixture
def plugin(hermes):
    spec = importlib.util.spec_from_file_location("secretaria_upc_plugin_web", PLUGIN)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def proveedores(plugin):
    ctx = Ctx()
    plugin._registrar_busqueda_web(ctx)
    return {p.name: p for p in ctx.proveedores}


def test_registra_los_tres_proveedores(plugin):
    assert set(proveedores(plugin)) == {"secre-openai", "secre-directo", "secre-local"}
    local = proveedores(plugin)["secre-local"]
    assert local.is_available() and local.supports_extract() and local.supports_search()


def test_con_solo_local_secre_openai_no_sale_a_la_nube(plugin, hermes, monkeypatch):
    from lasecre import busqueda_local, busqueda_web

    hermes.entorno["CLIPROXY_API_KEY"] = "clave"
    instancia.cambiar(hermes.raiz, solo_local=True)
    monkeypatch.setattr(busqueda_web, "buscar",
                        lambda *a, **k: pytest.fail("la búsqueda de OpenAI no puede usarse en solo_local"))
    monkeypatch.setattr(busqueda_web, "extraer",
                        lambda *a, **k: pytest.fail("en solo_local se lee por el camino local"))
    llamadas = []
    monkeypatch.setattr(busqueda_local.BusquedaLocal, "buscar",
                        lambda self, q, n, **k: llamadas.append(("buscar", q)) or {"success": True})
    monkeypatch.setattr(busqueda_local.BusquedaLocal, "extraer",
                        lambda self, urls, **k: llamadas.append(("extraer", urls)) or [])
    openai = proveedores(plugin)["secre-openai"]
    assert openai.search("becas comedor", 5) == {"success": True}
    openai.extract(["https://a.example/"])
    proveedores(plugin)["secre-directo"].extract(["https://b.example/"])
    assert llamadas == [("buscar", "becas comedor"), ("extraer", ["https://a.example/"]),
                        ("extraer", ["https://b.example/"])]


def test_sin_solo_local_la_instancia_del_autor_sigue_igual(plugin, hermes, monkeypatch):
    from lasecre import busqueda_local, busqueda_web

    hermes.entorno["CLIPROXY_API_KEY"] = "clave"
    monkeypatch.setattr(busqueda_web, "buscar", lambda q, n, **k: {"success": True, "por": "openai"})
    monkeypatch.setattr(busqueda_web, "extraer", lambda urls, **k: ["directo"])
    monkeypatch.setattr(busqueda_local.BusquedaLocal, "buscar", lambda *a, **k: pytest.fail("local"))
    p = proveedores(plugin)
    assert p["secre-openai"].search("becas", 5) == {"success": True, "por": "openai"}
    assert p["secre-openai"].extract(["https://a.example/"]) == ["directo"]
    assert p["secre-directo"].extract(["https://a.example/"]) == ["directo"]


@pytest.mark.parametrize("web,clave,solo,esperado", [
    ({"search_backend": "secre-openai", "backend": "secre-local"}, "", False, True),
    ({"search_backend": "secre-openai", "backend": "secre-local"}, "clave", False, False),
    ({"backend": "secre-openai"}, "clave", False, False),
    ({"backend": "secre-openai"}, "clave", True, True),
    ({"backend": "secre-local"}, "", False, True),
    ({"backend": "searxng"}, "", False, False),
])
def test_sabe_cuando_web_search_va_por_el_camino_local(plugin, hermes, web, clave, solo, esperado):
    hermes.config["web"] = web
    if clave:
        hermes.entorno["CLIPROXY_API_KEY"] = clave
    if solo:
        instancia.cambiar(hermes.raiz, solo_local=True)
    assert plugin._web_es_local("search") is esperado


def test_los_limites_por_peticion_se_enganchan_y_solo_valen_en_local(plugin, hermes):
    ctx = Ctx()
    plugin._enganchar_limites_web(ctx)
    revisar = ctx.hooks["pre_tool_call"][0]
    empezar = ctx.hooks["pre_llm_call"][0]
    hermes.config["web"] = {"backend": "secre-openai"}
    hermes.entorno["CLIPROXY_API_KEY"] = "clave"
    empezar(session_id="s1")
    assert all(revisar(tool_name="web_search", args={"query": f"q{i}"}, session_id="s1") is None
               for i in range(5))
    hermes.config["web"] = {"backend": "secre-local"}
    empezar(session_id="s1")
    for i in range(3):
        assert revisar(tool_name="web_search", args={"query": f"q{i}"}, session_id="s1") is None
    assert revisar(tool_name="web_search", args={"query": "q3"}, session_id="s1")["action"] == "block"
    assert plugin._LIMITES_WEB.tomar("web_search", "q2") is not None


def test_el_searxng_del_env_del_perfil_vale_si_la_instancia_no_dice_otro(plugin, hermes):
    hermes.entorno["SEARXNG_URL"] = "http://127.0.0.1:8888"
    assert plugin._config_web().searxng_url == "http://127.0.0.1:8888"
    instancia.cambiar(hermes.raiz, busqueda_searxng_url="http://127.0.0.1:9999")
    assert plugin._config_web().searxng_url == "http://127.0.0.1:9999"
