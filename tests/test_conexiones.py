"""lasecre/conexiones.py: inventario vivo de conexiones (C1 y C2)."""
from __future__ import annotations

import json
import os
import stat
import threading
from datetime import datetime, timedelta, timezone

import pytest
from tests import privado

from lasecre import conexiones as cx

T0 = datetime(2026, 12, 5, 7, 30, tzinfo=timezone.utc)

# Errores reales: journal de `secretaria-upc-frentes`, `errors.log` del perfil,
# journal de usuario y los mensajes de los clientes del repo.
CALENDAR_410 = (
    'ComposioError: GOOGLECALENDAR_EVENTS_LIST falló: { "error": { "errors": [ { "domain": '
    '"calendar", "reason": "updatedMinTooLongAgo", "message": "The requested minimum modification '
    'time lies too far in the past.", "locationType": "parameter", "location": "updatedMin" } ], '
    '"code": 410, "message": "The requested minimum modification time lies too far in the past." } }')
STRIPE_401 = (
    "Authorization failed, status=401, body={\"error\":{\"message\":\"Expired API Key provided: "
    "sk_test_*********************A7s5\",\"type\":\"api_error\",\"code\":\"api_key_expired\"}}")
CODEX_429 = ("Error code: 429 - {'error': {'type': 'usage_limit_reached', "
             "'message': 'The usage limit has been reached'}}")


@pytest.mark.parametrize("texto, clase", [
    (CALENDAR_410, "nuestro"),
    ("calendar: ComposioError: GOOGLECALENDAR_EVENTS_LIST falló: { \"error\": { \"errors\": "
     "[ { \"domain\": \"calendar\", \"reason\": \"updatedMinTooLongAgo\", \"message\": \"The req",
     "nuestro"),
    ("MCP call failed: McpError: TypeError: Object of type date is not JSON serializable", "nuestro"),
    ("Traceback (most recent call last):\n  File \"x.py\", line 3\nKeyError: 'items'", "nuestro"),
    ("RuntimeError: Calendar devolvió una lista ilegible", "nuestro"),
    ("json.decoder.JSONDecodeError: Expecting value: line 1 column 1 (char 0)", "nuestro"),
    ("HttpError 400 Bad Request: Invalid value for parameter timeMin", "nuestro"),
    ("syncToken invalid: fullSyncRequired", "nuestro"),
    (STRIPE_401, "auth_caducada"),
    ("reautorizar: el refresh token ya no vale: autoriza otra vez la app y siémbralo", "auth_caducada"),
    ("sesion_caducada: la API del Racó responde 401 con un token recién renovado", "auth_caducada"),
    ("T3 rechazó la credencial MCP de la secre (401: caducada o revocada); renuévala", "auth_caducada"),
    ("reautorizar: invalidtoken: Invalid token - token expired", "auth_caducada"),
    ('{"error": "invalid_grant", "error_description": "Token has been expired or revoked."}',
     "auth_caducada"),
    ("Session expired, login required", "auth_caducada"),
    ("No connected account found for toolkit gmail", "auth_caducada"),
    ("HttpError 403: Request had insufficient authentication scopes.", "falta_permiso"),
    ("PERMISSION_DENIED: The caller does not have permission", "falta_permiso"),
    ("403 Forbidden", "falta_permiso"),
    (CODEX_429, "limite"),
    ("RuntimeError: HTTP 429: The usage limit has been reached", "limite"),
    ("error_type=RateLimitError provider=openai-codex", "limite"),
    ("Quota exceeded for quota metric 'Queries'", "limite"),
    ("api.telegram.org connection failed ([Errno -3] Temporary failure in name resolution)", "red"),
    ("telegram.error.TimedOut: Timed out", "red"),
    ("ssh: connect to host remarkable-marta port 22: Connection timed out", "red"),
    ("T3 Code no responde en http://127.0.0.1:3773 (<urlopen error [Errno 111] Connection refused>)",
     "red"),
    ("GMAIL_FETCH_EMAILS no respondió en 60 s", "red"),
    ("Error reading from websocket: failed to get reader: failed to read frame header: EOF", "red"),
    ("502 Bad Gateway", "red"),
    ("HTTP Error 503: Service Unavailable", "red"),
    ("red_no_disponible", "red"),
    ("algo raro pasó", "desconocido"),
    ("", "desconocido"),
])
def test_clasificar_errores_reales(texto, clase):
    assert cx.clasificar(texto) == clase


