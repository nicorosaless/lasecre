"""La Bandeja y los Plazos gestionables desde la lista y por la secre (P2, 2026-12-11).

La persona: «Siguen habiendo avisos que se pueden marcar como hechos, lo cual no tiene
mucho sentido… Lo de abrir el correo no funciona… mensajes que se ven cortados…
[La secre] tiene que ser capaz de interactuar con todas las herramientas de la
bandeja, añadir los filtros, añadir los plazos, gestionar los plazos.»

Los casos salen de los avisos reales del estado vivo (2026-12-11), con los
datos personales cambiados.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from lasecre import bandeja_avisos, eventos, pagina_aviso, plazos_app, reglas_avisos

AHORA = datetime(2026, 12, 11, 9, 0, tzinfo=timezone.utc)
GMAIL = {"gmail_hilo": "1a262a9287012db3", "cuenta_email": "marta@example.com", "de": "Ana <ana@upc.edu>"}


@pytest.fixture
def raiz(tmp_path, monkeypatch):
    monkeypatch.setenv("SECRETARIA_AVISOS_REGLAS", str(tmp_path / "reglas.toml"))
    return tmp_path


def _aviso(raiz, clave, origen, grupo, titulo, resumen="", contexto=None, url=""):
    libro = eventos.Libro(raiz)
    fila, _ = libro.registrar(eventos.Evento(
        clave=clave, origen=origen, grupo=grupo, titulo=titulo, resumen=resumen,
        url_externa=url, contexto=contexto or {}), datetime.now(timezone.utc))
    return libro.buscar(fila.short_id)


def _api(raiz):
    libro = eventos.Libro(raiz)
    return {a["titulo_completo"]: a for a in pagina_aviso.api(
        libro.recientes(limite=200, activos=False), bot="")["avisos"]}


# --- 1. «Hecho» solo donde tiene sentido ---------------------------------------------------

CASOS = [
    # (origen, grupo, título, contexto, cierre, acciones)
    ("correo-importante", "correo", "Entrega la P3 de TVD el viernes 18 de diciembre.", GMAIL,
     "tu", ["hecho", "silenciar", "responder", "abrir"]),
    ("correo-importante", "ci", "reclama los 150 dólares en créditos: el enlace caduca el 3 de enero", GMAIL,
     "tu", ["hecho", "silenciar", "responder", "abrir"]),
    ("correo-importante", "correo", "David va a revisar el planificador. No te pide nada por ahora.", GMAIL,
     "info", ["archivar", "silenciar", "abrir"]),
    ("caja", "caja", "El gateway de la secre no está conectado a Telegram", {},
     "solo", ["archivar", "silenciar"]),
    # Un «ya está» sale ya resuelto en la lista: no hay nada que hacer con él.
    ("caja", "caja", "Ya está resuelto lo de «Telegram de la secre».", {}, "info", []),
    ("ci", "ci", "kora: «Vercel Production Deploy» en rojo en main", {},
     "solo", ["archivar", "silenciar"]),
    ("t3", "t3", "Se ha interrumpido «umbral del 80 %» a los 9 min", {},
     "solo", ["archivar", "silenciar"]),
    ("vigilancia", "t3", "✅ tienda: crear enlace de pago: el proceso terminó", {},
     "info", ["archivar", "silenciar"]),
    ("vigilante-raco", "agenda", "Bústia nueva en CAP-GIA: Lab 12", {},
     "info", ["archivar", "silenciar"]),
    ("trabajo", "equnovo", "Jobs 2026-W50 · preparación · 74 nuevas", {},
     "info", ["archivar", "silenciar"]),
    ("equnovo", "equnovo", "acme-binlogs falló", {}, "tu", ["hecho", "silenciar"]),
    ("lazos", "agenda", "5 esperas sin respuesta", {}, "tu", ["hecho", "silenciar"]),
    ("uso-semanal", "caja", "ChatGPT esta semana: 46 %", {"informativo": True},
     "info", ["archivar", "silenciar"]),
]


@pytest.mark.parametrize("origen, grupo, titulo, contexto, cierre, acciones", CASOS)
def test_cada_tipo_real_lleva_su_cierre_y_sus_acciones(raiz, origen, grupo, titulo, contexto,
                                                       cierre, acciones):
    url = "https://mail.google.com/mail/u/0/#inbox/1a262a9287012db3" if contexto.get("gmail_hilo") else ""
    _aviso(raiz, f"{origen}:{titulo}", origen, grupo, titulo, contexto=contexto, url=url)
    a = _api(raiz)[titulo]
    assert (a["cierre"], a["acciones"]) == (cierre, acciones)
    assert a["categoria"] == bandeja_avisos.categoria_de(grupo)


def test_un_resuelto_solo_se_abre(raiz):
    fila = _aviso(raiz, "gmail:x", "correo-importante", "correo", "Responde a Ana", contexto=GMAIL,
                  url="https://mail.google.com/mail/u/0/#inbox/1a262a9287012db3")
    eventos.Libro(raiz).registrar(eventos.como_evento(fila, estado="resuelto"), datetime.now(timezone.utc))
    assert _api(raiz)["Responde a Ana"]["acciones"] == ["abrir"]


# --- 2. Abrir el correo -------------------------------------------------------------------

def test_el_correo_abre_el_hilo_en_la_app_de_gmail_y_si_no_en_la_web_movil(raiz):
    _aviso(raiz, "gmail:1a262a9287012db3", "correo-importante", "correo", "Entrega la P3",
           contexto=GMAIL, url="https://mail.google.com/mail/u/marta@example.com/#inbox/1a262a9287012db3")
    fuente = _api(raiz)["Entrega la P3"]["fuente"]
    assert fuente["app"] == "googlegmail:///cv=1a262a9287012db3"
    # La web de escritorio con `#inbox/<hilo>` no abre el hilo en Safari del iPhone:
    # la app recibe la web móvil, que sí lo abre.
    assert fuente["web_movil"] == ("https://mail.google.com/mail/u/marta@example.com/mu/mp/"
                                   "#cv/All%20Mail/1a262a9287012db3")
    assert fuente["nombre"] == "Gmail"


# --- 3. Nada cortado ----------------------------------------------------------------------

def test_el_titulo_viaja_entero_aunque_pase_de_70(raiz):
    largo = ("Composio tiene acceso a algunos datos de tu cuenta de Google. Si no le has dado "
             "permiso, revócalo.")
    _aviso(raiz, "gmail:a", "correo-importante", "cuentas", largo, contexto=GMAIL)
    a = _api(raiz)[largo]
    assert a["titulo"] == a["titulo_completo"] == largo


def test_si_el_productor_corto_el_titulo_vale_el_resumen_entero(raiz):
    cortado = "revisa el plan de redes de Acme para el primer mes: nat ha actualizado el calendario…"
    entero = ("revisa el plan de redes de Acme para el primer mes: nat ha actualizado el calendario, "
              "los textos y los pasos para dejar listos Instagram y Facebook.")
    _aviso(raiz, "gmail:b", "correo-importante", "correo", cortado, resumen=entero, contexto=GMAIL)
    a = next(iter(_api(raiz).values()))
    assert a["titulo_completo"] == entero and not a["titulo"].endswith("…")


# --- 4. Actuar desde la lista y deshacer --------------------------------------------------

def test_hecho_resuelve_y_deshacer_lo_vuelve_a_abrir(raiz):
    fila = _aviso(raiz, "gmail:c", "correo-importante", "correo", "Responde a Ana", contexto=GMAIL)
    respuesta, resuelta = bandeja_avisos.actuar(raiz, fila.short_id, "hecho")
    assert respuesta["estado"] == "resuelto" and resuelta is not None
    assert eventos.Libro(raiz).buscar(fila.short_id).estado == "resuelto"
    antes = bandeja_avisos.leer_cambio(raiz)["version"]
    respuesta, _ = bandeja_avisos.actuar(raiz, fila.short_id, "deshacer")
    assert respuesta["estado"] == "abierto"
    assert eventos.Libro(raiz).buscar(fila.short_id).estado == "abierto"
    assert bandeja_avisos.leer_cambio(raiz) == {"version": antes + 1, "que": "avisos"}


def test_deshacer_lo_devuelve_a_su_dia(raiz):
    libro = eventos.Libro(raiz)
    hace_una_semana = datetime.now(timezone.utc) - timedelta(days=7)
    fila, _ = libro.registrar(eventos.Evento(clave="caja:v", origen="caja", grupo="caja", titulo="Disco lleno"),
                              hace_una_semana)
    bandeja_avisos.actuar(raiz, fila.short_id, "archivar")
    assert libro.buscar(fila.short_id).ultima > hace_una_semana
    bandeja_avisos.actuar(raiz, fila.short_id, "deshacer")
    vuelta = libro.buscar(fila.short_id)
    assert vuelta.ultima == fila.ultima and "ultima_abierto" not in (vuelta.contexto or {})


def test_hecho_no_cabe_en_lo_que_se_cierra_solo(raiz):
    fila = _aviso(raiz, "caja:x", "caja", "caja", "Disco de datos al 91 %")
    with pytest.raises(bandeja_avisos.AccionNoPermitida, match="archivar"):
        bandeja_avisos.actuar(raiz, fila.short_id, "hecho")
    assert bandeja_avisos.actuar(raiz, fila.short_id, "archivar")[0]["estado"] == "resuelto"


def test_silenciar_apunta_la_regla_y_deshacer_la_quita(raiz):
    fila = _aviso(raiz, "ci:kora", "ci", "ci", "kora: Vercel en rojo en main")
    bandeja_avisos.actuar(raiz, fila.short_id, "silenciar")
    assert len(reglas_avisos.leer()) == 1
    bandeja_avisos.actuar(raiz, fila.short_id, "deshacer")
    assert reglas_avisos.leer() == []


def test_deshacer_mira_la_ultima_accion_y_no_la_primera(raiz):
    fila = _aviso(raiz, "ci:tienda", "ci", "ci", "tienda: checks en rojo en main")
    for accion in ("archivar", "deshacer", "silenciar"):
        bandeja_avisos.actuar(raiz, fila.short_id, accion)
    assert len(reglas_avisos.leer()) == 1
    bandeja_avisos.actuar(raiz, fila.short_id, "deshacer")
    assert reglas_avisos.leer() == []
    assert eventos.Libro(raiz).buscar(fila.short_id).estado != "resuelto"


def test_actuar_es_idempotente_por_uid(raiz):
    fila = _aviso(raiz, "gmail:d", "correo-importante", "correo", "Responde a Ana", contexto=GMAIL)
    uid = "0f8e4b2a-1111-4222-8333-944455556666"
    assert bandeja_avisos.actuar(raiz, fila.short_id, "hecho", uid=uid)[0]["repetida"] is False
    assert bandeja_avisos.actuar(raiz, fila.short_id, "hecho", uid=uid)[0]["repetida"] is True


def test_un_aviso_que_no_existe_es_keyerror(raiz):
    with pytest.raises(KeyError):
        bandeja_avisos.actuar(raiz, "zzzzzzzz", "hecho")


# --- 5. Filtros en la caja ------------------------------------------------------------------

def test_sin_nada_guardado_salen_los_de_siempre_y_guardado_false(raiz):
    f = bandeja_avisos.leer_filtros(raiz)
    assert f["guardado"] is False and f["orden"][0] == "para_ti" and f["ocultos"] == ["urgente"]


def test_crear_editar_ordenar_y_borrar_un_filtro_personalizado(raiz):
    f = bandeja_avisos.editar_filtros(raiz, "crear", nombre="Universidad", remitente="upc.edu")
    nuevo = f["personalizados"][0]
    assert nuevo["id"].startswith("f_") and f["orden"][-1] == nuevo["id"] and f["guardado"]
    f = bandeja_avisos.editar_filtros(raiz, "editar", id=nuevo["id"], palabras=["entrega"])
    assert f["personalizados"][0]["palabras"] == ["entrega"]
    assert f["personalizados"][0]["remitente"] == "upc.edu"
    f = bandeja_avisos.editar_filtros(raiz, "ordenar", orden=[nuevo["id"]])
    assert f["orden"][0] == nuevo["id"]
    f = bandeja_avisos.editar_filtros(raiz, "borrar", id=nuevo["id"])
    assert f["personalizados"] == [] and nuevo["id"] not in f["orden"]
    assert bandeja_avisos.leer_cambio(raiz)["que"] == "filtros"


def test_dos_cambios_a_la_vez_en_los_filtros_no_se_pisan(raiz, monkeypatch):
    import threading
    import time

    leer = bandeja_avisos.leer_filtros

    def leer_despacio(r):
        datos = leer(r)
        time.sleep(0.1)  # el otro hilo lee lo mismo si la lectura va fuera del cerrojo
        return datos

    monkeypatch.setattr(bandeja_avisos, "leer_filtros", leer_despacio)
    hilos = [threading.Thread(target=bandeja_avisos.editar_filtros, args=(raiz, "crear"),
                              kwargs={"nombre": n, "remitente": f"{n}.com"}) for n in ("uno", "dos")]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()
    assert sorted(f["nombre"] for f in leer(raiz)["personalizados"]) == ["dos", "uno"]


def test_los_de_siempre_se_ocultan_pero_no_se_borran(raiz):
    with pytest.raises(bandeja_avisos.FiltroInvalido):
        bandeja_avisos.editar_filtros(raiz, "borrar", id="correo")
    f = bandeja_avisos.editar_filtros(raiz, "ocultar", id="correo")
    assert "correo" in f["ocultos"]


def test_un_filtro_sin_regla_no_vale(raiz):
    with pytest.raises(bandeja_avisos.FiltroInvalido, match="remitente, palabras"):
        bandeja_avisos.editar_filtros(raiz, "crear", nombre="Vacío")


def test_casa_filtro_por_remitente_palabras_categoria_y_fuente():
    aviso = {"de": "Ana <ana@upc.edu>", "categoria": "correo", "origen": "correo-importante",
             "titulo_completo": "Entrega la práctica", "fuente": {"nombre": "Gmail"}}
    casa = bandeja_avisos.casa_filtro
    assert casa({"remitente": "UPC.edu"}, aviso)
    assert casa({"palabras": ["practica"]}, aviso)  # sin tildes ni mayúsculas
    assert casa({"categoria": "correo", "fuente": "gmail"}, aviso)
    assert not casa({"remitente": "upc.edu", "categoria": "sistema"}, aviso)
    assert not casa({}, aviso)


def test_listar_para_la_secre_con_filtros(raiz):
    _aviso(raiz, "gmail:e", "correo-importante", "correo", "Entrega la P3", contexto=GMAIL)
    _aviso(raiz, "caja:y", "caja", "caja", "Disco al 91 %")
    todo = bandeja_avisos.listar(raiz)
    assert todo["total"] == 2 and all(a["id"].startswith("ev_") for a in todo["avisos"])
    correo = bandeja_avisos.listar(raiz, categoria="correo")["avisos"]
    assert [a["titulo"] for a in correo] == ["Entrega la P3"]
    assert correo[0]["acciones"] == ["hecho", "silenciar"]
    assert bandeja_avisos.listar(raiz, texto="disco")["total"] == 1
    f = bandeja_avisos.editar_filtros(raiz, "crear", nombre="UPC", remitente="upc.edu")
    assert bandeja_avisos.listar(raiz, filtro=f["personalizados"][0]["id"])["total"] == 1


# --- 5. Plazos manuales ---------------------------------------------------------------------

def test_un_plazo_manual_lleva_fuente_y_plazo_confirmado(raiz):
    p = plazos_app.guardar_plazo(raiz, {"titulo": "Pagar la matrícula", "fecha": "2026-12-20",
                                        "fuente": plazos_app.FUENTE_DUENO, "plazo_confirmado": True},
                                 ahora=AHORA)
    assert p["id"].startswith("manual:m_") and p["manual"] and p["acciones"] == ["editar", "borrar"]
    assert p["fuente"] == "La persona, desde la app" and p["fuente_nombre"] == "Tú" and p["plazo_confirmado"]
    listados = plazos_app.plazos(raiz, AHORA)["plazos"]
    assert [x["titulo"] for x in listados] == ["Pagar la matrícula"]
    assert listados[0]["vencido"] is False
    assert bandeja_avisos.leer_cambio(raiz)["que"] == "plazos"


def test_sin_fuente_o_sin_plazo_confirmado_no_se_apunta(raiz):
    with pytest.raises(plazos_app.PlazoInvalido, match="fuente"):
        plazos_app.guardar_plazo(raiz, {"titulo": "X", "plazo_confirmado": True, "fecha": "2026-12-20"})
    with pytest.raises(plazos_app.PlazoInvalido, match="plazo_confirmado"):
        plazos_app.guardar_plazo(raiz, {"titulo": "X", "fuente": "La persona, desde la app"})


def test_sin_fecha_no_hay_plazo_confirmado(raiz):
    p = plazos_app.guardar_plazo(raiz, {"titulo": "Algún día", "fuente": "La persona, desde la app",
                                        "plazo_confirmado": True}, ahora=AHORA)
    assert p["fecha"] is None and p["plazo_confirmado"] is False


def test_editar_y_borrar_un_plazo_manual(raiz):
    p = plazos_app.guardar_plazo(raiz, {"titulo": "Pagar", "fecha": "2026-12-20T10:00",
                                        "fuente": "La persona, desde la app", "plazo_confirmado": True})
    assert p["fecha"].startswith("2026-12-20T10:00") and p["fecha"].endswith("+01:00")
    e = plazos_app.guardar_plazo(raiz, {"titulo": "Pagar la matrícula"}, p["id"])
    assert e["titulo"] == "Pagar la matrícula" and e["fecha"] == p["fecha"]
    borrado = plazos_app.borrar_plazo(raiz, p["id"])
    assert borrado["id"] == p["id"] and borrado["titulo"] == "Pagar la matrícula"
    assert plazos_app.borrar_plazo(raiz, p["id"]) is None
    with pytest.raises(KeyError):
        plazos_app.guardar_plazo(raiz, {"titulo": "Otro"}, p["id"])


def test_mover_la_fecha_pide_fuente_y_plazo_confirmado_en_la_misma_llamada(raiz):
    p = plazos_app.guardar_plazo(raiz, {"titulo": "Pagar", "fecha": "2026-12-20",
                                        "fuente": "La persona, desde la app", "plazo_confirmado": True})
    with pytest.raises(plazos_app.PlazoInvalido, match="fuente"):
        plazos_app.guardar_plazo(raiz, {"fecha": "2026-12-22"}, p["id"])
    with pytest.raises(plazos_app.PlazoInvalido, match="plazo_confirmado"):
        plazos_app.guardar_plazo(raiz, {"fecha": "2026-12-22", "fuente": "el Racó"}, p["id"])
    assert plazos_app.guardar_plazo(raiz, {"fecha": p["fecha"], "titulo": "Pagar ya"}, p["id"])["titulo"] == "Pagar ya"
    e = plazos_app.guardar_plazo(raiz, {"fecha": "2026-12-22", "fuente": "el Racó", "plazo_confirmado": False},
                                 p["id"])
    assert e["fecha"].startswith("2026-12-22") and e["fuente"] == "el Racó" and e["plazo_confirmado"] is False


def test_una_fecha_que_no_existe_no_llega_a_plazos_guardar():
    from lasecre import calculo

    for nombre in ("mcp__secretaria__plazos_guardar", "plazos_guardar"):
        assert "no se ha creado nada" in calculo.revisar_args(nombre, {"titulo": "X", "fecha": "2026-02-30"})
        assert calculo.revisar_args(nombre, {"titulo": "X", "fecha": "2026-02-28"}) is None


def test_los_de_otras_fuentes_se_ocultan_y_no_se_borran(raiz):
    from lasecre_upc import vigilante_raco

    estado = vigilante_raco.leer_estado(raiz)
    estado["entregas"]["x"] = {"id": "lab12", "fuente": "raco", "titulo": "Lab 12", "asignatura": "CAP",
                               "plazo_iso": (AHORA + timedelta(days=3)).isoformat(), "url": "https://raco.fib.upc.edu/x"}
    vigilante_raco.guardar_estado(raiz, estado)
    fila = plazos_app.plazos(raiz, AHORA)["plazos"][0]
    assert fila["acciones"] == ["abrir", "ocultar"] and not fila["manual"]
    with pytest.raises(plazos_app.PlazoInvalido, match="ocultan"):
        plazos_app.borrar_plazo(raiz, fila["id"])
    assert plazos_app.ocultar_plazo(raiz, fila["id"]) is True
    assert plazos_app.plazos(raiz, AHORA)["plazos"] == []
    oculto = plazos_app.plazos(raiz, AHORA, incluir_ocultos=True)["plazos"][0]
    assert oculto["oculto"] and oculto["acciones"] == ["abrir", "mostrar"]
    assert plazos_app.ocultar_plazo(raiz, fila["id"], False) is True
    assert len(plazos_app.plazos(raiz, AHORA)["plazos"]) == 1


def test_un_fichero_roto_no_tumba_los_plazos(raiz):
    (raiz / plazos_app.FICHERO_MANUALES).write_text("no es json")
    (raiz / plazos_app.FICHERO_OCULTOS).write_text(json.dumps({"ocultos": 3}))
    assert plazos_app.plazos(raiz, AHORA)["plazos"] == []


def test_un_plazo_de_dentro_de_un_ano_lleva_el_ano():
    """«Vence el miércoles 15 de diciembre», dicho el 22, parecía vencido: era de 2027."""
    from datetime import datetime, timezone

    from lasecre.bandeja_avisos import fecha_entera

    hoy = datetime(2026, 12, 22, 12, tzinfo=timezone.utc)
    assert fecha_entera(datetime(2027, 12, 15, 12, tzinfo=timezone.utc), hoy) == "el miércoles 15 de diciembre de 2027"
    assert fecha_entera(datetime(2027, 1, 8, 12, tzinfo=timezone.utc), hoy) == "el viernes 8 de enero"
