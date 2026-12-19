"""Frentes por quién mueve ficha: plazos, cubos, cursor, coste y snapshot. Sin red."""
from __future__ import annotations

import json
import stat
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from lasecre import frentes as fr
from lasecre.frentes import Senal

MADRID = fr.ZONA
# Martes 1 de diciembre de 2026.
LUNES = datetime(2026, 11, 30, 9, 0, tzinfo=MADRID)
MARTES = datetime(2026, 12, 1, 10, 0, tzinfo=MADRID)
REF = {"fuente": "correo", "id": "m1", "fecha": "2026-12-01T09:00:00+00:00"}


def madrid(*args) -> datetime:
    return datetime(*args, tzinfo=MADRID)


# --- plazos -------------------------------------------------------------------


def test_plazo_dia_de_la_semana_con_hora_se_ancla_al_mensaje():
    p = fr.extraer_plazo("Mándalo antes del viernes 17:00, porfa", MARTES, REF)
    assert p.plazo_confirmado and not p.solo_fecha
    assert p.vence == madrid(2026, 12, 4, 17, 0)
    assert p.fuente == REF and "viernes" in p.texto


def test_plazo_dia_sin_hora_vence_al_final_del_dia():
    p = fr.extraer_plazo("Lo necesito para el jueves", MARTES, REF)
    assert p.solo_fecha and p.vence == madrid(2026, 12, 3, 23, 59)


def test_el_mismo_dia_de_la_semana_ya_pasado_es_la_semana_siguiente():
    tarde = madrid(2026, 12, 1, 19, 0)
    p = fr.extraer_plazo("antes del martes a las 18", tarde, REF)
    assert p.vence == madrid(2026, 12, 8, 18, 0)


def test_plazo_relativo_en_dias_cuenta_desde_el_mensaje():
    p = fr.extraer_plazo("Os lo confirmamos en 3 días", MARTES, REF)
    assert p.vence == MARTES + timedelta(days=3) and p.duracion_h == 72


def test_plazo_relativo_en_horas_con_numero_en_letra():
    p = fr.extraer_plazo("tenéis dos horas para votar", MARTES, REF)
    assert p.vence == MARTES + timedelta(hours=2)


def test_plazo_desde_tu_aviso_queda_pendiente_sin_fecha():
    p = fr.extraer_plazo("tienen 24 h desde tu aviso", MARTES, REF)
    assert p.plazo_confirmado and p.pendiente_de_aviso and p.vence is None
    assert p.duracion_h == 24
    avisado = p.anclar(madrid(2026, 12, 1, 18, 17), {"fuente": "correo", "id": "m2"})
    assert avisado.vence == madrid(2026, 12, 2, 18, 17)
    assert avisado.fuente == {"compromiso": REF, "aviso": {"fuente": "correo", "id": "m2"}}


def test_plazo_con_el_aviso_delante_como_lo_dijo_carreras():
    texto = ("Plan: tú avisas cuando la carga esté completa, y desde ese aviso "
             "Ángel y David tienen menos de 24h para comparar.")
    p = fr.extraer_plazo(texto, MARTES, REF)
    assert p.pendiente_de_aviso and p.duracion_h == 24


def test_fecha_numerica_y_fecha_en_texto():
    assert fr.extraer_plazo("entrega el 15/12 a las 9:30", MARTES, REF).vence == madrid(2026, 12, 15, 9, 30)
    assert fr.extraer_plazo("como tarde el 10 de enero", MARTES, REF).vence == madrid(2027, 1, 10, 23, 59)


def test_manana_solo_cuenta_con_una_pista_de_plazo():
    assert fr.extraer_plazo("Mañana te digo algo", MARTES, REF) is None
    p = fr.extraer_plazo("lo quiero para mañana a las 12", MARTES, REF)
    assert p.vence == madrid(2026, 12, 2, 12, 0)


def test_el_viernes_sin_pista_no_es_un_plazo():
    assert fr.extraer_plazo("El viernes fuimos al cine y genial", MARTES, REF) is None


def test_un_numero_suelto_tras_el_dia_no_es_una_hora():
    p = fr.extraer_plazo("antes del viernes 3 personas", MARTES, REF)
    assert p.solo_fecha and p.vence == madrid(2026, 12, 4, 23, 59)


def test_lo_vago_queda_como_plazo_no_confirmado_y_sin_fecha():
    p = fr.extraer_plazo("Te lo paso la semana que viene", MARTES, REF)
    assert p is not None and not p.plazo_confirmado and p.vence is None


def test_sin_plazo_devuelve_none():
    assert fr.extraer_plazo("Hola, ¿qué tal todo?", MARTES, REF) is None


def test_las_fechas_sin_zona_se_rechazan():
    with pytest.raises(fr.FrenteError):
        fr.extraer_plazo("en 3 días", datetime(2026, 12, 1, 10), REF)


# --- dueño por reglas ---------------------------------------------------------


