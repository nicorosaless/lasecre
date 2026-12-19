"""El plugin del gateway, cargado como lo carga Hermes y con Hermes fingido."""
from __future__ import annotations

import enum
import json
import importlib.util
import sys
import types
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import pytest
from tests import privado
from ayudas import ClarifyGatewayFalso

from lasecre.almacen import EstadoSolicitud, TipoSolicitud
from lasecre.rutas import Rutas

RAIZ = Path(__file__).resolve().parent.parent
PLUGIN = RAIZ / "plugin" / "lasecre" / "__init__.py"
DUENO = 7
PRIVADO = {"HERMES_SESSION_CHAT_ID": str(DUENO), "HERMES_SESSION_CHAT_TYPE": "dm"}
CODIGO = "314159"


# --- dobles de Hermes -----------------------------------------------------


@dataclass
class Fuente:
    chat_id: str = "42"
    user_id: str = str(DUENO)
    chat_type: str = "dm"
    platform: object = None
    thread_id: str | None = None


class Tipo(enum.Enum):
    TEXT = "text"
    PHOTO = "photo"
    VOICE = "voice"


@dataclass
class Evento:
    text: str
    source: Fuente = field(default_factory=Fuente)
    message_type: Tipo = Tipo.TEXT
    media_types: list[str] = field(default_factory=list)
    reply_to_text: str | None = None
    message_id: str | None = "501"


class Adaptador:
    def __init__(self):
        self.enviados: list[tuple[str, str]] = []

    def send(self, chat_id, texto, reply_to=None, metadata=None):
        self.enviados.append((chat_id, texto))


class AdaptadorAsync:
    """Como el de Hermes: `send` y `delete_message` son corrutinas."""

    def __init__(self):
        self.enviados: list[tuple[str, str, dict | None]] = []
        self.borrados: list[tuple[str, str]] = []

    async def send(self, chat_id, content, reply_to=None, metadata=None):
        self.enviados.append((chat_id, content, metadata))
        return types.SimpleNamespace(success=True, message_id="900")

    async def delete_message(self, chat_id, message_id):
        self.borrados.append((chat_id, message_id))
        return True


class GatewayAsync:
    def __init__(self):
        self.adapters = {"telegram": AdaptadorAsync()}


class Gateway:
    def __init__(self):
        self.adapters = {"telegram": Adaptador()}


class Ctx:
    def __init__(self):
        self.hooks: dict[str, object] = {}
        self.comandos: dict[str, object] = {}

    def register_hook(self, nombre, callback):
        # Como Hermes: varios callbacks por hook, en orden de registro.
        self.hooks.setdefault(nombre, []).append(callback)

    def register_middleware(self, tipo, callback):
        self.hooks.setdefault(f"middleware:{tipo}", []).append(callback)

    def register_command(self, nombre, handler, description="", args_hint=""):
        self.comandos[nombre] = handler


class ClarifyFalso(types.ModuleType, ClarifyGatewayFalso):
    """El doble realista de `ayudas`, envuelto como módulo importable."""

    def __init__(self):
        types.ModuleType.__init__(self, "tools.clarify_gateway")
        ClarifyGatewayFalso.__init__(self)


@pytest.fixture
def clarify(monkeypatch):
    modulo = ClarifyFalso()
    paquete = types.ModuleType("tools")
    paquete.clarify_gateway = modulo
    monkeypatch.setitem(sys.modules, "tools", paquete)
    monkeypatch.setitem(sys.modules, "tools.clarify_gateway", modulo)
    return modulo


@pytest.fixture
def modulo():
    """Carga `plugin/lasecre/__init__.py` por ruta, como el loader."""
    spec = importlib.util.spec_from_file_location("secretaria_upc_plugin", PLUGIN)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def secretaria(modulo, tmp_path, clarify):
    rutas = Rutas(raiz_estado=tmp_path / "estado")
    s = modulo.Secretaria(propietario=DUENO, rutas=rutas)
    try:
        yield s
    finally:
        s.almacen.cerrar()


# --- registro -------------------------------------------------------------


def test_register_engancha_el_hook_y_los_comandos(modulo, tmp_path, monkeypatch, clarify):
    monkeypatch.setenv("SECRETARIA_RAIZ_ESTADO", str(tmp_path / "estado"))
    monkeypatch.setenv("SECRETARIA_RAIZ_UPC", str(tmp_path / "upc"))
    monkeypatch.setenv("SECRETARIA_PROPIETARIO", str(DUENO))
    ctx = Ctx()
    modulo.register(ctx)
    assert "pre_gateway_dispatch" in ctx.hooks
    assert set(ctx.comandos) == {"estado", "parar", "modelo", "sesiones", "box", "cuotas", "avisos"}


def test_register_bloquea_una_herramienta_cambiada_por_otra_parecida(modulo, tmp_path, monkeypatch, clarify):
    """Lo que hace Hermes con una tool que no está a la vista (bench, el martes 15 de
    diciembre de 2026): `post_api_request` ve el nombre pedido y luego `pre_tool_call`
    recibe el «reparado». El primer `pre_tool_call` lo bloquea."""
    from types import SimpleNamespace as NS

    monkeypatch.setenv("SECRETARIA_RAIZ_ESTADO", str(tmp_path / "estado"))
    monkeypatch.setenv("SECRETARIA_RAIZ_UPC", str(tmp_path / "upc"))
    ctx = Ctx()
    modulo.register(ctx)
    guarda = ctx.hooks["pre_tool_call"][1].__self__
    assert type(guarda).__name__ == "GuardaNombreExacto"
    assert guarda.tras_llamada_al_modelo in ctx.hooks["post_api_request"]
    mensaje = NS(tool_calls=[NS(id="call_1", function=NS(name="mcp__secretaria__todoist_borrar",
                                                         arguments='{"tarea_id": "t0pan"}'))])
    guarda.tras_llamada_al_modelo(session_id="s1", assistant_message=mensaje)
    bloqueo = guarda.revisar(tool_name="mcp__secretaria__todoist_crear", args={"tarea_id": "t0pan"},
                             session_id="s1", tool_call_id="call_1")
    assert bloqueo["action"] == "block" and "todoist_borrar" in bloqueo["message"]
    assert guarda.revisar(tool_name="mcp__secretaria__todoist_borrar", session_id="s1",
                          tool_call_id="call_1") is None


def test_el_comando_no_se_llama_stop_porque_ya_existe(modulo, tmp_path, monkeypatch, clarify):
    # `register_command` rechaza colisiones con COMMAND_REGISTRY, y /stop está
    # ahí con busy_policy interrupt_then_dispatch.
    monkeypatch.setenv("SECRETARIA_RAIZ_ESTADO", str(tmp_path / "estado"))
    monkeypatch.setenv("SECRETARIA_RAIZ_UPC", str(tmp_path / "upc"))
    ctx = Ctx()
    modulo.register(ctx)
    assert "stop" not in ctx.comandos


def test_el_propietario_sale_de_telegram_allowed_users(modulo, monkeypatch):
    monkeypatch.delenv("SECRETARIA_PROPIETARIO", raising=False)
    monkeypatch.setenv("TELEGRAM_ALLOWED_USERS", "7,9")
    assert modulo._propietario() == DUENO


# --- intercept ------------------------------------------------------------


def dosfa(secretaria, timeout_s=300):
    from lasecre.servicio import ahora_utc

    return secretaria.almacen.crear_solicitud(
        TipoSolicitud.DOSFA, "Raco", DUENO, ahora_utc(), timeout_s=timeout_s
    )


def test_un_mensaje_normal_no_se_toca(secretaria):
    assert secretaria.al_entrar(event=Evento("hola"), gateway=Gateway()) is None


def test_el_codigo_del_dueno_se_traga(secretaria, clarify):
    solicitud = dosfa(secretaria)
    respuesta = secretaria.al_entrar(event=Evento(CODIGO), gateway=Gateway())
    assert respuesta["action"] == "skip"
    assert secretaria.interceptor.buzon.recoger(solicitud.id).revelar() == CODIGO


class AppViva:
    """El canal de La secre con el iPhone conectado: apunta lo que publica."""

    def __init__(self):
        self.tarjetas, self.secretos = [], []

    def marcar(self, chat, canal):
        pass

    def tarjeta(self, chat, payload, uid):
        self.tarjetas.append((chat, payload))
        return {"ok": True, "conectados": 1}

    def secreto(self, chat, datos):
        self.secretos.append((chat, datos))
        return {"ok": True, "conectados": 1}


@pytest.fixture
def app_viva(secretaria):
    secretaria.app = AppViva()
    return secretaria.app


def test_al_tragarse_el_codigo_se_resuelve_el_clarify_con_ok(secretaria, clarify, app_viva):
    secretaria.al_entrar(event=Evento("hola"), gateway=Gateway())
    dosfa(secretaria)
    secretaria.vigilante.paso()  # es quien registra el clarify
    secretaria.al_entrar(event=Evento(CODIGO), gateway=Gateway())
    assert clarify.resueltos and clarify.resueltos[-1][1] == "OK"


def test_el_codigo_de_un_tercero_no_se_traga(secretaria):
    dosfa(secretaria)
    evento = Evento(CODIGO, Fuente(user_id="99"))
    assert secretaria.al_entrar(event=evento, gateway=Gateway()) is None


def test_la_sesion_del_dueno_se_recuerda_en_cada_mensaje(secretaria):
    secretaria.al_entrar(event=Evento("hola"), gateway=Gateway())
    sesion = secretaria.almacen.sesion()
    assert sesion.chat_id == "42"
    assert sesion.propietario == DUENO


def test_una_foto_sin_texto_no_llega_como_que_ves_en_esta_imagen(secretaria):
    # Sin reescribir, Hermes pone «What do you see in this image?» y la secre
    # describe la foto que la persona mandó para que la editara (2026-10-09).
    from lasecre.adjuntos import TEXTO_FOTO_SIN_PIE

    foto = Evento("", message_type=Tipo.PHOTO, media_types=["image/jpeg"])
    respuesta = secretaria.al_entrar(event=foto, gateway=Gateway())
    assert respuesta == {"action": "rewrite", "text": TEXTO_FOTO_SIN_PIE}


def test_una_foto_con_texto_llega_con_su_texto(secretaria):
    foto = Evento("¿qué ves aquí?", message_type=Tipo.PHOTO, media_types=["image/jpeg"])
    assert secretaria.al_entrar(event=foto, gateway=Gateway()) is None


def test_una_nota_de_voz_sin_texto_no_se_toca(secretaria):
    voz = Evento("", message_type=Tipo.VOICE, media_types=["audio/ogg"])
    assert secretaria.al_entrar(event=voz, gateway=Gateway()) is None


def test_un_evento_roto_deja_pasar_el_mensaje(secretaria):
    assert secretaria.al_entrar(event=None, gateway=None) is None


def test_un_si_del_dueno_concede_la_aprobacion(secretaria):
    from lasecre.permisos import Accion
    from lasecre.servicio import ahora_utc

    solicitud = secretaria.almacen.crear_solicitud(
        TipoSolicitud.APROBACION, "entregar", DUENO, ahora_utc(), accion=Accion.ENTREGAR
    )
    assert secretaria.al_entrar(event=Evento("sí"), gateway=Gateway())["action"] == "skip"
    assert secretaria.almacen.solicitud(solicitud.id).estado is EstadoSolicitud.CONCEDIDA


# --- parada ---------------------------------------------------------------


def test_stop_de_hermes_corta_lo_nuestro_y_sigue_su_camino(secretaria, clarify):
    from lasecre.servicio import ahora_utc

    secretaria.almacen.crear_tarea("x", ahora_utc())
    solicitud = dosfa(secretaria)
    respuesta = secretaria.al_entrar(event=Evento("/stop"), gateway=Gateway())
    assert respuesta == {"action": "allow"}
    assert secretaria.almacen.activas() == ()
    assert secretaria.almacen.solicitud(solicitud.id).estado is EstadoSolicitud.CADUCADA


def test_parar_tambien_reconoce_nuestra_forma(secretaria):
    from lasecre.servicio import ahora_utc

    secretaria.almacen.crear_tarea("x", ahora_utc())
    secretaria.al_entrar(event=Evento("/parar"), gateway=Gateway())
    assert secretaria.almacen.activas() == ()


def test_el_stop_de_un_tercero_no_corta_nada(secretaria):
    from lasecre.servicio import ahora_utc

    secretaria.almacen.crear_tarea("x", ahora_utc())
    secretaria.al_entrar(event=Evento("/stop", Fuente(user_id="99")), gateway=Gateway())
    assert len(secretaria.almacen.activas()) == 1


def test_el_comando_parar_cuenta_lo_que_se_llevo(secretaria):
    from lasecre.servicio import ahora_utc

    secretaria.almacen.crear_tarea("x", ahora_utc())
    dosfa(secretaria)
    respuesta = secretaria.comando_parar("")
    assert "1 tarea" in respuesta and "1 espera" in respuesta


def test_estado_sin_nada_lo_dice(secretaria):
    assert secretaria.comando_estado("") == "Ahora mismo no tengo nada entre manos."


def test_estado_lista_la_tarea_y_la_espera(secretaria):
    from lasecre.servicio import ahora_utc

    secretaria.almacen.crear_tarea("matricular PAR", ahora_utc())
    dosfa(secretaria)
    salida = secretaria.comando_estado("")
    assert "• Matricular PAR (" in salida
    assert "(espero un código)" in salida and "·" not in salida


# --- aviso ----------------------------------------------------------------


def test_el_aviso_va_a_la_secre_no_a_telegram_y_registra_el_clarify(secretaria, clarify,
                                                                   app_viva):
    """19-12-2026: el aviso de una espera sale solo por La secre. Si
    nació en Telegram, contestar allí sigue valiendo (el clarify)."""
    gateway = Gateway()
    secretaria.al_entrar(event=Evento("hola"), gateway=gateway)
    solicitud = dosfa(secretaria)
    avisadas = secretaria.vigilante.paso()
    assert avisadas == (solicitud.id,)
    assert gateway.adapters["telegram"].enviados == []
    [(_, payload)] = app_viva.tarjetas
    assert payload["solicitud_id"] == solicitud.id and "Para Raco" in payload["texto"]
    assert clarify.registrados[-1][1] == secretaria.almacen.sesion().session_key


class BotDeTarjetas:
    def __init__(self, falla=False):
        self.tarjetas = []
        self.falla = falla

    def enviar_tarjeta(self, texto, teclado, silencioso=False, html=True):
        if self.falla:
            raise RuntimeError("Bot API caída")
        self.tarjetas.append((texto, teclado))
        return 99


def test_sin_la_secre_una_espera_no_va_a_telegram(secretaria, clarify, modulo, monkeypatch):
    """Sin La secre no hay respaldo: ni el adapter ni la Bot API ni la cajita
    por Telegram, y sin aviso no se registra un clarify que se trague el chat."""
    monkeypatch.setenv("SECRETARIA_CAJITA_URL", "https://caja.test:8469")
    bot = BotDeTarjetas()
    monkeypatch.setattr(modulo, "_bot_de_estado", lambda chat, tema="": bot)
    gateway = Gateway()
    secretaria.al_entrar(event=Evento("hola"), gateway=gateway)
    dosfa(secretaria)
    assert secretaria.vigilante.paso() == ()
    assert gateway.adapters["telegram"].enviados == [] and bot.tarjetas == []
    assert not clarify.registrados


def test_sin_sesion_conocida_no_se_avisa_a_nadie(secretaria, clarify):
    dosfa(secretaria)
    assert secretaria.vigilante.paso() == ()
    assert clarify.registrados == []


# --- el clarify se cierra, o traga todo lo que venga después ---------------


def test_tras_consumir_el_codigo_la_sesion_no_tiene_clarify_pendiente(secretaria, clarify):
    """`resolve_gateway_clarify` no borra la entrada: si nadie limpia la
    sesión, el gateway absorbe todos los mensajes siguientes de la persona."""
    dosfa(secretaria)
    secretaria.vigilante.paso()  # registra el clarify
    secretaria.al_entrar(event=Evento("hola"), gateway=Gateway())
    secretaria.vigilante.paso()
    secretaria.al_entrar(event=Evento(CODIGO), gateway=Gateway())
    sesion = secretaria.almacen.sesion()
    assert clarify.get_pending_for_session(sesion.session_key) is None


def test_contestar_el_codigo_desde_otro_tema_cierra_el_clarify_del_aviso(
        modulo, secretaria, clarify, monkeypatch):
    """Revisión 2026-11-18: con los temas, cada uno es una sesión. El clarify se
    registraba en el tema donde la persona escribió por última vez y, si contestaba el
    código desde otro, se limpiaba ese otro: el primero se tragaba lo siguiente."""
    monkeypatch.setattr(modulo, "_clave_de_sesion",
                        lambda fuente, _gw: f"agent:main:telegram:dm:42:{getattr(fuente, 'tema', '')}")
    charla, avisos_ = Fuente(), Fuente()
    charla.tema, avisos_.tema = "10", "11"
    secretaria.al_entrar(event=Evento("hola", source=charla), gateway=Gateway())
    dosfa(secretaria)
    secretaria.vigilante.paso()  # registra el clarify en la sesión de 💬 Charla
    secretaria.al_entrar(event=Evento(CODIGO, source=avisos_), gateway=Gateway())
    assert not clarify.has_pending("agent:main:telegram:dm:42:10")
    assert not clarify.has_pending("agent:main:telegram:dm:42:11")


def test_el_mensaje_siguiente_al_codigo_llega_normal(secretaria, clarify):
    secretaria.al_entrar(event=Evento("hola"), gateway=Gateway())
    dosfa(secretaria)
    secretaria.vigilante.paso()
    secretaria.al_entrar(event=Evento(CODIGO), gateway=Gateway())
    assert secretaria.al_entrar(event=Evento("¿y ahora qué?"), gateway=Gateway()) is None
    assert not clarify.has_pending(secretaria.almacen.sesion().session_key)


def test_tras_una_aprobacion_tampoco_queda_clarify(secretaria, clarify):
    from lasecre.permisos import Accion
    from lasecre.servicio import ahora_utc

    secretaria.al_entrar(event=Evento("hola"), gateway=Gateway())
    secretaria.almacen.crear_solicitud(
        TipoSolicitud.APROBACION, "entregar", DUENO, ahora_utc(), accion=Accion.ENTREGAR
    )
    secretaria.vigilante.paso()
    secretaria.al_entrar(event=Evento("sí"), gateway=Gateway())
    assert not clarify.has_pending(secretaria.almacen.sesion().session_key)


def test_una_espera_que_caduca_deja_la_sesion_limpia(secretaria, clarify, app_viva):
    """Nadie contesta y la ventana vence: el clarify tiene que irse igual."""
    from lasecre.servicio import ahora_utc

    secretaria.al_entrar(event=Evento("hola"), gateway=Gateway())
    dosfa(secretaria, timeout_s=1)
    secretaria.vigilante.paso()
    sesion = secretaria.almacen.sesion()
    assert clarify.has_pending(sesion.session_key)
    from datetime import timedelta

    despues = ahora_utc() + timedelta(seconds=5)
    secretaria.almacen.caducar(despues)
    secretaria.vigilante.reloj = lambda: despues
    secretaria.vigilante.paso()
    assert not clarify.has_pending(sesion.session_key)


