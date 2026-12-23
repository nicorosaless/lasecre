"""El canal de los avisos: la app, por APNs (`lasecre.canales.CanalApns`)."""

from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

from lasecre import avisos, canales
from lasecre.canales import CanalError, SinConfigurar
from lasecre.eventos import Evento
from tests.test_avisos import CanalFalso

AVISO = {
    "title": "CI rojo en demo (main)",
    "subtitle": "CI",
    "markdown": "falla «test» en main\n\n[Abrir en GitHub](https://example.test/run/1)",
    "group": "ci",
    "level": "timeSensitive",
    "url": "https://example.test/run/1",
    "id": "s0123456789abcdef0123",
}


DIA = datetime(2026, 11, 24, 9, 0, tzinfo=timezone.utc)


def _evento(**cambios) -> Evento:
    base = {"clave": "ci:demo:main:test", "origen": "ci", "grupo": "ci",
            "titulo": "CI rojo en demo (main)", "resumen": "falla «test» en main"}
    base.update(cambios)
    return Evento.desde_dict(base)


def _repartidor(tmp_path, canal_tg, **kw):
    return avisos.Repartidor(tmp_path, reloj=lambda: DIA, telegram=canal_tg,
                             reflejo=lambda *a: True, bot="secre_prueba_bot", reglas=[], **kw)


class EmisorApns:
    def __init__(self, estado=200, razon=""):
        self.envios = []
        self.estado, self.razon = estado, razon

    def enviar(self, clave, envios):
        self.envios += envios
        return [{"apns": e["apns"], "estado": self.estado, "razon": self.razon} for e in envios]


@pytest.fixture(autouse=True)
def _sesiones_de_la_secre_vivas(monkeypatch):
    """Las instalaciones de La secre de estos tests no tienen sesión emparejada."""
    from lasecre import apns

    monkeypatch.setattr(apns.Dispositivos, "destinos", apns.Dispositivos.todos)


def _app(tmp_path, emisor, dispositivo=True, **kw):
    from lasecre import apns

    apns.emparejamiento(tmp_path / "clave")
    if dispositivo:
        apns.Dispositivos(tmp_path).registrar("ab" * 32, "produccion", app=apns.NARU,
                                              dispositivo="d_12345678")
    return canales.CanalApns(tmp_path, emisor=emisor, ruta_clave=tmp_path / "clave", **kw)


def test_la_app_manda_el_aviso_cifrable_con_su_fuente_y_el_codigo(tmp_path):
    emisor = EmisorApns()
    app = _app(tmp_path, emisor, agrupar="grupo", fuente_de=lambda sid: {"nombre": sid})
    assert app.disponible
    app.enviar({**AVISO, "aviso": "ab12cd34", "copy": "481516"})
    [envio] = emisor.envios
    assert envio["entorno"] == "produccion" and envio["cuerpo"]["aps"]["thread-id"] == "secre.ci"
    claro = json.loads(envio["claro"])
    assert claro["id"] == "ab12cd34" and claro["copiar"] == "481516"
    assert claro["fuente"] == {"nombre": "ab12cd34"}


def test_la_app_sin_emparejar_o_sin_dispositivos_no_esta_disponible(tmp_path):
    assert not _app(tmp_path, EmisorApns(), dispositivo=False).disponible
    sin_clave = canales.CanalApns(tmp_path / "otro", ruta_clave=tmp_path / "no-existe")
    assert not sin_clave.disponible
    with pytest.raises(SinConfigurar):
        sin_clave.enviar(AVISO)


def test_con_solo_la_app_avisos_emparejada_no_hay_canal(tmp_path):
    """Avisos ya no recibe alertas: sin La secre, el aviso se queda en la Bandeja."""
    from lasecre import apns

    app = _app(tmp_path, EmisorApns(), dispositivo=False)
    apns.Dispositivos(tmp_path).registrar("cd" * 32, "produccion", app=apns.TOPIC)
    assert not app.disponible


def test_la_app_rechazada_es_canalerror_y_quita_el_dispositivo_muerto(tmp_path):
    app = _app(tmp_path, EmisorApns(410, "Unregistered"))
    with pytest.raises(CanalError) as error:
        app.enviar(AVISO)
    assert "Unregistered" in str(error.value) and not app.disponible


def test_la_app_borra_con_un_push_de_fondo(tmp_path):
    emisor = EmisorApns()
    _app(tmp_path, emisor).borrar("s1")
    [envio] = emisor.envios
    assert envio["cabeceras"]["apns-push-type"] == "background"
    assert envio["cuerpo"]["borrar"] == ["s1"] and envio["claro"] is None


def test_el_repartidor_va_a_la_app_diga_lo_que_diga_un_avisos_toml_de_antes(tmp_path, monkeypatch):
    toml = tmp_path / "avisos.toml"
    toml.write_text('canal = "bark"\nagrupar = "grupo"\n[canales]\ncaja = "ambos"\n')
    monkeypatch.setenv("SECRETARIA_AVISOS_TOML", str(toml))
    rep = _repartidor(tmp_path, CanalFalso())
    assert isinstance(rep.app, canales.CanalApns) and rep.app.agrupar == "grupo"


def test_el_repartidor_manda_y_borra_por_la_app(tmp_path):
    emisor = EmisorApns()
    rep = _repartidor(tmp_path, CanalFalso(), app=_app(tmp_path, emisor))
    assert rep.emitir(_evento()) == "enviado"
    claro = json.loads(emisor.envios[0]["claro"])
    assert claro["titulo"] == "CI rojo en demo (main)" and len(claro["id"]) == 8
    assert rep.emitir(_evento(estado="resuelto")) == "borrado"
    assert emisor.envios[-1]["cuerpo"]["borrar"] == [claro["colapso"]]
