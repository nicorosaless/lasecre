"""El onboarding v2 (`docs/lasecre/onboarding-v2.md`): cerebro, Composio, herramientas y final."""

from __future__ import annotations

import base64
import hashlib
import json
from urllib.parse import parse_qs, urlsplit

import pytest

from lasecre import chat_app, instancia, onboarding as ob, onboarding_api as api, onboarding_v2 as v2, presentacion, setup
from lasecre_upc import atenea, conectar as upc
from lasecre_upc.raco import api as raco
from tests.test_setup import CLAVE_COMPOSIO, CLAVE_MODELO, ent  # noqa: F401 — fixture

ANTHROPIC = setup.LISTADO_MODELOS["anthropic"][0]
MODELOS = ["claude-opus-5-5", "claude-sonnet-4-5-20250929", "claude-sonnet-5-5", "claude-haiku-5-5"]
CLAVE_ATENEA = "a1" * 16


def con_cerebro(ent, conectadas=()):  # noqa: F811
    """Un servidor con modelo, clave de Composio y esas cuentas conectadas."""
    ent.http.modelos[ANTHROPIC] = (200, {"data": [{"id": m} for m in MODELOS]})
    assert v2.cerebro(ent, {"opcion": "claude", "clave": CLAVE_MODELO})["ok"]
    assert v2.poner_composio(ent, {"clave": CLAVE_COMPOSIO}) == {"ok": True}
    ent.http.conectadas |= set(conectadas)


@pytest.fixture
def sin_gh(monkeypatch):
    monkeypatch.setattr(v2.shutil, "which", lambda nombre: None)


@pytest.fixture
def pedir(ent, sin_gh):  # noqa: F811
    def _pedir(metodo, ruta, datos=None):
        return api.manejar(metodo, "/api/onboarding" + ruta, datos or {}, ent.raiz, lambda: ob.de_verdad(ent.raiz),
                           lambda: ent)

    return _pedir


def _ver(pedir) -> dict:
    codigo, datos = pedir("GET", "")
    assert codigo == 200 and datos["v"] == 2
    return datos


def _her(datos) -> dict:
    return {h["id"]: h for h in datos["herramientas"]}


# --- cerebro -------------------------------------------------------------------------------


def test_claude_va_con_api_key_y_no_con_la_suscripcion():
    claude = next(o for o in v2.OPCIONES if o.id == "claude")
    assert (claude.tipo, claude.proveedor) == ("clave", "anthropic")
    assert [o.id for o in v2.OPCIONES if o.tipo == "codigo"] == ["chatgpt"]


def test_con_la_clave_basta_y_el_servidor_elige_el_modelo(ent, pedir):  # noqa: F811
    assert _ver(pedir)["paso"] == "cerebro"
    ent.http.modelos[ANTHROPIC] = (200, {"data": [{"id": m} for m in MODELOS]})
    codigo, r = pedir("POST", "/cerebro", {"opcion": "claude", "clave": f"  {CLAVE_MODELO}\n"})
    assert (codigo, r["modelo"]) == (200, "claude-sonnet-5-5")
    assert CLAVE_MODELO not in json.dumps(r)
    assert setup.leer_env(ent.env)["ANTHROPIC_API_KEY"] == CLAVE_MODELO
    datos = _ver(pedir)
    assert datos["paso"] == "herramientas" and datos["cerebro"]["opcion"] == "claude"
    assert CLAVE_MODELO not in json.dumps(datos)


def test_clave_rechazada_se_dice_y_no_se_guarda(ent, pedir):  # noqa: F811
    ent.http.modelos[ANTHROPIC] = (401, None)
    codigo, r = pedir("POST", "/cerebro", {"opcion": "claude", "clave": CLAVE_MODELO})
    assert codigo == 400 and "no acepta esa clave" in r["error"] and CLAVE_MODELO not in r["error"]
    assert not ent.env.exists() or "ANTHROPIC_API_KEY" not in ent.env.read_text()


def test_modelo_local_por_su_direccion(ent, pedir):  # noqa: F811
    ent.http.modelos["http://127.0.0.1:11434/v1/models"] = (200, {"data": [{"id": "nomic-embed-text"}, {"id": "qwen4:9b"}]})
    assert pedir("POST", "/cerebro", {"opcion": "local", "api": "http://127.0.0.1:11434/v1/"})[1]["modelo"] == "qwen4:9b"
    codigo, r = pedir("POST", "/cerebro", {"opcion": "local", "api": "http://127.0.0.1:9/v1"})
    assert codigo == 409 and "desde tu servidor" in r["error"]
    assert pedir("POST", "/cerebro", {"opcion": "local", "api": "11434"})[0] == 400


def test_chatgpt_da_el_codigo_y_espera(ent, pedir):  # noqa: F811
    def lanzar(orden, entorno, log):
        log.write_text("Open https://auth.openai.com/codex/device\nEnter this code:\n ABCD-12345\n")
        return 4242

    ent.lanzar, ent.vivo = lanzar, lambda pid: True
    codigo, r = pedir("POST", "/cerebro", {"opcion": "chatgpt"})
    assert (codigo, r["estado"], r["codigo"]) == (200, "conectando", "ABCD-12345")
    assert _ver(pedir)["cerebro"]["estado"] == "conectando"
    (ent.perfil / "auth.json").write_text(json.dumps({"providers": {"openai-codex": {"tokens": {}}}}))
    assert _ver(pedir)["paso"] == "herramientas"


