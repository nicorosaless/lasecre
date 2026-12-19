"""Formatos de lo que la secre pide a la persona por chat: qué se acepta y qué no."""
from __future__ import annotations

import pytest

from lasecre.datos import Formato, extraer, parece_codigo, validar


@pytest.mark.parametrize("texto", ["1234", "12345", "314159", "1234567", "12345678"])
def test_un_codigo_va_de_cuatro_a_ocho_cifras(texto):
    assert extraer(Formato.CODIGO, texto).valor == texto


def test_el_codigo_de_telegram_de_cinco_cifras_vale():
    # El de Telegram Web tiene cinco: el 2FA de seis lo dejaba fuera.
    assert extraer(Formato.CODIGO, "54321").valor == "54321"


@pytest.mark.parametrize("texto", ["123", "123456789", "abcd", "", "   "])
def test_fuera_de_rango_no_es_codigo(texto):
    assert extraer(Formato.CODIGO, texto).valor is None


@pytest.mark.parametrize("texto,esperado", [
    ("123 456", "123456"), ("12-345", "12345"), ("  54321  ", "54321"),
    ("el código es 54321", "54321"), ("ya te lo paso: 314159 va", "314159"),
])
def test_el_codigo_se_encuentra_con_separadores_o_entre_palabras(texto, esperado):
    assert extraer(Formato.CODIGO, texto).valor == esperado


def test_dos_numeros_que_podrian_ser_codigo_son_ambiguos():
    resultado = extraer(Formato.CODIGO, "o 12345 o 67890, no sé")
    assert resultado.valor is None
    assert resultado.ambiguo


def test_un_mensaje_sin_cifras_no_es_ambiguo():
    resultado = extraer(Formato.CODIGO, "no me llega el sms")
    assert resultado.valor is None
    assert not resultado.ambiguo


@pytest.mark.parametrize("texto,esperado", [
    ("G-123456", "G-123456"), ("ab12cd", "ab12cd"), ("toma: X7Y9Z2", "X7Y9Z2"),
])
def test_alfanumerico_lleva_al_menos_una_cifra(texto, esperado):
    assert extraer(Formato.ALFANUMERICO, texto).valor == esperado


@pytest.mark.parametrize("texto", ["vale", "gracias", "abc", "x" * 30])
def test_una_palabra_sin_cifras_no_es_alfanumerico(texto):
    assert extraer(Formato.ALFANUMERICO, texto).valor is None


@pytest.mark.parametrize("texto,esperado", [
    ("+34 600 11 22 33", "+34600112233"), ("600-112-233", "600112233"),
    ("(+34) 600.112.233", "+34600112233"),
])
def test_telefono_se_normaliza(texto, esperado):
    assert extraer(Formato.TELEFONO, texto).valor == esperado


@pytest.mark.parametrize("texto", ["llámame", "12345", "+34 6 00 11 22 33 44 55 66 77"])
def test_lo_que_no_es_telefono_no_pasa(texto):
    assert extraer(Formato.TELEFONO, texto).valor is None


def test_texto_es_una_linea_que_no_es_un_comando():
    assert extraer(Formato.TEXTO, "  Calle Mayor 3, 2º  ").valor == "Calle Mayor 3, 2º"
    assert extraer(Formato.TEXTO, "/parar").valor is None
    assert extraer(Formato.TEXTO, "dos\nlíneas").valor is None
    assert extraer(Formato.TEXTO, "x" * 201).valor is None


def test_el_resultado_no_ensena_el_valor_al_imprimirse():
    resultado = extraer(Formato.CODIGO, "54321")
    assert "54321" not in repr(resultado)
    assert "54321" not in str(resultado)


@pytest.mark.parametrize("formato,valor,ok", [
    (Formato.CODIGO, "54321", True), (Formato.CODIGO, "5432a", False),
    (Formato.ALFANUMERICO, "G-123456", True), (Formato.ALFANUMERICO, "hola", False),
    (Formato.TELEFONO, "+34600112233", True), (Formato.TELEFONO, "+34 600", False),
    (Formato.TELEFONO, "600112233", True), (Formato.TELEFONO, "314159", False),
    (Formato.TEXTO, "Calle Mayor 3", True), (Formato.TEXTO, "a\nb", False),
])
def test_validar_es_estricto_con_el_valor_ya_normalizado(formato, valor, ok):
    assert validar(formato, valor) is ok


def test_parece_codigo_detecta_cifras_sueltas_de_cuatro_a_ocho():
    assert parece_codigo("toma 54321")
    assert not parece_codigo("son las 3 y 12")
    assert not parece_codigo("1234567890123456")


