"""La secre busca en internet con la búsqueda nativa que trae el proxy."""

from __future__ import annotations

import json
import urllib.error

from lasecre import busqueda_web as bw

# Forma real de una respuesta de CLIProxyAPI con web_search (recortada).
RESPUESTA_JSON = {
    "output": [
        {"type": "web_search_call", "status": "completed",
         "action": {"type": "search", "query": "AINA Hack"}},
        {"type": "message", "content": [{
            "type": "output_text", "annotations": [],
            "text": json.dumps({"results": [
                {"title": "AinaHack 2026 - Eurecat",
                 "url": "https://eurecat.org/es/calendario/ainahack-2026/?utm_source=openai",
                 "description": "11 y 12 de diciembre en Barcelona."},
                {"title": "Formulario", "url": "https://eurecat.tfaforms.net/5203120",
                 "description": "Inscripción hasta el 1 de diciembre."},
                {"title": "sin url", "url": "no-es-url", "description": "x"},
            ]}),
        }]},
    ],
}

RESPUESTA_PROSA = {
    "output": [{"type": "message", "content": [{
        "type": "output_text",
        "text": "AINA Hack es el 11 y 12 de diciembre. (eurecat.org)",
        "annotations": [
            {"type": "url_citation", "start_index": 37, "end_index": 50,
             "title": "AinaHack 2026 - Eurecat",
             "url": "https://eurecat.org/es/calendario/ainahack-2026/?utm_source=openai"},
            {"type": "url_citation", "start_index": 37, "end_index": 50,
             "title": "repetida",
             "url": "https://eurecat.org/es/calendario/ainahack-2026/?utm_source=openai"},
        ],
    }]}],
}


def test_la_peticion_activa_la_busqueda_nativa():
    cuerpo = bw.peticion("AINA Hack", 3)
    assert cuerpo["tools"] == [{"type": "web_search"}]
    assert "AINA Hack" in cuerpo["input"][0]["content"]
    assert "3 resultados" in cuerpo["input"][0]["content"]


def test_lee_el_json_y_descarta_lo_que_no_es_url():
    filas = bw.resultados(RESPUESTA_JSON, 5)
    assert [f["url"] for f in filas] == [
        "https://eurecat.org/es/calendario/ainahack-2026/",
        "https://eurecat.tfaforms.net/5203120",
    ]
    assert filas[1]["description"] == "Inscripción hasta el 1 de diciembre."
    assert [f["position"] for f in filas] == [1, 2]


def test_respeta_el_limite():
    assert len(bw.resultados(RESPUESTA_JSON, 1)) == 1


def test_si_el_modelo_contesta_en_prosa_usa_las_citas():
    filas = bw.resultados(RESPUESTA_PROSA, 5)
    assert len(filas) == 1
    assert filas[0]["url"] == "https://eurecat.org/es/calendario/ainahack-2026/"
    assert "11 y 12 de diciembre" in filas[0]["description"]


def test_buscar_llama_al_proxy_y_devuelve_el_contrato_de_hermes():
    llamadas = []

    def post(url, cabeceras, cuerpo, tiempo):
        llamadas.append((url, cabeceras, cuerpo))
        return RESPUESTA_JSON

    r = bw.buscar("AINA Hack", 5, base="http://127.0.0.1:8317/v1/", clave="k", post=post)
    assert r["success"] is True
    assert len(r["data"]["web"]) == 2
    url, cabeceras, _ = llamadas[0]
    assert url == "http://127.0.0.1:8317/v1/responses"
    assert cabeceras["Authorization"] == "Bearer k"


def test_sin_clave_falla_claro():
    r = bw.buscar("x", 5, base="http://p/v1", clave="", post=lambda *a: {})
    assert r["success"] is False and "CLIPROXY_API_KEY" in r["error"]


def test_un_error_de_red_no_revienta():
    def post(*_):
        raise urllib.error.URLError("conexión rechazada")

    r = bw.buscar("x", 5, base="http://p/v1", clave="k", post=post)
    assert r["success"] is False and "conexión rechazada" in r["error"]


def test_un_error_de_la_api_no_se_disfraza_de_cero_resultados():
    r = bw.buscar("x", 5, base="http://p/v1", clave="k",
                  post=lambda *a: {"error": {"message": "usage limit"}})
    assert r == {"success": False, "error": "La búsqueda falló: usage limit"}


def test_extraer_deja_el_html_en_texto():
    html = ("<html><head><title>AinaHack</title><style>.x{}</style></head>"
            "<body><script>no()</script><h1>Inscripciones</h1><p>Hasta el "
            "1 de diciembre &amp; gratis</p></body></html>")
    r = bw.extraer(["https://e.org"], get=lambda u, t: ("text/html", html))
    fila = r[0]
    assert fila["title"] == "AinaHack"
    assert fila["content"] == "Inscripciones\nHasta el 1 de diciembre & gratis"
    assert "no()" not in fila["content"]


def test_extraer_sigue_si_una_url_falla():
    def get(url, tiempo):
        if "mala" in url:
            raise OSError("404")
        return "text/plain", "hola"

    r = bw.extraer(["https://mala", "https://buena"], get=get)
    assert r[0]["error"] == "404"
    assert r[1]["content"] == "hola"