def s(frente="correo:google:h1", momento=MARTES, autor="otro", texto="", titulo="Asunto",
      quien="Ana", id=None, fuente="correo", **kw) -> Senal:
    return Senal(fuente=fuente, id=id or f"{frente}:{momento.isoformat()}:{autor}", frente=frente,
                 momento=momento, autor=autor, titulo=titulo, texto=texto, quien=quien, **kw)


class Fuente:
    """Adaptador de mentira: devuelve todo lo que tiene; el cursor filtra."""

    def __init__(self, nombre, senales=(), vivos=None, falla=False):
        self.nombre, self.senales, self._vivos, self.falla = nombre, list(senales), vivos, falla
        self.desde = []

    def novedades(self, desde):
        self.desde.append(desde)
        if self.falla:
            raise RuntimeError("sin red")
        return list(self.senales)


class FuenteViva(Fuente):
    def vivos(self):
        return self._vivos


def pasar(senales, ahora=None, estado=None, **kw):
    estado = estado or fr.Estado()
    informe = fr.pasada(estado, [Fuente("correo", senales)], ahora or madrid(2026, 12, 1, 20, 0), **kw)
    return estado, informe


def test_una_pregunta_de_otro_le_toca_a_dueno_sin_fecha():
    estado, informe = pasar([s(texto="¿Me confirmas si vienes al taller?")])
    f = estado.frentes["correo:google:h1"]
    assert f.dueno == "dueno" and f.cubo() == "tu_sin_fecha" and informe.n0 == 1
    assert "Ana" in f.espera


def test_una_peticion_con_plazo_le_toca_a_dueno_con_fecha():
    estado, _ = pasar([s(texto="Necesito que firmes el acuerdo antes del viernes 17:00")])
    f = estado.frentes["correo:google:h1"]
    assert f.cubo() == "tu_con_fecha" and f.vence() == madrid(2026, 12, 4, 17, 0)
    assert f.plazo.fuente["id"].startswith("correo:google:h1")


def test_dueno_pregunta_y_queda_en_manos_de_otros_con_recordatorio_sugerido():
    estado, _ = pasar([s(autor="dueno", texto="¿Me pasas el presupuesto?", quien="Taller")])
    f = estado.frentes["correo:google:h1"]
    assert f.cubo() == "otros" and f.quien == "Taller"
    assert f.recordar == MARTES + fr.ESPERA_OTROS and f.vence() is None
    assert f.como_dict()["recordar"]["plazo_confirmado"] is False


def test_una_promesa_de_otro_con_plazo_vence_en_su_plazo():
    estado, _ = pasar([s(texto="Te lo envío en 2 días, estamos en ello")])
    f = estado.frentes["correo:google:h1"]
    assert f.cubo() == "otros" and f.vence() == MARTES + timedelta(days=2)


def test_la_respuesta_de_dueno_cierra_su_frente():
    estado, informe = pasar([s(texto="¿Puedes revisar esto?"),
                             s(autor="dueno", momento=MARTES + timedelta(hours=1), texto="Hecho, ahí lo tienes.")])
    assert estado.frentes["correo:google:h1"].estado == "cerrado"
    assert informe.cerrados == ["correo:google:h1"]


def test_un_gracias_de_la_otra_parte_cierra_el_frente():
    estado, _ = pasar([s(autor="dueno", texto="¿Me pasas el PDF?"),
                       s(momento=MARTES + timedelta(hours=2), texto="¡Gracias!")])
    assert estado.frentes["correo:google:h1"].estado == "cerrado"


def test_lo_citado_no_cuenta_como_pregunta():
    texto = "Perfecto, lo dejamos así entonces.\n\nEl lun, 30 nov la persona escribió:\n> ¿Lo vemos el viernes?"
    estado, _ = pasar([s(texto=texto)])
    assert "correo:google:h1" not in estado.frentes


def test_kora_compromiso_y_aviso_de_dueno():
    """«Tú avisas y desde ese aviso Ángel y David tienen menos de 24 h.» La persona
    avisa el martes 18:17: la ventana de ellos se cierra el miércoles 18:17."""
    compromiso = s(frente="correo:upc:kora", momento=madrid(2026, 11, 30, 12, 0), quien="Carreras",
                   titulo="KORA: plan de comparación",
                   texto=("Resumen de la reunión. Plan: tú avisas cuando la carga esté completa, y desde "
                          "ese aviso Ángel y David tienen menos de 24h para comparar los datos."))
    estado, _ = pasar([compromiso], ahora=madrid(2026, 11, 30, 20, 0))
    f = estado.frentes["correo:upc:kora"]
    assert f.dueno == "dueno" and f.cubo() == "tu_sin_fecha" and f.plazo.pendiente_de_aviso

    aviso = s(frente="correo:upc:kora", momento=madrid(2026, 12, 1, 18, 17), autor="dueno",
              quien="Ángel", titulo="KORA: plan de comparación", texto="Carga completa. Ya podéis comparar.")
    fr.pasada(estado, [Fuente("correo", [compromiso, aviso])], madrid(2026, 12, 1, 20, 0))
    f = estado.frentes["correo:upc:kora"]
    assert f.estado == "abierto" and f.cubo() == "otros"
    assert f.vence() == madrid(2026, 12, 2, 18, 17)
    assert f.plazo.plazo_confirmado
    assert f.plazo.fuente["compromiso"]["fecha"] == compromiso.ref["fecha"]
    assert f.plazo.fuente["aviso"]["fecha"] == aviso.ref["fecha"]
    assert f.desde == aviso.momento

    # Al día siguiente de vencer, el snapshot propone recordárselo.
    snap = fr.snapshot(estado, madrid(2026, 12, 3, 9, 0))
    assert snap["otros"][0]["proponer_recordatorio"] is True
    assert "¿Se lo recuerdo?" in fr.renderizar(estado, madrid(2026, 12, 3, 9, 0))


