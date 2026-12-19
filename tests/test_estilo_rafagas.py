"""Ráfagas de 1 a 4 burbujas en Telegram (estilo Instinct, 2026-12-04).

Instinct escribe la respuesta entera y la suelta en trozos: una idea por
mensaje, las listas juntas. `lasecre.rafagas.partir` hace lo mismo con la
respuesta de la secre, solo en la capa de envío de Telegram: la sesión de
Hermes, los evals, la voz y la app ven el mensaje entero.
"""

from __future__ import annotations

import pytest

from lasecre.rafagas import MARCA, MAX_BURBUJAS, limpiar, partir


def test_una_respuesta_corta_es_una_sola_burbuja():
    assert partir("Apuntado comprar pilas en Pruebas para el viernes.") == [
        "Apuntado comprar pilas en Pruebas para el viernes."]


def test_dos_parrafos_cortos_que_caben_juntos_no_se_parten():
    # Partir «Hecho.» de «Te aviso cuando termine.» solo mete ruido.
    assert partir("Hecho.\n\nTe aviso cuando termine.") == ["Hecho.\n\nTe aviso cuando termine."]


def test_una_confirmacion_y_una_propuesta_van_en_dos_burbujas():
    texto = ("Hecho, SBC primero.\n\n"
             "Para la próxima: plazo de menos de 48 h + decisión tuya = va primero. ¿Te cuadra?")
    assert partir(texto) == ["Hecho, SBC primero.",
                             "Para la próxima: plazo de menos de 48 h + decisión tuya = va primero. "
                             "¿Te cuadra?"]


def test_respuesta_matiz_y_pregunta_van_en_tres_burbujas():
    texto = ("KORA sigue en manos de Ángel y David: Carreras dejó por escrito que comparan "
             "datos en menos de 24 h desde tu aviso del martes a las 18:17.\n\n"
             "Lo de Ferran es otro hilo: la duda del formato ya está aclarada y no "
             "bloquea la comparación.\n\n"
             "Su ventana se cerró ayer. ¿Les escribo un recordatorio corto?")
    burbujas = partir(texto)
    assert len(burbujas) == 3
    assert burbujas[0].startswith("KORA sigue")
    assert burbujas[1].startswith("Lo de Ferran")
    assert burbujas[2].endswith("¿Les escribo un recordatorio corto?")


def test_una_lista_va_entera_con_su_entrada():
    texto = ("Tienes 3 frentes que mueves tú, con fecha:\n\n"
             "• **5 dic, 23:59** — entrega de SBC\n"
             "• **6 dic** — contestar a Aina\n\n"
             "• **9 dic** — renovar el DNI\n\n"
             "Lo de la Marató sigue sin confirmar; si mañana no dicen nada, "
             "tocaría escribirles otra vez.")
    burbujas = partir(texto)
    assert len(burbujas) == 2
    lista = burbujas[0]
    assert lista.startswith("Tienes 3 frentes")
    assert "SBC" in lista and "Aina" in lista and "DNI" in lista
    assert burbujas[1].startswith("Lo de la Marató")


def test_un_bloque_de_codigo_no_se_parte_aunque_tenga_lineas_en_blanco():
    codigo = "```\nuv venv --python 3.11\n\nuv pip install pytest\n```"
    texto = (f"Para los tests del worktree, primero el venv local y luego pytest:\n\n{codigo}\n\n"
             "Después corre `.venv/bin/python -m pytest` desde la raíz del repo y listo.")
    burbujas = partir(texto)
    assert any(codigo in b for b in burbujas)
    assert all(b.count("```") % 2 == 0 for b in burbujas)
    # El código va con la frase que lo presenta.
    assert burbujas[0].startswith("Para los tests") and codigo in burbujas[0]


def test_una_alerta_corta_va_pegada_a_lo_que_matiza():
    texto = ("MediaMarkt dice que te devuelve los 89 € del pedido en 5 días hábiles por "
             "el mismo método de pago.\n\n"
             "⚠️ El remitente no está verificado.\n\n"
             "Si quieres, lo confirmo por el canal oficial antes de que hagas nada con ese correo.")
    burbujas = partir(texto)
    assert "⚠️ El remitente no está verificado." in burbujas[0]


def test_nunca_mas_de_cuatro_burbujas_y_no_se_pierde_nada():
    parrafos = [f"Idea número {i}: una frase bastante larga para que no se junte con nada más "
                f"de lo que va alrededor en la respuesta." for i in range(1, 8)]
    texto = "\n\n".join(parrafos)
    burbujas = partir(texto)
    assert len(burbujas) == MAX_BURBUJAS == 4
    junto = "\n\n".join(burbujas)
    for p in parrafos:
        assert p in junto
    # La primera idea y la última van solas: respuesta arriba, cierre al final.
    assert burbujas[0] == parrafos[0] and burbujas[-1] == parrafos[-1]


def test_la_marca_explicita_manda_y_desaparece():
    texto = f"Hecho: borrador en Gmail.\n{MARCA}\nOjo, va desde la cuenta de la UPC."
    assert partir(texto) == ["Hecho: borrador en Gmail.", "Ojo, va desde la cuenta de la UPC."]
    assert MARCA not in limpiar(texto)
    assert limpiar(texto) == "Hecho: borrador en Gmail.\n\nOjo, va desde la cuenta de la UPC."


def test_la_marca_explicita_tambien_respeta_el_tope():
    texto = MARCA.join(["uno", "dos", "tres", "cuatro", "cinco"])
    burbujas = partir(texto)
    assert burbujas == ["uno", "dos", "tres\n\ncuatro", "cinco"]


@pytest.mark.parametrize("texto", [
    "[[audio_as_voice]]\nMEDIA:/tmp/respuesta.ogg",
    "Aquí tienes la nota de voz.\n\nMEDIA:/tmp/nota.ogg\n\nY el resumen va debajo en una línea.",
])
def test_lo_que_lleva_voz_o_ficheros_no_se_parte(texto):
    assert partir(texto) == [texto]


def test_un_texto_vacio_no_da_burbujas_vacias():
    assert partir("") == [""]
    assert partir(f"\n{MARCA}\n") == [f"\n{MARCA}\n"]


def test_sin_rafaga_sale_un_solo_mensaje_limpio():
    texto = f"Primero esto, que es lo que importa.\n{MARCA}\nY luego esto."
    assert partir(texto, activo=False) == ["Primero esto, que es lo que importa.\n\nY luego esto."]