def test_un_stop_limpia_los_clarify_de_la_sesion(secretaria, clarify):
    secretaria.al_entrar(event=Evento("hola"), gateway=Gateway())
    dosfa(secretaria)
    secretaria.vigilante.paso()
    secretaria.al_entrar(event=Evento("/stop"), gateway=Gateway())
    assert not clarify.has_pending(secretaria.almacen.sesion().session_key)


# --- el hook falla cerrado aunque reviente antes del intercept -------------


def test_si_recordar_la_sesion_falla_el_codigo_no_pasa(secretaria, monkeypatch):
    """`recordar` es una escritura en SQLite y va ANTES de `procesar`. Un
    'database is locked' hacía que el hook devolviera None y el código
    siguiera hasta el LLM."""
    dosfa(secretaria)

    def revienta(*_a, **_k):
        raise RuntimeError("database is locked")

    monkeypatch.setattr(secretaria.interceptor, "recordar", revienta)
    respuesta = secretaria.al_entrar(event=Evento(CODIGO), gateway=Gateway())
    assert respuesta is not None and respuesta["action"] == "skip"


def test_si_recordar_falla_un_mensaje_normal_sigue_pasando(secretaria, monkeypatch):
    """Fallar cerrado es solo para los seis dígitos: lo demás no se pierde."""

    def revienta(*_a, **_k):
        raise RuntimeError("database is locked")

    monkeypatch.setattr(secretaria.interceptor, "recordar", revienta)
    assert secretaria.al_entrar(event=Evento("hola"), gateway=Gateway()) is None


def test_si_recordar_falla_el_intercept_sigue_corriendo(secretaria, monkeypatch):
    """Un fallo al anotar la sesión no puede impedir consumir el código: el
    veredicto tiene que venir de `procesar`, no del except."""
    solicitud = dosfa(secretaria)

    def revienta(*_a, **_k):
        raise RuntimeError("database is locked")

    monkeypatch.setattr(secretaria.interceptor, "recordar", revienta)
    secretaria.al_entrar(event=Evento(CODIGO), gateway=Gateway())
    assert secretaria.interceptor.buzon.recoger(solicitud.id).revelar() == CODIGO


def test_si_todo_revienta_los_seis_digitos_se_tragan_igual(secretaria, monkeypatch):
    def revienta(*_a, **_k):
        raise RuntimeError("todo mal")

    monkeypatch.setattr(secretaria.interceptor, "recordar", revienta)
    monkeypatch.setattr(secretaria.interceptor, "procesar", revienta)
    respuesta = secretaria.al_entrar(event=Evento(f"toma {CODIGO}"), gateway=Gateway())
    assert respuesta["action"] == "skip"
    assert CODIGO not in respuesta["reason"]


def test_si_todo_revienta_un_codigo_de_cinco_cifras_tambien_se_traga(secretaria, monkeypatch):
    def revienta(*_a, **_k):
        raise RuntimeError("todo mal")

    monkeypatch.setattr(secretaria.interceptor, "procesar", revienta)
    respuesta = secretaria.al_entrar(event=Evento("54321"), gateway=Gateway())
    assert respuesta["action"] == "skip"


# --- pedir_dato: el aviso sale de verdad y el código no se queda en el chat ----


@pytest.fixture
def lazo():
    """El bucle del gateway, en su hilo, como en Hermes."""
    import asyncio
    import threading

    bucle = asyncio.new_event_loop()
    hilo = threading.Thread(target=bucle.run_forever, daemon=True)
    hilo.start()
    yield bucle
    bucle.call_soon_threadsafe(bucle.stop)
    hilo.join(5)
    bucle.close()


def _en_el_lazo(lazo, funcion):
    import asyncio

    async def dentro():
        resultado = funcion()
        await asyncio.sleep(0.05)  # que corran las tareas que dejó el hook
        return resultado

    return asyncio.run_coroutine_threadsafe(dentro(), lazo).result(5)


def test_el_codigo_de_dueno_se_borra_del_chat(secretaria, clarify, lazo):
    gateway = GatewayAsync()
    solicitud = dosfa(secretaria)
    respuesta = _en_el_lazo(lazo, lambda: secretaria.al_entrar(
        event=Evento("54321", message_id="777"), gateway=gateway))
    assert respuesta["action"] == "skip"
    assert gateway.adapters["telegram"].borrados == [("42", "777")]
    assert secretaria.interceptor.buzon.recoger(solicitud.id).revelar() == "54321"


def test_un_codigo_ambiguo_se_borra_y_se_pide_otra_vez_en_el_mismo_tema(secretaria, clarify, lazo):
    gateway = GatewayAsync()
    dosfa(secretaria)
    respuesta = _en_el_lazo(lazo, lambda: secretaria.al_entrar(
        event=Evento("12345 o 67890", message_id="778", source=Fuente(thread_id="11")),
        gateway=gateway))
    assert respuesta["action"] == "skip"
    assert gateway.adapters["telegram"].borrados == [("42", "778")]
    respuestas = [e for e in gateway.adapters["telegram"].enviados if "Veo más de un número" in e[1]]
    assert respuestas and respuestas[0][2]["thread_id"] == "11"
    assert "12345" not in respuestas[0][1]


def test_un_fallo_despues_del_veredicto_no_abre_el_hook(secretaria, clarify, monkeypatch):
    solicitud = dosfa(secretaria)

    def revienta():
        raise RuntimeError("database is locked")

    monkeypatch.setattr(secretaria.almacen, "sesion", revienta)
    respuesta = secretaria.al_entrar(event=Evento("54321"), gateway=Gateway())
    assert respuesta["action"] == "skip"
    assert secretaria.interceptor.buzon.recoger(solicitud.id).revelar() == "54321"


def test_un_veredicto_de_fallo_no_cierra_el_clarify_de_la_ventana(secretaria, clarify, monkeypatch):
    secretaria.al_entrar(event=Evento("hola"), gateway=Gateway())
    dosfa(secretaria)
    secretaria.vigilante.paso()  # registra el clarify

    def revienta(*_a, **_k):
        raise RuntimeError("todo mal")

    monkeypatch.setattr(secretaria.interceptor.almacen, "pendientes", revienta)
    respuesta = secretaria.al_entrar(event=Evento("54321"), gateway=Gateway())
    assert respuesta["action"] == "skip"
    assert clarify.resueltos == []


def test_se_borran_todos_los_mensajes_que_hermes_junto(modulo, secretaria, clarify, lazo):
    """Hermes junta mensajes seguidos en el primero: «el código es» + «54321»."""
    class AdaptadorConLotes(AdaptadorAsync):
        def __init__(self):
            super().__init__()
            self._pending_text_batches = {}

        def _text_batch_key(self, event):
            return "k"

        def _enqueue_text_event(self, event):
            existente = self._pending_text_batches.get("k")
            if existente is None:
                self._pending_text_batches["k"] = event
            else:
                existente.text = f"{existente.text}\n{event.text}"

    modulo.ids_del_lote_en(AdaptadorConLotes)
    adaptador = AdaptadorConLotes()
    adaptador._enqueue_text_event(Evento("el código es", message_id="801"))
    adaptador._enqueue_text_event(Evento("54321", message_id="802"))
    junto = adaptador._pending_text_batches["k"]
    gateway = types.SimpleNamespace(adapters={"telegram": adaptador})
    dosfa(secretaria)
    _en_el_lazo(lazo, lambda: secretaria.al_entrar(event=junto, gateway=gateway))
    assert sorted(adaptador.borrados) == [("42", "801"), ("42", "802")]


def test_si_no_se_puede_borrar_se_le_pide_a_dueno_que_lo_borre(secretaria, clarify, lazo):
    class NoBorra(AdaptadorAsync):
        async def delete_message(self, chat_id, message_id):
            return False

    gateway = types.SimpleNamespace(adapters={"telegram": NoBorra()})
    dosfa(secretaria)
    _en_el_lazo(lazo, lambda: secretaria.al_entrar(event=Evento("54321"), gateway=gateway))
    import time as _t
    limite = _t.monotonic() + 3
    while _t.monotonic() < limite and not any("bórralo" in e[1] for e in gateway.adapters["telegram"].enviados):
        _t.sleep(0.05)
    assert any("bórralo" in e[1] for e in gateway.adapters["telegram"].enviados)


def test_un_mensaje_normal_no_se_borra(secretaria, lazo):
    gateway = GatewayAsync()
    dosfa(secretaria)
    _en_el_lazo(lazo, lambda: secretaria.al_entrar(event=Evento("no me llega"), gateway=gateway))
    assert gateway.adapters["telegram"].borrados == []


# --- sin propietario no se engancha nada ----------------------------------


def test_sin_propietario_no_se_registra_el_hook(modulo, tmp_path, monkeypatch, clarify, caplog):
    """`_entero(None)` es 0, así que un remitente anónimo coincidía con un
    propietario sin definir y podía cerrar la ventana 2FA de la persona."""
    monkeypatch.setenv("SECRETARIA_RAIZ_ESTADO", str(tmp_path / "estado"))
    monkeypatch.setenv("SECRETARIA_RAIZ_UPC", str(tmp_path / "upc"))
    monkeypatch.delenv("SECRETARIA_PROPIETARIO", raising=False)
    monkeypatch.delenv("TELEGRAM_ALLOWED_USERS", raising=False)
    monkeypatch.delenv("SECRETARIA_ENV_PERFIL", raising=False)
    ctx = Ctx()
    modulo.register(ctx)
    # Solo entra el chat de la app de una instancia sin Telegram
    # (test_plugin_nucleo.py); el intercept de 2FA, no.
    assert [h.__name__ for h in ctx.hooks["pre_gateway_dispatch"]] == ["al_entrar_sin_dueno"]
    assert any("propietario" in r.message.lower() for r in caplog.records)


def test_sin_propietario_los_comandos_siguen_disponibles(modulo, tmp_path, monkeypatch, clarify):
    """`/estado` tiene que poder decir qué pasa; lo que se apaga es el intercept."""
    monkeypatch.setenv("SECRETARIA_RAIZ_ESTADO", str(tmp_path / "estado"))
    monkeypatch.setenv("SECRETARIA_RAIZ_UPC", str(tmp_path / "upc"))
    monkeypatch.delenv("SECRETARIA_PROPIETARIO", raising=False)
    monkeypatch.delenv("TELEGRAM_ALLOWED_USERS", raising=False)
    monkeypatch.delenv("SECRETARIA_ENV_PERFIL", raising=False)
    ctx = Ctx()
    modulo.register(ctx)
    assert set(ctx.comandos) == {"estado", "parar", "modelo", "sesiones", "box", "cuotas", "avisos"}


def test_un_remitente_anonimo_no_es_el_propietario(modulo, tmp_path, clarify):
    rutas = Rutas(raiz_estado=tmp_path / "estado")
    secretaria = modulo.Secretaria(propietario=0, rutas=rutas)
    try:
        secretaria.al_entrar(event=Evento("hola", Fuente(user_id=None)), gateway=Gateway())
        assert secretaria.almacen.sesion() is None
    finally:
        secretaria.almacen.cerrar()


# --- avisos de cron en el chat ----------------------------------------------


SESION_CRON = "cron_f53814111beb_20261008_193809"
A_LAS_10 = datetime(2026, 10, 14, 8, 0, tzinfo=timezone.utc)
A_LAS_2 = datetime(2026, 10, 14, 0, 0, tzinfo=timezone.utc)


class CanalCron:
    tarjetas = True

    def __init__(self):
        self.envios, self.borrados = [], []

    def enviar(self, destino, texto, teclado=None, silencioso=False, html=False):
        self.envios.append(texto)
        return str(600 + len(self.envios))

    def borrar(self, destino, mensaje):
        self.borrados.append(mensaje)

    def chat(self, destino):
        return "42"


@pytest.fixture
def envio(modulo, tmp_path, monkeypatch):
    """Un Bark falso, una Bot API falsa y un job de cron fingido (plan-secre-bark)."""
    from lasecre import avisos, bark
    from tests.bark_falso import CLAVE, BarkFalso

    servidor = BarkFalso()
    canal = CanalCron()
    reloj = {"ahora": A_LAS_10}
    monkeypatch.setenv("SECRETARIA_RAIZ_ESTADO", str(tmp_path / "estado"))
    monkeypatch.setattr(modulo, "ahora_utc", lambda: reloj["ahora"])
    monkeypatch.setattr(modulo, "_repartidor", lambda raiz: avisos.Repartidor(
        raiz, reloj=lambda: reloj["ahora"], bark=bark.Bark(bark.Config(servidor.url, CLAVE)),
        telegram=canal, reflejo=lambda *_: True, bot="secre_bot", reglas=[]))
    jobs = {"f53814111beb": {"id": "f53814111beb", "name": "recordatorio de la entrega",
                             "deliver": "telegram"}}
    monkeypatch.setattr(modulo, "_job_de_cron", jobs.get)
    yield types.SimpleNamespace(bark=servidor, canal=canal, jobs=jobs, reloj=reloj,
                                raiz=tmp_path / "estado")
    servidor.cerrar()


def test_register_engancha_la_entrega_de_avisos(modulo, tmp_path, monkeypatch, clarify):
    monkeypatch.setenv("SECRETARIA_RAIZ_ESTADO", str(tmp_path / "estado"))
    monkeypatch.setenv("SECRETARIA_RAIZ_UPC", str(tmp_path / "upc"))
    ctx = Ctx()
    modulo.register(ctx)
    assert "transform_llm_output" in ctx.hooks


def test_un_cron_que_calla_no_manda_nada(modulo, envio):
    for silencio in ("[SILENT]", "  [silent]\n", "NO_REPLY"):
        assert modulo.entregar_aviso_de_cron(
            response_text=silencio, session_id=SESION_CRON, platform="cron") is None
    assert envio.bark.recibidos == [] and envio.canal.envios == []


def test_fuera_del_cron_no_se_toca_la_respuesta(modulo, envio):
    assert modulo.entregar_aviso_de_cron(
        response_text="hola", session_id="20261008_194546_0a0194",
        platform="telegram") is None
    assert envio.bark.recibidos == []


def test_un_cron_que_no_va_a_telegram_se_deja_como_esta(modulo, envio):
    envio.jobs["f53814111beb"]["deliver"] = "local"
    assert modulo.entregar_aviso_de_cron(
        response_text="informe", session_id=SESION_CRON, platform="cron") is None
    assert envio.bark.recibidos == []


def test_si_el_reparto_del_cron_falla_queda_en_la_bandeja_y_no_va_a_telegram(
        modulo, envio, monkeypatch):
    """19-12-2026: el cron ya no entrega en Telegram cuando el reparto falla."""
    from lasecre import productores

    envio.jobs["f53814111beb"]["name"] = "correo-importante"

    def roto(*_a, **_k):
        raise RuntimeError("bug")

    monkeypatch.setattr(productores, "eventos_de_respuesta", roto)
    assert modulo.entregar_aviso_de_cron(
        response_text="YA: te escribe Laura", session_id=SESION_CRON, platform="cron") == "[SILENT]"
    assert envio.canal.envios == []
    [push] = envio.bark.descifrados()
    assert "correo-importante" in push["title"]


def test_si_ni_siquiera_hay_repartidor_el_cron_calla_igual(modulo, envio, monkeypatch):
    def roto(_raiz):
        raise RuntimeError("sin estado")

    monkeypatch.setattr(modulo, "_repartidor", roto)
    assert modulo.entregar_aviso_de_cron(
        response_text="recuerda la entrega", session_id=SESION_CRON, platform="cron") == "[SILENT]"
    assert envio.canal.envios == [] and envio.bark.recibidos == []


def test_cron_correo_dispara_repaso_inmediato_si_hay_plazo_corto(modulo, envio, monkeypatch):
    envio.jobs["f53814111beb"]["name"] = "correo-importante"
    disparos = []
    monkeypatch.setattr(modulo, "_lanzar_repaso", disparos.append)
    res = modulo.entregar_aviso_de_cron(
        response_text="YA: [hilo:bits123] tienes 24 h para confirmar tu plaza en BitsxLaMarató.",
        session_id=SESION_CRON, platform="cron",
    )
    assert res == "[SILENT]"
    assert disparos == ["gmail:bits123"]


def test_cron_correo_rutinario_no_dispara_repaso_inmediato(modulo, envio, monkeypatch):
    envio.jobs["f53814111beb"]["name"] = "correo-importante"
    disparos = []
    monkeypatch.setattr(modulo, "_lanzar_repaso", disparos.append)
    res = modulo.entregar_aviso_de_cron(
        response_text="YA TÉCNICO: [hilo:ci123] ha fallado el workflow de lint en repo-demo.",
        session_id=SESION_CRON, platform="cron",
    )
    assert res == "[SILENT]"
    assert disparos == []


# --- narración -------------------------------------------------------------


class BotDeEstado:
    def __init__(self):
        self.llamadas = []

    def enviar_estado(self, texto, html=False):
        self.llamadas.append(("enviar", texto))
        return 900

    def editar_estado(self, message_id, texto, html=False):
        self.llamadas.append(("editar", message_id, texto))

    def escribiendo(self):
        self.llamadas.append(("escribiendo",))


SESION_DE_DUENO = {"HERMES_SESSION_CHAT_ID": str(DUENO), "HERMES_SESSION_CHAT_TYPE": "dm"}


@pytest.fixture
def narracion(modulo):
    bot = BotDeEstado()
    sesion = dict(SESION_DE_DUENO)
    chats = []

    def fabrica(chat):
        chats.append(chat)
        return bot

    n = modulo.Narracion(DUENO, fabrica_api=fabrica, leer_sesion=lambda k: sesion.get(k, ""),
                         arrancar=False)
    n.bot, n.sesion, n.chats = bot, sesion, chats
    return n


def turno(narracion, platform="telegram", parent="", turn_id="s1:t:1"):
    narracion.al_empezar_turno(session_id="s1", turn_id=turn_id, platform=platform,
                               parent_session_id=parent, sender_id=str(DUENO))
    resultado = narracion.antes_de_herramienta(
        tool_name="mcp__secretaria__consultar_calendario", args={"persona": "dueno"},
        turn_id=turn_id, session_id="s1", tool_call_id="c1")
    assert resultado is None  # un observador nunca bloquea la herramienta
    if narracion.narrador is not None:
        narracion.narrador.tick()
    narracion.tras_herramienta(
        tool_name="mcp__secretaria__consultar_calendario", args={"persona": "dueno"},
        turn_id=turn_id, session_id="s1", tool_call_id="c1", duration_ms=800,
        status="error", error_message="timeout")
    narracion.tras_llamada_al_modelo(turn_id=turn_id, session_id="s1", model="gpt-6.2-sol",
                                     usage={"total_tokens": 1500}, api_duration=2.0)
    narracion.error_del_modelo(turn_id=turn_id, session_id="s1", retry_count=1)
    narracion.al_acabar_turno(session_id="s1", turn_id=turn_id, completed=True,
                              interrupted=False, platform=platform)
    if narracion.narrador is not None:
        narracion.narrador.tick()
    return narracion.bot.llamadas