# --- fuentes estructuradas ----------------------------------------------------


def test_todoist_con_vencimiento_va_a_tu_con_fecha_y_al_completar_se_cierra():
    tarea = {"id": "77", "content": "Pagar matrícula", "added_at": "2026-11-20T08:00:00Z",
             "due": {"date": "2026-12-05"}, "url": "https://app.todoist.com/t/77"}
    senal = fr.senal_de_todoist(tarea)
    assert senal.dueno == "dueno" and senal.vence == madrid(2026, 12, 5, 23, 59) and senal.vence_solo_fecha
    estado = fr.Estado()
    fr.pasada(estado, [Fuente("todoist", [senal])], MARTES)
    f = estado.frentes["todoist:77"]
    assert f.cubo() == "tu_con_fecha" and f.plazo.fuente["fuente"] == "todoist"
    hecha = fr.senal_de_todoist({**tarea, "updated_at": "2026-12-01T12:00:00Z", "checked": True})
    fr.pasada(estado, [Fuente("todoist", [hecha])], MARTES + timedelta(hours=3))
    assert estado.frentes["todoist:77"].estado == "cerrado"


def test_todoist_sin_fecha_de_alta_no_se_inventa():
    assert fr.senal_de_todoist({"id": "1", "content": "x"}) is None


def test_todoist_desaparecida_de_la_lista_se_cierra_por_vivos():
    t = fr.senal_de_todoist({"id": "5", "content": "Renta 4: DNI", "added_at": "2026-11-13T09:00:00Z"})
    estado = fr.Estado()
    fr.pasada(estado, [FuenteViva("todoist", [t], vivos={"todoist:5"})], MARTES)
    assert estado.frentes["todoist:5"].cubo() == "tu_sin_fecha"
    fr.pasada(estado, [FuenteViva("todoist", [], vivos=set())], MARTES + timedelta(hours=1))
    assert estado.frentes["todoist:5"].estado == "cerrado"


def test_vivos_none_no_cierra_nada():
    t = fr.senal_de_todoist({"id": "5", "content": "x", "added_at": "2026-11-13T09:00:00Z"})
    estado = fr.Estado()
    fr.pasada(estado, [FuenteViva("todoist", [t], vivos=None)], MARTES)
    fr.pasada(estado, [FuenteViva("todoist", [], vivos=None)], MARTES)
    assert estado.frentes["todoist:5"].estado == "abierto"


def _evento(**kw):
    base = {"id": "ev1", "summary": "Reunión Halo", "updated": "2026-12-01T08:00:00Z",
            "start": {"dateTime": "2026-12-03T15:00:00+01:00"}, "htmlLink": "https://calendar.google.com/x",
            "organizer": {"email": "aina@halo.es", "displayName": "Aina"},
            "attendees": [{"email": "marta@x", "self": True, "responseStatus": "needsAction"}]}
    return {**base, **kw}


def test_invitacion_sin_contestar_le_toca_a_dueno_con_la_fecha_del_evento():
    senal = fr.senal_de_evento(_evento(), MARTES)
    estado = fr.Estado()
    fr.pasada(estado, [Fuente("calendar", [senal])], MARTES)
    f = estado.frentes["calendar:ev1"]
    assert f.cubo() == "tu_con_fecha" and f.vence() == madrid(2026, 12, 3, 15, 0)
    assert f.quien == "Aina" and f.espera == "contestar a la invitación"
    contestada = _evento(updated="2026-12-01T09:00:00Z",
                         attendees=[{"email": "marta@x", "self": True, "responseStatus": "accepted"}])
    fr.pasada(estado, [Fuente("calendar", [fr.senal_de_evento(contestada, MARTES)])], MARTES)
    assert estado.frentes["calendar:ev1"].estado == "cerrado"


