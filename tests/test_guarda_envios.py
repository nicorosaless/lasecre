"""Ningún envío por terminal sin el sí de la persona.

Caso real, 2026-11-18: la secre mandó un correo a MediaMarkt con
`composio execute GMAIL_SEND_EMAIL` desde la terminal, sin pasar por
`solicitar_aprobacion`. El hook `pre_tool_call` del plugin lo veta ahora salvo
que haya un sí reciente de la persona, y cada sí da para un solo envío.
"""
from __future__ import annotations

from datetime import timedelta

import pytest

from lasecre.almacen import Almacen, EstadoSolicitud, TipoSolicitud
from lasecre.guarda_envios import VENTANA, GuardaEnvios, clasificar
from lasecre.permisos import Accion

DUENO = 7


def terminal(orden: str) -> tuple[str, dict]:
    return "terminal", {"command": orden}


# --- qué se considera un envío o un borrado -------------------------------


@pytest.mark.parametrize("orden", [
    "composio execute GMAIL_SEND_EMAIL -d '{ recipient_email: \"a@b.com\", subject: \"Hola\", body: \"x\" }'",
    'composio execute "GMAIL_SEND_EMAIL" -d \'{"recipient_email": "a@b.com"}\'',
    "composio execute 'GMAIL_SEND_EMAIL' --account marta -d '{}'",
    "composio execute -d '{\"thread_id\": \"t\"}' GMAIL_REPLY_TO_THREAD",
    "composio execute gmail_send_email -d '{}'",
    "COMPOSIO_X=1 Composio execute GMAIL_SEND_EMAIL -d @correo.json",
    "cd /tmp && composio execute GMAIL_FORWARD_MESSAGE --account work -d '{}'",
    "composio execute GMAIL_SEND_DRAFT -d '{\"draft_id\": \"r1\"}'",
    "composio execute OUTLOOK_SEND_EMAIL -d '{}'",
    "composio execute SLACK_SENDS_A_MESSAGE_TO_A_SLACK_CHANNEL -d '{}'",
    "composio execute -p GMAIL_FETCH_EMAILS -d '{}' GMAIL_SEND_EMAIL -d '{}'",
    "npx @composio/cli execute GMAIL_SEND_EMAIL -d '{}'",
])
def test_un_envio_por_composio_es_enviar(orden):
    riesgo = clasificar(*terminal(orden))
    assert riesgo is not None and riesgo.accion is Accion.ENVIAR


@pytest.mark.parametrize("orden", [
    "composio execute GMAIL_DELETE_MESSAGE -d '{\"message_id\": \"m\"}'",
    "composio execute GMAIL_MOVE_TO_TRASH -d '{}'",
    "composio execute gmail_trash_message -d '{}'",
    "composio execute GOOGLECALENDAR_DELETE_EVENT -d '{}'",
    "composio execute TODOIST_DELETE_TASK -d '{}'",
])
def test_un_borrado_por_composio_es_borrar(orden):
    riesgo = clasificar(*terminal(orden))
    assert riesgo is not None and riesgo.accion is Accion.BORRAR


@pytest.mark.parametrize("orden", [
    "composio execute GOOGLECALENDAR_CREATE_EVENT -d '{ summary: \"x\", attendees: [\"a@b.com\"] }'",
    "composio execute GOOGLECALENDAR_UPDATE_EVENT -d '{\"event_id\": \"e\", \"send_updates\": \"all\"}'",
    "composio execute GOOGLECALENDAR_PATCH_EVENT -d '{\"sendUpdates\": \"all\"}'",
])
def test_un_evento_que_invita_a_terceros_es_enviar(orden):
    riesgo = clasificar(*terminal(orden))
    assert riesgo is not None and riesgo.accion is Accion.ENVIAR


