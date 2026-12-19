"""El intercept: qué mensajes del propietario no deben llegar nunca al LLM."""
from __future__ import annotations

import pytest

from lasecre.almacen import Almacen, EstadoSolicitud, TipoSolicitud
from lasecre.buzon import Buzon
from lasecre.datos import Formato
from lasecre.estados import Estado, Razon, Tarea
from lasecre.intercepta import Interceptor, interpretar_respuesta
from lasecre.permisos import Accion

DUENO = 7
AJENO = 99


@pytest.fixture
def interceptor(tmp_path):
    with Almacen(tmp_path / "estado.sqlite3") as almacen:
        yield Interceptor(almacen, Buzon(tmp_path / "buzon"), propietario=DUENO)


def dosfa(interceptor, t0, timeout_s=300, formato=Formato.CODIGO):
    return interceptor.almacen.crear_solicitud(
        TipoSolicitud.DOSFA, "Raco — Google Chrome", DUENO, t0, timeout_s=timeout_s,
        formato=formato,
    )


def aprobacion(interceptor, t0):
    return interceptor.almacen.crear_solicitud(
        TipoSolicitud.APROBACION, "entregar P1", DUENO, t0, accion=Accion.ENTREGAR
    )


# --- 2FA ------------------------------------------------------------------


def test_sin_nada_pendiente_el_mensaje_pasa(interceptor, t0):
    assert interceptor.procesar("hola, ¿qué tal?", DUENO, t0).accion == "allow"


def test_seis_digitos_con_ventana_abierta_se_consumen(interceptor, t0):
    solicitud = dosfa(interceptor, t0)
    veredicto = interceptor.procesar("314159", DUENO, t0)
    assert veredicto.accion == "skip"
    assert veredicto.solicitud_id == solicitud.id


def test_el_codigo_acaba_en_el_buzon_y_no_en_el_veredicto(interceptor, t0):
    solicitud = dosfa(interceptor, t0)
    veredicto = interceptor.procesar("314159", DUENO, t0)
    assert "314159" not in repr(veredicto)
    assert interceptor.buzon.recoger(solicitud.id).revelar() == "314159"


def test_el_codigo_pegado_a_otro_texto_se_encuentra_igual(interceptor, t0):
    # Telegram agrupa mensajes consecutivos en un solo evento (notas §5).
    solicitud = dosfa(interceptor, t0)
    assert interceptor.procesar("ya te lo paso: 314159 va", DUENO, t0).accion == "skip"
    assert interceptor.buzon.recoger(solicitud.id).revelar() == "314159"


def test_una_tirada_de_nueve_digitos_no_es_un_codigo_pero_tampoco_pasa(interceptor, t0):
    # Con la ventana abierta, cifras que no se entienden no llegan al modelo.
    solicitud = dosfa(interceptor, t0)
    veredicto = interceptor.procesar("mi teléfono es 600112233", DUENO, t0)
    assert veredicto.accion == "skip" and veredicto.aviso
    assert interceptor.almacen.solicitud(solicitud.id).viva


def test_una_hora_durante_la_ventana_si_pasa(interceptor, t0):
    dosfa(interceptor, t0)
    assert interceptor.procesar("vale, a las 12:30 lo miro", DUENO, t0).accion == "allow"


def test_un_tercero_no_puede_cerrar_la_ventana(interceptor, t0):
    solicitud = dosfa(interceptor, t0)
    assert interceptor.procesar("314159", AJENO, t0).accion == "allow"
    assert interceptor.buzon.recoger(solicitud.id) is None


def test_una_ventana_caducada_no_consume_nada(interceptor, t0, reloj):
    solicitud = dosfa(interceptor, t0, timeout_s=60)
    veredicto = interceptor.procesar("314159", DUENO, reloj.avanzar(seconds=61))
    assert veredicto.accion == "allow"
    assert interceptor.buzon.recoger(solicitud.id) is None


