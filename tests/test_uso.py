"""`python -m lasecre.uso` repite el recuento de llamadas del plan de
reducción (docs/reduccion/plan.md, §1.3) leyendo el `state.db` de Hermes sin
poder escribirlo."""

from __future__ import annotations

import json
import sqlite3

import pytest

from lasecre import uso

DIA = 86_400.0
AHORA = 1_796_860_800.0  # 2026-12-09 00:00 UTC


def _llamada(nombre: str, argumentos: dict | None = None) -> dict:
    return {"id": "c", "type": "function",
            "function": {"name": nombre, "arguments": json.dumps(argumentos or {})}}


@pytest.fixture
def db(tmp_path):
    ruta = tmp_path / "state.db"
    con = sqlite3.connect(ruta)
    con.executescript(
        "CREATE TABLE sessions (id TEXT PRIMARY KEY, source TEXT NOT NULL);"
        "CREATE TABLE messages (id INTEGER PRIMARY KEY AUTOINCREMENT,"
        " session_id TEXT NOT NULL, role TEXT NOT NULL, tool_calls TEXT,"
        " timestamp REAL NOT NULL);")
    con.executemany("INSERT INTO sessions VALUES (?, ?)",
                    [("tg", "telegram"), ("cr", "cron")])
    filas = [
        ("tg", [_llamada("mcp__secretaria__correo_buscar"),
                _llamada("mcp__secretaria__correo_buscar")], AHORA - 1 * DIA),
        ("cr", [_llamada("mcp__secretaria__correo_buscar")], AHORA - 2 * DIA),
        ("tg", [_llamada("tool_call", {"name": "mcp__secretaria__t3_resumen_hilo",
                                       "arguments": {"threadId": "x"}})], AHORA - 3 * DIA),
        ("tg", [_llamada("terminal")], AHORA - 3 * DIA),
        # Fuera de la ventana de 30 días: solo cuenta en el total.
        ("tg", [_llamada("mcp__secretaria__seguro_leer")], AHORA - 40 * DIA),
    ]
    con.executemany(
        "INSERT INTO messages (session_id, role, tool_calls, timestamp) VALUES (?, 'assistant', ?, ?)",
        [(s, json.dumps(l), t) for s, l, t in filas])
    con.execute("INSERT INTO messages (session_id, role, tool_calls, timestamp) "
                "VALUES ('tg', 'assistant', 'no es json', ?)", (AHORA - DIA,))
    con.commit()
    con.close()
    return ruta


def test_cuenta_por_herramienta_en_la_ventana_y_desde_siempre(db):
    r = uso.contar(db, dias=30, ahora=AHORA)
    assert r["correo_buscar"] == {"ventana": 3, "total": 3,
                                  "por_origen": {"telegram": 2, "cron": 1},
                                  "via_tool_call": 0}
    assert r["seguro_leer"]["ventana"] == 0
    assert r["seguro_leer"]["total"] == 1


def test_una_llamada_por_tool_call_cuenta_para_la_herramienta_destino(db):
    r = uso.contar(db, dias=30, ahora=AHORA)
    assert r["t3_resumen_hilo"]["ventana"] == 1
    assert r["t3_resumen_hilo"]["via_tool_call"] == 1


def test_lo_que_no_es_del_mcp_se_cuenta_con_su_nombre_entero(db):
    r = uso.contar(db, dias=30, ahora=AHORA)
    assert r["terminal"]["ventana"] == 1
    assert r["tool_call"]["ventana"] == 1


def test_no_puede_escribir_en_la_base(db, monkeypatch):
    """Se abre igual que `contar` la abre y se intenta escribir."""
    aperturas = []
    original = sqlite3.connect

    def espia(*args, **kwargs):
        aperturas.append((args, kwargs))
        return original(*args, **kwargs)

    monkeypatch.setattr(uso.sqlite3, "connect", espia)
    uso.contar(db, dias=30, ahora=AHORA)
    args, kwargs = aperturas[0]
    con = original(*args, **kwargs)
    with pytest.raises(sqlite3.OperationalError, match="readonly"):
        con.execute("DELETE FROM messages")
    con.close()


def test_la_salida_lista_las_del_catalogo_sin_llamadas(db, capsys):
    assert uso.main(["--db", str(db), "--dias", "30", "--ahora", str(AHORA)]) == 0
    salida = capsys.readouterr().out
    assert "correo_buscar" in salida
    sin_uso = salida.split("Del catálogo sin llamadas")[1]
    assert "memoria_olvidar" in sin_uso
    assert "correo_buscar" not in sin_uso


def test_json_es_repetible(db, capsys):
    uso.main(["--db", str(db), "--dias", "30", "--ahora", str(AHORA), "--json"])
    primera = capsys.readouterr().out
    uso.main(["--db", str(db), "--dias", "30", "--ahora", str(AHORA), "--json"])
    assert capsys.readouterr().out == primera
    datos = json.loads(primera)
    assert datos["herramientas"]["correo_buscar"]["ventana"] == 3
    assert "memoria_olvidar" in datos["catalogo_sin_llamadas"]


def test_sin_base_dice_donde_la_busco(tmp_path, capsys):
    assert uso.main(["--db", str(tmp_path / "no.db")]) == 1
    assert "no.db" in capsys.readouterr().err
