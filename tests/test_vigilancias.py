"""«Pingeame cuando acabes»: objetivos, sondas y el ciclo en el vigilante."""
from __future__ import annotations

from datetime import timedelta

import pytest

from lasecre.almacen import Almacen
from lasecre.buzon import Buzon
from lasecre.intercepta import Interceptor
from lasecre.vigilancias import (
    EstadoVigilancia,
    ObjetivoInvalido,
    TipoVigilancia,
    Vigilancia,
    comprobar,
    parsear_objetivo,
)
from lasecre.vigilante import Vigilante, texto_de_fin, texto_de_vigilancia

DUENO = 7


class SondaFalsa:
    """El mundo fingido: los procesos vivos en un conjunto."""

    def __init__(self):
        self.pids: set[int] = set()

    def existe_pid(self, pid: int) -> bool:
        return pid in self.pids


def vigilancia(tipo, objetivo, t0):
    return Vigilancia(
        id="v1",
        tipo=tipo,
        objetivo=objetivo,
        descripcion="",
        estado=EstadoVigilancia.VIVA,
        creada_en=t0,
        expira_en=t0 + timedelta(days=1),
    )


# --- parsear_objetivo --------------------------------------------------------


def test_un_numero_desnudo_es_un_pid():
    assert parsear_objetivo("1234") == (TipoVigilancia.PID, "1234")


def test_el_prefijo_pid_es_un_pid():
    assert parsear_objetivo(" pid:42 ") == (TipoVigilancia.PID, "42")


@pytest.mark.parametrize("objetivo", ["devin:north-star", "north-star", "pid:abc", ""])
def test_solo_se_pueden_vigilar_procesos(objetivo):
    # Devin salió de la caja: ni `devin:<sesion>` ni un nombre de sesión a
    # secas son ya objetivos.
    with pytest.raises(ObjetivoInvalido, match="pid:<n>"):
        parsear_objetivo(objetivo)


# --- comprobar ----------------------------------------------------------------


def test_un_pid_vivo_no_acaba(t0):
    sonda = SondaFalsa()
    sonda.pids.add(9)
    assert not comprobar(vigilancia(TipoVigilancia.PID, "9", t0), t0, sonda).hecha


def test_un_pid_muerto_acaba(t0):
    resultado = comprobar(vigilancia(TipoVigilancia.PID, "9", t0), t0, SondaFalsa())
    assert resultado.hecha
    assert "9" in resultado.motivo


# --- el ciclo en el vigilante -------------------------------------------------


class Avisos:
    def __init__(self, ok=True):
        self.recibidos: list[tuple] = []
        self.ok = ok

    def __call__(self, *args):
        self.recibidos.append(args)
        return self.ok


@pytest.fixture
def interceptor(tmp_path):
    with Almacen(tmp_path / "estado.sqlite3") as almacen:
        yield Interceptor(almacen, Buzon(tmp_path / "buzon"), propietario=DUENO)


def test_una_vigilancia_viva_se_confirma_una_vez(interceptor, tmp_path, reloj, t0):
    sonda = SondaFalsa()
    sonda.pids.add(9)
    interceptor.almacen.crear_vigilancia(TipoVigilancia.PID, "9", "build", t0)
    confirma = Avisos()
    vigilante = Vigilante(
        interceptor, Avisos(), sonda=sonda, confirmar=confirma, reloj=reloj.ahora
    )
    vigilante.paso()
    vigilante.paso()
    assert len(confirma.recibidos) == 1


def test_el_objetivo_ya_acabado_avisa_del_fin_no_del_vigilando(
    interceptor, tmp_path, reloj, t0
):
    interceptor.almacen.crear_vigilancia(TipoVigilancia.PID, "9", "build", t0)
    confirma, fin = Avisos(), Avisos()
    Vigilante(
        interceptor,
        Avisos(),
        sonda=SondaFalsa(),
        confirmar=confirma,
        avisar_fin=fin,
        reloj=reloj.ahora,
    ).paso()
    assert not confirma.recibidos
    assert len(fin.recibidos) == 1


def test_la_vigilancia_cumplida_se_resuelve(interceptor, tmp_path, reloj, t0):
    v = interceptor.almacen.crear_vigilancia(TipoVigilancia.PID, "9", "", t0)
    Vigilante(
        interceptor, Avisos(), sonda=SondaFalsa(), avisar_fin=Avisos(),
        reloj=reloj.ahora,
    ).paso()
    assert interceptor.almacen.vigilancia(v.id).estado is EstadoVigilancia.HECHA


def test_la_vigilancia_vencida_se_cadena_sin_avisar(interceptor, tmp_path, reloj, t0):
    sonda = SondaFalsa()
    sonda.pids.add(9)
    v = interceptor.almacen.crear_vigilancia(
        TipoVigilancia.PID, "9", "", t0, timeout_s=60
    )
    fin = Avisos()
    vigilante = Vigilante(
        interceptor, Avisos(), sonda=sonda, avisar_fin=fin, reloj=reloj.ahora
    )
    reloj.avanzar(seconds=61)
    vigilante.paso()
    assert interceptor.almacen.vigilancia(v.id).estado is EstadoVigilancia.FALLIDA
    assert not fin.recibidos


def test_parar_corta_tambien_las_vigilancias(interceptor, tmp_path, t0):
    interceptor.almacen.crear_vigilancia(TipoVigilancia.PID, "9", "", t0)
    parada = interceptor.parar(t0)
    assert len(parada.vigilancias) == 1
    assert interceptor.almacen.vigilancias_vivas(t0) == ()


# --- textos -------------------------------------------------------------------


def test_el_texto_de_confirmacion_dice_que_se_vigila(t0):
    v = vigilancia(TipoVigilancia.PID, "4321", t0)
    assert "4321" in texto_de_vigilancia(v)


def test_el_texto_de_fin_lleva_el_motivo(t0):
    from dataclasses import replace

    sonda = SondaFalsa()
    v = vigilancia(TipoVigilancia.PID, "9", t0)
    resultado = comprobar(v, t0, sonda)
    v = replace(v, resultado=resultado.motivo)
    assert v.resultado[1:] in texto_de_fin(v)
