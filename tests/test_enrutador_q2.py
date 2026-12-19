"""lasecre/enrutador.py: la taxonomía Q2 (a qué clase y canal va cada aviso)
y el contrato de verificadores. Todo puro y determinista: sin red ni modelo."""

from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from lasecre import enrutador as en
from lasecre import eventos
from lasecre_upc import vigilante_raco as vr

ZONA = ZoneInfo("Europe/Madrid")
AHORA = datetime(2026, 12, 8, 10, 0, tzinfo=ZONA)


def _h(texto: str) -> datetime:
    return datetime.fromisoformat(texto).replace(tzinfo=ZONA)


def _evento(**datos) -> eventos.Evento:
    base = {"clave": "x:1", "origen": "secre", "grupo": "caja", "titulo": "Algo"}
    return eventos.Evento.desde_dict({**base, **datos})


def _practica(titol, limit, *, asig="APRNS-GIA"):
    return {"codi_asg": asig, "grup": "", "data_limit": limit, "titol": titol,
            "data_modificacio": "2026-11-25T17:48:17"}


def _evento_raco(tipo_esperado, titol, limit, *, antes=None, momento=AHORA, asig="APRNS-GIA"):
    """El evento real que sale del vigilante para una bústia del Racó."""
    previo = vr.calcular_diff({}, vr.extraer_raco(antes or []), momento - timedelta(hours=1))[1]
    cambios, _ = vr.calcular_diff(previo, vr.extraer_raco([_practica(titol, limit, asig=asig)]), momento)
    [cambio] = cambios
    assert cambio["tipo"] == tipo_esperado
    return vr.a_evento(cambio)


def _sin_signos(texto: str) -> None:
    assert ";" not in texto
    assert not any(ord(c) > 0x2000 and c not in "«»¿¡" for c in texto), texto


# --- el contrato -------------------------------------------------------------------


def test_las_seis_clases_y_los_canales():
    assert en.CLASES == ("tarea_verificable", "decision_humana", "seguimiento_lazo",
                         "agrupable_digest", "telemetria_bandeja", "efimero_secreto")
    assert set(en.CANALES) == {"chat", "bandeja", "digest", "solo_push"}
    with pytest.raises(ValueError):
        en.DestinoAviso(clase="otra", canal="chat", reflejar_en_sesion=False,
                        siguiente_paso=None, clave_grupo_digest="", motivo="x")
    with pytest.raises(ValueError):
        en.DestinoAviso(clase="tarea_verificable", canal="telegram", reflejar_en_sesion=False,
                        siguiente_paso=None, clave_grupo_digest="", motivo="x")


def test_siguiente_paso_en_espanol_natural():
    with pytest.raises(ValueError):
        en.SiguientePaso(etiqueta="Bajar; enunciado", accion="bajar_enunciado", parametros={})
    with pytest.raises(ValueError):
        en.SiguientePaso(etiqueta="\U0001F4E5 Bajar", accion="bajar_enunciado", parametros={})
    with pytest.raises(ValueError):
        en.SiguientePaso(etiqueta="Bajar", accion="otra_cosa", parametros={})


def test_clasificar_es_determinista():
    evento = _evento_raco("nueva", "Laboratori 9", "2026-12-15T23:59:00")
    assert en.clasificar(evento, ahora=AHORA) == en.clasificar(evento, ahora=AHORA)


# --- tarea verificable: Racó y Atenea ----------------------------------------------


def test_bustia_nueva_a_siete_dias_va_al_digest_con_siguiente_paso():
    evento = _evento_raco("nueva", "Laboratori 9", "2026-12-15T23:59:00")
    destino = en.clasificar(evento, ahora=AHORA)
    assert destino.clase == "tarea_verificable"
    assert destino.canal == "digest"
    assert destino.clave_grupo_digest == "raco:APRNS-GIA"
    assert destino.siguiente_paso is not None
    assert destino.siguiente_paso.etiqueta == "Bajar enunciado"
    assert destino.siguiente_paso.accion == "bajar_enunciado"
    assert destino.siguiente_paso.parametros["clave"] == evento.clave
    assert destino.siguiente_paso.parametros["url"] == evento.url_externa
    assert en.PASO_YA_ENTREGADA.etiqueta == "Ya la entregué"
    _sin_signos(destino.siguiente_paso.etiqueta)


