"""El emisor de Telegram por Bot API. El token no aparece en ninguna parte."""
from __future__ import annotations

import json

import pytest

from lasecre.telegram import Telegram, TelegramError, TelegramNoConfigurado


class Transporte:
    """Captura la petición sin salir a la red."""

    def __init__(self, respuesta: dict | None = None, error: Exception | None = None):
        self.respuesta = respuesta if respuesta is not None else {"ok": True, "result": {}}
        self.error = error
        self.peticiones: list[tuple[str, bytes, dict[str, str]]] = []

    def __call__(self, url, cuerpo, cabeceras, timeout):
        self.peticiones.append((url, cuerpo, cabeceras))
        if self.error is not None:
            raise self.error
        return json.dumps(self.respuesta).encode()


@pytest.fixture
def transporte():
    return Transporte()


@pytest.fixture
def bot(transporte):
    return Telegram("123456:ABCDEF", "42", transporte=transporte)


def test_enviar_llama_a_sendmessage_con_el_chat_y_el_texto(bot, transporte):
    assert bot.enviar("Raco pide 2FA.") is True
    url, cuerpo, _cab = transporte.peticiones[0]
    assert url.endswith("/sendMessage")
    assert json.loads(cuerpo) == {
        "chat_id": "42",
        "text": "Raco pide 2FA.",
        "disable_web_page_preview": True,
    }


def test_el_token_va_en_la_url_y_en_ningun_otro_sitio(bot, transporte):
    bot.enviar("hola")
    url, cuerpo, _cab = transporte.peticiones[0]
    assert "123456:ABCDEF" in url
    assert b"123456:ABCDEF" not in cuerpo
    assert "123456:ABCDEF" not in repr(bot)
    assert "123456:ABCDEF" not in str(bot)


def test_un_error_de_red_no_cita_la_url_con_el_token():
    transporte = Transporte(error=OSError("connection refused a 123456:ABCDEF"))
    bot = Telegram("123456:ABCDEF", "42", transporte=transporte)
    with pytest.raises(TelegramError) as exc:
        bot.enviar("hola")
    assert "123456:ABCDEF" not in str(exc.value)


def test_una_respuesta_no_ok_es_un_error_sin_token():
    transporte = Transporte({"ok": False, "description": "chat not found"})
    bot = Telegram("123456:ABCDEF", "42", transporte=transporte)
    with pytest.raises(TelegramError) as exc:
        bot.enviar("hola")
    assert "chat not found" in str(exc.value)
    assert "123456:ABCDEF" not in str(exc.value)


def test_enviar_foto_va_como_multipart_con_el_png_dentro(bot, transporte):
    png = b"\x89PNG\r\n\x1a\nlo que sea"
    bot.enviar_foto(png, "captura de Raco", nombre="raco.png")
    url, cuerpo, cabeceras = transporte.peticiones[0]
    assert url.endswith("/sendPhoto")
    assert cabeceras["Content-Type"].startswith("multipart/form-data; boundary=")
    assert png in cuerpo
    assert b'name="caption"' in cuerpo
    assert b'filename="raco.png"' in cuerpo
    assert b'name="chat_id"' in cuerpo


def test_el_multipart_cierra_con_el_delimitador_final(bot, transporte):
    bot.enviar_foto(b"png", "pie")
    _url, cuerpo, cabeceras = transporte.peticiones[0]
    frontera = cabeceras["Content-Type"].split("boundary=")[1].encode()
    assert cuerpo.endswith(b"--" + frontera + b"--\r\n")


def test_sin_token_o_sin_chat_no_se_construye():
    with pytest.raises(TelegramNoConfigurado):
        Telegram("", "42")
    with pytest.raises(TelegramNoConfigurado):
        Telegram("123:ABC", "")