def test_evento_que_organiza_dueno_con_invitados_sin_contestar_es_de_otros():
    e = _evento(organizer={"self": True}, attendees=[
        {"self": True, "responseStatus": "accepted"},
        {"email": "marc@x", "displayName": "Marc", "responseStatus": "needsAction"}])
    senal = fr.senal_de_evento(e, MARTES)
    assert senal.dueno == "otro" and "Marc" in senal.espera


def test_evento_pasado_o_cancelado_cierra():
    assert fr.senal_de_evento(_evento(status="cancelled"), MARTES).cerrado
    assert fr.senal_de_evento(_evento(), madrid(2026, 12, 4, 9, 0)).cerrado


def test_correo_automatico_o_de_promociones_no_es_senal():
    m = {"threadId": "t", "messageId": "m", "messageTimestamp": "2026-12-01T09:00:00Z",
         "labelIds": ["INBOX"], "sender": "no-reply@vercel.com", "subject": "Deploy"}
    assert fr.senal_de_correo(m, "google") is None
    assert fr.senal_de_correo({**m, "sender": "a@b.c", "labelIds": ["CATEGORY_PROMOTIONS"]}, "google") is None
    assert fr.senal_de_correo({**m, "sender": "a@b.c", "labelIds": ["DRAFT"]}, "google") is None


def test_correo_de_otro_y_enviado_por_marta():
    m = {"threadId": "t9", "messageId": "m9", "messageTimestamp": "2026-12-01T09:00:00Z",
         "labelIds": ["INBOX"], "sender": "Ana Pérez <ana@x.com>", "subject": "Factura",
         "messageText": "¿Me la reenvías?"}
    otro = fr.senal_de_correo(m, "google")
    assert otro.autor == "otro" and otro.quien == "Ana Pérez" and otro.contacto == "ana@x.com"
    assert otro.frente == "correo:google:t9"
    enviado = fr.senal_de_correo({**m, "labelIds": ["SENT"], "to": "Marc <marc@y.com>"}, "google")
    assert enviado.autor == "dueno" and enviado.quien == "Marc"


def test_whatsapp_privado_si_grupo_no():
    fila = {"id": "w1", "chat": "34600111222@s.whatsapp.net", "texto": "¿Vienes?", "cuando": MARTES,
            "de_dueno": False, "nombre_chat": "Marc"}
    senal = fr.senal_de_whatsapp(fila)
    assert senal.frente == "whatsapp:34600111222@s.whatsapp.net" and senal.autor == "otro"
    assert fr.senal_de_whatsapp({**fila, "chat": "123@g.us"}) is None


def test_lazos_manual_es_de_la_secre_y_correo_se_funde_con_su_hilo():
    manual = SimpleNamespace(id=1, tipo="manual", clave="baja", titulo="Confirmación de la baja",
                             detalle="", vence_en=madrid(2026, 12, 5, 0, 0), estado="abierto",
                             contexto={}, creado=LUNES)
    correo = SimpleNamespace(id=2, tipo="correo", clave="google:h1:m1", titulo="Sin respuesta: Factura",
                             detalle="", vence_en=LUNES + timedelta(days=3), estado="abierto",
                             contexto={"cuenta": "google", "hilo": "h1", "para": "ana@x.com"}, creado=LUNES)
    estado = fr.Estado()
    lazos = [manual, correo]
    fr.pasada(estado, [fr.AdaptadorLazos(lambda: lazos)], MARTES)
    assert estado.frentes["lazo:manual:baja"].cubo() == "secre"
    assert estado.frentes["lazo:manual:baja"].vence() == madrid(2026, 12, 5, 0, 0)
    f = estado.frentes["correo:google:h1"]
    assert f.cubo() == "otros" and f.vence() is None   # la espera por defecto no es un plazo
    # El lazo manual se cierra: su frente también.
    lazos.remove(manual)
    fr.pasada(estado, [fr.AdaptadorLazos(lambda: lazos)], MARTES + timedelta(hours=1))
    assert estado.frentes["lazo:manual:baja"].estado == "cerrado"


# --- cuatro cubos y limpieza --------------------------------------------------


def _estado_completo(ahora):
    estado = fr.Estado()
    fuentes = [
        Fuente("correo", [
            s(frente="correo:google:marato", texto="¿Puedes confirmar el voluntariado antes del jueves 12:00?",
              titulo="Marató", quien="Organización"),
            s(frente="correo:google:acme", texto="¿Qué decides con los dos posts?", titulo="Acme",
              quien="Nat"),
            s(frente="correo:google:mediamarkt", autor="dueno", texto="¿Me confirmáis la devolución?",
              titulo="MediaMarkt", quien="MediaMarkt"),
        ]),
        fr.AdaptadorLazos(lambda: [SimpleNamespace(
            id=1, tipo="manual", clave="baja", titulo="Confirmación de la baja", detalle="",
            vence_en=None, estado="abierto", contexto={}, creado=MARTES)]),
    ]
    fr.pasada(estado, fuentes, ahora)
    return estado


