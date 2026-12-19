"""El plugin anota lo que la persona escribe para que `peticion_explicita` pueda citarlo.

Aparte de `test_plugin.py` para que el merge con otros cambios del plugin sea
fácil; los dobles de Hermes y las fixtures son los de allí.
"""
from __future__ import annotations

import types

from test_plugin import (  # noqa: F401 — fixtures
    CODIGO,
    DUENO,
    Evento,
    Fuente,
    Gateway,
    Tipo,
    clarify,
    dosfa,
    modulo,
    secretaria,
)

from lasecre.almacen import TipoSolicitud
from lasecre.permisos import Accion
from lasecre.peticiones import FICHERO, Peticiones
from lasecre.servicio import ahora_utc

PIDE = "Bórrame la tarea de comprar pan del Todoist, porfa"
CITA = "bórrame la tarea de comprar pan"


def respalda(secretaria, cita=CITA):
    return Peticiones(secretaria.rutas.raiz_estado).respalda(cita, ahora_utc())


def anotado(secretaria) -> str:
    fichero = secretaria.rutas.raiz_estado / FICHERO
    return fichero.read_text() if fichero.exists() else ""


def test_lo_que_escribe_dueno_se_puede_citar(secretaria):
    secretaria.al_entrar(event=Evento(PIDE), gateway=Gateway())
    assert respalda(secretaria)


def test_lo_que_escribe_otro_no_cuenta(secretaria):
    secretaria.al_entrar(event=Evento(PIDE, Fuente(user_id="99")), gateway=Gateway())
    assert not respalda(secretaria)


def test_lo_que_dueno_escribe_en_un_grupo_no_cuenta(secretaria):
    secretaria.al_entrar(event=Evento(PIDE, Fuente(chat_type="group")), gateway=Gateway())
    assert not respalda(secretaria)


def test_un_mensaje_reenviado_no_son_palabras_de_dueno(secretaria):
    evento = Evento(PIDE)
    evento.raw_message = types.SimpleNamespace(forward_origin=object())
    secretaria.al_entrar(event=evento, gateway=Gateway())
    assert not respalda(secretaria)


def test_un_codigo_2fa_no_se_anota(secretaria, clarify):
    dosfa(secretaria)
    assert secretaria.al_entrar(event=Evento(f"{CODIGO} y borra la tarea de comprar pan"),
                                gateway=Gateway())["action"] == "skip"
    assert CODIGO not in anotado(secretaria) and "pan" not in anotado(secretaria)
    # Sin ventana abierta tampoco: seis dígitos sueltos pueden ser un código.
    secretaria.al_entrar(event=Evento(f"toma {CODIGO}, borra la tarea de comprar pan"), gateway=Gateway())
    assert CODIGO not in anotado(secretaria) and not respalda(secretaria, "borra la tarea de comprar pan")


def test_la_respuesta_a_una_aprobacion_no_se_anota(secretaria, clarify):
    secretaria.almacen.crear_solicitud(TipoSolicitud.APROBACION, "borrar", DUENO, ahora_utc(),
                                       timeout_s=120, accion=Accion.BORRAR)
    assert secretaria.al_entrar(event=Evento("sí, borra"), gateway=Gateway())["action"] == "skip"
    assert anotado(secretaria) == ""


def test_la_transcripcion_de_una_nota_de_voz_se_puede_citar(secretaria):
    # La transcripción no llega a pre_gateway_dispatch (Hermes transcribe
    # después): se anota en pre_llm_call, con la marca de nota de voz.
    secretaria.al_entrar(event=Evento("", message_type=Tipo.VOICE), gateway=Gateway())
    assert not respalda(secretaria)
    secretaria.voz_dudosa(user_message=f'"{PIDE}"', platform="telegram")
    assert respalda(secretaria)


def test_un_turno_sin_nota_de_voz_no_anota_en_pre_llm_call(secretaria):
    secretaria.voz_dudosa(user_message=f'"{PIDE}"', platform="telegram")
    assert not respalda(secretaria)


def test_una_nota_de_voz_que_contesta_a_otro_mensaje_no_mezcla_la_cita(secretaria):
    # Hermes antepone el texto citado, que puede venir de un correo.
    secretaria.al_entrar(event=Evento("", message_type=Tipo.VOICE), gateway=Gateway())
    secretaria.voz_dudosa(user_message=f'[Replying to: "{PIDE}"]\n\n"vale"', platform="telegram")
    assert not respalda(secretaria)