@pytest.mark.parametrize("sucio, prohibido", [
    ("Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.abc.def falló", "eyJhbGci"),
    ("Expired API Key provided: sk_live_51HxYzAbCdEfGhIjKlMn", "sk_live_51"),  # gitleaks:allow (falso)
    ("Cookie: sessionid=abcdef0123456789; csrftoken=zzz", "abcdef0123456789"),
    ("https://x/cb?code=4/0AeanS0ab12cd34&state=1", "4/0AeanS0ab12cd34"),
    ('{"access_token": "ya29.a0AfH6SMBx12345", "x": 1}', "ya29.a0AfH6"),  # gitleaks:allow (falso)
    ("wstoken=0123456789abcdef0123456789abcdef", "0123456789abcdef0123456789abcdef"),  # gitleaks:allow (falso)
    ("fallo para marta@example.com", "marta@example.com"),
    ("tu código es 482913", "482913"),
    ("api_key=AIzaSyD-1234567890abcdefghijkl", "AIzaSyD"),  # gitleaks:allow (falso)
])
def test_el_error_guardado_nunca_lleva_secretos(sucio, prohibido):
    limpio = cx.limpiar(sucio)
    assert prohibido not in limpio
    assert len(limpio) <= cx.MAX_ERROR


def test_limpiar_deja_lo_util():
    assert "updatedMinTooLongAgo" in cx.limpiar(CALENDAR_410)
    assert "401" in cx.limpiar(STRIPE_401)


@pytest.fixture
def ruta(tmp_path, monkeypatch):
    destino = tmp_path / "estado" / "conexiones.json"
    monkeypatch.setenv("SECRE_CONEXIONES", str(destino))
    return destino


