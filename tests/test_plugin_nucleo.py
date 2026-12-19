"""El plugin en una instancia nueva: sin Telegram y sin propietario.

En la caja de la persona el chat de la app entra en la sesión DM de Telegram
(`test_plugin_chat_app.py`). En una máquina limpia no hay bot ni id de
Telegram: lo escrito en la app entra por el adapter del webhook, en un chat
fijo (`CHAT_APP_SIN_TELEGRAM`), y lo que el gateway contesta ahí va a la app
por los mismos envoltorios (`delta`/`final` a `/interno/chat/evento`).
"""
from __future__ import annotations

import asyncio
import enum
import types

import pytest

from test_plugin import Ctx, Fuente, Evento, clarify, modulo  # noqa: F401 — fixtures
from test_plugin_chat_app import (  # noqa: F401 — fixtures
    UID,
    Puente,
    _en_el_bucle,
    del_webhook,
    send_result,
)
from test_plugin_compartido import base_de_hermes  # noqa: F401

from lasecre import cajita, chat_app, instancia
from lasecre.almacen import EstadoSolicitud, TipoSolicitud
from lasecre.permisos import Accion
from lasecre.rutas import Rutas
from lasecre.servicio import ahora_utc


def clase_webhook():
    """El adapter del webhook de Hermes: `send` solo apunta en el log y no sabe
    editar (el `edit_message` de la base). Una clase nueva por prueba: el
    envoltorio va a la clase."""

    class AdaptadorWebhook:
        def __init__(self):
            self.enviados: list = []
            self.eventos: list = []

        async def send(self, chat_id, content, reply_to=None, metadata=None):
            self.enviados.append((chat_id, content, metadata))
            return types.SimpleNamespace(success=True, message_id=None)

        async def edit_message(self, chat_id, message_id, content, *, finalize=False,
                               metadata=None):
            self.enviados.append((chat_id, content, {"edit": True}))
            return types.SimpleNamespace(success=False, message_id=None)

        def build_source(self, **campos):
            return types.SimpleNamespace(**campos)

        async def handle_message(self, evento):
            self.eventos.append(evento)

    return AdaptadorWebhook


class Plataforma(enum.Enum):
    WEBHOOK = "webhook"


class GatewaySinTelegram:
    def __init__(self):
        # Como Hermes: las claves son `Platform`, un Enum.
        self.adapters = {Plataforma.WEBHOOK: clase_webhook()()}

    @property
    def adaptador(self):
        return next(iter(self.adapters.values()))


@pytest.fixture
def sin_dueno(modulo, tmp_path, clarify):  # noqa: F811
    s = modulo.Secretaria(propietario=0,
                          rutas=Rutas(raiz_estado=tmp_path / "estado"))
    try:
        yield s
    finally:
        s.almacen.cerrar()


@pytest.fixture
def app(modulo, sin_dueno, monkeypatch):  # noqa: F811
    puente = Puente()
    canal = modulo.CanalApp(sin_dueno.rutas.raiz_estado, publicar=puente,
                            push=lambda seq: True, lanzar=lambda tarea: tarea())
    canal.puente = puente
    sin_dueno.app = canal
    monkeypatch.setattr(modulo, "_APP", canal)
    return canal


def test_sin_telegram_el_mensaje_de_la_app_entra_por_el_webhook(
        modulo, sin_dueno, app, base_de_hermes, send_result):  # noqa: F811
    registro, _ = chat_app.DiarioChat(sin_dueno.rutas.raiz_estado).registrar_entrada(
        UID, "¿Qué tengo hoy?")
    gateway = GatewaySinTelegram()
    veredicto = asyncio.run(_en_el_bucle(
        lambda: sin_dueno.al_entrar_sin_dueno(event=del_webhook(registro["seq"]),
                                              gateway=gateway)))
    assert veredicto["action"] == "skip"
    [evento] = gateway.adaptador.eventos
    chat = modulo.CHAT_APP_SIN_TELEGRAM
    assert evento.text == "¿Qué tengo hoy?"
    assert evento.source.chat_id == chat and evento.source.chat_type == "dm"
    assert app.canal(chat) == "app"
    [visto] = chat_app.DiarioChat(sin_dueno.rutas.raiz_estado).historial()
    assert visto["entregado"] is True


def test_sin_dueno_lo_que_no_es_de_la_app_pasa_sin_tocar(sin_dueno, app):
    evento = Evento("hola", Fuente(chat_id="app", user_id="app"))
    assert sin_dueno.al_entrar_sin_dueno(event=evento, gateway=GatewaySinTelegram()) is None


