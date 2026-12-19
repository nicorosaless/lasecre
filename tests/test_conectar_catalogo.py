"""El catálogo de Conexiones (P4): todo Composio más lo propio, el estado vivo de
Composio, la espera acotada tras el permiso y las sugeridas."""

from __future__ import annotations

import json
from tests import privado
from datetime import datetime, timedelta, timezone

from lasecre import conectar

AHORA = datetime(2026, 12, 11, 9, 0, tzinfo=timezone.utc)


def _tk(slug, nombre, *, esquemas=("OAUTH2",), gestionados=("OAUTH2",), url="", cat="productivity",
        no_auth=False, logo=True):
    return {"slug": slug, "name": nombre, "auth_schemes": list(esquemas),
            "composio_managed_auth_schemes": list(gestionados), "no_auth": no_auth, "is_local_toolkit": False,
            "meta": {"description": f"{nombre} es una app.", "logo": f"https://logos.composio.dev/api/{slug}" if logo else None,
                     "app_url": url, "categories": [{"id": cat, "name": cat}]}}


TOOLKITS = [
    _tk("gmail", "Gmail", url="https://mail.google.com", cat="email"),
    _tk("composio", "Composio"),
    _tk("googlecalendar", "Google Calendar", url="https://calendar.google.com"),
    _tk("notion", "Notion", url="https://www.notion.so"),
    _tk("linkedin", "LinkedIn", url="https://www.linkedin.com", cat="social media"),
    _tk("elevenlabs", "ElevenLabs", esquemas=("API_KEY",), gestionados=(), url="https://elevenlabs.io"),
    _tk("hackernews", "Hacker News", esquemas=("NO_AUTH",), gestionados=(), no_auth=True),
    _tk("salesforce", "Salesforce", esquemas=("OAUTH2",), gestionados=()),
    _tk("todoist", "Todoist", url="https://todoist.com"),
]


def _cuenta(toolkit, status="ACTIVE", alias=None, id_="ca_1"):
    return {"id": id_, "alias": alias, "status": status, "toolkit": {"slug": toolkit}, "is_disabled": False}


# --- compactar y autenticación --------------------------------------------------------------


def test_compactar_toolkit_guarda_lo_que_pinta_la_app_y_la_autenticacion():
    por = {t["id"]: t for t in conectar.compactar_catalogo(TOOLKITS)}
    assert "composio" not in por
    assert por["gmail"] == {"id": "gmail", "nombre": "Gmail", "logo": "https://logos.composio.dev/api/gmail",
                            "categoria": "Correo", "auth": "oauth", "dominio": "google.com",
                            "descripcion": "Gmail es una app.", "rango": 0}
    assert por["elevenlabs"]["auth"] == "clave"
    assert por["hackernews"]["auth"] == "sin_cuenta"
    assert por["salesforce"]["auth"] == "ordenador"  # OAuth sin app gestionada por Composio
    assert por["linkedin"]["categoria"] == "Redes sociales"
    assert por["notion"]["dominio"] == "notion.so"


def test_el_catalogo_se_cachea_en_disco_un_dia(tmp_path):
    ruta = tmp_path / "toolkits.json"
    pedidas = []

    def bajar():
        pedidas.append(1)
        return TOOLKITS

    primero = conectar.catalogo_composio(bajar, ruta, AHORA)
    assert len(pedidas) == 1 and {t["id"] for t in primero} >= {"gmail", "notion"}
    assert conectar.catalogo_composio(bajar, ruta, AHORA + timedelta(hours=23)) == primero
    assert len(pedidas) == 1
    conectar.catalogo_composio(bajar, ruta, AHORA + timedelta(hours=25))
    assert len(pedidas) == 2


def test_sin_red_vale_la_cache_vieja_y_sin_cache_una_lista_vacia(tmp_path):
    ruta = tmp_path / "toolkits.json"
    conectar.catalogo_composio(lambda: TOOLKITS, ruta, AHORA)

    def falla():
        raise OSError("sin red")

    assert conectar.catalogo_composio(falla, ruta, AHORA + timedelta(days=3))
    assert conectar.catalogo_composio(falla, tmp_path / "otra.json", AHORA) == []


def test_bajar_toolkits_recorre_las_paginas():
    paginas = {None: {"items": TOOLKITS[:3], "next_cursor": "c2"}, "c2": {"items": TOOLKITS[3:], "next_cursor": None}}
    rutas = []

    def peticion(metodo, ruta, **kw):
        rutas.append(ruta)
        cursor = ruta.split("cursor=")[1] if "cursor=" in ruta else None
        return 200, paginas[cursor], b""

    assert len(conectar.bajar_toolkits(peticion)) == len(TOOLKITS)
    assert rutas[0].startswith("/api/v3/toolkits?") and "sort_by=usage" in rutas[0]


# --- estado vivo de Composio ----------------------------------------------------------------


