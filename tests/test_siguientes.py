"""La línea `SIGUIENTE:` de la secre y sus botones (plan, 2.5 y fase 6)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from lasecre import botones, siguientes

T0 = datetime(2026, 11, 21, 10, 0, tzinfo=timezone.utc)


def test_la_linea_sale_del_texto_con_sus_opciones():
    texto = "Tienes SBC mañana a las 10:00.\n\nSIGUIENTE: Añadir recordatorio | Ver la entrega"
    assert siguientes.partir(texto) == ("Tienes SBC mañana a las 10:00.",
                                        ["Añadir recordatorio", "Ver la entrega"])


def test_sin_linea_el_texto_no_cambia():
    texto = "Hecho.\nSIGUIENTE paso: nada"
    assert siguientes.partir(texto) == (texto, [])


def test_solo_cuenta_la_ultima_linea():
    texto = "SIGUIENTE: esto no\nY aquí sigue la respuesta."
    assert siguientes.partir(texto) == (texto, [])


@pytest.mark.parametrize("linea", ["SIGUIENTE: A | B", "Siguiente: A | B", "**SIGUIENTE:** A | B",
                                   "  SIGUIENTE :A|B  "])
def test_la_marca_admite_mayusculas_y_negrita(linea):
    assert siguientes.partir(f"Hola\n{linea}\n") == ("Hola", ["A", "B"])


def test_como_mucho_tres_sin_vacias_ni_repetidas():
    assert siguientes.partir("x\nSIGUIENTE: A | | B | a | C | D")[1] == ["A", "B", "C"]


def test_nada_irreversible_en_un_boton():
    _, opciones = siguientes.partir("x\nSIGUIENTE: Envía el correo | Ver el borrador | Borra la cola"
                                    " | Pagar la matrícula")
    assert opciones == ["Ver el borrador"]


def test_una_linea_sin_opciones_se_quita_igual():
    assert siguientes.partir("Hecho.\nSIGUIENTE: ") == ("Hecho.", [])


def test_una_opcion_larga_se_recorta():
    _, [opcion] = siguientes.partir("x\nSIGUIENTE: " + "palabra " * 40)
    assert len(opcion) <= siguientes.MAX_TEXTO and not opcion.endswith(" ")


@pytest.mark.parametrize("borrador,visto", [
    ("Tienes SBC mañana.\nSIGUIENTE: Añadir", "Tienes SBC mañana."),
    ("Tienes SBC mañana.\nSIGUI", "Tienes SBC mañana."),
    ("Tienes SBC mañana.\nS", "Tienes SBC mañana.\nS"),
    ("Tienes SBC mañana.\nSiempre", "Tienes SBC mañana.\nSiempre"),
    ("Tienes SBC", "Tienes SBC"),
])
def test_el_borrador_no_ensena_la_linea_a_medias(borrador, visto):
    assert siguientes.en_borrador(borrador) == visto


def test_el_teclado_lleva_una_ficha_por_opcion_y_cabe_en_telegram(tmp_path):
    fichas = botones.Botones(tmp_path)
    teclado = siguientes.teclado(["Añadir recordatorio", "Ver la entrega"], lambda texto: fichas.crear(
        "siguiente", "respuesta:7:900", {"texto": texto, "chat": "7"}, T0))
    [fila] = teclado["inline_keyboard"]
    assert [b["text"] for b in fila] == ["Añadir recordatorio", "Ver la entrega"]
    assert all(b["callback_data"].startswith("s:siguiente:") for b in fila)
    assert all(len(b["callback_data"].encode()) <= 64 for b in fila)


def test_la_opcion_pulsada_se_queda_con_un_tick():
    """Pulsada, la opción no desaparece: queda «✓ …» y las demás se van."""
    teclado = siguientes.pulsado("Avisarme cuando abra la convocatoria", "s:siguiente:abcdefghij")
    assert teclado == {"inline_keyboard": [[{"text": "✓ Avisarme cuando abra la convocatoria",
                                              "callback_data": "s:siguiente:abcdefghij"}]]}


def test_el_tick_no_pasa_del_largo_de_un_boton():
    [[boton]] = siguientes.pulsado("x" * 200, "s:siguiente:abcdefghij")["inline_keyboard"]
    assert boton["text"].startswith("✓ ") and len(boton["text"]) <= 64


def test_una_opcion_sola_tambien_vale():
    """Una pregunta de sí o no («¿te aviso cuando abra?») es un botón solo."""
    texto, opciones = siguientes.partir("¿Te aviso cuando abra?\nSIGUIENTE: Avísame cuando abra")
    assert (texto, opciones) == ("¿Te aviso cuando abra?", ["Avísame cuando abra"])


def test_opciones_largas_van_una_por_fila():
    teclado = siguientes.teclado(["Añadir un recordatorio para mañana", "No"], lambda t: f"s:x:{t[:2]}")
    assert [len(f) for f in teclado["inline_keyboard"]] == [1, 1]


# --- la acción en el libro de botones ---------------------------------------------------


def crear(tmp_path, texto, tarjeta="respuesta:7:900"):
    return botones.Botones(tmp_path).crear("siguiente", tarjeta, {"texto": texto, "chat": "7"}, T0)


def test_pulsar_devuelve_el_texto_a_inyectar_y_gasta_las_demas(tmp_path):
    a, b = crear(tmp_path, "Añadir recordatorio"), crear(tmp_path, "Ver la entrega")
    fichas = botones.Botones(tmp_path)
    resultado = fichas.resolver(a, 7, 7, T0, t3=None)
    assert (resultado.ok, resultado.accion, resultado.texto, resultado.chat) == (
        True, "siguiente", "Añadir recordatorio", "7")
    assert fichas.resolver(a, 7, 7, T0, t3=None).ok is False  # un solo uso
    otra = fichas.resolver(b, 7, 7, T0, t3=None)
    assert otra.ok is False and otra.texto == ""


def test_otro_usuario_no_gasta_la_ficha(tmp_path):
    a = crear(tmp_path, "Ver la entrega")
    fichas = botones.Botones(tmp_path)
    assert fichas.resolver(a, 99, 7, T0, t3=None).ok is False
    assert fichas.resolver(a, 7, 7, T0, t3=None).ok is True


def test_una_ficha_de_siguiente_caduca(tmp_path):
    a = crear(tmp_path, "Ver la entrega")
    resultado = botones.Botones(tmp_path).resolver(a, 7, 7, T0 + timedelta(days=3), t3=None)
    assert resultado.ok is False and "caducado" in resultado.aviso