def test_desde_entorno_lee_las_dos_claves(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:ABC")
    monkeypatch.setenv("TELEGRAM_HOME_CHANNEL", "42")
    assert Telegram.desde_entorno() is not None


def test_desde_entorno_devuelve_none_si_falta_algo(monkeypatch):
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.setenv("TELEGRAM_HOME_CHANNEL", "42")
    assert Telegram.desde_entorno() is None


def test_desde_entorno_lee_el_env_del_perfil_si_no_esta_en_el_proceso(tmp_path, monkeypatch):
    # TELEGRAM_BOT_TOKEN está en _ALWAYS_STRIP_KEYS de Hermes: se borra del
    # entorno de todo subproceso, incluido `codex app-server`. El fichero es
    # el único sitio del que el servidor MCP lo puede leer.
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.delenv("TELEGRAM_HOME_CHANNEL", raising=False)
    env = tmp_path / ".env"
    env.write_text(
        "# comentario\nTELEGRAM_BOT_TOKEN=123:ABC\nTELEGRAM_HOME_CHANNEL='42'\n"
    )
    bot = Telegram.desde_entorno(env_perfil=env)
    assert bot is not None
    assert bot.chat_id == "42"


def test_el_env_del_perfil_no_pisa_lo_que_ya_hay_en_el_proceso(tmp_path, monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "vivo:TOKEN")
    monkeypatch.setenv("TELEGRAM_HOME_CHANNEL", "99")
    env = tmp_path / ".env"
    env.write_text("TELEGRAM_BOT_TOKEN=fichero:TOKEN\nTELEGRAM_HOME_CHANNEL=42\n")
    assert Telegram.desde_entorno(env_perfil=env).chat_id == "99"


# --- mensaje de estado (narración) ----------------------------------------


def test_enviar_estado_es_silencioso_y_devuelve_el_id():
    transporte = Transporte({"ok": True, "result": {"message_id": 77}})
    bot = Telegram("123456:ABCDEF", "42", transporte=transporte)
    assert bot.enviar_estado("miro tu correo…") == 77
    url, cuerpo, _ = transporte.peticiones[0]
    assert url.endswith("/sendMessage")
    datos = json.loads(cuerpo)
    assert datos == {
        "chat_id": "42",
        "text": "miro tu correo…",
        "disable_notification": True,
        "disable_web_page_preview": True,
    }


def test_editar_y_borrar_estado_apuntan_al_mensaje(bot, transporte):
    bot.editar_estado(77, "leo los PDFs…")
    bot.borrar_estado(77)
    (url_e, cuerpo_e, _), (url_b, cuerpo_b, _) = transporte.peticiones
    assert url_e.endswith("/editMessageText")
    assert json.loads(cuerpo_e) == {"chat_id": "42", "message_id": 77, "text": "leo los PDFs…",
                                    "disable_web_page_preview": True}
    assert url_b.endswith("/deleteMessage")
    assert json.loads(cuerpo_b) == {"chat_id": "42", "message_id": 77}


def test_el_rastro_va_en_html_si_se_pide():
    """Fase E: la cita plegable solo existe en HTML."""
    transporte = Transporte({"ok": True, "result": {"message_id": 77}})
    bot = Telegram("123456:ABCDEF", "42", transporte=transporte)
    bot.enviar_estado("<b>x</b>", html=True)
    bot.editar_estado(77, "<blockquote expandable>x</blockquote>", html=True)
    assert [json.loads(c)["parse_mode"] for _u, c, _ in transporte.peticiones] == ["HTML", "HTML"]


def test_escribiendo_manda_la_accion_typing_en_su_tema(transporte):
    bot = Telegram("123456:ABCDEF", "42", transporte=transporte, hilo=9)
    bot.escribiendo()
    url, cuerpo, _ = transporte.peticiones[0]
    assert url.endswith("/sendChatAction")
    assert json.loads(cuerpo) == {"chat_id": "42", "action": "typing", "message_thread_id": 9}


def test_enviar_estado_sin_id_en_la_respuesta_es_un_error():
    bot = Telegram("123456:ABCDEF", "42", transporte=Transporte({"ok": True, "result": {}}))
    with pytest.raises(TelegramError):
        bot.enviar_estado("x")


def test_crear_tema_devuelve_el_hilo():
    transporte = Transporte({"ok": True, "result": {"message_thread_id": 17, "name": "🛠 Técnico"}})
    bot = Telegram("123456:ABCDEF", "-1001", transporte=transporte)
    assert bot.crear_tema("🛠 Técnico") == 17
    url, cuerpo, _cab = transporte.peticiones[0]
    assert url.endswith("/createForumTopic")
    assert json.loads(cuerpo) == {"chat_id": "-1001", "name": "🛠 Técnico"}


# --- temas, foto de progreso y API alternativa ----------------------------------


def test_con_hilo_todo_va_al_tema():
    transporte = Transporte({"ok": True, "result": {"message_id": 5}})
    bot = Telegram("123456:ABCDEF", "42", transporte=transporte, hilo=11)
    bot.enviar("hola")
    bot.enviar_estado("paso")
    assert json.loads(transporte.peticiones[0][1])["message_thread_id"] == 11
    assert json.loads(transporte.peticiones[1][1])["message_thread_id"] == 11


def test_la_foto_lleva_el_tema_y_puede_ir_callada():
    transporte = Transporte({"ok": True, "result": {"message_id": 77}})
    bot = Telegram("123456:ABCDEF", "42", transporte=transporte, hilo=11)
    assert bot.enviar_foto(b"\x89PNG", "paso 1", silenciosa=True) == 77
    cuerpo = transporte.peticiones[0][1]
    assert b'name="message_thread_id"\r\n\r\n11' in cuerpo
    assert b'name="disable_notification"\r\n\r\ntrue' in cuerpo


def test_editar_foto_cambia_la_imagen_del_mismo_mensaje(bot, transporte):
    bot.editar_foto(77, b"\x89PNGnuevo", "paso 2")
    url, cuerpo, cabeceras = transporte.peticiones[0]
    assert url.endswith("/editMessageMedia")
    assert cabeceras["Content-Type"].startswith("multipart/form-data")
    assert b'name="message_id"\r\n\r\n77' in cuerpo
    medio = cuerpo.split(b'name="media"\r\n\r\n')[1].split(b"\r\n")[0]
    assert json.loads(medio) == {"type": "photo", "media": "attach://foto", "caption": "paso 2"}
    assert b"\x89PNGnuevo" in cuerpo


def test_la_api_se_puede_apuntar_a_un_servidor_local(monkeypatch, transporte):
    # Para probar sin que nada llegue al Telegram de verdad.
    monkeypatch.setenv("SECRETARIA_TELEGRAM_API", "http://127.0.0.1:9")
    Telegram("123456:ABCDEF", "42", transporte=transporte).enviar("x")
    assert transporte.peticiones[0][0].startswith("http://127.0.0.1:9/bot")


def test_una_api_alternativa_que_no_es_local_se_ignora(monkeypatch, transporte):
    # Si alguien pone una URL de fuera, el token no se va con ella.
    monkeypatch.setenv("SECRETARIA_TELEGRAM_API", "https://ejemplo.com")
    Telegram("123456:ABCDEF", "42", transporte=transporte).enviar("x")
    assert transporte.peticiones[0][0].startswith("https://api.telegram.org/bot")


def test_por_defecto_va_a_la_bot_api_de_telegram(bot, transporte, monkeypatch):
    monkeypatch.delenv("SECRETARIA_TELEGRAM_API", raising=False)
    bot.enviar("hola")
    assert transporte.peticiones[0][0].startswith("https://api.telegram.org/bot")


def test_secretaria_telegram_api_desvia_todo_a_un_telegram_de_pruebas(bot, transporte, monkeypatch):
    """El benchmark difícil corre la secre contra un Telegram falso local: ninguna
    solicitud de 2FA o aprobación de una copia puede llegar al chat real."""
    monkeypatch.setenv("SECRETARIA_TELEGRAM_API", "http://127.0.0.1:9/tg/")
    bot.enviar("hola")
    bot.enviar_foto(b"png", "pie")
    urls = [p[0] for p in transporte.peticiones]
    assert urls == ["http://127.0.0.1:9/tg/bot123456:ABCDEF/sendMessage",
                    "http://127.0.0.1:9/tg/bot123456:ABCDEF/sendPhoto"]


# --- tarjetas (plan-secre-una, fase 2) --------------------------------------------


TECLADO = {"inline_keyboard": [[{"text": "Abrir", "url": "https://ejemplo.test/a"}]]}


def test_enviar_tarjeta_va_en_html_con_teclado_y_devuelve_el_id():
    transporte = Transporte({"ok": True, "result": {"message_id": 88}})
    bot = Telegram("123456:ABCDEF", "42", transporte=transporte)
    assert bot.enviar_tarjeta("📬 <b>Correo</b> · x", TECLADO, silencioso=False) == 88
    url, cuerpo, _ = transporte.peticiones[0]
    assert url.endswith("/sendMessage")
    assert json.loads(cuerpo) == {
        "chat_id": "42",
        "text": "📬 <b>Correo</b> · x",
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
        "reply_markup": TECLADO,
    }


def test_una_tarjeta_silenciosa_y_sin_teclado():
    transporte = Transporte({"ok": True, "result": {"message_id": 88}})
    bot = Telegram("123456:ABCDEF", "42", transporte=transporte, hilo=11)
    bot.enviar_tarjeta("x", None, silencioso=True)
    datos = json.loads(transporte.peticiones[0][1])
    assert datos["disable_notification"] is True
    assert datos["message_thread_id"] == 11
    assert "reply_markup" not in datos


def test_una_tarjeta_en_texto_plano_no_lleva_parse_mode():
    transporte = Transporte({"ok": True, "result": {"message_id": 88}})
    bot = Telegram("123456:ABCDEF", "42", transporte=transporte)
    bot.enviar_tarjeta("x < y", None, silencioso=False, html=False)
    assert "parse_mode" not in json.loads(transporte.peticiones[0][1])


def test_enviar_tarjeta_sin_id_es_un_error():
    bot = Telegram("123456:ABCDEF", "42", transporte=Transporte({"ok": True, "result": {}}))
    with pytest.raises(TelegramError):
        bot.enviar_tarjeta("x", None, silencioso=False)


def test_editar_tarjeta_cambia_texto_y_teclado():
    transporte = Transporte({"ok": True, "result": {"message_id": 88}})
    bot = Telegram("123456:ABCDEF", "42", transporte=transporte)
    bot.editar_tarjeta(88, "⚙️ <b>Sistema</b> · x ×2", TECLADO)
    url, cuerpo, _ = transporte.peticiones[0]
    assert url.endswith("/editMessageText")
    assert json.loads(cuerpo) == {
        "chat_id": "42",
        "message_id": 88,
        "text": "⚙️ <b>Sistema</b> · x ×2",
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
        "reply_markup": TECLADO,
    }


def test_editar_tarjeta_sin_teclado_lo_quita():
    transporte = Transporte({"ok": True, "result": True})
    bot = Telegram("123456:ABCDEF", "42", transporte=transporte)
    bot.editar_tarjeta(88, "x", None)
    assert json.loads(transporte.peticiones[0][1])["reply_markup"] == {"inline_keyboard": []}


def test_editar_sin_cambios_no_es_un_error():
    transporte = Transporte({"ok": False, "description": "Bad Request: message is not modified"})
    Telegram("123456:ABCDEF", "42", transporte=transporte).editar_tarjeta(88, "x", None)


@pytest.mark.parametrize("metodo", ["enviar_tarjeta", "editar_tarjeta"])
def test_el_token_nunca_aparece_en_un_error_de_tarjeta(metodo):
    token = "123456:ABCDEF"
    for transporte in (Transporte(error=OSError(f"fallo en /bot{token}/sendMessage")),
                       Transporte({"ok": False, "description": f"token {token} malo"})):
        bot = Telegram(token, "42", transporte=transporte)
        args = ("x", None, False) if metodo == "enviar_tarjeta" else (1, "x", None)
        with pytest.raises(TelegramError) as exc:
            getattr(bot, metodo)(*args)
        assert token not in str(exc.value) and token not in repr(exc.value)
        # Nada que encadene la excepción original, que cita la URL.
        assert exc.value.__cause__ is None
        assert exc.value.__context__ is None or exc.value.__suppress_context__


def test_una_descripcion_con_el_token_se_tapa():
    transporte = Transporte({"ok": False, "description": "bot123456:ABCDEF no existe"})
    with pytest.raises(TelegramError) as exc:
        Telegram("123456:ABCDEF", "42", transporte=transporte).enviar("x")
    assert "123456:ABCDEF" not in str(exc.value) and "<oculto>" in str(exc.value)


def _http_400(descripcion: str):
    import io
    import urllib.error

    cuerpo = json.dumps({"ok": False, "error_code": 400, "description": descripcion}).encode()
    return urllib.error.HTTPError("https://api.telegram.org/bot123456:ABCDEF/sendMessage", 400,
                                  "Bad Request", {}, io.BytesIO(cuerpo))


def test_un_400_de_telegram_trae_su_descripcion_sin_el_token():
    """Telegram contesta «can't parse entities» con un HTTP 400: el motivo tiene
    que llegar para poder reenviar en plano, y sin la URL del token."""
    transporte = Transporte(error=_http_400("Bad Request: can't parse entities: bot123456:ABCDEF"))
    with pytest.raises(TelegramError) as exc:
        Telegram("123456:ABCDEF", "42", transporte=transporte).enviar_tarjeta("<b>x", None)
    assert "can't parse entities" in str(exc.value)
    assert "HTTP 400" in str(exc.value)
    assert "123456:ABCDEF" not in str(exc.value) and exc.value.__cause__ is None


def test_editar_sin_cambios_con_un_400_tampoco_es_un_error():
    transporte = Transporte(error=_http_400("Bad Request: message is not modified: specified new"
                                            " message content and reply markup are exactly the same"))
    Telegram("123456:ABCDEF", "42", transporte=transporte).editar_tarjeta(88, "x", None)


# --- fase 6: el panel fijado y los botones de siguiente paso ----------------------------


def test_fijar_no_avisa_y_desfijar_suelta_ese_mensaje():
    transporte = Transporte({"ok": True, "result": True})
    bot = Telegram("123456:ABCDEF", "42", transporte=transporte)
    bot.fijar(88)
    bot.desfijar(88)
    (url1, cuerpo1, _), (url2, cuerpo2, _) = transporte.peticiones
    assert url1.endswith("/pinChatMessage")
    assert json.loads(cuerpo1) == {"chat_id": "42", "message_id": 88, "disable_notification": True}
    assert url2.endswith("/unpinChatMessage")
    assert json.loads(cuerpo2) == {"chat_id": "42", "message_id": 88}


def test_desfijar_un_mensaje_que_ya_no_esta_fijado_no_es_un_error():
    transporte = Transporte({"ok": False, "description": "Bad Request: message is not pinned"})
    Telegram("123456:ABCDEF", "42", transporte=transporte).desfijar(88)


def test_poner_teclado_cambia_solo_los_botones():
    transporte = Transporte({"ok": True, "result": True})
    Telegram("123456:ABCDEF", "42", transporte=transporte).poner_teclado(88, TECLADO)
    url, cuerpo, _ = transporte.peticiones[0]
    assert url.endswith("/editMessageReplyMarkup")
    assert json.loads(cuerpo) == {"chat_id": "42", "message_id": 88, "reply_markup": TECLADO}


@pytest.mark.parametrize("metodo", ["fijar", "desfijar", "poner_teclado"])
def test_el_token_nunca_aparece_al_fijar_ni_al_poner_botones(metodo):
    token = "123456:ABCDEF"
    bot = Telegram(token, "42", transporte=Transporte(error=OSError(f"/bot{token}/x")))
    with pytest.raises(TelegramError) as exc:
        getattr(bot, metodo)(*((1, TECLADO) if metodo == "poner_teclado" else (1,)))
    assert token not in str(exc.value)


# --- el usuario del bot para «Hablar con la secre» (plan-secre-bark) ---------------


def test_usuario_del_bot_sale_de_getme_y_se_cachea(tmp_path):
    from lasecre.telegram import usuario_del_bot

    env = tmp_path / ".env"
    env.write_text("TELEGRAM_BOT_TOKEN=123:abc\n")
    llamadas = []

    def transporte(url, cuerpo, cabeceras, timeout):
        llamadas.append(url)
        return b'{"ok": true, "result": {"username": "secre_prueba_bot"}}'

    assert usuario_del_bot(tmp_path, env, transporte) == "secre_prueba_bot"
    assert usuario_del_bot(tmp_path, env, transporte) == "secre_prueba_bot"
    assert len(llamadas) == 1 and llamadas[0].endswith("/getMe")
    assert "123:abc" not in (tmp_path / "telegram-bot.json").read_text()


def test_usuario_del_bot_sin_token_o_sin_red_es_vacio(tmp_path):
    from lasecre.telegram import usuario_del_bot

    assert usuario_del_bot(tmp_path, tmp_path / "no.env") == ""
    env = tmp_path / ".env"
    env.write_text("TELEGRAM_BOT_TOKEN=123:abc\n")

    def caido(*_a):
        raise OSError("sin red")

    assert usuario_del_bot(tmp_path, env, caido) == ""