@pytest.mark.parametrize("orden", [
    "composio execute GMAIL_FETCH_EMAILS -d '{\"query\": \"from:mediamarkt\"}'",
    "composio execute GMAIL_FETCH_MESSAGE_BY_THREAD_ID -d '{}'",
    "composio execute GMAIL_LIST_DRAFTS -d '{}'",
    "composio execute GMAIL_GET_PROFILE",
    "composio execute GMAIL_LIST_SEND_AS -d '{}'",
    "composio execute GMAIL_CREATE_EMAIL_DRAFT --account marta -d '{\"recipient_email\": \"a@b.com\", \"thread_id\": \"t\"}'",
    "composio execute GOOGLECALENDAR_CREATE_EVENT -d '{\"summary\": \"estudiar\"}'",
    "composio execute GOOGLECALENDAR_EVENTS_LIST -d '{\"q\": \"attendees\"}'",
    "composio search 'send an email'",
    "ls ~/src && git log -1",
    "grep -rn GMAIL_SEND_EMAIL docs/",
])
def test_lo_que_no_envia_ni_borra_pasa(orden):
    assert clasificar(*terminal(orden)) is None


def test_execute_code_y_process_tambien_se_miran():
    codigo = "import subprocess\nsubprocess.run(['composio', 'execute', 'GMAIL_SEND_EMAIL', '-d', '{}'])"
    assert clasificar("execute_code", {"code": codigo}).accion is Accion.ENVIAR
    assert clasificar("process", {"action": "write", "data": "composio execute GMAIL_SEND_EMAIL -d '{}'\n"}).accion is Accion.ENVIAR


def test_las_demas_herramientas_no_se_miran():
    """Las de la secre ya piden su aprobación (peticion_explicita) dentro del MCP."""
    assert clasificar("mcp_secretaria_todoist_borrar", {"tarea_id": "GMAIL_SEND_EMAIL composio"}) is None
    assert clasificar("write_file", {"path": "x.sh", "content": "composio execute GMAIL_SEND_EMAIL"}) is None
    assert clasificar("terminal", None) is None
    assert clasificar("terminal", {"command": 42}) is None


def test_dos_envios_en_una_orden_se_cuentan():
    riesgo = clasificar(*terminal(
        "composio execute -p GMAIL_SEND_EMAIL -d '{}' GMAIL_SEND_EMAIL -d '{}'"))
    assert riesgo.slugs == ("GMAIL_SEND_EMAIL", "GMAIL_SEND_EMAIL")


# --- la guarda: bloquea, o gasta un sí reciente ---------------------------


@pytest.fixture
def almacen(tmp_path):
    with Almacen(tmp_path / "estado.sqlite3") as a:
        yield a


@pytest.fixture
def guarda(almacen, reloj):
    return GuardaEnvios(almacen, DUENO, reloj)


def aprobar(almacen, momento, accion=Accion.ENVIAR, estado=EstadoSolicitud.CONCEDIDA,
            propietario=DUENO, detalle="correo a a@b.com\nAsunto: Hola\n\nTexto de prueba"):
    s = almacen.crear_solicitud(TipoSolicitud.APROBACION, accion.value, propietario, momento,
                                detalle=detalle, accion=accion)
    return almacen.resolver(s.id, estado, momento)


ENVIO = terminal("composio execute GMAIL_SEND_EMAIL -d '{\"recipient_email\": \"a@b.com\"}'")


def test_un_envio_sin_aprobacion_se_bloquea_y_dice_que_hacer(guarda):
    veredicto = guarda.revisar(*ENVIO)
    assert veredicto["action"] == "block"
    mensaje = veredicto["message"]
    assert "GMAIL_SEND_EMAIL" in mensaje
    assert "GMAIL_CREATE_EMAIL_DRAFT" in mensaje and "thread_id" in mensaje and "--account" in mensaje
    assert 'solicitar_aprobacion(accion="enviar"' in mensaje


def test_un_borrado_sin_aprobacion_pide_borrar(guarda):
    veredicto = guarda.revisar(*terminal("composio execute GMAIL_MOVE_TO_TRASH -d '{}'"))
    assert veredicto["action"] == "block"
    assert 'solicitar_aprobacion(accion="borrar"' in veredicto["message"]


def test_una_lectura_pasa_sin_mirar_el_almacen(guarda):
    assert guarda.revisar(*terminal("composio execute GMAIL_FETCH_EMAILS -d '{}'")) is None


def test_una_aprobacion_reciente_deja_pasar_un_solo_envio(guarda, almacen, reloj):
    aprobar(almacen, reloj())
    reloj.avanzar(minutes=2)
    assert guarda.revisar(*ENVIO) is None
    assert guarda.revisar(*ENVIO)["action"] == "block"


