"""Una foto sin pie no es una petición de describirla.

Fallo del 2026-10-09: la persona pidió una foto de Roberto con un helado, la secre
le pidió una foto de referencia y la persona la mandó sin texto. Hermes rellena ese
hueco con «What do you see in this image?» (`agent/image_routing.py`), el
modelo lo leyó como una orden de la persona y describió la foto en vez de editarla.
"""

from __future__ import annotations

import pytest

from lasecre.adjuntos import TEXTO_FOTO_SIN_PIE, texto_de_foto_sin_pie


@pytest.mark.parametrize(
    "tipo, medios",
    [
        ("photo", ["image/jpeg"]),
        ("photo", []),
        # Una imagen mandada como fichero llega como documento.
        ("document", ["image/png"]),
    ],
)
def test_una_foto_sin_texto_lleva_un_texto_que_no_pide_describirla(tipo, medios):
    texto = texto_de_foto_sin_pie("", tipo, medios)
    assert texto == TEXTO_FOTO_SIN_PIE
    assert "What do you see" not in texto
    # Remite a la conversación: la foto puede ser la que faltaba.
    assert "pendiente" in texto


def test_solo_espacios_cuenta_como_sin_texto():
    assert texto_de_foto_sin_pie("  \n", "photo", ["image/jpeg"]) == TEXTO_FOTO_SIN_PIE


def test_si_dueno_escribe_algo_su_texto_manda():
    # «¿qué ves aquí?» sigue siendo una petición de describir.
    assert texto_de_foto_sin_pie("¿qué ves aquí?", "photo", ["image/jpeg"]) is None


@pytest.mark.parametrize(
    "tipo, medios",
    [
        # La nota de voz llega sin texto y se transcribe después: no se toca.
        ("voice", ["audio/ogg"]),
        ("text", []),
        ("document", ["application/pdf"]),
    ],
)
def test_lo_que_no_es_imagen_no_se_toca(tipo, medios):
    assert texto_de_foto_sin_pie("", tipo, medios) is None
