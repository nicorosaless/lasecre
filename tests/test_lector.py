"""El lector de fondo del núcleo (`lasecre/lector.py`): el correo y el calendario de
las cuentas que la persona conectó en Composio alimentan los Plazos, la Bandeja y
«Esta semana». Todo lo de fuera es de mentira: ni Composio ni modelos de verdad."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from lasecre import eventos, frentes, instancia, lector, modelo_fondo, plazos_app

AHORA = datetime(2026, 12, 17, 9, 0, tzinfo=timezone.utc)


def _ms(momento: datetime) -> str:
    return str(int(momento.timestamp() * 1000))


def correo(id_, hilo, asunto, texto, cuando, de="Ana Pérez <ana@example.com>", etiquetas=("INBOX",)):
    return {"messageId": id_, "threadId": hilo, "subject": asunto, "messageText": texto,
            "messageTimestamp": _ms(cuando), "sender": de, "to": "yo@example.com",
            "labelIds": list(etiquetas)}


def invitacion(id_, titulo, inicio, actualizado):
    return {"id": id_, "summary": titulo, "start": {"dateTime": inicio.isoformat()},
            "updated": actualizado.isoformat(), "status": "confirmed",
            "htmlLink": f"https://calendar.example/{id_}",
            "organizer": {"displayName": "Luis", "email": "luis@example.com"},
            "attendees": [{"self": True, "responseStatus": "needsAction"},
                          {"email": "luis@example.com", "responseStatus": "accepted"}]}


class Composio:
    """Las cuentas conectadas y las dos acciones que lee el lector, sin red."""

    def __init__(self, cuentas=(("gmail", "ca_gmail"), ("googlecalendar", "ca_cal")),
                 correos=(), eventos=(), falla=()):
        self._cuentas = list(cuentas)
        self.correos, self.eventos, self.falla = list(correos), list(eventos), set(falla)
        self.llamadas: list[tuple[str, dict, str | None]] = []
        self.listados = 0

    def cuentas(self):
        self.listados += 1
        return list(self._cuentas)

    def ejecutar(self, slug, datos, cuenta=None):
        self.llamadas.append((slug, dict(datos), cuenta))
        if slug in self.falla:
            raise RuntimeError(f"{slug} caído")
        if slug == "GMAIL_FETCH_EMAILS":
            return {"messages": self.correos}
        if slug == "GOOGLECALENDAR_EVENTS_LIST":
            return {"items": self.eventos}
        raise AssertionError(f"el lector no debe llamar a {slug}")

    def fuentes(self):
        return lector.Fuentes(cuentas=self.cuentas, ejecutar=self.ejecutar)


def _pasada(raiz, composio, **kw):
    kw.setdefault("ahora", AHORA)
    return lector.pasada(raiz, composio.fuentes() if composio else None, **kw)


# --- sin nada que leer: calla y no gasta -------------------------------------------------


def test_sin_clave_de_composio_calla_sin_tocar_nada(tmp_path):
    r = _pasada(tmp_path, None)
    assert r["ok"] is True and r["estado"] == "sin_conexiones"
    assert list(tmp_path.iterdir()) == []


def test_con_clave_pero_sin_gmail_ni_calendar_conectados_calla_tras_una_sola_consulta(tmp_path):
    c = Composio(cuentas=[("todoist", "ca_t")])
    r = _pasada(tmp_path, c, extractor=pytest.fail)
    assert r["estado"] == "sin_conexiones" and c.listados == 1 and c.llamadas == []
    assert not (tmp_path / frentes.ESTADO).exists()


def test_fuentes_reales_sin_clave_no_construye_nada():
    assert lector.fuentes_reales({}) is None
    assert lector.fuentes_reales({"COMPOSIO_API_KEY": "  "}) is None


# --- la primera pasada: los últimos 30 días ------------------------------------------------


def test_la_primera_pasada_lee_los_ultimos_30_dias_de_cada_gmail_conectado(tmp_path):
    c = Composio(cuentas=[("gmail", "ca_1"), ("gmail", "ca_2")])
    _pasada(tmp_path, c)
    pedidas = [(d["query"], cuenta) for slug, d, cuenta in c.llamadas if slug == "GMAIL_FETCH_EMAILS"]
    hace_30 = int((AHORA - timedelta(days=30)).timestamp())
    assert sorted(cuenta for _, cuenta in pedidas) == ["ca_1", "ca_2"]
    assert all(q.startswith(f"after:{hace_30} ") for q, _ in pedidas)


def test_la_primera_pasada_pagina_hasta_un_tope_y_la_siguiente_sigue_desde_el_cursor(tmp_path):
    class Paginado(Composio):
        def ejecutar(self, slug, datos, cuenta=None):
            self.llamadas.append((slug, dict(datos), cuenta))
            if slug == "GMAIL_FETCH_EMAILS":
                n = sum(1 for s, *_ in self.llamadas if s == slug)
                m = correo(f"m{n}", f"h{n}", f"Asunto {n}", "¿Me confirmas la reunión?",
                           AHORA - timedelta(days=n))
                return {"messages": [m], "nextPageToken": f"p{n}"}
            return {"items": []}

    c = Paginado(cuentas=[("gmail", "ca_1")])
    _pasada(tmp_path, c)
    paginas = [d for s, d, _ in c.llamadas if s == "GMAIL_FETCH_EMAILS"]
    assert len(paginas) == lector.MAX_PAGINAS_PRIMERA
    assert "page_token" not in paginas[0] and paginas[1]["page_token"] == "p1"

    c.llamadas.clear()
    _pasada(tmp_path, c, ahora=AHORA + timedelta(minutes=20))
    siguientes = [d for s, d, _ in c.llamadas if s == "GMAIL_FETCH_EMAILS"]
    assert len(siguientes) == lector.MAX_PAGINAS
    # El cursor es el correo más nuevo que vio (hace un día), menos un margen de 2 minutos.
    desde = int((AHORA - timedelta(days=1) - timedelta(minutes=2)).timestamp())
    assert siguientes[0]["query"].startswith(f"after:{desde} ")


def test_una_cuenta_caida_no_avanza_su_cursor_ni_tumba_las_demas(tmp_path):
    c = Composio(falla={"GMAIL_FETCH_EMAILS"},
                 eventos=[invitacion("ev1", "Comida con Luis", AHORA + timedelta(days=2), AHORA - timedelta(hours=1))])
    r = _pasada(tmp_path, c)
    assert r["ok"] is True and any("correo:ca_gmail" in f for f in r["fallos"])
    estado = frentes.Almacen(tmp_path).cargar()
    assert estado.cursores["correo:ca_gmail"].momento is None
    assert "calendar:ev1" in estado.frentes


# --- lo que ve la app ----------------------------------------------------------------------


def test_la_invitacion_sin_contestar_sale_en_los_plazos_con_su_fuente(tmp_path):
    inicio = AHORA + timedelta(days=2)
    c = Composio(eventos=[invitacion("ev1", "Comida con Luis", inicio, AHORA - timedelta(hours=1))])
    _pasada(tmp_path, c)
    filas = [f for f in plazos_app.plazos(tmp_path, AHORA)["plazos"] if f["origen"] == "calendar"]
    assert [f["titulo"] for f in filas] == ["Comida con Luis"]
    assert filas[0]["plazo_confirmado"] is True and filas[0]["fecha"] == inicio.isoformat()


def test_el_calendario_se_lee_de_su_cuenta_y_mira_30_dias_adelante(tmp_path):
    c = Composio()
    _pasada(tmp_path, c)
    (slug, datos, cuenta), = [x for x in c.llamadas if x[0] == "GOOGLECALENDAR_EVENTS_LIST"]
    assert cuenta == "ca_cal" and datos["calendarId"] == "primary" and "updatedMin" not in datos
    assert datos["timeMax"] == (AHORA + timedelta(days=30)).isoformat()


def test_el_correo_que_pide_algo_va_a_la_bandeja_sin_repetirse(tmp_path):
    m = correo("m1", "hilo1", "Presupuesto", "Hola, ¿me confirmas si te va bien el jueves?",
               AHORA - timedelta(days=3))
    c = Composio(correos=[m])
    r = _pasada(tmp_path, c)
    assert r["bandeja"] == 1
    filas = eventos.Libro(tmp_path).abiertos()
    assert len(filas) == 1
    fila = filas[0]
    assert fila.grupo == "correo" and fila.origen == "lector" and fila.estado == "abierto"
    assert fila.contexto["pide_respuesta"] is True and fila.contexto["gmail_hilo"] == "hilo1"
    assert fila.contexto["cuenta"] == "ca_gmail" and "Ana" in fila.titulo

    # La pasada siguiente no trae nada nuevo: ni «×2» ni otro aviso.
    r = _pasada(tmp_path, c, ahora=AHORA + timedelta(minutes=20))
    assert r["bandeja"] == 0 and [f.veces for f in eventos.Libro(tmp_path).abiertos()] == [1]


def test_el_correo_contestado_se_resuelve_en_la_bandeja(tmp_path):
    pregunta = correo("m1", "hilo1", "Presupuesto", "¿Me confirmas el jueves?", AHORA - timedelta(days=3))
    c = Composio(correos=[pregunta])
    _pasada(tmp_path, c)
    respuesta = correo("m2", "hilo1", "Re: Presupuesto", "Sí, el jueves me va bien.",
                       AHORA + timedelta(minutes=5), de="Yo <yo@example.com>", etiquetas=("SENT",))
    c.correos = [respuesta]
    _pasada(tmp_path, c, ahora=AHORA + timedelta(minutes=20))
    assert [f.estado for f in eventos.Libro(tmp_path).recientes(limite=50, activos=False)] == ["resuelto"]


def test_lo_que_no_esta_claro_no_inunda_la_bandeja(tmp_path):
    """Sin modelo, lo ambiguo queda provisional y en cola: no es un aviso."""
    m = correo("m1", "hilo1", "Novedades del proyecto",
               "Te cuento cómo va todo esto, ha sido una semana larga y con muchos cambios.",
               AHORA - timedelta(days=2))
    r = _pasada(tmp_path, Composio(correos=[m]))
    assert r["bandeja"] == 0 and eventos.Libro(tmp_path).abiertos() == []
    assert r["informe"]["n1_pendientes"] == 1 and r["informe"]["llamadas_n1"] == 0


def test_avisa_a_la_app_solo_si_algo_cambio(tmp_path):
    from lasecre import bandeja_avisos

    m = correo("m1", "hilo1", "Presupuesto", "¿Me confirmas el jueves?", AHORA - timedelta(days=3))
    c = Composio(correos=[m])
    _pasada(tmp_path, c)
    version = bandeja_avisos.leer_cambio(tmp_path)["version"]
    assert version >= 1
    _pasada(tmp_path, c, ahora=AHORA + timedelta(minutes=20))
    assert bandeja_avisos.leer_cambio(tmp_path)["version"] == version


# --- el modelo: el de la instancia, con presupuesto y respetando «solo local» ------------


class Extractor:
    def __init__(self):
        self.lotes = []

    def clasificar(self, deltas, max_tokens_salida):
        self.lotes.append(list(deltas))
        return [frentes.Clasificacion(d.frente, "dueno", "contestar") for d in deltas]


def _ambiguo(n=1):
    return [correo(f"m{i}", f"h{i}", f"Novedades {i}",
                   "Te cuento cómo va todo esto, ha sido una semana larga y con muchos cambios.",
                   AHORA - timedelta(hours=i + 1)) for i in range(n)]


def test_con_modelo_lo_ambiguo_va_en_un_solo_lote_dentro_del_presupuesto(tmp_path):
    ext = Extractor()
    r = _pasada(tmp_path, Composio(correos=_ambiguo(3)), extractor=ext)
    assert len(ext.lotes) == 1 and len(ext.lotes[0]) == 3
    assert 0 < r["informe"]["n1_tokens"] <= frentes.PRESUPUESTO_N1


def test_el_presupuesto_del_dia_agotado_no_llama_al_modelo(tmp_path):
    ext = Extractor()
    _pasada(tmp_path, Composio(correos=_ambiguo(1)), extractor=ext, presupuesto_dia=10)
    assert ext.lotes == []


def _inst(tmp_path, **kw):
    return instancia.cambiar(tmp_path, **kw)


def test_el_modelo_del_lector_sale_de_instancia_toml(tmp_path):
    inst = _inst(tmp_path, modelo_proveedor="custom", modelo="qwen-local", modelo_url="http://127.0.0.1:8599/v1")
    m = modelo_fondo.para_el_lector(inst, {"SECRE_MODELO_CLAVE": "k"}, solo_local=False)
    assert (m.url, m.nombre, m.clave, m.en_la_nube) == ("http://127.0.0.1:8599/v1", "qwen-local", "k", False)


def test_sin_modelo_configurado_no_hay_modelo_del_lector(tmp_path):
    assert modelo_fondo.para_el_lector(None, {}, solo_local=False) is None
    assert modelo_fondo.para_el_lector(instancia.Instancia(), {}, solo_local=False) is None


def test_solo_local_no_deja_usar_un_modelo_de_la_nube(tmp_path):
    inst = _inst(tmp_path, modelo_proveedor="openrouter", modelo="algo/modelo", solo_local=True)
    env = {"OPENROUTER_API_KEY": "k"}
    assert modelo_fondo.para_el_lector(inst, env, solo_local=True) is None
    nube = modelo_fondo.para_el_lector(inst, env, solo_local=False)
    assert nube.en_la_nube and nube.url == "https://openrouter.ai/api/v1"


def test_un_proveedor_sin_api_compatible_o_sin_clave_no_tiene_modelo_de_fondo(tmp_path):
    codex = _inst(tmp_path, modelo_proveedor="openai-codex", modelo="gpt-6.2-sol")
    assert modelo_fondo.para_el_lector(codex, {}, solo_local=False) is None
    sin_clave = instancia.Instancia(modelo_proveedor="openrouter", modelo="x")
    assert modelo_fondo.para_el_lector(sin_clave, {}, solo_local=False) is None


def test_el_cliente_habla_openai_y_no_saca_la_clave_en_los_errores():
    vistos = []

    def post(url, cabeceras, cuerpo, tiempo):
        vistos.append((url, cabeceras, cuerpo))
        return {"choices": [{"message": {"content": "[]"}}]}

    m = modelo_fondo.ModeloFondo("http://127.0.0.1:8599/v1", "qwen", "secreta", en_la_nube=False)
    texto = modelo_fondo.responder(m, esfuerzo="low", post=post)([{"role": "user", "content": "hola"}])
    url, cabeceras, cuerpo = vistos[0]
    assert texto == "[]" and url == "http://127.0.0.1:8599/v1/chat/completions"
    assert cabeceras["Authorization"] == "Bearer secreta" and cuerpo["model"] == "qwen"
    assert cuerpo["chat_template_kwargs"] == {"reasoning_effort": "low"}

    nube = modelo_fondo.ModeloFondo("https://api.example/v1", "m", "secreta", en_la_nube=True)
    cuerpo_nube = []
    modelo_fondo.responder(nube, post=lambda u, c, b, t: cuerpo_nube.append(b) or
                           {"choices": [{"message": {"content": "ok"}}]})([])
    assert "chat_template_kwargs" not in cuerpo_nube[0]

    def roto(url, cabeceras, cuerpo, tiempo):
        raise OSError(f"fallo con {cabeceras['Authorization']}")

    with pytest.raises(modelo_fondo.ModeloError) as error:
        modelo_fondo.responder(m, post=roto)([])
    assert "secreta" not in str(error.value)


# --- la orden ------------------------------------------------------------------------------


def test_la_orden_sin_composio_sale_con_0_y_una_linea_json(tmp_path, monkeypatch, capsys):
    perfil = tmp_path / "perfil"
    perfil.mkdir()
    monkeypatch.setenv("SECRE_PERFIL", str(perfil))
    monkeypatch.setenv("SECRETARIA_RAIZ_ESTADO", str(tmp_path / "estado"))
    monkeypatch.setenv("HOME", str(tmp_path))
    assert lector.main([]) == 0
    salida = json.loads(capsys.readouterr().out)
    assert salida == {"ok": True, "estado": "sin_conexiones"}


def test_la_orden_con_instancia_rota_no_lee_nada(tmp_path, monkeypatch, capsys):
    perfil, estado = tmp_path / "perfil", tmp_path / "estado"
    perfil.mkdir()
    estado.mkdir()
    (perfil / ".env").write_text("COMPOSIO_API_KEY=ak_x\n")
    (estado / instancia.FICHERO).write_text("[[roto")
    monkeypatch.setenv("SECRE_PERFIL", str(perfil))
    monkeypatch.setenv("SECRETARIA_RAIZ_ESTADO", str(estado))
    monkeypatch.setattr(lector, "fuentes_reales", lambda env: pytest.fail("no debe leer"))
    assert lector.main([]) == 0
    assert json.loads(capsys.readouterr().out)["estado"] == "instancia_rota"


def test_fuentes_reales_habla_con_composio_por_http_con_la_clave_del_proyecto(monkeypatch):
    """El camino de verdad, contra un Composio de mentira en loopback: sin la CLI ni `~/.composio`."""
    import http.server
    import threading

    vistas = []

    class Falso(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _json(self, datos):
            cuerpo = json.dumps(datos).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(cuerpo)))
            self.end_headers()
            self.wfile.write(cuerpo)

        def do_GET(self):
            vistas.append(("GET", self.path, self.headers.get("x-api-key"), None))
            self._json({"items": [{"id": "ca_g", "status": "ACTIVE", "user_id": "default",
                                   "toolkit": {"slug": "gmail"}}]})

        def do_POST(self):
            cuerpo = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            vistas.append(("POST", self.path, self.headers.get("x-api-key"), cuerpo))
            self._json({"successful": True, "data": {"messages": []}})

    servidor = http.server.HTTPServer(("127.0.0.1", 0), Falso)
    hilo = threading.Thread(target=servidor.serve_forever, daemon=True)
    hilo.start()
    try:
        monkeypatch.setenv("SECRE_COMPOSIO_URL", f"http://127.0.0.1:{servidor.server_port}")
        f = lector.fuentes_reales({"COMPOSIO_API_KEY": "ak_de_la_persona"})
        assert f.cuentas() == [("gmail", "ca_g")]
        assert f.ejecutar("GMAIL_FETCH_EMAILS", {"query": "x"}, "ca_g") == {"messages": []}
    finally:
        servidor.shutdown()
    assert all(clave == "ak_de_la_persona" for _, _, clave, _ in vistas)
    metodo, ruta, _, cuerpo = vistas[-1]
    assert (metodo, ruta) == ("POST", "/api/v3.1/tools/execute/GMAIL_FETCH_EMAILS")
    assert cuerpo["connected_account_id"] == "ca_g" and cuerpo["arguments"] == {"query": "x"}


def test_anthropic_tiene_modelo_de_fondo_y_habla_su_api_de_mensajes(tmp_path):
    inst = _inst(tmp_path, modelo_proveedor="anthropic", modelo="claude-opus-5-5")
    m = modelo_fondo.para_el_lector(inst, {"ANTHROPIC_API_KEY": "sk-falsa"}, solo_local=False)
    assert m.url == "https://api.anthropic.com/v1" and m.dialecto == "anthropic" and m.en_la_nube
    vistos = []

    def post(url, cabeceras, cuerpo, tiempo):
        vistos.append((url, cabeceras, cuerpo))
        return {"stop_reason": "end_turn",
                "content": [{"type": "thinking", "thinking": ""}, {"type": "text", "text": "[]"}]}

    texto = modelo_fondo.resumir(m, post=post)("eres el lector", "correos")
    url, cabeceras, cuerpo = vistos[0]
    assert texto == "[]"
    assert url == "https://api.anthropic.com/v1/messages"
    assert cabeceras["x-api-key"] == "sk-falsa" and "anthropic-version" in cabeceras
    assert "Authorization" not in cabeceras
    assert cuerpo["system"] == "eres el lector"
    assert cuerpo["messages"] == [{"role": "user", "content": "correos"}]
    assert cuerpo["model"] == "claude-opus-5-5" and cuerpo["max_tokens"] > 0


def test_anthropic_que_se_niega_es_un_error_sin_la_clave(tmp_path):
    m = modelo_fondo.ModeloFondo("https://api.anthropic.com/v1", "claude-opus-5-5", "sk-falsa",
                                 dialecto="anthropic")
    r = modelo_fondo.responder(m, post=lambda *a: {"stop_reason": "refusal", "content": []})
    with pytest.raises(modelo_fondo.ModeloError) as e:
        r([{"role": "user", "content": "x"}])
    assert "sk-falsa" not in str(e.value)
