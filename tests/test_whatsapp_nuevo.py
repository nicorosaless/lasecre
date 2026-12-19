"""El vigía de WhatsApp solo despierta a la secre con mensajes nuevos de otros,
y deja cada mensaje registrado con su puntuación local para calibrar."""

from __future__ import annotations

import json
import os
import sqlite3
import stat
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "secre-whatsapp-nuevo.py"
CALLA = '{"wakeAgent": false}'


@pytest.fixture
def entorno(tmp_path):
    db = tmp_path / "whatsapp" / "messages.db"
    db.parent.mkdir()
    con = sqlite3.connect(db)
    con.executescript("""
        CREATE TABLE chats (jid TEXT PRIMARY KEY, name TEXT, last_message_time TIMESTAMP);
        CREATE TABLE messages (id TEXT, chat_jid TEXT, sender TEXT, content TEXT, timestamp TIMESTAMP,
            is_from_me BOOLEAN, media_type TEXT, filename TEXT, url TEXT, direct_path TEXT,
            media_key BLOB, file_sha256 BLOB, file_enc_sha256 BLOB, file_length INTEGER,
            poll_options_json TEXT, PRIMARY KEY (id, chat_jid));
        INSERT INTO chats VALUES ('34600@s.whatsapp.net', 'Irene', NULL),
                                 ('12345@g.us', 'Memes uni', NULL);
    """)
    con.commit()
    con.close()
    # localjev falso: p(A)=0.9 si el estado menciona «práctica», si no 0.2,
    # sin sesgo de posición (el orden «no» devuelve el complementario).
    falso = tmp_path / "localjev-python"
    falso.write_text(f"""#!{sys.executable}
import json, sys
fichero = sys.argv[sys.argv.index('--input') + 1]
for linea in open(fichero):
    fila = json.loads(linea)
    p = 0.9 if 'práctica' in fila['state'] else 0.2
    if fila['id'].endswith('-no'):
        p = 1 - p
    print(json.dumps({{'id': fila['id'], 'probabilities': {{'A': p, 'B': 1 - p}}}}))
""")
    falso.chmod(falso.stat().st_mode | stat.S_IEXEC)

    # Por defecto, un mensaje que llega después de la pasada anterior.
    def escribir(id_, chat, texto, *, de_mi=False, hace=timedelta(seconds=-1)):
        cuando = (datetime.now(timezone.utc) - hace).strftime("%Y-%m-%d %H:%M:%S+00:00")
        con = sqlite3.connect(db)
        con.execute("INSERT INTO messages (id, chat_jid, sender, content, timestamp, is_from_me, media_type) "
                    "VALUES (?, ?, ?, ?, ?, ?, '')", (id_, chat, chat.split('@')[0] + "@s.whatsapp.net",
                                                    texto, cuando, de_mi))
        con.commit()
        con.close()

    def correr() -> str:
        env = {**os.environ, "HOME": str(tmp_path / "home-del-perfil"),
               "SECRE_WHATSAPP_ESTADO_DIR": str(tmp_path), "SECRE_LOCALJEV_PYTHON": str(falso)}
        return subprocess.run([sys.executable, str(SCRIPT)], env=env, check=True,
                              capture_output=True, text=True).stdout.strip()

    return escribir, correr, tmp_path


def test_primera_pasada_calla_y_luego_solo_lo_nuevo_de_otros(entorno):
    escribir, correr, raiz = entorno
    escribir("viejo", "34600@s.whatsapp.net", "hola de antes")
    assert correr() == CALLA
    assert correr() == CALLA

    escribir("a1", "34600@s.whatsapp.net", "¿puedes mañana a las 10 para la práctica?")
    escribir("a2", "34600@s.whatsapp.net", "esto lo escribí yo", de_mi=True)
    escribir("a3", "12345@g.us", "jajaja mirad esto")
    salida = correr()
    assert "2 mensajes nuevos" in salida
    assert "[m1]" in salida and "Irene: ¿puedes mañana" in salida
    assert "[m2]" in salida and "en Memes uni (grupo)" in salida
    assert "esto lo escribí yo" not in salida and "hola de antes" not in salida
    assert correr() == CALLA


