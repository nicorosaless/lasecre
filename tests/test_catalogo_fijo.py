"""El catálogo del MCP es API compartida: la secre y los agentes de la caja
llaman a estas herramientas por su nombre (plan de reducción, §1.3 y §6).

`tools/list`, entero y con el perfil `global` de los agentes, se compara con
`fixtures/catalogo-mcp.json`. Un cambio de nombre, de descripción o de esquema
obliga a regenerarlo a propósito y a que se vea en el diff:

    ACTUALIZAR_CATALOGO=1 .venv/bin/python -m pytest tests/test_catalogo_fijo.py
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest
from tests import privado

from lasecre.mcp_server import PERFILES_TOOLS, Servidor
from lasecre.rutas import Rutas
from lasecre.servicio import Servicio

FIJO = Path(__file__).resolve().parent / "fixtures" / "catalogo-mcp.json"


def _listar(tmp_path, reloj, permitidas=None) -> list[dict]:
    rutas = Rutas(raiz_estado=tmp_path / "estado")
    with Servicio(rutas, reloj=reloj.ahora, propietario=7) as servicio:
        servidor = Servidor(servicio, sys.stdin, sys.stdout, permitidas)
        respuesta = servidor.atender(json.dumps(
            {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}))
    return respuesta["result"]["tools"]


@privado.modulo("lasecre_t3")
def test_tools_list_coincide_con_el_catalogo_versionado(tmp_path, reloj):
    actual = {
        "todas": _listar(tmp_path, reloj),
        "global": sorted(t["name"] for t in _listar(tmp_path, reloj, PERFILES_TOOLS["global"])),
    }
    if os.environ.get("ACTUALIZAR_CATALOGO"):
        FIJO.write_text(json.dumps(actual, ensure_ascii=False, indent=1) + "\n")
        pytest.skip(f"catálogo regenerado en {FIJO}")
    esperado = json.loads(FIJO.read_text())
    nombres = [t["name"] for t in actual["todas"]]
    assert nombres == [t["name"] for t in esperado["todas"]], \
        "cambió la lista de herramientas: regenera el fichero si es a propósito"
    assert actual["global"] == esperado["global"], "cambió lo que ven los agentes de la caja"
    for tool, fija in zip(actual["todas"], esperado["todas"]):
        assert tool == fija, f"cambió {tool['name']}: regenera el fichero si es a propósito"
