import json
import urllib.parse

import pytest

from lasecre_upc.atenea import ApiAtenea, AteneaError, aplanar, es_lectura
from lasecre_upc.raco.api import AlmacenToken, ApiRaco, ApiRacoError, Respuesta, url_de


class Transporte:
    def __init__(self, *respuestas):
        self.respuestas = list(respuestas)
        self.peticiones = []

    def __call__(self, metodo, url, cabeceras, cuerpo):
        self.peticiones.append((metodo, url, cabeceras, cuerpo))
        return self.respuestas.pop(0)


def _json(estado, datos, **cabeceras):
    return Respuesta(estado, cabeceras, json.dumps(datos).encode())


def _api(tmp_path, transporte, reloj=1000.0, token=None):
    almacen = AlmacenToken(tmp_path / "raco-oauth.json")
    if token is not None:
        almacen.guardar(token)
    return ApiRaco(almacen, cliente=lambda: ("cid", "SECRETO"), transporte=transporte, reloj=lambda: reloj), almacen


def test_refresca_si_no_hay_access_token_y_guarda_el_rotado(tmp_path):
    t = Transporte(_json(200, {"access_token": "A1", "refresh_token": "R2", "expires_in": 36000}), _json(200, {"count": 1}))
    api, almacen = _api(tmp_path, t, token={"refresh_token": "R1"})
    assert api.get("jo/avisos") == {"count": 1}
    cuerpo = urllib.parse.parse_qs(t.peticiones[0][3].decode())
    assert cuerpo["refresh_token"] == ["R1"] and cuerpo["client_secret"] == ["SECRETO"]
    assert t.peticiones[1][1] == "https://api.fib.upc.edu/v2/jo/avisos?format=json"
    assert t.peticiones[1][2]["Authorization"] == "Bearer A1"
    guardado = almacen.leer()
    assert guardado["refresh_token"] == "R2" and guardado["caduca"] == 37000
    assert (tmp_path / "raco-oauth.json").stat().st_mode & 0o777 == 0o600


def test_reusa_el_token_vigente_y_reintenta_una_vez_tras_401(tmp_path):
    t = Transporte(_json(401, {}), _json(200, {"access_token": "A2", "expires_in": 10}), _json(200, []))
    api, almacen = _api(tmp_path, t, token={"refresh_token": "R1", "access_token": "A1", "caduca": 99999})
    assert api.get("jo/classes") == []
    assert [p[0] for p in t.peticiones] == ["GET", "POST", "GET"]
    assert t.peticiones[2][2]["Authorization"] == "Bearer A2"
    assert almacen.leer()["refresh_token"] == "R1"


def test_refresh_rechazado_pide_reautorizar_sin_citar_tokens(tmp_path):
    t = Transporte(_json(400, {"error": "invalid_grant"}))
    api, _ = _api(tmp_path, t, token={"refresh_token": "R-SECRETO"})
    with pytest.raises(ApiRacoError) as error:
        api.get("jo")
    assert error.value.estado == "reautorizar"
    assert "R-SECRETO" not in str(error.value) and "SECRETO" not in str(error.value)


def test_sin_sembrar_dice_sin_autorizar(tmp_path):
    api, _ = _api(tmp_path, Transporte())
    with pytest.raises(ApiRacoError) as error:
        api.get("jo")
    assert error.value.estado == "sin_autorizar"


def test_no_lee_un_token_legible_por_otros(tmp_path):
    api, almacen = _api(tmp_path, Transporte(), token={"refresh_token": "R"})
    almacen.ruta.chmod(0o644)
    with pytest.raises(ApiRacoError) as error:
        api.get("jo")
    assert error.value.estado == "token_expuesto"


@pytest.mark.parametrize("url", [
    "https://evil.example/v2/jo",
    "http://api.fib.upc.edu/v2/jo",
    "https://api.fib.upc.edu/v1/jo",
    "https://api.fib.upc.edu/v2/o/applications/",
    "o/token",
])
def test_solo_la_api_v2_y_nada_de_oauth(url):
    with pytest.raises(ApiRacoError) as error:
        url_de(url)
    assert error.value.estado == "destino_no_autorizado"


def test_url_conserva_la_query_y_anade_parametros():
    url = url_de("https://api.fib.upc.edu/v2/jo/avisos/?page=2", {"lang": "ca"})
    assert urllib.parse.parse_qs(urllib.parse.urlsplit(url).query) == {"page": ["2"], "lang": ["ca"], "format": ["json"]}