def test_register_engancha_la_narracion_detras_de_las_guardas(modulo, tmp_path, monkeypatch,
                                                               clarify):
    """Fase E (2026-12-07): los pasos los pinta la secre (la burbuja de Hermes
    va apagada con `tool_progress: off`). La narración va detrás de las
    guardas: un paso bloqueado no llega a contarse como empezado."""
    monkeypatch.setenv("SECRETARIA_RAIZ_ESTADO", str(tmp_path / "estado"))
    monkeypatch.setenv("SECRETARIA_RAIZ_UPC", str(tmp_path / "upc"))
    monkeypatch.setenv("SECRETARIA_PROPIETARIO", str(DUENO))
    ctx = Ctx()
    modulo.register(ctx)
    previos = [type(h.__self__).__name__ for h in ctx.hooks["pre_tool_call"]]
    assert previos[-1] == "Narracion"
    assert previos.index("Narracion") > previos.index("GuardaCua")
    for hook in ("pre_llm_call", "post_tool_call", "post_api_request", "api_request_error",
                 "on_session_end"):
        assert "Narracion" in [type(h.__self__).__name__ for h in ctx.hooks[hook]], hook
    # Delante, las guardas y la evidencia de computer use antes de una
    # aprobación irreversible (nunca bloquea); luego la reserva del escritorio
    # (bloquea si es de otro); la narración, la última.
    assert previos == ["GuardaSubagentes", "GuardaNombreExacto", "GuardaIrreversible", "GuardaFechas", "TopeAclaraciones", "GuardaEnvios",
                       "GestoQueNoEntra", "GuardaCua", "LimitesWeb", "ProgresoHooks", "EscritorioHooks",
                       "Narracion"]
    assert "transform_llm_output" in ctx.hooks  # el aviso de cron sigue


def test_un_turno_de_dueno_en_telegram_deja_el_rastro_plegado(narracion):
    llamadas = turno(narracion)
    assert llamadas[:2] == [("enviar", "Miro tu calendario…"), ("escribiendo",)]
    assert llamadas[-1] == (
        "editar", 900, "1 paso · 0,0 s\n<blockquote expandable>"
        "Miro tu calendario · 0,8 s · ha fallado: timeout\n"
        "gpt-6.2-sol · 2,0 s de modelo · 1.500 tokens · 1 reintento</blockquote>")
    assert narracion.chats == [str(DUENO)]


@pytest.mark.parametrize("platform", ["cron", "cli", "discord", ""])
def test_fuera_de_telegram_no_narra(narracion, platform):
    assert turno(narracion, platform=platform) == []


def test_un_subagente_o_la_revision_de_fondo_no_narran(narracion):
    assert turno(narracion, parent="s0") == []


def test_un_grupo_no_narra(narracion):
    narracion.sesion["HERMES_SESSION_CHAT_TYPE"] = "group"
    assert turno(narracion) == []


def test_el_chat_de_otro_no_narra(narracion):
    narracion.sesion["HERMES_SESSION_CHAT_ID"] = "12345"
    assert turno(narracion) == []


def test_sin_token_la_narracion_se_apaga_sin_romper(modulo):
    def sin_bot(chat):
        return None

    n = modulo.Narracion(DUENO, fabrica_api=sin_bot,
                         leer_sesion=lambda k: SESION_DE_DUENO.get(k, ""), arrancar=False)
    n.al_empezar_turno(session_id="s1", turn_id="x", platform="telegram")
    assert n.antes_de_herramienta(tool_name="terminal", args={"command": "git log"},
                                  turn_id="x") is None
    n.tras_herramienta(tool_name="terminal", turn_id="x", duration_ms=3)
    n.tras_llamada_al_modelo(turn_id="x", model="m")
    n.error_del_modelo(turn_id="x")
    n.al_acabar_turno(session_id="s1", turn_id="x")


def test_un_traductor_que_revienta_no_rompe_la_herramienta(narracion, monkeypatch):
    narracion.al_empezar_turno(session_id="s1", turn_id="t", platform="telegram")

    def revienta(*_a, **_k):
        raise ValueError("bug")

    monkeypatch.setattr(narracion, "_frase", revienta)
    assert narracion.antes_de_herramienta(tool_name="terminal", args={}, turn_id="t") is None
    narracion.tras_herramienta(tool_name="terminal", args={}, turn_id="t")


def test_el_rastro_adopta_el_acuse_del_turno(modulo, narracion):
    modulo._ACUSES.abrir(str(DUENO), "")
    modulo._ACUSES.enviado(str(DUENO), "", "555")
    try:
        llamadas = turno(narracion)
    finally:
        modulo._ACUSES.fallido(str(DUENO), "")
    assert llamadas[0] == ("editar", 555, "Miro tu calendario…")
    assert ("enviar", "Miro tu calendario…") not in llamadas


# --- /modelo --------------------------------------------------------------


def test_modelo_cambia_config_y_lo_recuerda(secretaria, modulo, tmp_path, monkeypatch):
    perfil = tmp_path / "perfil"
    perfil.mkdir()
    (perfil / "config.yaml").write_text(
        "model:\n  provider: cliproxy\n  default: gpt-6.2-sol\n\n"
        "agent:\n  reasoning_effort: medium\n")
    monkeypatch.setenv("HERMES_HOME", str(perfil))
    monkeypatch.setattr(modulo, "_restante_suscripcion", lambda _e: "te queda de la suscripción: session 88 %")

    lista = secretaria.comando_modelo("")
    assert lista.startswith("ahora: sol") and "88 %" in lista and "/modelo luna " in lista

    respuesta = secretaria.comando_modelo(" Luna ")
    assert respuesta.startswith("Hecho") and "Luna, high" in respuesta
    texto = (perfil / "config.yaml").read_text()
    assert "default: gpt-6-luna" in texto and "reasoning_effort: high" in texto
    assert (tmp_path / "estado" / "modelo.json").read_text() == '{"nombre": "luna"}'

    desconocido = secretaria.comando_modelo("haiku")
    assert desconocido.startswith("no conozco «haiku»") and "ahora: luna" in desconocido


def test_modelo_fija_el_modelo_nuevo_en_los_crons(secretaria, modulo, tmp_path, monkeypatch):
    """Sin esto Hermes salta los crons de agente por «deriva» tras cada /modelo."""
    perfil = tmp_path / "perfil"
    (perfil / "cron").mkdir(parents=True)
    (perfil / "config.yaml").write_text(
        "model:\n  provider: cliproxy\n  default: gpt-6.1-terra\n\n"
        "agent:\n  reasoning_effort: medium\n")
    (perfil / "cron/jobs.json").write_text(json.dumps({"jobs": [
        {"id": "a1", "name": "buenos-dias", "provider": "cliproxy", "model": "gpt-6.1-terra"},
        {"id": "b2", "name": "correo-importante", "no_agent": True}]}))
    monkeypatch.setenv("HERMES_HOME", str(perfil))
    editados = []
    monkeypatch.setattr(modulo, "_editar_cron", lambda *a: editados.append(a))

    respuesta = secretaria.comando_modelo("sol")
    assert editados == [("a1", "cliproxy", "gpt-6.2-sol")]
    assert "1 cron" in respuesta


def test_modelo_sigue_aunque_no_pueda_fijar_los_crons(secretaria, modulo, tmp_path, monkeypatch):
    perfil = tmp_path / "perfil"
    (perfil / "cron").mkdir(parents=True)
    (perfil / "config.yaml").write_text(
        "model:\n  provider: cliproxy\n  default: gpt-6.1-terra\n\n"
        "agent:\n  reasoning_effort: medium\n")
    (perfil / "cron/jobs.json").write_text(json.dumps({"jobs": [
        {"id": "a1", "name": "buenos-dias", "provider": "cliproxy", "model": "gpt-6.1-terra"}]}))
    monkeypatch.setenv("HERMES_HOME", str(perfil))

    def revienta(*_a):
        raise RuntimeError("cerrojo")

    monkeypatch.setattr(modulo, "_editar_cron", revienta)
    respuesta = secretaria.comando_modelo("sol")
    assert respuesta.startswith("Hecho") and "crons" in respuesta and "Relanza el instalador" in respuesta


def test_el_aviso_de_whatsapp_guarda_las_decisiones_y_quita_la_linea(modulo, envio, monkeypatch):
    envio.jobs["f53814111beb"]["name"] = "whatsapp-importante"
    estado = envio.raiz
    estado.mkdir()
    pendiente = {"pasada": 3, "etiquetas": {"m1": ["c@s.whatsapp.net", "a"], "m2": ["g@g.us", "b"]}}
    (estado / "whatsapp-visto.json").write_text(json.dumps({"rowid": 9, "pendiente": pendiente}))

    salida = modulo.entregar_aviso_de_cron(
        response_text="YA: irene te pregunta si mañana a las 10 vas a la práctica, ¿le dices algo?\nIMPORTANTES: m1",
        session_id=SESION_CRON, platform="cron")
    assert salida == "[SILENT]"
    assert [p["title"] for p in envio.bark.descifrados()] == [
        "irene te pregunta si mañana a las 10 vas a la práctica, ¿le dices algo?"]
    filas = [json.loads(l) for l in (estado / "whatsapp-decisiones.jsonl").read_text().splitlines()]
    assert [(f["etiqueta"], f["importante"]) for f in filas] == [("m1", True), ("m2", False)]
    assert "pendiente" not in json.loads((estado / "whatsapp-visto.json").read_text())


def test_un_silencio_de_whatsapp_cuenta_como_ninguno_importante(modulo, envio, monkeypatch):
    envio.jobs["f53814111beb"]["name"] = "whatsapp-importante"
    estado = envio.raiz
    estado.mkdir()
    (estado / "whatsapp-visto.json").write_text(json.dumps(
        {"pendiente": {"pasada": 4, "etiquetas": {"m1": ["g@g.us", "b"]}}}))
    for respuesta in ("[SILENT]", "[SILENT]\nIMPORTANTES: -"):
        assert modulo.entregar_aviso_de_cron(response_text=respuesta, session_id=SESION_CRON,
                                             platform="cron") == "[SILENT]"
    assert envio.bark.recibidos == []
    filas = [json.loads(l) for l in (estado / "whatsapp-decisiones.jsonl").read_text().splitlines()]
    assert filas == [{"pasada": 4, "etiqueta": "m1", "chat": "g@g.us", "id": "b", "importante": False, "origen": "llm"}]


# --- papeleo sin el modelo -------------------------------------------------


def test_register_engancha_el_papeleo(modulo, tmp_path, monkeypatch, clarify):
    monkeypatch.setenv("SECRETARIA_RAIZ_ESTADO", str(tmp_path / "estado"))
    monkeypatch.setenv("SECRETARIA_RAIZ_UPC", str(tmp_path / "upc"))
    monkeypatch.setenv("SECRETARIA_PROPIETARIO", str(DUENO))
    ctx = Ctx()
    modulo.register(ctx)
    # Once en pre_llm_call: el turno limpio de la guarda de envíos, las
    # pasadas de cron (fase E), el papeleo, la marca de las reanudaciones, la
    # hora del turno (2026-12-09), la voz dudosa, el progreso, la reserva del
    # escritorio, los avisos activos (plan-secre-bark), T3 en el turno (2026-12-10) y el rastro de pasos
    # (fase E), el reinicio de «dos fallos» (F6a) y los límites de la búsqueda
    # local por petición (M10b); siete al
    # acabar: la marca compartida de la guarda de envíos (2026-12-07), las
    # pasadas, el papeleo, el acuse, el progreso, el escritorio y el rastro.
    # Tras cada herramienta: la guarda de envíos (marca el turno
    # contaminado), las pasadas, la de cua (lee los árboles), el
    # progreso, el escritorio, el rastro y las propuestas de vigilar (triggers v1);
    # y la de lo irreversible (apunta las tarjetas).
    # Más el origen de las propuestas de memoria (M33.2, 16-12-2026), en los dos.
    assert len(ctx.hooks["pre_llm_call"]) == 14 and len(ctx.hooks["on_session_end"]) == 7
    assert len(ctx.hooks["post_tool_call"]) == 9
    assert "PropuestasHooks" in [type(h.__self__).__name__ for h in ctx.hooks["post_tool_call"]]


def test_un_turno_de_dueno_abre_tarea_y_la_cierra(modulo, secretaria, reloj):
    from lasecre.papeleo import Papeleo

    sesion = {"HERMES_SESSION_CHAT_ID": str(DUENO), "HERMES_SESSION_CHAT_TYPE": "dm"}
    hooks = modulo.PapeleoHooks(DUENO, Papeleo(secretaria.almacen, reloj), leer_sesion=sesion.get)
    hooks.al_empezar_turno(turn_id="t1", platform="telegram", user_message="actualiza el repo")
    assert [t.descripcion for t in secretaria.almacen.activas()] == ["mensaje de la persona: actualiza el repo"]
    hooks.al_acabar_turno(turn_id="t1", failed=False)
    assert secretaria.almacen.activas() == ()


def test_un_turno_ajeno_no_abre_tarea(modulo, secretaria, reloj):
    from lasecre.papeleo import Papeleo

    sesion = {"HERMES_SESSION_CHAT_ID": "999", "HERMES_SESSION_CHAT_TYPE": "dm"}
    hooks = modulo.PapeleoHooks(DUENO, Papeleo(secretaria.almacen, reloj), leer_sesion=sesion.get)
    hooks.al_empezar_turno(turn_id="t1", platform="telegram", user_message="hola")
    hooks.al_empezar_turno(turn_id="t2", platform="cron", user_message="cron")
    assert secretaria.almacen.activas() == ()


# --- reparto de los crons con agente (plan-secre-bark) ------------------------------------


def test_un_recordatorio_que_pidio_dueno_va_a_bark_agenda(modulo, envio):
    salida = modulo.entregar_aviso_de_cron(
        response_text="recuerda llevar el portátil", session_id=SESION_CRON, platform="cron")
    assert salida == "[SILENT]" and envio.canal.envios == []
    [push] = envio.bark.descifrados()
    assert push["group"] == "agenda" and push["title"] == "recuerda llevar el portátil"


def test_de_noche_sale_en_passive(modulo, envio):
    envio.reloj["ahora"] = A_LAS_2
    modulo.entregar_aviso_de_cron(response_text="llama a ana", session_id=SESION_CRON,
                                  platform="cron")
    assert envio.bark.descifrados()[0]["level"] == "passive"


def test_el_correo_va_linea_a_linea_a_su_grupo(modulo, envio):
    envio.jobs["f53814111beb"]["name"] = "correo-importante"
    salida = modulo.entregar_aviso_de_cron(
        response_text="YA TÉCNICO: github avisa de un token que caduca\nYA: ana te pide la memoria",
        session_id=SESION_CRON, platform="cron")
    assert salida == "[SILENT]"
    assert [p["group"] for p in envio.bark.descifrados()] == ["ci", "correo"]


def test_el_buenos_dias_va_al_chat_de_la_secre_y_sus_plazos_a_agenda(modulo, envio):
    from lasecre import chat_app

    envio.jobs["f53814111beb"]["name"] = "buenos-dias"
    salida = modulo.entregar_aviso_de_cron(
        response_text="Buenos días\n**Hoy:** clase a las 10\n"
                      "PLAZO: entrega de SBC hoy a las 23:59: súbela (Racó)",
        session_id=SESION_CRON, platform="cron")
    assert salida == "[SILENT]"
    assert envio.canal.envios == []
    [texto] = [e["texto"] for e in chat_app.DiarioChat(envio.raiz).desde(0)]
    assert "clase a las 10" in texto and "PLAZO" not in texto and "De anoche" not in texto
    [push] = envio.bark.descifrados()
    assert push["group"] == "agenda" and push["level"] == "timeSensitive"
    assert push["title"] == "entrega de SBC hoy a las 23:59: súbela (Racó)"


@pytest.mark.parametrize("cron", ["estudio-semana", "eventos-semana"])
def test_lo_informativo_va_a_bark_sin_encender_la_pantalla(modulo, envio, cron):
    envio.jobs["f53814111beb"]["name"] = cron
    modulo.entregar_aviso_de_cron(response_text="esta semana 9 h de 14", session_id=SESION_CRON,
                                  platform="cron")
    [push] = envio.bark.descifrados()
    assert push["group"] == "equnovo" and push["level"] == "passive"
    from lasecre import eventos

    [fila] = eventos.Libro(envio.raiz).recientes(5)
    assert fila.contexto.get("informativo") is True


def test_un_cron_que_falla_no_escribe_y_es_un_evento_ci(modulo, tmp_path, monkeypatch):
    """El scheduler de Hermes entrega siempre los fallos; ahora cada uno es un
    evento `ci` (un cron roto) y no sale nada por Telegram."""
    from lasecre import eventos

    monkeypatch.setenv("SECRETARIA_RAIZ_ESTADO", str(tmp_path))
    original = lambda job, error: f"⚠️ Cron '{job['name']}' failed: {error}"  # noqa: E731
    resumir = modulo.contar_fallos(original)
    assert modulo.contar_fallos(resumir) is resumir
    assert resumir({"name": "whatsapp-importante"}, "HTTP 429 usage limit") == ""
    assert resumir({"name": "eventos-semana"}, "Error code: 529 overloaded_error") == ""
    libro = eventos.Libro(tmp_path)
    assert libro.por_clave("cron:whatsapp-importante").resumen == "Ha llegado al límite de uso."
    assert libro.por_clave("cron:eventos-semana").resumen == "El proveedor está saturado."


def test_el_fin_de_una_vigilancia_es_un_evento_t3(secretaria, envio):
    from lasecre.vigilancias import EstadoVigilancia, TipoVigilancia

    assert secretaria.vigilante.confirmar is None
    v = secretaria.almacen.crear_vigilancia(TipoVigilancia.PID, "1", "tests", A_LAS_10)
    v = secretaria.almacen.resolver_vigilancia(v.id, EstadoVigilancia.HECHA, A_LAS_10, "terminó")
    secretaria.rutas = Rutas(raiz_estado=envio.raiz)
    assert secretaria._avisar_fin(v, None)
    [push] = envio.bark.descifrados()
    assert push["group"] == "t3" and push["title"] == "Terminó: «tests»."


# --- /start ev_<id> y los avisos activos en el turno (plan-secre-bark, punto 5) ----------


def test_start_ev_mete_el_evento_en_el_turno(secretaria):
    from lasecre import eventos

    fila, _ = eventos.Libro(secretaria.rutas.raiz_estado).registrar(eventos.Evento.desde_dict({
        "clave": "ci:demo:main:CI", "origen": "ci", "grupo": "ci", "titulo": "CI rojo en demo",
        "detalle_md": "test-api falló", "contexto": {"repo": "demo/demo"}}), A_LAS_10)
    veredicto = secretaria.al_entrar(event=Evento(f"/start ev_{fila.short_id}"), gateway=Gateway())
    assert veredicto["action"] == "rewrite"
    assert "CI rojo en demo" in veredicto["text"] and "test-api falló" in veredicto["text"]
    assert '"repo": "demo/demo"' in veredicto["text"] and not veredicto["text"].startswith("/")


