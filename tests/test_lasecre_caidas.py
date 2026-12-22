"""Caídas (plan-triggers §6, contrato de la app §5): latido, «Mientras estaba
apagada…», el estado del modelo y `POST /api/reconectar` con un systemctl falso."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from lasecre import caidas, eventos, modelo_directo
from lasecre.vigilancias import EstadoVigilancia
from tests.test_enlace_chat import SIN_AUTH, caja, pedir  # noqa: F401 — fixture
from tests.test_lasecre_triggers import T0, Caja, _msg, _plazo

UID = "reco-0000-0001"


@pytest.fixture(autouse=True)
def _reglas(tmp_path, monkeypatch):
    monkeypatch.setenv("SECRETARIA_AVISOS_REGLAS", str(tmp_path / "reglas.toml"))
    monkeypatch.setenv("SECRE_CONEXIONES", str(tmp_path / "conexiones.json"))


# --- latido y hueco ----------------------------------------------------------------------

def test_sin_latido_no_hay_hueco_y_con_uno_viejo_si(tmp_path):
    assert caidas.al_arrancar(tmp_path, T0) is None          # la primera vez
    assert caidas.al_arrancar(tmp_path, T0 + timedelta(minutes=5)) is None
    hueco = caidas.al_arrancar(tmp_path, T0 + timedelta(hours=8))
    assert hueco == (T0 + timedelta(minutes=5), T0 + timedelta(hours=8))
    assert caidas.dormida(tmp_path) == {"desde": "2026-12-15T10:05:00+01:00",
                                        "hasta": "2026-12-15T18:00:00+01:00"}


def test_servicios_dice_como_esta_cada_cosa(tmp_path):
    vacio = caidas.servicios(tmp_path, T0, conexiones={})
    assert {k: v["estado"] for k, v in vacio.items()} == {
        "secre": "desconocido", "modelo": "desconocido", "conexiones": "desconocido"}
    caidas.latir(tmp_path, T0)
    caidas.anotar_modelo(tmp_path, "respaldo", ahora=T0)
    bien = caidas.servicios(tmp_path, T0 + timedelta(seconds=30),
                            conexiones={"gmail": {"fallos_seguidos": 0}})
    assert bien["secre"]["estado"] == "bien" and bien["conexiones"]["estado"] == "bien"
    assert bien["modelo"] == {"estado": "respaldo", "detalle": "Va con el modelo de respaldo",
                              "desde": "2026-12-15T10:00:00+01:00"}
    mal = caidas.servicios(tmp_path, T0 + timedelta(minutes=5),
                           conexiones={"gmail": {"fallos_seguidos": 2}, "calendar": {}})
    assert mal["secre"] == {"estado": "mal", "detalle": "No da señales",
                            "desde": "2026-12-15T10:00:00+01:00"}
    assert mal["conexiones"] == {"estado": "mal", "detalle": "No responde: gmail", "caidas": ["gmail"]}


def test_el_modelo_directo_anota_respaldo_y_caida():
    estados = []

    def abrir(peticion, tiempo):
        if "principal" in peticion.full_url:
            raise OSError("caído")
        import io

        return io.BytesIO(b'data: {"choices": [{"delta": {"content": "Hola"}}]}\n\ndata: [DONE]\n')

    modelo = modelo_directo.Modelo([modelo_directo.Destino("http://principal/v1"),
                                    modelo_directo.Destino("http://respaldo/v1", nombre="respaldo")],
                                   abrir=abrir)
    modelo.anotar = estados.append
    assert "".join(modelo.stream([])) == "Hola" and estados == ["respaldo"]
    solo = modelo_directo.Modelo([modelo_directo.Destino("http://principal/v1")], abrir=abrir)
    solo.anotar = estados.append
    with pytest.raises(modelo_directo.ModeloCaido):
        list(solo.stream([]))
    assert estados == ["respaldo", "mal"]


# --- «Mientras estaba apagada…» --------------------------------------------------------------

@pytest.fixture
def motor(tmp_path):
    return Caja(tmp_path)


def test_al_volver_se_ponen_al_dia_los_triggers_y_sale_un_resumen(motor):
    motor.crear("respuesta", hilo="18c0ffee", quien="Rosa", asunto="Turnos")
    plazo = _plazo(motor, 9)
    motor.crear("plazo", plazo=plazo["id"])
    motor.motor.latir(T0)
    motor.pasar()
    # Apagada ocho horas y media: contesta Rosa y el plazo se queda a 30 min.
    motor.correo.hilos["18c0ffee"] = [_msg("m1", "Rosa <rosa@x.com>", "Re: Turnos",
                                           T0 + timedelta(hours=2))]
    motor.ahora = T0 + timedelta(hours=8, minutes=30)
    resumen = motor.motor.al_volver(motor.ahora)
    assert resumen.titulo == "Mientras estaba apagada (de 10:00 a 18:30) pasaron 2 cosas"
    assert "- Ha contestado Rosa" in resumen.detalle_md
    por_titulo = {e.titulo: e for e in motor.emitidos}
    # Lo atrasado no suena una a una; lo que sigue siendo crítico, sí.
    assert por_titulo["Ha contestado Rosa"].urgencia == "baja"
    [antes, critico] = [e for e in motor.emitidos if e.titulo.startswith("«Práctica 3")]
    assert antes.urgencia == "alta" and critico.urgencia == "critica"   # el de 24 h, antes de apagarse
    assert resumen.contexto["origen_app"] == "sistema" and len(resumen.contexto["ids"]) == 2
    assert motor.bandeja()[eventos.Libro(motor.raiz).por_clave(resumen.clave).short_id]["importante"]
    # Una segunda vuelta seguida no repite el resumen.
    assert motor.motor.al_volver(motor.ahora + timedelta(seconds=5)) is None


def test_al_volver_sin_nada_que_contar_no_hay_resumen(motor):
    motor.motor.latir(T0)
    assert motor.motor.al_volver(T0 + timedelta(hours=3)) is None
    assert motor.emitidos == []


def test_el_vigilante_se_pone_al_dia_en_su_primera_pasada(motor):
    from lasecre.vigilante import Vigilante

    class Interceptor:
        almacen = motor.almacen
        buzon = type("B", (), {"barrer": staticmethod(lambda ahora: None)})()

    motor.almacen.sin_avisar = lambda ahora: []
    motor.almacen.sesion = lambda: None
    hecho = motor.crear("tarea", tarea="nav-1", descripcion="Reservar mesa")
    motor.motor.anotar_tarea({"id": "nav-1", "estado": "hecha"})
    caidas.latir(motor.raiz, T0 - timedelta(hours=2))
    Vigilante(Interceptor(), lambda s, ses: None, reloj=lambda: T0, motor=motor.motor).paso()
    assert motor.vig(hecho["id"]).estado is EstadoVigilancia.HECHA
    assert any(e.titulo.startswith("Mientras estaba apagada") for e in motor.emitidos)
    assert caidas.ultimo_latido(motor.raiz) == T0


def test_la_salud_del_modelo_desde_los_hooks_del_plugin(tmp_path):
    import importlib.util
    import sys
    from pathlib import Path

    spec = importlib.util.spec_from_file_location(
        "plugin_lasecre_caidas", Path(__file__).resolve().parents[1] / "plugin" / "lasecre" / "__init__.py")
    plugin = importlib.util.module_from_spec(spec)
    sys.modules["plugin_lasecre_caidas"] = plugin
    spec.loader.exec_module(plugin)
    hooks = plugin.SaludModeloHooks(tmp_path, "modelo-principal")
    hooks.tras_llamada(model="modelo-principal")
    assert caidas.servicios(tmp_path, conexiones={})["modelo"]["estado"] == "bien"
    hooks.tras_llamada(model="otro-de-respaldo")
    assert caidas.servicios(tmp_path, conexiones={})["modelo"]["estado"] == "respaldo"
    hooks.tras_error(error="timeout")
    assert caidas.servicios(tmp_path, conexiones={})["modelo"]["estado"] == "mal"


# --- por el enlace -------------------------------------------------------------------------

def test_la_instancia_trae_servicios_y_dormida(caja):
    caidas.latir(caja.raiz)
    codigo, datos, _ = pedir(caja, "GET", "/api/instancia")
    assert codigo == 200
    assert datos["maquina"]["servicios"]["secre"]["estado"] == "bien"
    assert datos["maquina"]["dormida"] is None


def test_reconectar_reinicia_si_la_secre_no_da_senales(caja):
    llamadas = []

    def reiniciar():
        llamadas.append("restart")
        caidas.latir(caja.raiz)          # el gateway falso vuelve y late
        return True

    caja.puente.reiniciar_gateway = reiniciar
    caja.puente.sondear_conexiones = lambda: llamadas.append("sonda") or True
    caja.puente.espera_reconectar_s = 3.0
    caidas.latir(caja.raiz, datetime.now(timezone.utc) - timedelta(minutes=30))
    assert pedir(caja, "GET", "/api/instancia")[1]["maquina"]["servicios"]["secre"]["estado"] == "mal"
    codigo, datos, _ = pedir(caja, "POST", "/api/reconectar", {"uid": UID})
    assert codigo == 200 and datos["hecho"] == ["secre", "conexiones"]
    assert datos["servicios"]["secre"]["estado"] == "bien" and llamadas == ["restart", "sonda"]
    # El mismo uid: la misma respuesta, sin volver a reiniciar; otro enseguida: 429.
    assert pedir(caja, "POST", "/api/reconectar", {"uid": UID})[1] == datos
    codigo, otro, _ = pedir(caja, "POST", "/api/reconectar", {"uid": "reco-0000-0002"})
    assert codigo == 429 and 0 < otro["reintentar_en"] <= 30
    assert llamadas == ["restart", "sonda"]


def test_reconectar_con_la_secre_bien_solo_prueba_las_conexiones(caja):
    llamadas = []
    caja.puente.reiniciar_gateway = lambda: llamadas.append("restart")
    caja.puente.sondear_conexiones = lambda: llamadas.append("sonda")
    caidas.latir(caja.raiz)
    codigo, datos, _ = pedir(caja, "POST", "/api/reconectar", {"uid": UID})
    assert codigo == 200 and datos["hecho"] == ["conexiones"] and llamadas == ["sonda"]
    assert pedir(caja, "POST", "/api/reconectar", {"uid": "x"})[0] == 400


@pytest.mark.parametrize("cabeceras", SIN_AUTH)
def test_reconectar_pide_las_dos_llaves(caja, cabeceras):
    caja.puente.reiniciar_gateway = lambda: pytest.fail("no debía reiniciar")
    assert pedir(caja, "POST", "/api/reconectar", {"uid": UID}, cabeceras)[0] == 403


# --- el latido no depende de lo que tarde una pasada ------------------------------------------

def _vigilante_con_pasada_lenta(motor, monkeypatch, **extra):
    """Un vigilante cuya primera pasada se queda esperando a una fuente. Devuelve (vigilante, soltar)."""
    import threading

    from lasecre.vigilante import Vigilante

    class Interceptor:
        almacen = motor.almacen
        buzon = None

    motor.almacen.sin_avisar = lambda ahora: []
    motor.almacen.sesion = lambda: None
    dentro, soltar = threading.Event(), threading.Event()

    def pasada(ahora=None, *, todas=False):
        dentro.set()
        soltar.wait(5)
        return []

    monkeypatch.setattr(motor.motor, "pasada", pasada)
    v = Vigilante(Interceptor(), lambda s, ses: None, reloj=lambda: motor.ahora, motor=motor.motor,
                  cada_latido_s=0.01, **extra)
    v.arrancar()
    assert dentro.wait(5)
    return v, soltar


def _espera(condicion, segundos=2.0) -> bool:
    import time

    limite = time.monotonic() + segundos
    while time.monotonic() < limite:
        if condicion():
            return True
        time.sleep(0.01)
    return False


def test_una_pasada_lenta_no_para_el_latido(motor, monkeypatch):
    """21-12-2026: la primera pasada tras actualizar tardó más de dos minutos, `secre doctor`
    dijo «sin plugin» y la versión nueva, sana, se deshizo sola."""
    v, soltar = _vigilante_con_pasada_lenta(motor, monkeypatch)
    try:
        motor.ahora = T0 + timedelta(minutes=5)     # la pasada sigue dentro
        assert _espera(lambda: caidas.ultimo_latido(motor.raiz) == motor.ahora)
    finally:
        soltar.set()
        v.parar()


def test_un_hilo_atascado_deja_de_latir(motor, monkeypatch):
    v, soltar = _vigilante_con_pasada_lenta(motor, monkeypatch, atasco_s=0.0)
    try:
        motor.ahora = T0 + timedelta(minutes=30)
        assert not _espera(lambda: caidas.ultimo_latido(motor.raiz) == motor.ahora, 0.3)
    finally:
        soltar.set()
        v.parar()


def test_mantener_latido_no_tapa_el_hueco_del_proceso_de_antes(motor):
    import json

    (motor.raiz / caidas.LATIDO).write_text(json.dumps({"cuando": T0.isoformat(), "pid": -1}))
    motor.ahora = T0 + timedelta(hours=8)
    motor.motor.mantener_latido()
    assert caidas.ultimo_latido(motor.raiz) == T0
