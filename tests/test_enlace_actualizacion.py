"""`/api/actualizacion` en `secre-enlace-t3` (contratos-app §6) y su evento SSE."""

from __future__ import annotations

import pytest

from lasecre import actualizar as act
from lasecre import actualizar_api, actualizar_cli
from tests.test_actualizar import Falso, firmantes_de_prueba, maquina, publicar  # noqa: F401 — fixtures
from tests.test_enlace_chat import SIN_AUTH, caja, pedir  # noqa: F401 — fixture

UID = "a1b2c3d4-0000-4000-8000-000000000001"


@pytest.fixture
def con_actualizador(caja, maquina, monkeypatch):
    a, falso = maquina
    monkeypatch.setattr(actualizar_cli, "actualizador", lambda: a)
    return caja, a, falso


@pytest.mark.parametrize("metodo, cuerpo", [("GET", None), ("POST", {"uid": UID}), ("PUT", {"canal": "nightly"})])
@pytest.mark.parametrize("cabeceras", range(len(SIN_AUTH)))
def test_sin_las_dos_llaves_es_403(con_actualizador, metodo, cuerpo, cabeceras):
    caja, a, falso = con_actualizador
    codigo, _, _ = pedir(caja, metodo, "/api/actualizacion", cuerpo, dict(SIN_AUTH[cabeceras]))
    assert codigo == 403
    assert a.estado().canal == "estable"
    assert not any("start" in o for o in falso.ordenes)


def test_get(con_actualizador):
    caja, a, falso = con_actualizador
    codigo, datos, _ = pedir(caja, "GET", "/api/actualizacion")
    assert codigo == 200
    assert datos["actual"]["version"] == "git-111"
    assert datos["canal"] == "estable" and datos["automatico"] is True
    assert datos["fuente"] is True and datos["disponible"] is None and datos["ultimo"] is None


def test_buscar_y_luego_instalar(con_actualizador):
    caja, a, falso = con_actualizador
    publicar(falso, "0.2.0", 2)
    codigo, datos, _ = pedir(caja, "POST", "/api/actualizacion", {"accion": "buscar"})
    assert codigo == 200 and datos["disponible"]["version"] == "0.2.0"
    codigo, datos, _ = pedir(caja, "POST", "/api/actualizacion", {"uid": UID})
    assert codigo == 202 and datos["fase"] == "buscando"
    assert falso.ordenes[-1][1:] == ["--user", "start", "--no-block", "lasecre-actualizar.service"]
    assert (a.raiz / actualizar_cli.MARCA_AHORA).exists()
    lanzadas = len(falso.ordenes)
    codigo, datos, _ = pedir(caja, "POST", "/api/actualizacion", {"uid": UID})
    assert codigo == 202 and datos.get("repetida") is True
    assert len(falso.ordenes) == lanzadas  # el mismo uid no la lanza dos veces


def test_no_lanza_dos_a_la_vez(con_actualizador):
    caja, a, falso = con_actualizador
    est = a.estado()
    est.fase = "probando"
    est.guardar(a.raiz)
    codigo, datos, _ = pedir(caja, "POST", "/api/actualizacion", {})
    assert codigo == 409


def test_put(con_actualizador):
    caja, a, falso = con_actualizador
    codigo, datos, _ = pedir(caja, "PUT", "/api/actualizacion", {"canal": "nightly", "automatico": False})
    assert codigo == 200 and datos["canal"] == "nightly" and datos["automatico"] is False
    assert pedir(caja, "PUT", "/api/actualizacion", {"canal": "beta"})[0] == 400
    assert pedir(caja, "PUT", "/api/actualizacion", {"automatico": "si"})[0] == 400
    assert pedir(caja, "PUT", "/api/actualizacion", {})[0] == 400


def test_evento_sse_solo_cuando_cambia_la_fase(maquina):
    a, falso = maquina
    visto, datos = actualizar_api.evento(a.raiz, None)
    assert datos is None
    assert actualizar_api.evento(a.raiz, visto) == (visto, None)
    publicar(falso, "0.2.0", 2)
    a.actualizar()
    visto, datos = actualizar_api.evento(a.raiz, visto)
    assert datos["fase"] == "hecho" and datos["version"] == "0.2.0"
    assert datos["ultimo"]["resultado"] == "hecho"
    assert actualizar_api.evento(a.raiz, visto)[1] is None


def test_estado_sin_estado_previo(tmp_path):
    a = act.Actualizador(raiz=tmp_path / "estado", perfil=tmp_path / "perfil",
                         disp=act.Disposicion(tmp_path / "nada"), sistema=Falso(tmp_path))
    codigo, datos = actualizar_api.manejar("GET", None, a)
    assert codigo == 200 and datos["actual"]["version"] is None and datos["fuente"] is False


def test_version_de_api(con_actualizador):
    caja, a, falso = con_actualizador
    from lasecre import version_api

    codigo, datos, _ = pedir(caja, "GET", "/api/instancia")
    assert codigo == 200 and datos["api"] == {"version": version_api.API, "minima_app": version_api.MINIMA_APP}
    cab = {**caja.auth, "X-Lasecre-Api": str(version_api.API)}
    codigo, datos, _ = pedir(caja, "GET", "/api/actualizacion", None, cab)
    assert datos["app"] == {"api": version_api.API, "compatible": True, "que_hacer": None}
    codigo, datos, _ = pedir(caja, "GET", "/api/actualizacion", None, {**caja.auth, "X-Lasecre-Api": "99"})
    assert datos["app"]["que_hacer"] == "actualizar_ordenador"
    assert pedir(caja, "GET", "/api/actualizacion")[1]["app"] is None


def test_de_la_app(monkeypatch):
    from lasecre import version_api

    monkeypatch.setattr(version_api, "API", 3)
    monkeypatch.setattr(version_api, "MINIMA_APP", 2)
    assert version_api.de_la_app("1")["que_hacer"] == "actualizar_app"
    assert version_api.de_la_app("2")["compatible"] is True
    assert version_api.de_la_app("4")["que_hacer"] == "actualizar_ordenador"
    assert version_api.de_la_app("x") is None and version_api.de_la_app(None) is None


def test_testflight_lo_da_el_ordenador(tmp_path, monkeypatch):
    from lasecre import version_api

    f = tmp_path / "app.json"
    f.write_text('{"testflight": ""}')
    assert version_api.testflight(f) == ""
    f.write_text('{"testflight": "https://testflight.apple.com/join/AbCdEf12"}')
    assert version_api.testflight(f) == "https://testflight.apple.com/join/AbCdEf12"
    f.write_text('{"testflight": "https://malo.example/join"}')
    assert version_api.testflight(f) == ""
    monkeypatch.setattr(version_api, "testflight", lambda ruta=None: "https://testflight.apple.com/join/X")
    assert version_api.datos()["testflight"] == "https://testflight.apple.com/join/X"