def test_cada_frente_cae_en_exactamente_uno_de_los_cuatro_cubos():
    estado = _estado_completo(MARTES)
    grupos = fr.agrupar(estado, MARTES)
    assert set(grupos) == set(fr.CUBOS) | {"limpieza"}
    claves = {c: [f.clave for f in grupos[c]] for c in grupos}
    assert claves == {"tu_con_fecha": ["correo:google:marato"], "tu_sin_fecha": ["correo:google:acme"],
                      "otros": ["correo:google:mediamarkt"], "secre": ["lazo:manual:baja"], "limpieza": []}
    todas = [c for lista in claves.values() for c in lista]
    assert len(todas) == len(set(todas)) == 4


def test_tu_con_fecha_se_ordena_por_urgencia():
    estado = fr.Estado()
    fr.pasada(estado, [Fuente("correo", [
        s(frente="correo:g:tarde", texto="¿Lo firmas antes del viernes?"),
        s(frente="correo:g:pronto", texto="¿Lo revisas antes del miércoles 10:00?"),
    ])], MARTES)
    assert [f.clave for f in fr.agrupar(estado, MARTES)["tu_con_fecha"]] == ["correo:g:pronto", "correo:g:tarde"]


def test_frente_parado_mas_alla_del_umbral_va_a_limpieza():
    estado = fr.Estado()
    viejo = madrid(2026, 9, 10, 10, 0)
    fr.pasada(estado, [Fuente("todoist", [fr.senal_de_todoist(
        {"id": "raco", "content": "Racó: prácticas", "added_at": viejo.isoformat()})])], viejo)
    grupos = fr.agrupar(estado, MARTES)
    assert [f.clave for f in grupos["limpieza"]] == ["todoist:raco"]
    assert grupos["tu_sin_fecha"] == []
    snap = fr.snapshot(estado, MARTES)
    assert snap["limpieza"][0]["pregunta"] == "¿la dejamos morir o la retomamos?"
    # El umbral es configurable.
    assert fr.agrupar(estado, MARTES, umbral=timedelta(days=120))["limpieza"] == []


def test_un_plazo_futuro_sostiene_un_frente_parado():
    estado = fr.Estado()
    viejo = madrid(2026, 10, 1, 10, 0)
    fr.pasada(estado, [Fuente("todoist", [fr.senal_de_todoist(
        {"id": "x", "content": "Renovar DNI", "added_at": viejo.isoformat(), "due": {"date": "2026-12-20"}})])], viejo)
    assert fr.agrupar(estado, MARTES)["limpieza"] == []


# --- incremental y cursor -----------------------------------------------------


def test_la_segunda_pasada_sin_novedades_no_toca_nada_ni_llama_al_modelo():
    senales = [s(texto="¿Vienes el viernes?"), s(frente="correo:g:2", texto="Una explicación larga y sin "
                                                  "pregunta que las reglas no saben clasificar bien del todo")]
    extractor = ExtractorFalso()
    estado = fr.Estado()
    fuente = Fuente("correo", senales)
    primera = fr.pasada(estado, [fuente], MARTES, extractor=extractor)
    assert primera.nuevas == {"correo": 2} and extractor.llamadas == 1
    segunda = fr.pasada(estado, [fuente], MARTES + timedelta(hours=1), extractor=extractor)
    assert segunda.nuevas == {"correo": 0} and segunda.tocados == [] and extractor.llamadas == 1
    assert fuente.desde[1] == estado.cursores["correo"].momento


def test_el_cursor_no_pierde_dos_mensajes_del_mismo_segundo():
    a = s(id="a", texto="¿Uno?")
    estado = fr.Estado()
    fr.pasada(estado, [Fuente("correo", [a])], MARTES)
    b = s(id="b", frente="correo:g:otro", texto="¿Dos?")      # mismo momento que a
    informe = fr.pasada(estado, [Fuente("correo", [a, b])], MARTES)
    assert informe.nuevas == {"correo": 1} and "correo:g:otro" in estado.frentes


def test_una_fuente_que_falla_no_avanza_su_cursor_ni_cierra_nada():
    estado, _ = pasar([s(texto="¿Vienes?")])
    antes = estado.cursores["correo"].momento
    informe = fr.pasada(estado, [Fuente("correo", falla=True)], MARTES + timedelta(days=1))
    assert informe.fallos and estado.cursores["correo"].momento == antes
    assert estado.frentes["correo:google:h1"].estado == "abierto"


def test_solo_se_tocan_los_frentes_con_novedades():
    estado = fr.Estado()
    viejas = [s(frente=f"correo:g:{i}", id=f"v{i}", texto="¿Algo?") for i in range(30)]
    fr.pasada(estado, [Fuente("correo", viejas)], MARTES)
    nueva = s(frente="correo:g:3", id="n", momento=MARTES + timedelta(hours=1), autor="dueno", texto="Hecho.")
    informe = fr.pasada(estado, [Fuente("correo", viejas + [nueva])], MARTES + timedelta(hours=2))
    assert informe.tocados == ["correo:g:3"] and informe.nuevas == {"correo": 1}


