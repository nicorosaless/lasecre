"""Compactación nocturna: cuándo se puede resumir la sesión de Telegram.

La regla es una sola: compactar de noche lo que de día haría esperar a la persona,
y nunca a la vez que un turno o que otra compactación.
"""

from lasecre.compactacion import Estado, decidir


def estado(**cambios) -> Estado:
    base = dict(tokens=150_000, inactiva_s=3 * 3600, gateway_vivo=True,
                turnos_en_curso=0, compactacion_en_curso=False)
    base.update(cambios)
    return Estado(**base)


def test_compacta_una_sesion_grande_y_quieta():
    decision = decidir(estado())
    assert decision.compactar
    assert "150000" in decision.motivo


def test_no_compacta_por_debajo_del_umbral():
    decision = decidir(estado(tokens=59_999))
    assert not decision.compactar
    assert not decision.reintentar


def test_el_umbral_es_inclusivo_y_configurable():
    assert decidir(estado(tokens=60_000)).compactar
    assert not decidir(estado(tokens=150_000), umbral=160_000).compactar


def test_espera_media_hora_desde_el_ultimo_mensaje():
    decision = decidir(estado(inactiva_s=29 * 60))
    assert not decision.compactar
    assert decision.reintentar
    assert decidir(estado(inactiva_s=30 * 60)).compactar


def test_nunca_a_la_vez_que_un_turno():
    decision = decidir(estado(turnos_en_curso=1))
    assert not decision.compactar
    assert decision.reintentar


def test_nunca_a_la_vez_que_otra_compactacion():
    decision = decidir(estado(compactacion_en_curso=True))
    assert not decision.compactar
    assert decision.reintentar


def test_si_no_sabe_si_hay_turnos_no_toca_nada():
    decision = decidir(estado(turnos_en_curso=None))
    assert not decision.compactar


def test_sin_gateway_vivo_no_compacta():
    assert not decidir(estado(gateway_vivo=False)).compactar


def test_forzar_salta_el_tamano_pero_no_la_seguridad():
    assert decidir(estado(tokens=50_000), forzar=True).compactar
    assert not decidir(estado(tokens=50_000, turnos_en_curso=1), forzar=True).compactar
    assert not decidir(estado(tokens=50_000, inactiva_s=60), forzar=True).compactar
    assert not decidir(estado(tokens=50_000, compactacion_en_curso=True),
                       forzar=True).compactar


def test_la_sesion_del_dm_de_100k_se_compacta_de_noche():
    """2026-12-05: la sesión del DM llevaba 16 días sin compactarse a ~100k
    (04:33: «102252 tokens, por debajo de 120000») y cada llamada fría
    reenviaba ~95k. De noche la caché del proveedor ya está fría: compactar
    no rompe nada que se fuera a aprovechar."""
    from lasecre.compactacion import UMBRAL_TOKENS

    assert UMBRAL_TOKENS == 60_000
    assert decidir(estado(tokens=102_252)).compactar


# --- de dónde sale la entrada de la sesión -------------------------------------------

import json
import sqlite3

from lasecre.compactacion import entrada_de_sesion

CLAVE = "agent:main:telegram:dm:42"


def perfil_con(tmp_path, *, en_db=None, en_json=None, scope=None):
    (tmp_path / "sessions").mkdir()
    if en_json is not None:
        (tmp_path / "sessions/sessions.json").write_text(json.dumps({CLAVE: en_json}))
    conexion = sqlite3.connect(tmp_path / "state.db")
    conexion.execute("CREATE TABLE gateway_routing (scope TEXT NOT NULL DEFAULT '', "
                     "session_key TEXT NOT NULL, entry_json TEXT NOT NULL, "
                     "updated_at REAL NOT NULL, PRIMARY KEY (scope, session_key))")
    if en_db is not None:
        conexion.execute("INSERT INTO gateway_routing VALUES (?, ?, ?, 0)",
                         (scope or str((tmp_path / "sessions").resolve()), CLAVE,
                          json.dumps(en_db)))
    conexion.commit()
    conexion.close()
    return tmp_path


def test_la_entrada_sale_de_state_db_y_no_del_espejo_caducado(tmp_path):
    """2026-12-05: sessions.json es un espejo que Hermes solo reescribe al
    crear o cambiar de sesión. El del DM seguía con 90 833 tokens del 24-11;
    la fila de `gateway_routing` decía 50 147. Con el espejo, la compactación
    nocturna saltaba siempre, midiera lo que midiera la sesión."""
    perfil = perfil_con(
        tmp_path,
        en_db={"session_id": "s1", "last_prompt_tokens": 50_147},
        en_json={"session_id": "s1", "last_prompt_tokens": 90_833},
    )
    assert entrada_de_sesion(perfil, CLAVE)["last_prompt_tokens"] == 50_147


def test_otro_ambito_de_state_db_no_cuenta(tmp_path):
    perfil = perfil_con(tmp_path, en_db={"session_id": "otra"}, scope="/otro/perfil",
                        en_json={"session_id": "s1"})
    assert entrada_de_sesion(perfil, CLAVE)["session_id"] == "s1"


def test_sin_fila_en_state_db_vale_el_espejo(tmp_path):
    perfil = perfil_con(tmp_path, en_json={"session_id": "s1", "last_prompt_tokens": 7})
    assert entrada_de_sesion(perfil, CLAVE) == {"session_id": "s1", "last_prompt_tokens": 7}


def test_sin_sesion_en_ningun_sitio_no_hay_entrada(tmp_path):
    assert entrada_de_sesion(perfil_con(tmp_path), CLAVE) == {}
    assert entrada_de_sesion(tmp_path / "no-existe", CLAVE) == {}


def test_leer_la_entrada_no_escribe_en_state_db(tmp_path):
    perfil = perfil_con(tmp_path, en_db={"session_id": "s1"})
    antes = (perfil / "state.db").read_bytes()
    entrada_de_sesion(perfil, CLAVE)
    assert (perfil / "state.db").read_bytes() == antes
    assert not (perfil / "state.db-wal").exists()
