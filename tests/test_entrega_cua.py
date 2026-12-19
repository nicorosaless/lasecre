"""Los gestos de cua en Chrome van en primer plano desde el primer intento."""
from __future__ import annotations

from lasecre.entrega_cua import con_primer_plano, es_chrome


def chrome(pid):
    return pid == 10


def test_un_gesto_en_chrome_sin_modo_va_en_primer_plano():
    for gesto in ("click", "type_text", "press_key", "scroll"):
        args = {"pid": 10, "window_id": 3, "element_token": "s1:2"}
        assert con_primer_plano(f"mcp__cua__{gesto}", args, chrome) == {**args, "delivery_mode": "foreground"}


def test_un_modo_explicito_se_respeta():
    assert con_primer_plano("mcp__cua__click", {"pid": 10, "delivery_mode": "background"}, chrome) is None


def test_fuera_de_chrome_o_sin_gesto_no_se_toca():
    assert con_primer_plano("mcp__cua__click", {"pid": 11}, chrome) is None
    assert con_primer_plano("mcp__cua__get_window_state", {"pid": 10}, chrome) is None
    assert con_primer_plano("mcp__secretaria__pedir_dato", {"pid": 10}, chrome) is None
    assert con_primer_plano("mcp__cua__click", {"x": 3, "y": 4}, chrome) is None


def test_el_pid_puede_venir_en_target():
    args = {"target": {"kind": "window", "pid": 10, "window_id": 3}, "text": "hola"}
    assert con_primer_plano("mcp__cua__type_text", args, chrome)["delivery_mode"] == "foreground"


def test_es_chrome_lee_el_comm_del_proceso(tmp_path):
    (tmp_path / "10").mkdir()
    (tmp_path / "10" / "comm").write_text("chrome\n")
    (tmp_path / "11").mkdir()
    (tmp_path / "11" / "comm").write_text("gnome-terminal-\n")
    assert es_chrome(10, tmp_path) and not es_chrome(11, tmp_path) and not es_chrome(12, tmp_path)


# --- lo que en Chrome no entra: type_text y el clic en un radio -------------------------

from lasecre.entrega_cua import consejo  # noqa: E402

RADIO = {"role": "radio button", "label": "Cambio de domicilio", "actions": ["check", "showContextMenu"]}
BOTON = {"role": "push button", "label": "Siguiente", "actions": ["press", "showContextMenu"]}


def test_type_text_en_chrome_se_cambia_por_pegar():
    motivo = consejo("mcp__cua__type_text", {"pid": 10, "text": "Alex Prueba Martín"}, None, chrome)
    assert "clipboard_write" in motivo and "ctrl" in motivo


def test_type_text_fuera_de_chrome_o_vacio_pasa():
    assert consejo("mcp__cua__type_text", {"pid": 11, "text": "hola"}, None, chrome) is None
    assert consejo("mcp__cua__type_text", {"pid": 10, "text": ""}, None, chrome) is None


def test_un_clic_en_un_radio_de_chrome_se_cambia_por_espacio():
    args = {"pid": 10, "element_token": "s1:57"}
    motivo = consejo("mcp__cua__click", args, RADIO, chrome)
    assert "space" in motivo and "s1:57" in motivo
    assert consejo("mcp__cua__click", args, BOTON, chrome) is None
    assert consejo("mcp__cua__click", args, None, chrome) is None
    assert consejo("mcp__cua__press_key", {**args, "key": "space"}, RADIO, chrome) is None