def test_la_solicitud_queda_concedida_tras_el_codigo(interceptor, t0):
    solicitud = dosfa(interceptor, t0)
    interceptor.procesar("314159", DUENO, t0)
    estado = interceptor.almacen.solicitud(solicitud.id).estado
    assert estado is EstadoSolicitud.CONCEDIDA


def test_un_segundo_codigo_ya_no_encuentra_ventana(interceptor, t0):
    dosfa(interceptor, t0)
    interceptor.procesar("314159", DUENO, t0)
    assert interceptor.procesar("271828", DUENO, t0).accion == "allow"


def test_si_el_deposito_falla_el_mensaje_se_traga_igual(interceptor, t0):
    # Fallar abierto aquí significaría mandar el código al LLM y a state.db.
    solicitud = dosfa(interceptor, t0)
    interceptor.buzon.depositar(solicitud.id, "000000")  # el hueco ya está ocupado
    assert interceptor.procesar("314159", DUENO, t0).accion == "skip"


def test_un_almacen_roto_con_2fa_pendiente_tambien_traga(interceptor, t0):
    dosfa(interceptor, t0)
    interceptor.almacen.cerrar()
    veredicto = interceptor.procesar("314159", DUENO, t0)
    assert veredicto.accion == "skip"
    assert "314159" not in veredicto.razon


# --- pedir_dato: formatos, ambigüedad y borrado -----------------------------


def test_el_codigo_de_cinco_cifras_de_telegram_se_consume(interceptor, t0):
    solicitud = dosfa(interceptor, t0)
    veredicto = interceptor.procesar("54321", DUENO, t0)
    assert veredicto.accion == "skip"
    assert interceptor.buzon.recoger(solicitud.id).revelar() == "54321"


def test_un_dato_recogido_pide_borrar_el_mensaje_de_dueno(interceptor, t0):
    dosfa(interceptor, t0)
    veredicto = interceptor.procesar("54321", DUENO, t0)
    assert veredicto.borrar
    assert veredicto.aviso is None


def test_dos_codigos_posibles_no_se_eligen_se_tragan_y_se_pide_otra_vez(interceptor, t0):
    # Fallar cerrado: pasarlo al modelo es mandarle los dos candidatos.
    solicitud = dosfa(interceptor, t0)
    veredicto = interceptor.procesar("o 12345 o 67890", DUENO, t0)
    assert veredicto.accion == "skip"
    assert veredicto.borrar
    assert veredicto.aviso and "12345" not in veredicto.aviso
    assert not interceptor.buzon.hay(solicitud.id)
    assert interceptor.almacen.solicitud(solicitud.id).viva


def test_un_mensaje_sin_codigo_durante_la_ventana_llega_al_modelo(interceptor, t0):
    dosfa(interceptor, t0)
    assert interceptor.procesar("no me llega el sms", DUENO, t0).accion == "allow"


def test_el_telefono_se_recoge_normalizado(interceptor, t0):
    solicitud = dosfa(interceptor, t0, formato=Formato.TELEFONO)
    veredicto = interceptor.procesar("+34 600 11 22 33", DUENO, t0)
    assert veredicto.accion == "skip" and veredicto.borrar
    recogido = interceptor.buzon.recoger(solicitud.id, Formato.TELEFONO)
    assert recogido.revelar() == "+34600112233"


def test_una_ventana_de_telefono_deja_pasar_la_charla(interceptor, t0):
    dosfa(interceptor, t0, formato=Formato.TELEFONO)
    assert interceptor.procesar("espera que lo busco", DUENO, t0).accion == "allow"


def test_una_ventana_de_texto_se_lleva_la_siguiente_linea(interceptor, t0):
    solicitud = dosfa(interceptor, t0, formato=Formato.TEXTO)
    assert interceptor.procesar("marta_lopez", DUENO, t0).accion == "skip"
    assert interceptor.buzon.recoger(solicitud.id, Formato.TEXTO).revelar() == "marta_lopez"


def test_con_otra_espera_viva_una_ventana_de_texto_no_se_lleva_el_no(interceptor, t0):
    texto = dosfa(interceptor, t0, formato=Formato.TEXTO)
    permiso = aprobacion(interceptor, t0)
    veredicto = interceptor.procesar("no", DUENO, t0)
    assert veredicto.solicitud_id == permiso.id
    assert not interceptor.buzon.hay(texto.id)


