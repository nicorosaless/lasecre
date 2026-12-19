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


# --- fase 5: aprobaciones con botones ------------------------------------------------
#
# La solicitud sale como tarjeta `necesito` con Enviar / No enviar (las
# acciones aprobar y rechazar; el texto va con lo que se aprueba). El «vale»
# por texto y el clarify siguen funcionando siempre, también con el parche de
# callbacks apagado o con `aprobar_con_botones = false`.

import asyncio  # noqa: E402

import pytest  # noqa: E402

from lasecre import avisos, tarjetas  # noqa: E402
from lasecre.almacen import EstadoSolicitud  # noqa: E402


class CanalFalso:
    tarjetas = True

    def __init__(self):
        self.envios, self.ediciones, self.borrados = [], [], []

    def enviar(self, destino, texto, teclado=None, silencioso=False, html=False):
        self.envios.append({"destino": destino, "texto": texto, "teclado": teclado,
                            "silencioso": silencioso})
        return str(800 + len(self.envios))

    def editar(self, destino, message_id, texto, teclado=None, html=False):
        self.ediciones.append({"destino": destino, "id": message_id, "texto": texto,
                               "teclado": teclado})

    def borrar(self, destino, message_id):
        self.borrados.append((destino, message_id))

    def chat(self, destino):
        return "42"


class Consulta:
    def __init__(self, datos, usuario=DUENO):
        self.data = datos
        self.from_user = types.SimpleNamespace(id=usuario)
        self.respuestas, self.teclados, self.ediciones = [], [], []

    async def answer(self, text=None, **_):
        self.respuestas.append(text)

    async def edit_message_reply_markup(self, reply_markup=None):
        self.teclados.append(reply_markup)

    async def edit_message_text(self, text=None, parse_mode=None, reply_markup=None, **_):
        self.ediciones.append((text, parse_mode, reply_markup))


@pytest.fixture
def canal(secretaria):
    """La secre con la Bot API falsa en el chat privado."""
    canal = CanalFalso()
    ajustes = avisos.Ajustes(chat="42")
    raiz = secretaria.rutas.raiz_estado
    secretaria.repartidor = lambda: avisos.Repartidor(raiz, reloj=ahora_utc, telegram=canal,
                                                      ajustes=ajustes, reflejo=lambda *a: None)
    secretaria.botones_activos = True
    return canal


def pedir(secretaria, accion=Accion.ENVIAR, detalle="correo a uno@ejemplo.org\nAsunto: Hola",
          gateway=None):
    secretaria.al_entrar(event=Evento("hola"), gateway=gateway or Gateway())  # deja la sesión
    return secretaria.almacen.crear_solicitud(TipoSolicitud.APROBACION, accion.value, DUENO,
                                              ahora_utc(), timeout_s=120, detalle=detalle,
                                              accion=accion)


def teclado_de(envio) -> dict:
    return {b["text"]: b.get("callback_data") for fila in (envio["teclado"] or {}).get(
        "inline_keyboard", []) for b in fila}


def pulsar(modulo, secretaria, consulta):
    llamadas = []

    async def original(self, update, context):
        llamadas.append(update.callback_query.data)

    manejar = modulo.callbacks_de_la_secre(original, secretaria)
    asyncio.run(manejar(None, types.SimpleNamespace(callback_query=consulta), None))
    return llamadas


def test_la_solicitud_sale_como_tarjeta_con_aprobar_y_rechazar(secretaria, canal, clarify):
    solicitud = pedir(secretaria)
    assert secretaria.vigilante.paso() == (solicitud.id,)
    [envio] = canal.envios
    assert envio["destino"] == "telegram:42" and not envio["silencioso"]
    assert envio["texto"].startswith("Tengo listo el correo a uno@ejemplo.org. Míralo:")
    assert list(teclado_de(envio)) == ["Enviar", "No enviar"]
    # El clarify se registra igual: el «vale» tiene que llegar al intercept.
    assert clarify.has_pending(secretaria.almacen.sesion().session_key)
    fila = tarjetas.Libro(secretaria.rutas.raiz_estado).buscar(f"aprobacion:{solicitud.id}")
    assert fila.message_id == "801" and fila.clase == "necesito"


def test_un_boton_de_aprobar_aprueba_exactamente_la_solicitud_que_ensena(modulo, secretaria,
                                                                           canal, clarify):
    solicitud = pedir(secretaria)
    secretaria.vigilante.paso()
    [envio] = canal.envios
    otra = secretaria.almacen.crear_solicitud(TipoSolicitud.APROBACION, "borrar", DUENO,
                                              ahora_utc(), timeout_s=120, detalle="borrar otra",
                                              accion=Accion.BORRAR)
    consulta = Consulta(teclado_de(envio)["Enviar"])
    assert pulsar(modulo, secretaria, consulta) == []  # no llega a Hermes
    assert secretaria.almacen.solicitud(solicitud.id).estado is EstadoSolicitud.CONCEDIDA
    assert secretaria.almacen.solicitud(otra.id).estado is EstadoSolicitud.PENDIENTE
    [(texto, modo, teclado)] = consulta.ediciones
    assert texto.startswith(envio["texto"] + "\nAprobado a las ") and teclado is None
    assert modo == "HTML"
    # Resuelta por botón, el clarify también se cierra: si no, el gateway se
    # tragaría el mensaje siguiente de la persona.
    assert not clarify.has_pending(secretaria.almacen.sesion().session_key)