def test_dos_bustias_nuevas_de_la_misma_asignatura_comparten_grupo():
    una = en.clasificar(_evento_raco("nueva", "Laboratori 9", "2026-12-15T23:59:00"), ahora=AHORA)
    otra = en.clasificar(_evento_raco("nueva", "Laboratori 10", "2026-12-20T23:59:00"), ahora=AHORA)
    distinta = en.clasificar(_evento_raco("nueva", "Pecha Kucha", "2026-12-20T23:59:00",
                                          asig="CAP-GIA"), ahora=AHORA)
    assert una.clave_grupo_digest == otra.clave_grupo_digest == "raco:APRNS-GIA"
    assert distinta.clave_grupo_digest == "raco:CAP-GIA"


def test_bustia_nueva_a_menos_de_48h_va_directa_al_chat():
    [entrega] = vr.extraer_raco([_practica("Laboratori 9", "2026-12-09T23:59:00")])
    evento = vr.a_evento({"tipo": "hito_48h", "clave": entrega.clave, "entrega": entrega.como_dict(),
                          "horas_restantes": 37.98, "plazo_confirmado": True})
    destino = en.clasificar(evento, ahora=AHORA)
    assert destino.clase == "tarea_verificable"
    assert destino.canal == "chat" and destino.reflejar_en_sesion is True
    assert destino.siguiente_paso.accion == "declarar_entregada"
    assert destino.siguiente_paso.etiqueta == "Ya la entregué"


def test_nueva_que_vence_en_menos_de_48h_tambien_va_al_chat():
    # Una nueva (no línea base) que ya vence en 30 h: lo urgente no espera al digest.
    evento = _evento_raco("nueva", "Laboratori 9", "2026-12-09T16:00:00")
    destino = en.clasificar(evento, ahora=AHORA)
    assert destino.canal == "chat" and destino.clase == "tarea_verificable"
    assert destino.siguiente_paso.accion == "bajar_enunciado"


def test_plazo_movido_va_siempre_al_chat_aunque_quede_lejos():
    antes = [_practica("Laboratori 9", "2026-12-20T23:59:00")]
    evento = _evento_raco("plazo_movido", "Laboratori 9", "2026-12-28T23:59:00", antes=antes)
    destino = en.clasificar(evento, ahora=AHORA)
    assert destino.clase == "tarea_verificable"
    assert destino.canal == "chat" and destino.reflejar_en_sesion is True
    assert destino.siguiente_paso is not None


def test_las_horas_salen_del_plazo_y_de_ahora_no_del_texto():
    evento = _evento_raco("nueva", "Laboratori 9", "2026-12-15T23:59:00")
    # Seis días después, la misma bústia ya vence en menos de 48 h.
    assert en.clasificar(evento, ahora=_h("2026-12-14T10:00:00")).canal == "chat"


def test_entrega_de_atenea_nueva_agrupa_en_upc():
    payload = {"courses": [{"id": 1, "fullname": "270421 - TRACTAMENT DE LA VEU",
                            "assignments": [{"id": 7, "cmid": 9, "name": "P3",
                                             "duedate": int(_h("2026-12-20T23:59:00").timestamp())}]}]}
    previo = vr.calcular_diff({}, [], AHORA - timedelta(hours=1), fuentes=("atenea",))[1]
    [cambio], _ = vr.calcular_diff(previo, vr.extraer_atenea(payload), AHORA, fuentes=("atenea",))
    destino = en.clasificar(vr.a_evento(cambio), ahora=AHORA)
    assert destino.clase == "tarea_verificable" and destino.canal == "digest"
    assert destino.clave_grupo_digest == "upc"


def test_entregada_cierra_y_va_a_la_bandeja():
    evento = _evento(clave="raco:APRNS-GIA:lab-9", origen="vigilante-raco", grupo="agenda",
                     estado="resuelto", titulo="Entregada: Lab 9",
                     contexto={"tipo_cambio": "entregada", "fuente": "raco",
                               "estado_entrega": "entregada"})
    destino = en.clasificar(evento, ahora=AHORA)
    assert destino.clase == "telemetria_bandeja" and destino.canal == "bandeja"
    assert destino.reflejar_en_sesion is False


# --- tarea verificable: CI, PR, Todoist -------------------------------------------