def test_un_codigo_no_lo_consume_una_ventana_de_telefono_mas_reciente(interceptor, t0, reloj):
    codigo = dosfa(interceptor, t0)
    dosfa(interceptor, reloj.avanzar(seconds=1), formato=Formato.TELEFONO)
    interceptor.procesar("314159", DUENO, reloj.ahora())
    assert interceptor.buzon.recoger(codigo.id).revelar() == "314159"


def test_un_almacen_roto_traga_tambien_un_codigo_de_cinco_cifras(interceptor, t0):
    dosfa(interceptor, t0)
    interceptor.almacen.cerrar()
    veredicto = interceptor.procesar("54321", DUENO, t0)
    assert veredicto.accion == "skip"
    assert veredicto.borrar


# --- aprobación -----------------------------------------------------------


@pytest.mark.parametrize("texto", ["sí", "si", "Si", "ok", "OK", "vale", "aprobar", "dale"])
def test_un_si_concede(interceptor, t0, texto):
    solicitud = aprobacion(interceptor, t0)
    assert interceptor.procesar(texto, DUENO, t0).accion == "skip"
    assert interceptor.almacen.solicitud(solicitud.id).estado is EstadoSolicitud.CONCEDIDA


@pytest.mark.parametrize("texto", ["no", "No", "rechazar", "cancelar", "ni de broma no"])
def test_un_no_rechaza(interceptor, t0, texto):
    solicitud = aprobacion(interceptor, t0)
    assert interceptor.procesar(texto, DUENO, t0).accion == "skip"
    assert interceptor.almacen.solicitud(solicitud.id).estado is EstadoSolicitud.RECHAZADA


def test_un_mensaje_que_no_responde_pasa_al_llm(interceptor, t0):
    solicitud = aprobacion(interceptor, t0)
    assert interceptor.procesar("¿y qué pasa si lo entregas?", DUENO, t0).accion == "allow"
    assert interceptor.almacen.solicitud(solicitud.id).estado is EstadoSolicitud.PENDIENTE


def test_si_y_no_a_la_vez_se_lee_como_no(interceptor, t0):
    solicitud = aprobacion(interceptor, t0)
    interceptor.procesar("sí, bueno, no", DUENO, t0)
    assert interceptor.almacen.solicitud(solicitud.id).estado is EstadoSolicitud.RECHAZADA


def test_el_2fa_gana_a_la_aprobacion_si_ambos_estan_abiertos(interceptor, t0):
    codigo = dosfa(interceptor, t0)
    permiso = aprobacion(interceptor, t0)
    interceptor.procesar("sí, 314159", DUENO, t0)
    assert interceptor.almacen.solicitud(codigo.id).estado is EstadoSolicitud.CONCEDIDA
    assert interceptor.almacen.solicitud(permiso.id).estado is EstadoSolicitud.PENDIENTE


def test_interpretar_respuesta_devuelve_none_si_no_hay_respuesta():
    assert interpretar_respuesta("mañana te digo") is None
    assert interpretar_respuesta("sí") is True
    assert interpretar_respuesta("no") is False


# --- sesión y parada ------------------------------------------------------


def test_recordar_guarda_la_sesion_del_propietario(interceptor, t0):
    interceptor.recordar("agent:main:telegram:dm:42", "42", DUENO, t0)
    assert interceptor.almacen.sesion().session_key == "agent:main:telegram:dm:42"


def test_no_se_recuerda_la_sesion_de_un_tercero(interceptor, t0):
    interceptor.recordar("k", "42", AJENO, t0)
    assert interceptor.almacen.sesion() is None