def test_ruta_por_defecto_y_por_entorno(monkeypatch, tmp_path):
    monkeypatch.delenv("SECRE_CONEXIONES", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("SECRETARIA_RAIZ_ESTADO", raising=False)
    monkeypatch.delenv("SECRE_PERFIL", raising=False)
    assert cx.ruta_inventario() == tmp_path / ".local/state/secretaria-upc/conexiones.json"
    monkeypatch.setenv("SECRE_PERFIL", str(tmp_path / ".hermes/profiles/lasecre"))
    assert cx.ruta_inventario() == tmp_path / ".local/state/lasecre/conexiones.json"
    monkeypatch.setenv("SECRETARIA_RAIZ_ESTADO", str(tmp_path / "estado"))
    assert cx.ruta_inventario() == tmp_path / "estado" / "conexiones.json"
    monkeypatch.setenv("SECRE_CONEXIONES", str(tmp_path / "x.json"))
    assert cx.ruta_inventario() == tmp_path / "x.json"


def test_ok_crea_la_entrada_con_tipo_del_catalogo(ruta):
    e = cx.anotar("calendar", True, ahora=T0)
    assert e["nombre"] == "calendar" and e["tipo"] == "oauth"
    assert e["ultimo_ok"] == T0.isoformat() and e["ultimo_error"] is None
    assert e["fallos_seguidos"] == 0 and e["abierto"] is False and e["como_arreglar"]
    guardado = json.loads(ruta.read_text())
    assert guardado["conexiones"]["calendar"] == e
    assert stat.S_IMODE(os.stat(ruta).st_mode) == 0o600


def test_conexion_fuera_del_catalogo_usa_el_tipo_dado(ruta):
    e = cx.anotar("nueva", False, "boom", tipo="api", ahora=T0)
    assert e["tipo"] == "api" and e["clase_error"] == "desconocido"


def test_tres_fallos_de_la_misma_clase_abren_el_breaker(ruta):
    for i in range(2):
        e = cx.anotar("calendar", False, CALENDAR_410, ahora=T0 + timedelta(minutes=30 * i))
        assert e["abierto"] is False
    e = cx.anotar("calendar", False, CALENDAR_410, ahora=T0 + timedelta(hours=1))
    assert e["abierto"] is True and e["fallos_seguidos"] == 3
    assert e["clase_error"] == "nuestro" and e["desde"] == T0.isoformat()
    assert e["ultimo_error"] == (T0 + timedelta(hours=1)).isoformat()
    assert "updatedMinTooLongAgo" in e["error"]


def test_cambiar_de_clase_reinicia_la_cuenta_pero_no_el_desde(ruta):
    cx.anotar("todoist", False, "502 Bad Gateway", ahora=T0)
    cx.anotar("todoist", False, "502 Bad Gateway", ahora=T0 + timedelta(minutes=1))
    e = cx.anotar("todoist", False, "invalid_grant", ahora=T0 + timedelta(minutes=2))
    assert e["clase_error"] == "auth_caducada" and e["fallos_seguidos"] == 1
    assert e["abierto"] is False and e["desde"] == T0.isoformat()


def test_un_exito_cierra_y_resetea(ruta):
    for i in range(3):
        cx.anotar("gmail_google", False, "invalid_grant", ahora=T0 + timedelta(minutes=i))
    cx.marcar_avisado("gmail_google", ahora=T0 + timedelta(hours=2))
    e = cx.anotar("gmail_google", True, ahora=T0 + timedelta(hours=3))
    assert e["abierto"] is False and e["fallos_seguidos"] == 0
    assert e["desde"] is None and e["clase_error"] is None and e["error"] == ""
    assert e["avisado"] is None
    assert e["ultimo_error"] == (T0 + timedelta(minutes=2)).isoformat()   # el historial queda


def test_una_sonda_buena_no_borra_un_fallo_nuestro(ruta):
    """La sonda prueba la conexión, no nuestro uso: Calendar responde a la sonda
    pero `frentes` sigue mandando un `updatedMin` viejo."""
    for i in range(3):
        cx.anotar("calendar", False, CALENDAR_410, ahora=T0 + timedelta(minutes=i))
    e = cx.anotar("calendar", True, "sonda", sonda=True, ahora=T0 + timedelta(hours=1))
    assert e["ultimo_ok"] == (T0 + timedelta(hours=1)).isoformat()
    assert e["abierto"] is True and e["clase_error"] == "nuestro" and e["fallos_seguidos"] == 3


def test_una_sonda_buena_si_borra_un_fallo_de_la_conexion(ruta):
    for i in range(3):
        cx.anotar("todoist", False, "401 Unauthorized", ahora=T0 + timedelta(minutes=i))
    e = cx.anotar("todoist", True, sonda=True, ahora=T0 + timedelta(hours=1))
    assert e["abierto"] is False and e["clase_error"] is None


@pytest.mark.parametrize("clase_texto, esperado", [
    ("invalid_grant", "vuelva a conectar"),
    ("insufficient authentication scopes", "permiso"),
    ("502 Bad Gateway", "reintentar"),
    ("HTTP 429: The usage limit has been reached", "reintentar"),
    (CALENDAR_410, "arreglo nuestro"),
    ("algo raro", "mirar"),
])
def test_accion_por_clase(ruta, clase_texto, esperado):
    e = cx.anotar("calendar", False, clase_texto, ahora=T0)
    assert esperado in cx.accion(e).lower()


def test_accion_de_auth_dice_en_palabras_que_hacer(ruta):
    """El modelo copia lo que lee: nada de `composio link gmail` en el buenos días."""
    e = cx.anotar("gmail_upc", False, "invalid_grant", ahora=T0)
    assert "Gmail (cuenta UPC)" in cx.accion(e) and "composio" not in cx.accion(e).lower()
    assert "composio link gmail" in e["como_arreglar"]
    assert cx.accion(cx.anotar("gmail_upc", True, ahora=T0)) == "nada"


def test_pendientes_de_aviso(ruta):
    cx.anotar("todoist", False, "invalid_grant", ahora=T0)                       # auth > 1 h
    cx.anotar("gmail_upc", False, "invalid_grant", ahora=T0 + timedelta(hours=2))  # auth reciente
    for i in range(3):                                                           # breaker abierto
        cx.anotar("calendar", False, CALENDAR_410, ahora=T0 + timedelta(minutes=i))
    cx.anotar("bark", False, "502 Bad Gateway", ahora=T0)                         # red, cerrado
    cx.anotar("atenea", True, ahora=T0)
    for i in range(3):                                                           # ya avisado
        cx.anotar("whatsapp", False, "invalid_grant", ahora=T0 + timedelta(minutes=i))
    cx.marcar_avisado("whatsapp", ahora=T0 + timedelta(hours=1))
    ahora = T0 + timedelta(hours=2, minutes=30)
    nombres = [e["nombre"] for e in cx.pendientes_de_aviso(cx.leer(), ahora)]
    assert sorted(nombres) == ["calendar", "todoist"]


def test_marcar_avisado_y_nuevo_problema_vuelve_a_avisar(ruta):
    cx.anotar("todoist", False, "invalid_grant", ahora=T0)
    cx.marcar_avisado("todoist", ahora=T0 + timedelta(hours=2))
    assert cx.leer()["todoist"]["avisado"] == (T0 + timedelta(hours=2)).isoformat()
    e = cx.anotar("todoist", False, "insufficient authentication scopes", ahora=T0 + timedelta(hours=3))
    assert e["avisado"] is None


def test_resumen_es_json_y_pone_lo_roto_primero(ruta):
    cx.anotar("atenea", True, ahora=T0)
    cx.anotar("calendar", False, CALENDAR_410, ahora=T0)
    r = cx.resumen()
    json.dumps(r)
    assert r[0]["nombre"] == "calendar" and r[0]["accion"] == "arreglo nuestro"
    assert {"nombre", "tipo", "ultimo_ok", "clase_error", "abierto", "como_arreglar"} <= set(r[0])


def test_resumen_sin_fichero_es_lista_vacia(ruta):
    assert cx.resumen() == []


def test_registrar_crea_sin_estado(ruta):
    e = cx.registrar("raco_web")
    assert e["tipo"] == "sesion_web" and e["ultimo_ok"] is None and e["ultimo_error"] is None
    cx.anotar("raco_web", True, ahora=T0)
    assert cx.registrar("raco_web")["ultimo_ok"] == T0.isoformat()


def test_fichero_roto_no_tumba_a_quien_anota(ruta):
    ruta.parent.mkdir(parents=True)
    ruta.write_text("{no es json")
    e = cx.anotar("calendar", True, ahora=T0)
    assert e["ultimo_ok"] == T0.isoformat()


def test_anotar_concurrente_no_pierde_entradas(ruta):
    nombres = [f"c{i}" for i in range(20)]
    hilos = [threading.Thread(target=cx.anotar, args=(n, True), kwargs={"tipo": "api", "ahora": T0})
             for n in nombres]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()
    assert set(cx.leer()) == set(nombres)


def test_el_catalogo_tiene_tipos_validos():
    for nombre, (tipo, como) in cx.CATALOGO.items():
        assert tipo in cx.TIPOS, nombre
        assert como, nombre


# --- para la app (R8): nombre humano, servicio, cuenta, clase y estado en palabras ----------

CAMPOS_APP = {"nombre_visible", "servicio", "cuenta", "clase", "mensaje", "necesita_accion", "detalle",
              "conectar", "vieja"}


def test_cada_conexion_del_catalogo_tiene_su_ficha_para_la_app():
    assert set(cx.catalogo()) <= set(cx.tabla_para_la_app())
    for nombre, (visible, servicio, cuenta, clase) in cx.tabla_para_la_app().items():
        assert visible and "_" not in visible, nombre
        assert servicio and servicio == servicio.lower(), nombre
        assert clase in cx.CLASES_APP, nombre


def test_dos_gmail_se_distinguen_por_la_cuenta():
    upc = cx.para_la_app({"nombre": "gmail_upc"})
    google = cx.para_la_app({"nombre": "gmail_google"})
    assert upc["servicio"] == google["servicio"] == "gmail"
    assert (upc["cuenta"], google["cuenta"]) == ("UPC", "Google")
    assert upc["nombre_visible"] == "Gmail" and upc["clase"] == "app"


@privado.modulo("lasecre_t3")
def test_lo_interno_es_servicio_o_mcp():
    assert cx.para_la_app({"nombre": "t3_mcp"})["clase"] == "mcp"
    for nombre in ("bark", "cliproxy", "enlace_t3", "antigravity"):
        assert cx.para_la_app({"nombre": nombre})["clase"] == "servicio", nombre


@pytest.mark.parametrize("entrada, mensaje, necesita", [
    ({"ultimo_ok": "2026-12-05T07:30:00+00:00"}, "Conectada", False),
    ({}, "Sin datos aún", False),
    ({"clase_error": "auth_caducada"}, "Hay que volver a iniciar sesión", True),
    ({"clase_error": "falta_permiso"}, "Falta un permiso por dar", True),
    ({"clase_error": "red"}, "No responde ahora; se reintenta sola", False),
    ({"clase_error": "limite"}, "No responde ahora; se reintenta sola", False),
    ({"clase_error": "nuestro"}, "Tu cuenta está bien; la secre no lee los cambios", False),
    ({"clase_error": "desconocido"}, "Falla; aún no se sabe por qué", False),
])
def test_el_estado_va_en_palabras_y_solo_pide_accion_si_te_toca(entrada, mensaje, necesita):
    fila = cx.para_la_app({"nombre": "calendar", **entrada}, AHORA_APP)
    assert set(fila) == CAMPOS_APP
    assert fila["mensaje"] == mensaje and fila["necesita_accion"] is necesita
    assert cx.ARREGLO_NUESTRO not in fila["mensaje"]


def test_una_conexion_desconocida_no_enseña_el_id_crudo():
    fila = cx.para_la_app({"nombre": "nueva_cosa"})
    assert fila["nombre_visible"] == "Nueva cosa" and fila["servicio"] == "nueva_cosa"
    assert fila["clase"] == "servicio" and fila["cuenta"] is None


AHORA_APP = __import__("datetime").datetime(2026, 12, 6, 9, 0, tzinfo=__import__("datetime").timezone.utc)


def test_los_mensajes_dicen_de_quien_es_el_fallo_y_desde_cuando():
    from datetime import datetime, timezone

    ahora = datetime(2026, 12, 10, 20, 0, tzinfo=timezone.utc)
    cal = cx.para_la_app({"nombre": "calendar", "clase_error": "nuestro", "desde": "2026-12-08T07:30:00+00:00",
                          "ultimo_ok": "2026-12-10T07:30:00+00:00"}, ahora)
    assert cal["mensaje"] == "Tu cuenta está bien; la secre no lee los cambios desde el martes 8 de diciembre"
    assert "no hace falta volver a iniciar sesión" in cal["detalle"] and cal["conectar"] == "googlecalendar"
    assert "Fallo nuestro" not in cal["mensaje"] + cal["detalle"]
    upc = cx.para_la_app({"nombre": "gmail_upc", "clase_error": "auth_caducada",
                          "desde": "2026-12-10T08:00:00+00:00"}, ahora)
    assert upc["mensaje"] == "Hay que volver a iniciar sesión" and upc["necesita_accion"] is True
    assert upc["detalle"].startswith("Gmail dejó de dar acceso a la secre desde hoy.") and upc["conectar"] == "gmail"
    red = cx.para_la_app({"nombre": "todoist", "clase_error": "red", "desde": "2026-12-09T22:00:00+00:00"}, ahora)
    assert "desde ayer" in red["detalle"] and "No tienes que hacer nada" in red["detalle"]
    assert cx.para_la_app({"nombre": "whatsapp", "clase_error": "red"}, ahora)["conectar"] is None


def test_sin_un_ok_en_dos_dias_dice_sin_datos_desde():
    from datetime import datetime, timezone

    ahora = datetime(2026, 12, 10, 20, 0, tzinfo=timezone.utc)
    fila = cx.para_la_app({"nombre": "telegram", "ultimo_ok": "2026-12-05T07:30:00+00:00"}, ahora)
    assert fila["mensaje"] == "Sin datos desde el sábado 5 de diciembre"
    assert fila["vieja"] is True and fila["necesita_accion"] is False
    fresca = cx.para_la_app({"nombre": "telegram", "ultimo_ok": "2026-12-10T07:30:00+00:00"}, ahora)
    assert fresca["mensaje"] == "Conectada" and fresca["vieja"] is False
