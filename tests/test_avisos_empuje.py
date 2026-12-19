"""Solo suena lo que cuesta esperar (La persona, grill del 2026-12-04, Q7).

«Si esperar te cuesta algo (pasta, seguridad, un plazo), escribo; si es
informativo, lo guardo» (Instinct, `docs/referencias/2026-12-03-instinct-hallazgos.md`).
Con el grupo en `auto` (lo de por defecto), un aviso `normal` solo suena si
`avisos.coste` encuentra dinero en riesgo, seguridad, un plazo inminente o un
servicio que se cae o se suspende. Lo
demás llega sin sonar (`passive`): sigue en el historial y en la app. El nivel
«Normal» de la app devuelve un grupo al comportamiento de antes.
"""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from lasecre import avisos
from lasecre.avisos import ACTIVO, PASIVO, URGENTE, Ajustes, coste, cuesta_esperar, nivel
from lasecre.eventos import Evento

DIA = datetime(2026, 12, 4, 9, 0, tzinfo=timezone.utc)      # 10:00 en Madrid
NOCHE = datetime(2026, 12, 4, 1, 0, tzinfo=timezone.utc)    # 02:00 en Madrid


def ev(grupo="correo", titulo="algo", urgencia="normal", **resto) -> Evento:
    datos = {"clave": f"{grupo}:x", "origen": "prueba", "grupo": grupo, "titulo": titulo,
             "urgencia": urgencia}
    datos.update(resto)
    return Evento.desde_dict(datos)


# --- qué cuesta esperar --------------------------------------------------------------


@pytest.mark.parametrize("titulo, motivo", [
    ("te han cobrado 49,99 € en la tarjeta que no reconoces", "dinero"),
    ("el pago de la matrícula ha sido rechazado", "dinero"),
    ("recibo devuelto del seguro: reintentan el cargo", "dinero"),
    ("multicloud: posible fuga de credenciales en el repo público", "seguridad"),
    ("alguien ha entrado en eightfold desde un iphone en méxico", "seguridad"),
    ("render suspende el backend de acme en 3 días", "servicio"),
    ("tu plaza del curso caduca mañana a las 17:00", "plazo"),
    ("el tren sale en 40 min", "plazo"),
    ("entrega de SBC hoy a las 23:59", "plazo"),
    ("la oferta de la beca vence en 2 días", "plazo"),
    ("la api de supabase está caída en producción", "servicio"),
])
def test_lo_que_tiene_precio(titulo, motivo):
    assert coste(ev(titulo=titulo)) == motivo
    assert cuesta_esperar(ev(titulo=titulo))


@pytest.mark.parametrize("titulo", [
    "todo bien con KORA: la pelota la tienen Ángel y David",
    "lo llevas fino esta semana",
    "tu factura de Vercel de noviembre ya está disponible",
    "nuevo inicio de sesión en telnyx desde chrome en linux",
    "ticket nuevo: no carga el panel de un usuario",
    "la entrega de SBC es el 20 de diciembre",
    "la beca cierra en 10 días",
    "llegó el SOC2 del vendor",
    "CI rojo en demo (main): falla «test»",
])
def test_lo_que_sigue_igual_de_cierto_manana(titulo):
    assert coste(ev(titulo=titulo)) == ""
    assert not cuesta_esperar(ev(titulo=titulo))


@pytest.mark.parametrize("titulo", [
    "deploy de acme terminado en 3 min",
    "Legalia acabado en 31 min: PR lista",
    "la migración tardó en 2 h",
])
def test_lo_que_ya_paso_en_n_minutos_no_es_un_plazo(titulo):
    assert coste(ev(titulo=titulo)) == ""


def test_el_resumen_tambien_cuenta():
    assert cuesta_esperar(ev(titulo="aviso de tu banco", resumen="cargo duplicado de 120 €"))


# --- el nivel en auto -------------------------------------------------------------------


@pytest.mark.parametrize("grupo", ["correo", "cuentas", "agenda", "equnovo", "ci", "caja"])
def test_un_normal_sin_precio_no_suena_en_ningun_grupo(grupo):
    assert nivel(ev(grupo, "todo en orden, nada que hacer"), DIA) == PASIVO