def test_parar_corta_tareas_solicitudes_y_buzon(interceptor, t0):
    interceptor.almacen.guardar(
        Tarea.nueva("t1", "x", t0).transicionar(Estado.TRABAJANDO, Razon.INICIO, t0)
    )
    solicitud = dosfa(interceptor, t0)
    interceptor.buzon.depositar(solicitud.id, "314159")
    parada = interceptor.parar(t0)
    assert parada.tareas == ("t1",)
    assert parada.solicitudes == (solicitud.id,)
    assert parada.codigos == 1
    assert interceptor.almacen.activas() == ()
    assert interceptor.buzon.pendientes() == ()


def test_parar_sin_nada_abierto_no_es_un_error(interceptor, t0):
    parada = interceptor.parar(t0)
    assert (parada.tareas, parada.solicitudes, parada.codigos) == ((), (), 0)


# --- dos ventanas abiertas a la vez ---------------------------------------


def test_el_codigo_va_a_la_ventana_mas_reciente(interceptor, t0, reloj):
    """Dos logins encadenados dejan dos ventanas abiertas. El código que la persona
    acaba de leer es el de la última que le pidieron, no el de la primera."""
    vieja = dosfa(interceptor, t0)
    nueva = interceptor.almacen.crear_solicitud(
        TipoSolicitud.DOSFA, "Raco 2", DUENO, reloj.avanzar(seconds=30), timeout_s=300
    )
    veredicto = interceptor.procesar("314159", DUENO, reloj.ahora())
    assert veredicto.solicitud_id == nueva.id
    assert interceptor.buzon.recoger(nueva.id).revelar() == "314159"
    assert interceptor.buzon.recoger(vieja.id) is None


def test_la_ventana_vieja_sigue_abierta_esperando_lo_suyo(interceptor, t0, reloj):
    vieja = dosfa(interceptor, t0)
    interceptor.almacen.crear_solicitud(
        TipoSolicitud.DOSFA, "Raco 2", DUENO, reloj.avanzar(seconds=30), timeout_s=300
    )
    interceptor.procesar("314159", DUENO, reloj.ahora())
    assert interceptor.almacen.solicitud(vieja.id).estado is EstadoSolicitud.PENDIENTE


# --- la aprobación pasa por el dominio de permisos ------------------------


def test_una_aprobacion_la_valida_el_dominio_de_permisos(interceptor, t0):
    """`permisos.Aprobacion` no tenía llamante vivo: ahora es quien decide."""
    from lasecre.permisos import EstadoAprobacion

    solicitud = aprobacion(interceptor, t0)
    permiso = solicitud.como_aprobacion()
    assert permiso.accion is Accion.ENTREGAR
    assert permiso.propietario == DUENO
    assert permiso.pendiente(t0)
    permiso.conceder(permiso.token, DUENO, t0)
    assert permiso.estado is EstadoAprobacion.CONCEDIDA


def test_una_solicitud_sin_accion_no_se_puede_convertir(interceptor, t0):
    from lasecre.almacen import SinAccion

    solicitud = interceptor.almacen.crear_solicitud(
        TipoSolicitud.APROBACION, "algo", DUENO, t0
    )
    with pytest.raises(SinAccion):
        solicitud.como_aprobacion()


def test_un_tercero_no_aprueba_aunque_diga_que_si(interceptor, t0):
    solicitud = aprobacion(interceptor, t0)
    assert interceptor.procesar("sí", AJENO, t0).accion == "allow"
    assert interceptor.almacen.solicitud(solicitud.id).estado is EstadoSolicitud.PENDIENTE


@pytest.mark.parametrize('texto', ['que sí', 'que si cojones', 'que sí por favor'])
def test_confirmacion_natural_de_la_captura_resuelve_el_permiso(interceptor, t0, texto):
    solicitud = aprobacion(interceptor, t0)
    assert interceptor.procesar(texto, DUENO, t0).consumido
    assert interceptor.almacen.solicitud(solicitud.id).estado is EstadoSolicitud.CONCEDIDA


@pytest.mark.parametrize('texto', ['que si lo entregas', 'que si funciona', '¿que sí?', 'que sí pero no'])
def test_una_condicion_o_pregunta_no_concede_permiso(texto):
    assert interpretar_respuesta(texto) is not True