@pytest.mark.parametrize("modelos, esperado", [
    (["gemini-9.0-pro", "gemini-9.0-flash", "gemini-9.5-flash", "gemini-9.5-flash-image"], "gemini-9.5-flash"),
    (["text-embedding-004"], None),
])
def test_recomendar_no_inventa(modelos, esperado):
    assert v2.recomendar(v2._POR_ID["gemini"], modelos) == esperado


# --- herramientas --------------------------------------------------------------------------


def test_sin_clave_de_composio_la_app_sabe_que_falta(pedir):
    codigo, r = pedir("POST", "/herramientas/google/conectar", {"volver": "secre://onboarding"})
    assert codigo == 409 and r["falta"] == "composio" and r["url"] == v2.COMPOSIO_WEB


def test_una_clave_de_composio_que_solo_lee_se_rechaza_con_lo_que_hay_que_marcar(ent, pedir):  # noqa: F811
    ent.http.solo_lee = True
    codigo, r = pedir("PUT", "/composio", {"clave": CLAVE_COMPOSIO})
    assert codigo == 400 and "Write All" in r["error"] and _ver(pedir)["composio"] is False


def test_con_una_clave_guardada_que_solo_lee_la_app_vuelve_a_pedirla(ent, pedir):  # noqa: F811
    pedir("PUT", "/composio", {"clave": CLAVE_COMPOSIO})
    ent.http.solo_lee = True
    codigo, r = pedir("POST", "/herramientas/google/conectar", {"volver": "secre://onboarding"})
    assert codigo == 409 and r["falta"] == "composio" and "Write All" in r["error"]


def test_composio_se_comprueba_antes_de_guardarla(ent, pedir):  # noqa: F811
    assert pedir("PUT", "/composio", {"clave": "ak_mala"})[0] == 400
    assert _ver(pedir)["composio"] is False
    assert pedir("PUT", "/composio", {"clave": CLAVE_COMPOSIO}) == (200, {"ok": True})
    assert _ver(pedir)["composio"] is True


def test_google_son_dos_permisos_y_con_uno_se_sigue(ent, pedir):  # noqa: F811
    con_cerebro(ent)
    _, r = pedir("POST", "/herramientas/google/conectar", {"volver": "secre://onboarding"})
    assert r["tipo"] == "web" and "ac_gmail" in r["url"]
    assert ent.http.llamadas[-1][3]["callback_url"] == "secre://onboarding"
    datos = _ver(pedir)
    assert _her(datos)["google"]["estado"] == "conectando" and not datos["puede_seguir"]
    ent.http.conectadas.add("gmail")
    datos = _ver(pedir)
    assert _her(datos)["google"]["detalle"] == "Falta Calendar" and datos["puede_seguir"] and datos["paso"] == "listo"
    assert "ac_googlecalendar" in pedir("POST", "/herramientas/google/conectar")[1]["url"]
    ent.http.conectadas.add("googlecalendar")
    assert pedir("POST", "/herramientas/google/conectar")[1] == {"ok": True, "hecho": True}


def test_solo_salen_las_que_funcionan(pedir, monkeypatch):
    monkeypatch.setattr(raco, "CONFIG_APP", raco.Path("/no/hay"))
    assert list(_her(_ver(pedir))) == ["google", "atenea", "todoist"]    # sin app de la FIB ni gh


def test_todoist_no_basta_para_seguir(ent, pedir):  # noqa: F811
    con_cerebro(ent, {"todoist"})
    datos = _ver(pedir)
    assert _her(datos)["todoist"]["estado"] == "encendido" and not datos["puede_seguir"]


def test_volver_solo_a_la_app(ent, pedir):  # noqa: F811
    con_cerebro(ent)
    assert pedir("POST", "/herramientas/google/conectar", {"volver": "https://malo.example"})[0] == 400
    assert pedir("POST", "/herramientas/nada/conectar")[0] == 400
    assert pedir("GET", "/cerebro")[0] == 405


# --- la UPC --------------------------------------------------------------------------------


def _vuelta_atenea(url: str, clave: str = CLAVE_ATENEA) -> str:
    passport = parse_qs(urlsplit(url).query)["passport"][0]
    firma = hashlib.md5(("https://atenea.upc.edu" + passport).encode()).hexdigest()
    return "secre://token=" + base64.b64encode(f"{firma}:::{clave}:::privado".encode()).decode()


@pytest.fixture
def moodle(monkeypatch):
    """Atenea de mentira: solo acepta CLAVE_ATENEA."""
    def transporte(metodo, url, cabeceras, cuerpo):
        buena = f"wstoken={CLAVE_ATENEA}".encode() in cuerpo
        return raco.Respuesta(200, {}, json.dumps({"userid": 7} if buena else
                                                  {"exception": "x", "errorcode": "invalidtoken"}).encode())

    monkeypatch.setattr(upc.guardar_atenea, "__defaults__", (transporte,))
    monkeypatch.setattr(upc.vuelta_atenea, "__defaults__", (transporte, upc.time.time))