def test_la_respuesta_en_el_chat_del_webhook_va_a_la_app(
        modulo, sin_dueno, app, base_de_hermes, send_result):  # noqa: F811
    registro, _ = chat_app.DiarioChat(sin_dueno.rutas.raiz_estado).registrar_entrada(
        UID, "hola")
    gateway = GatewaySinTelegram()
    asyncio.run(_en_el_bucle(
        lambda: sin_dueno.al_entrar_sin_dueno(event=del_webhook(registro["seq"]),
                                              gateway=gateway)))
    adaptador = gateway.adaptador
    chat = modulo.CHAT_APP_SIN_TELEGRAM

    async def turno():
        primero = await adaptador.send(chat, "Hola", metadata={"expect_edits": True})
        await adaptador.edit_message(chat, primero.message_id, "Hola, Marta")
        await adaptador.edit_message(chat, primero.message_id, "Hola, Marta.", finalize=True)

    asyncio.run(turno())
    assert [d["texto"] for d in app.puente.de("delta")] == ["Hola", ", Marta"]
    [final] = app.puente.de("final")
    assert final["texto"] == "Hola, Marta." and final["seq"] > registro["seq"]
    assert adaptador.enviados == []  # nada al log del webhook


def test_register_sin_propietario_engancha_el_chat_de_la_app(modulo, tmp_path, monkeypatch,
                                                             clarify):  # noqa: F811
    monkeypatch.setenv("SECRETARIA_RAIZ_ESTADO", str(tmp_path / "estado"))
    monkeypatch.setenv("SECRETARIA_RAIZ_UPC", str(tmp_path / "upc"))
    for variable in ("SECRETARIA_PROPIETARIO", "TELEGRAM_ALLOWED_USERS"):
        monkeypatch.delenv(variable, raising=False)
    ctx = Ctx()
    modulo.register(ctx)
    [entrada] = ctx.hooks["pre_gateway_dispatch"]
    assert entrada.__name__ == "al_entrar_sin_dueno"


def test_el_cursor_del_streaming_por_edicion_no_llega_a_la_app(modulo, app):
    """Con `transport: edit`, Hermes edita con « ▉» al final mientras escribe."""
    chat = modulo.CHAT_APP_SIN_TELEGRAM
    app.marcar(chat, "app")
    app.delta(chat, "Naru a ▉")
    app.delta(chat, "Naru aquí. Hoy ▉")
    app.delta(chat, "Naru aquí. Hoy tienes: Dentista ▉")
    assert "".join(d["texto"] for d in app.puente.de("delta")) == "Naru aquí. Hoy tienes: Dentista"


# --- una sola conversación en la app (instancia nueva) ------------------------


def test_la_sesion_del_chat_de_la_app_no_se_cierra_al_acabar_el_turno(modulo):
    """El webhook de Hermes cierra su sesión al acabar cada ejecución
    (`on_processing_complete`): con el chat fijo de la app, cada mensaje
    empezaba una sesión nueva y el modelo no recordaba el anterior."""
    clase = clase_webhook()
    cerradas = []

    async def on_processing_complete(self, event, outcome):
        cerradas.append(event.source.chat_id)

    clase.on_processing_complete = on_processing_complete
    modulo._envolver_hacia_app(clase)
    adaptador = clase()
    de_la_app = types.SimpleNamespace(source=types.SimpleNamespace(
        chat_id=modulo.CHAT_APP_SIN_TELEGRAM))
    de_otra_ruta = types.SimpleNamespace(source=types.SimpleNamespace(chat_id="webhook:gh:1"))
    asyncio.run(adaptador.on_processing_complete(de_la_app, "ok"))
    asyncio.run(adaptador.on_processing_complete(de_otra_ruta, "ok"))
    assert cerradas == ["webhook:gh:1"]


def test_el_final_y_los_deltas_de_la_app_no_empiezan_con_lineas_en_blanco(modulo, app):
    """Tras una herramienta, Hermes separa el texto nuevo con «\\n\\n»."""
    chat = modulo.CHAT_APP_SIN_TELEGRAM
    app.marcar(chat, "app")
    app.delta(chat, "\n\nNaru")
    app.delta(chat, "\n\nNaru aquí.")
    app.final(chat, "\n\nNaru aquí.\n\n  Hoy tienes: Dentista.")
    assert [d["texto"] for d in app.puente.de("delta")] == ["Naru", " aquí."]
    [final] = app.puente.de("final")
    assert final["texto"] == "Naru aquí.\n\n  Hoy tienes: Dentista."