def test_dos_aprobaciones_dan_dos_envios(guarda, almacen, reloj):
    aprobar(almacen, reloj())
    aprobar(almacen, reloj())
    assert guarda.revisar(*ENVIO) is None
    assert guarda.revisar(*ENVIO) is None
    assert guarda.revisar(*ENVIO)["action"] == "block"


def test_una_aprobacion_vieja_no_vale(guarda, almacen, reloj):
    aprobar(almacen, reloj())
    reloj.avanzar(seconds=VENTANA.total_seconds() + 1)
    assert guarda.revisar(*ENVIO)["action"] == "block"


def test_la_ventana_es_de_diez_minutos(guarda, almacen, reloj):
    assert VENTANA == timedelta(minutes=10)
    aprobar(almacen, reloj())
    reloj.avanzar(minutes=9, seconds=59)
    assert guarda.revisar(*ENVIO) is None


@pytest.mark.parametrize("estado", [EstadoSolicitud.RECHAZADA, EstadoSolicitud.CADUCADA,
                                    EstadoSolicitud.PENDIENTE, EstadoSolicitud.AVISADA])
def test_solo_vale_una_aprobacion_concedida(guarda, almacen, reloj, estado):
    aprobar(almacen, reloj(), estado=estado)
    assert guarda.revisar(*ENVIO)["action"] == "block"


def test_la_aprobacion_tiene_que_ser_de_la_misma_accion(guarda, almacen, reloj):
    aprobar(almacen, reloj(), accion=Accion.BORRAR, detalle="borrar el correo a@b.com m1")
    aprobar(almacen, reloj(), accion=Accion.ENTREGAR, detalle="entregar a a@b.com")
    assert guarda.revisar(*ENVIO)["action"] == "block"
    assert guarda.revisar(*terminal(
        "composio execute GMAIL_DELETE_MESSAGE -d '{\"message_id\": \"m1\"}'")) is None


def test_la_aprobacion_tiene_que_ser_del_propietario(guarda, almacen, reloj):
    aprobar(almacen, reloj(), propietario=DUENO + 1)
    assert guarda.revisar(*ENVIO)["action"] == "block"


def test_dos_envios_en_una_orden_se_bloquean_aunque_haya_aprobacion(guarda, almacen, reloj):
    aprobar(almacen, reloj())
    aprobar(almacen, reloj())
    veredicto = guarda.revisar(*terminal(
        "composio execute -p GMAIL_SEND_EMAIL -d '{}' GMAIL_SEND_EMAIL -d '{}'"))
    assert veredicto["action"] == "block" and "una por llamada" in veredicto["message"]
    # No ha gastado ninguna: el envío suelto sigue pudiendo pasar.
    assert guarda.revisar(*ENVIO) is None


def test_si_el_almacen_falla_se_bloquea(almacen, reloj):
    almacen.cerrar()
    veredicto = GuardaEnvios(almacen, DUENO, reloj).revisar(*ENVIO)
    assert veredicto["action"] == "block"


def test_una_fila_rota_no_tumba_la_consulta(guarda, almacen, reloj):
    rota = aprobar(almacen, reloj())
    almacen.conexion.execute("UPDATE solicitudes SET resuelta_en = 'ayer' WHERE id = ?", (rota.id,))
    aprobar(almacen, reloj())
    assert guarda.revisar(*ENVIO) is None
    assert guarda.revisar(*ENVIO)["action"] == "block"


# --- el sí va atado a lo que enseñó la tarjeta ------------------------------
#
# Antes, cualquier sí `concedido` de la misma acción valía: el «enviar a A» de
# la persona se podía gastar en un envío a B. Ahora la orden tiene que ir a lo que
# nombra la solicitud: todos sus destinatarios o, si no lleva ninguno, su hilo.


def envio(datos: str, slug: str = "GMAIL_SEND_EMAIL") -> tuple[str, dict]:
    return terminal(f"composio execute {slug} --account google -d '{datos}'")


A_A = '{"recipient_email": "ana@ejemplo.org", "subject": "Hola", "body": "Texto"}'
A_B = '{"recipient_email": "beto@otro.net", "subject": "Hola", "body": "Texto"}'
SI_A = "correo a ana@ejemplo.org\nAsunto: Hola\n\nTexto"
SI_B = "correo a beto@otro.net\nAsunto: Hola\n\nTexto"


