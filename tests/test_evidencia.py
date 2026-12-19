from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import pytest

from lasecre.dosfa import SesionDosFA
from lasecre.evidencia import (
    TTL_POR_DEFECTO,
    AlmacenEvidencia,
    EvidenciaDesconocida,
    YaEntregada,
)

from conftest import RelojFalso

PNG = b"\x89PNG captura"


def almacen(tmp_path: Path, **kw) -> AlmacenEvidencia:
    return AlmacenEvidencia(tmp_path / "evidencia", **kw)


def test_ttl_por_defecto_24h() -> None:
    assert TTL_POR_DEFECTO == timedelta(hours=24)


def test_crear_escribe_bajo_la_raiz_con_nombre_aleatorio(
    tmp_path: Path, reloj: RelojFalso
) -> None:
    a = almacen(tmp_path)
    e1 = a.crear(PNG, reloj.ahora())
    e2 = a.crear(PNG, reloj.ahora())
    assert e1.ruta.read_bytes() == PNG
    assert e1.ruta.parent == a.raiz
    assert e1.ruta.name != e2.ruta.name
    assert e1.ruta.suffix == ".png"
    assert e1.creada_en == reloj.ahora()
    assert e1.expira_en == reloj.ahora() + TTL_POR_DEFECTO
    assert not e1.entregada


def test_la_raiz_se_crea_y_no_es_legible_por_otros(tmp_path: Path, reloj: RelojFalso) -> None:
    a = almacen(tmp_path)
    a.crear(PNG, reloj.ahora())
    assert a.raiz.is_dir()
    assert a.raiz.stat().st_mode & 0o077 == 0


def test_entregar_marca_y_borra_el_fichero(tmp_path: Path, reloj: RelojFalso) -> None:
    a = almacen(tmp_path)
    e = a.crear(PNG, reloj.ahora())
    reloj.avanzar(minutes=1)
    entregada = a.entregar(e.ruta, reloj.ahora())
    assert entregada.entregada
    assert entregada.entregada_en == reloj.ahora()
    assert not e.ruta.exists()
    assert list(a.raiz.iterdir()) == []


def test_entregar_dos_veces_falla(tmp_path: Path, reloj: RelojFalso) -> None:
    a = almacen(tmp_path)
    e = a.crear(PNG, reloj.ahora())
    a.entregar(e.ruta, reloj.ahora())
    with pytest.raises(YaEntregada):
        a.entregar(e.ruta, reloj.ahora())


def test_entregar_algo_ajeno_falla(tmp_path: Path, reloj: RelojFalso) -> None:
    a = almacen(tmp_path)
    ajeno = tmp_path / "ajeno.png"
    ajeno.write_bytes(PNG)
    with pytest.raises(EvidenciaDesconocida):
        a.entregar(ajeno, reloj.ahora())
    assert ajeno.exists()


# --- limpieza --------------------------------------------------------------


def test_limpiar_borra_solo_lo_caducado(tmp_path: Path, reloj: RelojFalso) -> None:
    a = almacen(tmp_path)
    vieja = a.crear(PNG, reloj.ahora())
    reloj.avanzar(hours=23)
    joven = a.crear(PNG, reloj.ahora())
    reloj.avanzar(hours=2)  # vieja: 25h, joven: 2h

    borradas = a.limpiar(reloj.ahora())

    assert borradas == (vieja.ruta,)
    assert not vieja.ruta.exists()
    assert joven.ruta.exists()
    assert a.pendientes(reloj.ahora()) == (joven,)


def test_limpiar_no_cuenta_lo_ya_entregado(tmp_path: Path, reloj: RelojFalso) -> None:
    a = almacen(tmp_path)
    e = a.crear(PNG, reloj.ahora())
    a.entregar(e.ruta, reloj.ahora())
    reloj.avanzar(hours=48)
    assert a.limpiar(reloj.ahora()) == ()


def test_limpiar_barre_huerfanos_no_registrados(tmp_path: Path, reloj: RelojFalso) -> None:
    """Una captura de un proceso que murió antes de registrarla sigue en disco."""
    a = almacen(tmp_path, ttl=timedelta(hours=1))
    a.raiz.mkdir(parents=True, exist_ok=True)
    huerfano = a.raiz / "suelto.png"
    huerfano.write_bytes(PNG)
    import os

    viejo = (reloj.ahora() - timedelta(hours=5)).timestamp()
    os.utime(huerfano, (viejo, viejo))

    assert a.limpiar(reloj.ahora()) == (huerfano,)
    assert not huerfano.exists()


def test_limpiar_es_idempotente(tmp_path: Path, reloj: RelojFalso) -> None:
    a = almacen(tmp_path, ttl=timedelta(minutes=1))
    a.crear(PNG, reloj.ahora())
    reloj.avanzar(hours=1)
    assert len(a.limpiar(reloj.ahora())) == 1
    assert a.limpiar(reloj.ahora()) == ()


def test_ttl_por_evidencia_gana_al_del_almacen(tmp_path: Path, reloj: RelojFalso) -> None:
    a = almacen(tmp_path)
    corta = a.crear(PNG, reloj.ahora(), ttl=timedelta(minutes=5))
    reloj.avanzar(minutes=6)
    assert a.limpiar(reloj.ahora()) == (corta.ruta,)


# --- evidencia atada a una ventana 2FA ------------------------------------


def test_limpiar_dosfa_caducadas_borra_la_captura_al_cerrarse_la_ventana(
    tmp_path: Path, reloj: RelojFalso
) -> None:
    a = almacen(tmp_path)
    s = SesionDosFA.abrir(propietario=1, ahora=reloj.ahora())
    captura = a.crear(PNG, reloj.ahora(), sesion_2fa=s)
    normal = a.crear(PNG, reloj.ahora())

    assert a.limpiar_dosfa_caducadas(reloj.ahora()) == ()  # ventana abierta
    assert captura.ruta.exists()

    reloj.avanzar(minutes=6)
    assert a.limpiar_dosfa_caducadas(reloj.ahora()) == (captura.ruta,)
    assert not captura.ruta.exists()
    assert normal.ruta.exists()


def test_limpiar_dosfa_caducadas_tambien_tras_usar_el_codigo(
    tmp_path: Path, reloj: RelojFalso
) -> None:
    a = almacen(tmp_path)
    s = SesionDosFA.abrir(propietario=1, ahora=reloj.ahora())
    captura = a.crear(PNG, reloj.ahora(), sesion_2fa=s)
    s.aceptar("123456", 1, reloj.ahora())
    assert a.limpiar_dosfa_caducadas(reloj.ahora()) == (captura.ruta,)
