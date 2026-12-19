from __future__ import annotations

import pytest

from lasecre.estados import (
    Estado,
    Razon,
    Tarea,
    TransicionIlegal,
    destinos_legales,
)

from conftest import RelojFalso


def nueva(reloj: RelojFalso) -> Tarea:
    return Tarea.nueva("t-1", "revisar Raco", reloj.ahora())


def test_estados_son_exactamente_los_seis_del_contrato() -> None:
    assert {e.value for e in Estado} == {
        "esperando",
        "trabajando",
        "esperando_2fa",
        "esperando_aprobacion",
        "terminada",
        "fallida",
    }


def test_terminales_no_absorben_nada() -> None:
    assert Estado.TERMINADA.es_terminal
    assert Estado.FALLIDA.es_terminal
    assert destinos_legales(Estado.TERMINADA) == frozenset()
    assert destinos_legales(Estado.FALLIDA) == frozenset()
    for e in Estado:
        if not e.es_terminal:
            assert not e.es_terminal


def test_tarea_nueva_empieza_esperando(reloj: RelojFalso) -> None:
    t = nueva(reloj)
    assert t.estado is Estado.ESPERANDO
    assert t.creada_en == reloj.ahora()
    assert t.actualizada_en == reloj.ahora()
    assert t.historial == ()


# --- transiciones legales, una por arista ---------------------------------


@pytest.mark.parametrize(
    ("camino", "final"),
    [
        ([(Estado.TRABAJANDO, Razon.INICIO)], Estado.TRABAJANDO),
        (
            [(Estado.TRABAJANDO, Razon.INICIO), (Estado.ESPERANDO_2FA, Razon.REQUIERE_2FA)],
            Estado.ESPERANDO_2FA,
        ),
        (
            [
                (Estado.TRABAJANDO, Razon.INICIO),
                (Estado.ESPERANDO_APROBACION, Razon.REQUIERE_APROBACION),
            ],
            Estado.ESPERANDO_APROBACION,
        ),
        (
            [(Estado.TRABAJANDO, Razon.INICIO), (Estado.TERMINADA, Razon.EXITO)],
            Estado.TERMINADA,
        ),
        (
            [(Estado.TRABAJANDO, Razon.INICIO), (Estado.FALLIDA, Razon.ERROR)],
            Estado.FALLIDA,
        ),
        (
            [
                (Estado.TRABAJANDO, Razon.INICIO),
                (Estado.ESPERANDO_2FA, Razon.REQUIERE_2FA),
                (Estado.TRABAJANDO, Razon.CODIGO_RECIBIDO),
            ],
            Estado.TRABAJANDO,
        ),
        (
            [
                (Estado.TRABAJANDO, Razon.INICIO),
                (Estado.ESPERANDO_2FA, Razon.REQUIERE_2FA),
                (Estado.FALLIDA, Razon.TIMEOUT),
            ],
            Estado.FALLIDA,
        ),
        (
            [
                (Estado.TRABAJANDO, Razon.INICIO),
                (Estado.ESPERANDO_APROBACION, Razon.REQUIERE_APROBACION),
                (Estado.TRABAJANDO, Razon.APROBADA),
            ],
            Estado.TRABAJANDO,
        ),
        (
            [
                (Estado.TRABAJANDO, Razon.INICIO),
                (Estado.ESPERANDO_APROBACION, Razon.REQUIERE_APROBACION),
                (Estado.FALLIDA, Razon.RECHAZADA),
            ],
            Estado.FALLIDA,
        ),
    ],
)
def test_caminos_legales(reloj: RelojFalso, camino, final) -> None:
    t = nueva(reloj)
    for destino, razon in camino:
        reloj.avanzar(seconds=1)
        t = t.transicionar(destino, razon, reloj.ahora())
    assert t.estado is final
    assert len(t.historial) == len(camino)
    assert t.actualizada_en == reloj.ahora()


def test_historial_registra_origen_destino_razon_e_instante(reloj: RelojFalso) -> None:
    t = nueva(reloj)
    reloj.avanzar(seconds=5)
    t = t.transicionar(Estado.TRABAJANDO, Razon.INICIO, reloj.ahora(), detalle="lanzada")
    (paso,) = t.historial
    assert paso.origen is Estado.ESPERANDO
    assert paso.destino is Estado.TRABAJANDO
    assert paso.razon is Razon.INICIO
    assert paso.en == reloj.ahora()
    assert paso.detalle == "lanzada"