def test_el_estado_sobrevive_a_disco_y_es_privado(tmp_path):
    almacen = fr.Almacen(tmp_path / "estado")
    estado = _estado_completo(MARTES)
    almacen.guardar(estado, MARTES)
    for nombre in (fr.ESTADO, fr.SNAPSHOT_JSON, fr.SNAPSHOT_MD):
        assert stat.S_IMODE((tmp_path / "estado" / nombre).stat().st_mode) == 0o600
    recargado = almacen.cargar()
    assert recargado.como_dict() == estado.como_dict()
    assert fr.leer_snapshot(tmp_path / "estado") == fr.renderizar(estado, MARTES)
    assert fr.leer_snapshot(tmp_path / "nada") == ""


# --- Nivel 1: un lote, presupuesto, sin fechas del modelo ---------------------


class ExtractorFalso:
    def __init__(self, respuestas=None, falla=False):
        self.respuestas, self.falla = respuestas, falla
        self.llamadas = 0
        self.lotes = []

    def clasificar(self, deltas, max_tokens_salida):
        self.llamadas += 1
        self.lotes.append((list(deltas), max_tokens_salida))
        if self.falla:
            raise TimeoutError
        if self.respuestas is not None:
            return self.respuestas
        return [fr.Clasificacion(d.frente, "otro", "que conteste", "") for d in deltas]


AMBIGUO = "Os cuento cómo va lo del proyecto, que hay bastantes novedades con el cliente y tal"


def test_lo_ambiguo_va_en_un_solo_lote_y_queda_clasificado():
    senales = [s(frente=f"whatsapp:{i}", fuente="whatsapp", id=f"w{i}", texto=AMBIGUO) for i in range(5)]
    extractor = ExtractorFalso()
    estado = fr.Estado()
    informe = fr.pasada(estado, [Fuente("whatsapp", senales)], MARTES, extractor=extractor)
    assert extractor.llamadas == 1 and informe.llamadas_n1 == 1
    assert informe.n1_enviados == 5 and informe.n0 == 0
    assert all(f.confianza == "media" and f.dueno == "otro" for f in estado.frentes.values())
    assert estado.cola_n1 == [] and informe.n1_tokens <= fr.PRESUPUESTO_N1
    assert estado.tokens_n1 == informe.n1_tokens


def test_el_lote_respeta_el_presupuesto_y_lo_que_sobra_espera():
    senales = [s(frente=f"whatsapp:{i}", fuente="whatsapp", id=f"w{i}", texto=AMBIGUO * 3,
                 momento=MARTES + timedelta(minutes=i)) for i in range(40)]
    extractor = ExtractorFalso()
    estado = fr.Estado()
    informe = fr.pasada(estado, [Fuente("whatsapp", senales)], MARTES + timedelta(hours=1),
                        extractor=extractor, presupuesto_tokens=800)
    enviados, salida_max = extractor.lotes[0]
    assert fr.coste_lote(enviados) <= 800 and informe.n1_tokens <= 800
    assert salida_max == fr.SALIDA_N1_POR_DELTA * len(enviados)
    assert 0 < informe.n1_enviados < 40 and informe.n1_pendientes == 40 - informe.n1_enviados
    # Primero lo más reciente.
    assert max(d.momento for d in enviados) == MARTES + timedelta(minutes=39)
    # La siguiente pasada, sin nada nuevo, sigue con la cola: otro lote, no se relee nada.
    otra = fr.pasada(estado, [Fuente("whatsapp", senales)], MARTES + timedelta(hours=2),
                     extractor=extractor, presupuesto_tokens=800)
    assert otra.nuevas == {"whatsapp": 0} and otra.n1_enviados > 0 and extractor.llamadas == 2


def test_cada_delta_lleva_solo_un_fragmento_corto_y_lo_propio():
    largo = "Hola. " + "x" * 2000 + "\n\nEl lun Ana escribió:\n> cosa citada"
    estado = fr.Estado()
    fr.pasada(estado, [Fuente("correo", [s(texto=largo)])], MARTES)
    (delta,) = estado.cola_n1
    assert len(delta.fragmento) <= fr.MAX_FRAGMENTO and "citada" not in delta.fragmento


def test_sin_extractor_lo_ambiguo_queda_provisional_y_en_cola():
    estado = fr.Estado()
    informe = fr.pasada(estado, [Fuente("correo", [s(texto=AMBIGUO)])], MARTES)
    f = estado.frentes["correo:google:h1"]
    assert f.confianza == "baja" and f.dueno == "dueno" and informe.llamadas_n1 == 0
    assert informe.n1_pendientes == 1


