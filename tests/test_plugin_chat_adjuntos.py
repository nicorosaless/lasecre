"""Los adjuntos del chat de la app entran al agente como en Telegram: `media_urls` y
`media_types` (fotos a visión, audio a STT, lo demás como documento con su ruta)."""

from __future__ import annotations

import asyncio
import enum
import sys
import types
from dataclasses import dataclass, field

import pytest

from lasecre import chat_adjuntos, chat_app
from test_plugin import clarify, modulo, secretaria  # noqa: F401 — fixtures
from test_plugin_chat_app import (  # noqa: F401 — fixtures
    UID, GatewayVivo, _en_el_bucle, app, del_webhook, puente, pushes)


@pytest.fixture
def base_con_medios(monkeypatch):
    base = types.ModuleType("gateway.platforms.base")

    class MessageType(enum.Enum):
        TEXT = "text"
        PHOTO = "photo"
        VOICE = "voice"
        DOCUMENT = "document"

    @dataclass
    class MessageEvent:
        text: str
        message_type: MessageType = MessageType.TEXT
        source: object = None
        message_id: str | None = None
        media_urls: list = field(default_factory=list)
        media_types: list = field(default_factory=list)

    base.MessageType, base.MessageEvent = MessageType, MessageEvent
    monkeypatch.setitem(sys.modules, "gateway.platforms.base", base)
    return base


def meter(secretaria, texto, ficheros):
    raiz = secretaria.rutas.raiz_estado
    almacen = chat_adjuntos.Adjuntos(raiz)
    fichas = [almacen.guardar(n, t, b"123") for n, t in ficheros]
    registro, _ = chat_app.DiarioChat(raiz).registrar_entrada(UID, texto, adjuntos=fichas)
    gateway = GatewayVivo()
    asyncio.run(_en_el_bucle(
        lambda: secretaria.al_entrar(event=del_webhook(registro["seq"]), gateway=gateway)))
    [evento] = gateway.adaptador.eventos
    return evento, [almacen.resolver(f["id"]) for f in fichas]


@pytest.mark.parametrize("ficheros,tipo", [
    ([("foto.jpg", "image/jpeg")], "PHOTO"),
    ([("foto.jpg", "image/jpeg"), ("apuntes.pdf", "application/pdf")], "PHOTO"),
    ([("nota.m4a", "audio/m4a")], "VOICE"),
    ([("apuntes.pdf", "application/pdf")], "DOCUMENT"),
    ([("datos.zip", "application/zip"), ("nota.m4a", "audio/m4a")], "DOCUMENT"),
])
def test_los_adjuntos_van_como_medios(secretaria, app, base_con_medios, ficheros, tipo):
    evento, fichas = meter(secretaria, "mira esto", ficheros)
    assert evento.message_type == getattr(base_con_medios.MessageType, tipo)
    assert evento.media_urls == [str(f["ruta"]) for f in fichas]
    assert evento.media_types == [t for _, t in ficheros]
    assert evento.text.startswith("mira esto")


def test_sin_adjuntos_sigue_siendo_texto(secretaria, app, base_con_medios):
    evento, _ = meter(secretaria, "hola", [])
    assert evento.message_type == base_con_medios.MessageType.TEXT
    assert evento.media_urls == []


def test_un_adjunto_borrado_no_se_mete(secretaria, app, base_con_medios):
    import shutil

    raiz = secretaria.rutas.raiz_estado
    ficha = chat_adjuntos.Adjuntos(raiz).guardar("a.pdf", "application/pdf", b"1")
    shutil.rmtree(chat_adjuntos.Adjuntos(raiz).carpeta / ficha["id"])
    registro, _ = chat_app.DiarioChat(raiz).registrar_entrada(UID, "x", adjuntos=[ficha])
    gateway = GatewayVivo()
    asyncio.run(_en_el_bucle(
        lambda: secretaria.al_entrar(event=del_webhook(registro["seq"]), gateway=gateway)))
    [evento] = gateway.adaptador.eventos
    assert evento.message_type == base_con_medios.MessageType.TEXT