def test_sin_propietario_en_una_instancia_nueva_no_es_un_error(modulo, tmp_path, monkeypatch,
                                                               clarify, caplog):  # noqa: F811
    """Con `instancia.toml`, no tener Telegram es lo normal: `info`, no `error`."""
    from lasecre import instancia

    estado = tmp_path / "estado"
    instancia.cambiar(estado, modulos=[])
    monkeypatch.setenv("SECRETARIA_RAIZ_ESTADO", str(estado))
    monkeypatch.setenv("SECRETARIA_RAIZ_UPC", str(tmp_path / "upc"))
    for variable in ("SECRETARIA_PROPIETARIO", "TELEGRAM_ALLOWED_USERS"):
        monkeypatch.delenv(variable, raising=False)
    caplog.set_level("INFO")
    modulo.register(Ctx())
    assert not [r for r in caplog.records if r.levelname == "ERROR" and "propietario" in r.message]
    assert any("sin telegram" in r.message.lower() for r in caplog.records)


# --- aprobaciones y datos en la app (instancia nueva) --------------------------
#
# Sin Telegram el dueño es la app (`instancia.PROPIETARIO_APP`): el vigilante
# lleva cada solicitud a la app como tarjeta y nada intenta Telegram.


class _Prohibido:
    def __init__(self):
        self.llamadas: list = []

    def __call__(self, *args, **kwargs):
        self.llamadas.append(args)
        raise AssertionError("una instancia sin Telegram no toca Telegram")


@pytest.fixture
def app_sola(modulo, tmp_path, clarify, monkeypatch):  # noqa: F811
    s = modulo.Secretaria(propietario=instancia.PROPIETARIO_APP, sin_telegram=True,
                          rutas=Rutas(raiz_estado=tmp_path / "estado"))
    puente = Puente()
    canal = modulo.CanalApp(s.rutas.raiz_estado, publicar=puente, push=lambda seq: True,
                            lanzar=lambda tarea: tarea())
    canal.puente = puente
    s.app = canal
    monkeypatch.setattr(modulo, "_APP", canal)
    s.prohibido = _Prohibido()
    s.repartidor = s.prohibido
    s._avisar_en_telegram = s.prohibido
    s._enviar = s.prohibido
    s.programados = []
    s.programar = lambda segundos, tarea: s.programados.append(segundos)
    try:
        yield s
    finally:
        s.almacen.cerrar()


def _aprobacion(s):
    return s.almacen.crear_solicitud(
        TipoSolicitud.APROBACION, Accion.IRREVERSIBLE.value, instancia.PROPIETARIO_APP,
        ahora_utc(), timeout_s=900, detalle="Crear «Reunión» mañana a las 10:00",
        accion=Accion.IRREVERSIBLE)


def test_la_aprobacion_de_una_instancia_va_a_la_app_sin_sesion_ni_telegram(
        modulo, app_sola, clarify):  # noqa: F811
    s = _aprobacion(app_sola)
    assert app_sola._avisar(s, None) is not None
    [tarjeta] = app_sola.app.puente.de("tarjeta")
    assert tarjeta["payload"]["clase"] == "aprobacion"
    assert tarjeta["payload"]["solicitud_id"] == s.id
    assert tarjeta["payload"]["irreversible"] is True
    assert app_sola.programados == []  # ni respaldo a Telegram
    assert not clarify.registrados  # ni clarify que se trague el chat del webhook
    assert app_sola.prohibido.llamadas == []


def test_sin_la_app_conectada_la_tarjeta_queda_en_el_diario_y_no_va_a_telegram(
        app_sola):
    app_sola.app.puente.conectados = 0
    s = _aprobacion(app_sola)
    assert app_sola._avisar(s, None) is not None
    [visto] = chat_app.DiarioChat(app_sola.rutas.raiz_estado).historial()
    assert visto["tipo"] == "tarjeta"
    assert app_sola.prohibido.llamadas == []


def test_si_el_puente_cae_el_vigilante_lo_reintenta_sin_telegram(app_sola):
    app_sola.app.puente.cae = True
    s = _aprobacion(app_sola)
    assert app_sola._avisar(s, None) is None
    assert app_sola.prohibido.llamadas == []


def test_un_dato_de_una_instancia_va_a_la_app_con_su_cajita(app_sola):
    s = app_sola.almacen.crear_solicitud(TipoSolicitud.DOSFA, "Código del banco",
                                         instancia.PROPIETARIO_APP, ahora_utc(), timeout_s=300)
    assert app_sola._avisar(s, None) is not None
    [secreto] = app_sola.app.puente.de("secreto")
    assert cajita.token_valido(secreto["token"])
    [tarjeta] = app_sola.app.puente.de("tarjeta")
    assert tarjeta["payload"]["clase"] == "necesito"
    assert app_sola.prohibido.llamadas == []


