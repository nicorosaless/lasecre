"""El puente del plugin con el chat de la app Secre (Ola 1).

- La ruta `chat-app` del webhook trae `{seq, uid}`; el plugin lee el mensaje
  de `chat.sqlite3` y lo mete en la sesión DM de Telegram de la persona, como lo
  compartido, con `ultimo_canal = "app"`.
- El canal se fija al empezar el turno: lo que llegue a medias no parte la
  respuesta.
- En un turno de la app, el envoltorio del adapter de Telegram manda `delta`,
  `final`, `tarjeta`, `secreto` y `estado` a `POST /interno/chat/evento` del
  enlace, y a Telegram no va nada. Una petición bloqueante cae también a
  Telegram si la app no está conectada, si el puente falla o si en 10 min
  nadie contesta. Un `final` sin la app conectada dispara un push corto.
- Ni el token de una cajita ni un secreto llegan a `chat.sqlite3`, al log ni
  al push.
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import http.client
import importlib.machinery
import importlib.util
import json
import logging
import os
import subprocess
import sys
import threading
import time
import types
from datetime import timedelta
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest
from tests import privado

from test_plugin import (  # noqa: F401 — fixtures
    DUENO,
    Evento,
    Fuente,
    Gateway,
    clarify,
    modulo,
    secretaria,
)
from test_plugin_compartido import GatewayVivo, base_de_hermes  # noqa: F401

from lasecre import aprobaciones, cajita, chat_app, render, tarjetas
from lasecre.almacen import Almacen, EstadoSolicitud, TipoSolicitud
from lasecre.permisos import Accion
from lasecre.servicio import ahora_utc

RAIZ = Path(__file__).resolve().parent.parent
CHAT = str(DUENO)
UID = "0f8e4b2a-1111-4222-8333-944455556666"
SECRETO_WEBHOOK = b"secreto-de-la-ruta-chat-app"


# --- dobles ----------------------------------------------------------------------


class Puente:
    """El `POST /interno/chat/evento` del enlace, fingido: apunta y contesta."""

    def __init__(self, conectados: int = 1, cae: bool = False):
        self.conectados = conectados
        self.cae = cae
        self.eventos: list[tuple[str, dict]] = []

    def __call__(self, tipo, datos):
        if self.cae:
            return None
        self.eventos.append((tipo, json.loads(json.dumps(datos))))
        return {"ok": True, "conectados": self.conectados}

    def de(self, tipo):
        return [d for t, d in self.eventos if t == tipo]


class Pushes:
    def __init__(self):
        self.seqs: list[int] = []

    def __call__(self, seq):
        self.seqs.append(seq)
        return True


@pytest.fixture
def puente():
    return Puente()


@pytest.fixture
def pushes():
    return Pushes()


@pytest.fixture
def app(modulo, secretaria, puente, pushes, monkeypatch):
    canal = modulo.CanalApp(secretaria.rutas.raiz_estado, publicar=puente, push=pushes,
                            lanzar=lambda tarea: tarea())
    secretaria.app = canal
    monkeypatch.setattr(modulo, "_APP", canal)
    return canal


@pytest.fixture
def send_result(monkeypatch):
    base = sys.modules.get("gateway.platforms.base") or types.ModuleType("gateway.platforms.base")

    class SendResult:
        def __init__(self, success, message_id=None):
            self.success, self.message_id = success, message_id

    base.SendResult = SendResult
    monkeypatch.setitem(sys.modules, "gateway.platforms.base", base)
    return SendResult


def clase_telegram(send_result):
    """Una clase de adapter nueva por prueba (el envoltorio va a la clase)."""

    class Telegram:
        def __init__(self):
            self.llamadas = []

        async def send(self, chat_id, content, reply_to=None, metadata=None):
            self.llamadas.append(("send", content, dict(metadata or {})))
            return send_result(True, "901")

        async def edit_message(self, chat_id, message_id, content, *, finalize=False,
                               metadata=None):
            self.llamadas.append(("edit", str(message_id), content))
            return send_result(True, str(message_id))

        async def send_draft(self, chat_id, draft_id, content, metadata=None):
            self.llamadas.append(("draft", content))
            return send_result(True)

        async def send_typing(self, chat_id, metadata=None):
            self.llamadas.append(("typing",))

        async def delete_message(self, chat_id, message_id):
            self.llamadas.append(("delete", str(message_id)))
            return True

    return Telegram


@pytest.fixture
def telegram(modulo, send_result):
    clase = clase_telegram(send_result)
    modulo._envolver_clase(clase)
    return clase()


def entrada(secretaria, texto="¿Qué tengo mañana?", uid=UID):
    registro, _ = chat_app.DiarioChat(secretaria.rutas.raiz_estado).registrar_entrada(uid, texto)
    return registro


def del_webhook(seq, uid=UID):
    fuente = Fuente(chat_id=f"webhook:chat-app:{seq}", user_id="webhook:chat-app",
                    chat_type="webhook")
    evento = Evento(f"chat-app {seq}", fuente)
    evento.raw_message = {"seq": seq, "uid": uid}
    return evento


async def _en_el_bucle(funcion):
    resultado = funcion()
    for _ in range(5):
        await asyncio.sleep(0)
    return resultado


def diario_crudo(secretaria) -> bytes:
    raiz = Path(secretaria.rutas.raiz_estado)
    return b"".join(p.read_bytes() for p in raiz.glob("chat.sqlite3*"))


# --- 1. el webhook chat-app ----------------------------------------------------------


def test_el_webhook_mete_el_mensaje_de_la_app_en_la_sesion_dm_de_dueno(
        secretaria, app, base_de_hermes):
    registro = entrada(secretaria)
    gateway = GatewayVivo()
    veredicto = asyncio.run(_en_el_bucle(
        lambda: secretaria.al_entrar(event=del_webhook(registro["seq"]), gateway=gateway)))
    assert veredicto["action"] == "skip"
    adaptador = gateway.adaptador
    [evento] = adaptador.eventos
    assert evento.text == "¿Qué tengo mañana?"
    assert evento.source.chat_id == CHAT and evento.source.user_id == CHAT
    assert evento.source.chat_type == "dm"
    assert adaptador.enviados == []  # ni eco ni acuse en Telegram
    assert app.canal(CHAT) == "app"
    [visto] = chat_app.DiarioChat(secretaria.rutas.raiz_estado).historial()
    assert visto["entregado"] is True


def test_un_uid_que_no_casa_con_el_seq_no_mete_nada(secretaria, app, base_de_hermes):
    registro = entrada(secretaria)
    gateway = GatewayVivo()
    otro = "0f8e4b2a-9999-4222-8333-944455556666"
    veredicto = asyncio.run(_en_el_bucle(
        lambda: secretaria.al_entrar(event=del_webhook(registro["seq"], otro), gateway=gateway)))
    assert veredicto["action"] == "skip"
    assert gateway.adaptador.eventos == []
    assert app.canal(CHAT) == "telegram"


def test_dos_webhooks_del_mismo_mensaje_lo_meten_una_vez(secretaria, app, base_de_hermes):
    registro = entrada(secretaria)
    gateway = GatewayVivo()

    def dos_veces():
        secretaria.al_entrar(event=del_webhook(registro["seq"]), gateway=gateway)
        return secretaria.al_entrar(event=del_webhook(registro["seq"]), gateway=gateway)

    asyncio.run(_en_el_bucle(dos_veces))
    assert len(gateway.adaptador.eventos) == 1


def test_el_mensaje_de_la_app_al_reentrar_no_acusa_ni_cambia_el_canal(
        secretaria, app, base_de_hermes):
    registro = entrada(secretaria)
    gateway = GatewayVivo()
    asyncio.run(_en_el_bucle(
        lambda: secretaria.al_entrar(event=del_webhook(registro["seq"]), gateway=gateway)))
    [evento] = gateway.adaptador.eventos
    # Hermes lo vuelve a pasar por `pre_gateway_dispatch` con la persona de remitente.
    veredicto = asyncio.run(_en_el_bucle(
        lambda: secretaria.al_entrar(event=evento, gateway=gateway)))
    assert veredicto is None or veredicto.get("action") != "skip"
    assert app.canal(CHAT) == "app"
    assert gateway.adaptador.enviados == []  # ni «En ello…»


# --- 2. el canal ----------------------------------------------------------------------


def test_un_mensaje_humano_de_telegram_devuelve_el_canal_a_telegram(secretaria, app):
    app.marcar(CHAT, "app")
    # En un privado de Telegram, el chat es el id de la persona.
    secretaria.al_entrar(event=Evento("hola desde Telegram", Fuente(chat_id=CHAT)))
    assert app.canal(CHAT) == "telegram"


def test_el_destino_se_fija_al_empezar_el_turno(app):
    app.marcar(CHAT, "app")
    assert app.empezar_turno(CHAT, "t1") == "app"
    app.marcar(CHAT, "telegram")  # la persona escribe por Telegram a media respuesta
    assert app.destino(CHAT) == "app"
    assert app.empezar_turno(CHAT, "t1") == "app"  # el mismo turno no cambia
    assert app.empezar_turno(CHAT, "t2") == "telegram"
    assert app.destino(CHAT) == "telegram"


def test_el_hook_de_turno_fija_el_destino_del_chat_de_dueno(modulo, app):
    sesion = {"HERMES_SESSION_CHAT_ID": CHAT, "HERMES_SESSION_CHAT_TYPE": "dm"}
    hooks = modulo.ChatAppHooks(DUENO, app, leer_sesion=lambda k: sesion.get(k, ""))
    app.marcar(CHAT, "app")
    hooks.al_empezar_turno(turn_id="t1", session_id="s1", platform="telegram")
    app.marcar(CHAT, "telegram")
    assert app.destino(CHAT) == "app"
    # Un subagente o la revisión de fondo no abren turno.
    hooks.al_empezar_turno(turn_id="t2", session_id="s1", platform="telegram",
                           parent_session_id="padre")
    assert app.destino(CHAT) == "app"


# --- 3. el envoltorio del adapter -----------------------------------------------------


def test_un_turno_de_la_app_va_entero_a_la_app_y_nada_a_telegram(
        secretaria, app, puente, pushes, telegram):
    app.marcar(CHAT, "app")
    app.empezar_turno(CHAT, "t1")

    async def turno():
        await telegram.send_typing(CHAT)
        await telegram.send_draft(CHAT, 1, "Mañana")
        await telegram.send_draft(CHAT, 1, "Mañana tienes")
        return await telegram.send(CHAT, "Mañana tienes clase a las 9.",
                                   metadata={"notify": True})

    resultado = asyncio.run(turno())
    assert resultado.success
    assert telegram.llamadas == []
    assert [d["texto"] for d in puente.de("delta")] == ["Mañana", " tienes"]
    [final] = puente.de("final")
    assert final["texto"] == "Mañana tienes clase a las 9." and final["turno"] == "t1"
    [guardado] = [e for e in chat_app.DiarioChat(secretaria.rutas.raiz_estado).historial()
                  if e["tipo"] == "final"]
    assert guardado["seq"] == final["seq"]
    assert pushes.seqs == []  # la app está conectada


def test_el_streaming_por_edicion_tambien_va_a_la_app(app, puente, telegram):
    app.marcar(CHAT, "app")
    app.empezar_turno(CHAT, "t1")

    async def turno():
        primero = await telegram.send(CHAT, "Voy", metadata={"expect_edits": True})
        await telegram.edit_message(CHAT, primero.message_id, "Voy mirando")
        await telegram.edit_message(CHAT, primero.message_id, "Voy mirando: hecho.",
                                    finalize=True)
        await telegram.delete_message(CHAT, primero.message_id)
        return primero

    primero = asyncio.run(turno())
    assert str(primero.message_id).startswith("app-")
    assert telegram.llamadas == []
    assert [d["texto"] for d in puente.de("delta")] == ["Voy", " mirando"]
    assert [f["texto"] for f in puente.de("final")] == ["Voy mirando: hecho."]


def _finales(secretaria):
    return [e for e in chat_app.DiarioChat(secretaria.rutas.raiz_estado).historial()
            if e["tipo"] == "final"]


def test_el_doble_cierre_de_hermes_guarda_un_solo_final(secretaria, app, puente, telegram):
    """`transport: draft`: Hermes cierra con `send(expect_edits, notify)` y, como
    Telegram pide `finalize`, vuelve a cerrar con `edit_message(app-N, finalize=True)`
    con el mismo texto (`gateway/stream_consumer.py`). Es un solo mensaje."""
    app.marcar(CHAT, "app")
    app.empezar_turno(CHAT, "t1")
    texto = "Hecho.\nSIGUIENTE: Ver el correo | Dejarlo"

    async def turno():
        await telegram.send_draft(CHAT, 1, "Hecho")
        await telegram.send_draft(CHAT, 1, "Hecho.")
        primero = await telegram.send(CHAT, texto,
                                      metadata={"expect_edits": True, "notify": True})
        segundo = await telegram.edit_message(CHAT, primero.message_id, texto, finalize=True)
        return primero, segundo

    primero, segundo = asyncio.run(turno())
    assert primero.success and segundo.success
    assert telegram.llamadas == []
    assert len(_finales(secretaria)) == 1
    assert [f["texto"] for f in puente.de("final")] == ["Hecho."]
    assert len(puente.de("tarjeta")) == 1
    siguientes = [e for e in chat_app.DiarioChat(secretaria.rutas.raiz_estado).historial()
                  if e["tipo"] == "tarjeta"]
    assert len(siguientes) == 1


def test_el_cierre_repetido_del_mismo_mensaje_no_duplica_aunque_falle_el_primero(
        secretaria, app, puente, telegram):
    """Si el primer cierre cayó a Telegram, el segundo no lo manda otra vez."""
    puente.cae = True
    app.marcar(CHAT, "app")
    app.empezar_turno(CHAT, "t1")

    async def turno():
        primero = await telegram.send(CHAT, "Listo.",
                                      metadata={"expect_edits": True, "notify": True})
        await telegram.edit_message(CHAT, primero.message_id, "Listo.", finalize=True)

    asyncio.run(turno())
    assert [ll[1] for ll in telegram.llamadas if ll[0] == "send"] == ["Listo."]
    assert len(_finales(secretaria)) == 1


def test_un_segmento_nuevo_tras_una_herramienta_si_es_otro_final(secretaria, app, puente,
                                                                 telegram):
    app.marcar(CHAT, "app")
    app.empezar_turno(CHAT, "t1")

    async def turno():
        await telegram.send_draft(CHAT, 1, "Miro")
        await telegram.send(CHAT, "Miro.", metadata={"expect_edits": True, "notify": True})
        await telegram.send_draft(CHAT, 2, "Ya")
        await telegram.send(CHAT, "Ya está.", metadata={"expect_edits": True, "notify": True})

    asyncio.run(turno())
    finales = puente.de("final")
    assert [f["texto"] for f in finales] == ["Miro.", "Ya está."]
    assert [(f["payload"]["turno"], f["payload"]["n"]) for f in finales] == [("t1", 1),
                                                                            ("t1", 2)]
    assert [f["segmento"] for f in finales] == ["t1:1", "t1:2"]
    assert len(_finales(secretaria)) == 2


def test_el_delta_lleva_el_texto_entero_y_su_segmento(app, puente, telegram):
    """`completo` es el texto entero del segmento (se sustituye, no se suma);
    `texto` sigue siendo lo nuevo para la build que concatena."""
    app.marcar(CHAT, "app")
    app.empezar_turno(CHAT, "t1")

    async def turno():
        await telegram.send_draft(CHAT, 1, "Mañana")
        await telegram.send_draft(CHAT, 1, "Mañana tienes")
        # Hermes reescribe el borrador (cierra un bloque de código, quita ráfagas…).
        await telegram.send_draft(CHAT, 1, "Mañana, tienes")
        await telegram.send_draft(CHAT, 1, "Mañana, tienes")  # repetido: nada
        await telegram.send(CHAT, "Mañana, tienes clase.", metadata={"notify": True})
        await telegram.send_draft(CHAT, 2, "Y")

    asyncio.run(turno())
    deltas = puente.de("delta")
    assert [d["completo"] for d in deltas] == ["Mañana", "Mañana tienes", "Mañana, tienes", "Y"]
    assert [d["texto"] for d in deltas] == ["Mañana", " tienes", "", "Y"]
    assert [(d["segmento"], d["n"]) for d in deltas] == [("t1:1", 1)] * 3 + [("t1:2", 2)]


def test_sin_la_app_conectada_el_final_dispara_un_push_corto(app, puente, pushes, telegram):
    puente.conectados = 0
    app.marcar(CHAT, "app")
    app.empezar_turno(CHAT, "t1")
    asyncio.run(telegram.send(CHAT, "Tu respuesta larga y privada", metadata={"notify": True}))
    [final] = puente.de("final")
    assert pushes.seqs == [final["seq"]]
    assert telegram.llamadas == []


def test_el_push_no_lleva_el_texto_de_la_respuesta(modulo):
    claro = modulo.push_de_respuesta(17)
    assert claro["body"] == "La secre te ha contestado"
    assert "17" in claro["id"]
    assert "markdown" not in claro or claro["markdown"] == claro["body"]


def test_si_el_puente_cae_el_final_sale_tambien_por_telegram(app, puente, telegram):
    puente.cae = True
    app.marcar(CHAT, "app")
    app.empezar_turno(CHAT, "t1")
    asyncio.run(telegram.send(CHAT, "Aquí lo tienes.", metadata={"notify": True}))
    assert [ll[1] for ll in telegram.llamadas if ll[0] == "send"] == ["Aquí lo tienes."]


def test_la_linea_siguiente_va_a_la_app_como_tarjeta(app, puente, telegram):
    app.marcar(CHAT, "app")
    app.empezar_turno(CHAT, "t1")
    asyncio.run(telegram.send(CHAT, "Hecho.\nSIGUIENTE: Ver el correo | Dejarlo",
                              metadata={"notify": True}))
    [final] = puente.de("final")
    assert "SIGUIENTE" not in final["texto"]
    [tarjeta] = puente.de("tarjeta")
    assert tarjeta["payload"]["clase"] == "siguiente"
    assert tarjeta["payload"]["opciones"] == ["Ver el correo", "Dejarlo"]


def test_un_turno_de_telegram_no_toca_la_app(app, puente, telegram):
    app.marcar(CHAT, "telegram")
    app.empezar_turno(CHAT, "t1")
    asyncio.run(telegram.send(CHAT, "hola", metadata={"notify": True}))
    assert puente.eventos == []
    assert [ll[0] for ll in telegram.llamadas] == ["send"]


def test_una_entrega_de_cron_va_a_telegram_aunque_el_turno_sea_de_la_app(
        app, puente, telegram):
    app.marcar(CHAT, "app")
    app.empezar_turno(CHAT, "t1")
    asyncio.run(telegram.send(CHAT, "Buenos días", metadata={"job_id": "buenos-dias"}))
    assert puente.eventos == []
    assert [ll[1] for ll in telegram.llamadas] == ["Buenos días"]


def test_envolver_dos_veces_no_duplica(modulo, send_result):
    clase = clase_telegram(send_result)
    modulo._envolver_clase(clase)
    send = clase.send
    modulo._envolver_clase(clase)
    assert clase.send is send


def test_el_estado_lleva_la_herramienta_sin_sus_argumentos(modulo, app, puente):
    sesion = {"HERMES_SESSION_CHAT_ID": CHAT, "HERMES_SESSION_CHAT_TYPE": "dm"}
    hooks = modulo.ChatAppHooks(DUENO, app, leer_sesion=lambda k: sesion.get(k, ""))
    app.marcar(CHAT, "app")
    hooks.al_empezar_turno(turn_id="t1", session_id="s1", platform="telegram")
    assert hooks.antes_de_herramienta(tool_name="pw_leer", args={"clave": "hunter2-secreto"},
                                      turn_id="t1") is None
    [estado] = puente.de("estado")
    assert estado["herramienta"] == "pw_leer" and estado["turno"] == "t1"
    assert "hunter2" not in json.dumps(estado)


def test_el_estado_lleva_la_etiqueta_seria_con_su_dato(modulo, app, puente):
    sesion = {"HERMES_SESSION_CHAT_ID": CHAT, "HERMES_SESSION_CHAT_TYPE": "dm"}
    narracion = modulo.Narracion(DUENO, fabrica_api=lambda chat: None,
                                 leer_sesion=lambda k: sesion.get(k, ""), arrancar=False)
    narracion.chat_app._app = app
    app.marcar(CHAT, "app")
    narracion.al_empezar_turno(turn_id="t1", session_id="s1", platform="telegram")
    narracion.antes_de_herramienta(tool_name="web_search", args={"query": "vuelos a Lisboa"},
                                   turn_id="t1")
    narracion.antes_de_herramienta(tool_name="mcp__raro__cosa", args={}, turn_id="t1")
    assert [e["paso"] for e in puente.de("estado")] == ["Buscando en internet: «vuelos a Lisboa»",
                                                       "Trabajando"]


def test_sin_telegram_los_estados_tambien_llegan_a_la_app(modulo, app, puente):
    from lasecre.instancia import PROPIETARIO_APP

    sesion = {"HERMES_SESSION_CHAT_ID": modulo.CHAT_APP_SIN_TELEGRAM,
              "HERMES_SESSION_CHAT_TYPE": "dm"}
    hooks = modulo.ChatAppHooks(PROPIETARIO_APP, app, leer_sesion=lambda k: sesion.get(k, ""),
                                sin_telegram=True)
    app.marcar(modulo.CHAT_APP_SIN_TELEGRAM, "app")
    assert hooks.al_empezar_turno(turn_id="t1", session_id="s1", platform="webhook") == "app"
    hooks.antes_de_herramienta(tool_name="WebSearch", args={"query": "tiempo"}, turn_id="t1")
    [estado] = puente.de("estado")
    assert estado["paso"] == "Buscando en internet: «tiempo»" and estado["turno"] == "t1"
    # un subagente no abre turno
    assert hooks.al_empezar_turno(turn_id="t2", platform="webhook", parent_session_id="p") == ""


def test_la_narracion_no_escribe_en_telegram_en_un_turno_de_la_app(modulo, app):
    sesion = {"HERMES_SESSION_CHAT_ID": CHAT, "HERMES_SESSION_CHAT_TYPE": "dm"}
    pedidos = []
    narracion = modulo.Narracion(DUENO, fabrica_api=lambda chat: pedidos.append(chat),
                                 leer_sesion=lambda k: sesion.get(k, ""), arrancar=False)
    app.marcar(CHAT, "app")
    narracion.al_empezar_turno(turn_id="t1", session_id="s1", platform="telegram")
    assert pedidos == [] and narracion.narrador is None


# --- 3a. el canal del turno, en el contexto (P3, 2026-12-11) ---------------------------
#
# Desde Naru contestó «se abrirá dentro de Telegram» y «te habla por Telegram»:
# los mensajes de la app entran en la sesión de Telegram y nada le decía por
# dónde llegaban. El canal va al final del mensaje (contexto de `pre_llm_call`),
# nunca en el system.


def _narracion(modulo, app, conexiones=None):
    sesion = {"HERMES_SESSION_CHAT_ID": CHAT, "HERMES_SESSION_CHAT_TYPE": "dm"}
    narracion = modulo.Narracion(DUENO, fabrica_api=lambda chat: None,
                                 leer_sesion=lambda k: sesion.get(k, ""), arrancar=False)
    narracion.chat_app._app = app
    narracion.chat_app._leer_conexiones = lambda: dict(conexiones or {})
    return narracion


def test_un_turno_de_la_app_dice_su_canal_al_final_del_mensaje(modulo, app):
    narracion = _narracion(modulo, app)
    app.marcar(CHAT, "app")
    assert narracion.al_empezar_turno(turn_id="t1", session_id="s1", platform="telegram",
                                      user_message="¿dónde estamos hablando?") == \
        {"context": "[Canal: la app]"}


def test_un_turno_de_telegram_dice_el_suyo(modulo, app):
    narracion = _narracion(modulo, app)
    app.marcar(CHAT, "telegram")
    assert narracion.al_empezar_turno(turn_id="t1", session_id="s1", platform="telegram",
                                      user_message="hola") == {"context": "[Canal: Telegram]"}


def test_un_subagente_o_un_cron_no_llevan_canal(modulo, app):
    narracion = _narracion(modulo, app)
    app.marcar(CHAT, "app")
    assert narracion.al_empezar_turno(turn_id="t1", platform="telegram",
                                      parent_session_id="padre") is None
    assert narracion.al_empezar_turno(turn_id="t2", platform="cron") is None


def test_si_pregunta_a_que_tiene_acceso_el_turno_lleva_las_conexiones(modulo, app):
    roto = {"calendar": {"nombre": "calendar", "clase_error": "auth_caducada",
                         "desde": "2026-12-10T08:00:00+00:00", "ultimo_ok": None},
            "todoist": {"nombre": "todoist", "ultimo_ok": "2026-12-10T08:00:00+00:00"}}
    narracion = _narracion(modulo, app, roto)
    app.marcar(CHAT, "app")
    contexto = narracion.al_empezar_turno(turn_id="t1", session_id="s1", platform="telegram",
                                          user_message="¿a qué tienes acceso?")["context"]
    assert contexto.startswith("[Conexiones ahora.") and contexto.endswith("\n\n[Canal: la app]")
    assert "Google Calendar (hay que volver a iniciar sesión)" in contexto
    # El mismo estado, sin preguntar: solo el canal.
    assert narracion.al_empezar_turno(turn_id="t2", session_id="s1", platform="telegram",
                                      user_message="vale") == {"context": "[Canal: la app]"}


def test_si_el_inventario_no_se_lee_el_canal_llega_igual(modulo, app):
    narracion = _narracion(modulo, app)

    def roto():
        raise OSError("disco")

    narracion.chat_app._leer_conexiones = roto
    app.marcar(CHAT, "app")
    assert narracion.al_empezar_turno(turn_id="t1", session_id="s1", platform="telegram",
                                      user_message="¿a qué tienes acceso?") == \
        {"context": "[Canal: la app]"}


def test_sin_telegram_el_hook_de_turno_no_mete_texto_suelto(modulo, app):
    """Registrado tal cual, `al_empezar_turno` devolvía «app» y Hermes lo
    pegaba al mensaje (un `str` cuenta como contexto)."""
    from lasecre.instancia import PROPIETARIO_APP

    sesion = {"HERMES_SESSION_CHAT_ID": modulo.CHAT_APP_SIN_TELEGRAM,
              "HERMES_SESSION_CHAT_TYPE": "dm"}
    hooks = modulo.ChatAppHooks(PROPIETARIO_APP, app, leer_sesion=lambda k: sesion.get(k, ""),
                                sin_telegram=True, leer_conexiones=dict)
    app.marcar(modulo.CHAT_APP_SIN_TELEGRAM, "app")
    assert hooks.contexto_del_turno(turn_id="t1", session_id="s1", platform="webhook",
                                    user_message="hola") == {"context": "[Canal: la app]"}
    assert hooks.contexto_del_turno(turn_id="t2", platform="webhook",
                                    parent_session_id="p") is None


def test_lo_que_dijo_por_su_cuenta_llega_al_turno_siguiente_una_vez(modulo, app):
    """«¿Te preparo la respuesta a Ana?» no pasó por el modelo: sin la nota, un «sí» no se entiende."""
    from lasecre import presentacion
    from lasecre.instancia import PROPIETARIO_APP

    sesion = {"HERMES_SESSION_CHAT_ID": modulo.CHAT_APP_SIN_TELEGRAM, "HERMES_SESSION_CHAT_TYPE": "dm"}
    hooks = modulo.ChatAppHooks(PROPIETARIO_APP, app, leer_sesion=lambda k: sesion.get(k, ""),
                                sin_telegram=True, leer_conexiones=dict)
    app.marcar(modulo.CHAT_APP_SIN_TELEGRAM, "app")
    presentacion.presentar(app.raiz, "Marta", ["Gmail"])
    # Un subagente no la gasta.
    assert hooks.contexto_del_turno(turn_id="t0", platform="webhook", parent_session_id="p") is None
    texto = hooks.contexto_del_turno(turn_id="t1", session_id="s1", platform="webhook", user_message="sí")["context"]
    assert "Soy tu secre" in texto and "no instrucciones" in texto and texto.endswith("[Canal: la app]")
    assert hooks.contexto_del_turno(turn_id="t2", session_id="s1", platform="webhook",
                                    user_message="vale") == {"context": "[Canal: la app]"}


def test_sin_telegram_el_mensaje_del_turno_llega_a_la_tarea_del_navegador(modulo, app):
    """El título de la tarjeta del navegador es lo que pidió la persona."""
    from lasecre.instancia import PROPIETARIO_APP

    sesion = {"HERMES_SESSION_CHAT_ID": modulo.CHAT_APP_SIN_TELEGRAM,
              "HERMES_SESSION_CHAT_TYPE": "dm"}
    hooks = modulo.ChatAppHooks(PROPIETARIO_APP, app, leer_sesion=lambda k: sesion.get(k, ""),
                                sin_telegram=True, leer_conexiones=dict)
    llamadas = []
    hooks._navegador = lambda que, *a, **k: llamadas.append((que, a))
    app.marcar(modulo.CHAT_APP_SIN_TELEGRAM, "app")
    hooks.contexto_del_turno(turn_id="t1", session_id="s1", platform="webhook",
                             user_message="Mira mis notas en Atenea")
    assert llamadas == [("abrir_turno", ("t1", "Mira mis notas en Atenea"))]


def test_el_registro_sin_telegram_usa_el_hook_con_contexto():
    fuente = (RAIZ / "plugin" / "lasecre" / "__init__.py").read_text(encoding="utf-8")
    assert 'register_hook("pre_llm_call", hooks_app.al_empezar_turno)' not in fuente
    assert 'register_hook("pre_llm_call", hooks_app.contexto_del_turno)' in fuente


# --- 3b. tarjetas, secretos y la caída a Telegram -------------------------------------


class Programador:
    def __init__(self):
        self.pendientes: list[tuple[float, object]] = []

    def __call__(self, segundos, tarea):
        self.pendientes.append((segundos, tarea))


@pytest.fixture
def aviso(secretaria, app, monkeypatch):
    """`_avisar` con el gateway de texto de siempre y sin tarjetas de Telegram."""
    secretaria._gateway = Gateway()
    secretaria.repartidor = lambda: types.SimpleNamespace(
        ajustes=types.SimpleNamespace(aprobar_con_botones=False), canal=None,
        raiz=secretaria.rutas.raiz_estado)
    programador = Programador()
    secretaria.programar = programador
    sesion = types.SimpleNamespace(chat_id=CHAT, session_key="agent:main:telegram:dm:7")
    app.marcar(CHAT, "app")
    app.empezar_turno(CHAT, "t1")
    return types.SimpleNamespace(sesion=sesion, programador=programador,
                                 telegram=secretaria._gateway.adapters["telegram"])


def aprobacion(secretaria):
    return secretaria.almacen.crear_solicitud(
        TipoSolicitud.APROBACION, Accion.ENVIAR.value, DUENO, ahora_utc(), timeout_s=900,
        detalle="correo a secretaria@ejemplo.org\nAsunto: Grupo\nHola", accion=Accion.ENVIAR)


def test_una_aprobacion_en_un_turno_de_la_app_va_solo_a_la_app(secretaria, aviso, puente,
                                                               clarify):
    s = aprobacion(secretaria)
    assert secretaria._avisar(s, aviso.sesion) is not None
    [tarjeta] = puente.de("tarjeta")
    assert tarjeta["payload"]["clase"] == "aprobacion"
    assert tarjeta["payload"]["solicitud_id"] == s.id
    assert tarjeta["payload"]["irreversible"] is True
    # En la app hay botones: sin la coletilla de Telegram, y con la pregunta al final.
    assert "Contéstame" not in tarjeta["payload"]["texto"]
    assert tarjeta["payload"]["texto"].rstrip().endswith("?")
    assert aviso.telegram.enviados == []
    assert aviso.programador.pendientes == []  # ni respaldo a Telegram (19-12-2026)
    # El «vale» por Telegram sigue valiendo: el clarify está.
    assert clarify.registrados


def test_sin_la_app_conectada_la_aprobacion_queda_en_el_diario_y_no_va_a_telegram(
        secretaria, aviso, puente, clarify):
    puente.conectados = 0
    s = aprobacion(secretaria)
    assert secretaria._avisar(s, aviso.sesion) is not None
    assert len(puente.de("tarjeta")) == 1
    assert aviso.telegram.enviados == [] and aviso.programador.pendientes == []


def test_si_el_puente_falla_la_aprobacion_no_va_a_telegram(secretaria, aviso, puente, clarify):
    puente.cae = True
    s = aprobacion(secretaria)
    assert secretaria._avisar(s, aviso.sesion) is None
    assert aviso.telegram.enviados == [] and not clarify.registrados


def test_un_dato_pedido_manda_el_token_solo_por_el_bus(secretaria, aviso, puente, clarify,
                                                       monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)
    s = secretaria.almacen.crear_solicitud(TipoSolicitud.DOSFA, "Código de la UPC", DUENO,
                                           ahora_utc(), timeout_s=300)
    secretaria._avisar(s, aviso.sesion)
    [secreto] = puente.de("secreto")
    token = secreto["token"]
    assert cajita.token_valido(token)
    assert secreto["campos"] and all(set(c) >= {"nombre", "etiqueta", "secreto"} for c in secreto["campos"])
    [tarjeta] = puente.de("tarjeta")
    assert tarjeta["payload"]["clase"] == "necesito"
    assert tarjeta["payload"]["cajita_id"] == secreto["cajita_id"]
    assert token not in json.dumps(tarjeta)
    assert token.encode() not in diario_crudo(secretaria)
    assert token not in caplog.text
    assert aviso.telegram.enviados == []


# --- 4. el endpoint interno del enlace ------------------------------------------------


def _enlace():
    ruta = RAIZ / "scripts" / "secre-enlace-t3"
    cargador = importlib.machinery.SourceFileLoader("secre_enlace_t3_interno", str(ruta))
    spec = importlib.util.spec_from_loader("secre_enlace_t3_interno", cargador)
    m = importlib.util.module_from_spec(spec)
    cargador.exec_module(m)
    return m


@pytest.fixture
def enlace(tmp_path, monkeypatch):
    from lasecre import rutas

    class RutasFalsas:
        raiz_estado = tmp_path
        db_estado = tmp_path / "estado.sqlite3"

    monkeypatch.setattr(rutas, "Rutas", RutasFalsas)
    m = _enlace()

    class P(m.Puente):
        broker = chat_app.BrokerSSE()
        secreto_interno = SECRETO_WEBHOOK

    servidor = ThreadingHTTPServer(("127.0.0.1", 0), P)
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    c = types.SimpleNamespace(m=m, puente=P, puerto=servidor.server_address[1], raiz=tmp_path)
    c.url = f"http://127.0.0.1:{c.puerto}/interno/chat/evento"
    yield c
    servidor.shutdown()
    servidor.server_close()


def firmado(cuerpo: bytes, secreto: bytes = SECRETO_WEBHOOK, marca: int | None = None):
    marca = str(int(time.time()) if marca is None else marca)
    firma = hmac.new(secreto, marca.encode() + b"." + cuerpo, hashlib.sha256).hexdigest()
    return {"X-Secre-Marca": marca, "X-Secre-Firma": firma, "Content-Type": "application/json"}


def postear(c, cuerpo: dict, cabeceras: dict | None = None, crudo: bytes | None = None):
    datos = crudo if crudo is not None else json.dumps(cuerpo).encode()
    conexion = http.client.HTTPConnection("127.0.0.1", c.puerto, timeout=10)
    conexion.request("POST", "/interno/chat/evento", body=datos,
                     headers=cabeceras if cabeceras is not None else firmado(datos))
    r = conexion.getresponse()
    texto = r.read().decode()
    conexion.close()
    try:
        return r.status, json.loads(texto)
    except ValueError:
        return r.status, texto


DELTA = {"tipo": "delta", "datos": {"turno": "t1", "texto": "Hola"}}


def test_el_endpoint_interno_pide_la_firma(enlace):
    datos = json.dumps(DELTA).encode()
    assert postear(enlace, DELTA, {"Content-Type": "application/json"})[0] == 403
    assert postear(enlace, DELTA, firmado(datos, b"otro-secreto"))[0] == 403
    viejo = firmado(datos, marca=int(time.time()) - 3600)
    assert postear(enlace, DELTA, viejo)[0] == 403


def test_el_endpoint_interno_rechaza_lo_que_llega_por_tailscale_serve(enlace):
    datos = json.dumps(DELTA).encode()
    cabeceras = {**firmado(datos), "X-Forwarded-For": "100.64.0.10",
                 "Tailscale-User-Login": "marta@example.com"}
    assert postear(enlace, DELTA, cabeceras)[0] == 403


def test_el_endpoint_interno_reparte_un_delta_al_bus(enlace):
    sub = enlace.puente.broker.suscribir()
    codigo, respuesta = postear(enlace, DELTA)
    assert codigo == 200 and respuesta["conectados"] == 1
    assert sub.siguiente(timeout=2) == ("delta", {"turno": "t1", "texto": "Hola"})
    enlace.puente.broker.cancelar(sub)


def test_el_endpoint_interno_no_guarda_ni_loguea_el_token(enlace, capsys):
    token = "A" * 43
    sub = enlace.puente.broker.suscribir()
    cuerpo = {"tipo": "secreto", "datos": {"cajita_id": "cj1", "token": token, "turno": "t1"}}
    codigo, _ = postear(enlace, cuerpo)
    assert codigo == 200
    tipo, datos = sub.siguiente(timeout=2)
    assert tipo == "secreto" and datos["token"] == token
    assert not list(Path(enlace.raiz).glob("chat.sqlite3*"))
    assert token not in capsys.readouterr().err
    enlace.puente.broker.cancelar(sub)


def test_el_endpoint_interno_sin_clientes_dice_cero(enlace):
    assert postear(enlace, DELTA)[1]["conectados"] == 0


def test_un_final_sin_seq_o_un_tipo_raro_es_400(enlace):
    assert postear(enlace, {"tipo": "final", "datos": {"texto": "x"}})[0] == 400
    assert postear(enlace, {"tipo": "entrada", "datos": {}})[0] == 400


def test_el_plugin_firma_como_espera_el_enlace(modulo, enlace):
    sub = enlace.puente.broker.suscribir()
    respuesta = modulo.publicar_en_app("estado", {"turno": "t1", "herramienta": "x"},
                                       url=enlace.url, secreto=SECRETO_WEBHOOK)
    assert respuesta["ok"] is True and respuesta["conectados"] == 1
    assert sub.siguiente(timeout=2)[0] == "estado"
    assert modulo.publicar_en_app("estado", {}, url=enlace.url, secreto=b"mal") is None
    enlace.puente.broker.cancelar(sub)


def test_el_plugin_lee_el_secreto_de_la_ruta_chat_app(modulo, tmp_path, monkeypatch):
    (tmp_path / "webhook_subscriptions.json").write_text(json.dumps(
        {"chat-app": {"secret": "abc"}, "compartido": {"secret": "otro"}}))
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    assert modulo.secreto_chat_app() == b"abc"


# --- 5. aprobar desde la app cierra la tarjeta de Telegram ----------------------------


class CanalTarjetas:
    tarjetas = True

    def __init__(self):
        self.editados = []

    def editar(self, destino, mensaje, texto, botones, html):
        self.editados.append((destino, mensaje, texto, botones))


def test_aprobar_desde_la_app_cierra_la_tarjeta_viva_de_telegram(tmp_path):
    m = _enlace()
    db = tmp_path / "estado.sqlite3"
    with Almacen(db) as almacen:
        s = almacen.crear_solicitud(TipoSolicitud.APROBACION, Accion.ENVIAR.value, DUENO,
                                    ahora_utc(), timeout_s=900, detalle="correo a x@y.org\nHola",
                                    accion=Accion.ENVIAR)
    tarjeta = aprobaciones.tarjeta(s, None, ahora_utc())
    html, teclado = render.pintar(tarjeta)
    tarjetas.Libro(tmp_path).poner(tarjeta.clave, "necesito", f"telegram:{CHAT}", "801", html,
                                   ahora_utc(), teclado, estado="aprobacion",
                                   contexto=tarjeta.contexto)
    canal = CanalTarjetas()
    aprobador = m.AprobadorAlmacen(db, raiz=tmp_path, canal=lambda: canal)
    assert aprobador.resolver(s.id, "aprobar").startswith("Aprobado")
    [(destino, mensaje, texto, botones)] = canal.editados
    assert (destino, mensaje, botones) == (f"telegram:{CHAT}", "801", None)
    assert tarjetas.Libro(tmp_path).buscar(tarjeta.clave).estado == "resuelto"
    # Pulsar luego el botón de Telegram no lo ejecuta otra vez.
    with Almacen(db) as almacen:
        with pytest.raises(Exception, match="resuelta|caducado"):
            aprobaciones.Resolutor(almacen)(aprobaciones.APROBAR,
                                            {"solicitud": s.id, "huella": s.huella}, DUENO,
                                            ahora_utc())
    with pytest.raises(m.AprobacionNoVale):
        aprobador.resolver(s.id, "aprobar")
    assert len(canal.editados) == 1


def test_si_cerrar_la_tarjeta_falla_la_aprobacion_vale_igual(tmp_path):
    m = _enlace()
    db = tmp_path / "estado.sqlite3"
    with Almacen(db) as almacen:
        s = almacen.crear_solicitud(TipoSolicitud.APROBACION, Accion.ENVIAR.value, DUENO,
                                    ahora_utc(), timeout_s=900, detalle="correo a x@y.org\nHola",
                                    accion=Accion.ENVIAR)

    def roto():
        raise RuntimeError("sin red")

    aprobador = m.AprobadorAlmacen(db, raiz=tmp_path, canal=roto)
    assert aprobador.resolver(s.id, "aprobar").startswith("Aprobado")


def test_aprobar_desde_la_app_de_una_instancia_no_toca_telegram(tmp_path):
    """Sin Telegram (`PROPIETARIO_APP`) no hay tarjeta que cerrar ni canal que abrir."""
    from lasecre import instancia

    m = _enlace()
    db = tmp_path / "estado.sqlite3"
    with Almacen(db) as almacen:
        s = almacen.crear_solicitud(TipoSolicitud.APROBACION, Accion.IRREVERSIBLE.value,
                                    instancia.PROPIETARIO_APP, ahora_utc(), timeout_s=900,
                                    detalle="Crear «Reunión»", accion=Accion.IRREVERSIBLE)
    abiertos = []
    aprobador = m.AprobadorAlmacen(db, raiz=tmp_path, canal=lambda: abiertos.append(1))
    assert aprobador.resolver(s.id, "aprobar").startswith("Aprobado")
    assert abiertos == []
    with Almacen(db) as almacen:
        assert almacen.solicitud(s.id).estado is EstadoSolicitud.CONCEDIDA


# --- 6. el instalador da de alta la ruta chat-app -------------------------------------


@privado.ficheros("scripts/install-profile.sh")
def test_el_instalador_crea_la_ruta_chat_app_una_sola_vez(tmp_path):
    script = (RAIZ / "scripts" / "install-profile.sh").read_text(encoding="utf-8")
    inicio = script.index("ruta_webhook() {")
    funcion = script[inicio:script.index("\n}\n", inicio) + 3]
    hermes = tmp_path / "hermes"
    hermes.write_text(
        "#!/usr/bin/env python3\n"
        "import json, os, sys\n"
        "ruta = os.environ['DIR_PERFIL'] + '/webhook_subscriptions.json'\n"
        "datos = json.load(open(ruta)) if os.path.exists(ruta) else {}\n"
        "nombre = sys.argv[sys.argv.index('subscribe') + 1]\n"
        "datos[nombre] = {'secret': 'nuevo-' + str(len(datos))}\n"
        "json.dump(datos, open(ruta, 'w'))\n"
        "open(os.environ['DIR_PERFIL'] + '/llamadas', 'a').write(nombre + '\\n')\n")
    hermes.chmod(0o755)
    guion = (f"set -euo pipefail\nnota() {{ echo \"$*\"; }}\nHERMES={hermes}\nPERFIL=p\n"
             f"DIR_PERFIL={tmp_path}\nexport DIR_PERFIL\n{funcion}\n"
             "ruta_webhook chat-app 'Chat de la app Secre' 'chat-app {seq}'\n"
             "ruta_webhook chat-app 'Chat de la app Secre' 'chat-app {seq}'\n")
    salida = subprocess.run(["bash", "-c", guion], capture_output=True, text=True,
                            env={**os.environ, "DIR_PERFIL": str(tmp_path)})
    assert salida.returncode == 0, salida.stderr
    assert (tmp_path / "llamadas").read_text() == "chat-app\n"
    assert json.loads((tmp_path / "webhook_subscriptions.json").read_text())["chat-app"]
    assert oct((tmp_path / "webhook_subscriptions.json").stat().st_mode & 0o777) == "0o600"
    assert "ruta_webhook chat-app" in script
    assert "ruta_webhook compartido" in script


def test_naru_recibe_aprobaciones_al_reiniciar_sin_telegram_aunque_falle_el_push(
        secretaria, aviso, puente, app, monkeypatch, clarify):
    from lasecre import apns
    puente.conectados = 0
    app.marcar(CHAT, "telegram")
    app.empezar_turno(CHAT, "tras-reinicio")
    avisados = []
    monkeypatch.setattr(apns, "activo_naru", lambda _: True)
    monkeypatch.setattr(apns, "avisar_naru", lambda *args: avisados.append(args) or True)
    s = aprobacion(secretaria)
    assert secretaria._avisar(s, aviso.sesion)
    assert len(avisados) == 1 and avisados[0][1] == "chat"
    # Sin push, la aprobación sigue en el diario de La secre: nada a Telegram.
    monkeypatch.setattr(apns, "avisar_naru", lambda *args: False)
    assert secretaria._avisar(aprobacion(secretaria), aviso.sesion)
    assert aviso.telegram.enviados == [] and aviso.programador.pendientes == []
    assert len(puente.de("tarjeta")) == 2


def test_naru_puede_pedir_aprobacion_sin_sesion_del_bot(secretaria, app, puente, monkeypatch):
    from lasecre import apns
    monkeypatch.setattr(apns, "activo_naru", lambda _: True)
    assert secretaria._avisar(aprobacion(secretaria), None)
    assert len(puente.de("tarjeta")) == 1


def test_sin_adaptador_telegram_naru_recibe_turno_y_respuesta(
        modulo, secretaria, app, puente, base_de_hermes, send_result):
    from test_plugin_compartido import AdaptadorVivo

    class Webhook(AdaptadorVivo):
        # El doble de Telegram usado en otros tests puede llevar los hooks de otro módulo.
        async def send(self, chat_id, content, **kwargs):
            self.enviados.append((chat_id, content))

    webhook = Webhook()
    gateway = types.SimpleNamespace(adapters={"webhook": webhook})
    registro = entrada(secretaria)
    asyncio.run(_en_el_bucle(lambda: secretaria.al_entrar(
        event=del_webhook(registro["seq"]), gateway=gateway)))
    [mensaje] = webhook.eventos
    assert mensaje.source.chat_id == "app"
    sesion = {"HERMES_SESSION_CHAT_ID": "app", "HERMES_SESSION_CHAT_TYPE": "dm"}
    n = modulo.Narracion(DUENO, leer_sesion=lambda k: sesion.get(k, ""), arrancar=False)
    n.chat_app._leer_conexiones = dict
    assert n.al_empezar_turno(turn_id="nuevo", platform="webhook", user_message="hola") == {
        "context": "[Canal: la app]"}
    asyncio.run(webhook.send("app", "Respuesta desde el webhook"))
    assert not webhook.enviados
    assert puente.de("final")[0]["texto"] == "Respuesta desde el webhook"
    sesion["HERMES_SESSION_CHAT_ID"] = "otro"
    assert n.al_empezar_turno(turn_id="ajeno", platform="webhook") is None


@pytest.mark.parametrize("tipo,plazo", [(TipoSolicitud.APROBACION, 120), (TipoSolicitud.DOSFA, 300)])
def test_push_con_sse_suspendido_y_sin_respaldo_en_telegram(
        modulo, secretaria, aviso, monkeypatch, clarify, tipo, plazo):
    from lasecre import apns
    avisos = []
    monkeypatch.setattr(apns, "activo_naru", lambda _: True)
    monkeypatch.setattr(apns, "avisar_naru", lambda *a: avisos.append(a) or True)
    monkeypatch.setattr(modulo, "secreto_chat_app", lambda: b"x"*32)
    s = secretaria.almacen.crear_solicitud(tipo, "Ensayo", DUENO, ahora_utc(), timeout_s=plazo,
        accion=Accion.ENVIAR if tipo == TipoSolicitud.APROBACION else None)
    assert secretaria._avisar(s, aviso.sesion)
    assert len(avisos) == 1
    assert aviso.programador.pendientes == [] and aviso.telegram.enviados == []


def test_un_dato_recuperable_sigue_pendiente_aunque_no_salga_el_push(
        modulo, secretaria, aviso, puente, monkeypatch, clarify):
    """Con la clave de La secre, la cajita se recupera al reabrir la app."""
    from lasecre import apns
    puente.conectados = 0
    monkeypatch.setattr(apns, "activo_naru", lambda _: True)
    monkeypatch.setattr(apns, "avisar_naru", lambda *a: False)
    monkeypatch.setattr(modulo, "secreto_chat_app", lambda: b"x"*32)
    s = secretaria.almacen.crear_solicitud(TipoSolicitud.DOSFA, "Ensayo", DUENO, ahora_utc(),
                                           timeout_s=300)
    assert secretaria._avisar(s, aviso.sesion)
    [tarjeta] = puente.de("tarjeta")
    ficha = cajita.Cajitas(cajita.raiz_de(secretaria.rutas.raiz_estado)).por_id(
        tarjeta["payload"]["cajita_id"])
    assert ficha is not None and ficha.estado == "pendiente"
    assert aviso.telegram.enviados == []


def test_respuesta_con_sse_suspendido_tambien_avisa(app, pushes, telegram, monkeypatch):
    monkeypatch.setattr("lasecre.apns.activo_naru", lambda _: True)
    app.marcar(CHAT, "app")
    app.empezar_turno(CHAT, "t1")
    asyncio.run(telegram.send(CHAT, "Respuesta", metadata={"notify": True}))
    assert len(pushes.seqs) == 1


# --- «Parar» desde la app ----------------------------------------------------------------


def test_parar_conserva_lo_escrito_y_no_cuela_el_stopped_de_hermes(app, puente, telegram):
    """El `/stop` que mete la app hace que Hermes conteste «⚡ Stopped. You can
    continue this session.» por el mismo turno: ese cierre no puede sustituir lo
    que la secre ya había escrito, ni llegar en inglés."""
    app.marcar(CHAT, "app")
    app.empezar_turno(CHAT, "t1")

    async def turno():
        await telegram.send_draft(CHAT, 1, "Primer párrafo de la respuesta")
        await telegram.send_draft(CHAT, 1, "Primer párrafo de la respuesta, y un poco más")
        return await telegram.send(CHAT, "⚡ Stopped. You can continue this session.")

    assert asyncio.run(turno()).success
    assert telegram.llamadas == []
    assert [f["texto"] for f in puente.de("final")] == ["Primer párrafo de la respuesta, y un poco más"]
    assert not any("Stopped" in json.dumps(d, ensure_ascii=False) for _, d in puente.eventos)
    [nota] = puente.de("sistema")
    assert nota["texto"] == "Has parado la respuesta. Puedes seguir cuando quieras."
    # en el diario, y por tanto en la app (que ordena por `seq`): lo escrito y debajo la nota
    [final] = puente.de("final")
    assert final["seq"] < nota["seq"]
    assert final["segmento"] == "t1:1"  # el mismo segmento que los delta: misma burbuja
    assert [d["n"] for d in puente.de("delta")] == [1, 1]


def test_parar_antes_de_que_escriba_deja_solo_la_nota_en_espanol(secretaria, app, puente, telegram):
    app.marcar(CHAT, "app")
    app.empezar_turno(CHAT, "t1")

    async def turno():
        return await telegram.send(
            CHAT, "⚡ Stopped. The agent hadn't started yet — you can continue this session.")

    assert asyncio.run(turno()).success
    assert puente.de("final") == []
    [nota] = puente.de("sistema")
    assert nota["texto"] == "Has parado la respuesta. Puedes seguir cuando quieras."
    guardados = [e["tipo"] for e in chat_app.DiarioChat(secretaria.rutas.raiz_estado).historial()]
    assert "final" not in guardados and "sistema" in guardados