def test_descarga_de_adjunto_sin_forzar_json(tmp_path):
    t = Transporte(Respuesta(200, {"content-type": "application/pdf"}, b"%PDF"))
    api, _ = _api(tmp_path, t, token={"refresh_token": "R", "access_token": "A", "caduca": 99999})
    r = api.descargar("https://api.fib.upc.edu/v2/jo/avisos/1/adjunts/x.pdf")
    assert r.cuerpo == b"%PDF" and "format=" not in t.peticiones[0][1]


# --- Atenea -------------------------------------------------------------


@pytest.mark.parametrize("funcion,ok", [
    ("core_webservice_get_site_info", True),
    ("core_course_get_contents", True),
    ("mod_assign_get_submission_status", True),
    ("core_calendar_get_calendar_monthly_view", True),   # aquí «view» es un nombre
    ("mod_assign_save_submission", False),
    ("mod_assign_submit_for_grading", False),
    ("core_course_view_course", False),
    ("core_user_update_users", False),
    ("mod_forum_add_discussion", False),
    ("message_send_instant_messages", False),
])
def test_solo_funciones_de_lectura(funcion, ok):
    assert es_lectura(funcion) is ok


def test_aplana_parametros_como_moodle():
    assert aplanar({"courseids": [1, 2], "o": {"a": True}}) == [
        ("courseids[0]", "1"), ("courseids[1]", "2"), ("o[a]", "1"),
    ]


def test_llama_con_la_clave_y_devuelve_json():
    t = Transporte(_json(200, {"userid": 7}))
    assert ApiAtenea(token=lambda: "TOK", transporte=t).llamar("core_webservice_get_site_info") == {"userid": 7}
    cuerpo = urllib.parse.parse_qs(t.peticiones[0][3].decode())
    assert cuerpo["wstoken"] == ["TOK"] and cuerpo["wsfunction"] == ["core_webservice_get_site_info"]


def test_funcion_de_escritura_no_sale_a_la_red():
    t = Transporte()
    with pytest.raises(AteneaError) as error:
        ApiAtenea(token=lambda: "TOK", transporte=t).llamar("mod_assign_save_submission")
    assert error.value.estado == "funcion_no_autorizada" and t.peticiones == []


def test_clave_invalida_pide_reautorizar_sin_citarla():
    t = Transporte(_json(200, {"exception": "x", "errorcode": "invalidtoken", "message": "Invalid token"}))
    with pytest.raises(AteneaError) as error:
        ApiAtenea(token=lambda: "TOK-SECRETO", transporte=t).llamar("core_webservice_get_site_info")
    assert error.value.estado == "reautorizar" and "TOK-SECRETO" not in str(error.value)


def test_descarga_pluginfile_por_webservice_con_token():
    t = Transporte(Respuesta(200, {"content-type": "application/pdf"}, b"%PDF"))
    ApiAtenea(token=lambda: "TOK", transporte=t).descargar("https://atenea.upc.edu/pluginfile.php/1/mod_resource/content/0/a.pdf?forcedownload=1")
    partes = urllib.parse.urlsplit(t.peticiones[0][1])
    assert partes.path == "/webservice/pluginfile.php/1/mod_resource/content/0/a.pdf"
    assert urllib.parse.parse_qs(partes.query) == {"forcedownload": ["1"], "token": ["TOK"]}


def test_descarga_fuera_de_pluginfile_se_rechaza():
    with pytest.raises(AteneaError):
        ApiAtenea(token=lambda: "TOK", transporte=Transporte()).descargar("https://atenea.upc.edu/login/logout.php")


def test_un_401_despues_de_refrescar_es_sesion_caducada_y_no_un_404(tmp_path):
    """Distinguir «el adjunto ya no existe» de «la API ya no me deja entrar»."""
    t = Transporte(_json(401, {}), _json(200, {"access_token": "A2", "expires_in": 10}), _json(401, {}))
    api, _ = _api(tmp_path, t, token={"refresh_token": "R1", "access_token": "A1", "caduca": 99999})
    with pytest.raises(ApiRacoError) as error:
        api.descargar("https://api.fib.upc.edu/v2/jo/avisos/adjunt/1")
    assert error.value.estado == "sesion_caducada"