def test_tarea_es_inmutable(reloj: RelojFalso) -> None:
    t = nueva(reloj)
    t2 = t.transicionar(Estado.TRABAJANDO, Razon.INICIO, reloj.ahora())
    assert t.estado is Estado.ESPERANDO
    assert t2 is not t
    with pytest.raises(Exception):
        t.estado = Estado.TRABAJANDO  # type: ignore[misc]


# --- transiciones ilegales -------------------------------------------------


@pytest.mark.parametrize(
    ("origen", "destino"),
    [
        (Estado.ESPERANDO, Estado.ESPERANDO_2FA),
        (Estado.ESPERANDO, Estado.ESPERANDO_APROBACION),
        (Estado.ESPERANDO, Estado.TERMINADA),
        (Estado.ESPERANDO, Estado.ESPERANDO),
        (Estado.TRABAJANDO, Estado.ESPERANDO),
        (Estado.TRABAJANDO, Estado.TRABAJANDO),
        (Estado.ESPERANDO_2FA, Estado.ESPERANDO),
        (Estado.ESPERANDO_2FA, Estado.TERMINADA),
        (Estado.ESPERANDO_2FA, Estado.ESPERANDO_APROBACION),
        (Estado.ESPERANDO_APROBACION, Estado.ESPERANDO),
        (Estado.ESPERANDO_APROBACION, Estado.TERMINADA),
        (Estado.ESPERANDO_APROBACION, Estado.ESPERANDO_2FA),
        (Estado.TERMINADA, Estado.TRABAJANDO),
        (Estado.TERMINADA, Estado.FALLIDA),
        (Estado.FALLIDA, Estado.TRABAJANDO),
        (Estado.FALLIDA, Estado.TERMINADA),
    ],
)
def test_aristas_ilegales(reloj: RelojFalso, origen: Estado, destino: Estado) -> None:
    assert destino not in destinos_legales(origen)
    t = Tarea.en_estado("t-x", "d", origen, reloj.ahora())
    with pytest.raises(TransicionIlegal):
        t.transicionar(destino, Razon.INICIO, reloj.ahora())


def test_razon_incoherente_con_la_arista_es_ilegal(reloj: RelojFalso) -> None:
    t = Tarea.en_estado("t-x", "d", Estado.ESPERANDO_2FA, reloj.ahora())
    with pytest.raises(TransicionIlegal):
        t.transicionar(Estado.FALLIDA, Razon.RECHAZADA, reloj.ahora())
    with pytest.raises(TransicionIlegal):
        t.transicionar(Estado.TRABAJANDO, Razon.APROBADA, reloj.ahora())


# --- cancelar --------------------------------------------------------------


@pytest.mark.parametrize(
    "origen",
    [Estado.ESPERANDO, Estado.TRABAJANDO, Estado.ESPERANDO_2FA, Estado.ESPERANDO_APROBACION],
)
def test_cancelar_desde_cualquier_estado_vivo(reloj: RelojFalso, origen: Estado) -> None:
    t = Tarea.en_estado("t-x", "d", origen, reloj.ahora())
    reloj.avanzar(seconds=2)
    c = t.cancelar(reloj.ahora(), detalle="/stop")
    assert c.estado is Estado.FALLIDA
    assert c.historial[-1].razon is Razon.CANCELADA
    assert c.historial[-1].origen is origen
    assert c.historial[-1].detalle == "/stop"
    assert c.actualizada_en == reloj.ahora()


@pytest.mark.parametrize("origen", [Estado.TERMINADA, Estado.FALLIDA])
def test_cancelar_una_tarea_terminal_es_ilegal(reloj: RelojFalso, origen: Estado) -> None:
    t = Tarea.en_estado("t-x", "d", origen, reloj.ahora())
    with pytest.raises(TransicionIlegal):
        t.cancelar(reloj.ahora())


def test_esta_viva(reloj: RelojFalso) -> None:
    assert nueva(reloj).esta_viva
    assert not Tarea.en_estado("t", "d", Estado.TERMINADA, reloj.ahora()).esta_viva