def test_formato_desconocido_falla_sin_citar_lo_recibido():
    with pytest.raises(ValueError) as error:
        Formato.desde("contraseña")
    assert "contraseña" in str(error.value)  # el nombre del formato sí, no es un secreto


# --- revisión 2026-11-19: tolerancia del canal y fallar cerrado ---------------------


@pytest.mark.parametrize("texto,esperado", [
    ("mi número es 612345678", "612345678"), ("es el +34 612 345 678", "+34612345678"),
    ("+34 612 345 678, gracias", "+34612345678"),
])
def test_el_telefono_se_encuentra_entre_palabras(texto, esperado):
    assert extraer(Formato.TELEFONO, texto).valor == esperado


def test_un_telefono_necesita_nueve_cifras_o_prefijo():
    # Un código de seis cifras no puede colarse en una ventana de teléfono.
    assert extraer(Formato.TELEFONO, "314159").valor is None
    assert extraer(Formato.TELEFONO, "314159").ambiguo
    assert validar(Formato.TELEFONO, "+3461234")
    assert not validar(Formato.TELEFONO, "61234567")


@pytest.mark.parametrize("texto,esperado", [("123 456", "123456"), ("G-123 456", "G-123456"),
                                            ("AB12-CD34", "AB12-CD34")])
def test_alfanumerico_con_espacios_se_junta(texto, esperado):
    assert extraer(Formato.ALFANUMERICO, texto).valor == esperado


@pytest.mark.parametrize("formato", [Formato.CODIGO, Formato.ALFANUMERICO, Formato.TELEFONO])
def test_cifras_que_no_se_entienden_son_ambiguas_y_no_pasan(formato):
    resultado = extraer(formato, "o el 612345678 o el 699887766, no sé")
    assert resultado.valor is None and resultado.ambiguo


@pytest.mark.parametrize("texto", ["612345678", "123 456", "AB12-CD34", "+34 612 345 678", "54321"])
def test_parece_codigo_cubre_todos_los_formatos_secretos(texto):
    assert parece_codigo(texto)


@pytest.mark.parametrize("texto", ["hola", "son las 3", "nos vemos el 12", "vale"])
def test_parece_codigo_deja_la_charla(texto):
    assert not parece_codigo(texto)


def test_tapar_quita_cifras_y_fichas_que_podrian_ser_el_dato():
    from lasecre.datos import tapar

    texto = 'entry "Code" = "54321"; tel +34 612 345 678; ref G-123456; paso 2 de 3'
    tapado = tapar(texto)
    for valor in ("54321", "612 345 678", "G-123456"):
        assert valor not in tapado
    assert "paso 2 de 3" in tapado and "Code" in tapado


# --- tapar solo lo entregado (segunda pasada del benchmark difícil) ------------------

def test_tapar_valores_tapa_el_dato_y_sus_variantes_y_deja_el_resto():
    from lasecre.datos import TAPADO, tapar_valores
    texto = ("Código 482913 · 482 913 · 482-913. Expediente BX-4471, plazo hasta el "
             "4 de diciembre de 2026. Código ab12cd: AB12CD")
    tapado = tapar_valores(texto, ["482913", "AB12CD"])
    assert "482" not in tapado and "ab12cd" not in tapado.lower()
    assert tapado.count(TAPADO) == 5
    assert "BX-4471" in tapado and "4 de diciembre de 2026" in tapado


def test_tapar_valores_sin_valores_no_toca_nada():
    from lasecre.datos import tapar_valores
    assert tapar_valores("482913", []) == "482913"


# --- avisos con un código de verificación (2026-11-24) ------------------------------
# Dos avisos de la secre («el código de OpenAI … es 123456») acabaron guardados
# en la sesión de Hermes y enviados al modelo.

from lasecre.datos import lleva_codigo_de_verificacion  # noqa: E402


@pytest.mark.parametrize("texto", [
    "el código de OpenAI para vincular tu correo es 482913. Si no lo has pedido, ignóralo.",
    "El código de verificación de OpenRouter es 771204.",
    "Your verification code: 4829",
    "Tu PIN de acceso es A7K29Q",
    "Código 2FA de GitHub:\n 553 019",
])
def test_reconoce_un_aviso_con_codigo(texto):
    assert lleva_codigo_de_verificacion(texto)


@pytest.mark.parametrize("texto", [
    "**Domingo en Barcelona:** sol y 16 °C.\n• **10:00–12:00** · Estudio\n• 19:00 · Hackathon",
    "Entrega de SBC el 2026-11-30: súbela",
    "He revisado el código del repo: 3 tests fallan",
    "",
])
def test_no_confunde_un_aviso_normal(texto):
    assert not lleva_codigo_de_verificacion(texto)