def test_un_boton_de_otro_no_aprueba(modulo, secretaria, canal, clarify):
    solicitud = pedir(secretaria)
    secretaria.vigilante.paso()
    consulta = Consulta(teclado_de(canal.envios[0])["Enviar"], usuario=99)
    pulsar(modulo, secretaria, consulta)
    assert secretaria.almacen.solicitud(solicitud.id).estado is EstadoSolicitud.AVISADA
    assert consulta.ediciones == [] and consulta.teclados == []


def test_el_vale_por_texto_sigue_aprobando_y_gasta_los_botones(modulo, secretaria, canal,
                                                               clarify):
    solicitud = pedir(secretaria)
    secretaria.vigilante.paso()
    botones_ = teclado_de(canal.envios[0])
    secretaria.lanzar = lambda tarea: tarea()  # el cierre de la tarjeta, sin hilo
    assert secretaria.al_entrar(event=Evento("vale"), gateway=Gateway())["action"] == "skip"
    assert secretaria.almacen.solicitud(solicitud.id).estado is EstadoSolicitud.CONCEDIDA
    [edicion] = canal.ediciones
    assert edicion["id"] == "801" and edicion["teclado"] is None
    assert "Aprobado a las " in edicion["texto"]
    consulta = Consulta(botones_["No enviar"])
    pulsar(modulo, secretaria, consulta)
    assert secretaria.almacen.solicitud(solicitud.id).estado is EstadoSolicitud.CONCEDIDA
    assert consulta.respuestas and consulta.ediciones == []


def test_el_vale_por_texto_sigue_aprobando_con_el_parche_apagado(modulo, secretaria, canal,
                                                                 clarify):
    """Sin `_handle_callback_query` en Hermes el parche se apaga: la tarjeta
    sale sin botones de acción y el «vale» aprueba igual."""
    assert modulo._callbacks_del_gateway(secretaria, clase=type("SinCallbacks", (), {})) is False
    assert secretaria.botones_activos is False
    solicitud = pedir(secretaria)
    secretaria.vigilante.paso()
    [envio] = canal.envios
    assert teclado_de(envio) == {} and "Contéstame «envíalo» o «no»." in envio["texto"]
    assert clarify.has_pending(secretaria.almacen.sesion().session_key)
    secretaria.lanzar = lambda tarea: tarea()
    assert secretaria.al_entrar(event=Evento("vale"), gateway=Gateway())["action"] == "skip"
    assert secretaria.almacen.solicitud(solicitud.id).estado is EstadoSolicitud.CONCEDIDA
    assert not clarify.has_pending(secretaria.almacen.sesion().session_key)


def test_con_aprobar_con_botones_false_sale_el_texto_de_siempre(secretaria, canal, clarify):
    raiz = secretaria.rutas.raiz_estado
    ajustes = avisos.Ajustes(chat="42", aprobar_con_botones=False)
    secretaria.repartidor = lambda: avisos.Repartidor(raiz, reloj=ahora_utc, telegram=canal,
                                                      ajustes=ajustes, reflejo=lambda *a: None)
    gateway = Gateway()
    solicitud = pedir(secretaria, gateway=gateway)
    secretaria.vigilante.paso()
    assert canal.envios == []
    assert gateway.adapters["telegram"].enviados[-1][1].startswith("Tengo listo el correo a uno@ejemplo.org")
    assert secretaria.al_entrar(event=Evento("vale"), gateway=Gateway())["action"] == "skip"
    assert secretaria.almacen.solicitud(solicitud.id).estado is EstadoSolicitud.CONCEDIDA


def test_si_la_tarjeta_no_sale_se_avisa_por_texto(secretaria, canal, clarify):
    def falla(*_a, **_k):
        raise RuntimeError("telegram caído")

    canal.enviar = falla
    gateway = Gateway()
    solicitud = pedir(secretaria, gateway=gateway)
    assert secretaria.vigilante.paso() == (solicitud.id,)
    assert gateway.adapters["telegram"].enviados[-1][1].startswith("Tengo listo el correo a uno@ejemplo.org")


def test_una_solicitud_que_caduca_cierra_su_tarjeta(secretaria, canal, clarify):
    solicitud = pedir(secretaria)
    secretaria.vigilante.paso()
    secretaria.almacen.resolver(solicitud.id, EstadoSolicitud.CADUCADA, ahora_utc())
    secretaria.vigilante.paso()
    [edicion] = canal.ediciones
    assert edicion["teclado"] is None and "caducado sin respuesta" in edicion["texto"]


def test_el_2fa_sigue_saliendo_como_texto(secretaria, canal, clarify):
    gateway = Gateway()
    secretaria.al_entrar(event=Evento("hola"), gateway=gateway)
    dosfa(secretaria)
    secretaria.vigilante.paso()
    assert canal.envios == []
    assert "Lo tecleo sin leerlo" in gateway.adapters["telegram"].enviados[-1][1]


def test_el_envialo_que_pide_la_tarjeta_aprueba_un_envio(secretaria, canal, clarify):
    """La tarjeta de un envío dice «contéstame «envíalo» o «no»»: tiene que valer."""
    solicitud = pedir(secretaria)
    secretaria.vigilante.paso()
    assert "«envíalo» o «no»" in canal.envios[0]["texto"]
    assert secretaria.al_entrar(event=Evento("envíalo"), gateway=Gateway())["action"] == "skip"
    assert secretaria.almacen.solicitud(solicitud.id).estado is EstadoSolicitud.CONCEDIDA
