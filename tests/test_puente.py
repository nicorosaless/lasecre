"""El puente `usar_herramienta` del transporte diferido (lasecre/puente.py)."""
from __future__ import annotations

from lasecre import puente as pu


def test_desenvuelve_nombre_corto_o_largo_y_argumentos_como_texto():
    assert pu.desenvolver({"nombre": "todoist_crear", "argumentos": {"contenido": "x"}}) == \
        ("todoist_crear", {"contenido": "x"}, None)
    assert pu.desenvolver({"nombre": "mcp__secretaria__todoist_crear", "argumentos": '{"a": 1}'}) == \
        ("todoist_crear", {"a": 1}, None)
    assert pu.desenvolver({"name": "x", "arguments": None}) == ("x", {}, None)


def test_lo_que_no_se_puede_desenvolver_es_un_error():
    assert pu.desenvolver({"argumentos": {}})[2]
    assert pu.desenvolver({"nombre": "x", "argumentos": "{roto"})[2]
    assert pu.desenvolver({"nombre": "x", "argumentos": [1]})[2]
    assert pu.desenvolver({"nombre": "usar_herramienta"})[2]
    assert pu.desenvolver("no es un dict")[2]


def test_las_guardas_ven_la_tool_de_dentro():
    assert pu.real("mcp__secretaria__usar_herramienta", {"nombre": "todoist_borrar", "argumentos": {"id": 1}}) == \
        ("mcp__secretaria__todoist_borrar", {"id": 1})
    assert pu.real("usar_herramienta", {"nombre": "todoist_borrar"}) == ("mcp__secretaria__todoist_borrar", {})
    # Fuera del puente, o si no se desenvuelve, tal cual.
    assert pu.real("mcp__secretaria__correo_buscar", {"consulta": "x"}) == ("mcp__secretaria__correo_buscar",
                                                                           {"consulta": "x"})
    roto = {"argumentos": {}}
    assert pu.real(pu.PUENTE_MCP, roto) == (pu.PUENTE_MCP, roto)


def test_argumentos_es_un_objeto_abierto():
    """Hermes normaliza el esquema MCP y le pone `properties: {}` a un objeto sin ellas; la
    gramática de llama-server lo lee entonces como cerrado y Qwen4 solo podía mandar `{}`
    (F2, miércoles 16 de diciembre de 2026: `todoist_crear` por el puente, 0 de 9). Con
    `additionalProperties: true` pasan los argumentos (probado contra llama-server b13171)."""
    argumentos = pu.DEF_PUENTE["inputSchema"]["properties"]["argumentos"]
    assert argumentos["type"] == "object" and argumentos["additionalProperties"] is True