@pytest.mark.parametrize('texto', ['envía la invitación', 'que la envíes', 'envíala'])
def test_orden_de_enviar_confirma_la_invitacion_pendiente(interceptor, t0, texto):
    solicitud = interceptor.almacen.crear_solicitud(
        TipoSolicitud.APROBACION, 'enviar', DUENO, t0, accion=Accion.ENVIAR,
        detalle='Invitación a frozono9 para el repositorio de prácticas')
    assert interceptor.procesar(texto, DUENO, t0).consumido
    assert interceptor.almacen.solicitud(solicitud.id).estado is EstadoSolicitud.CONCEDIDA


def test_orden_de_enviar_no_confirma_una_entrega(interceptor, t0):
    solicitud = aprobacion(interceptor, t0)
    assert not interceptor.procesar('que la envíes', DUENO, t0).consumido
    assert interceptor.almacen.solicitud(solicitud.id).estado is EstadoSolicitud.PENDIENTE


def test_confirmacion_generica_no_elige_entre_dos_permisos(interceptor, t0):
    primero = aprobacion(interceptor, t0)
    segundo = aprobacion(interceptor, t0)
    assert not interceptor.procesar('que sí', DUENO, t0).consumido
    assert interceptor.almacen.solicitud(primero.id).estado is EstadoSolicitud.PENDIENTE
    assert interceptor.almacen.solicitud(segundo.id).estado is EstadoSolicitud.PENDIENTE


@pytest.mark.parametrize('texto', ['¿que sí', '¿envía la invitación'])
def test_pregunta_sin_cierre_no_aprueba(interceptor, t0, texto):
    solicitud = interceptor.almacen.crear_solicitud(
        TipoSolicitud.APROBACION, 'enviar', DUENO, t0, accion=Accion.ENVIAR,
        detalle='Invitación a colaborador')
    assert not interceptor.procesar(texto, DUENO, t0).consumido
    assert interceptor.almacen.solicitud(solicitud.id).estado is EstadoSolicitud.PENDIENTE


def test_el_intercept_recuerda_un_rato_lo_que_entrego_para_taparlo(interceptor, t0):
    from datetime import timedelta
    dosfa(interceptor, t0)
    assert interceptor.procesar("482 913", DUENO, t0).consumido
    assert interceptor.entregados(t0 + timedelta(seconds=30)) == ["482913"]
    assert interceptor.entregados(t0 + timedelta(seconds=200)) == []


def test_parar_cierra_tambien_esta_sesion(interceptor, t0):
    """Fase 5: tras un `/parar`, un comando vuelve a pedir el sí."""
    from lasecre.guarda_envios import conceder_sesion, sesion_vigente

    solicitud = interceptor.almacen.crear_solicitud(
        TipoSolicitud.APROBACION, "comando", DUENO, t0, accion=Accion.COMANDO, detalle="uv sync")
    conceder_sesion(interceptor.almacen, solicitud, t0)
    assert sesion_vigente(interceptor.almacen, Accion.COMANDO, DUENO, None, t0)
    interceptor.parar(t0)
    assert sesion_vigente(interceptor.almacen, Accion.COMANDO, DUENO, None, t0) is None


def test_un_vale_que_llega_cuando_ya_la_resolvio_un_boton_no_la_pisa(interceptor, t0, monkeypatch):
    """Fase 5: el botón y el «vale» a la vez; gana el primero."""
    solicitud = interceptor.almacen.crear_solicitud(
        TipoSolicitud.APROBACION, "enviar", DUENO, t0, accion=Accion.ENVIAR, detalle="correo")
    original = interceptor.almacen.resolver_si_viva

    def boton_antes(ident, estado, ahora):
        original(ident, EstadoSolicitud.CONCEDIDA, ahora)  # el botón gana la carrera
        return original(ident, estado, ahora)

    monkeypatch.setattr(interceptor.almacen, "resolver_si_viva", boton_antes)
    assert not interceptor.procesar("no", DUENO, t0).consumido
    assert interceptor.almacen.solicitud(solicitud.id).estado is EstadoSolicitud.CONCEDIDA
