"""Esquemas compactos de las tools de Hermes del núcleo (M24): textos más cortos,
mismos parámetros."""
from __future__ import annotations

from pathlib import Path

import pytest

from lasecre import contrato_modelo as cm
from lasecre import tools_hermes as th
from lasecre.presupuesto_prompt import estimar_tokens


def _volcadas():
    """Las tools tal cual las vuelca Hermes (`scripts/secre-volcar-tools-hermes.py`)."""
    import json

    return json.loads(cm.HERMES_TOOLS_NUCLEO.read_text(encoding="utf-8"))["tools"]


def test_hay_texto_corto_para_cada_tool_de_hermes_del_nucleo():
    assert {t["function"]["name"] for t in _volcadas()} == th.NOMBRES


@pytest.mark.parametrize("nombre", sorted(th.NOMBRES))
def test_la_compacta_pide_exactamente_lo_mismo(nombre):
    original = next(t["function"] for t in _volcadas() if t["function"]["name"] == nombre)
    compacta = th.compactar_esquema(original)
    assert th.diferencias_de_contrato(original, compacta) == []
    assert compacta["name"] == nombre
    assert set(compacta["parameters"]["properties"]) == set(original["parameters"]["properties"])
    assert compacta["parameters"].get("required") == original["parameters"].get("required")
    assert len(compacta["description"]) < len(original["description"])


def test_diferencias_de_contrato_ve_un_parametro_que_falta_o_cambia():
    original = {"name": "x", "description": "larga", "parameters": {
        "type": "object", "properties": {"a": {"type": "string", "enum": ["p", "q"]}}, "required": ["a"]}}
    sin_a = {**original, "parameters": {"type": "object", "properties": {}, "required": ["a"]}}
    otro_enum = {**original, "parameters": {"type": "object", "properties": {
        "a": {"type": "string", "enum": ["p"]}}, "required": ["a"]}}
    assert th.diferencias_de_contrato(original, sin_a)
    assert th.diferencias_de_contrato(original, otro_enum)
    assert th.diferencias_de_contrato(original, {**original, "description": "corta"}) == []


def test_una_tool_que_no_es_del_nucleo_sale_igual():
    t = {"name": "terminal", "description": "muy larga " * 50, "parameters": {"type": "object"}}
    assert th.compactar_esquema(t) == t and th.compactar_esquema(t) is not t


def test_lo_que_baja_session_search_y_las_otras():
    antes = sum(estimar_tokens(cm._compacto(t)) for t in _volcadas())
    despues = sum(estimar_tokens(cm._compacto(t)) for t in th.compactar_openai(_volcadas()))
    # El martes 15 de diciembre de 2026: 3 817 → 1 017 estimados.
    assert antes > 3_500 and despues < 1_200


def test_el_contrato_usa_las_compactas():
    assert cm.tools_hermes_nucleo() == th.compactar_openai(
        [t for t in _volcadas() if t["function"]["name"] not in cm.HERMES_FUERA_DEL_NUCLEO])
    nucleo = th.NOMBRES - cm.HERMES_FUERA_DEL_NUCLEO
    assert cm.peticion_produccion()["tools"][-len(nucleo):] == cm.tools_hermes_nucleo()


def test_el_nucleo_no_lleva_la_memory_de_hermes():
    # M31: el modelo no edita la memoria del prefijo (miércoles 16 de diciembre de 2026).
    assert "memory" not in {t["function"]["name"] for t in cm.tools_hermes_nucleo()}
    plantilla = (Path(__file__).resolve().parents[1] / "config/nucleo/config.yaml.in").read_text()
    assert "memory, " not in plantilla.split("platform_toolsets:")[1].split("\n\n")[0]
