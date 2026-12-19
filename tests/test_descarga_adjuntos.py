"""Un adjunto de aviso con enlace viejo se vuelve a buscar antes de rendirse.

Caso real (2026-11-16): tres `descargar_fichero` seguidos con «no_encontrado:
/v2/jo/avisos/adjunt/129485…» porque la secre usó ids de un listado anterior;
el listado del momento ya traía otros. El 25 % de las descargas fallaba así.
"""

from __future__ import annotations

import pytest

from lasecre_upc import acciones as upc
from lasecre_upc.raco.api import ApiRacoError, Respuesta
from lasecre.rutas import Rutas
from lasecre.servicio import Servicio

BASE = "https://api.fib.upc.edu/v2/jo/avisos/adjunt/"


def avisos(*adjuntos):
    return {"count": 1, "results": [{"id": 7, "titol": "Transparències", "adjunts": [
        {"nom": nombre, "tipus_mime": "application/pdf", "url": f"{BASE}{i}?format=json"}
        for nombre, i in adjuntos]}]}


class ApiFalsa:
    def __init__(self, listados, vivos):
        self.listados = list(listados)
        self.vivos = vivos            # id de adjunto -> bytes
        self.descargas = []

    def get(self, ruta, parametros=None):
        assert ruta == "jo/avisos"
        return self.listados.pop(0) if len(self.listados) > 1 else self.listados[0]

    def descargar(self, url):
        self.descargas.append(url)
        ident = url.split("/adjunt/")[1].split("?")[0]
        if ident not in self.vivos:
            raise ApiRacoError("no_encontrado", f"/v2/jo/avisos/adjunt/{ident}")
        return Respuesta(200, {"content-type": "application/pdf",
                               "content-disposition": 'attachment; filename="CBR.pdf"'},
                         self.vivos[ident])


@pytest.fixture
def servicio(tmp_path):
    with Servicio(Rutas(raiz_estado=tmp_path / "estado"),
                  propietario=7) as s:
        yield s


def test_un_enlace_viejo_se_cambia_por_el_del_listado_nuevo(servicio, monkeypatch):
    api = ApiFalsa([avisos(("CBR.pdf", "100")), avisos(("CBR.pdf", "200"))], {"200": b"%PDF"})
    monkeypatch.setattr(upc, "_api_raco", lambda _servicio: api)
    assert upc.raco_api(servicio, "jo/avisos")["ok"]          # la secre ve el 100

    r = upc.descargar_fichero(servicio, f"{BASE}100?format=json", "Q5/SBC")
    assert r["ok"] is True and r["via"] == "api"
    assert r["enlace_renovado"] == f"{BASE}200?format=json"
    assert [u.split("/adjunt/")[1] for u in api.descargas] == ["100?format=json", "200?format=json"]


def test_sin_saber_de_que_aviso_era_lo_dice_con_el_arreglo(servicio, monkeypatch):
    api = ApiFalsa([avisos(("Otro.pdf", "300"))], {"300": b"x"})
    monkeypatch.setattr(upc, "_api_raco", lambda _servicio: api)
    r = upc.descargar_fichero(servicio, f"{BASE}100?format=json", "Q5/SBC")
    assert r["ok"] is False and r["estado"] == "no_encontrado"
    assert "jo/avisos" in r["error"] and "enlace" in r["error"]


def test_si_el_adjunto_ya_no_esta_en_el_aviso_no_reintenta_a_ciegas(servicio, monkeypatch):
    api = ApiFalsa([avisos(("CBR.pdf", "100")), avisos(("Otro.pdf", "300"))], {"300": b"x"})
    monkeypatch.setattr(upc, "_api_raco", lambda _servicio: api)
    upc.raco_api(servicio, "jo/avisos")
    r = upc.descargar_fichero(servicio, f"{BASE}100?format=json", "Q5/SBC")
    assert r["ok"] is False and r["estado"] == "no_encontrado"
    assert api.descargas == [f"{BASE}100?format=json"]
