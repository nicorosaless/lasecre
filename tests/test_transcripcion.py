"""¿Parece mal transcrita una nota de voz? Entonces la secre repite y pregunta."""

from __future__ import annotations

import pytest

from lasecre import transcripcion


@pytest.mark.parametrize("texto", [
    "Apunta en el to-do llamar a Bernal el jueves por la mañana",
    "¿Qué tengo mañana en el calendario?",
    "Mándale a Irene el PDF de las propuestas que te pasé ayer",
    "Búscame el enunciado de la práctica de SBC en el Racó",
])
def test_una_nota_clara_no_es_dudosa(texto):
    assert transcripcion.motivos_de_duda(texto) == []


def test_muy_corta_es_dudosa():
    assert "muy corta" in transcripcion.motivos_de_duda("borra eso")


def test_palabras_repetidas_son_dudosas():
    assert "palabras repetidas" in transcripcion.motivos_de_duda(
        "manda manda manda el correo a ana ahora mismo")


def test_palabras_raras_son_dudosas():
    motivos = transcripcion.motivos_de_duda("envía el qxzrtpl a bvrnkst del grupo de trabajo")
    assert "palabras raras" in motivos


def test_caracteres_fuera_del_alfabeto_son_dudosos():
    assert "palabras raras" in transcripcion.motivos_de_duda(
        "apunta en todoist comprar лекарство para mañana por la tarde")


def test_una_url_o_un_correo_no_son_palabras_raras():
    assert transcripcion.motivos_de_duda(
        "mira github.com/marta-portatil y escríbele a ana@upc.edu sobre la práctica") == []


@pytest.mark.parametrize("texto,accion", [
    ("manda el correo a bernal", True),
    ("Borra el evento de mañana", True),
    ("apunta comprar leche", True),
    ("lanza un hilo para arreglar el login", True),
    ("¿qué tengo mañana?", False),
    ("cómo va el hilo de sbc", False),
])
def test_parece_accion(texto, accion):
    assert transcripcion.parece_accion(texto) is accion


def test_el_transcrito_sale_del_mensaje_que_monta_hermes():
    assert transcripcion.transcrito('"apunta comprar leche"') == "apunta comprar leche"
    assert transcripcion.transcrito('"uno"\n\n"dos"') == "uno dos"
    assert transcripcion.transcrito("texto escrito a mano") is None


def test_el_contexto_explica_por_que_y_que_hacer():
    contexto = transcripcion.contexto('"borra eso"')
    assert contexto and "muy corta" in contexto and "confirm" in contexto.lower()


def test_sin_dudas_no_hay_contexto():
    assert transcripcion.contexto('"¿Qué tengo mañana en el calendario de la universidad?"') is None


def test_palabras_partidas_son_dudosas():
    """Parakeet parte las palabras que no conoce en sílabas sueltas."""
    assert "palabras partidas" in transcripcion.motivos_de_duda(
        "a punta en el to du com prar le che pa ra ma ña na")


def test_las_palabras_cortas_de_verdad_no_cuentan_como_partidas():
    assert transcripcion.motivos_de_duda(
        "y si me lo pasas a mí de la que te dio él en la uni ya me va bien") == []


@pytest.mark.parametrize("texto", ["Sí.", "vale, hazlo", "no", "Venga, dale", "sí, perfecto"])
def test_un_si_o_un_no_no_vuelve_a_pedir_confirmacion(texto):
    """Es la respuesta a «¿lo hago?»: pedir confirmación otra vez sería un bucle."""
    assert transcripcion.motivos_de_duda(texto) == []
