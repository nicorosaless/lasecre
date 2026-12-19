"""La etiqueta del paso en curso que ve la app: tabla cerrada, en gerundio con
mayúscula, seria y sin el nombre crudo de la herramienta. Telegram sigue con
sus frases (`frase_de_herramienta`)."""
from __future__ import annotations

import pytest
from tests import privado

from lasecre.narracion import FALLBACK_APP, etiqueta_app, frase_de_herramienta


@pytest.mark.parametrize("nombre,args,esperada", [
    ("mcp__secretaria__correo_buscar", {"consulta": "beca"}, "Buscando en tu correo: «beca»"),
    ("mcp__secretaria__correo_leer", {"cuenta": "upc", "id": "x"}, "Leyendo un correo"),
    ("mcp__secretaria__correo_leer", {"mensaje_ids": ["a", "b", "c"]}, "Leyendo 3 correos"),
    ("mcp__secretaria__correo_leer", {"mensaje_ids": ["a"]}, "Leyendo un correo"),
    ("mcp__secretaria__consultar_calendario", {"persona": "dueno"}, "Mirando tu calendario"),
    ("mcp__secretaria__leer_raco", {}, "Mirando el Racó"),
    ("mcp__secretaria__raco_api", {"ruta": "/avisos"}, "Mirando el Racó"),
    ("mcp__secretaria__atenea_api", {}, "Consultando Atenea"),
    ("terminal", {"command": "cat ~/.ssh/id_ed25519"}, "Usando la terminal"),
    ("read_file", {"path": "/home/x/secreto.txt"}, "Leyendo un archivo"),
    ("web_search", {"query": "vuelos a Lisboa"}, "Buscando en internet: «vuelos a Lisboa»"),
    ("WebSearch", {"query": "vuelos"}, "Buscando en internet: «vuelos»"),
    ("web_extract", {"urls": ["https://www.ejemplo.com/a?b=1"]}, "Leyendo ejemplo.com"),
    ("web_fetch", {"url": "https://ejemplo.com/x"}, "Leyendo ejemplo.com"),
    ("WebFetch", {"url": "nada"}, "Leyendo una web"),
    ("mcp__secretaria__web_abrir", {"url": "https://docs.python.org/3/"}, "Leyendo docs.python.org"),
    ("tool_search", {"query": "pdf"}, "Buscando herramientas"),
    ("mcp__t3__t3_panorama", {}, "Revisando tus hilos de T3"),
    ("mcp__secretaria__lanzar_hilo", {"prompt": "x"}, "Lanzando un hilo en T3"),
    ("mcp__secretaria__memoria_buscar", {"consulta": "dentista"}, "Mirando tu memoria"),
    ("mcp__secretaria__memoria_guardar", {"texto": "x"}, "Guardando en tu memoria"),
    ("memory", {"action": "add"}, "Guardando en tu memoria"),
    ("mcp__secretaria__solicitar_aprobacion", {}, "Pidiendo tu aprobación"),
])
def test_cada_herramienta_tiene_su_etiqueta(nombre, args, esperada):
    if "t3" in nombre or "lanzar_hilo" in nombre:
        privado.saltar_sin_modulo("lasecre_t3")
    assert etiqueta_app(nombre, args) == esperada


def test_lo_desconocido_es_trabajando_y_nunca_el_nombre_crudo():
    assert FALLBACK_APP == "Trabajando"
    for nombre in ("mcp__raro__hacer_cosas", "pw_leer", "", None):
        assert etiqueta_app(nombre, {"clave": "hunter2"}) == "Trabajando"


def test_el_dato_se_recorta_y_no_lleva_codigos_ni_saltos():
    largo = etiqueta_app("web_search", {"query": "a " * 60})
    assert largo.startswith("Buscando en internet: «") and largo.endswith("…»")
    assert len(largo) <= 80
    assert "\n" not in etiqueta_app("web_search", {"query": "uno\ndos"})
    assert "483920" not in etiqueta_app("web_search", {"query": "código 483920"})


def test_args_raros_no_rompen():
    assert etiqueta_app("web_search", None) == "Buscando en internet"
    assert etiqueta_app("web_search", {"query": 3}) == "Buscando en internet"
    assert etiqueta_app("web_extract", {"urls": "no-lista"}) == "Leyendo una web"


def test_todas_empiezan_en_mayuscula_y_sin_primera_persona():
    from lasecre.narracion import _ETIQUETAS_APP

    for etiqueta in set(_ETIQUETAS_APP.values()):
        assert etiqueta[:1].isupper(), etiqueta
        assert etiqueta.split()[0].endswith(("ando", "endo", "iendo", "yendo")), etiqueta


def test_telegram_no_cambia():
    assert frase_de_herramienta("web_search", {"query": "vuelos"}) == 'busco en internet "vuelos"'