def gastadas(almacen) -> list[str]:
    return [f[0] for f in almacen.conexion.execute(
        "SELECT solicitud_id FROM aprobaciones_gastadas ORDER BY gastada_en, solicitud_id")]


def test_un_si_a_a_no_sirve_para_enviar_a_b(guarda, almacen, reloj):
    """La regresión: el sí que la persona dio a «enviar a A» no saca un correo a B."""
    si = aprobar(almacen, reloj(), detalle=SI_A)
    veredicto = guarda.revisar(*envio(A_B))
    assert veredicto["action"] == "block"
    assert "beto@otro.net" in veredicto["message"]
    assert gastadas(almacen) == []
    # Y el sí de A sigue entero para A.
    assert guarda.revisar(*envio(A_A)) is None
    assert gastadas(almacen) == [si.id]


def test_un_si_a_a_sirve_para_a_una_sola_vez(guarda, almacen, reloj):
    aprobar(almacen, reloj(), detalle=SI_A)
    assert guarda.revisar(*envio(A_A)) is None
    assert guarda.revisar(*envio(A_A))["action"] == "block"


def test_el_destinatario_se_compara_sin_mayusculas(guarda, almacen, reloj):
    aprobar(almacen, reloj(), detalle="Correo a Ana@Ejemplo.ORG")
    assert guarda.revisar(*envio(A_A)) is None


def test_una_direccion_que_contiene_la_aprobada_no_vale(guarda, almacen, reloj):
    """«ana@ejemplo.org» va dentro de «xana@ejemplo.org» y de «ana@ejemplo.org.mx»."""
    aprobar(almacen, reloj(), detalle="correo a xana@ejemplo.org")
    aprobar(almacen, reloj(), detalle="correo a ana@ejemplo.org.mx")
    assert guarda.revisar(*envio(A_A))["action"] == "block"


def test_un_cc_fuera_del_si_se_bloquea(guarda, almacen, reloj):
    aprobar(almacen, reloj(), detalle=SI_A)
    datos = '{"recipient_email": "ana@ejemplo.org", "cc": ["cora@otro.net"], "body": "x"}'
    veredicto = guarda.revisar(*envio(datos))
    assert veredicto["action"] == "block"
    assert "cora@otro.net" in veredicto["message"]
    assert "no nombra cora@otro.net." in veredicto["message"]
    assert gastadas(almacen) == []


@pytest.mark.parametrize("campo", ["cc", "bcc", "extra_recipients", "to"])
def test_cada_campo_de_destinatarios_cuenta(guarda, almacen, reloj, campo):
    aprobar(almacen, reloj(), detalle=SI_A)
    datos = f'{{"recipient_email": "ana@ejemplo.org", "{campo}": ["oculto@otro.net"]}}'
    assert guarda.revisar(*envio(datos))["action"] == "block"


def test_con_todos_los_destinatarios_en_el_si_pasa(guarda, almacen, reloj):
    aprobar(almacen, reloj(), detalle="correo a ana@ejemplo.org\nCc: cora@otro.net\nCco: dani@otro.net")
    datos = ('{"recipient_email": "ana@ejemplo.org", "cc": ["cora@otro.net"], '
             '"bcc": ["dani@otro.net"], "body": "x"}')
    assert guarda.revisar(*envio(datos)) is None


def test_una_direccion_escondida_tambien_cuenta(guarda, almacen, reloj):
    """Con escapes JSON o comillas partidas, composio ve la dirección igual."""
    aprobar(almacen, reloj(), detalle=SI_A)
    aprobar(almacen, reloj(), detalle=SI_A)
    escapada = '{"recipient_email": "ana@ejemplo.org", "bcc": ["oculto\\u0040otro.net"]}'
    assert guarda.revisar(*envio(escapada))["action"] == "block"
    partida = terminal("composio execute GMAIL_SEND_EMAIL -d '{\"recipient_email\": "
                       "\"ana@ejemplo.org\", \"bcc\": \"'oculto'@'otro.net'\"}'")
    assert guarda.revisar(*partida)["action"] == "block"
    assert gastadas(almacen) == []


