"""Lo que dicen los productores, traducido a eventos (plan-secre-bark, punto 8)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from lasecre import productores
from lasecre.avisos import Tema
from lasecre.tarjetas import Boton

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "github-actions-fallos.json"


def test_el_correo_personal_va_a_correo_y_es_sensible():
    [e] = productores.eventos_de_respuesta(
        "YA: contesta a ana: propone vernos el jueves, ¿te va bien? [hilo:18c2f0a9]")
    assert (e.grupo, e.urgencia, e.sensible) == ("correo", "normal", True)
    assert e.clave == "gmail:18c2f0a9"
    assert e.url_externa == "https://mail.google.com/mail/u/0/#inbox/18c2f0a9"
    assert "[hilo:" not in e.titulo


def test_lo_personal_con_plazo_cercano_es_urgente():
    [e] = productores.eventos_de_respuesta("YA: ana necesita la memoria hoy antes de las 18:00")
    assert e.urgencia == "alta"


@pytest.mark.parametrize("linea, grupo, urgencia", [
    ("YA TÉCNICO: migra heygen a la api v3 antes del 31", "ci", "normal"),
    ("YA CUENTA: inicio de sesión en telnyx desde chrome en linux", "cuentas", "normal"),
    ("YA CUENTA ALERTA: inicio de sesión en eightfold desde un iphone que no es tuyo",
     "cuentas", "alta"),
    ("YA CUENTA: linear ha dado permisos a una app nueva", "cuentas", "normal"),
    ("TÉCNICO: stripe cambia su api en enero", "ci", "baja"),
    ("PLAZO: paga la matrícula antes de mañana a las 14:00", "agenda", "alta"),
    ("RESUMEN: un boletín de la uni", "correo", "baja"),
    ("FALLO: no puedo leer el gmail", "ci", "normal"),
])
def test_cada_marca_tiene_su_grupo(linea, grupo, urgencia):
    [e] = productores.eventos_de_respuesta(linea, origen="correo-importante")
    assert (e.grupo, e.urgencia) == (grupo, urgencia)


def test_lo_de_cuentas_es_sensible_y_lleva_el_hilo():
    """plan-avisos-app, fase 0: los correos de seguridad de cuentas salen de «ci»."""
    [normal, alerta] = productores.eventos_de_respuesta(
        "YA CUENTA: nuevo inicio de sesión en telnyx desde chrome en linux [hilo:aa11]\n"
        "YA CUENTA ALERTA: inicio de sesión en eightfold desde méxico [hilo:bb22]")
    assert (normal.grupo, normal.urgencia, normal.sensible) == ("cuentas", "normal", True)
    assert normal.clave == "gmail:aa11" and normal.url_externa.endswith("#inbox/aa11")
    assert (alerta.grupo, alerta.urgencia) == ("cuentas", "alta")
    assert "ALERTA" not in alerta.titulo and "[hilo:" not in alerta.titulo


# --- contexto accionable (plan-avisos-app, fase 0) -----------------------------------

HILOS = {"18c2f0a9": {"de": "Ana <ana@upc.edu>", "asunto": "Entrevista", "mensaje": "m-1",
                      "fecha": "2026-11-29T09:00:00Z", "visto": "2026-11-29T09:01:00+00:00"}}


def test_el_correo_lleva_hilo_mensaje_remitente_y_asunto_del_indice():
    [e] = productores.eventos_de_respuesta("YA: contesta a ana [hilo:18c2f0a9]", hilos=HILOS)
    assert e.contexto == {"gmail_hilo": "18c2f0a9", "gmail_mensaje": "m-1",
                          "de": "Ana <ana@upc.edu>", "asunto": "Entrevista"}



def test_el_correo_de_la_upc_lleva_su_cuenta_su_direccion_y_su_message_id():
    hilos = {"h-upc": {"de": "Secretaria <secretaria@upc.edu>", "asunto": "Matrícula",
                       "mensaje": "m-9", "cuenta": "upc", "cuenta_email": "alumna@upc.edu",
                       "rfc822_message_id": "abc.123@mail.upc.edu"}}
    [e] = productores.eventos_de_respuesta("YA: la matrícula [hilo:h-upc]", hilos=hilos)
    assert e.contexto == {"gmail_hilo": "h-upc", "gmail_mensaje": "m-9",
                          "de": "Secretaria <secretaria@upc.edu>", "asunto": "Matrícula",
                          "cuenta": "upc", "cuenta_email": "alumna@upc.edu",
                          "rfc822_message_id": "abc.123@mail.upc.edu"}
    assert e.url_externa == "https://mail.google.com/mail/u/alumna@upc.edu/#inbox/h-upc"


def test_una_cuenta_que_no_es_de_composio_no_pasa_al_contexto():
    [e] = productores.eventos_de_respuesta("YA: x [hilo:h1]", hilos={"h1": {"cuenta": "otra"}})
    assert e.contexto == {"gmail_hilo": "h1"}
    assert e.url_externa == "https://mail.google.com/mail/u/0/#inbox/h1"


def test_actions_lleva_la_cuenta_del_correo():
    e = productores.evento_de_actions("[org-demo/proyecto-demo] Run failed: CI - main",
                                      "GitHub <notifications@github.com>", "",
                                      hilo="h", mensaje="m",
                                      correo={"cuenta": "upc", "rfc822_message_id": "x@y",
                                              "cuenta_email": ""})
    assert (e.contexto["cuenta"], e.contexto["rfc822_message_id"]) == ("upc", "x@y")
    assert "cuenta_email" not in e.contexto

@pytest.mark.parametrize("linea", ["YA CUENTA: login en telnyx [hilo:zz9]",
                                   "YA TÉCNICO: migra heygen [hilo:zz9]",
                                   "PLAZO: paga hoy a las 14:00 [hilo:zz9]",
                                   "YA: contesta a ana [hilo:zz9]"])
def test_sin_indice_cada_grupo_guarda_al_menos_el_hilo(linea):
    [e] = productores.eventos_de_respuesta(linea, hilos={})
    assert e.contexto == {"gmail_hilo": "zz9"}


def test_sin_hilo_no_hay_contexto():
    [e] = productores.eventos_de_respuesta("YA: contesta a ana", hilos=HILOS)
    assert e.contexto == {}


def test_leer_hilos_aguanta_un_fichero_que_falta_o_esta_roto(tmp_path):
    assert productores.leer_hilos(tmp_path) == {}
    (tmp_path / productores.FICHERO_HILOS).write_text("no es json")
    assert productores.leer_hilos(tmp_path) == {}
    (tmp_path / productores.FICHERO_HILOS).write_text(json.dumps({"hilos": HILOS}))
    assert productores.leer_hilos(tmp_path) == HILOS


def test_actions_guarda_el_run_y_el_hilo_del_correo():
    vista = ("CI: Some jobs were not successful. View workflow run #4127 "
             "https://github.com/org-demo/proyecto-demo/actions/runs/987654321")
    e = productores.evento_de_actions("[org-demo/proyecto-demo] Run failed: CI - main (3f9a2c1)",
                                      "GitHub <notifications@github.com>", vista,
                                      hilo="hilo-1", mensaje="msg-1")
    assert e.contexto["run_numero"] == 4127 and e.contexto["run_id"] == "987654321"
    assert e.contexto["run_url"] == "https://github.com/org-demo/proyecto-demo/actions/runs/987654321"
    assert (e.contexto["gmail_hilo"], e.contexto["gmail_mensaje"]) == ("hilo-1", "msg-1")
    sin_run = productores.evento_de_actions("[org-demo/proyecto-demo] Run failed: CI - main",
                                            "GitHub <notifications@github.com>", "CI falló")
    assert not {"run_numero", "run_id", "run_url", "gmail_hilo"} & set(sin_run.contexto)


def test_silencio_no_da_eventos():
    assert productores.eventos_de_respuesta("[SILENT]") == []


def test_secre_aviso_antiguo_se_traduce_por_tema():
    e = productores.evento_de_aviso(Tema.TRABAJO, "💼 Jobs 2026-W44\n3 ofertas nuevas")
    assert (e.grupo, e.urgencia, e.origen) == ("equnovo", "normal", "trabajo")
    assert e.titulo == "Jobs 2026-W44" and e.resumen == "3 ofertas nuevas"
    assert productores.evento_de_aviso(Tema.TECNICO, "x", bark=True).urgencia == "alta"
    assert productores.evento_de_aviso(Tema.TECNICO, "x", suena=False).urgencia == "baja"
    assert productores.evento_de_aviso(Tema.TECNICO, "x").grupo == "ci"


def test_secre_aviso_con_las_opciones_nuevas():
    e = productores.evento_de_aviso(Tema.TECNICO, "falla CI en main", clave="ci:x:main",
                                    origen="kora", grupo="equnovo", urgencia="critica",
                                    url="https://github.com/ejemplo/x")
    assert (e.clave, e.origen, e.grupo, e.urgencia) == ("ci:x:main", "kora", "equnovo", "critica")
    assert e.url_externa == "https://github.com/ejemplo/x"


def test_el_boton_o_la_url_del_texto_son_la_fuente():
    e = productores.evento_de_aviso(Tema.TECNICO, "x", botones=[Boton("Abrir", "https://a.test/1")])
    assert e.url_externa == "https://a.test/1"
    e = productores.evento_de_aviso(Tema.TECNICO, "mira https://b.test/2.")
    assert e.url_externa == "https://b.test/2"


def test_los_cuatro_correos_de_actions_son_un_solo_asunto():
    datos = json.loads(FIXTURE.read_text(encoding="utf-8"))
    hechos = [productores.evento_de_actions(c["asunto"], c["de"], c["vista"]) for c in datos["correos"]]
    assert all(h is not None for h in hechos)
    assert {h.clave for h in hechos} == {"ci:org-demo/proyecto-demo:main:CI"}
    primero = hechos[0]
    assert primero.contexto["repo"] == "org-demo/proyecto-demo" and primero.contexto["rama"] == "main"
    assert primero.contexto["workflow"] == "CI"
    assert primero.url_externa == "https://github.com/org-demo/proyecto-demo/actions"
    assert "View workflow run" not in primero.resumen


def test_un_correo_que_no_es_de_actions_no_es_ci():
    assert productores.evento_de_actions("[org/x] Run failed: CI - main", "Ana <ana@x.test>") is None
    assert productores.evento_de_actions("Tu factura", "GitHub <noreply@github.com>") is None


LARGO = ("Stripe va a cambiar la versión de su API el 15 de enero y la integración de "
         "tienda usa la antigua. Hay que probar los pagos en modo test y subir la "
         "versión en el panel antes de esa fecha, o los cobros del pack fallarán.")


@pytest.mark.parametrize("marca", ["TÉCNICO", "YA TÉCNICO", "YA", "YA CUENTA", "PLAZO"])
def test_un_aviso_largo_no_pierde_el_final_ni_lo_repite(marca):
    """Revisión de lenguaje (2026-12-07): de más de 120 caracteres, el técnico se
    cortaba con «…» sin resumen, y los demás repetían el título en el resumen."""
    [e] = productores.eventos_de_respuesta(f"{marca}: {LARGO}", origen="correo-importante")
    assert len(e.titulo) <= 120
    assert e.titulo == "Stripe va a cambiar la versión de su API el 15 de enero y la integración de tienda usa la antigua."
    assert e.resumen.startswith("Hay que probar los pagos") and e.resumen.endswith("fallarán.")


def test_un_aviso_largo_sin_frase_corta_se_corta_por_palabra_y_va_entero_al_resumen():
    texto = "a " * 30 + "palabra-muy-larga " * 10
    [e] = productores.eventos_de_respuesta(f"TÉCNICO: {texto}", origen="correo-importante")
    assert e.titulo.endswith("…") and len(e.titulo) <= 120 and not e.titulo[:-1].endswith("palabra-muy-larg")
    assert e.resumen == " ".join(texto.split())


# --- clasificador por evento inmediato (plazos relativos, dinero, repaso) -------------

from datetime import datetime, timedelta, timezone  # noqa: E402

# Viernes 4 de diciembre de 2026, 17:15 en Madrid (16:15 UTC): llega lo de Bits.
LLEGA_BITS = datetime(2026, 12, 4, 16, 15, tzinfo=timezone.utc)
HILOS_BITS = {"bits-1": {"de": "BitsxLaMarató <hola@bitsxlamarato.cat>",
                         "asunto": "Confirma la teva participació", "mensaje": "m-bits",
                         "fecha": "2026-12-04T16:15:00Z", "cuenta": "upc",
                         "cuenta_email": "marta@uni.example"}}
LINEA_BITS = ("YA: tienes 24 h para confirmar tu participación en bitsxlamarató (11-13 dic): "
              "si no, pierdes la plaza [hilo:bits-1]")


def test_veinticuatro_horas_para_confirmar_es_urgente_y_lleva_su_plazo():
    """Caso real: «24 h para confirmar» de BitsxLaMarató salió en `normal`."""
    [e] = productores.eventos_de_respuesta(LINEA_BITS, hilos=HILOS_BITS,
                                           ahora=LLEGA_BITS + timedelta(minutes=3))
    assert (e.grupo, e.urgencia) == ("correo", "alta")
    plazo = e.contexto["plazo"]
    # Anclado a la fecha real del correo (índice del vigía), no a la pasada del cron.
    assert plazo["vence"] == "2026-12-05T16:15:00+00:00"
    assert plazo["plazo_confirmado"] is True
    assert plazo["fuente"]["ancla"] == "correo" and plazo["fuente"]["id"] == "gmail:bits-1"
    assert "24 h" in plazo["texto"]


@pytest.mark.parametrize("texto", [
    "YA: te quedan 48 horas para aceptar la oferta de la residencia",
    "YA: dispones de 36 h para pagar la reserva del piso",
    "YA: en menos de 24 horas cierra la inscripción del hackathon",
    "YA: la secretaría pide el justificante antes del 6 de diciembre",
])
def test_un_plazo_relativo_o_una_fecha_de_menos_de_48_h_es_urgente(texto):
    ahora = datetime(2026, 12, 5, 9, 0, tzinfo=timezone.utc)
    [e] = productores.eventos_de_respuesta(texto, ahora=ahora)
    assert e.urgencia == "alta"
    assert e.contexto["plazo"]["plazo_confirmado"] is True


def test_un_plazo_lejano_no_sube_la_urgencia_pero_queda_apuntado():
    ahora = datetime(2026, 12, 5, 9, 0, tzinfo=timezone.utc)
    [e] = productores.eventos_de_respuesta(
        "YA: la universidad pide el certificado antes del 20 de diciembre", ahora=ahora)
    assert e.urgencia == "normal"
    assert e.contexto["plazo"]["vence"].startswith("2026-12-20")


def test_sin_ancla_temporal_no_se_inventa_plazo():
    """«pronto» no es un plazo: ni sube la urgencia ni deja fecha."""
    [e] = productores.eventos_de_respuesta("YA: ana dice que te escribirá pronto",
                                           ahora=datetime(2026, 12, 5, 9, tzinfo=timezone.utc))
    assert e.urgencia == "normal"
    assert "plazo" not in e.contexto


def test_lo_de_hoy_sigue_siendo_urgente_aunque_no_haya_plazo_calculable():
    [e] = productores.eventos_de_respuesta("YA: ana necesita la memoria hoy",
                                           ahora=datetime(2026, 12, 5, 9, tzinfo=timezone.utc))
    assert e.urgencia == "alta"


@pytest.mark.parametrize("linea", [
    "YA TÉCNICO: hugging face: caducan tus 150 $ de créditos de inference el 31 de diciembre",
    "YA TÉCNICO: el gimnasio sube la cuota a 49,90 € desde enero",
    "YA TÉCNICO: tu suscripción de chatgpt plus se renueva mañana por 23 €",
])
def test_dinero_y_suscripciones_personales_nunca_van_a_ci(linea):
    """Caso real: los 150 $ de créditos de Hugging Face no son un aviso de CI."""
    [e] = productores.eventos_de_respuesta(linea, ahora=datetime(2026, 12, 5, 9, tzinfo=timezone.utc))
    assert e.grupo == "correo" and e.sensible is True
    assert productores.requiere_repaso_inmediato(e, datetime(2026, 12, 5, 9, tzinfo=timezone.utc))


@pytest.mark.parametrize("linea", ["YA TÉCNICO: migra heygen a la api v3 antes del 31",
                                   "YA TÉCNICO: github avisa de un token que caduca"])
def test_lo_tecnico_sin_dinero_sigue_en_ci(linea):
    [e] = productores.eventos_de_respuesta(linea)
    assert e.grupo == "ci"


# --- requiere_repaso_inmediato ---------------------------------------------------------


def test_bits_dispara_el_repaso_en_el_acto():
    ahora = LLEGA_BITS + timedelta(minutes=3)
    [e] = productores.eventos_de_respuesta(LINEA_BITS, hilos=HILOS_BITS, ahora=ahora)
    assert productores.requiere_repaso_inmediato(e, ahora)
    assert {"plazo_48h", "plaza"} <= set(productores.motivos_repaso(e, ahora))


def test_un_hackathon_o_un_viaje_con_fecha_es_conflicto_potencial():
    ahora = datetime(2026, 12, 4, 17, 0, tzinfo=timezone.utc)
    [e] = productores.eventos_de_respuesta(
        "YA: aina hack confirma tu equipo porks in paris para el 11 y 12 de diciembre", ahora=ahora)
    assert "conflicto" in productores.motivos_repaso(e, ahora)


def test_lo_corriente_no_dispara_repaso():
    ahora = datetime(2026, 12, 5, 9, tzinfo=timezone.utc)
    [e] = productores.eventos_de_respuesta("YA: contesta a ana: ¿quedamos para el café?", ahora=ahora)
    assert not productores.requiere_repaso_inmediato(e, ahora)
    [ci] = productores.eventos_de_respuesta("YA TÉCNICO: migra heygen a la api v3", ahora=ahora)
    assert not productores.requiere_repaso_inmediato(ci, ahora)


def test_un_plazo_ya_vencido_no_dispara_repaso_por_plazo():
    ahora = datetime(2026, 12, 7, 9, tzinfo=timezone.utc)
    [e] = productores.eventos_de_respuesta(LINEA_BITS, hilos=HILOS_BITS, ahora=ahora)
    assert "plazo_48h" not in productores.motivos_repaso(e, ahora)