def test_el_modelo_no_pone_fechas_ni_inventa_frentes():
    texto = "Bueno, pues lo hablamos con calma y nos vemos antes del viernes 10:00 para cerrarlo"
    respuestas = [fr.Clasificacion("correo:google:h1", "dueno", "cerrar el acuerdo", "Ana",
                                   cita="antes del viernes 10:00"),
                  fr.Clasificacion("correo:google:inventado", "dueno", "x")]
    estado = fr.Estado()
    fr.pasada(estado, [Fuente("correo", [s(texto=texto)])], MARTES, extractor=ExtractorFalso(respuestas))
    f = estado.frentes["correo:google:h1"]
    assert f.vence() == madrid(2026, 12, 4, 10, 0)        # calculada por reglas, anclada al mensaje
    assert f.plazo.fuente["id"] == f.refs[-1]["id"]
    assert "correo:google:inventado" not in estado.frentes


def test_una_cita_que_no_esta_en_el_texto_no_da_plazo():
    respuestas = [fr.Clasificacion("correo:google:h1", "dueno", "x", cita="antes del 24/12")]
    estado = fr.Estado()
    fr.pasada(estado, [Fuente("correo", [s(texto=AMBIGUO)])], MARTES, extractor=ExtractorFalso(respuestas))
    assert estado.frentes["correo:google:h1"].vence() is None


def test_ninguno_cierra_el_frente():
    estado = fr.Estado()
    fr.pasada(estado, [Fuente("correo", [s(texto=AMBIGUO)])], MARTES,
              extractor=ExtractorFalso([fr.Clasificacion("correo:google:h1", "ninguno")]))
    assert estado.frentes["correo:google:h1"].estado == "cerrado"


def test_si_el_extractor_falla_la_cola_sigue_para_la_proxima():
    estado = fr.Estado()
    informe = fr.pasada(estado, [Fuente("correo", [s(texto=AMBIGUO)])], MARTES,
                        extractor=ExtractorFalso(falla=True))
    assert informe.fallos == ["nivel1: TimeoutError"] and len(estado.cola_n1) == 1


def test_un_delta_resuelto_por_reglas_sale_de_la_cola():
    estado = fr.Estado()
    fr.pasada(estado, [Fuente("correo", [s(texto=AMBIGUO)])], MARTES)
    assert len(estado.cola_n1) == 1
    fr.pasada(estado, [Fuente("correo", [s(texto="¿Entonces me lo mandas?", momento=MARTES + timedelta(hours=1))])],
              MARTES + timedelta(hours=2))
    assert estado.cola_n1 == [] and estado.frentes["correo:google:h1"].confianza == "alta"


def test_extractor_llm_parsea_json_y_tolera_basura():
    def resumir(sistema, usuario):
        assert "Nunca escribas fechas" in sistema and "[correo:google:h1]" in usuario
        return 'Aquí va:\n[{"frente": "correo:google:h1", "dueno": "otro", "espera": "que pague", "quien": "Ana"}]'
    delta = fr.Delta("correo:google:h1", "correo", "otro", "Ana", "Factura", "texto", MARTES, REF)
    (c,) = fr.ExtractorLLM(resumir).clasificar([delta], 40)
    assert c.dueno == "otro" and c.espera == "que pague"
    assert fr.parsear_n1("no es json") == [] and fr.parsear_n1('[{"x": 1}]') == []


# --- coste de un día ---------------------------------------------------------


def test_contrato_de_coste_low_un_dia_tipico():
    """96 pasadas (cada 15 min) con 60 señales nuevas al día, ~20 % ambiguas:
    como mucho una llamada por pasada con novedades ambiguas y el total del día
    por debajo de 15 000 tokens."""
    estado = fr.Estado()
    extractor = ExtractorFalso()
    senales: list[Senal] = []
    total_llamadas = total_tokens = 0
    for paso in range(96):
        ahora = MARTES + timedelta(minutes=15 * paso)
        if paso % 8 == 0:   # 12 tandas de 5 mensajes
            for k in range(5):
                texto = AMBIGUO if k == 0 else "¿Lo tienes?"
                senales.append(s(frente=f"correo:g:{paso}-{k}", id=f"{paso}-{k}", momento=ahora, texto=texto))
        informe = fr.pasada(estado, [Fuente("correo", senales)], ahora, extractor=extractor)
        assert informe.llamadas_n1 <= 1 and informe.n1_tokens <= fr.PRESUPUESTO_N1
        total_llamadas += informe.llamadas_n1
        total_tokens += informe.n1_tokens
    assert total_llamadas == 12 and total_tokens < 15_000
    assert estado.tokens_n1 == total_tokens


def test_el_tope_diario_corta_el_nivel_1_hasta_el_dia_siguiente():
    extractor = ExtractorFalso()
    estado = fr.Estado()
    senales = []
    for i in range(6):
        ahora = MARTES + timedelta(hours=i)
        senales.append(s(frente=f"correo:g:{i}", id=str(i), momento=ahora, texto=AMBIGUO))
        fr.pasada(estado, [Fuente("correo", senales)], ahora, extractor=extractor, presupuesto_dia=1000)
    assert estado.gastado_hoy(MARTES) <= 1000 and extractor.llamadas < 6
    assert estado.cola_n1    # lo que no cupo espera
    manana = madrid(2026, 12, 2, 9, 0)
    informe = fr.pasada(estado, [Fuente("correo", senales)], manana, extractor=extractor, presupuesto_dia=1000)
    assert informe.llamadas_n1 == 1 and estado.gastado_hoy(manana) == informe.n1_tokens