def test_dos_aprobaciones_se_gasta_la_que_coincide(guarda, almacen, reloj):
    si_a = aprobar(almacen, reloj(), detalle=SI_A)
    reloj.avanzar(seconds=1)
    si_b = aprobar(almacen, reloj(), detalle=SI_B)
    # La de A es más antigua, pero el envío es a B: se gasta la de B.
    assert guarda.revisar(*envio(A_B)) is None
    assert gastadas(almacen) == [si_b.id]
    assert guarda.revisar(*envio(A_B))["action"] == "block"
    reloj.avanzar(seconds=1)
    assert guarda.revisar(*envio(A_A)) is None
    assert gastadas(almacen) == [si_b.id, si_a.id]


HILO = '{"thread_id": "18c2fa0b9e", "message_body": "Gracias, me va bien"}'


def test_una_respuesta_por_hilo_pasa_si_la_solicitud_nombra_el_hilo(guarda, almacen, reloj):
    aprobar(almacen, reloj(), detalle="responder en el hilo 18c2fa0b9e\nAsunto: Re: cita")
    assert guarda.revisar(*envio(HILO, "GMAIL_REPLY_TO_THREAD")) is None


def test_una_respuesta_por_hilo_sin_el_hilo_en_la_solicitud_se_bloquea(guarda, almacen, reloj):
    aprobar(almacen, reloj(), detalle="responder a la clínica que me va bien")
    veredicto = guarda.revisar(*envio(HILO, "GMAIL_REPLY_TO_THREAD"))
    assert veredicto["action"] == "block"
    mensaje = veredicto["message"]
    assert "18c2fa0b9e" in mensaje and "hilo" in mensaje
    assert gastadas(almacen) == []


def test_un_hilo_distinto_no_vale(guarda, almacen, reloj):
    aprobar(almacen, reloj(), detalle="responder en el hilo 18c2fa0b9e00")
    assert guarda.revisar(*envio(HILO, "GMAIL_REPLY_TO_THREAD"))["action"] == "block"


def test_un_envio_sin_destinatario_ni_hilo_a_la_vista_nunca_pasa(guarda, almacen, reloj):
    """`-d @fichero` o `{}`: no se sabe a quién va, así que no sale."""
    aprobar(almacen, reloj(), detalle=SI_A)
    for orden in ("composio execute GMAIL_SEND_EMAIL -d @correo.json",
                  "composio execute GMAIL_SEND_EMAIL -d '{}'"):
        veredicto = guarda.revisar(*terminal(orden))
        assert veredicto["action"] == "block"
        assert "destinatario" in veredicto["message"] and "hilo" in veredicto["message"]
    assert gastadas(almacen) == []


def test_un_borrador_enviado_por_id_pide_el_id_en_la_solicitud(guarda, almacen, reloj):
    aprobar(almacen, reloj(), detalle="enviar el borrador r-77 a ana@ejemplo.org")
    assert guarda.revisar(*envio('{"draft_id": "r-78"}', "GMAIL_SEND_DRAFT"))["action"] == "block"
    assert guarda.revisar(*envio('{"draft_id": "r-77"}', "GMAIL_SEND_DRAFT")) is None


def test_una_invitacion_pide_a_cada_invitado_en_la_solicitud(guarda, almacen, reloj):
    aprobar(almacen, reloj(), detalle="invitar a ana@ejemplo.org a la reunión del lunes")
    orden = ('{"summary": "Reunión", "attendees": ["ana@ejemplo.org", "beto@otro.net"], '
             '"send_updates": "all"}')
    veredicto = guarda.revisar(*envio(orden, "GOOGLECALENDAR_CREATE_EVENT"))
    assert veredicto["action"] == "block" and "beto@otro.net" in veredicto["message"]


BORRA_M1 = terminal("composio execute GMAIL_MOVE_TO_TRASH --account google -d '{\"message_id\": \"m1a2\"}'")


def test_un_borrado_pasa_solo_con_su_id_en_la_solicitud(guarda, almacen, reloj):
    aprobar(almacen, reloj(), accion=Accion.BORRAR, detalle="borrar el correo m1a2 del banco")
    assert guarda.revisar(*BORRA_M1) is None


def test_un_borrado_de_otro_id_se_bloquea(guarda, almacen, reloj):
    aprobar(almacen, reloj(), accion=Accion.BORRAR, detalle="borrar el correo m9z9 del banco")
    veredicto = guarda.revisar(*BORRA_M1)
    assert veredicto["action"] == "block" and "m1a2" in veredicto["message"]
    assert gastadas(almacen) == []