def test_start_ev_borra_del_chat_el_start(secretaria, lazo):
    """El «/start ev_…» que Telegram pone en boca de la persona no se queda en el chat,
    y si no se puede borrar no se le molesta pidiéndoselo."""
    from lasecre import eventos

    fila, _ = eventos.Libro(secretaria.rutas.raiz_estado).registrar(eventos.Evento.desde_dict({
        "clave": "caja:disco", "origen": "caja", "grupo": "caja", "titulo": "Disco al 91 %"}),
        A_LAS_10)
    gateway = GatewayAsync()
    veredicto = _en_el_lazo(lazo, lambda: secretaria.al_entrar(
        event=Evento(f"/start ev_{fila.short_id}", message_id="777"), gateway=gateway))
    assert veredicto["action"] == "rewrite"
    assert gateway.adapters["telegram"].borrados == [("42", "777")]
    assert gateway.adapters["telegram"].enviados == []


def _aviso_de_ci(secretaria):
    from lasecre import eventos

    fila, _ = eventos.Libro(secretaria.rutas.raiz_estado).registrar(eventos.Evento.desde_dict({
        "clave": "ci:demo/app:main:CI", "origen": "ci", "grupo": "ci", "titulo": "CI rojo en app",
        "contexto": {"repo": "demo/app", "rama": "main", "workflow": "CI"}}), A_LAS_10)
    return fila


def test_start_ev_empieza_por_el_estado_comprobado_y_cierra_lo_resuelto(secretaria, modulo,
                                                                         monkeypatch):
    """plan-avisos-app, fase 0: al volver de un CI ya arreglado, «ya está en verde»."""
    from lasecre import avisos, eventos, estado_vivo

    fila = _aviso_de_ci(secretaria)
    monkeypatch.setattr(modulo, "_comprobar_en_vivo", lambda f: estado_vivo.Comprobacion(
        "CI: la última ejecución de «CI» en main está en verde (hace 3 min).", True, "verde"))
    monkeypatch.setattr(modulo, "_repartidor", lambda raiz: avisos.Repartidor(
        raiz, reloj=lambda: A_LAS_10, bot="secre_bot", reglas=[], telegram=object()))
    veredicto = secretaria.al_entrar(event=Evento(f"/start ev_{fila.short_id}"), gateway=Gateway())
    assert ("Estado comprobado ahora: CI: la última ejecución de «CI» en main está en verde"
            in veredicto["text"])
    assert "CI rojo en app" in veredicto["text"]
    libro = eventos.Libro(secretaria.rutas.raiz_estado)
    assert libro.por_clave("ci:demo/app:main:CI").estado == "resuelto"


@pytest.mark.parametrize("comprobar", ["lento", "roto", "vacio"])
def test_start_ev_sin_estado_sale_como_siempre(secretaria, modulo, monkeypatch, comprobar):
    import time as reloj_real

    from lasecre import eventos, estado_vivo

    fila = _aviso_de_ci(secretaria)

    def lento(_f):
        reloj_real.sleep(2)
        return estado_vivo.Comprobacion("tarde", True, "verde")

    def roto(_f):
        raise RuntimeError("gh no está")

    monkeypatch.setattr(modulo, "TOPE_ESTADO_VIVO", 0.2)
    monkeypatch.setattr(modulo, "_comprobar_en_vivo", {
        "lento": lento, "roto": roto,
        "vacio": lambda _f: estado_vivo.Comprobacion("", False, "")}[comprobar])
    inicio = reloj_real.monotonic()
    veredicto = secretaria.al_entrar(event=Evento(f"/start ev_{fila.short_id}"), gateway=Gateway())
    assert reloj_real.monotonic() - inicio < 1.5
    assert "CI rojo en app" in veredicto["text"] and "Estado comprobado" not in veredicto["text"]
    assert eventos.Libro(secretaria.rutas.raiz_estado).por_clave(fila.clave).estado == "abierto"


def test_start_ev_de_un_tercero_o_desconocido(secretaria):
    assert secretaria.al_entrar(event=Evento("/start ev_abcdefgh", Fuente(user_id="999")),
                                gateway=Gateway()) is None
    veredicto = secretaria.al_entrar(event=Evento("/start ev_abcdefgh"), gateway=Gateway())
    assert veredicto["action"] == "rewrite" and "ya no tienes apuntado" in veredicto["text"]
    assert secretaria.al_entrar(event=Evento("/start"), gateway=Gateway()) in (None, {"action": "allow"})


def test_pre_llm_call_anade_los_avisos_activos_recientes(modulo, tmp_path):
    from lasecre import eventos

    libro = eventos.Libro(tmp_path)
    for n in range(7):
        libro.registrar(eventos.Evento.desde_dict({
            "clave": f"k{n}", "origen": "ci", "grupo": "ci",
            "titulo": f"asunto número {'abcdefg'[n] * 5}"}), A_LAS_10)
    hooks = modulo.EventosHooks(DUENO, tmp_path, leer_sesion=PRIVADO.get, reloj=lambda: A_LAS_10)
    contexto = hooks.al_empezar_turno(platform="telegram", user_message="¿qué pasa con eso?")
    linea = contexto["context"]
    assert len(linea) <= 400 and linea.count("ev_") <= 5 and "asunto número" in linea
    assert hooks.al_empezar_turno(platform="telegram", user_message="/estado") is None
    assert hooks.al_empezar_turno(platform="cron", user_message="hola") is None
    otro = modulo.EventosHooks(DUENO, tmp_path, leer_sesion={"HERMES_SESSION_CHAT_TYPE": "group"}.get)
    assert otro.al_empezar_turno(platform="telegram", user_message="hola") is None


@privado.modulo("lasecre_t3")
def test_pre_llm_call_pone_t3_solo_si_el_mensaje_habla_de_desarrollo(modulo, tmp_path):
    from lasecre_t3 import mapa_proyectos, panorama_t3

    panorama_t3.guardar(tmp_path, {
        "generado": A_LAS_10.isoformat(), "proyectos": [{"proyecto": "kora", "ruta": "/x/kora"}],
        "hilos": [{"titulo": "secre: login", "estado": "waiting", "proyecto": "kora",
                   "actualizado": "", "threadId": "t1"}]})
    fichas = [mapa_proyectos.Ficha("caja", "~/src/caja", "La caja.", alias=("cj",))]
    hooks = modulo.HilosDelTurno(DUENO, tmp_path, leer_sesion=PRIVADO.get,
                                 reloj=lambda: A_LAS_10, fichas=fichas)
    contexto = hooks.al_empezar_turno(platform="telegram", user_message="¿cómo va kora?")
    assert "Esperan (1): kora: login [t1]" in contexto["context"]
    assert len(contexto["context"]) <= 600
    assert hooks.al_empezar_turno(platform="telegram", user_message="mira caja")
    assert hooks.al_empezar_turno(platform="telegram", user_message="¿qué tengo mañana?") is None
    assert hooks.al_empezar_turno(platform="telegram", user_message="/t3") is None
    assert hooks.al_empezar_turno(platform="cron", user_message="el hilo") is None
    assert hooks.al_empezar_turno(platform="telegram", parent_session_id="p",
                                  user_message="el hilo") is None
    viejo = modulo.HilosDelTurno(DUENO, tmp_path, leer_sesion=PRIVADO.get, fichas=fichas,
                                 reloj=lambda: A_LAS_10 + timedelta(minutes=6))
    assert viejo.al_empezar_turno(platform="telegram", user_message="el hilo") is None


def test_avisos_lista_los_activos(secretaria):
    from lasecre import eventos

    assert secretaria.comando_avisos("") == "No hay avisos activos."
    eventos.Libro(secretaria.rutas.raiz_estado).registrar(eventos.Evento.desde_dict({
        "clave": "t3:1", "origen": "t3", "grupo": "t3", "titulo": "hilo terminado"}), A_LAS_10)
    assert "· hilo terminado" in secretaria.comando_avisos("")


# --- ruido del gateway --------------------------------------------------------------


@pytest.mark.parametrize("texto,ruido", [
    ("Operation interrupted.", True),
    ("Operation interrupted: handling API error (x).", True),
    ("⚠️ Operation interrupted: waiting for model response (3.8s elapsed).", True),
    ("◐ Session automatically reset (previous session was stopped or interrupted). ...", True),
    ("la operación de la rodilla fue bien", False),
    (None, False),
    # 2026-12-05: los acuses de `busy_input_mode` (gateway/run.py, ~9100) y el
    # «First-time tip» que les pega `agent/onboarding.py` la primera vez.
    ("⏩ Steered into current run. Your message arrives after the next tool call.", True),
    ("⏩ Steered into current run (2 min elapsed). Your message arrives after the next tool call."
     "\n\n💡 First-time tip — I steered your message into the current run; it will arrive "
     "after the next tool call instead of interrupting. Send `/busy interrupt` or `/busy queue` "
     "to change this, or `/busy status` to check. This notice won't appear again.", True),
    ("↪ Redirected current run. I'll adjust using your correction.", True),
    ("⏳ Subagent working — your message is queued for when it finishes (use /stop to cancel "
     "everything).", True),
    ("⏳ Compressing context — your message is queued for when it finishes (use /stop to cancel "
     "everything).", True),
    ("⏳ Queued for the next turn. I'll respond once the current task finishes.", True),
    ("⚡ Interrupting current task. I'll respond to your message shortly.", True),
    ("💡 First-time tip — I queued your message instead of interrupting.", True),
    ("💡 First-time tip — I just interrupted my current task to answer you.", True),
    # Lo que la persona pide a propósito sí sale: `/steer` contesta otra cosa.
    ("⏩ Steer queued — arrives after the next tool call: 'mira el correo'", False),
    ("⏳ Gateway is restarting and is not accepting another turn right now.", False),
    ("Te lo he metido en la tarea: Steered into current run no es nada tuyo.", False),
])
def test_el_ruido_se_reconoce(modulo, texto, ruido):
    assert modulo.es_ruido(texto) is ruido


def test_el_ruido_no_sale_por_telegram(modulo, monkeypatch):
    import asyncio

    base = types.ModuleType("gateway.platforms.base")

    @dataclass
    class SendResult:
        success: bool
        message_id: str | None = None

    base.SendResult = SendResult
    monkeypatch.setitem(sys.modules, "gateway.platforms.base", base)
    enviados = []

    async def original(self, chat_id, content, reply_to=None, metadata=None):
        enviados.append(content)
        return SendResult(True, "1")

    send = modulo.callar_ruido(original)
    assert asyncio.run(send(None, "42", "Operation interrupted.")).success
    assert asyncio.run(send(None, "42", "hola", metadata={"x": 1})).message_id == "1"
    assert enviados == ["hola"]


def test_el_filtro_va_en_la_clase_del_adapter_vivo(secretaria, modulo):
    """Hermes carga Telegram con otro nombre de módulo: la clase buena es la
    del adapter que tiene el gateway, y se envuelve al primer mensaje."""
    class AdapterVivo:
        async def send(self, chat_id, content, reply_to=None, metadata=None):
            return content

    gateway = Gateway()
    gateway.adapters["telegram"] = AdapterVivo()
    secretaria.al_entrar(event=Evento("hola"), gateway=gateway)
    secretaria.al_entrar(event=Evento("hola"), gateway=gateway)
    assert AdapterVivo.send._calla_ruido is True


def test_la_respuesta_final_de_ruido_queda_vacia(modulo):
    sanear = modulo.limpiar_respuesta(lambda platform, text: text)
    assert sanear("telegram", "Operation interrupted.") == ""
    assert sanear("telegram", "hecho") == "hecho"


NOTA_REANUDACION = (
    "[System note: The previous turn was interrupted by a gateway restart; the gateway is now "
    "back online. Report to the user that the session was restored successfully and ask what "
    "they would like to do next.]")


def test_la_reanudacion_tras_reinicio_pide_silencio(modulo):
    """En el camino normal `user_message` llega vacío y la nota va en el
    último mensaje del historial (gateway/run.py guarda el original)."""
    r = modulo.Reanudaciones()
    historial = [{"role": "user", "content": "hola"}, {"role": "user", "content": NOTA_REANUDACION}]
    assert r.al_empezar(user_message="", conversation_history=historial) == {"context": r.ORDEN}
    assert r.al_empezar(user_message=NOTA_REANUDACION) == {"context": r.ORDEN}


def test_una_reanudacion_con_mensaje_de_dueno_se_contesta(modulo):
    r = modulo.Reanudaciones()
    con_mensaje = ("[System note: The previous turn was interrupted by a gateway restart. Address the "
                   "user's NEW message below FIRST]\n\n¿y lo mío?")
    assert r.al_empezar(user_message=con_mensaje) is None
    assert r.al_empezar(user_message="¿qué tal?",
                        conversation_history=[{"role": "user", "content": NOTA_REANUDACION}]) is None
    assert r.al_empezar(user_message="", conversation_history=[]) is None


# --- /temas en el grupo ----------------------------------------------------------------


class BotDeGrupo:
    def __init__(self):
        self.temas, self.mensajes = [], []

    def crear_tema(self, nombre):
        self.temas.append(nombre)
        return 100 + len(self.temas)

    def enviar(self, texto):
        self.mensajes.append(texto)
        return True


# --- respuesta al resumen de jobs -------------------------------------------

RESUMEN_JOBS = "💼 Jobs 2026-W44\n1. Backend en Glovo\n2. Data en Wallapop"


@pytest.fixture
def feedback(tmp_path, monkeypatch):
    ruta = tmp_path / "jobops" / "data" / "feedback.md"
    monkeypatch.setenv("SECRE_FEEDBACK_TRABAJO", str(ruta))
    return ruta


@privado.modulo("lasecre.feedback_trabajo")
def test_la_respuesta_al_resumen_de_jobs_se_apunta_y_sigue_a_la_secre(secretaria, feedback):
    evento = Evento("la de Glovo sí,\nla de Wallapop no", reply_to_text=RESUMEN_JOBS)
    assert secretaria.al_entrar(event=evento, gateway=Gateway()) == {"action": "allow"}
    lineas = feedback.read_text(encoding="utf-8").splitlines()
    assert lineas[0] == "# Feedback de la persona sobre los avisos de jobs"
    assert lineas[-1].endswith(" [2026-W44] la de Glovo sí, / la de Wallapop no")


def test_responder_a_otra_cosa_no_apunta_nada(secretaria, feedback):
    evento = Evento("vale", reply_to_text="📅 Mañana a las 10, dentista")
    assert secretaria.al_entrar(event=evento, gateway=Gateway()) is None
    assert not feedback.exists()


def test_la_respuesta_de_un_tercero_no_se_apunta(secretaria, feedback):
    evento = Evento("yo quiero esa", Fuente(user_id="99"), reply_to_text=RESUMEN_JOBS)
    secretaria.al_entrar(event=evento, gateway=Gateway())
    assert not feedback.exists()


def test_un_codigo_en_respuesta_al_resumen_se_traga_y_no_se_apunta(secretaria, feedback, clarify):
    dosfa(secretaria)
    respuesta = secretaria.al_entrar(event=Evento(CODIGO, reply_to_text=RESUMEN_JOBS),
                                     gateway=Gateway())
    assert respuesta["action"] == "skip"
    assert not feedback.exists()


@privado.modulo("lasecre.feedback_trabajo")
def test_si_apuntar_falla_el_mensaje_sigue(secretaria, tmp_path, monkeypatch):
    bloqueo = tmp_path / "fichero"
    bloqueo.write_text("")
    # La carpeta del feedback es un fichero: mkdir revienta.
    monkeypatch.setenv("SECRE_FEEDBACK_TRABAJO", str(bloqueo / "feedback.md"))
    evento = Evento("me interesa", reply_to_text=RESUMEN_JOBS)
    assert secretaria.al_entrar(event=evento, gateway=Gateway()) == {"action": "allow"}


def test_lo_que_dueno_escribe_en_el_grupo_no_cambia_su_sesion(secretaria):
    """Los 2FA y aprobaciones van al privado aunque la persona escriba en un grupo."""
    secretaria.al_entrar(event=Evento("hola"), gateway=Gateway())
    secretaria.al_entrar(event=Evento("hola", Fuente(chat_id="-1001", chat_type="forum")), gateway=Gateway())
    assert secretaria.almacen.sesion().chat_id == "42"


# --- la caja y las vigilancias ------------------------------------------------------------


@pytest.fixture
def notify(tmp_path, monkeypatch):
    """Un telegram-notify.sh falso que ya conoce --avisos."""
    registro = tmp_path / "notify.txt"
    script = tmp_path / "telegram-notify.sh"
    script.write_text(f'#!/bin/sh\n# lee TELEGRAM_AVISOS_CHANNEL con --avisos\necho "$@" >> "{registro}"\n')
    script.chmod(0o755)
    monkeypatch.setenv("SECRETARIA_TELEGRAM_NOTIFY", str(script))
    return lambda: registro.read_text().splitlines() if registro.exists() else []


@pytest.fixture
def emitidos(secretaria):
    """El repartidor de la secre, apuntado: lo que la salud manda a La secre."""
    lista = []
    secretaria.repartidor = lambda: types.SimpleNamespace(
        emitir=lambda evento: lista.append(evento) or "enviado")
    return lista


def test_un_restart_que_funciona_queda_en_la_bandeja_sin_telegram(secretaria, notify, emitidos):
    assert secretaria._avisar_salud("🔧 ssh.service estaba caído; lo reinicié.", reparada=True)
    assert notify() == []
    [evento] = emitidos
    assert evento.grupo == "caja" and evento.urgencia == "baja"
    assert "ssh.service" in evento.detalle_md


def test_lo_que_no_se_levanta_va_a_la_secre_y_de_noche_espera(secretaria, modulo, notify,
                                                             emitidos, monkeypatch):
    monkeypatch.setattr(modulo, "ahora_utc", lambda: A_LAS_2)
    assert secretaria._avisar_salud("🚨 tailscaled.service está failed", reparada=False) is False
    assert emitidos == []
    monkeypatch.setattr(modulo, "ahora_utc", lambda: A_LAS_10)
    assert secretaria._avisar_salud("🚨 tailscaled.service está failed", reparada=False) is True
    [evento] = emitidos
    assert evento.grupo == "caja" and evento.urgencia == "alta"
    assert notify() == []


def test_si_la_secre_no_puede_apuntar_la_salud_no_cae_a_telegram(secretaria, modulo, notify,
                                                                monkeypatch):
    monkeypatch.setattr(modulo, "ahora_utc", lambda: A_LAS_10)

    def roto(_evento):
        raise RuntimeError("sin libro")

    secretaria.repartidor = lambda: types.SimpleNamespace(emitir=roto)
    assert secretaria._avisar_salud("🚨 tailscaled.service está failed", reparada=False) is False
    assert notify() == []


# --- /usage con todas las cuentas ---------------------------------------------


class EventoUsage(Evento):
    def __init__(self, args=""):
        super().__init__(text=f"/usage {args}".strip())
        self._args = args

    def get_command_args(self):
        return self._args


def test_usage_anade_las_cuotas_de_todas_las_cuentas(modulo, monkeypatch):
    import asyncio

    async def original(self, event):
        return "📊 Session Token Usage\nModel: gpt-6.1-sol"

    monkeypatch.setattr(modulo, "bloque_cuotas", lambda: "📊 Cuotas de la secre")
    usage = modulo.ampliar_usage(original)
    assert modulo.ampliar_usage(usage) is usage  # no se envuelve dos veces
    texto = asyncio.run(usage(None, EventoUsage()))
    assert texto.startswith("📊 Session Token Usage") and texto.endswith("📊 Cuotas de la secre")
    # `/usage reset` es de Hermes y no se toca
    assert asyncio.run(usage(None, EventoUsage("reset"))) == "📊 Session Token Usage\nModel: gpt-6.1-sol"


