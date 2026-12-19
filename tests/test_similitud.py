"""Similitud de textos sin dependencias (plan-secre-una, 2.3 y 5.2)."""

from __future__ import annotations

import pytest

from lasecre import similitud
from lasecre.similitud import BM25, jaccard, normalizar, parecido, trigramas


# --- normalizar ---------------------------------------------------------------------


def test_normalizar_quita_mayusculas_y_acentos():
    assert normalizar("Ñandú ÁRBOL Pingüino") == "nandu arbol pinguino"


@pytest.mark.parametrize("ruido", [
    "Run #4127",                        # número de ejecución
    "commit 3f9a2c1",                   # hash corto
    "sha 9b1e0c4d7a2f6e8b",             # hash largo
    "el 2026-11-18",                    # fecha ISO
    "el 18/11/2026",                    # fecha con barras
    "a las 18:47",                      # hora
    "a las 18:47:33",                   # hora con segundos
])
def test_normalizar_quita_numeros_hashes_fechas_y_horas(ruido):
    assert normalizar(f"falla CI {ruido}") in {"falla ci run", "falla ci commit", "falla ci sha",
                                                "falla ci el", "falla ci a las"}


def test_normalizar_junta_espacios_y_signos():
    assert normalizar("  falla  «CI / test»\n\nen main.  ") == "falla ci test en main"


def test_normalizar_deja_las_palabras_sin_cifras():
    assert normalizar("deadline de la práctica") == "deadline de la practica"


def test_normalizar_vacio():
    assert normalizar("") == "" and normalizar(None) == ""


# --- trigramas y Jaccard --------------------------------------------------------------


def test_trigramas_de_caracteres_con_bordes():
    # Un espacio a cada lado: los bordes de palabra cuentan.
    assert trigramas("ab") == {" ab", "ab "}
    assert trigramas("a") == {" a "}
    assert "fal" in trigramas("falla") and "lla" in trigramas("falla")


def test_trigramas_de_un_texto_vacio_es_vacio():
    assert trigramas("") == set()


def test_jaccard():
    assert jaccard({"a", "b"}, {"a", "b"}) == 1.0
    assert jaccard({"a", "b"}, {"c"}) == 0.0
    assert jaccard({"a", "b", "c"}, {"a", "b", "d"}) == pytest.approx(2 / 4)
    assert jaccard(set(), set()) == 0.0


def test_el_mismo_fallo_con_otra_ejecucion_es_casi_igual():
    a = "proyecto-demo: falla «CI / test» en main · run #4127 · commit 3f9a2c1 · 18:02"
    b = "proyecto-demo: falla «CI / test» en main · run #4131 · commit 77be01d · 18:47"
    assert parecido(a, b) == 1.0


def test_dos_avisos_distintos_no_se_parecen():
    a = "proyecto-demo: falla «CI / test» en main"
    b = "queda un 15 % de la suscripción de codex"
    assert parecido(a, b) < 0.3


def test_un_cambio_pequeno_de_redaccion_sigue_por_encima_del_umbral():
    a = "proyecto-demo: falla el workflow «CI / test» en main"
    b = "proyecto-demo: falla el workflow «CI / test» en la rama main"
    assert parecido(a, b) >= similitud.UMBRAL


# --- BM25 ---------------------------------------------------------------------------


DOCUMENTOS = [
    "el hilo de t3 se quedó sin cuota de codex y hubo que cambiar de cuenta",
    "la entrega del racó falló porque la sesión de la upc había caducado",
    "github actions falla en main por un test de la api",
    "cuota agotada en claude: se delegó el trabajo a codex",
]


def test_bm25_ordena_por_relevancia():
    motor = BM25(DOCUMENTOS)
    mejores = motor.buscar("sesión caducada en el racó", n=2)
    assert mejores[0][0] == 1
    assert mejores[0][1] > 0


def test_bm25_premia_terminos_raros_sobre_comunes():
    motor = BM25(DOCUMENTOS)
    puntos = motor.puntuar("cuota codex")
    assert puntos[0] > puntos[2] and puntos[3] > puntos[2]


def test_bm25_una_consulta_sin_coincidencias_puntua_cero():
    motor = BM25(DOCUMENTOS)
    assert motor.puntuar("paella valenciana") == [0.0] * len(DOCUMENTOS)
    assert motor.buscar("paella valenciana") == []


def test_bm25_sin_documentos():
    assert BM25([]).buscar("lo que sea") == []


def test_bm25_ignora_acentos_y_mayusculas():
    motor = BM25(DOCUMENTOS)
    assert motor.buscar("RACO SESION")[0][0] == 1


def test_bm25_con_otro_analizador():
    # Un analizador propio (raíces, sinónimos) sustituye a `palabras` en los
    # documentos y en la consulta.
    motor = BM25(DOCUMENTOS, analizar=lambda t: [p[:4] for p in normalizar(t).split()])
    assert motor.buscar("cuotas agotadas", n=1)[0][0] == 3


def test_bm25_repetir_un_termino_en_la_consulta_no_suma():
    motor = BM25(DOCUMENTOS)
    assert motor.puntuar("codex codex codex") == motor.puntuar("codex")


def test_bm25_techo_acota_la_puntuacion():
    motor = BM25(DOCUMENTOS)
    for consulta in ("cuota codex", "sesión caducada en el racó", "test api", "paella"):
        techo = motor.techo(consulta)
        assert techo > 0 and all(0 <= p <= techo for p in motor.puntuar(consulta))
    # Un término que no sale en ningún documento sube el techo: es lo que no encaja.
    assert motor.techo("cuota codex paella") > motor.techo("cuota codex")
    assert BM25([]).techo("") == 0


# --- tokenizar_busqueda ---------------------------------------------------------------


def test_normalizar_sigue_quitando_cifras_para_no_guardar_codigos():
    """La deduplicación de avisos guarda el texto normalizado: nunca una cifra."""
    assert normalizar("Error 429 en P3 v2, puerto 8317, código 123456") == "error en puerto codigo"


def test_tokenizar_busqueda_conserva_cifras_y_codigos_tecnicos():
    assert similitud.tokenizar_busqueda("Error 429 en la P3 (v2), puerto 8317 y 503 en Racó") == [
        "error", "429", "p3", "v2", "puerto", "8317", "503", "raco"]


def test_tokenizar_busqueda_quita_fechas_horas_y_hashes():
    assert similitud.tokenizar_busqueda("CI rota el 2026-11-30 a las 18:47, commit 3f9a2c1") == [
        "ci", "rota", "commit"]


def test_tokenizar_busqueda_vacio_y_solo_palabras_vacias():
    assert similitud.tokenizar_busqueda("") == similitud.tokenizar_busqueda(None) == []
    assert similitud.tokenizar_busqueda("de la que y") == []


def test_tokenizar_busqueda_con_otras_palabras_vacias():
    assert similitud.tokenizar_busqueda("no va el P3", vacias=()) == ["no", "va", "el", "p3"]


def test_raiz_ligera_de_las_palabras():
    assert similitud.raiz("prácticas") == similitud.raiz("practica") == "practic"
    assert similitud.raiz("raco") == "raco"