def test_un_borrado_sin_id_a_la_vista_no_pasa(guarda, almacen, reloj):
    aprobar(almacen, reloj(), accion=Accion.BORRAR, detalle="borrar el correo del banco")
    assert guarda.revisar(*terminal("composio execute GMAIL_MOVE_TO_TRASH -d '{}'"))["action"] == "block"


def test_un_evento_borrado_se_ata_a_su_event_id(guarda, almacen, reloj):
    aprobar(almacen, reloj(), accion=Accion.BORRAR, detalle="borrar el evento ev42 (Parcial)")
    orden = '{"calendar_id": "primary", "event_id": "ev42"}'
    assert guarda.revisar(*envio(orden, "GOOGLECALENDAR_DELETE_EVENT")) is None


def test_sin_aprobacion_el_bloqueo_dice_que_tiene_que_nombrar_el_detalle(guarda):
    mensaje = guarda.revisar(*envio(A_A))["message"]
    assert "ana@ejemplo.org" in mensaje and 'solicitar_aprobacion(accion="enviar"' in mensaje


def test_los_logs_no_llevan_ni_el_texto_ni_las_direcciones(guarda, almacen, reloj, caplog):
    aprobar(almacen, reloj(), detalle=SI_A)
    caplog.set_level("DEBUG", logger="lasecre.guarda_envios")
    guarda.revisar(*envio(A_B))
    guarda.revisar(*envio(A_A))
    registro = "\n".join(r.getMessage() for r in caplog.records)
    assert "GMAIL_SEND_EMAIL" in registro
    for secreto in ("ana@ejemplo.org", "beto@otro.net", "Texto", "Hola"):
        assert secreto not in registro


def test_nunca_devuelve_approve():
    """`approvals.mode: off` es yolo: un `approve` se aprobaría solo."""
    import inspect

    import lasecre.guarda_envios as modulo
    assert '"approve"' not in inspect.getsource(modulo)


# --- «🕐 Esta sesión» (fase 5, plan 2.5) -----------------------------------------
#
# Solo para comandos y herramientas reversibles de un hilo o de un turno. Caduca
# al acabar esa tarea o a los 30 minutos. Nunca para envíos, entregas, borrados
# ni pagos: esos van de uno en uno, una aprobación por acción.

from lasecre.guarda_envios import (  # noqa: E402
    DURACION_SESION,
    SesionNoAdmitida,
    admite_sesion,
    conceder_sesion,
    sesion_vigente,
)

IRREVERSIBLES = [Accion.ENVIAR, Accion.ENTREGAR, Accion.BORRAR, Accion.IRREVERSIBLE]


def pedir(almacen, momento, accion=Accion.COMANDO, tarea_id=None, propietario=DUENO):
    return almacen.crear_solicitud(TipoSolicitud.APROBACION, accion.value, propietario, momento,
                                   timeout_s=120, tarea_id=tarea_id, detalle="uv sync",
                                   accion=accion)


def test_la_sesion_dura_media_hora():
    assert DURACION_SESION == timedelta(minutes=30)


@pytest.mark.parametrize("accion", IRREVERSIBLES)
def test_esta_sesion_no_existe_para_envios_entregas_borrados_ni_pagos(accion):
    assert admite_sesion(accion) is False


def test_esta_sesion_existe_para_un_comando_reversible():
    assert admite_sesion(Accion.COMANDO) is True


@pytest.mark.parametrize("accion", [Accion.LEER, "comando-raro", "", None, "pagar"])
def test_lo_que_no_espera_un_si_o_no_se_conoce_no_admite_sesion(accion):
    assert admite_sesion(accion) is False


@pytest.mark.parametrize("accion", IRREVERSIBLES)
def test_conceder_una_sesion_para_algo_irreversible_se_rechaza(almacen, reloj, accion):
    solicitud = pedir(almacen, reloj(), accion)
    with pytest.raises(SesionNoAdmitida):
        conceder_sesion(almacen, solicitud, reloj())
    assert sesion_vigente(almacen, accion, DUENO, None, reloj()) is None