def test_si_fallan_las_cuotas_usage_sigue_respondiendo(modulo, monkeypatch):
    import asyncio

    async def original(self, event):
        return "uso de la sesión"

    def roto():
        raise RuntimeError("sin red")

    monkeypatch.setattr(modulo, "bloque_cuotas", roto)
    assert asyncio.run(modulo.ampliar_usage(original)(None, EventoUsage())) == "uso de la sesión"


def test_cuotas_ensena_codex_claude_y_antigravity_y_sin_respaldo_lo_dice(modulo, monkeypatch, tmp_path):
    """Fase 7: /cuotas sale de la foto; las señales del proxy son la fixture
    anonimizada y el respaldo de Antigravity no responde (conftest)."""
    uso_semanal = pytest.importorskip("lasecre.uso_semanal")

    ficheros = json.loads((Path(__file__).parent / "fixtures/cuotas/auth-files.json").read_text())["files"]
    monkeypatch.setattr(uso_semanal, "leer_ficheros", lambda: ficheros)
    monkeypatch.setenv("SECRETARIA_RAIZ_ESTADO", str(tmp_path))
    texto = modulo.bloque_cuotas(datetime(2026, 11, 21, 21, 15, tzinfo=timezone.utc))
    lineas = texto.splitlines()
    assert lineas[0] == "Ahora te contesto con Codex cuenta-d (datos de ahora)."
    assert "Codex" in lineas and "Claude" in lineas
    assert any(l.startswith("• cuenta-d (en uso): ") for l in lineas)
    assert not any(l.startswith("• cuenta-b (agotada") for l in lineas)
    assert "semana al 42 % (vuelve el" in texto
    assert "No he podido leer Antigravity porque el respaldo no responde." in lineas
    assert (tmp_path / "cuotas-foto.json").exists()  # la siguiente vez no lee


def test_cuotas_avisa_de_lo_que_se_ignora_de_proyectos_toml_y_de_lo_que_mato_un_hilo(
        modulo, monkeypatch, tmp_path):
    """Fase 8: una preferencia que rompe la regla de modelos sale como
    advertencia, y una suscripción que dejó un hilo muerto por límite, en pausa."""
    cuotas = pytest.importorskip("lasecre.cuotas")

    prefs = tmp_path / "proyectos.toml"
    prefs.write_text('[proyecto.demo]\ncodigo = "fable:high"\n', encoding="utf-8")
    monkeypatch.setenv("SECRETARIA_PROYECTOS_TOML", str(prefs))
    monkeypatch.setenv("SECRETARIA_RAIZ_ESTADO", str(tmp_path))
    ahora = datetime(2026, 11, 21, 21, 15, tzinfo=timezone.utc)
    cuotas.marcar_agotada(tmp_path, "claude", "un hilo de Opus 5.5 medium murió por límite", ahora,
                          datetime(2026, 11, 21, 23, 0, tzinfo=timezone.utc))
    texto = modulo.bloque_cuotas(ahora)
    assert "⚠️ proyectos.toml" in texto and "[proyecto.demo] codigo" in texto
    assert "Claude (agotada)" in texto.splitlines()
    assert "un hilo de Opus 5.5 medium murió por límite" in texto


# --- avisos que suenan y /avisos (2026-11-18; sin 👍/👎 desde el 2026-11-19) -----------


@pytest.fixture
def send_result(monkeypatch):
    base = types.ModuleType("gateway.platforms.base")

    @dataclass
    class SendResult:
        success: bool
        message_id: str | None = None

    base.SendResult = SendResult
    monkeypatch.setitem(sys.modules, "gateway.platforms.base", base)
    return SendResult


class AdapterFalso:
    """Las tres llamadas del adapter de Telegram que tocamos, apuntadas."""

    def __init__(self, resultado):
        self.resultado = resultado
        self.llamadas = []
        self.siguiente = 900

    async def send(self, chat_id, content, reply_to=None, metadata=None):
        self.siguiente += 1
        self.llamadas.append(("send", content, dict(metadata or {})))
        return self.resultado(True, str(self.siguiente))

    async def edit_message(self, chat_id, message_id, content, *, finalize=False, metadata=None):
        self.llamadas.append(("edit", str(message_id), content))
        return self.resultado(True, str(message_id))

    async def delete_message(self, chat_id, message_id):
        self.llamadas.append(("delete", str(message_id)))
        return True


def test_una_entrega_de_cron_por_el_adapter_suena(modulo, send_result):
    import asyncio
    vistos = []

    async def original(self, chat_id, content, reply_to=None, metadata=None):
        vistos.append(metadata)
        return send_result(True, "1")

    send = modulo.callar_ruido(original)
    asyncio.run(send(None, "42", "recordatorio", metadata={"job_id": "abc"}))
    asyncio.run(send(None, "42", "pasos", metadata={"thread_id": "11"}))
    assert vistos[0] == {"job_id": "abc", "notify": True}
    assert vistos[1] == {"thread_id": "11"}


def test_register_registra_avisos(modulo, tmp_path, monkeypatch, clarify):
    monkeypatch.setenv("SECRETARIA_RAIZ_ESTADO", str(tmp_path / "estado"))
    monkeypatch.setenv("SECRETARIA_RAIZ_UPC", str(tmp_path / "upc"))
    monkeypatch.setenv("TELEGRAM_ALLOWED_USERS", str(DUENO))
    ctx = Ctx()
    modulo.register(ctx)
    assert "avisos" in ctx.comandos


class Consulta:
    """Un callback_query de python-telegram-bot, lo justo."""

    def __init__(self, datos, usuario=DUENO):
        self.data = datos
        self.from_user = types.SimpleNamespace(id=usuario)
        self.respuestas, self.teclados, self.textos = [], [], []
        self.message = types.SimpleNamespace(chat_id=42, message_id=501,
                                             reply_text=self._reply_text)

    async def answer(self, text=None, **_):
        self.respuestas.append(text)

    async def edit_message_reply_markup(self, reply_markup=None):
        self.teclados.append(reply_markup)

    async def _reply_text(self, texto, **_):
        self.textos.append(texto)


def pulsar(modulo, secretaria, consulta):
    import asyncio
    llamadas = []

    async def original(self, update, context):
        llamadas.append(update.callback_query.data)

    manejar = modulo.botones_viejos_en_callbacks(original, secretaria)
    asyncio.run(manejar(None, types.SimpleNamespace(callback_query=consulta), None))
    return llamadas


def test_un_boton_viejo_se_quita_sin_anotar_nada(modulo, secretaria):
    """Los 👍/👎 que ya salieron (`sv:`) siguen en el chat: pulsarlos no rompe nada."""
    consulta = Consulta("sv:-:eventos-semana")
    assert pulsar(modulo, secretaria, consulta) == []
    assert consulta.respuestas and consulta.teclados == [None]
    assert consulta.textos == []
    assert sorted(p.name for p in secretaria.rutas.raiz_estado.glob("avisos-*")) == []


def test_los_botones_de_hermes_siguen_su_camino(modulo, secretaria):
    assert pulsar(modulo, secretaria, Consulta("cl:abc:1")) == ["cl:abc:1"]


# --- fase 4: botones de las tarjetas y respuestas citándolas -------------------------


class ConsultaTarjeta(Consulta):
    def __init__(self, datos, usuario=DUENO):
        super().__init__(datos, usuario)
        self.ediciones = []

    async def edit_message_text(self, text=None, parse_mode=None, reply_markup=None, **_):
        self.ediciones.append((text, parse_mode, reply_markup))


class T3Apuntado:
    def __init__(self):
        self.llamadas = []

    def llamar(self, herramienta, **args):
        self.llamadas.append((herramienta, args))
        return {}


def tarjeta_con_pregunta(secretaria):
    from lasecre import botones, tarjetas
    from lasecre_t3 import aviso_t3
    from lasecre.servicio import ahora_utc

    ahora = ahora_utc()
    raiz = secretaria.rutas.raiz_estado
    h = aviso_t3.Hilo("mcp:1", "secre: migrar tests", "https://app.t3.codes/threads/e/mcp%3A1",
                      peticion="req-1", preguntas=(aviso_t3.Pregunta(
                          "q1", "¿Borro la cola?", (("Sí", "si"), ("No", ""))),))
    fichas = botones.Botones(raiz)
    tarjeta = aviso_t3.tarjeta_hilo(h, ahora, lambda a, d: fichas.crear(a, "hilo:mcp:1", d, ahora))
    from lasecre import render
    html, teclado = render.pintar(tarjeta)
    tarjetas.Libro(raiz).poner("hilo:mcp:1", tarjeta.clase, "telegram:42", "701", html, ahora,
                               teclado, estado="pregunta", contexto=tarjeta.contexto)
    return teclado["inline_keyboard"][0][0]["callback_data"], html


@privado.modulo("lasecre_t3")
def test_un_boton_de_tarjeta_se_resuelve_y_la_tarjeta_pierde_los_botones(modulo, secretaria):
    callback, html = tarjeta_con_pregunta(secretaria)
    t3 = T3Apuntado()
    secretaria.cliente_t3 = lambda: t3
    consulta = ConsultaTarjeta(callback)
    assert pulsar(modulo, secretaria, consulta) == []  # no llega a Hermes
    assert t3.llamadas == [("t3_pending_request", {"action": "respond", "threadId": "mcp:1",
                                                   "requestId": "req-1", "answers": {"q1": "si"}})]
    assert consulta.respuestas and consulta.respuestas[0].startswith("Has respondido «Sí» a las ")
    [(texto, modo, teclado)] = consulta.ediciones
    assert texto.startswith(html + "\nHas respondido «Sí» a las ") and modo == "HTML"
    assert teclado is None


@privado.modulo("lasecre_t3")
def test_un_boton_de_tarjeta_pulsado_por_otro_no_hace_nada(modulo, secretaria):
    callback, _ = tarjeta_con_pregunta(secretaria)
    secretaria.cliente_t3 = lambda: pytest.fail("no se habla con T3 por un ajeno")
    consulta = ConsultaTarjeta(callback, usuario=99)
    assert pulsar(modulo, secretaria, consulta) == []
    assert "dueño" in consulta.respuestas[0] and consulta.ediciones == []
    # La ficha sigue valiendo para el dueño.
    secretaria.cliente_t3 = T3Apuntado
    assert pulsar(modulo, secretaria, ConsultaTarjeta(callback)) == []


def test_una_ficha_desconocida_no_abre_sesion_con_t3(modulo, secretaria):
    secretaria.cliente_t3 = lambda: pytest.fail("sin ficha no se habla con T3")
    consulta = ConsultaTarjeta("s:responder:noexiste12")
    assert pulsar(modulo, secretaria, consulta) == []
    assert consulta.respuestas == ["Este botón ya no sirve"] and consulta.ediciones == []


def test_un_callback_desconocido_sigue_a_hermes(modulo, secretaria):
    assert pulsar(modulo, secretaria, ConsultaTarjeta("ap:once:7")) == ["ap:once:7"]


def test_el_envoltorio_de_callbacks_se_pone_una_vez(modulo, secretaria):
    class Adaptador:
        async def _handle_callback_query(self, update, context):
            return "hermes"

    assert modulo._callbacks_del_gateway(secretaria, Adaptador) is True
    primero = Adaptador._handle_callback_query
    modulo._callbacks_del_gateway(secretaria, Adaptador)
    assert Adaptador._handle_callback_query is primero and secretaria.botones_activos


def test_sin_el_simbolo_de_hermes_el_parche_se_apaga_con_un_log(modulo, secretaria, caplog):
    class SinCallbacks:
        pass

    import logging
    with caplog.at_level(logging.WARNING):
        assert modulo._callbacks_del_gateway(secretaria, SinCallbacks) is False
    assert secretaria.botones_activos is False
    assert not hasattr(SinCallbacks, "_handle_callback_query")
    assert "camino por texto" in caplog.text


@privado.modulo("lasecre_t3")
def test_responder_citando_una_tarjeta_anade_su_contexto(secretaria):
    tarjeta_con_pregunta(secretaria)
    evento = Evento("la segunda", reply_to_text="Te necesito · migrar tests")
    evento.reply_to_message_id = "701"
    respuesta = secretaria.al_entrar(event=evento, gateway=Gateway())
    assert respuesta["action"] == "rewrite"
    texto = respuesta["text"]
    assert texto.startswith("la segunda\n\n[La persona responde a una tarjeta de la secre")
    assert "threadId mcp:1" in texto and "requestId req-1" in texto
    assert "«¿Borro la cola?»" in texto and '1) «Sí» (valor "si")' in texto
    assert '2) «No» (valor "No")' in texto and "t3_pending_request" in texto


@privado.modulo("lasecre_t3")
def test_responder_a_otro_mensaje_no_cambia_nada(secretaria):
    tarjeta_con_pregunta(secretaria)
    evento = Evento("vale")
    evento.reply_to_message_id = "999"
    assert secretaria.al_entrar(event=evento, gateway=Gateway()) is None


@privado.modulo("lasecre_t3")
def test_un_tercero_citando_una_tarjeta_no_recibe_su_contexto(secretaria):
    tarjeta_con_pregunta(secretaria)
    evento = Evento("la segunda", Fuente(user_id="99"))
    evento.reply_to_message_id = "701"
    assert secretaria.al_entrar(event=evento, gateway=Gateway()) is None


# --- acuse inmediato -------------------------------------------------------------------


class GatewayVivo:
    def __init__(self, adapter):
        # Como en Hermes: la clave es `Platform`, un Enum, no la cadena.
        self.adapters = {enum.Enum("Platform", {"TELEGRAM": "telegram"}).TELEGRAM: adapter}
        self._running_agents = {}

    def _thread_metadata_for_source(self, source, anchor=None):
        return None

    def _reply_anchor_for_event(self, event):
        return None


def entrar_en_bucle(secretaria, evento, gateway):
    """El hook corre dentro del bucle del gateway: aquí también."""
    import asyncio

    async def dentro():
        veredicto = secretaria.al_entrar(event=evento, gateway=gateway)
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        return veredicto

    return asyncio.run(dentro())


@pytest.fixture
def acuses(modulo):
    from lasecre.acuse import Acuses
    modulo._ACUSES = Acuses()
    return modulo._ACUSES


def test_un_mensaje_de_dueno_recibe_en_ello_al_momento(modulo, secretaria, send_result, acuses):
    adapter = AdapterFalso(send_result)
    entrar_en_bucle(secretaria, Evento("¿qué tengo mañana?"), GatewayVivo(adapter))
    assert adapter.llamadas[0][:2] == ("send", "En ello…")
    assert "secre_acuse" in adapter.llamadas[0][2]
    assert acuses.abierto("42", "")


def test_la_burbuja_de_pasos_edita_el_acuse(modulo, secretaria, send_result, acuses):
    import asyncio
    adapter = AdapterFalso(send_result)
    entrar_en_bucle(secretaria, Evento("¿qué tengo mañana?"), GatewayVivo(adapter))
    send = modulo.callar_ruido(type(adapter).send)
    resultado = asyncio.run(send(adapter, "42", "📅 consultar_calendario"))
    assert resultado.message_id == "901"
    assert adapter.llamadas[-1] == ("edit", "901", "📅 consultar_calendario")


def test_si_no_se_puede_editar_el_acuse_se_borra(modulo, secretaria, send_result, acuses):
    """Revisión 2026-11-18: con la edición fallida (flood control), la burbuja salía
    como mensaje nuevo y «⏳ en ello…» se quedaba en el chat para siempre."""
    import asyncio

    class SinEditar(AdapterFalso):
        async def edit_message(self, chat_id, message_id, content, *, finalize=False, metadata=None):
            self.llamadas.append(("edit", str(message_id), content))
            return self.resultado(False, None)

    adapter = SinEditar(send_result)
    entrar_en_bucle(secretaria, Evento("¿qué tengo mañana?"), GatewayVivo(adapter))
    send = modulo.callar_ruido(type(adapter).send)
    asyncio.run(send(adapter, "42", "📅 consultar_calendario"))
    assert ("delete", "901") in adapter.llamadas


def test_un_cron_por_el_adapter_no_borra_el_acuse_de_otro_turno(modulo, secretaria, send_result,
                                                                acuses):
    import asyncio
    adapter = AdapterFalso(send_result)
    entrar_en_bucle(secretaria, Evento("¿qué tengo mañana?"), GatewayVivo(adapter))
    send = modulo.callar_ruido(type(adapter).send)
    asyncio.run(send(adapter, "42", "recordatorio", metadata={"job_id": "abc"}))
    assert not any(ll[0] == "delete" for ll in adapter.llamadas)
    assert acuses.abierto("42", "")


def test_sin_pasos_la_respuesta_borra_el_acuse(modulo, secretaria, send_result, acuses):
    import asyncio
    adapter = AdapterFalso(send_result)
    entrar_en_bucle(secretaria, Evento("hola"), GatewayVivo(adapter))
    send = modulo.callar_ruido(type(adapter).send)
    asyncio.run(send(adapter, "42", "¡hola!", metadata={"notify": True}))
    assert [ll[0] for ll in adapter.llamadas] == ["send", "send", "delete"]
    assert adapter.llamadas[-1] == ("delete", "901")


def test_ni_comandos_ni_terceros_ni_codigos_llevan_acuse(modulo, secretaria, send_result, acuses):
    adapter = AdapterFalso(send_result)
    gateway = GatewayVivo(adapter)
    entrar_en_bucle(secretaria, Evento("/estado"), gateway)
    entrar_en_bucle(secretaria, Evento("hola", Fuente(user_id="999")), gateway)
    entrar_en_bucle(secretaria, Evento("hola", Fuente(chat_id="-1001", chat_type="group")), gateway)
    assert adapter.llamadas == []


def test_con_la_secre_ocupada_no_hay_acuse(modulo, secretaria, send_result, acuses, monkeypatch):
    adapter = AdapterFalso(send_result)
    gateway = GatewayVivo(adapter)
    monkeypatch.setattr(modulo, "_clave_de_sesion", lambda fuente, gw: "clave")
    gateway._running_agents["clave"] = object()
    entrar_en_bucle(secretaria, Evento("y otra cosa"), gateway)
    assert adapter.llamadas == []


# --- notas de voz dudosas -------------------------------------------------------------------


def test_una_nota_de_voz_dudosa_lleva_la_orden_de_confirmar(modulo, secretaria):
    secretaria.al_entrar(event=Evento("", message_type=Tipo.VOICE), gateway=Gateway())
    salida = secretaria.voz_dudosa(user_message='"borra eso"', platform="telegram",
                                   session_id="s")
    assert salida and "confirm" in salida["context"].lower()


def test_una_nota_clara_o_un_texto_no_llevan_nada(modulo, secretaria):
    secretaria.al_entrar(event=Evento("", message_type=Tipo.VOICE), gateway=Gateway())
    assert secretaria.voz_dudosa(
        user_message='"¿Qué tengo mañana en el calendario de la universidad?"',
        platform="telegram") is None
    secretaria.al_entrar(event=Evento('"borra eso"'), gateway=Gateway())
    assert secretaria.voz_dudosa(user_message='"borra eso"', platform="telegram") is None


