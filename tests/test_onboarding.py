"""El onboarding, lado ordenador (contratos-app §2): `lasecre.onboarding` y sus rutas en el enlace."""

from __future__ import annotations

import json
from datetime import timedelta

import pytest

from lasecre import onboarding as ob
from tests.test_enlace_chat import SIN_AUTH, caja, pedir  # noqa: F401 — fixture
from tests.test_onboarding_v2 import con_cerebro
from tests.test_setup import ent  # noqa: F401 — fixture


class Maquina:
    """Lo que las sondas ven: se cambia a mano en cada test."""

    def __init__(self) -> None:
        self.emparejado = True
        self.modelo = None
        self.composio = True
        self.apps = {"gmail": False, "googlecalendar": False}
        self.upc = ("apagado", "Campus virtual")
        self.gh = ("apagado", "Sin cuenta")
        self.pedidas: list[tuple] = []

    def sondas(self) -> ob.Sondas:
        def enlace_app(app, volver):
            self.pedidas.append(("app", app, volver))
            return f"https://accounts.google.com/o/oauth2/{app}"

        def empezar_github():
            self.pedidas.append(("github",))
            return ob.DISPOSITIVO_GITHUB, "Código ABCD-1234"

        return ob.Sondas(
            ordenador=lambda: ("encendido", "Emparejado") if self.emparejado else ("apagado", "Sin iPhone"),
            modelo=lambda: ("encendido", self.modelo) if self.modelo else ("apagado", "Falta elegir el modelo"),
            apps=lambda: dict(self.apps) if self.composio else None,
            github=lambda: self.gh,
            url_ordenador=lambda: "https://caja.tail0000.ts.net:8469/",
            enlace_app=enlace_app,
            modulos=lambda: [ob.NodoModulo(
                "campus", "Campus virtual", "campus", lambda: self.upc,
                lambda: (self.pedidas.append(("activar", "campus")), "Entra en el campus desde tu ordenador")[1],
                icono="uni", espera="Esperando al campus…", ficha={"resumen": "Leo tus entregas."},
                para=("estudio", "las_dos"))],
            empezar_github=empezar_github,
        )


@pytest.fixture
def maq():
    return Maquina()


def _por_id(nodos):
    return {n["id"]: n for n in nodos}


def test_estado_inicial(tmp_path, maq):
    e = ob.estado(tmp_path, maq.sondas())
    assert e["ok"] and e["hecho"] is False and e["perfil"] == {}
    n = _por_id(e["nodos"])
    assert list(n) == ["ordenador", "modelo", "correo", "calendario", "campus"]
    assert n["campus"]["recomendado"] is False  # sin perfil
    assert n["ordenador"] == {"id": "ordenador", "estado": "encendido", "detalle": "Emparejado", "requerido": True}
    assert n["modelo"]["requerido"] and n["modelo"]["conectar"] == {"tipo": "clave"}
    assert n["correo"]["conectar"] == {"tipo": "oauth"} and n["correo"]["requerido"] is False


def test_el_perfil_decide_los_nodos(tmp_path, maq):
    # `centro` lo mandaba la app de antes: se acepta y no se guarda.
    ob.guardar_perfil(tmp_path, {"nombre": "  Marta  ", "dedicacion": "estudio", "centro": "upc",
                                 "primero": "plazos", "tecnico": True})
    e = ob.estado(tmp_path, maq.sondas())
    assert e["perfil"] == {"nombre": "Marta", "dedicacion": "estudio", "primero": "plazos", "tecnico": True}
    assert [n["id"] for n in e["nodos"]] == ["ordenador", "modelo", "correo", "calendario", "github", "campus"]
    campus = _por_id(e["nodos"])["campus"]
    assert campus["recomendado"] is True and campus["nombre"] == "Campus virtual" and campus["modulo"] == "campus"
    assert campus["icono"] == "uni" and campus["conectar"] == {"tipo": "web"} and campus["ficha"]["resumen"]
    ob.guardar_perfil(tmp_path, {"dedicacion": "trabajo", "tecnico": False})
    e = ob.estado(tmp_path, maq.sondas())
    assert e["perfil"] == {"dedicacion": "trabajo", "tecnico": False}
    assert [n["id"] for n in e["nodos"]] == ["ordenador", "modelo", "correo", "calendario", "campus"]
    assert _por_id(e["nodos"])["campus"]["recomendado"] is False


@pytest.mark.parametrize("perfil, motivo", [
    ({"dedicacion": "jubilado"}, "dedicacion"),
    ({"tecnico": "si"}, "tecnico"),
    ({"nombre": "x" * 61}, "nombre"),
    ({"edad": 30}, "edad"),
    ([], "objeto"),
])
def test_perfil_invalido(tmp_path, perfil, motivo):
    with pytest.raises(ob.Invalido, match=motivo):
        ob.guardar_perfil(tmp_path, perfil)


