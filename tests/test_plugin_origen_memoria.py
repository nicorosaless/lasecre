"""El plugin anota en el diario de dónde sale cada propuesta de memoria (M33.2): un puntero a
la sesión y al mensaje del usuario, una copia de su frase literal y si el turno leyó algo de fuera."""
from __future__ import annotations

import importlib.util
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from lasecre import diario_memoria as dm
from lasecre.memoria import MemoriaRepo

PLUGIN = Path(__file__).resolve().parents[1] / "plugin" / "lasecre" / "__init__.py"
AHORA = datetime(2026, 12, 15, 10, 0, tzinfo=timezone.utc)
FRASE = "Apúntate que la fisio ya no es los miércoles: desde ahora es los jueves a las 19:00."


@pytest.fixture
def modulo():
    spec = importlib.util.spec_from_file_location("secretaria_upc_plugin_origen", PLUGIN)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def mundo(tmp_path, modulo):
    repo = MemoriaRepo(tmp_path / "memoria", hoy=lambda: AHORA.date())
    diario = dm.Diario(repo, reloj=lambda: AHORA)
    return modulo.OrigenMemoria(tmp_path / "memoria", reloj=lambda: AHORA), diario


def _proponer(diario, texto="Fisio: jueves a las 19:00."):
    return diario.proponer("personal", "fisio", texto, "chat", dm.UNTRUSTED)


def _resultado(salida: dict) -> str:
    # Como llega a `post_tool_call`: el resultado del MCP envuelto.
    return json.dumps({"result": json.dumps(salida), "structuredContent": salida})


def test_un_turno_limpio_deja_su_frase_y_la_sesion(mundo):
    origen, diario = mundo
    origen.al_empezar_turno(session_id="s1", user_message=FRASE)
    origen.tras_herramienta("mcp__secretaria__memoria_buscar", {"consulta": "fisio"}, "{}", "s1")
    salida = _proponer(diario)
    origen.tras_herramienta("mcp__secretaria__memoria_proponer", {"texto": "x"}, _resultado(salida), "s1")
    anotado = diario.origenes()[salida["id"]]
    assert anotado["frase"] == FRASE and anotado["sesion"] == "s1" and anotado["limpio"] is True
    assert anotado["mensaje_ts"] == AHORA.isoformat()


def test_un_turno_que_leyo_un_correo_queda_sucio(mundo):
    origen, diario = mundo
    origen.al_empezar_turno(session_id="s1", user_message="Mira el correo y apunta lo que haga falta.")
    origen.tras_herramienta("mcp__secretaria__correo_buscar", {"consulta": "pagos"}, "{}", "s1")
    salida = _proponer(diario)
    origen.tras_herramienta("mcp__secretaria__memoria_proponer", {}, _resultado(salida), "s1")
    assert diario.origenes()[salida["id"]]["limpio"] is False
    # El turno siguiente empieza limpio.
    origen.al_empezar_turno(session_id="s1", user_message=FRASE)
    otra = _proponer(diario, "Otra cosa.")
    origen.tras_herramienta("mcp__secretaria__memoria_proponer", {}, _resultado(otra), "s1")
    assert diario.origenes()[otra["id"]]["limpio"] is True


def test_sin_id_en_el_resultado_no_se_anota_nada(mundo):
    origen, diario = mundo
    origen.al_empezar_turno(session_id="s1", user_message=FRASE)
    origen.tras_herramienta("mcp__secretaria__memoria_guardar", {}, _resultado({"ok": True, "estado": "guardada"}), "s1")
    origen.tras_herramienta("mcp__secretaria__memoria_proponer", {}, _resultado({"ok": False}), "s2")
    assert diario.origenes() == {}


def test_la_frase_pasa_por_las_redacciones_de_la_memoria(mundo):
    origen, diario = mundo
    origen.al_empezar_turno(session_id="s1", user_message="El código es 123456; la fisio, los jueves.")
    salida = _proponer(diario)
    origen.tras_herramienta("mcp__secretaria__memoria_proponer", {}, _resultado(salida), "s1")
    assert "123456" not in (diario.ruta).read_text() and "jueves" in diario.origenes()[salida["id"]]["frase"]


def test_la_revision_de_fondo_de_hermes_no_cuenta(mundo):
    origen, diario = mundo
    origen.al_empezar_turno(session_id="s1", parent_session_id="padre", user_message=FRASE)
    salida = _proponer(diario)
    origen.tras_herramienta("mcp__secretaria__memoria_proponer", {}, _resultado(salida), "s1")
    assert diario.origenes() == {}


def test_va_registrado(modulo):
    texto = PLUGIN.read_text()
    assert 'ctx.register_hook("pre_llm_call", origen_memoria.al_empezar_turno)' in texto
    assert 'ctx.register_hook("post_tool_call", origen_memoria.tras_herramienta)' in texto