def test_ci_rojo_en_rama_activa_es_tarea_con_ver_fallo():
    evento = _evento(clave="ci:marta/acme:main:test", origen="ci", grupo="ci", urgencia="alta",
                     titulo="acme en rojo: test (main)",
                     url_externa="https://github.com/marta/acme/actions",
                     contexto={"repo": "marta/acme", "rama": "main", "workflow": "test",
                               "run_url": "https://github.com/marta/acme/actions/runs/1"})
    destino = en.clasificar(evento, ahora=AHORA)
    assert destino.clase == "tarea_verificable" and destino.canal == "chat"
    assert destino.siguiente_paso.accion == "ver_fallo"
    assert destino.siguiente_paso.parametros["url"] == "https://github.com/marta/acme/actions/runs/1"


def test_ci_rojo_en_rama_que_no_esta_activa_va_a_la_bandeja():
    evento = _evento(clave="ci:marta/acme:vieja:test", origen="ci", grupo="ci", urgencia="alta",
                     titulo="acme en rojo", contexto={"repo": "marta/acme", "rama": "vieja",
                                                         "rama_activa": False})
    assert en.clasificar(evento, ahora=AHORA).clase == "telemetria_bandeja"


def test_pr_propio_es_tarea_verificable():
    evento = _evento(clave="pr:marta/secre:42", origen="github", grupo="t3", titulo="PR 42 con revisión",
                     url_externa="https://github.com/marta/secre/pull/42",
                     contexto={"tipo": "pr", "pr": 42, "repo": "marta/secre"})
    destino = en.clasificar(evento, ahora=AHORA)
    assert destino.clase == "tarea_verificable" and destino.canal == "chat"
    assert destino.siguiente_paso.accion == "abrir_pr"


def test_tarea_de_todoist_con_fecha():
    lejos = _evento(clave="todoist:1", origen="todoist", grupo="agenda", titulo="Pedir cita",
                    contexto={"plazo": {"vence": "2026-12-20T10:00:00+01:00", "fuente": "todoist",
                                        "plazo_confirmado": True}})
    cerca = _evento(clave="todoist:2", origen="todoist", grupo="agenda", titulo="Pagar",
                    contexto={"plazo": {"vence": "2026-12-08T20:00:00+01:00", "fuente": "todoist",
                                        "plazo_confirmado": True}})
    d_lejos, d_cerca = en.clasificar(lejos, ahora=AHORA), en.clasificar(cerca, ahora=AHORA)
    assert d_lejos.clase == d_cerca.clase == "tarea_verificable"
    assert d_lejos.canal == "digest" and d_lejos.clave_grupo_digest == "todoist"
    assert d_cerca.canal == "chat"
    assert d_cerca.siguiente_paso.accion == "marcar_hecho"


def test_tarea_de_todoist_sin_fecha_no_es_verificable():
    evento = _evento(clave="todoist:3", origen="todoist", grupo="agenda", titulo="Algún día")
    assert en.clasificar(evento, ahora=AHORA).clase != "tarea_verificable"


def test_plazo_sin_confirmar_no_cuenta_como_cerca():
    evento = _evento(clave="todoist:4", origen="todoist", grupo="agenda", titulo="Pedir cita",
                     contexto={"plazo": {"vence": "2026-12-08T20:00:00+01:00", "fuente": "todoist",
                                         "plazo_confirmado": False}})
    assert en.clasificar(evento, ahora=AHORA).canal != "chat"


# --- decisión humana ------------------------------------------------------------------


def test_correo_personal_urgente():
    evento = _evento(clave="gmail:abc", origen="correo", grupo="correo", urgencia="alta",
                     titulo="Laura pide confirmar la cena de hoy", sensible=True)
    destino = en.clasificar(evento, ahora=AHORA)
    assert destino.clase == "decision_humana" and destino.canal == "chat"
    assert destino.reflejar_en_sesion is True
    assert destino.siguiente_paso.accion == "crear_borrador"


@pytest.mark.parametrize("titulo", ["Invitación: comida del grupo el viernes",
                                    "Factura de Movistar de 42 €",
                                    "Te han cobrado 30 € de más"])
def test_invitacion_y_dinero_son_decision_aunque_no_sean_urgentes(titulo):
    evento = _evento(clave="gmail:x", origen="correo", grupo="correo", titulo=titulo)
    assert en.clasificar(evento, ahora=AHORA).clase == "decision_humana"


def test_login_inesperado():
    evento = _evento(clave="cuentas:google", origen="correo", grupo="cuentas", urgencia="alta",
                     titulo="Inicio de sesión nuevo en tu cuenta de Google", sensible=True)
    destino = en.clasificar(evento, ahora=AHORA)
    assert destino.clase == "decision_humana" and destino.canal == "chat"