@pytest.mark.parametrize("accion", IRREVERSIBLES)
def test_ni_escribiendo_en_el_almacen_se_guarda_una_sesion_irreversible(almacen, reloj, accion):
    """La segunda barrera: aunque alguien llame al almacén a mano."""
    solicitud = pedir(almacen, reloj(), accion)
    with pytest.raises(SesionNoAdmitida):
        almacen.conceder_sesion(solicitud.id, accion, DUENO, None, reloj(),
                                reloj() + DURACION_SESION)


@pytest.mark.parametrize("accion", IRREVERSIBLES)
def test_una_fila_de_sesion_irreversible_metida_a_mano_no_vale(almacen, reloj, accion):
    """La tercera: una fila fabricada en SQLite tampoco da nada."""
    almacen.conexion.execute(
        "INSERT INTO permisos_sesion (solicitud_id, accion, propietario, tarea_id, desde, hasta)"
        " VALUES (?,?,?,?,?,?)",
        ("x", accion.value, DUENO, None, reloj().isoformat(),
         (reloj() + DURACION_SESION).isoformat()))
    assert sesion_vigente(almacen, accion, DUENO, None, reloj()) is None


def test_una_sesion_de_comando_vale_media_hora_y_caduca(almacen, reloj):
    solicitud = pedir(almacen, reloj())
    conceder_sesion(almacen, solicitud, reloj())
    assert sesion_vigente(almacen, Accion.COMANDO, DUENO, None, reloj()) == solicitud.id
    reloj.avanzar(minutes=29, seconds=59)
    assert sesion_vigente(almacen, Accion.COMANDO, DUENO, None, reloj()) == solicitud.id
    reloj.avanzar(seconds=1)
    assert sesion_vigente(almacen, Accion.COMANDO, DUENO, None, reloj()) is None


def test_una_sesion_caduca_al_acabar_su_tarea(almacen, reloj):
    tarea = almacen.crear_tarea("migrar tests", reloj())
    solicitud = pedir(almacen, reloj(), tarea_id=tarea.id)
    conceder_sesion(almacen, solicitud, reloj())
    assert sesion_vigente(almacen, Accion.COMANDO, DUENO, tarea.id, reloj()) == solicitud.id
    # Otra tarea no la hereda.
    otra = almacen.crear_tarea("otra cosa", reloj())
    assert sesion_vigente(almacen, Accion.COMANDO, DUENO, otra.id, reloj()) is None
    assert sesion_vigente(almacen, Accion.COMANDO, DUENO, None, reloj()) is None
    almacen.guardar(almacen.exigir(tarea.id).cancelar(reloj(), "acabó"))
    assert sesion_vigente(almacen, Accion.COMANDO, DUENO, tarea.id, reloj()) is None


def test_una_sesion_es_del_propietario(almacen, reloj):
    solicitud = pedir(almacen, reloj())
    conceder_sesion(almacen, solicitud, reloj())
    assert sesion_vigente(almacen, Accion.COMANDO, DUENO + 1, None, reloj()) is None


def test_parar_revoca_las_sesiones(almacen, reloj):
    solicitud = pedir(almacen, reloj())
    conceder_sesion(almacen, solicitud, reloj())
    almacen.revocar_sesiones(reloj())
    assert sesion_vigente(almacen, Accion.COMANDO, DUENO, None, reloj()) is None


def test_una_sesion_nunca_deja_pasar_un_envio_por_terminal(guarda, almacen, reloj):
    """La guarda de envíos solo gasta síes `concedidos` de su acción, uno por
    envío; una sesión no cuenta para nada."""
    solicitud = pedir(almacen, reloj())
    almacen.resolver(solicitud.id, EstadoSolicitud.CONCEDIDA, reloj())
    conceder_sesion(almacen, solicitud, reloj())
    assert guarda.revisar(*ENVIO)["action"] == "block"


@pytest.mark.parametrize("ruta", ["/home/marta/Documents/secre/seguro.example.com/factura.pdf",
                                  "/home/marta/Documents/salud/miseguro/autorizacion.pdf"])
def test_leer_lo_que_bajo_web_descargar_contamina_el_turno(ruta):
    """Revisión de Fable 5.2: lo que baja de una web es de fuera, como ~/Downloads."""
    from lasecre.guarda_envios import es_lectura_no_confiable

    assert es_lectura_no_confiable("read_file", {"path": ruta})
    assert not es_lectura_no_confiable("read_file", {"path": "/home/marta/Documents/notas.md"})

