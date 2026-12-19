"""Un subagente de la secre solo lee (fase 9)."""
from __future__ import annotations

import pytest

from lasecre import mcp_server
from lasecre.guarda_subagentes import LECTURAS, GuardaSubagentes, motivo


@pytest.mark.parametrize("nombre", [
    "terminal", "process", "execute_code", "write_file", "patch",
    "mcp__cua__click", "mcp__cua__type_text", "mcp__cua__get_window_state",
    "mcp__secretaria__lanzar_hilo", "mcp__secretaria__calendario_borrar",
    "mcp__secretaria__calendario_crear", "mcp__secretaria__todoist_crear",
    "mcp__secretaria__memoria_guardar", "mcp__secretaria__casos_guardar",
    "mcp__secretaria__solicitar_aprobacion", "mcp__secretaria__pedir_dato",
    "mcp__secretaria__navegar_raco", "mcp__secretaria__leer_raco",
    "mcp__secretaria__descargar_fichero", "mcp__secretaria__capturar_raco",
    "mcp__secretaria__escritorio_tomar", "mcp__secretaria__pulsar_seguro",
    "mcp__t3__t3_thread_send", "mcp__t3__t3_thread_interrupt", "mcp__t3__t3_pending_request",
    "mcp__t3__t3_queue", "mcp__t3__schedule_task",
    "mcp__whatsapp__list_messages", "image_generate", "skill_view", "una_herramienta_nueva",
])
def test_en_un_hijo_lo_que_no_es_lectura_se_bloquea(nombre):
    guarda = GuardaSubagentes(en_subagente=lambda: True)
    veredicto = guarda.revisar(tool_name=nombre, args={})
    assert veredicto["action"] == "block"
    assert "solo leen" in veredicto["message"]


@pytest.mark.parametrize("nombre", sorted(LECTURAS))
def test_en_un_hijo_las_lecturas_pasan(nombre):
    assert GuardaSubagentes(en_subagente=lambda: True).revisar(tool_name=nombre, args={}) is None


def test_fuera_de_un_hijo_no_hace_nada():
    guarda = GuardaSubagentes(en_subagente=lambda: False)
    assert guarda.revisar(tool_name="terminal", args={"command": "ls"}, session_id="padre") is None
    assert guarda.revisar(tool_name="mcp__cua__click", args={}) is None


def test_sin_la_variable_de_hermes_reconoce_al_hijo_por_su_sesion():
    def sin_variable():
        raise ImportError("agent.delegation_context")

    guarda = GuardaSubagentes(en_subagente=sin_variable)
    guarda.al_empezar_hijo(parent_session_id="padre", child_session_id="hijo-1")
    assert guarda.revisar(tool_name="terminal", args={}, session_id="hijo-1")["action"] == "block"
    assert guarda.revisar(tool_name="terminal", args={}, session_id="padre") is None
    guarda.al_acabar_hijo(child_session_id="hijo-1")
    assert guarda.revisar(tool_name="terminal", args={}, session_id="hijo-1") is None


def test_la_lista_de_lecturas_nombra_herramientas_que_existen_y_no_escriben():
    del_servidor = {t["name"] for t in mcp_server.TOOLS}
    for nombre in LECTURAS:
        if nombre.startswith("mcp__secretaria__"):
            assert nombre.removeprefix("mcp__secretaria__") in del_servidor, nombre
    escrituras = ("crear", "modificar", "borrar", "cerrar", "actualizar", "guardar", "olvidar",
                  "resultado", "lanzar", "navegar", "descargar", "capturar", "tomar", "soltar",
                  "pedir", "solicitar", "registrar", "planificar", "mover", "empezar", "send")
    for nombre in LECTURAS:
        assert not any(e in nombre for e in escrituras), nombre


def test_el_mensaje_dice_que_lo_decide_la_secre():
    assert "lo decide la secre" in motivo("terminal")
    assert motivo("mcp__secretaria__correo_leer") is None


def test_en_un_hijo_pasan_las_lecturas_que_declaran_los_modulos():
    """`Modulo.solo_lectura` (p. ej. las consultas de T3 y de la UPC)."""
    from lasecre import modulo

    nombres = modulo.union("solo_lectura")
    assert nombres
    for nombre in nombres:
        assert motivo(f"mcp__secretaria__{nombre}") is None, nombre