def test_necesito_y_pregunta_de_t3():
    necesito = _evento(clave="necesito:1", origen="secre", grupo="caja", titulo="Necesito tu firma",
                       contexto={"necesito": True})
    pregunta = _evento(clave="t3:h1", origen="t3", grupo="t3", titulo="El hilo te pregunta algo",
                       url_externa="https://t3.example/h1",
                       contexto={"threadId": "h1", "estado": "pregunta"})
    assert en.clasificar(necesito, ahora=AHORA).clase == "decision_humana"
    destino = en.clasificar(pregunta, ahora=AHORA)
    assert destino.clase == "decision_humana" and destino.canal == "chat"
    assert destino.siguiente_paso.accion == "abrir_hilo_t3"
    assert destino.siguiente_paso.parametros["threadId"] == "h1"


# --- lazos, digest y bandeja ------------------------------------------------------------


def test_lazo_abierto_esperando_a_otro():
    evento = _evento(clave="lazo:1", origen="lazos", grupo="agenda", titulo="Marta no ha contestado",
                     contexto={"lazo": "l1", "tipo": "correo"})
    destino = en.clasificar(evento, ahora=AHORA)
    assert destino.clase == "seguimiento_lazo"
    assert destino.siguiente_paso.accion == "crear_borrador"
    assert destino.canal in ("digest", "chat")


def test_lazo_urgente_va_al_chat():
    evento = _evento(clave="lazo:2", origen="lazos", grupo="agenda", urgencia="alta",
                     titulo="Marta no ha contestado y vence mañana", contexto={"lazo": "l2"})
    assert en.clasificar(evento, ahora=AHORA).canal == "chat"


def test_aviso_informativo_lejano_se_agrupa():
    evento = _evento(clave="raco:aviso:99", origen="raco", grupo="agenda", urgencia="baja",
                     titulo="Cambio de aula en APRNS",
                     contexto={"asignatura": "APRNS-GIA", "fuente": "raco", "grupo_digest": "raco:APRNS-GIA"})
    destino = en.clasificar(evento, ahora=AHORA)
    assert destino.clase == "agrupable_digest" and destino.canal == "digest"
    assert destino.clave_grupo_digest == "raco:APRNS-GIA"
    assert destino.reflejar_en_sesion is False


@pytest.mark.parametrize("evento", [
    _evento(clave="cron:correo", origen="cron", grupo="ci", estado="resuelto", titulo="Vuelve"),
    _evento(clave="caja:disco", origen="caja", grupo="caja", urgencia="baja", titulo="Disco al 60 %"),
    _evento(clave="t3:h2", origen="t3", grupo="t3", titulo="El hilo ha terminado",
            contexto={"threadId": "h2", "estado": "fin", "informativo": True}),
])
def test_telemetria_va_a_la_bandeja(evento):
    destino = en.clasificar(evento, ahora=AHORA)
    assert destino.clase == "telemetria_bandeja" and destino.canal == "bandeja"
    assert destino.reflejar_en_sesion is False and destino.siguiente_paso is None


def test_hilo_t3_que_falla_no_es_telemetria():
    evento = _evento(clave="t3:h3", origen="t3", grupo="t3", titulo="El hilo ha fallado",
                     contexto={"threadId": "h3", "estado": "fallo"})
    destino = en.clasificar(evento, ahora=AHORA)
    assert destino.clase == "decision_humana" and destino.canal == "chat"
    assert destino.siguiente_paso.accion == "ver_fallo"


# --- efímero ---------------------------------------------------------------------------


def test_codigo_2fa_es_efimero_y_no_sale_en_el_destino():
    evento = _evento(clave="2fa:google", origen="correo", grupo="cuentas", urgencia="alta",
                     titulo="Código de Google", copiar="483920", sensible=True)
    destino = en.clasificar(evento, ahora=AHORA)
    assert destino.clase == "efimero_secreto"
    assert destino.canal == "solo_push"
    assert destino.reflejar_en_sesion is False
    assert destino.siguiente_paso is None and destino.clave_grupo_digest == ""
    assert "483920" not in repr(destino)


def test_efimero_gana_a_cualquier_otra_regla():
    evento = _evento(clave="t3:h9", origen="t3", grupo="t3", titulo="El hilo te pregunta",
                     copiar="111222", contexto={"threadId": "h9", "estado": "pregunta"})
    assert en.clasificar(evento, ahora=AHORA).clase == "efimero_secreto"


# --- verificadores -----------------------------------------------------------------------