def test_atenea_entra_por_su_web_y_activa_el_modulo(ent, pedir, moodle):  # noqa: F811
    con_cerebro(ent)
    _, r = pedir("POST", "/herramientas/atenea/conectar", {"volver": "secre://onboarding"})
    assert r["vuelta"] is True and r["url"].startswith(upc.LANZAR_ATENEA)
    assert parse_qs(urlsplit(r["url"]).query)["urlscheme"] == ["secre"]
    vuelta = _vuelta_atenea(r["url"])
    codigo, hecho = pedir("POST", "/herramientas/atenea/vuelta", {"url": vuelta})
    assert (codigo, hecho) == (200, {"ok": True, "hecho": True})
    assert (ent.raiz / atenea.NOMBRE_FICHERO).stat().st_mode & 0o777 == 0o600
    assert atenea.token_guardado(ent.raiz) == CLAVE_ATENEA
    assert "upc" in instancia.leer(ent.raiz).modulos
    datos = _ver(pedir)
    assert datos["puede_seguir"] and CLAVE_ATENEA not in json.dumps(datos)
    assert pedir("POST", "/herramientas/atenea/vuelta", {"url": vuelta})[0] == 400       # un solo uso


def test_atenea_no_acepta_una_vuelta_que_no_pidio(ent, pedir, moodle):  # noqa: F811
    con_cerebro(ent)
    pedir("POST", "/herramientas/atenea/conectar")
    ajena = _vuelta_atenea("https://x/?passport=otro")
    codigo, r = pedir("POST", "/herramientas/atenea/vuelta", {"url": ajena})
    assert codigo == 400 and "no es de este servidor" in r["error"]
    assert not (ent.raiz / atenea.NOMBRE_FICHERO).exists()
    assert "upc" not in instancia.leer(ent.raiz).modulos


def test_atenea_a_mano(ent, pedir, moodle):  # noqa: F811
    con_cerebro(ent)
    codigo, r = pedir("POST", "/herramientas/atenea/token", {"token": "b2" * 16})
    assert codigo == 400 and "no acepta" in r["error"]
    assert pedir("POST", "/herramientas/atenea/token", {"token": f" {CLAVE_ATENEA} "})[0] == 200


APP = {"client_id": "app-1", "client_secret": "s", "redirect_uri": "https://ejemplo.example/raco"}


def test_raco_canjea_el_codigo_y_renueva_con_la_misma_app(ent, tmp_path, monkeypatch):  # noqa: F811
    config = tmp_path / "raco-app.json"
    config.write_text(json.dumps(APP))
    monkeypatch.setattr(raco, "CONFIG_APP", config)
    pedidos = []

    def transporte(metodo, url, cabeceras, cuerpo):
        pedidos.append(parse_qs((cuerpo or b"").decode()))
        return raco.Respuesta(200, {}, json.dumps({"access_token": "ac", "refresh_token": "re", "expires_in": 10}).encode())

    url = upc.url_raco(ent.raiz, APP)
    estado = parse_qs(urlsplit(url).query)["state"][0]
    with pytest.raises(ob.Invalido):
        upc.vuelta_raco(ent.raiz, "secre://raco?code=c&state=otro", APP, transporte)
    estado = parse_qs(urlsplit(upc.url_raco(ent.raiz, APP)).query)["state"][0]
    upc.vuelta_raco(ent.raiz, f"secre://raco?code=c&state={estado}", APP, transporte)
    assert pedidos[-1]["grant_type"] == ["authorization_code"] and pedidos[-1]["redirect_uri"] == [APP["redirect_uri"]]
    cliente = raco.ApiRaco(raco.AlmacenToken(ent.raiz / raco.NOMBRE_FICHERO), transporte=transporte,
                           cliente=lambda: pytest.fail("no se usa pw"))
    assert cliente.get("jo")["access_token"] == "ac"
    assert pedidos[-2]["grant_type"] == ["refresh_token"] and pedidos[-2]["client_id"] == ["app-1"]
    assert cliente.almacen.leer()["client_id"] == "app-1"


# --- el final ------------------------------------------------------------------------------


def test_fin_exige_algo_que_leer_y_presenta_una_vez(ent, pedir):  # noqa: F811
    assert pedir("POST", "/fin")[0] == 409
    setup.dueno(ent)
    con_cerebro(ent, {"gmail"})
    assert pedir("POST", "/fin") == (200, {"ok": True})
    assert pedir("POST", "/fin") == (200, {"ok": True})
    (hola,) = chat_app.DiarioChat(ent.raiz).historial()
    assert hola["texto"].startswith("Hola, Marta. Soy tu secre.") and "Gmail" in hola["texto"]
    assert "Calendar" not in hola["texto"]
    assert presentacion.activa(ent.raiz)
    datos = _ver(pedir)
    assert datos["hecho"] is True
