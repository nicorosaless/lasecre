"""scripts/whatsapp-adoptar.sh: confirma una vez el dueño del archivo de WhatsApp (mcp-whatsapp 0.9)."""

import os
import sqlite3
import subprocess
from pathlib import Path

import pytest

GUION = Path(__file__).resolve().parents[1] / "scripts" / "whatsapp-adoptar.sh"


def _base(ruta: Path, *sentencias: str) -> None:
    db = sqlite3.connect(ruta)
    for s in sentencias:
        db.execute(s)
    db.commit()
    db.close()


@pytest.fixture
def entorno(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    registro = tmp_path / "llamadas"
    for nombre in ("whatsapp-mcp", "systemctl"):
        falso = bin_dir / nombre
        falso.write_text(f'#!/bin/sh\necho "{nombre} $*" >> "{registro}"\n', encoding="utf-8")
        falso.chmod(0o755)
    almacen = tmp_path / "whatsapp"
    almacen.mkdir()
    env = dict(os.environ, PATH=f"{bin_dir}:{os.environ['PATH']}")
    return bin_dir / "whatsapp-mcp", almacen, registro, env


def correr(binario, almacen, env, unidad="lector-whatsapp.service"):
    return subprocess.run(
        ["bash", str(GUION), str(binario), str(almacen), unidad],
        capture_output=True, text=True, env=env, timeout=30, check=True,
    )


def llamadas(registro: Path) -> list[str]:
    return registro.read_text(encoding="utf-8").splitlines() if registro.exists() else []


def test_un_archivo_de_la_04_se_adopta_tras_parar_el_servicio_y_guardar_copia(entorno):
    binario, almacen, registro, env = entorno
    _base(almacen / "messages.db", "CREATE TABLE chats (jid TEXT)", "INSERT INTO chats VALUES ('a@s.whatsapp.net')")
    _base(almacen / "whatsapp.db", "CREATE TABLE whatsmeow_device (jid TEXT)")

    correr(binario, almacen, env)

    assert llamadas(registro) == [
        "systemctl --user stop lector-whatsapp.service",
        f"whatsapp-mcp -store {almacen} login -adopt-legacy-store",
    ]
    (respaldo,) = almacen.glob("respaldo-antes-de-adoptar-*")
    assert sorted(p.name for p in respaldo.iterdir()) == ["messages.db", "whatsapp.db"]
    copia = sqlite3.connect(respaldo / "messages.db")
    assert copia.execute("SELECT jid FROM chats").fetchall() == [("a@s.whatsapp.net",)]
    assert oct(respaldo.stat().st_mode & 0o777) == "0o700"


def test_un_archivo_con_dueno_no_se_toca(entorno):
    binario, almacen, registro, env = entorno
    _base(almacen / "messages.db", "CREATE TABLE meta (key TEXT, value TEXT)",
          "INSERT INTO meta VALUES ('cache_owner_jid', '34600000000@s.whatsapp.net')")
    _base(almacen / "whatsapp.db", "CREATE TABLE whatsmeow_device (jid TEXT)")

    correr(binario, almacen, env)

    assert llamadas(registro) == []
    assert not list(almacen.glob("respaldo-*"))


def test_sin_sesion_vinculada_no_hace_nada(entorno):
    binario, almacen, registro, env = entorno
    _base(almacen / "messages.db", "CREATE TABLE chats (jid TEXT)")

    correr(binario, almacen, env)

    assert llamadas(registro) == []