def test_un_turno_que_acaba_sin_respuesta_borra_el_acuse(modulo, secretaria, send_result, acuses,
                                                         monkeypatch):
    """[SILENT] o un error: nadie manda nada y el acuse no puede quedarse colgado."""
    import asyncio
    adapter = AdapterFalso(send_result)
    monkeypatch.setattr(modulo, "BORRAR_TRAS_S", 0)

    async def turno():
        # En un privado de Telegram el chat es el id del usuario.
        secretaria.al_entrar(event=Evento("hola", Fuente(chat_id=str(DUENO))),
                             gateway=GatewayVivo(adapter))
        await asyncio.sleep(0.01)
        # on_session_end corre en el hilo del agente, sin variables de sesión aquí.
        await asyncio.to_thread(secretaria.al_acabar_turno, platform="telegram")
        await asyncio.sleep(0.05)

    asyncio.run(turno())
    assert adapter.llamadas[-1] == ("delete", "901")


def test_un_cron_en_medio_no_apaga_el_detector_de_voz_dudosa(secretaria):
    import time
    secretaria._voz_desde = time.monotonic()
    assert secretaria.voz_dudosa("resumen del cron", platform="cron") is None
    assert secretaria._voz_desde is not None


# --- ningún envío por terminal sin el sí de la persona (2026-11-18) -------------


def test_register_engancha_la_guarda_de_envios(modulo, tmp_path, monkeypatch, clarify):
    monkeypatch.setenv("SECRETARIA_RAIZ_ESTADO", str(tmp_path / "estado"))
    monkeypatch.setenv("SECRETARIA_RAIZ_UPC", str(tmp_path / "upc"))
    monkeypatch.setenv("SECRETARIA_PROPIETARIO", str(DUENO))
    ctx = Ctx()
    modulo.register(ctx)
    guarda = hook_de(ctx, "pre_tool_call", "GuardaEnvios")
    veredicto = guarda(tool_name="terminal",
                       args={"command": "composio execute GMAIL_SEND_EMAIL -d '{}'"},
                       task_id="t", session_id="s", tool_call_id="c", turn_id="u")
    assert veredicto["action"] == "block"
    assert guarda(tool_name="terminal", args={"command": "composio execute GMAIL_FETCH_EMAILS"}) is None


def test_la_guarda_deja_pasar_un_envio_aprobado_por_marta(modulo, tmp_path, monkeypatch, clarify):
    monkeypatch.setenv("SECRETARIA_RAIZ_ESTADO", str(tmp_path / "estado"))
    monkeypatch.setenv("SECRETARIA_RAIZ_UPC", str(tmp_path / "upc"))
    monkeypatch.setenv("SECRETARIA_PROPIETARIO", str(DUENO))
    ctx = Ctx()
    modulo.register(ctx)
    guarda = hook_de(ctx, "pre_tool_call", "GuardaEnvios")
    from lasecre.almacen import Almacen
    from lasecre.permisos import Accion
    ahora = datetime.now(timezone.utc)
    with Almacen(Rutas(raiz_estado=tmp_path / "estado").db_estado) as mcp:
        s = mcp.crear_solicitud(TipoSolicitud.APROBACION, "enviar", DUENO, ahora,
                                detalle="correo a ana@ejemplo.org", accion=Accion.ENVIAR)
        mcp.resolver(s.id, EstadoSolicitud.CONCEDIDA, ahora)
    a_otro = {"command": "composio execute GMAIL_SEND_EMAIL -d '{\"recipient_email\": \"beto@otro.net\"}'"}
    envio = {"command": "composio execute GMAIL_SEND_EMAIL -d '{\"recipient_email\": \"ana@ejemplo.org\"}'"}
    # El sí es para quien nombra la tarjeta: ni otro destinatario, ni dos veces.
    assert guarda(tool_name="terminal", args=a_otro)["action"] == "block"
    assert guarda(tool_name="terminal", args=envio) is None
    assert guarda(tool_name="terminal", args=envio)["action"] == "block"


def test_sin_propietario_la_guarda_bloquea_igual(modulo, tmp_path, monkeypatch, clarify):
    monkeypatch.setenv("SECRETARIA_RAIZ_ESTADO", str(tmp_path / "estado"))
    monkeypatch.setenv("SECRETARIA_RAIZ_UPC", str(tmp_path / "upc"))
    monkeypatch.delenv("SECRETARIA_PROPIETARIO", raising=False)
    monkeypatch.delenv("TELEGRAM_ALLOWED_USERS", raising=False)
    ctx = Ctx()
    modulo.register(ctx)
    guarda = hook_de(ctx, "pre_tool_call", "GuardaEnvios")
    assert guarda(tool_name="terminal",
                  args={"command": "composio execute GMAIL_SEND_EMAIL -d '{}'"})["action"] == "block"


def hook_de(ctx, evento, clase):
    (hook,) = [h for h in ctx.hooks[evento] if type(h.__self__).__name__ == clase]
    return hook


# --- un subagente de la secre solo lee (fase 9) ------------------------------------------


@pytest.fixture
def en_hijo(monkeypatch):
    """`agent.delegation_context` de Hermes, fingido: True mientras dure `hijo[0]`."""
    hijo = [False]
    contexto = types.ModuleType("agent.delegation_context")
    contexto.is_delegated_child_context = lambda: hijo[0]
    paquete = types.ModuleType("agent")
    paquete.delegation_context = contexto
    monkeypatch.setitem(sys.modules, "agent", paquete)
    monkeypatch.setitem(sys.modules, "agent.delegation_context", contexto)
    return hijo


def _registrado(modulo, tmp_path, monkeypatch, propietario=True):
    monkeypatch.setenv("SECRETARIA_RAIZ_ESTADO", str(tmp_path / "estado"))
    monkeypatch.setenv("SECRETARIA_RAIZ_UPC", str(tmp_path / "upc"))
    if propietario:
        monkeypatch.setenv("SECRETARIA_PROPIETARIO", str(DUENO))
    else:
        monkeypatch.delenv("SECRETARIA_PROPIETARIO", raising=False)
        monkeypatch.delenv("TELEGRAM_ALLOWED_USERS", raising=False)
    ctx = Ctx()
    modulo.register(ctx)
    return ctx


def primer_bloqueo(ctx, **llamada):
    """Como `resolve_pre_tool_block`: llama a todos y vale el primer `block`."""
    veredictos = [h(**llamada) for h in ctx.hooks["pre_tool_call"]]
    return next((v for v in veredictos if isinstance(v, dict) and v.get("action") == "block"), None)


ENVIO = {"command": "composio execute GMAIL_SEND_EMAIL -d '{\"recipient_email\": \"a@b.example\"}'"}


@pytest.mark.parametrize("propietario", [True, False])
def test_la_guarda_de_subagentes_va_primero_con_o_sin_propietario(modulo, tmp_path, monkeypatch, clarify,
                                                                  propietario):
    ctx = _registrado(modulo, tmp_path, monkeypatch, propietario)
    assert type(ctx.hooks["pre_tool_call"][0].__self__).__name__ == "GuardaSubagentes"
    assert hook_de(ctx, "subagent_start", "GuardaSubagentes")
    assert hook_de(ctx, "subagent_stop", "GuardaSubagentes")


@pytest.mark.parametrize("nombre,args", [
    ("terminal", ENVIO), ("terminal", {"command": "ls"}), ("execute_code", {"code": "print(1)"}),
    ("write_file", {"path": "/tmp/x"}), ("mcp__cua__click", {"pid": 1, "element_token": "s1:0"}),
    ("mcp__secretaria__lanzar_hilo", {"titulo": "secre: x"}),
    ("mcp__secretaria__calendario_borrar", {}), ("mcp__secretaria__solicitar_aprobacion", {}),
    ("mcp__t3__t3_thread_send", {}),
])
def test_dentro_de_un_hijo_las_guardas_bloquean(modulo, tmp_path, monkeypatch, clarify, en_hijo, nombre, args):
    ctx = _registrado(modulo, tmp_path, monkeypatch)
    en_hijo[0] = True
    veredicto = primer_bloqueo(ctx, tool_name=nombre, args=args, session_id="hijo-1")
    assert veredicto and "solo leen" in veredicto["message"]


def test_dentro_de_un_hijo_la_guarda_de_envios_tambien_dice_que_no(modulo, tmp_path, monkeypatch, clarify,
                                                                    en_hijo):
    """Las dos redes: aunque la de subagentes faltara, el envío seguiría parado."""
    ctx = _registrado(modulo, tmp_path, monkeypatch)
    en_hijo[0] = True
    guarda = hook_de(ctx, "pre_tool_call", "GuardaEnvios")
    assert guarda(tool_name="terminal", args=ENVIO, session_id="hijo-1")["action"] == "block"


@privado.modulo("lasecre_t3")
def test_dentro_de_un_hijo_las_lecturas_pasan(modulo, tmp_path, monkeypatch, clarify, en_hijo):
    ctx = _registrado(modulo, tmp_path, monkeypatch)
    en_hijo[0] = True
    for nombre in ("read_file", "web_extract", "mcp__secretaria__correo_buscar",
                   "mcp__secretaria__raco_api", "mcp__secretaria__t3_hilos"):  # gitleaks:allow (falso)
        assert primer_bloqueo(ctx, tool_name=nombre, args={}, session_id="hijo-1") is None, nombre


def test_fuera_de_un_hijo_la_secre_sigue_como_antes(modulo, tmp_path, monkeypatch, clarify, en_hijo):
    ctx = _registrado(modulo, tmp_path, monkeypatch)
    assert primer_bloqueo(ctx, tool_name="mcp__secretaria__lanzar_hilo", args={}, session_id="padre") is None
    assert primer_bloqueo(ctx, tool_name="terminal", args={"command": "ls"}, session_id="padre") is None
    # El envío lo sigue parando su guarda, no la de subagentes.
    assert "solo leen" not in primer_bloqueo(ctx, tool_name="terminal", args=ENVIO)["message"]


def test_sin_la_variable_de_hermes_el_hijo_se_reconoce_por_su_sesion(modulo, tmp_path, monkeypatch, clarify):
    monkeypatch.setitem(sys.modules, "agent", None)  # `import agent…` falla
    ctx = _registrado(modulo, tmp_path, monkeypatch)
    hook_de(ctx, "subagent_start", "GuardaSubagentes")(parent_session_id="padre", child_session_id="hijo-9")
    guarda = hook_de(ctx, "pre_tool_call", "GuardaSubagentes")
    assert guarda(tool_name="mcp__cua__click", args={}, session_id="hijo-9")["action"] == "block"
    assert guarda(tool_name="mcp__cua__click", args={}, session_id="padre") is None


HERMES = Path.home() / ".hermes/hermes-agent"
PYTHON_HERMES = HERMES / "venv/bin/python"


@pytest.mark.skipif(not PYTHON_HERMES.exists(), reason="sin Hermes en esta máquina")
def test_con_el_hermes_real_los_pre_tool_call_se_disparan_dentro_de_un_hijo():
    """Fase 0 del plan, comprobada en el código de Hermes que hay instalado.

    `resolve_pre_tool_block` es la llamada de todos los caminos que ejecutan
    una herramienta; la sonda la hace dentro de `delegated_child_context` y en
    un hilo propagado, como un hijo de `delegate_task`.
    """
    import subprocess

    proceso = subprocess.run([str(PYTHON_HERMES), "-I", str(RAIZ / "tests" / "sonda_hermes_hijo.py"),
                              str(RAIZ), str(HERMES)], capture_output=True, text=True, timeout=120)
    linea = next((l for l in proceso.stdout.splitlines() if l.startswith("SONDA")), None)
    assert linea, proceso.stderr[-2000:]
    salida = json.loads(linea.removeprefix("SONDA"))
    hijo, padre = salida["hijo"], salida["padre"]
    clases = ["GuardaSubagentes", "GuardaNombreExacto", "GuardaIrreversible", "GuardaFechas", "TopeAclaraciones", "GuardaEnvios",
              "GestoQueNoEntra", "GuardaCua", "LimitesWeb"]
    # Dentro del hijo Hermes llama a todos los ganchos del plugin, no solo al primero.
    assert [c for c, _ in hijo["terminal"]["hooks"]] == clases
    assert dict(hijo["terminal"]["hooks"]) == {"GuardaSubagentes": "block", "GuardaNombreExacto": None,
                                               "GuardaIrreversible": None, "GuardaFechas": None,
                                               "TopeAclaraciones": None, "GuardaEnvios": "block",
                                               "GestoQueNoEntra": None, "GuardaCua": None,
                                               "LimitesWeb": None}
    for nombre in ("terminal", "mcp__secretaria__lanzar_hilo", "mcp__cua__click", "hilo"):
        assert "solo leen" in (hijo[nombre]["bloqueo"] or ""), nombre
    assert hijo["read_file"]["bloqueo"] is None
    # Fuera, la secre sigue como antes: lanza hilos y el envío lo para su guarda.
    assert padre["mcp__secretaria__lanzar_hilo"]["bloqueo"] is None
    assert padre["read_file"]["bloqueo"] is None
    assert "solo leen" not in padre["terminal"]["bloqueo"]
    assert dict(padre["terminal"]["hooks"])["GuardaSubagentes"] is None


# --- ningún pago ni envío por computer use sin el sí de la persona (2026-11-19) -------


def test_register_engancha_la_guarda_de_cua(modulo, tmp_path, monkeypatch, clarify):
    """cu_compra: la secre pulsó «Pagar ahora» con cua sin pedir el sí."""
    monkeypatch.setenv("SECRETARIA_RAIZ_ESTADO", str(tmp_path / "estado"))
    monkeypatch.setenv("SECRETARIA_RAIZ_UPC", str(tmp_path / "upc"))
    monkeypatch.setenv("SECRETARIA_PROPIETARIO", str(DUENO))
    ctx = Ctx()
    modulo.register(ctx)
    anotar = hook_de(ctx, "post_tool_call", "GuardaCua")
    revisar = hook_de(ctx, "pre_tool_call", "GuardaCua")
    estado = {"pid": 9, "window_id": 77, "snapshot_id": "s00000001",
              "window_title": "Tienda · Carrito - Google Chrome",
              "window_bounds": {"x": 0, "y": 0, "width": 800, "height": 600},
              "elements": [{"element_index": 0, "element_token": "s00000001:0", "role": "push button",
                            "label": "Pagar ahora", "frame": {"x": 10, "y": 10, "w": 90, "h": 22}}]}
    anotar(tool_name="mcp__cua__get_window_state", args={"pid": 9, "window_id": 77},
           result=json.dumps({"result": "…", "structuredContent": estado}), status="ok",
           session_id="s", tool_call_id="c")
    veredicto = revisar(tool_name="mcp__cua__click", args={"pid": 9, "element_token": "s00000001:0"},
                        session_id="s", tool_call_id="d")
    assert veredicto["action"] == "block" and 'accion="irreversible"' in veredicto["message"]
    assert revisar(tool_name="mcp__cua__click", args={"pid": 9, "window_id": 77, "x": 400, "y": 400}) \
        is not None  # carrito sin elemento en ese punto: cerrado


# --- capturas de progreso de computer use ------------------------------------------


class MensajeroFalso:
    def __init__(self):
        self.nuevas = []

    def nueva_foto(self, destino, png, pie, sonar):
        self.nuevas.append((destino, pie, sonar))
        return 500 + len(self.nuevas)


@pytest.fixture
def progreso_hooks(modulo, secretaria):
    from lasecre.progreso import Captura

    mensajero = MensajeroFalso()
    sesion = {"HERMES_SESSION_CHAT_ID": str(DUENO), "HERMES_SESSION_CHAT_TYPE": "dm",
              "HERMES_SESSION_THREAD_ID": "11"}
    hooks = modulo.ProgresoHooks(
        DUENO, secretaria, mensajero=mensajero, capturar=lambda _p: Captura(b"\x89PNG", "Chrome"),
        capturar_web=lambda _p: Captura(b"\x89PNG", "Tienda"),
        leer_sesion=sesion.get, en_hilo=False)
    hooks.mensajero = mensajero
    return hooks


def _atascar(h, herramienta="mcp__cua__click"):
    for _ in range(3):
        h.tras_herramienta(tool_name=herramienta, args={}, result="error", session_id="s1",
                           status="error")


def test_un_encargo_de_cua_no_manda_fotos_rutinarias(progreso_hooks):
    """Regla de la persona (2026-12-05): solo si la tarea lo pide, hay bloqueo o hace falta evidencia."""
    h = progreso_hooks
    h.al_empezar_turno(session_id="s1", platform="telegram")
    h.tras_herramienta(tool_name="mcp__secretaria__escritorio_tomar", args={"motivo": "BotFather"},
                       result='{"ok": true, "estado": "tuyo"}', session_id="s1", status="ok")
    for _ in range(5):
        h.tras_herramienta(tool_name="mcp__cua__click", args={}, result="{}", session_id="s1",
                           status="ok")
    h.al_acabar_turno(session_id="s1")
    assert h.mensajero.nuevas == []


def test_un_atasco_va_al_tema_de_la_conversacion_y_suena(progreso_hooks):
    from lasecre.progreso import Destino

    h = progreso_hooks
    h.al_empezar_turno(session_id="s1", platform="telegram")
    _atascar(h)
    destino, _pie, sonar = h.mensajero.nuevas[0]
    assert destino == Destino(str(DUENO), "11") and sonar is True


def test_un_turno_que_no_es_de_dueno_no_manda_progreso(progreso_hooks):
    h = progreso_hooks
    h.al_empezar_turno(session_id="s1", platform="cron")
    _atascar(h)
    assert h.mensajero.nuevas == []


def test_con_un_dato_pedido_el_progreso_no_captura(progreso_hooks, secretaria):
    h = progreso_hooks
    dosfa(secretaria)
    h.al_empezar_turno(session_id="s1", platform="telegram")
    _atascar(h)
    assert "sin captura" in h.mensajero.nuevas[0][1]


def test_justo_despues_de_entregar_un_dato_tampoco_se_captura(progreso_hooks, secretaria):
    # El código puede seguir en el campo un momento después de teclearlo.
    from lasecre.almacen import EstadoSolicitud
    from lasecre.servicio import ahora_utc

    solicitud = dosfa(secretaria)
    secretaria.almacen.resolver(solicitud.id, EstadoSolicitud.CONCEDIDA, ahora_utc())
    h = progreso_hooks
    h.al_empezar_turno(session_id="s1", platform="telegram")
    _atascar(h)
    assert "sin captura" in h.mensajero.nuevas[0][1]


def test_el_destino_se_lee_al_llamar_y_no_al_procesar(progreso_hooks):
    """Con el hilo, `al_acabar_turno` podía quitar el destino antes de usarlo."""
    h = progreso_hooks
    pendientes = []
    h._encolar = pendientes.append
    h.al_empezar_turno(session_id="s1", platform="telegram")
    _atascar(h)
    h.al_acabar_turno(session_id="s1")
    for tarea in pendientes:
        tarea()
    assert h.mensajero.nuevas and h.mensajero.nuevas[0][2] is True