def test_conectar_correo_da_el_enlace_de_google_y_queda_conectando(tmp_path, maq):
    r = ob.conectar(tmp_path, "correo", maq.sondas(), "secre://onboarding")
    assert r == {"ok": True, "url": "https://accounts.google.com/o/oauth2/gmail", "detalle": "Esperando a Google"}
    assert maq.pedidas == [("app", "gmail", "secre://onboarding")]
    n = _por_id(ob.nodos(tmp_path, maq.sondas()))
    assert n["correo"]["estado"] == "conectando" and n["correo"]["detalle"] == "Esperando a Google"
    assert n["calendario"]["estado"] == "apagado"


def test_sin_composio_manda_a_la_web_del_ordenador(tmp_path, maq):
    maq.composio = False
    r = ob.conectar(tmp_path, "calendario", maq.sondas())
    assert r["url"] == "https://caja.tail0000.ts.net:8469/" and "Composio" in r["detalle"]


def test_modelo_modulo_y_github(tmp_path, maq):
    assert ob.conectar(tmp_path, "modelo", maq.sondas())["url"].endswith(":8469/")
    r = ob.conectar(tmp_path, "campus", maq.sondas())
    assert ("activar", "campus") in maq.pedidas and r["url"].endswith(":8469/")
    assert r["detalle"] == "Entra en el campus desde tu ordenador"
    assert _por_id(ob.nodos(tmp_path, maq.sondas()))["campus"]["estado"] == "conectando"
    with pytest.raises(ob.Invalido):
        ob.conectar(tmp_path, "universidad", maq.sondas())
    r = ob.conectar(tmp_path, "github", maq.sondas())
    assert r == {"ok": True, "url": "https://github.com/login/device", "detalle": "Código ABCD-1234"}
    with pytest.raises(ob.Invalido):
        ob.conectar(tmp_path, "ordenador", maq.sondas())
    with pytest.raises(ob.Invalido):
        ob.conectar(tmp_path, "telegram", maq.sondas())


def test_el_conectando_caduca(tmp_path, maq, monkeypatch):
    ob.conectar(tmp_path, "correo", maq.sondas())
    luego = ob._ahora() + ob.CONECTANDO_MAX + timedelta(seconds=1)
    assert _por_id(ob.nodos(tmp_path, maq.sondas(), ahora=luego))["correo"]["estado"] == "apagado"
    assert ob.hay_conectando(tmp_path, ahora=luego) is False


def test_una_sonda_rota_solo_apaga_su_nodo(tmp_path, maq):
    s = maq.sondas()
    s.modelo = lambda: 1 / 0
    n = _por_id(ob.nodos(tmp_path, s))
    assert n["modelo"]["estado"] == "error" and "ZeroDivisionError" in n["modelo"]["detalle"]
    assert n["ordenador"]["estado"] == "encendido"


def test_fin(tmp_path, maq):
    assert ob.fin(tmp_path) == {"ok": True}
    assert ob.estado(tmp_path, maq.sondas())["hecho"] is True


class Reloj:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def test_vigilante_enciende_en_directo(tmp_path, maq):
    reloj = Reloj()
    v = ob.Vigilante(tmp_path, maq.sondas, cada_s=3, reloj=reloj)
    assert v.mirar() == []  # nada conectando: ni pregunta
    ob.conectar(tmp_path, "correo", maq.sondas())
    assert v.mirar() == []  # la primera vista solo se apunta
    reloj.t = 1
    maq.apps["gmail"] = True
    assert v.mirar() == []  # antes de 3 s no vuelve a mirar
    reloj.t = 4
    cambios = v.mirar()
    assert cambios == [{"id": "correo", "estado": "encendido", "detalle": "Gmail", "requerido": False,
                        "conectar": {"tipo": "oauth"}}]
    assert ob.hay_conectando(tmp_path) is False  # encendido: deja de vigilar
    reloj.t = 10
    assert v.mirar() == []


# --- las rutas en el enlace ------------------------------------------------------------------


@pytest.fixture
def con_sondas(caja, maq, ent, tmp_path, monkeypatch):  # noqa: F811
    ent.raiz = tmp_path                              # la misma que sirve el enlace
    monkeypatch.setattr(caja.puente, "sondas_onboarding", staticmethod(maq.sondas))
    monkeypatch.setattr(caja.puente, "entorno_onboarding", staticmethod(lambda: ent))
    return caja


RUTAS = [("GET", "/api/onboarding", None), ("PUT", "/api/onboarding/perfil", {"dedicacion": "estudio"}),
         ("POST", "/api/onboarding/nodos/correo/conectar", {"volver": "lasecre://onboarding"}),
         ("POST", "/api/onboarding/fin", {})]


