"""El barrido diario. Se lanza sin contexto y no toca nada vivo."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import timedelta
from pathlib import Path

import pytest
from ayudas import entorno_completo

from lasecre.almacen import Almacen, EstadoSolicitud, TipoSolicitud
from lasecre.buzon import Buzon
from lasecre.evidencia import AlmacenEvidencia
from lasecre.limpieza import limpiar, main
from lasecre.rutas import Rutas

RAIZ = Path(__file__).resolve().parent.parent
DUENO = 7


@pytest.fixture
def rutas(tmp_path):
    return Rutas(raiz_estado=tmp_path / "estado").preparar()


def test_sin_nada_que_barrer_no_borra_nada(rutas, t0):
    assert limpiar(rutas, t0).total == 0


def test_barre_una_captura_huerfana_de_mas_de_24h(rutas, t0):
    almacen = AlmacenEvidencia(rutas.evidencia)
    evidencia = almacen.crear(b"png", t0 - timedelta(days=2))
    os.utime(evidencia.ruta, (0, 0))
    barrido = limpiar(rutas, t0)
    assert barrido.evidencias == 1
    assert not evidencia.ruta.exists()


def test_no_barre_una_captura_reciente(rutas, t0):
    evidencia = AlmacenEvidencia(rutas.evidencia).crear(b"png", t0)
    assert limpiar(rutas, t0).evidencias == 0
    assert evidencia.ruta.exists()


def test_caduca_las_esperas_vencidas_y_deja_las_vivas(rutas, t0):
    with Almacen(rutas.db_estado) as almacen:
        vieja = almacen.crear_solicitud(TipoSolicitud.DOSFA, "v", DUENO, t0, timeout_s=60)
        viva = almacen.crear_solicitud(
            TipoSolicitud.APROBACION, "entregar", DUENO, t0, timeout_s=86400
        )
    barrido = limpiar(rutas, t0 + timedelta(minutes=5))
    assert barrido.solicitudes == 1
    with Almacen(rutas.db_estado) as almacen:
        assert almacen.solicitud(vieja.id).estado is EstadoSolicitud.CADUCADA
        assert almacen.solicitud(viva.id).estado is EstadoSolicitud.PENDIENTE


def test_barre_un_codigo_que_nadie_recogio(rutas, t0):
    buzon = Buzon(rutas.buzon)
    buzon.depositar("abandonado", "314159")
    os.utime(buzon.ruta("abandonado"), (0, 0))
    from datetime import datetime, timezone

    assert limpiar(rutas, datetime.now(timezone.utc)).codigos == 1
    assert buzon.pendientes() == ()


def test_el_texto_resume_las_tres_clases(rutas, t0):
    with Almacen(rutas.db_estado) as almacen:
        almacen.crear_solicitud(TipoSolicitud.DOSFA, "v", DUENO, t0, timeout_s=60)
    texto = limpiar(rutas, t0 + timedelta(minutes=5)).como_texto()
    assert "1 esperas vencidas" in texto


def test_main_como_modulo_de_verdad(tmp_path):
    entorno = entorno_completo(
        {
            "SECRETARIA_RAIZ_ESTADO": str(tmp_path / "estado"),
            "SECRETARIA_RAIZ_UPC": str(tmp_path / "upc"),
            "PYTHONPATH": str(RAIZ),
        }
    )
    proceso = subprocess.run(
        [sys.executable, "-m", "lasecre.limpieza", "--json"],
        capture_output=True,
        text=True,
        env=entorno,
        cwd=str(tmp_path),
        timeout=60,
    )
    assert proceso.returncode == 0, proceso.stderr
    assert json.loads(proceso.stdout) == {
        "evidencias": 0,
        "solicitudes": 0,
        "codigos": 0,
    }


def test_main_en_proceso_devuelve_cero(rutas, monkeypatch, capsys):
    monkeypatch.setenv("SECRETARIA_RAIZ_ESTADO", str(rutas.raiz_estado))
    assert main([]) == 0
    assert "Nada que limpiar." in capsys.readouterr().out
