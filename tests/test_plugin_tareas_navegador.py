"""El plugin y el navegador de la secre en la app: los hooks de un turno de la app
emiten `tarea` y `paso` (`lasecre.tareas_navegador`), y el webhook `chat-app`
con `{parar}` corta el turno como `/stop` y deja la tarea `parada`."""
from __future__ import annotations

import asyncio
import types

import pytest

from test_plugin import Evento, Fuente, clarify, modulo, secretaria  # noqa: F401 — fixtures
from test_plugin_chat_app import (  # noqa: F401 — fixtures
    CHAT,
    DUENO,
    _en_el_bucle,
    app,
    puente,
    pushes,
)
from test_plugin_compartido import GatewayVivo, base_de_hermes  # noqa: F401

from lasecre.almacen import EstadoSolicitud, TipoSolicitud
from lasecre.servicio import ahora_utc

SESION = {"HERMES_SESSION_CHAT_ID": CHAT, "HERMES_SESSION_CHAT_TYPE": "dm"}


@pytest.fixture(autouse=True)
def tareas_limpias(modulo, monkeypatch):
    monkeypatch.setattr(modulo, "_TAREAS_NAV", None)


def _hooks(modulo, app):
    hooks = modulo.ChatAppHooks(DUENO, app, leer_sesion=lambda k: SESION.get(k, ""))
    app.marcar(CHAT, "app")
    return hooks


def test_un_turno_de_la_app_con_web_emite_tarea_y_pasos(modulo, app, puente):
    hooks = _hooks(modulo, app)
    hooks.al_empezar_turno(turn_id="t1", session_id="s1", platform="telegram",
                           user_message="Mira mis notas en Atenea")
    hooks.antes_de_herramienta(tool_name="mcp__secretaria__web_abrir",
                               args={"url": "https://atenea.upc.edu/my"}, turn_id="t1")
    hooks.tras_herramienta(tool_name="mcp__secretaria__web_abrir", turn_id="t1", status="ok")
    hooks.al_acabar_turno(turn_id="t1", session_id="s1", interrupted=False)
    tareas = puente.de("tarea")
    assert [t["estado"] for t in tareas] == ["trabajando", "hecha"]
    assert tareas[0]["titulo"] == "Mira mis notas en Atenea"
    assert tareas[0]["sitio"] == "atenea.upc.edu" and tareas[0]["navegador"] == "secre"
    assert [(p["n"], p["resultado"]) for p in puente.de("paso")] == [(1, None), (1, "ok")]
    assert puente.de("paso")[0]["frase"] == "Abro atenea.upc.edu"


def test_un_turno_de_la_app_sin_web_no_abre_tarea(modulo, app, puente):
    hooks = _hooks(modulo, app)
    hooks.al_empezar_turno(turn_id="t1", session_id="s1", platform="telegram", user_message="hola")
    hooks.antes_de_herramienta(tool_name="web_search", args={"query": "x"}, turn_id="t1")
    hooks.tras_herramienta(tool_name="web_search", turn_id="t1")
    hooks.al_acabar_turno(turn_id="t1", interrupted=False)
    assert puente.de("tarea") == [] and puente.de("paso") == []


def test_un_turno_de_telegram_no_abre_tarea_en_la_app(modulo, app, puente):
    hooks = modulo.ChatAppHooks(DUENO, app, leer_sesion=lambda k: SESION.get(k, ""))
    app.marcar(CHAT, "telegram")
    hooks.al_empezar_turno(turn_id="t1", platform="telegram", user_message="x")
    hooks.antes_de_herramienta(tool_name="mcp__secretaria__navegar_raco",
                               args={"url": "https://raco.fib.upc.edu"}, turn_id="t1")
    hooks.tras_herramienta(tool_name="mcp__secretaria__navegar_raco", turn_id="t1")
    assert puente.eventos == []


def test_la_narracion_pasa_el_cierre_del_paso_y_del_turno_a_la_app(modulo, app, puente):
    narracion = modulo.Narracion(DUENO, fabrica_api=lambda chat: None,
                                 leer_sesion=lambda k: SESION.get(k, ""), arrancar=False)
    narracion.chat_app._app = app
    app.marcar(CHAT, "app")
    narracion.al_empezar_turno(turn_id="t1", session_id="s1", platform="telegram",
                               user_message="x")
    narracion.antes_de_herramienta(tool_name="mcp__cua__click", args={}, turn_id="t1")
    narracion.tras_herramienta(tool_name="mcp__cua__click", turn_id="t1", status="error")
    narracion.al_acabar_turno(turn_id="t1", interrupted=True)
    assert puente.de("paso")[-1]["resultado"] == "error"
    assert puente.de("tarea")[-1]["estado"] == "fallida"


# --- parar desde la app ------------------------------------------------------------------


def del_webhook_parar(tarea_id):
    fuente = Fuente(chat_id="webhook:chat-app:parar", user_id="webhook:chat-app",
                    chat_type="webhook")
    evento = Evento("chat-app parar", fuente)
    evento.raw_message = {"parar": tarea_id}
    return evento


def _gateway(ocupado: bool):
    gateway = GatewayVivo()
    gateway._running_agents = {f"agent:main:telegram:dm:{CHAT}": object()} if ocupado else {}
    return gateway


