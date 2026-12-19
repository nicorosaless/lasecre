"""El plugin lleva la tarea de cada turno: el modelo ya no gasta vueltas en papeleo."""

from __future__ import annotations

import pytest

from lasecre.almacen import Almacen
from lasecre.estados import Estado, Razon
from lasecre.papeleo import Papeleo, es_fallo


@pytest.fixture
def papeleo(tmp_path, reloj):
    almacen = Almacen(tmp_path / "estado.sqlite3")
    p = Papeleo(almacen, reloj)
    yield p, almacen
    almacen.cerrar()


def test_es_fallo_lee_el_resultado_de_cualquier_herramienta():
    assert not es_fallo('{"output": "ok", "exit_code": 0}')
    assert es_fallo('{"output": "", "exit_code": 1}')
    assert es_fallo('{"error": "Unknown tool"}')
    assert es_fallo("Error: timeout")
    assert es_fallo({"isError": True})
    # Un ok false de la secre llega envuelto por Hermes en {"result": …}.
    assert es_fallo('{"result": {"ok": false, "error": "no_encontrado"}}')
    assert es_fallo('{"result": "{\\"ok\\": false, \\"estado\\": \\"x\\"}"}')
    assert not es_fallo('{"result": {"ok": true}}')
    assert not es_fallo("contenido de un fichero")


def test_la_tarea_del_turno_se_abre_y_se_cierra_sola(papeleo):
    p, almacen = papeleo
    tarea = p.empezar_turno("t1", "actualiza el repo de la práctica, el código es 123456")
    viva = almacen.leer(tarea)
    assert viva.estado is Estado.TRABAJANDO and "123456" not in viva.descripcion
    assert [t.id for t in almacen.activas()] == [tarea]
    assert p.acabar_turno("t1") is Estado.TERMINADA
    assert almacen.activas() == ()


def test_abrir_la_tarea_del_turno_es_una_sola_escritura(papeleo, reloj):
    # Cada commit es un fsync del WAL (~1,5 ms en el NVMe de la caja) delante
    # de cada turno de Telegram: la tarea nace ya trabajando, con el mismo
    # historial que si se creara y luego se transicionara.
    p, almacen = papeleo
    sentencias: list[str] = []
    almacen.conexion.set_trace_callback(sentencias.append)
    tarea = p.empezar_turno("t1", "mira el correo")
    almacen.conexion.set_trace_callback(None)
    assert [s for s in sentencias if s.split(None, 1)[0].upper() == "COMMIT"] == ["COMMIT"]
    viva = almacen.leer(tarea)
    assert viva.estado is Estado.TRABAJANDO
    assert [(t.origen, t.destino, t.razon, t.en) for t in viva.historial] == [
        (Estado.ESPERANDO, Estado.TRABAJANDO, Razon.INICIO, reloj())]
    assert viva.creada_en == viva.actualizada_en == reloj()


def test_un_turno_fallido_o_cortado_deja_la_tarea_fallida(papeleo):
    p, _ = papeleo
    p.empezar_turno("t1", "a")
    p.empezar_turno("t2", "b")
    assert p.acabar_turno("t1", fallo=True) is Estado.FALLIDA
    assert p.acabar_turno("t2", interrumpido=True) is Estado.FALLIDA


def test_una_tarea_que_espera_aprobacion_no_se_cierra(papeleo, reloj):
    p, almacen = papeleo
    tarea = p.empezar_turno("t1", "envía la práctica")
    almacen.transicionar(tarea, Estado.ESPERANDO_APROBACION, Razon.REQUIERE_APROBACION, reloj())
    assert p.acabar_turno("t1") is Estado.ESPERANDO_APROBACION
    assert almacen.leer(tarea).estado is Estado.ESPERANDO_APROBACION


def test_acabar_un_turno_desconocido_no_hace_nada(papeleo):
    p, _ = papeleo
    assert p.acabar_turno("nadie") is None