# --- render compacto ----------------------------------------------------------


def test_render_agrupa_como_instinct_y_cabe_en_el_presupuesto():
    texto = fr.renderizar(_estado_completo(MARTES), MARTES)
    assert texto.index("Pendiente de la persona, con fecha:") < texto.index("Pendiente de la persona, sin fecha:") \
        < texto.index("En manos de otros:") < texto.index("Lo sigo yo:")
    assert "Marató: vence el jueves 3/12 a las 12:00." in texto
    assert "Tú, " not in texto
    assert fr.estimar_tokens(texto) <= fr.TOKENS_SNAPSHOT


def test_render_recorta_con_mas_si_hay_muchos():
    estado = fr.Estado()
    senales = [s(frente=f"correo:g:{i}", id=str(i), titulo=f"Asunto bastante largo número {i} de la lista",
                 texto="¿Me lo confirmas?") for i in range(80)]
    fr.pasada(estado, [Fuente("correo", senales)], MARTES)
    texto = fr.renderizar(estado, MARTES)
    assert fr.estimar_tokens(texto) <= fr.TOKENS_SNAPSHOT and "más" in texto


def test_lo_tuyo_pasado_de_fecha_dice_vencio():
    estado = fr.Estado()
    fr.pasada(estado, [Fuente("correo", [s(texto="¿Lo firmas antes del miércoles 10:00?")])], MARTES)
    assert "venció el miércoles 2/12 a las 10:00" in fr.renderizar(estado, madrid(2026, 12, 3, 9, 0))


def test_render_vacio():
    assert "Nada abierto" in fr.renderizar(fr.Estado(), MARTES)


def test_snapshot_json_es_serializable_y_lleva_fuente_y_plazo_confirmado():
    estado = _estado_completo(MARTES)
    snap = json.loads(json.dumps(fr.snapshot(estado, MARTES)))
    (marato,) = snap["tu_con_fecha"]
    assert marato["plazo"]["plazo_confirmado"] is True and marato["plazo"]["fuente"]["id"]
    assert set(snap) >= set(fr.CUBOS) | {"limpieza", "generado", "cursores"}


def test_regresion_fable_duraciones_y_hora_ambigua_no_inventan_plazo():
    assert fr.extraer_plazo("hoy tengo 2 horas de laboratorio", MARTES, REF) is None
    assert fr.extraer_plazo("lo terminé en 3 días", MARTES, REF) is None
    p = fr.extraer_plazo("antes del viernes a las 5", MARTES, REF)
    assert p is not None and p.solo_fecha and p.vence == madrid(2026, 12, 4, 23, 59)
    p_tarde = fr.extraer_plazo("antes del viernes a las 5 de la tarde", MARTES, REF)
    assert p_tarde is not None and not p_tarde.solo_fecha and p_tarde.vence == madrid(2026, 12, 4, 17, 0)


def test_regresion_fable_kora_no_arranca_con_diferimiento():
    compromiso = s(frente="correo:upc:kora", momento=madrid(2026, 11, 30, 12, 0), quien="Carreras",
                   titulo="KORA",
                   texto="Plan: tú avisas cuando la carga esté completa, y desde ese aviso tienen 24h.")
    estado, _ = pasar([compromiso], ahora=madrid(2026, 11, 30, 20, 0))
    diferir = s(frente="correo:upc:kora", momento=madrid(2026, 12, 1, 10, 0), autor="dueno",
                quien="Ángel", titulo="KORA", texto="Vale, os aviso cuando acabe.")
    fr.pasada(estado, [Fuente("correo", [compromiso, diferir])], madrid(2026, 12, 1, 12, 0))
    f = estado.frentes["correo:upc:kora"]
    assert f.cubo() == "tu_sin_fecha" and f.plazo.pendiente_de_aviso and f.vence() is None


def test_regresion_fable_secretos_y_2fa_nunca_entran_en_estado_ni_cola():
    codigo = s(fuente="whatsapp", frente="whatsapp:banco", id="w1",
               texto="Tu código de verificación es 482913 para iniciar sesión ahora mismo en la banca.")
    promesa = s(fuente="correo", frente="correo:google:h9", id="m9",
                texto="Te paso el acceso temporal, password: MiClaveSecreta99 para entrar hoy.")
    estado, _ = pasar([codigo, promesa], ahora=MARTES)
    assert "whatsapp:banco" not in estado.frentes
    assert "correo:google:h9" not in estado.frentes
    assert estado.cola_n1 == []

