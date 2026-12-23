"""Lo que va al final de cada mensaje de la persona: el canal y, si toca, las conexiones.

La persona (2026-12-11), desde Naru: «Sigue pensando que vive en el Telegram». Los
mensajes de la app entran en la sesión DM de Telegram (`source = telegram`) y
Hermes pone «You are on … Telegram» en el system: sin una señal por turno, la
secre no puede saber por dónde le hablan. La señal va en el turno (contexto de
`pre_llm_call`), nunca en el system, para no romper la caché del prefijo.
"""
from __future__ import annotations

from datetime import datetime, timezone

from lasecre import contexto_turno as ct

AHORA = datetime(2026, 12, 11, 9, 0, tzinfo=timezone.utc)


def _inventario(**cambios):
    bien = {"ultimo_ok": "2026-12-10T21:45:40+00:00", "clase_error": None}
    filas = {
        "gmail_google": dict(bien, nombre="gmail_google"),
        "gmail_upc": dict(bien, nombre="gmail_upc"),
        "calendar": dict(bien, nombre="calendar"),
        "todoist": dict(bien, nombre="todoist"),
        "whatsapp": {"nombre": "whatsapp", "ultimo_ok": None, "clase_error": None},
        "raco_api": dict(bien, nombre="raco_api"),
        "raco_web": {"nombre": "raco_web", "ultimo_ok": None, "clase_error": None},
        "t3_mcp": dict(bien, nombre="t3_mcp"),
        "telegram": dict(bien, nombre="telegram"),
        "cliproxy": dict(bien, nombre="cliproxy"),
    }
    for nombre, valores in cambios.items():
        filas[nombre] = {**filas[nombre], **valores}
    return filas


CALENDAR_ROTO = {"clase_error": "nuestro", "desde": "2026-12-05T18:04:30+00:00", "abierto": True}


# --- el canal -----------------------------------------------------------------------


def test_la_linea_del_canal_nombra_la_app_o_telegram():
    assert ct.linea_canal("app") == "[Canal: la app]"
    assert ct.linea_canal("telegram") == "[Canal: Telegram]"
    assert ct.linea_canal("") == "" and ct.linea_canal("cron") == ""


def test_cada_turno_lleva_su_canal_al_final():
    contexto = ct.ContextoDelTurno()
    texto = contexto.contexto("app", "¿qué tengo hoy?", _inventario(), AHORA)
    assert texto == "[Canal: la app]"
    assert contexto.contexto("telegram", "¿y mañana?", _inventario(), AHORA) == "[Canal: Telegram]"


def test_fuera_del_chat_de_dueno_no_hay_nada():
    contexto = ct.ContextoDelTurno()
    assert contexto.contexto("", "hola", _inventario(), AHORA) is None


# --- las conexiones: solo cuando cambian o cuando se pregunta ---------------------------


def test_si_pregunta_a_que_tiene_acceso_lleva_las_conexiones_y_el_canal_al_final():
    contexto = ct.ContextoDelTurno()
    texto = contexto.contexto("app", "¿A qué tienes acceso?", _inventario(calendar=CALENDAR_ROTO),
                              AHORA)
    bloque, canal = texto.split("\n\n")
    assert canal == "[Canal: la app]"
    assert bloque.startswith("[Conexiones ahora.") and bloque.endswith("]")
    assert "Gmail (Google y UPC)" in bloque and "Todoist" in bloque and "WhatsApp" in bloque
    # Lo roto, con lo que le pasa en palabras y desde cuándo.
    assert "Con fallos: Google Calendar (tu cuenta está bien" in bloque
    assert "desde el sábado 5 de diciembre" in bloque
    # Lo que nunca se ha usado no se da por bueno.
    assert "Sin usar aún: WhatsApp" in bloque
    # Lo interno (proxy de modelos, avisos push) no es una conexión de la persona.
    assert "Proxy" not in bloque and "push" not in bloque
    # El Racó sale una vez aunque tenga dos filas (API y web).
    assert bloque.count("El Racó") == 1
    assert "Añadir conexión" in bloque


def test_sin_cambios_ni_pregunta_no_repite_el_bloque():
    contexto = ct.ContextoDelTurno()
    roto = _inventario(calendar=CALENDAR_ROTO)
    # Primer turno tras arrancar con algo roto: se dice una vez.
    assert "[Conexiones ahora." in contexto.contexto("app", "hola", roto, AHORA)
    assert contexto.contexto("app", "¿qué tengo hoy?", roto, AHORA) == "[Canal: la app]"
    # Se arregla: se dice que ya va bien, una vez.
    arreglado = contexto.contexto("app", "vale", _inventario(), AHORA)
    assert "[Conexiones ahora." in arreglado and "Con fallos" not in arreglado
    assert contexto.contexto("app", "gracias", _inventario(), AHORA) == "[Canal: la app]"


def test_al_arrancar_con_todo_bien_no_se_dice_nada():
    contexto = ct.ContextoDelTurno()
    assert contexto.contexto("telegram", "hola", _inventario(), AHORA) == "[Canal: Telegram]"


def test_un_inventario_vacio_no_rompe_y_no_inventa_conexiones():
    contexto = ct.ContextoDelTurno()
    texto = contexto.contexto("app", "¿qué conexiones tienes?", {}, AHORA)
    assert "sin datos" in texto.split("\n\n")[0]
    assert texto.endswith("[Canal: la app]")


def test_que_cuenta_como_preguntar_por_los_accesos():
    for si in ("¿a qué tienes acceso?", "¿Qué tienes conectado?", "qué conexiones tienes",
               "¿qué puedes hacer?", "¿puedes conectar Notion?", "¿tienes acceso a mi Drive?"):
        assert ct.pregunta_por_accesos(si), si
    for no in ("¿qué tengo hoy?", "apúntame la entrega", "¿quién eres?", ""):
        assert not ct.pregunta_por_accesos(no), no