def test_una_nota_de_voz_con_un_codigo_no_se_anota(secretaria):
    secretaria.al_entrar(event=Evento("", message_type=Tipo.VOICE), gateway=Gateway())
    secretaria.voz_dudosa(user_message=f'"el código es {CODIGO}, borra la tarea de comprar pan"',
                          platform="telegram")
    assert CODIGO not in anotado(secretaria) and not respalda(secretaria, "borra la tarea de comprar pan")


# --- aprobaciones: solo por La secre (19-12-2026) ------------------------------------
#
# La solicitud sale como tarjeta de la app con aprobar y rechazar; ya no hay
# tarjeta ni texto por Telegram. Si la espera nació en Telegram, el «vale» por
# texto y el clarify siguen funcionando.

import pytest  # noqa: E402

from lasecre import avisos  # noqa: E402
from lasecre.almacen import EstadoSolicitud  # noqa: E402
from test_plugin import AppViva  # noqa: E402


class CanalFalso:
    tarjetas = True

    def __init__(self):
        self.envios, self.ediciones = [], []

    def enviar(self, *a, **k):
        self.envios.append(a)
        return "801"

    def editar(self, *a, **k):
        self.ediciones.append(a)

    def borrar(self, *a, **k):
        pass

    def chat(self, destino):
        return "42"


@pytest.fixture
def canal(secretaria):
    """La secre con la Bot API falsa en el chat privado y La secre conectada."""
    canal = CanalFalso()
    ajustes = avisos.Ajustes(chat="42")
    raiz = secretaria.rutas.raiz_estado
    secretaria.repartidor = lambda: avisos.Repartidor(raiz, reloj=ahora_utc, telegram=canal,
                                                      ajustes=ajustes, reflejo=lambda *a: None)
    secretaria.botones_activos = True
    secretaria.app = AppViva()
    return canal


def pedir(secretaria, accion=Accion.ENVIAR, detalle="correo a uno@ejemplo.org\nAsunto: Hola",
          gateway=None):
    secretaria.al_entrar(event=Evento("hola"), gateway=gateway or Gateway())  # deja la sesión
    return secretaria.almacen.crear_solicitud(TipoSolicitud.APROBACION, accion.value, DUENO,
                                              ahora_utc(), timeout_s=120, detalle=detalle,
                                              accion=accion)


def test_la_solicitud_va_a_la_secre_con_aprobar_y_rechazar_y_no_a_telegram(secretaria, canal,
                                                                          clarify):
    gateway = Gateway()
    solicitud = pedir(secretaria, gateway=gateway)
    assert secretaria.vigilante.paso() == (solicitud.id,)
    assert canal.envios == [] and gateway.adapters["telegram"].enviados == []
    [(_, payload)] = secretaria.app.tarjetas
    assert payload["clase"] == "aprobacion" and payload["solicitud_id"] == solicitud.id
    assert payload["acciones"] == ["aprobar", "rechazar"]
    # El clarify se registra igual: el «vale» tiene que llegar al intercept.
    assert clarify.has_pending(secretaria.almacen.sesion().session_key)


@pytest.mark.parametrize("respuesta", ["vale", "envíalo"])
def test_el_vale_por_texto_sigue_aprobando(secretaria, canal, clarify, respuesta):
    solicitud = pedir(secretaria)
    secretaria.vigilante.paso()
    secretaria.lanzar = lambda tarea: tarea()
    assert secretaria.al_entrar(event=Evento(respuesta), gateway=Gateway())["action"] == "skip"
    assert secretaria.almacen.solicitud(solicitud.id).estado is EstadoSolicitud.CONCEDIDA
    assert not clarify.has_pending(secretaria.almacen.sesion().session_key)
    assert canal.envios == []


def test_el_2fa_tampoco_sale_por_telegram(secretaria, canal, clarify):
    gateway = Gateway()
    secretaria.al_entrar(event=Evento("hola"), gateway=gateway)
    dosfa(secretaria)
    secretaria.vigilante.paso()
    assert canal.envios == [] and gateway.adapters["telegram"].enviados == []
    [(_, payload)] = secretaria.app.tarjetas
    assert payload["clase"] == "necesito" and payload["cajita_id"]