def test_un_dato_sin_la_app_conectada_se_reintenta(app_sola):
    """El token solo viaja por el bus: sin nadie conectado no lo vería nadie."""
    app_sola.app.puente.conectados = 0
    s = app_sola.almacen.crear_solicitud(TipoSolicitud.DOSFA, "Código del banco",
                                         instancia.PROPIETARIO_APP, ahora_utc(), timeout_s=300)
    assert app_sola._avisar(s, None) is None


def test_cerrar_una_espera_de_la_app_no_toca_las_tarjetas_de_telegram(app_sola):
    s = _aprobacion(app_sola)
    app_sola.almacen.resolver_si_viva(s.id, EstadoSolicitud.CONCEDIDA, ahora_utc())
    app_sola._cerrar(app_sola.almacen.solicitud(s.id), None)
    assert app_sola.prohibido.llamadas == []


def test_el_mensaje_de_la_app_anota_la_sesion_con_el_propietario_de_la_app(
        modulo, app_sola, base_de_hermes, send_result):  # noqa: F811
    registro, _ = chat_app.DiarioChat(app_sola.rutas.raiz_estado).registrar_entrada(
        UID, "crea un evento mañana a las 10")
    asyncio.run(_en_el_bucle(
        lambda: app_sola.al_entrar_sin_dueno(event=del_webhook(registro["seq"]),
                                             gateway=GatewaySinTelegram())))
    sesion = app_sola.almacen.sesion()
    assert sesion.chat_id == modulo.CHAT_APP_SIN_TELEGRAM
    assert sesion.propietario == instancia.PROPIETARIO_APP


def test_register_en_una_instancia_arranca_el_vigilante_sin_avisos_de_salud(
        modulo, tmp_path, monkeypatch, clarify):  # noqa: F811
    estado = tmp_path / "estado"
    instancia.cambiar(estado, modulos=[])
    monkeypatch.setenv("SECRETARIA_RAIZ_ESTADO", str(estado))
    monkeypatch.setenv("SECRETARIA_RAIZ_UPC", str(tmp_path / "upc"))
    for variable in ("SECRETARIA_PROPIETARIO", "TELEGRAM_ALLOWED_USERS"):
        monkeypatch.delenv(variable, raising=False)
    creadas = []

    class Vista(modulo.Secretaria):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            creadas.append(self)

    monkeypatch.setattr(modulo, "Secretaria", Vista)
    monkeypatch.setattr(modulo.Vigilante, "arrancar", lambda self: creadas.append("arranca"))
    ctx = Ctx()
    modulo.register(ctx)
    [secretaria_, arranca] = creadas
    assert arranca == "arranca"
    assert secretaria_.sin_telegram is True
    assert secretaria_.interceptor.propietario == instancia.PROPIETARIO_APP
    assert secretaria_.vigilante.avisar_salud is None
    [entrada] = ctx.hooks["pre_gateway_dispatch"]
    assert entrada.__name__ == "al_entrar_sin_dueno"


def test_register_en_la_caja_de_dueno_sin_propietario_no_arranca_el_vigilante(
        modulo, tmp_path, monkeypatch, clarify):  # noqa: F811
    monkeypatch.setenv("SECRETARIA_RAIZ_ESTADO", str(tmp_path / "estado"))
    monkeypatch.setenv("SECRETARIA_RAIZ_UPC", str(tmp_path / "upc"))
    for variable in ("SECRETARIA_PROPIETARIO", "TELEGRAM_ALLOWED_USERS"):
        monkeypatch.delenv(variable, raising=False)
    arrancados = []
    monkeypatch.setattr(modulo.Vigilante, "arrancar", lambda self: arrancados.append(self))
    modulo.register(Ctx())
    assert arrancados == []


def test_sin_telegram_naru_recibe_push_de_verificacion_sin_sse(modulo, app_sola, monkeypatch):
    avisos = []
    monkeypatch.setattr("lasecre.apns.activo_naru", lambda _: True)
    monkeypatch.setattr("lasecre.apns.avisar_naru", lambda *a: avisos.append(a) or True)
    monkeypatch.setattr(modulo, "secreto_chat_app", lambda: b"x"*32)
    app_sola.app.puente.conectados = 0
    s = app_sola.almacen.crear_solicitud(TipoSolicitud.DOSFA, "Banco",
                                        instancia.PROPIETARIO_APP, ahora_utc(), timeout_s=300)
    assert app_sola._avisar(s, None)
    assert len(avisos) == 1 and not app_sola.programados
