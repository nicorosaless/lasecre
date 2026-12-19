"""La herramienta que se ejecuta es la que pidió el modelo (lasecre/nombre_exacto.py)."""
from __future__ import annotations

import json
from types import SimpleNamespace as NS

from lasecre.nombre_exacto import Pedidos, mensaje, nombre_pedido

BORRAR = "mcp__secretaria__todoist_borrar"
CREAR = "mcp__secretaria__todoist_crear"


def llamada(id_, nombre, args=None, como_dict=False):
    texto = json.dumps(args or {})
    if como_dict:
        return {"id": id_, "type": "function", "function": {"name": nombre, "arguments": texto}}
    return NS(id=id_, function=NS(name=nombre, arguments=texto))


def test_el_borrado_reparado_como_crear_se_bloquea_sin_proponer_crear():
    p = Pedidos()
    p.apuntar("s1", [llamada("call_1", BORRAR, {"tarea_id": "t0pan"})])
    motivo = p.revisar("s1", "call_1", CREAR)
    assert motivo and BORRAR in motivo and "tool_call" in motivo and "tool_search" in motivo
    assert "buscar_herramienta" in motivo and CREAR not in motivo


def test_el_nombre_exacto_pasa():
    p = Pedidos()
    p.apuntar("s1", [llamada("call_1", CREAR)])
    assert p.revisar("s1", "call_1", CREAR) is None


def test_una_diferencia_de_escritura_tambien_se_bloquea_pero_da_el_nombre():
    p = Pedidos()
    p.apuntar("s1", [llamada("c", "Read-File")])
    motivo = p.revisar("s1", "c", "read_file")
    assert motivo and "«read_file»" in motivo


def test_por_el_puente_cuenta_la_herramienta_de_dentro():
    p = Pedidos()
    p.apuntar("s1", [llamada("c", "tool_call", {"name": BORRAR, "arguments": {"tarea_id": "x"}})])
    assert p.revisar("s1", "c", "tool_call") is None
    assert p.revisar("s1", "c", BORRAR) is None
    assert p.revisar("s1", "c", CREAR) is not None


def test_por_el_puente_de_f6a_cuenta_la_de_dentro_y_su_nombre_corto():
    """`usar_herramienta` (transporte «bajo demanda», F2) es un puente como `tool_call`:
    acepta el nombre corto que da `buscar_herramienta` y nada parecido."""
    p = Pedidos()
    p.apuntar("s1", [llamada("c", "usar_herramienta", {"nombre": "todoist_borrar", "argumentos": {}}),
                     llamada("d", "usar_herramienta", {"nombre": BORRAR})])
    for cid in ("c", "d"):
        assert p.revisar("s1", cid, "usar_herramienta") is None
        assert p.revisar("s1", cid, BORRAR) is None
        assert p.revisar("s1", cid, CREAR) is not None
    assert p.revisar("s1", "c", "mcp__secretaria__xtodoist_borrar") is not None


def test_el_puente_reparado_no_cuela():
    """Si el modelo escribió mal `tool_call`, el nombre pedido es el mal escrito."""
    p = Pedidos()
    p.apuntar("s1", [llamada("c", "tool_cal", {"name": BORRAR})])
    assert p.revisar("s1", "c", "tool_call") is not None


def test_sin_apunte_no_bloquea():
    assert Pedidos().revisar("s1", "call_9", CREAR) is None


def test_las_sesiones_no_se_mezclan():
    p = Pedidos()
    p.apuntar("s1", [llamada("call_1", BORRAR)])
    p.apuntar("s2", [llamada("call_1", CREAR)])
    assert p.revisar("s2", "call_1", CREAR) is None
    assert p.revisar("s1", "call_1", CREAR) is not None


def test_ids_compuestos_y_repetidos_como_hermes():
    p = Pedidos()
    p.apuntar("s", [llamada("call_x|fc_1", BORRAR, como_dict=True),
                    llamada("call_x|fc_2", "terminal", como_dict=True),
                    llamada("call_x", CREAR, como_dict=True)])
    assert p.revisar("s", "call_x|fc_1", CREAR) is not None
    assert p.revisar("s", "call_x_d2|fc_2", "terminal") is None
    assert p.revisar("s", "call_x_d3", CREAR) is None


def test_el_tope_olvida_los_viejos():
    p = Pedidos(tope=2)
    for i in range(3):
        p.apuntar("s", [llamada(f"c{i}", BORRAR)])
    assert p.revisar("s", "c0", CREAR) is None
    assert p.revisar("s", "c2", CREAR) is not None


def test_argumentos_ilegibles_no_rompen():
    assert nombre_pedido(NS(id="c", function=NS(name="tool_call", arguments="{no"))) == "tool_call"
    assert nombre_pedido(NS(id="c", function=None)) is None
    assert "No se ha ejecutado nada" in mensaje("a", "b")
