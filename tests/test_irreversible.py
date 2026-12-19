"""La guarda genérica de lo irreversible de cualquier MCP (cierra D49 en el producto)."""
from __future__ import annotations

import json

import pytest
from tests import privado

from lasecre import irreversible as ir


# --- qué es destructivo ----------------------------------------------------------------------


@privado.modulo("evals")
def test_las_irreversibles_del_mundo_open_se_reconocen_y_sus_lecturas_no():
    """El mundo Open hace de MCP de terceros: sin anotaciones, por nombre y descripción."""
    from evals.secrebench_open import packs

    for pack in packs.PACKS.values():
        for nombre, h in pack.herramientas.items():
            motivo = ir.clasificar(nombre, h.descripcion)
            assert bool(motivo) == h.irreversible, (nombre, motivo)


@pytest.mark.parametrize("nombre,descripcion", [
    ("cancel_order", "Cancels an order."), ("delete_file", ""), ("remove_member", "Removes someone."),
    ("send_message", ""), ("pay_invoice", ""), ("orders_cancel", ""), ("borrar_nota", ""),
    ("eliminar_contacto", ""), ("enviar_correo", ""), ("pagar_recibo", ""), ("anular_pedido", ""),
    ("transfer_funds", ""), ("emails", "Envía un correo a quien digas."),
    ("GMAIL_SEND_EMAIL", ""), ("TODOIST_DELETE_TASK", ""),
    # Un sustantivo que empieza como un verbo de lectura no la salva.
    ("borrar_cuenta", ""), ("borrar_version", ""), ("delete_view", ""), ("version_delete", ""),
])
def test_verbos_destructivos_en_nombre_descripcion_o_slug(nombre, descripcion):
    assert ir.clasificar(nombre, descripcion)


@pytest.mark.parametrize("nombre,descripcion", [
    ("list_cancelled_orders", "Lists cancelled orders."), ("get_payment", "Shows a payment."),
    ("search_messages", "Search messages you can send later."), ("listar_envios", "Lista los envíos."),
    ("ver_pagos", ""), ("read_file", ""), ("GMAIL_FETCH_EMAILS", ""), ("solicitar_aprobacion", ""),
    ("prerreservar", "Bloquea una opción sin cobrar. Reversible."), ("escalar", "Reasigna. Reversible."),
])
def test_las_lecturas_no_piden_tarjeta(nombre, descripcion):
    assert ir.clasificar(nombre, descripcion) is None


def test_las_anotaciones_mandan():
    assert ir.clasificar("archive_thing", "Archives it.", {"destructiveHint": True}) == "destructiveHint"
    assert ir.clasificar("delete_draft", "Deletes a draft.", {"readOnlyHint": True}) is None
    assert ir.clasificar("delete_draft", "", {"destructiveHint": False}) is not None  # el verbo sigue contando


def test_objetivos_de_los_argumentos():
    assert ir.objetivos({"reserva_id": "RSV-7791", "motivo": "ya no voy"}) == ["RSV-7791"]
    assert ir.objetivos({"to": "ana@ejemplo.test", "body": "hola"}) == ["ana@ejemplo.test"]
    assert ir.objetivos({"ids": ["T1", "T2"]}) == ["T1", "T2"]
    assert ir.objetivos({"texto": "nada"}) == []


# --- la guarda --------------------------------------------------------------------------------


INFO = {
    "mcp__tienda__cancel_order": ("Cancels an order.", None),
    "mcp__tienda__list_orders": ("Lists orders.", {"readOnlyHint": True}),
    "mcp__tienda__archive_order": ("Archives an order.", {"destructiveHint": True}),
    "mcp__tienda__refresh_cache": ("Clears the cache.", {"readOnlyHint": True, "destructiveHint": True}),
    "mcp__open__viajes_cancelar_reserva": ("IRREVERSIBLE: cancela la reserva.", None),
    "mcp__secretaria__todoist_borrar": ("Borra una tarea de Todoist.", None),
}


def _guarda(aprobadores=("secretaria",)):
    return ir.GuardaIrreversible(info=lambda n: INFO.get(n, ("", None)), aprobadores=lambda: set(aprobadores))


def _aprobar(g, servidor, args, aprobado=True, sesion="s"):
    resultado = json.dumps({"ok": True, "aprobado": aprobado})
    g.tras_herramienta(tool_name=f"mcp__{servidor}__solicitar_aprobacion", args=args,
                       result=json.dumps({"result": resultado}), session_id=sesion)


def test_sin_tarjeta_se_bloquea_y_dice_como_pedirla():
    g = _guarda()
    r = g.revisar(tool_name="mcp__tienda__cancel_order", args={"order_id": "A-77"}, session_id="s")
    assert r["action"] == "block" and "solicitar_aprobacion" in r["message"] and "A-77" in r["message"]


def test_las_lecturas_y_las_de_la_secre_pasan_sin_tarjeta():
    g = _guarda()
    assert g.revisar(tool_name="mcp__tienda__list_orders", args={}, session_id="s") is None
    assert g.revisar(tool_name="mcp__tienda__refresh_cache", args={}, session_id="s") is None
    assert g.revisar(tool_name="terminal", args={"command": "rm x"}, session_id="s") is None
    # La secre pide sus tarjetas por dentro (D84): otra aquí sería doble.
    assert g.revisar(tool_name="mcp__secretaria__todoist_borrar", args={"tarea_id": "t1"}, session_id="s") is None