@pytest.mark.parametrize("metodo, ruta, cuerpo", RUTAS)
@pytest.mark.parametrize("cabeceras", range(len(SIN_AUTH)))
def test_sin_las_dos_llaves_es_403(con_sondas, maq, metodo, ruta, cuerpo, cabeceras):
    codigo, _, _ = pedir(con_sondas, metodo, ruta, cuerpo, dict(SIN_AUTH[cabeceras]))
    assert codigo == 403
    assert maq.pedidas == []


def test_recorrido_por_http(con_sondas, maq, ent, tmp_path):  # noqa: F811
    c = con_sondas
    codigo, datos, _ = pedir(c, "GET", "/api/onboarding")
    assert codigo == 200 and datos["hecho"] is False and len(datos["nodos"]) == 5
    codigo, datos, _ = pedir(c, "PUT", "/api/onboarding/perfil", {"nombre": "Marta", "dedicacion": "las_dos",
                                                                  "centro": "upc", "tecnico": True})
    assert codigo == 200 and "centro" not in datos["perfil"]
    assert pedir(c, "PUT", "/api/onboarding/perfil", {"dedicacion": "x"})[0] == 400
    # Una app de antes manda `lasecre://onboarding`; su esquema registrado es `secre://`.
    codigo, datos, _ = pedir(c, "POST", "/api/onboarding/nodos/correo/conectar", {"volver": "lasecre://onboarding"})
    assert codigo == 200 and datos["url"].startswith("https://accounts.google.com/")
    assert maq.pedidas[-1] == ("app", "gmail", "secre://onboarding")
    assert pedir(c, "POST", "/api/onboarding/nodos/correo/conectar", {"volver": "https://malo.example"})[0] == 400
    codigo, datos, _ = pedir(c, "GET", "/api/onboarding")
    nodos = _por_id(datos["nodos"])
    assert nodos["correo"]["estado"] == "conectando" and "campus" in nodos and "github" in nodos
    assert datos["v"] == 2 and datos["paso"] == "cerebro"
    codigo, datos, _ = pedir(c, "POST", "/api/onboarding/fin", {})
    assert codigo == 409 and pedir(c, "GET", "/api/onboarding")[1]["hecho"] is False
    con_cerebro(ent, {"gmail"})
    assert pedir(c, "POST", "/api/onboarding/fin", {})[1] == {"ok": True}
    assert pedir(c, "GET", "/api/onboarding")[1]["hecho"] is True
    assert pedir(c, "DELETE", "/api/onboarding")[0] == 405
    assert pedir(c, "GET", "/api/onboarding/nada")[0] == 404
    guardado = json.loads((tmp_path / ob.FICHERO).read_text())
    assert guardado["perfil"]["nombre"] == "Marta" and guardado["hecho"] is True


def test_vigilante_primera_vista_con_algo_ya_encendido(tmp_path, maq):
    """La app abre el SSE después de que Google ya haya contestado: el nodo llega igual."""
    ob.conectar(tmp_path, "correo", maq.sondas())
    maq.apps["gmail"] = True
    cambios = ob.Vigilante(tmp_path, maq.sondas, reloj=Reloj()).mirar()
    assert [n["id"] for n in cambios] == ["correo"]


def test_sse_manda_conexion_en_directo(con_sondas, maq, monkeypatch):
    """Con el SSE abierto, cuando Google acepta, llega `event: conexion` sin pedir nada."""
    import http.client
    import threading
    import time

    c = con_sondas
    monkeypatch.setattr(c.puente, "sondeo_s", 0.05)
    monkeypatch.setattr(c.puente, "cada_onboarding_s", 0.05)
    assert pedir(c, "POST", "/api/onboarding/nodos/correo/conectar", {})[0] == 200
    conexion = http.client.HTTPConnection("127.0.0.1", c.puerto, timeout=10)
    conexion.request("GET", "/api/chat/eventos", headers=c.iphone)
    r = conexion.getresponse()
    assert r.status == 200
    threading.Timer(0.3, lambda: maq.apps.__setitem__("gmail", True)).start()
    limite = time.monotonic() + 8
    evento, datos = None, None
    while time.monotonic() < limite:
        linea = r.fp.readline().decode().strip()
        if linea.startswith("event: "):
            evento = linea[7:]
        elif linea.startswith("data: ") and evento == "conexion":
            datos = json.loads(linea[6:])
            break
    conexion.close()
    assert datos == {"nodo": {"id": "correo", "estado": "encendido", "detalle": "Gmail", "requerido": False,
                              "conectar": {"tipo": "oauth"}}}
