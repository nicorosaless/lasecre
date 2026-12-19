"""Registro de logins esperados (plan-secre-una, 2.4)."""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from tests import privado

from lasecre import esperas
from lasecre.esperas import Esperas

T0 = datetime(2026, 11, 21, 10, 0, tzinfo=timezone.utc)
SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "secre-espera"


def test_abrir_y_consultar(tmp_path):
    registro = Esperas(tmp_path)
    registro.abrir("GitHub", T0, minutos=15, origen="hilo-x")
    assert registro.abierta("github", T0 + timedelta(minutes=14))
    assert not registro.abierta("github", T0 + timedelta(minutes=16))
    assert not registro.abierta("google", T0)


def test_el_fichero_es_privado_y_solo_guarda_servicio_y_hasta(tmp_path):
    Esperas(tmp_path).abrir("Racó", T0)
    ruta = tmp_path / esperas.FICHERO
    assert ruta.name == "esperas.json"
    assert stat.S_IMODE(ruta.stat().st_mode) == 0o600
    [fila] = json.loads(ruta.read_text())
    assert fila["servicio"] == "raco"
    assert datetime.fromisoformat(fila["hasta"]) == T0 + timedelta(minutes=esperas.MINUTOS)


def test_reabrir_alarga_sin_duplicar(tmp_path):
    registro = Esperas(tmp_path)
    registro.abrir("github", T0, minutos=5)
    registro.abrir("github", T0 + timedelta(minutes=4), minutos=15)
    assert len(registro.abiertas(T0 + timedelta(minutes=4))) == 1
    assert registro.abierta("github", T0 + timedelta(minutes=18))


def test_las_vencidas_se_limpian_al_escribir(tmp_path):
    registro = Esperas(tmp_path)
    registro.abrir("github", T0, minutos=1)
    registro.abrir("google", T0 + timedelta(hours=1))
    servicios = [f["servicio"] for f in json.loads((tmp_path / esperas.FICHERO).read_text())]
    assert servicios == ["google"]


def test_cerrar(tmp_path):
    registro = Esperas(tmp_path)
    registro.abrir("github", T0)
    registro.cerrar("GitHub")
    assert not registro.abierta("github", T0)


def test_un_fichero_roto_es_como_ninguno(tmp_path):
    (tmp_path / esperas.FICHERO).write_text("{no es json")
    assert Esperas(tmp_path).abiertas(T0) == []


@pytest.mark.parametrize("texto,servicio", [
    ("el código de verificación sudo de github es 88418944", "github"),
    ("Nuevo inicio de sesión en tu cuenta de Google desde Linux", "google"),
    ("tu codigo del Racó es 123456", "raco"),
])
def test_la_espera_de_un_texto_por_el_servicio_que_nombra(tmp_path, texto, servicio):
    registro = Esperas(tmp_path)
    registro.abrir(servicio, T0)
    assert registro.para(texto, T0).servicio == servicio
    assert registro.para("algo de otro sitio", T0) is None


def test_el_servicio_tiene_que_ser_una_palabra_entera(tmp_path):
    registro = Esperas(tmp_path)
    registro.abrir("git", T0)
    assert registro.para("el código de github es 123456", T0) is None


@pytest.mark.parametrize("texto,codigo,login", [
    ("el código de verificación de github es 88418944", True, False),
    ("your verification code is 482913", True, False),
    ("Nuevo inicio de sesión en tu cuenta de Google", False, True),
    ("New sign-in to your account from Chrome on Linux", False, True),
    ("se ha iniciado sesión desde un dispositivo nuevo", False, True),
    ("ana te pide la memoria antes del viernes", False, False),
    ("paga la matrícula de 2026 antes de mañana", False, False),
])
def test_codigo_y_login(texto, codigo, login):
    assert (esperas.es_codigo(texto), esperas.es_login(texto)) == (codigo, login)


def test_anotar_nunca_lanza(tmp_path):
    bloqueado = tmp_path / "no-escribible"
    bloqueado.mkdir()
    bloqueado.chmod(0o500)
    try:
        assert esperas.anotar("github", raiz=bloqueado / "sub") is False
    finally:
        bloqueado.chmod(0o700)
    assert esperas.anotar("github", raiz=tmp_path) is True
    assert Esperas(tmp_path).abiertas(datetime.now(timezone.utc))


# --- la CLI ----------------------------------------------------------------------------


def correr(tmp_path, *argumentos):
    entorno = {**os.environ, "SECRETARIA_RAIZ_ESTADO": str(tmp_path),
               "SECRETARIA_REPO": str(SCRIPT.parent.parent)}
    return subprocess.run([sys.executable, str(SCRIPT), *argumentos], env=entorno,
                          capture_output=True, text=True)


@privado.ficheros("scripts/secre-espera")
def test_cli_login_lista_y_cerrar(tmp_path):
    hecho = correr(tmp_path, "login", "github", "--min", "20")
    assert hecho.returncode == 0, hecho.stderr
    assert "github" in hecho.stdout and "20 min" in hecho.stdout
    lista = correr(tmp_path, "lista")
    assert "github" in lista.stdout
    assert correr(tmp_path, "cerrar", "github").returncode == 0
    assert "github" not in correr(tmp_path, "lista").stdout


@privado.ficheros("scripts/secre-espera")
def test_cli_sin_argumentos_explica_el_uso(tmp_path):
    hecho = correr(tmp_path)
    assert hecho.returncode == 2 and "login" in hecho.stderr