def test_estado_de_cuentas_por_toolkit():
    estado = conectar.estado_cuentas([
        _cuenta("googlecalendar", alias="google"), _cuenta("googlecalendar", "EXPIRED"),
        _cuenta("googlecalendar", "INITIATED"), _cuenta("one_drive", "EXPIRED"), _cuenta("todoist")])
    assert estado["googlecalendar"] == {"activas": 1, "pendientes": 1}
    assert estado["todoist"] == {"activas": 1, "pendientes": 0}
    assert estado["one_drive"] == {"activas": 0, "pendientes": 0}


def test_esperar_activa_sondea_hasta_activa_con_tope():
    respuestas = iter([[_cuenta("googlecalendar", "INITIATED", id_="ca_n")]] * 2
                      + [[_cuenta("googlecalendar", "ACTIVE", id_="ca_n")]])
    reloj = {"t": 0.0}
    dormidos = []

    def dormir(s):
        dormidos.append(s)
        reloj["t"] += s

    estado = conectar.esperar_activa(lambda: next(respuestas), "googlecalendar", cuenta="ca_n",
                                     plazo_s=20, paso_s=1.5, dormir=dormir, reloj=lambda: reloj["t"])
    assert estado == "activa" and dormidos == [1.5, 1.5]


def test_esperar_activa_sin_cuenta_concreta_mira_si_hay_una_activa_nueva():
    antes = {"ca_vieja"}
    lecturas = [[_cuenta("googlecalendar", id_="ca_vieja")],
                [_cuenta("googlecalendar", id_="ca_vieja"), _cuenta("googlecalendar", id_="ca_nueva")]]
    reloj = {"t": 0.0}
    estado = conectar.esperar_activa(lambda: lecturas.pop(0), "googlecalendar", antes=antes, plazo_s=10,
                                     paso_s=1, dormir=lambda s: reloj.__setitem__("t", reloj["t"] + s),
                                     reloj=lambda: reloj["t"])
    assert estado == "activa"


def test_esperar_activa_acaba_en_el_plazo_y_dice_si_quedo_a_medias_o_fallo():
    reloj = {"t": 0.0}
    paso = dict(dormir=lambda s: reloj.__setitem__("t", reloj["t"] + s), reloj=lambda: reloj["t"])
    pendiente = conectar.esperar_activa(lambda: [_cuenta("todoist", "INITIATED", id_="x")], "todoist", cuenta="x",
                                        plazo_s=5, paso_s=1, **paso)
    assert pendiente == "pendiente" and reloj["t"] <= 6
    assert conectar.esperar_activa(lambda: [_cuenta("todoist", "FAILED", id_="x")], "todoist", cuenta="x",
                                   plazo_s=5, paso_s=1, **paso) == "fallida"
    assert conectar.esperar_activa(lambda: [], "todoist", cuenta="x", plazo_s=0, paso_s=1, **paso) == "ninguna"


# --- el catálogo para la app ------------------------------------------------------------------


def _lista(cuentas=(), filas=(), sugeridas=None, desde_la_app=True):
    return conectar.catalogo(conectar.compactar_catalogo(TOOLKITS), conectar.estado_cuentas(list(cuentas)),
                             list(filas), sugeridas or {}, desde_la_app)


def test_conectada_sale_de_composio_en_vivo_aunque_el_inventario_falle():
    """El síntoma: Calendar con el cursor viejo (`nuestro`) salía como «Conectar»."""
    por = {d["id"]: d for d in _lista([_cuenta("googlecalendar", alias="google")],
                                      [{"nombre": "calendar", "ok": False, "clase_error": "nuestro"}])}
    assert por["googlecalendar"]["conectada"] is True and por["googlecalendar"]["cuentas"] == 1
    assert por["notion"]["conectada"] is False and por["notion"]["desde_la_app"] is True


def test_una_conectada_sigue_siendo_de_la_app_y_no_de_tu_ordenador():
    """Todoist salía en «Se configura en tu ordenador» solo por estar ya conectada."""
    por = {d["id"]: d for d in _lista([_cuenta("todoist")])}
    assert por["todoist"]["conectada"] is True and por["todoist"]["desde_la_app"] is True
    assert por["todoist"]["como"] == ""


@privado.modulo("lasecre_t3")
def test_lo_propio_va_como_apps_sin_la_palabra_mcp():
    lista = _lista(filas=[{"nombre": "whatsapp", "ok": True}, {"nombre": "t3_mcp", "ok": True},
                          {"nombre": "raco_api", "ok": True}])
    por = {d["id"]: d for d in lista}
    assert {"raco", "atenea", "whatsapp", "telegram", "t3", "ordenador"} <= set(por)
    assert por["whatsapp"]["conectada"] and por["t3"]["conectada"] and por["raco"]["conectada"]
    assert all(d["propia"] for d in (por["raco"], por["t3"], por["ordenador"]))
    assert not any("MCP" in json.dumps(d, ensure_ascii=False) for d in lista)
    assert por["whatsapp"]["desde_la_app"] is False and por["whatsapp"]["como"] == ""
    sin = {d["id"]: d for d in _lista()}
    assert sin["whatsapp"]["conectada"] is False and "QR" in sin["whatsapp"]["como"]