@pytest.mark.parametrize("grupo", ["correo", "agenda", "equnovo", "ci", "caja"])
def test_un_normal_con_precio_suena(grupo):
    assert nivel(ev(grupo, "te han cobrado 30 € que no reconoces"), DIA) == ACTIVO


def test_un_hilo_de_t3_que_termina_nunca_suena_por_si_solo():
    assert nivel(ev("t3", "Legalia terminado: PR lista para revisar hoy"), DIA) == PASIVO
    # Si de verdad corre prisa, el productor lo marca alto o crítico.
    assert nivel(ev("t3", "hilo atascado", urgencia="alta"), DIA) == ACTIVO
    assert nivel(ev("t3", "hilo roto", urgencia="critica"), DIA) == URGENTE


def test_lo_urgente_sigue_sonando_como_siempre():
    assert nivel(ev("correo", "contesta a sharon hoy a las 17:00", urgencia="alta"), DIA) == URGENTE
    assert nivel(ev("agenda", "entrega mañana", urgencia="alta"), DIA) == URGENTE
    assert nivel(ev("cuentas", "login raro", urgencia="alta"), DIA) == URGENTE
    assert nivel(ev("ci", "producción caída", urgencia="critica"), DIA) == URGENTE
    assert nivel(ev("ci", "deploy fallido", urgencia="alta"), DIA) == ACTIVO


def test_un_codigo_que_pidio_dueno_suena():
    assert nivel(ev("correo", "tu código de github", copiar="123456"), DIA) == ACTIVO


def test_un_recordatorio_de_tarjeta_sigue_atravesando():
    assert nivel(ev("t3", "te espera una pregunta", contexto={"recordatorio": True}), DIA) == URGENTE


def test_un_login_que_nadie_esperaba_suena_aunque_sea_normal():
    assert nivel(ev("correo", "nuevo inicio de sesión"), DIA, login_raro=True) == URGENTE


def test_lo_baja_nunca_suena_aunque_tenga_precio():
    assert nivel(ev("correo", "te han cobrado 30 € que no reconoces", urgencia="baja"), DIA) == PASIVO


def test_de_noche_lo_normal_con_precio_espera_a_la_manana():
    assert nivel(ev("correo", "te han cobrado 30 € que no reconoces"), NOCHE) == PASIVO


# --- lo configurable ------------------------------------------------------------------


def test_el_nivel_normal_de_la_app_devuelve_el_grupo_a_lo_de_antes():
    ajustes = Ajustes(niveles=(("t3", "normal"), ("equnovo", "normal")))
    assert nivel(ev("t3", "Legalia terminado"), DIA, ajustes=ajustes) == ACTIVO
    assert nivel(ev("equnovo", "ticket nuevo"), DIA, ajustes=ajustes) == ACTIVO
    # Otro grupo sigue en auto.
    assert nivel(ev("ci", "CI rojo en demo"), DIA, ajustes=ajustes) == PASIVO


def test_una_regla_dictada_hablando_sube_lo_que_auto_calla():
    assert nivel(ev("ci", "CI rojo en demo"), DIA, regla="subir") == URGENTE


def test_la_app_explica_que_auto_solo_suena_si_cuesta_esperar():
    assert all("cuesta" in texto for texto in avisos.AUTO.values())
    assert "cuesta" in avisos.NOMBRES_NIVEL["auto"][1]


def test_regresion_fable_ci_y_cron_roto_marcan_alta_y_suenan_en_auto():
    from lasecre import productores

    ev_ci = productores.evento_de_actions(
        remitente="notifications@github.com",
        asunto="[org/demo] Run failed: test - main (1234567)",
        vista="Fallo en pytest",
    )
    assert ev_ci is not None and ev_ci.urgencia == "alta"
    assert nivel(ev_ci, DIA) == ACTIVO
    ev_cron = ev("ci", "Ha fallado el cron correo", urgencia="alta")
    assert nivel(ev_cron, DIA) == ACTIVO

