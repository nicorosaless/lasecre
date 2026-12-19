from __future__ import annotations

from datetime import timedelta

import pytest

from lasecre.permisos import (
    ACCIONES_CON_APROBACION,
    IRREVERSIBLES,
    TTL_POR_DEFECTO,
    Accion,
    Aprobacion,
    AprobacionCaducada,
    AprobacionYaResuelta,
    AprobadorAjeno,
    EstadoAprobacion,
    NoRequiereAprobacion,
    TokenInvalido,
    es_irreversible,
    requiere_aprobacion,
)

from conftest import RelojFalso

DUENO = 4242
AJENO = 9999


def solicitud(reloj: RelojFalso, accion: Accion = Accion.ENVIAR, **kw) -> Aprobacion:
    return Aprobacion.solicitar(accion=accion, propietario=DUENO, ahora=reloj.ahora(), **kw)


def test_las_acciones_son_las_del_contrato() -> None:
    assert {a.value for a in Accion} == {
        "leer",
        "capturar",
        "navegar",
        "descargar",
        "escribir",
        "entregar",
        "enviar",
        "borrar",
        "irreversible",
        "comando",
    }


@pytest.mark.parametrize(
    "accion", [Accion.ENTREGAR, Accion.ENVIAR, Accion.BORRAR, Accion.IRREVERSIBLE, Accion.COMANDO]
)
def test_acciones_que_esperan_aprobacion(accion: Accion) -> None:
    assert requiere_aprobacion(accion) is True


@pytest.mark.parametrize(
    "accion",
    [Accion.LEER, Accion.CAPTURAR, Accion.NAVEGAR, Accion.DESCARGAR, Accion.ESCRIBIR],
)
def test_acciones_que_no_esperan_aprobacion(accion: Accion) -> None:
    assert requiere_aprobacion(accion) is False


def test_toda_accion_esta_clasificada() -> None:
    assert all(isinstance(requiere_aprobacion(a), bool) for a in Accion)
    assert all(isinstance(es_irreversible(a), bool) for a in Accion)


# Fase 5 (plan `docs/plan-secre-una/plan.md`, 2.5): «Esta sesión» solo existe
# para lo reversible. Envíos, entregas, borrados y pagos (`irreversible`) van
# de uno en uno, una aprobación por acción.


@pytest.mark.parametrize(
    "accion", [Accion.ENTREGAR, Accion.ENVIAR, Accion.BORRAR, Accion.IRREVERSIBLE]
)
def test_enviar_entregar_borrar_y_pagar_son_irreversibles(accion: Accion) -> None:
    assert es_irreversible(accion) is True
    assert accion in IRREVERSIBLES


def test_un_comando_espera_aprobacion_pero_es_reversible() -> None:
    assert requiere_aprobacion(Accion.COMANDO) is True
    assert es_irreversible(Accion.COMANDO) is False


def test_lo_irreversible_es_un_subconjunto_de_lo_que_espera_un_si() -> None:
    assert IRREVERSIBLES <= ACCIONES_CON_APROBACION
    assert ACCIONES_CON_APROBACION - IRREVERSIBLES == {Accion.COMANDO}


def test_una_accion_desconocida_cuenta_como_irreversible() -> None:
    """Falla cerrado: lo que no se sabe clasificar no gana «Esta sesión»."""
    assert es_irreversible("pagar") is True
    assert es_irreversible("") is True
    assert es_irreversible(None) is True


# --- ciclo de vida de una aprobación --------------------------------------


def test_solicitar_genera_token_unico_y_ventana(reloj: RelojFalso) -> None:
    a, b = solicitud(reloj), solicitud(reloj)
    assert a.token != b.token
    assert len(a.token) >= 16
    assert a.ttl == TTL_POR_DEFECTO
    assert a.estado is EstadoAprobacion.PENDIENTE
    assert a.pendiente(reloj.ahora())
    assert not a.concedida


def test_no_se_pide_aprobacion_para_algo_que_no_la_necesita(reloj: RelojFalso) -> None:
    with pytest.raises(NoRequiereAprobacion):
        solicitud(reloj, accion=Accion.LEER)


def test_conceder(reloj: RelojFalso) -> None:
    a = solicitud(reloj)
    reloj.avanzar(seconds=30)
    a.conceder(a.token, DUENO, reloj.ahora())
    assert a.concedida
    assert a.estado is EstadoAprobacion.CONCEDIDA
    assert a.resuelta_en == reloj.ahora()
    assert not a.pendiente(reloj.ahora())


def test_rechazar(reloj: RelojFalso) -> None:
    a = solicitud(reloj)
    a.rechazar(a.token, DUENO, reloj.ahora())
    assert a.estado is EstadoAprobacion.RECHAZADA
    assert not a.concedida


def test_solo_el_propietario_aprueba(reloj: RelojFalso) -> None:
    a = solicitud(reloj)
    with pytest.raises(AprobadorAjeno):
        a.conceder(a.token, AJENO, reloj.ahora())
    assert a.pendiente(reloj.ahora())


def test_token_erroneo(reloj: RelojFalso) -> None:
    a = solicitud(reloj)
    with pytest.raises(TokenInvalido):
        a.conceder("otro-token", DUENO, reloj.ahora())
    assert a.pendiente(reloj.ahora())


def test_caducada(reloj: RelojFalso) -> None:
    a = solicitud(reloj, ttl=timedelta(minutes=1))
    reloj.avanzar(seconds=61)
    assert a.caducada(reloj.ahora())
    assert not a.pendiente(reloj.ahora())
    with pytest.raises(AprobacionCaducada):
        a.conceder(a.token, DUENO, reloj.ahora())
    assert not a.concedida


def test_una_sola_resolucion(reloj: RelojFalso) -> None:
    a = solicitud(reloj)
    a.conceder(a.token, DUENO, reloj.ahora())
    with pytest.raises(AprobacionYaResuelta):
        a.conceder(a.token, DUENO, reloj.ahora())
    with pytest.raises(AprobacionYaResuelta):
        a.rechazar(a.token, DUENO, reloj.ahora())


def test_una_aprobacion_caducada_nunca_concede_aunque_llegue_tarde(reloj: RelojFalso) -> None:
    a = solicitud(reloj)
    reloj.avanzar(hours=1)
    with pytest.raises(AprobacionCaducada):
        a.conceder(a.token, DUENO, reloj.ahora())
    assert a.estado is EstadoAprobacion.PENDIENTE
    assert not a.concedida


def test_el_token_no_se_imprime(reloj: RelojFalso) -> None:
    a = solicitud(reloj)
    assert a.token not in repr(a)