def test_parar_desde_la_app_corta_el_turno_como_stop_y_deja_la_tarea_parada(
        modulo, secretaria, app, puente, base_de_hermes):
    hooks = _hooks(modulo, app)
    hooks.al_empezar_turno(turn_id="t1", platform="telegram", user_message="Entrega la práctica")
    hooks.antes_de_herramienta(tool_name="mcp__secretaria__web_abrir",
                               args={"url": "https://atenea.upc.edu"}, turn_id="t1")
    tarea_id = puente.de("tarea")[0]["id"]
    solicitud = secretaria.interceptor.almacen.crear_solicitud(
        TipoSolicitud.APROBACION, "entregar la práctica", DUENO, ahora_utc())
    gateway = _gateway(ocupado=True)
    veredicto = asyncio.run(_en_el_bucle(
        lambda: secretaria.al_entrar(event=del_webhook_parar(tarea_id), gateway=gateway)))
    assert veredicto["action"] == "skip"
    assert puente.de("tarea")[-1]["estado"] == "parada"
    [stop] = gateway.adaptador.eventos
    assert stop.text == "/stop" and stop.source.chat_id == CHAT
    pendiente = secretaria.interceptor.almacen.solicitud(solicitud.id)
    assert pendiente.estado != EstadoSolicitud.PENDIENTE
    # El cierre interrumpido del turno no pisa la parada.
    hooks.al_acabar_turno(turn_id="t1", interrupted=True)
    assert puente.de("tarea")[-1]["estado"] == "parada"


def test_parar_sin_turno_en_curso_no_manda_stop(modulo, secretaria, app, puente, base_de_hermes):
    gateway = _gateway(ocupado=False)
    veredicto = asyncio.run(_en_el_bucle(
        lambda: secretaria.al_entrar(event=del_webhook_parar("actual"), gateway=gateway)))
    assert veredicto["action"] == "skip"
    assert gateway.adaptador.eventos == []


def test_parar_una_tarea_que_el_gateway_ya_no_conoce_la_da_por_parada(
        modulo, secretaria, app, puente, base_de_hermes):
    """Tras reiniciar el gateway la app aún tiene la tarjeta viva: no puede quedarse así."""
    gateway = _gateway(ocupado=False)
    asyncio.run(_en_el_bucle(
        lambda: secretaria.al_entrar(event=del_webhook_parar("nav-viejo-1"), gateway=gateway)))
    assert puente.de("tarea") == [{"id": "nav-viejo-1", "estado": "parada"}]
    asyncio.run(_en_el_bucle(
        lambda: secretaria.al_entrar(event=del_webhook_parar("actual"), gateway=gateway)))
    assert len(puente.de("tarea")) == 1  # «actual» sin nada que parar: nada que publicar


def test_un_parar_mal_formado_no_entra_como_turno(modulo, secretaria, app, base_de_hermes):
    gateway = _gateway(ocupado=True)
    veredicto = asyncio.run(_en_el_bucle(
        lambda: secretaria.al_entrar(event=del_webhook_parar("../x"), gateway=gateway)))
    assert veredicto["action"] == "skip"
    assert gateway.adaptador.eventos == []


def test_la_narracion_conserva_el_resultado_web_sin_datos_privados(modulo, app, puente):
    n = modulo.Narracion(DUENO, fabrica_api=lambda chat: None,
                         leer_sesion=lambda k: SESION.get(k, ""), arrancar=False)
    n.chat_app._app = app
    app.marcar(CHAT, "app")
    n.al_empezar_turno(turn_id="t", session_id="s", platform="telegram", user_message="Consulta")
    args = {"name": "mcp__secretaria__web_abrir", "arguments": {"url": "https://example.com"}}
    n.antes_de_herramienta(tool_name="tool_call", args=args, turn_id="t")
    n.tras_herramienta(tool_name="tool_call", args=args, turn_id="t",
                       result='{"ok":true,"verificacion":true,"url":"https://login.example.com/?clave=privada"}')
    assert puente.de("tarea")[-1]["fase_web"] == "acceso"
    assert puente.de("tarea")[-1]["sitio"] == "login.example.com"
    assert "privada" not in str(puente.eventos)


def test_control_misma_pestana_y_resultado_mcp(modulo, app, puente, monkeypatch):
    from lasecre.web import Web, GENERICO
    from lasecre.control_web import huella
    Web(app.raiz)._guardar_perfil(GENERICO)
    (app.raiz / "web-helium-tab").write_text("tab-de-prueba")
    monkeypatch.setattr("lasecre.tareas_navegador.capturar_pestana", lambda *_: None)
    hooks = _hooks(modulo, app)
    hooks.al_empezar_turno(turn_id="t1", platform="telegram", user_message="Abre la guía")
    nombre = "mcp__secretaria__web_abrir"
    hooks.antes_de_herramienta(tool_name=nombre, args={"url": "https://example.org/"}, turn_id="t1")
    hooks.tras_herramienta(tool_name=nombre, turn_id="t1", result={"structuredContent": {
        "ok": True, "url": "https://www.example.org/", "verificacion": False}})
    tarea = puente.de("tarea")[-1]
    assert tarea["capacidades"]["tomar_control"] and tarea["pestana"] == huella("tab-de-prueba")
    assert tarea["origen"] == "www.example.org"