def test_auth_decide_si_se_conecta_desde_la_app():
    por = {d["id"]: d for d in _lista()}
    assert por["elevenlabs"]["auth"] == "clave" and por["elevenlabs"]["desde_la_app"] is False
    assert "clave" in por["elevenlabs"]["como"]
    assert por["salesforce"]["desde_la_app"] is False
    assert por["hackernews"]["auth"] == "sin_cuenta" and por["hackernews"]["como"]
    assert not any(d["desde_la_app"] for d in _lista(desde_la_app=False))


def test_buscar_filtra_ordena_y_pagina():
    lista = _lista([_cuenta("todoist")], sugeridas={"notion": "Te llegan 5 correos de Notion a la semana."})
    primera = conectar.buscar(lista, "", pagina=1, por_pagina=3)
    assert [d["id"] for d in primera["disponibles"]][:2] == ["todoist", "notion"]  # conectadas, luego sugeridas
    assert primera["total"] == len(lista) and primera["siguiente"] == 2
    assert conectar.buscar(lista, "", pagina=99, por_pagina=3)["disponibles"] == []
    por_nombre = conectar.buscar(lista, "calend", 1, 50)["disponibles"]
    assert [d["id"] for d in por_nombre] == ["googlecalendar"]
    assert [d["id"] for d in conectar.buscar(lista, "racó", 1, 50)["disponibles"]] == ["raco"]
    assert conectar.buscar(lista, "raco", 1, 50)["disponibles"][0]["id"] == "raco"  # sin acentos
    assert conectar.buscar(lista, "correo", 1, 50)["disponibles"][0]["id"] == "gmail"  # por categoría
    assert conectar.buscar(lista, "", 1, 50)["siguiente"] is None


# --- sugeridas ------------------------------------------------------------------------------------


def _correo(de, dias):
    return {"de": de, "fecha": (AHORA - timedelta(days=dias)).isoformat()}


def test_sugeridas_por_remitentes_frecuentes_con_motivo():
    hilos = ([_correo("Notion <notify@mail.notion.so>", d % 27) for d in range(20)]
             + [_correo("LinkedIn <jobs@linkedin.com>", d % 27) for d in range(8)]
             + [_correo("Todoist <no-reply@notify.todoist.com>", d) for d in range(12)]
             + [_correo("Google <no-reply@google.com>", d) for d in range(30)]
             + [_correo("Notion <notify@mail.notion.so>", 60)])
    cat = conectar.compactar_catalogo(TOOLKITS)
    sug = conectar.sugeridas(conectar.remitentes(hilos), cat, conectadas={"todoist"}, ahora=AHORA)
    assert list(sug) == ["notion", "linkedin"]  # más correos primero
    assert sug["notion"] == "Te llegan 5 correos de Notion a la semana."
    assert sug["linkedin"] == "Te llegan 2 correos de LinkedIn a la semana."
    # todoist ya está conectada; google.com es de varias apps (Gmail, Calendar) y no se adivina


def test_un_dominio_de_varias_apps_elige_la_que_se_llama_igual_y_solo_si_se_conecta_desde_aqui():
    cat = [{"id": "linkedin", "nombre": "LinkedIn", "dominio": "linkedin.com", "auth": "oauth"},
           {"id": "linkedin_ads", "nombre": "LinkedIn Ads", "dominio": "linkedin.com", "auth": "ordenador"},
           {"id": "grok", "nombre": "Grok", "dominio": "x.ai", "auth": "clave"}]
    hilos = [_correo("a@linkedin.com", d) for d in range(10)] + [_correo("b@x.ai", d) for d in range(10)]
    assert list(conectar.sugeridas(conectar.remitentes(hilos), cat, set(), AHORA)) == ["linkedin"]


def test_buscar_pone_lo_conectado_y_la_palabra_que_empieza_asi_primero():
    lista = [{"id": "calendly", "nombre": "Calendly", "categoria": "Calendario", "rango": 5},
             {"id": "googlecalendar", "nombre": "Google Calendar", "categoria": "Calendario", "rango": 3,
              "conectada": True},
             {"id": "acuity", "nombre": "Acuity", "categoria": "Calendario", "rango": 1}]
    assert [d["id"] for d in conectar.buscar(lista, "calend")["disponibles"]] == ["googlecalendar", "calendly", "acuity"]


def test_sugeridas_ignora_lo_poco_frecuente_y_lo_viejo():
    hilos = [_correo("x@mail.notion.so", 1), _correo("y@notion.so", 40), {"de": "sin fecha <a@notion.so>"}]
    cat = conectar.compactar_catalogo(TOOLKITS)
    assert conectar.sugeridas(conectar.remitentes(hilos), cat, set(), AHORA) == {}


def test_sugeridas_tienen_tope():
    cat = [{"id": f"app{i}", "nombre": f"App {i}", "dominio": f"app{i}.com", "auth": "oauth"} for i in range(10)]
    hilos = [_correo(f"a@app{i}.com", d) for i in range(10) for d in range(10)]
    assert len(conectar.sugeridas(conectar.remitentes(hilos), cat, set(), AHORA)) == conectar.MAX_SUGERIDAS