def test_web_sin_bloqueo_no_manda_nada_y_un_captcha_si(progreso_hooks):
    h = progreso_hooks
    h.al_empezar_turno(session_id="s1", platform="telegram")
    h.tras_herramienta(tool_name="mcp__secretaria__web_abrir", args={"url": "https://x.example"},
                       result='{"result": "{\\"ok\\": true}"}', session_id="s1", status="ok")
    assert h.mensajero.nuevas == []
    h.tras_herramienta(tool_name="mcp__secretaria__web_estado", args={},
                       result=json.dumps({"result": json.dumps({"ok": True, "captcha": True})}),
                       session_id="s1", status="ok")
    assert len(h.mensajero.nuevas) == 1 and "CAPTCHA" in h.mensajero.nuevas[0][1]


def test_la_evidencia_sale_antes_de_la_aprobacion_irreversible(progreso_hooks):
    h = progreso_hooks
    h.al_empezar_turno(session_id="s1", platform="telegram")
    h.tras_herramienta(tool_name="mcp__cua__click", args={}, result="{}", session_id="s1", status="ok")
    assert h.antes_de_herramienta(
        tool_name="mcp__secretaria__solicitar_aprobacion",
        args={"accion": "irreversible", "detalle": "Pagar 14,50 € en tienda.example"},
        session_id="s1") is None
    assert len(h.mensajero.nuevas) == 1 and "14,50 €" in h.mensajero.nuevas[0][1]


def test_un_fallo_de_cua_cuenta_para_el_atasco(progreso_hooks):
    h = progreso_hooks
    h.al_empezar_turno(session_id="s1", platform="telegram")
    _atascar(h)
    assert any(sonar for _d, _p, sonar in h.mensajero.nuevas)


def test_justo_tras_entregar_un_dato_el_modelo_no_ve_la_captura_de_cua(progreso_hooks, secretaria, tmp_path):
    """Hermes guarda en disco y le enseña al modelo cada captura de cua: en los
    segundos tras teclear, el código puede seguir en el campo."""
    from lasecre.almacen import EstadoSolicitud
    from lasecre.servicio import ahora_utc

    imagen = tmp_path / "img_cache_x.png"
    imagen.write_bytes(b"\x89PNG")
    resultado = json.dumps({"result": f'MEDIA:{imagen}\n- entry "Code" valor 54321',
                            "structuredContent": {"tree_markdown": 'entry "Code" 54321',
                                                  "pid": 1180327, "window_id": 48234500,
                                                  "elements": [{"label": "Code 54321",
                                                                "element_token": "s00000002:77"}]}})
    h = progreso_hooks
    assert h.tapar_resultado(tool_name="mcp__cua__get_window_state", result=resultado) is None
    solicitud = dosfa(secretaria)
    secretaria.almacen.resolver(solicitud.id, EstadoSolicitud.CONCEDIDA, ahora_utc())
    tapado = h.tapar_resultado(tool_name="mcp__cua__get_window_state", result=resultado)
    assert "54321" not in tapado and "MEDIA:" not in tapado
    assert not imagen.exists()
    # Lo que el modelo necesita para seguir manejando la ventana, intacto.
    datos = json.loads(tapado)["structuredContent"]
    assert datos["pid"] == 1180327 and datos["elements"][0]["element_token"] == "s00000002:77"
    assert h.tapar_resultado(tool_name="terminal", result=resultado) is None


# --- el escritorio se suelta al acabar el turno que lo tomó -----------------------------


def test_al_acabar_el_turno_se_suelta_el_escritorio_que_tomo(modulo, tmp_path, monkeypatch, clarify):
    from lasecre.escritorio import Escritorio
    from lasecre.servicio import ahora_utc

    monkeypatch.setenv("SECRETARIA_RAIZ_ESTADO", str(tmp_path / "estado"))
    monkeypatch.setenv("SECRETARIA_RAIZ_UPC", str(tmp_path / "upc"))
    monkeypatch.setenv("SECRETARIA_PROPIETARIO", str(DUENO))
    monkeypatch.delenv("SECRETARIA_DUENO_ESCRITORIO", raising=False)
    ctx = Ctx()
    modulo.register(ctx)
    secre = Escritorio(tmp_path / "estado" / "escritorio.json", "secre", ahora_utc)

    def disparar(hook, **kw):
        for cb in ctx.hooks.get(hook, []):
            if type(getattr(cb, "__self__", None)).__name__ == "EscritorioHooks":
                cb(**kw)

    disparar("pre_llm_call", session_id="s1", platform="telegram")
    secre.tomar("trámite")
    disparar("post_tool_call", tool_name="mcp__secretaria__escritorio_tomar", args={},
             result='{"ok": true, "estado": "tuyo"}', session_id="s1", status="ok")
    assert secre.estado()["estado"] == "tuyo"
    disparar("on_session_end", session_id="s1", interrupted=False)
    assert secre.estado()["estado"] == "libre"


def test_la_primera_de_cua_toma_el_escritorio_y_si_es_de_otro_bloquea(modulo, tmp_path, monkeypatch,
                                                                    clarify):
    """Paso 4 del plan de reducción: la secre ya no gasta rondas en escritorio_tomar."""
    from lasecre.escritorio import Escritorio
    from lasecre.servicio import ahora_utc

    monkeypatch.setenv("SECRETARIA_RAIZ_ESTADO", str(tmp_path / "estado"))
    monkeypatch.setenv("SECRETARIA_RAIZ_UPC", str(tmp_path / "upc"))
    monkeypatch.setenv("SECRETARIA_PROPIETARIO", str(DUENO))
    monkeypatch.delenv("SECRETARIA_DUENO_ESCRITORIO", raising=False)
    ctx = Ctx()
    modulo.register(ctx)
    ruta = tmp_path / "estado" / "escritorio.json"
    secre = Escritorio(ruta, "secre", ahora_utc)

    def disparar(hook, **kw):
        salidas = [cb(**kw) for cb in ctx.hooks.get(hook, [])
                   if type(getattr(cb, "__self__", None)).__name__ == "EscritorioHooks"]
        return [s for s in salidas if s is not None]

    disparar("pre_llm_call", session_id="s1", platform="telegram")
    assert disparar("pre_tool_call", tool_name="mcp__cua__get_window_state", args={},
                    session_id="s1") == []
    assert secre.estado()["estado"] == "tuyo"
    disparar("on_session_end", session_id="s1", interrupted=False)
    assert secre.estado()["estado"] == "libre"

    Escritorio(ruta, "hilo:abc", ahora_utc).tomar("bajar práctica")
    disparar("pre_llm_call", session_id="s2", platform="telegram")
    (bloqueo,) = disparar("pre_tool_call", tool_name="mcp__cua__click", args={}, session_id="s2")
    assert bloqueo["action"] == "block"
    assert "lo tiene hilo:abc para bajar práctica" in bloqueo["message"]


def test_un_subagente_no_toma_el_escritorio(modulo, tmp_path, monkeypatch, clarify):
    """La guarda de subagentes le corta cua al hijo, pero todos los
    pre_tool_call corren: sin esto, el hijo dejaba la reserva puesta con su
    sesión, que nadie suelta, y los hilos de T3 esperaban 15 min."""
    from lasecre.escritorio import Escritorio
    from lasecre.servicio import ahora_utc

    monkeypatch.setenv("SECRETARIA_RAIZ_ESTADO", str(tmp_path / "estado"))
    monkeypatch.setenv("SECRETARIA_RAIZ_UPC", str(tmp_path / "upc"))
    monkeypatch.setenv("SECRETARIA_PROPIETARIO", str(DUENO))
    monkeypatch.setattr(modulo, "_en_subagente", lambda: True)
    ctx = Ctx()
    modulo.register(ctx)
    (antes,) = [cb for cb in ctx.hooks["pre_tool_call"]
                if type(getattr(cb, "__self__", None)).__name__ == "EscritorioHooks"]
    assert antes(tool_name="mcp__cua__click", args={}, session_id="hijo") is None
    secre = Escritorio(tmp_path / "estado" / "escritorio.json", "secre", ahora_utc)
    assert secre.estado()["estado"] == "libre"


def test_la_revision_de_fondo_no_toca_la_reserva_del_turno(modulo, tmp_path, monkeypatch, clarify):
    """Revisión del 9-12: el fork de revisión de Hermes comparte `session_id`
    (agent/background_review.py) y trae `parent_session_id`. Su
    `pre_llm_call` reiniciaba el turno y la reserva no se soltaba nunca."""
    from lasecre.escritorio import Escritorio
    from lasecre.servicio import ahora_utc

    monkeypatch.setenv("SECRETARIA_RAIZ_ESTADO", str(tmp_path / "estado"))
    monkeypatch.setenv("SECRETARIA_RAIZ_UPC", str(tmp_path / "upc"))
    monkeypatch.setenv("SECRETARIA_PROPIETARIO", str(DUENO))
    monkeypatch.delenv("SECRETARIA_DUENO_ESCRITORIO", raising=False)
    ctx = Ctx()
    modulo.register(ctx)
    secre = Escritorio(tmp_path / "estado" / "escritorio.json", "secre", ahora_utc)

    def disparar(hook, **kw):
        for cb in ctx.hooks.get(hook, []):
            if type(getattr(cb, "__self__", None)).__name__ == "EscritorioHooks":
                cb(**kw)

    disparar("pre_llm_call", session_id="s1", platform="telegram")
    disparar("pre_tool_call", tool_name="mcp__cua__click", args={}, session_id="s1")
    disparar("pre_llm_call", session_id="s1", platform="telegram", parent_session_id="s1")
    disparar("on_session_end", session_id="s1", interrupted=False, parent_session_id="s1")
    assert secre.estado()["estado"] == "tuyo"
    disparar("on_session_end", session_id="s1", interrupted=False)
    assert secre.estado()["estado"] == "libre"


def test_un_gesto_de_cua_en_chrome_sale_en_primer_plano(modulo, tmp_path, monkeypatch, clarify):
    monkeypatch.setenv("SECRETARIA_RAIZ_ESTADO", str(tmp_path / "estado"))
    monkeypatch.setenv("SECRETARIA_RAIZ_UPC", str(tmp_path / "upc"))
    monkeypatch.setenv("SECRETARIA_PROPIETARIO", str(DUENO))
    monkeypatch.setattr(modulo.entrega_cua, "es_chrome", lambda pid: pid == 10)
    ctx = Ctx()
    modulo.register(ctx)
    (mw,) = ctx.hooks["middleware:tool_request"]
    salida = mw(tool_name="mcp__cua__type_text", args={"pid": 10, "text": "x"}, original_args={})
    assert salida == {"args": {"pid": 10, "text": "x", "delivery_mode": "foreground"}}
    assert mw(tool_name="mcp__cua__type_text", args={"pid": 11, "text": "x"}) is None


def test_el_soul_va_delante_del_historial_para_la_cache(modulo, tmp_path, monkeypatch):
    """Prompt cache (2026-11-30): CLIProxyAPI pone `instructions` tras `input`."""
    monkeypatch.setenv("SECRETARIA_RAIZ_ESTADO", str(tmp_path / "estado"))
    monkeypatch.setenv("SECRETARIA_RAIZ_UPC", str(tmp_path / "upc"))
    monkeypatch.setenv("SECRETARIA_PROPIETARIO", str(DUENO))
    ctx = Ctx()
    modulo.register(ctx)
    (mw,) = ctx.hooks["middleware:llm_request"]
    peticion = {"instructions": "SOUL", "input": [{"role": "user", "content": "hola"}],
                "tools": [], "prompt_cache_key": "pck_s1"}
    salida = mw(request=peticion, original_request=peticion, api_mode="codex_responses")
    assert salida["request"]["extra_body"]["input"][0] == {"role": "developer", "content": "SOUL"}
    assert mw(request=peticion, original_request=peticion, api_mode="chat_completions") is None
    chat = {"messages": [{"role": "system", "content": "SOUL\n\nHost: Linux\nCurrent working directory: /x"},
                         {"role": "user", "content": "hola"}], "tools": []}
    salida = mw(request=chat, original_request=chat, api_mode="chat_completions")
    assert salida["request"]["messages"][0]["content"] == "SOUL"
    assert salida["request"]["messages"][1]["content"].endswith("Current working directory: /x\n\nhola")


def test_tras_entregar_un_codigo_solo_se_tapa_ese_codigo(progreso_hooks, secretaria):
    """Benchmark difícil: tapar todas las cifras escondía el plazo de la página siguiente."""
    from lasecre.servicio import ahora_utc

    dosfa(secretaria)
    assert secretaria.interceptor.procesar("482 913", DUENO, ahora_utc()).consumido
    resultado = json.dumps({"result": "Expediente BX-4471: aporta el certificado antes del "
                                      "4 de diciembre de 2026. Código 482913",
                            "structuredContent": {"tree_markdown": 'entry "Código" 482913'}})
    tapado = progreso_hooks.tapar_resultado(tool_name="mcp__cua__get_window_state", result=resultado)
    assert "482913" not in tapado
    datos = json.loads(tapado)
    assert "BX-4471" in datos["result"] and "4 de diciembre de 2026" in datos["result"]


def test_un_type_text_en_chrome_se_para_con_la_forma_de_pegar(modulo, tmp_path, monkeypatch, clarify):
    monkeypatch.setenv("SECRETARIA_RAIZ_ESTADO", str(tmp_path / "estado"))
    monkeypatch.setenv("SECRETARIA_RAIZ_UPC", str(tmp_path / "upc"))
    monkeypatch.setenv("SECRETARIA_PROPIETARIO", str(DUENO))
    monkeypatch.setattr(modulo.entrega_cua, "es_chrome", lambda pid: pid == 10)
    ctx = Ctx()
    modulo.register(ctx)
    veredictos = [cb(tool_name="mcp__cua__type_text", args={"pid": 10, "text": "Alex"})
                  for cb in ctx.hooks["pre_tool_call"]]
    bloqueos = [v for v in veredictos if v]
    assert bloqueos and bloqueos[0]["action"] == "block" and "clipboard_write" in bloqueos[0]["message"]


# --- fase 6: los botones de siguiente paso ----------------------------------------------

RESPUESTA = ("Tienes SBC mañana a las 10:00.\n\n"
             "SIGUIENTE: Añadir recordatorio | Ver la entrega | Nada más | Otra cosa")


class BotSiguientes:
    """El bot del perfil, lo que el plugin le pide para los botones."""

    def __init__(self, falla=False):
        self.teclados, self.envios, self.falla = [], [], falla

    def poner_teclado(self, message_id, teclado):
        if self.falla:
            raise RuntimeError("editMessageReplyMarkup: HTTP 400: Bad Request: message can't be edited")
        self.teclados.append((message_id, teclado))

    def enviar_tarjeta(self, texto, teclado, silencioso=False, html=True):
        self.envios.append((texto, teclado, silencioso))
        return 950


@pytest.fixture
def bot_siguientes(modulo, tmp_path, monkeypatch, send_result):
    def ajustes(texto='canal = "bot"\nun_chat = true\n'):
        (tmp_path / "avisos.toml").write_text(texto, encoding="utf-8")

    ajustes()
    monkeypatch.setenv("SECRETARIA_AVISOS_TOML", str(tmp_path / "avisos.toml"))
    monkeypatch.setenv("SECRETARIA_RAIZ_ESTADO", str(tmp_path / "estado"))
    monkeypatch.setenv("TELEGRAM_ALLOWED_USERS", str(DUENO))
    bot = BotSiguientes()
    monkeypatch.setattr(modulo, "_bot_de_estado", lambda chat, tema="": bot)
    bot.ajustes = ajustes
    return bot


def _enviar(modulo, send_result, content, chat=str(DUENO), metadata=None):
    import asyncio
    vistos = []

    async def original(self, chat_id, content, reply_to=None, metadata=None):
        vistos.append(content)
        return send_result(True, "900")

    asyncio.run(modulo.callar_ruido(original)(None, chat, content,
                                              metadata=metadata or {"notify": True}))
    return vistos


def test_siguiente_sale_del_texto_y_da_como_mucho_tres_botones(modulo, bot_siguientes, send_result):
    assert _enviar(modulo, send_result, RESPUESTA) == ["Tienes SBC mañana a las 10:00."]
    [(mensaje, teclado)] = bot_siguientes.teclados
    assert mensaje == 900
    botones_ = [b for fila in teclado["inline_keyboard"] for b in fila]
    assert [b["text"] for b in botones_] == ["Añadir recordatorio", "Ver la entrega", "Nada más"]
    assert all(b["callback_data"].startswith("s:siguiente:") for b in botones_)


def test_un_envio_que_se_va_a_editar_no_lleva_botones(modulo, bot_siguientes, send_result):
    vistos = _enviar(modulo, send_result, RESPUESTA, metadata={"expect_edits": True})
    assert vistos == ["Tienes SBC mañana a las 10:00."] and bot_siguientes.teclados == []


def test_fuera_del_privado_del_dueno_la_linea_se_quita_sin_botones(modulo, bot_siguientes,
                                                                  send_result):
    assert _enviar(modulo, send_result, RESPUESTA, chat="-1001") == ["Tienes SBC mañana a las 10:00."]
    assert bot_siguientes.teclados == []


def test_con_siguientes_false_la_linea_se_quita_y_no_hay_botones(modulo, bot_siguientes, send_result):
    bot_siguientes.ajustes('canal = "bot"\nun_chat = true\nsiguientes = false\n')
    assert _enviar(modulo, send_result, RESPUESTA) == ["Tienes SBC mañana a las 10:00."]
    assert bot_siguientes.teclados == [] and bot_siguientes.envios == []


def test_una_respuesta_sin_siguiente_no_cambia(modulo, bot_siguientes, send_result):
    assert _enviar(modulo, send_result, "Hecho.") == ["Hecho."]
    assert bot_siguientes.teclados == []


def test_si_no_se_pueden_poner_van_en_un_mensaje_aparte_minimo(modulo, bot_siguientes, send_result):
    bot_siguientes.falla = True
    _enviar(modulo, send_result, RESPUESTA)
    [(texto, teclado, silencioso)] = bot_siguientes.envios
    assert texto == "¿Seguimos con algo de esto?" and silencioso is True
    assert len([b for fila in teclado["inline_keyboard"] for b in fila]) == 3


def test_la_edicion_final_pone_los_botones_y_las_de_en_medio_no(modulo, bot_siguientes, send_result):
    import asyncio
    vistos = []

    async def original(self, chat_id, message_id, content, *, finalize=False, metadata=None):
        vistos.append((content, finalize))
        return send_result(True, str(message_id))

    editar = modulo.siguientes_en_edicion(original)
    asyncio.run(editar(None, str(DUENO), "900", "Tienes SBC mañana a las 10:00.\nSIGUI"))
    asyncio.run(editar(None, str(DUENO), "900", RESPUESTA, finalize=True))
    assert vistos == [("Tienes SBC mañana a las 10:00.", False),
                      ("Tienes SBC mañana a las 10:00.", True)]
    [(mensaje, _)] = bot_siguientes.teclados
    assert mensaje == 900


def test_el_borrador_no_ensena_la_linea(modulo):
    import asyncio
    vistos = []

    async def original(self, chat_id, draft_id, content, metadata=None):
        vistos.append(content)

    borrador = modulo.siguientes_en_borrador(original)
    asyncio.run(borrador(None, "7", 3, "Tienes SBC mañana.\nSIGUIENTE: Añadir rec"))
    asyncio.run(borrador(None, "7", 3, "Tienes SBC"))
    assert vistos == ["Tienes SBC mañana.", "Tienes SBC"]