def test_resultado_solo_admite_los_cuatro_estados():
    assert en.ESTADOS_VERIFICACION == ("hecho", "pendiente", "desconocido", "declarada")
    with pytest.raises(ValueError):
        en.ResultadoVerificacion(estado="entregada", evidencia="", fuente="x", verificado_en="")


def test_registro_verifica_con_lo_registrado():
    registro = en.RegistroVerificadores(reloj=lambda: AHORA)

    def raco(contexto):
        return en.ResultadoVerificacion(estado="hecho", evidencia="La API la da por entregada",
                                        fuente="raco", verificado_en=AHORA.isoformat())

    registro.registrar("raco", raco)
    assert "raco" in registro.nombres()
    assert registro.verificar("raco", {"clave": "raco:x"}).estado == "hecho"


def test_registro_falla_seguro():
    registro = en.RegistroVerificadores(reloj=lambda: AHORA)

    def roto(contexto):
        raise RuntimeError("token 483920 caducado")

    registro.registrar("roto", roto)
    registro.registrar("bool", lambda contexto: False)
    registro.registrar("raro", lambda contexto: "hecho")
    for nombre in ("roto", "bool", "raro", "no_existe"):
        resultado = registro.verificar(nombre, {})
        assert resultado.estado == "desconocido", nombre
        assert resultado.verificado_en == AHORA.isoformat()
    # El texto de la excepción no se copia (puede llevar secretos).
    assert "483920" not in repr(registro.verificar("roto", {}))


def test_registro_no_pisa_un_verificador_ya_registrado():
    registro = en.RegistroVerificadores()
    registro.registrar("raco", lambda c: None)
    with pytest.raises(ValueError):
        registro.registrar("raco", lambda c: None)
    with pytest.raises(ValueError):
        registro.registrar("", lambda c: None)
    with pytest.raises(TypeError):
        registro.registrar("x", "no es una función")


def test_declarar_hecho_es_declarada_no_hecho():
    registro = en.RegistroVerificadores(reloj=lambda: AHORA)
    resultado = registro.declarar_hecho()
    assert resultado.estado == "declarada" and resultado.fuente == "dueno"
    assert resultado.verificado_en == AHORA.isoformat()


# --- cruce Racó y Atenea -----------------------------------------------------------------


def _raco(titulo="Lab 9 Autoregressius", asig="TVD", plazo="2026-12-10T23:59:00+01:00"):
    return vr.Entrega(id=f"{asig}:x", fuente="raco", asignatura=asig, titulo=titulo,
                      plazo_iso=plazo, entregada=None, url=vr.URL_RACO, modificada_iso=None)


def _atenea(titulo="Lab 9: Autoregressius", asig="TVD", plazo="2026-12-11T10:00:00+01:00",
            entregada=True, id_="7"):
    return vr.Entrega(id=id_, fuente="atenea", asignatura=asig, titulo=titulo, plazo_iso=plazo,
                      entregada=entregada, url="https://atenea.upc.edu/", modificada_iso=None)


def test_cruce_fiable_devuelve_el_estado_de_atenea():
    resultado = vr.cruzar_raco_atenea(_raco(), [_atenea()], ahora=AHORA)
    assert resultado.estado == "hecho" and resultado.fuente == "atenea:7"
    assert vr.cruzar_raco_atenea(_raco(), [_atenea(entregada=False)], ahora=AHORA).estado == "pendiente"
    assert vr.cruzar_raco_atenea(_raco(), [_atenea(entregada=None)], ahora=AHORA).estado == "desconocido"


@pytest.mark.parametrize("atenea", [
    [_atenea(asig="OTRA")],                                       # otra asignatura
    [_atenea(titulo="Lab 10")],                                   # otro título
    [_atenea(plazo="2026-12-12T10:00:00+01:00")],                 # plazo a más de 24 h
    [_atenea(plazo=None)],                                        # sin plazo no hay cruce fiable
    [_atenea(id_="7"), _atenea(id_="8")],                         # dos candidatas: ambiguo
    [],
])
def test_cruce_dudoso_es_desconocido(atenea):
    assert vr.cruzar_raco_atenea(_raco(), atenea, ahora=AHORA).estado == "desconocido"


def test_cruce_normaliza_tildes_mayusculas_y_signos():
    raco = _raco(titulo="Pràctica 2 - Diàleg", asig="tvd")
    atenea = _atenea(titulo="PRACTICA 2: DIALEG", asig="TVD")
    assert vr.cruzar_raco_atenea(raco, [atenea], ahora=AHORA).estado == "hecho"