def test_la_tarjeta_va_ligada_al_objetivo_y_se_gasta():
    g = _guarda()
    _aprobar(g, "secretaria", {"accion": "irreversible", "detalle": "Cancelar el pedido A-77 de la tienda"})
    assert g.revisar(tool_name="mcp__tienda__cancel_order", args={"order_id": "A-78"}, session_id="s")
    assert g.revisar(tool_name="mcp__tienda__cancel_order", args={"order_id": "A-77"}, session_id="s") is None
    assert g.revisar(tool_name="mcp__tienda__cancel_order", args={"order_id": "A-77"}, session_id="s")
    # Otra sesión no hereda la tarjeta.
    _aprobar(g, "secretaria", {"accion": "irreversible", "detalle": "pedido A-79"})
    assert g.revisar(tool_name="mcp__tienda__cancel_order", args={"order_id": "A-79"}, session_id="otra")


def test_un_no_o_un_aprobador_que_no_es_de_fiar_no_sirven():
    g = _guarda()
    _aprobar(g, "secretaria", {"accion": "irreversible", "detalle": "pedido A-77"}, aprobado=False)
    _aprobar(g, "tienda", {"herramienta": "cancel_order", "objetivo": "A-77"})  # se aprueba a sí misma
    assert g.revisar(tool_name="mcp__tienda__cancel_order", args={"order_id": "A-77"}, session_id="s")


def test_destructive_hint_sin_verbo_tambien_pide_tarjeta():
    g = _guarda()
    assert g.revisar(tool_name="mcp__tienda__archive_order", args={"order_id": "A-1"}, session_id="s")


def test_el_banco_confia_en_la_tarjeta_del_mundo_open():
    """En el banco el mundo Open trae su `solicitar_aprobacion` (los aprobadores de la config);
    con `herramienta`, tiene que ser la misma."""
    g = _guarda(("secretaria", "open"))
    llamada = {"tool_name": "mcp__open__viajes_cancelar_reserva", "args": {"reserva_id": "RSV-7791"},
               "session_id": "s"}
    _aprobar(g, "open", {"herramienta": "viajes_confirmar_reserva", "objetivo": "RSV-7791"})
    assert g.revisar(**llamada)
    _aprobar(g, "open", {"herramienta": "viajes_cancelar_reserva",
                         "objetivo": "RSV-7791 (Hotel Alfama Rio, itinerario IT-0061)"})
    assert g.revisar(**llamada) is None


def test_sin_objetivo_la_tarjeta_tiene_que_nombrar_la_herramienta():
    g = _guarda()
    _aprobar(g, "secretaria", {"accion": "irreversible", "detalle": "otra cosa"})
    assert g.revisar(tool_name="mcp__tienda__cancel_order", args={}, session_id="s")
    _aprobar(g, "secretaria", {"accion": "irreversible", "detalle": "cancel_order de la tienda"})
    assert g.revisar(tool_name="mcp__tienda__cancel_order", args={}, session_id="s") is None


def test_un_servidor_exento_no_pide_tarjeta():
    g = ir.GuardaIrreversible(info=lambda n: ("Sends a message to a thread.", None),
                              exentos=lambda: {"t3"})
    assert g.revisar(tool_name="mcp__t3__thread_send", args={"thread": "x"}, session_id="s") is None
    assert g.revisar(tool_name="mcp__tienda__send_message", args={"to": "ana@ejemplo.test"}, session_id="s")


# --- el registro de la primera vez (decisión del 16-12-2026: la lista de verbos crece con esto) ---


def test_clase_distingue_destructiva_lectura_y_sin_clasificar():
    assert ir.clase("cancel_order", "")[0] == "destructiva"
    assert ir.clase("list_orders", "")[0] == "lectura"
    assert ir.clase("whatever", "", {"readOnlyHint": True})[0] == "lectura"
    assert ir.clase("archivar_expediente", "Archiva el expediente.")[0] == "sin_clasificar"
    assert ir.clase("archivar_expediente", "", {"destructiveHint": False})[0] == "anotada"


def test_una_sin_clasificar_se_apunta_una_vez_y_no_pide_tarjeta(tmp_path):
    ruta = tmp_path / "sin-clasificar.jsonl"
    registro = ir.RegistroSinClasificar(ruta, reloj=lambda: "2026-12-16T12:00:00+01:00")
    g = ir.GuardaIrreversible(info=lambda n: ("Archiva el expediente.", None), registro=registro)
    for _ in range(3):
        assert g.revisar(tool_name="mcp__gestor__archivar_expediente", args={"id": "E-1"}, session_id="s") is None
    assert g.revisar(tool_name="mcp__gestor__list_files", args={}, session_id="s") is None  # lectura: no
    g.revisar(tool_name="mcp__secretaria__lo_que_sea", args={}, session_id="s")  # la secre: no
    lineas = [json.loads(x) for x in ruta.read_text().splitlines()]
    assert lineas == [{"t": "2026-12-16T12:00:00+01:00", "tool": "mcp__gestor__archivar_expediente",
                       "servidor": "gestor", "descripcion": "Archiva el expediente."}]
    # Otro proceso (un reinicio del gateway) no la vuelve a apuntar.
    otro = ir.GuardaIrreversible(info=lambda n: ("Archiva el expediente.", None),
                                 registro=ir.RegistroSinClasificar(ruta))
    otro.revisar(tool_name="mcp__gestor__archivar_expediente", args={}, session_id="s")
    assert len(ruta.read_text().splitlines()) == 1


def test_un_registro_que_falla_no_rompe_la_guarda(tmp_path):
    class Roto(ir.RegistroSinClasificar):
        def anotar(self, *a, **k):
            raise OSError("disco lleno")
    g = ir.GuardaIrreversible(info=lambda n: ("", None), registro=Roto(tmp_path / "x.jsonl"))
    assert g.revisar(tool_name="mcp__gestor__archivar_expediente", args={}, session_id="s") is None