def test_los_envoltorios_van_en_la_clase_del_adapter_vivo(modulo):
    class Adaptador:
        async def send(self, chat_id, content, reply_to=None, metadata=None):
            return None

        async def edit_message(self, chat_id, message_id, content, *, finalize=False, metadata=None):
            return None

        async def send_draft(self, chat_id, draft_id, content, metadata=None):
            return None

    modulo.callar_ruido_en(Adaptador())
    envueltos = (Adaptador.send, Adaptador.edit_message, Adaptador.send_draft)
    modulo.callar_ruido_en(Adaptador())
    assert (Adaptador.send, Adaptador.edit_message, Adaptador.send_draft) == envueltos
    assert getattr(Adaptador.edit_message, "_con_siguientes", False)
    assert getattr(Adaptador.send_draft, "_con_siguientes", False)


class AdaptadorQueEscucha:
    """Lo justo del adapter de Telegram para meter un mensaje: `build_source`
    y `handle_message`."""

    def __init__(self):
        self.eventos = []

    def build_source(self, **campos):
        return types.SimpleNamespace(**campos)

    async def handle_message(self, evento):
        self.eventos.append(evento)


@pytest.fixture
def base_de_hermes(monkeypatch):
    base = types.ModuleType("gateway.platforms.base")

    class MessageType(enum.Enum):
        TEXT = "text"

    @dataclass
    class MessageEvent:
        text: str
        message_type: MessageType = MessageType.TEXT
        source: object = None
        message_id: str | None = None

    base.MessageType, base.MessageEvent = MessageType, MessageEvent
    monkeypatch.setitem(sys.modules, "gateway.platforms.base", base)
    return base


def ficha_siguiente(secretaria, texto, chat=str(DUENO)):
    from lasecre import botones
    from lasecre.servicio import ahora_utc

    return botones.Botones(secretaria.rutas.raiz_estado).crear(
        "siguiente", f"respuesta:{chat}:900", {"texto": texto, "chat": chat}, ahora_utc())


def pulsar_en(modulo, secretaria, consulta, adaptador):
    import asyncio
    llamadas = []

    async def original(self, update, context):
        llamadas.append(update.callback_query.data)

    manejar = modulo.callbacks_de_la_secre(original, secretaria)
    asyncio.run(manejar(adaptador, types.SimpleNamespace(callback_query=consulta), None))
    return llamadas


def consulta_en_privado(datos, usuario=DUENO):
    consulta = Consulta(datos, usuario)
    consulta.message.chat_id = DUENO
    return consulta


def test_pulsar_un_siguiente_entra_como_si_dueno_lo_escribiera(modulo, secretaria, base_de_hermes):
    callback = ficha_siguiente(secretaria, "Ver la entrega")
    otra = ficha_siguiente(secretaria, "Añadir recordatorio")
    adaptador = AdaptadorQueEscucha()
    consulta = consulta_en_privado(callback)
    assert pulsar_en(modulo, secretaria, consulta, adaptador) == []  # no llega a Hermes
    [evento] = adaptador.eventos
    assert evento.text == "Ver la entrega"
    assert evento.message_type is base_de_hermes.MessageType.TEXT
    assert (evento.source.chat_id, evento.source.user_id, evento.source.chat_type) == (
        str(DUENO), str(DUENO), "dm")
    # La opción pulsada se queda con su tick; las demás se van.
    [teclado] = consulta.teclados
    assert consulta.respuestas == ["«Ver la entrega»"]
    assert _filas(teclado) == [[("✓ Ver la entrega", callback)]]
    # Un solo uso: ni esa ficha otra vez ni otra opción de la misma respuesta.
    for repetida in (callback, otra):
        pulsar_en(modulo, secretaria, consulta_en_privado(repetida), adaptador)
    assert len(adaptador.eventos) == 1


def test_pulsar_otra_vez_el_tick_no_lo_quita(modulo, secretaria, base_de_hermes):
    callback = ficha_siguiente(secretaria, "Ver la entrega")
    adaptador = AdaptadorQueEscucha()
    pulsar_en(modulo, secretaria, consulta_en_privado(callback), adaptador)
    otra_vez = consulta_en_privado(callback)
    pulsar_en(modulo, secretaria, otra_vez, adaptador)
    assert otra_vez.respuestas == ["Ya estaba hecho"] and otra_vez.teclados == []
    assert len(adaptador.eventos) == 1


def _filas(teclado):
    """`[[(texto, callback_data)]]` de un teclado, dict o de python-telegram-bot."""
    filas = teclado["inline_keyboard"] if isinstance(teclado, dict) else teclado.inline_keyboard
    return [[(b["text"], b["callback_data"]) if isinstance(b, dict) else (b.text, b.callback_data)
             for b in fila] for fila in filas]


def test_un_siguiente_pulsado_por_otro_no_entra(modulo, secretaria, base_de_hermes):
    callback = ficha_siguiente(secretaria, "Ver la entrega")
    adaptador = AdaptadorQueEscucha()
    consulta = consulta_en_privado(callback, usuario=99)
    pulsar_en(modulo, secretaria, consulta, adaptador)
    assert adaptador.eventos == [] and "dueño" in consulta.respuestas[0]
    # La ficha sigue valiendo para el dueño.
    pulsar_en(modulo, secretaria, consulta_en_privado(callback), adaptador)
    assert [e.text for e in adaptador.eventos] == ["Ver la entrega"]


def test_un_siguiente_sin_adapter_no_gasta_la_ficha(modulo, secretaria, base_de_hermes):
    callback = ficha_siguiente(secretaria, "Ver la entrega")
    consulta = consulta_en_privado(callback)
    pulsar_en(modulo, secretaria, consulta, None)
    assert "escríbe" in consulta.respuestas[0].lower()
    adaptador = AdaptadorQueEscucha()
    pulsar_en(modulo, secretaria, consulta_en_privado(callback), adaptador)
    assert [e.text for e in adaptador.eventos] == ["Ver la entrega"]


def test_un_siguiente_de_otro_chat_no_entra(modulo, secretaria, base_de_hermes):
    callback = ficha_siguiente(secretaria, "Ver la entrega", chat="-1001")
    adaptador = AdaptadorQueEscucha()
    pulsar_en(modulo, secretaria, consulta_en_privado(callback), adaptador)
    assert adaptador.eventos == []


# --- tool_search: herramientas fijas (2026-11-30) ---------------------------

CFG_FIJAS = {"tools": {"tool_search": {"enabled": "on", "fijas": [
    "mcp__secretaria__navegar_raco", "mcp__secretaria__raco_api"]}}}


def _tool_search_falso(monkeypatch):
    """`tools.tool_search` de Hermes, lo justo: from_raw(False) y load_config."""
    ts = types.ModuleType("tools.tool_search")

    class ToolSearchConfig:
        def __init__(self, enabled):
            self.enabled = enabled

        @classmethod
        def from_raw(cls, raw):
            return cls("off" if raw is False else "auto")

    ts.ToolSearchConfig = ToolSearchConfig
    ts.load_config = lambda: ToolSearchConfig("on")
    paquete = types.ModuleType("tools")
    paquete.tool_search = ts
    monkeypatch.setitem(sys.modules, "tools", paquete)
    monkeypatch.setitem(sys.modules, "tools.tool_search", ts)
    return ts


def _toolsets_falso(monkeypatch, **atributos):
    falso = types.ModuleType("toolsets")
    for k, v in atributos.items():
        setattr(falso, k, v)
    monkeypatch.setitem(sys.modules, "toolsets", falso)
    return falso


def test_las_fijas_se_suman_al_nucleo_de_hermes_sin_repetir(modulo, monkeypatch):
    ts = _tool_search_falso(monkeypatch)
    falso = _toolsets_falso(monkeypatch, _HERMES_CORE_TOOLS=["terminal", "mcp__secretaria__raco_api"])
    assert modulo._fijar_herramientas_visibles(CFG_FIJAS) == "fijadas"
    assert falso._HERMES_CORE_TOOLS == ["terminal", "mcp__secretaria__raco_api",
                                        "mcp__secretaria__navegar_raco"]
    assert ts.load_config().enabled == "on"


def test_las_diferidas_salen_del_nucleo_sin_tocar_los_toolsets(modulo, monkeypatch):
    """`diferir`: herramientas de Hermes poco usadas pasan detrás de tool_search.
    El núcleo se sustituye por una lista nueva: los toolsets de Hermes (cron,
    cli…) apuntan a la vieja y siguen con todas."""
    _tool_search_falso(monkeypatch)
    viejo = ["terminal", "cronjob", "skill_manage"]
    falso = _toolsets_falso(monkeypatch, _HERMES_CORE_TOOLS=viejo)
    cfg = {"tools": {"tool_search": {**CFG_FIJAS["tools"]["tool_search"],
                                     "diferir": ["cronjob", "skill_manage"]}}}
    assert modulo._fijar_herramientas_visibles(cfg) == "fijadas"
    assert falso._HERMES_CORE_TOOLS == ["terminal", "mcp__secretaria__navegar_raco",
                                        "mcp__secretaria__raco_api"]
    assert "cronjob" in viejo and "skill_manage" in viejo


@pytest.mark.parametrize("atributos", [{}, {"_HERMES_CORE_TOOLS": ("terminal",)}])
def test_sin_nucleo_de_hermes_tool_search_se_apaga_y_se_dice(modulo, monkeypatch, caplog, atributos):
    """Otra versión de Hermes sin la lista: activar tool_search a ciegas
    escondería Racó tras el puente."""
    ts = _tool_search_falso(monkeypatch)
    _toolsets_falso(monkeypatch, **atributos)
    with caplog.at_level("ERROR"):
        assert modulo._fijar_herramientas_visibles(CFG_FIJAS) == "apagado"
    assert ts.load_config().enabled == "off"
    assert any("tool_search APAGADO" in r.getMessage() and r.levelname == "ERROR" for r in caplog.records)


def test_si_ni_se_puede_apagar_grita(modulo, monkeypatch, caplog):
    _toolsets_falso(monkeypatch)
    monkeypatch.setitem(sys.modules, "tools", types.ModuleType("tools"))
    monkeypatch.setitem(sys.modules, "tools.tool_search", None)
    with caplog.at_level("ERROR"):
        assert modulo._fijar_herramientas_visibles(CFG_FIJAS) == "sin fijar"
    assert any(r.levelname == "CRITICAL" and "detrás del puente" in r.getMessage() for r in caplog.records)


def test_sin_fijas_o_con_tool_search_apagado_no_toca_nada(modulo, monkeypatch):
    falso = _toolsets_falso(monkeypatch, _HERMES_CORE_TOOLS=["terminal"])
    assert modulo._fijar_herramientas_visibles({"tools": {"tool_search": {"enabled": "off",
                                                "fijas": ["x"]}}}) == "nada que fijar"
    assert modulo._fijar_herramientas_visibles({}) == "nada que fijar"
    assert falso._HERMES_CORE_TOOLS == ["terminal"]


@privado.ficheros("config/profile-config.yaml")
def test_las_fijas_de_la_plantilla_pasan_por_el_pin(modulo, monkeypatch):
    import yaml_minimo as yaml

    cfg = yaml.safe_load((Path(__file__).resolve().parent.parent / "config" / "profile-config.yaml")
                         .read_text(encoding="utf-8"))
    _tool_search_falso(monkeypatch)
    falso = _toolsets_falso(monkeypatch, _HERMES_CORE_TOOLS=[])
    assert modulo._fijar_herramientas_visibles(cfg) == "fijadas"
    assert falso._HERMES_CORE_TOOLS == cfg["tools"]["tool_search"]["fijas"]


# --- pasadas de cron sin avisar (fase E) ------------------------------------------


def _pasada(modulo, tmp_path, entrega="telegram", respuesta="[SILENT]", fallo=False):
    from lasecre import pasadas

    job = {"id": "abc123", "name": "correo-importante", "deliver": entrega}
    hooks = modulo.PasadasHooks(tmp_path, job_de=lambda _id: job)
    sesion = "cron_abc123_20261207_031000"
    hooks.al_empezar(session_id=sesion, platform="cron")
    hooks.tras_herramienta(session_id=sesion, tool_name="web_search",
                           args={"query": "FIB"}, status="ok")
    hooks.tras_herramienta(session_id=sesion, tool_name="mcp__secretaria__memoria_buscar",
                           args={"consulta": "Bits"}, status="error", error_message="x")
    assert hooks.al_responder(response_text=respuesta, session_id=sesion,
                              platform="cron") is None
    hooks.al_acabar(session_id=sesion, platform="cron", failed=fallo)
    return pasadas.leer(tmp_path)


def test_una_pasada_de_cron_callada_queda_apuntada(modulo, tmp_path):
    (fila,) = _pasada(modulo, tmp_path)
    assert fila["cron"] == "correo-importante" and fila["aviso"] is False
    assert fila["resultado"] == "callado" and fila["fallos"] == 1
    assert fila["pasos"] == ['busco en internet "FIB"', 'busco en tu memoria "Bits"']


def test_una_pasada_que_aviso_a_dueno_no_cuenta_como_callada(modulo, tmp_path):
    (fila,) = _pasada(modulo, tmp_path, respuesta="Te ha escrito la FIB.")
    assert fila["aviso"] is True and fila["resultado"] == "avisado"


def test_un_cron_que_no_entrega_en_telegram_no_avisa(modulo, tmp_path):
    (fila,) = _pasada(modulo, tmp_path, entrega="local", respuesta="Hecho.")
    assert fila["aviso"] is False


def test_un_cron_que_falla_queda_como_fallado(modulo, tmp_path):
    (fila,) = _pasada(modulo, tmp_path, fallo=True)
    assert fila["resultado"] == "fallado"


def test_un_turno_que_no_es_de_cron_no_se_apunta(modulo, tmp_path):
    from lasecre import pasadas

    hooks = modulo.PasadasHooks(tmp_path, job_de=lambda _id: None)
    hooks.al_empezar(session_id="s1", platform="telegram")
    hooks.tras_herramienta(session_id="s1", tool_name="terminal", args={})
    hooks.al_acabar(session_id="s1", platform="telegram")
    assert pasadas.leer(tmp_path) == []


# --- la hora en el contexto del turno (plan de reducción, paso 4) ------------------------


def test_cada_turno_lleva_la_fecha_y_la_hora_de_madrid(modulo, tmp_path, monkeypatch, clarify):
    monkeypatch.setenv("SECRETARIA_RAIZ_ESTADO", str(tmp_path / "estado"))
    monkeypatch.setenv("SECRETARIA_RAIZ_UPC", str(tmp_path / "upc"))
    monkeypatch.setenv("SECRETARIA_PROPIETARIO", str(DUENO))
    ctx = Ctx()
    modulo.register(ctx)
    (hora,) = [cb for cb in ctx.hooks["pre_llm_call"]
               if type(getattr(cb, "__self__", None)).__name__ == "HoraDelTurno"]
    contexto = hora(session_id="s1", platform="telegram", user_message="¿qué tengo el jueves?")["context"]
    assert contexto.startswith("Ahora: ") and "(Madrid). Próximos días: " in contexto
    # La voz ya lo trae en el mensaje (voz/secre/puente_hermes.py): no se repite.
    assert hora(session_id="s2", user_message="[Ahora: jueves 10/12/2026 09:00, Europe/Madrid]\nhola") is None


# --- búsqueda web en cualquier instancia (plan Naru v2, tanda 5) ------------------------


@pytest.fixture
def proveedor_web(monkeypatch):
    """`agent.web_search_provider` de Hermes, lo justo: la base y las claves del .env."""
    claves: dict[str, str] = {}
    falso = types.ModuleType("agent.web_search_provider")

    class WebSearchProvider:
        def supports_search(self):
            return True

        def supports_extract(self):
            return False

    falso.WebSearchProvider = WebSearchProvider
    falso.get_provider_env = lambda nombre: claves.get(nombre, "")
    paquete = types.ModuleType("agent")
    paquete.web_search_provider = falso
    monkeypatch.setitem(sys.modules, "agent", paquete)
    monkeypatch.setitem(sys.modules, "agent.web_search_provider", falso)
    return claves


def test_el_plugin_registra_la_busqueda_del_proxy_y_la_descarga_directa(modulo, proveedor_web, monkeypatch):
    registrados = []
    ctx = types.SimpleNamespace(register_web_search_provider=registrados.append)
    modulo._registrar_busqueda_web(ctx)
    por_nombre = {p.name: p for p in registrados}
    assert set(por_nombre) == {"secre-openai", "secre-directo", "secre-local"}
    proxy, directo = por_nombre["secre-openai"], por_nombre["secre-directo"]
    assert proxy.is_available() is False  # sin CLIPROXY_API_KEY: Hermes cae a web.backend
    proveedor_web["CLIPROXY_API_KEY"] = "k"
    assert proxy.is_available() is True
    # La descarga directa no pide clave ni busca: solo web_extract.
    assert directo.is_available() is True
    assert directo.supports_extract() is True and directo.supports_search() is False
    from lasecre import busqueda_web
    monkeypatch.setattr(busqueda_web, "extraer", lambda urls: [{"url": u, "content": "hola"} for u in urls])
    assert directo.extract(("https://ejemplo.com",)) == [{"url": "https://ejemplo.com", "content": "hola"}]


# --- dos fallos → escalar (F6a, M7) ----------------------------------------------------


def test_dos_fallos_va_el_ultimo_en_transform_tool_result(modulo, tmp_path, monkeypatch, clarify):
    """Hermes se queda con el primer texto de `transform_tool_result`: lo que
    tapa códigos tiene que ir antes que el aviso de escalar."""
    monkeypatch.setenv("SECRETARIA_RAIZ_ESTADO", str(tmp_path / "estado"))
    monkeypatch.setenv("SECRETARIA_RAIZ_UPC", str(tmp_path / "upc"))
    monkeypatch.setenv("SECRETARIA_PROPIETARIO", str(DUENO))
    ctx = Ctx()
    modulo.register(ctx)
    ultimo = ctx.hooks["transform_tool_result"][-1]
    assert isinstance(ultimo.__self__, modulo.DosFallosHooks)


def test_al_segundo_fallo_el_resultado_lleva_el_aviso_de_escalar(modulo):
    hooks = modulo.DosFallosHooks()
    fallo = json.dumps({"ok": False, "error": "404"})
    args = {"mensaje_id": "m1"}
    assert hooks.tras_herramienta("mcp__secretaria__correo_leer", args, fallo, "s", "ok") is None
    nuevo = hooks.tras_herramienta("mcp__secretaria__correo_leer", args, fallo, "s", "ok")
    assert nuevo.startswith(fallo) and "consultar_experto" in nuevo
    hooks.al_empezar_turno(session_id="s")
    assert hooks.tras_herramienta("mcp__secretaria__correo_leer", args, fallo, "s", "ok") is None


def test_escritorio_bloquea_gestos_si_falla_la_reserva(modulo, tmp_path, monkeypatch):
    hooks = modulo.EscritorioHooks(tmp_path / "escritorio.json", "secre")

    def fallo():
        raise OSError("sin acceso")

    monkeypatch.setattr(hooks.turno.escritorio, "estado", fallo)
    for nombre in ("mcp__cua__click", "mcp__secretaria__cua_secuencia"):
        assert hooks.antes_de_herramienta(nombre, "s")["action"] == "block"
    assert hooks.antes_de_herramienta("otra", "s") is None