def test_cada_mensaje_queda_registrado_con_su_puntuacion_local(entorno):
    escribir, correr, raiz = entorno
    correr()
    escribir("a1", "34600@s.whatsapp.net", "¿vienes a la práctica?")
    escribir("a2", "12345@g.us", "jajaja")
    correr()
    filas = [json.loads(l) for l in (raiz / "whatsapp-mensajes.jsonl").read_text().splitlines()]
    assert [(f["etiqueta"], f["p_local"]) for f in filas] == [("m1", 0.9), ("m2", 0.2)]
    assert oct((raiz / "whatsapp-mensajes.jsonl").stat().st_mode & 0o777) == "0o600"
    pendiente = json.loads((raiz / "whatsapp-visto.json").read_text())["pendiente"]
    assert pendiente["etiquetas"] == {"m1": ["34600@s.whatsapp.net", "a1"], "m2": ["12345@g.us", "a2"]}


def test_sin_scorer_avisa_igual(entorno, tmp_path):
    escribir, correr, raiz = entorno
    (raiz / "localjev-python").write_text("#!/bin/sh\nexit 1\n")
    correr()
    escribir("a1", "34600@s.whatsapp.net", "¿vienes?")
    assert "[m1]" in correr()
    fila = json.loads((raiz / "whatsapp-mensajes.jsonl").read_text().splitlines()[0])
    assert fila["p_local"] is None


def test_el_historial_que_vuelca_al_vincular_no_avisa(entorno):
    escribir, correr, raiz = entorno
    correr()
    escribir("h1", "34600@s.whatsapp.net", "mensaje de hace dos días", hace=timedelta(days=2))
    assert correr() == CALLA


def test_sin_vincular_calla(tmp_path):
    env = {**os.environ, "SECRE_WHATSAPP_ESTADO_DIR": str(tmp_path)}
    salida = subprocess.run([sys.executable, str(SCRIPT)], env=env, check=True,
                            capture_output=True, text=True).stdout.strip()
    assert salida == CALLA


# --- etiquetas del LLM ---------------------------------------------------

from lasecre import whatsapp_etiquetas as etiquetas  # noqa: E402


def test_separar_quita_la_linea_y_lee_las_etiquetas():
    texto, importantes = etiquetas.separar("irene te pide la práctica mañana a las 10, ¿te va?\n\nIMPORTANTES: m1, M3")
    assert texto == "irene te pide la práctica mañana a las 10, ¿te va?"
    assert importantes == {"m1", "m3"}
    assert etiquetas.separar("nada\nIMPORTANTES: -") == ("nada", set())
    assert etiquetas.separar("sin línea") == ("sin línea", None)


def test_decisiones_una_fila_por_mensaje():
    pendiente = {"pasada": 7, "etiquetas": {"m2": ["g@g.us", "b"], "m1": ["c@s.whatsapp.net", "a"], "m10": ["x", "z"]}}
    filas = etiquetas.decisiones(pendiente, {"m1"}, "llm")
    assert [(f["etiqueta"], f["importante"]) for f in filas] == [("m1", True), ("m2", False), ("m10", False)]
    assert filas[0] == {"pasada": 7, "etiqueta": "m1", "chat": "c@s.whatsapp.net", "id": "a", "importante": True, "origen": "llm"}


# --- umbral de la cascada --------------------------------------------------

from lasecre import cascada  # noqa: E402


def test_el_umbral_no_deja_fuera_ningun_importante():
    pares = [cascada.Par(1, 0.10, False), cascada.Par(1, 0.15, False),
             cascada.Par(2, 0.70, True), cascada.Par(2, 0.20, False),
             cascada.Par(3, 0.55, True), cascada.Par(4, 0.05, False)]
    u = cascada.elegir(pares)
    assert u.valor == 0.53 and u.recall == 1.0
    # Pasadas 1 y 4 enteras por debajo: se ahorraría el LLM en 2 de 4.
    assert u.pasadas_ahorradas == 0.5


def test_sin_importantes_no_hay_umbral():
    assert cascada.elegir([cascada.Par(1, 0.1, False)]).valor is None


def test_el_historial_que_llega_despues_de_vincular_no_avisa(entorno):
    """2026-10-10: el vigía arrancó con la base vacía (rowid 0) y al vincular
    WhatsApp volcó 9.712 mensajes; los de las últimas horas habrían salido como
    nuevos. Solo cuentan los mensajes posteriores a la pasada anterior."""
    escribir, correr, raiz = entorno
    assert correr() == CALLA  # primera pasada, base vacía
    escribir("h1", "34600@s.whatsapp.net", "de anoche, sincronizado al vincular", hace=timedelta(hours=2))
    escribir("n1", "34600@s.whatsapp.net", "nuevo de verdad", hace=timedelta(seconds=-5))
    salida = correr()
    assert "nuevo de verdad" in salida and "de anoche" not in salida
