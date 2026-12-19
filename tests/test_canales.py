"""`CanalAvisos`: un aviso, cuatro maneras de que llegue al móvil.

Telegram por defecto (sin nada más que el bot), Bark cifrado como hasta ahora,
y ntfy o un webhook para quien se los aloja. Lo que se fija aquí:

- `CanalBark` es exactamente `bark.Bark`: mismo cifrado y mismo JSON.
- Los canales sin cifrado de punta a punta (ntfy, webhook) nunca llevan un
  código: lo rechazan y el repartidor lo manda por Telegram, como siempre.
- La factoría cae a Telegram si el canal pedido no está configurado.
- `Repartidor` sigue usando Bark si nadie pide otro canal.
"""

from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from lasecre import avisos, bark, canales
from lasecre.canales import (
    CanalAvisos,
    CanalBark,
    CanalError,
    CanalNtfy,
    CanalTelegram,
    CanalWebhook,
    SinConfigurar,
    construir_canal_avisos,
)
from lasecre.eventos import Evento
from tests.bark_falso import CLAVE, BarkFalso
from tests.test_avisos import CanalFalso

TOKEN = "tk_de_prueba_que_no_sale"
AVISO = {
    "title": "CI rojo en demo (main)",
    "subtitle": "CI",
    "markdown": "falla «test» en main\n\n[Abrir en GitHub](https://example.test/run/1)",
    "group": "ci",
    "level": "timeSensitive",
    "url": "https://example.test/run/1",
    "id": "s0123456789abcdef0123",
}


class Post:
    """El HTTP de mentira de ntfy y webhook: apunta y contesta `estado`."""

    def __init__(self, estado: int = 200) -> None:
        self.estado = estado
        self.llamadas: list[dict] = []

    def __call__(self, url: str, cuerpo: bytes, cabeceras: dict[str, str]) -> int:
        self.llamadas.append({"url": url, "json": json.loads(cuerpo), "cabeceras": dict(cabeceras)})
        return self.estado


class ServidorHttp:
    """Un servidor de verdad en 127.0.0.1 que apunta cada POST."""

    def __init__(self, estado: int = 200) -> None:
        self.recibidos: list[dict] = []
        falso = self

        class Manejador(BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802
                largo = int(self.headers.get("Content-Length") or 0)
                falso.recibidos.append({"ruta": self.path, "cabeceras": dict(self.headers),
                                        "json": json.loads(self.rfile.read(largo) or b"{}")})
                datos = b'{"id":"x"}'
                self.send_response(estado)
                self.send_header("Content-Length", str(len(datos)))
                self.end_headers()
                self.wfile.write(datos)

            def log_message(self, *_args) -> None:
                pass

        self.servidor = ThreadingHTTPServer(("127.0.0.1", 0), Manejador)
        self.base = f"http://127.0.0.1:{self.servidor.server_address[1]}"
        threading.Thread(target=self.servidor.serve_forever,
                         kwargs={"poll_interval": 0.02}, daemon=True).start()

    def cerrar(self) -> None:
        self.servidor.shutdown()
        self.servidor.server_close()


@pytest.fixture
def servidor_bark():
    falso = BarkFalso()
    yield falso
    falso.cerrar()


@pytest.fixture
def servidor_http():
    falso = ServidorHttp()
    yield falso
    falso.cerrar()


# --- la interfaz ---------------------------------------------------------------------


def test_los_cuatro_canales_cumplen_la_interfaz():
    for canal in (CanalTelegram(CanalFalso()), CanalBark(), CanalNtfy("https://ntfy.example.test/t"),
                  CanalWebhook("https://hooks.example.test/x")):
        assert isinstance(canal, CanalAvisos)
        assert canal.nombre in canales.TIPOS


def test_un_fallo_de_canal_es_un_fallo_de_bark_para_el_repartidor():
    """`Repartidor` captura `bark.BarkError`: cualquier canal le vale sin cambiarlo."""
    assert issubclass(CanalError, bark.BarkError)
    assert issubclass(SinConfigurar, CanalError)


# --- Bark: el de siempre -------------------------------------------------------------


def test_canal_bark_manda_lo_mismo_que_bark(servidor_bark):
    config = bark.Config(servidor_bark.url, CLAVE, "iv-fijo-16-chars")
    CanalBark(bark.Bark(config)).enviar(AVISO)
    bark.Bark(config).enviar(AVISO)
    directo, envuelto = servidor_bark.recibidos
    assert envuelto == directo  # mismo iv: mismo ciphertext byte a byte
    [visto, _] = servidor_bark.descifrados()
    assert "ciphertext" in directo and "title" not in directo
    assert visto["title"] == AVISO["title"] and visto["id"] == AVISO["id"]


def test_canal_bark_borra_como_bark(servidor_bark):
    CanalBark(bark.Bark(bark.Config(servidor_bark.url, CLAVE))).borrar("s1")
    assert servidor_bark.recibidos == [{"id": "s1", "delete": "1"}]


def test_canal_bark_sin_clave_no_esta_disponible_ni_manda(servidor_bark):
    canal = CanalBark(bark.Bark(bark.Config(servidor_bark.url, "")))
    assert canal.disponible is False
    with pytest.raises(bark.SinClave):
        canal.enviar(AVISO)
    assert servidor_bark.recibidos == []


def test_canal_bark_con_bark_caido_lanza_barkerror(servidor_bark):
    servidor_bark.caido = True
    with pytest.raises(bark.BarkError):
        CanalBark(bark.Bark(bark.Config(servidor_bark.url, CLAVE))).enviar(AVISO)


# --- Telegram: el de por defecto -----------------------------------------------------


def test_canal_telegram_manda_titulo_cuerpo_y_enlace_por_el_canal_existente():
    falso = CanalFalso()
    CanalTelegram(falso, destino="telegram:777").enviar(AVISO)
    [envio] = falso.envios
    assert envio["destino"] == "telegram:777"
    assert envio["texto"].splitlines()[0] == AVISO["title"]
    assert "falla «test» en main" in envio["texto"]
    assert AVISO["url"] in envio["texto"]
    assert envio["silencioso"] is False and envio["teclado"] is None


def test_canal_telegram_lo_pasivo_sale_en_silencio():
    falso = CanalFalso()
    CanalTelegram(falso).enviar({**AVISO, "level": "passive"})
    assert falso.envios[0]["silencioso"] is True


def test_canal_telegram_un_repetido_edita_y_un_borrado_borra():
    falso = CanalFalso()
    canal = CanalTelegram(falso)
    canal.enviar(AVISO)
    canal.enviar({**AVISO, "title": "CI rojo en demo (main) ×2"})
    assert len(falso.envios) == 1
    assert falso.ediciones[0]["id"] == falso.envios[0]["id"]
    assert falso.ediciones[0]["texto"].startswith("CI rojo en demo (main) ×2")
    canal.borrar(AVISO["id"])
    assert falso.borrados == [falso.envios[0]["id"]]
    canal.borrar("desconocido")  # de otro proceso: no hay nada que borrar
    assert falso.borrados == [falso.envios[0]["id"]]


def test_canal_telegram_acepta_un_callback_de_texto():
    textos = []
    canal = CanalTelegram(textos.append)
    assert canal.disponible
    canal.enviar({"title": "Hola", "body": "cuerpo"})
    assert textos == ["Hola\ncuerpo"]


def test_canal_telegram_un_fallo_es_canalerror_sin_el_texto():
    with pytest.raises(CanalError) as error:
        CanalTelegram(CanalFalso(falla=True)).enviar(AVISO)
    assert AVISO["title"] not in str(error.value)


def test_canal_telegram_lleva_el_codigo_como_hasta_ahora():
    """Es el respaldo de siempre de los códigos (Bot API directa, sin espejo)."""
    falso = CanalFalso()
    CanalTelegram(falso).enviar({"title": "Código de acceso", "copy": "481516"})
    assert "481516" in falso.envios[0]["texto"]


def test_canal_telegram_sin_canal_mira_el_bot_del_perfil(tmp_path, monkeypatch):
    for nombre in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_HOME_CHANNEL"):
        monkeypatch.delenv(nombre, raising=False)
    monkeypatch.setenv("SECRETARIA_ENV_PERFIL", str(tmp_path / "no-existe.env"))
    assert CanalTelegram().disponible is False
    env = tmp_path / ".env"
    env.write_text("TELEGRAM_BOT_TOKEN=123:abc\nTELEGRAM_HOME_CHANNEL=-100123\n")
    monkeypatch.setenv("SECRETARIA_ENV_PERFIL", str(env))
    assert CanalTelegram().disponible is True


# --- ntfy ----------------------------------------------------------------------------


def test_ntfy_publica_en_json_en_la_raiz_con_el_tema():
    post = Post()
    CanalNtfy("https://ntfy.example.test/avisos-secre", token=TOKEN, post=post).enviar(AVISO)
    [llamada] = post.llamadas
    assert llamada["url"] == "https://ntfy.example.test/"
    assert llamada["json"] == {
        "topic": "avisos-secre",
        "title": "CI rojo en demo (main)",
        "message": AVISO["markdown"],
        "markdown": True,
        "priority": 4,
        "tags": ["ci"],
        "click": AVISO["url"],
    }
    assert llamada["cabeceras"]["Authorization"] == f"Bearer {TOKEN}"
    assert llamada["cabeceras"]["Content-Type"].startswith("application/json")


def test_ntfy_respeta_una_ruta_base_y_sin_token_no_manda_authorization():
    post = Post()
    CanalNtfy("https://example.test/ntfy/tema_1", post=post).enviar(
        {"title": "Hola", "body": "texto llano", "level": "passive"})
    [llamada] = post.llamadas
    assert llamada["url"] == "https://example.test/ntfy/"
    assert llamada["json"] == {"topic": "tema_1", "title": "Hola", "message": "texto llano",
                               "priority": 2}
    assert "Authorization" not in llamada["cabeceras"]


@pytest.mark.parametrize("nivel, prioridad", [
    ("passive", 2), ("active", 3), ("timeSensitive", 4), ("critical", 5), ("", 3), ("raro", 3)])
def test_ntfy_traduce_el_nivel_de_bark_a_su_prioridad(nivel, prioridad):
    post = Post()
    CanalNtfy("https://ntfy.example.test/t", post=post).enviar({"title": "x", "level": nivel})
    assert post.llamadas[0]["json"]["priority"] == prioridad


def test_ntfy_nunca_lleva_un_codigo():
    post = Post()
    with pytest.raises(CanalError):
        CanalNtfy("https://ntfy.example.test/t", post=post).enviar({**AVISO, "copy": "481516"})
    assert post.llamadas == []


def test_ntfy_un_error_http_no_lleva_ni_token_ni_cuerpo():
    with pytest.raises(CanalError) as error:
        CanalNtfy("https://ntfy.example.test/t", token=TOKEN, post=Post(500)).enviar(AVISO)
    assert "500" in str(error.value)
    assert TOKEN not in str(error.value) and AVISO["title"] not in str(error.value)


@pytest.mark.parametrize("url", ["", "ntfy.example.test/t", "ftp://ntfy.example.test/t",
                                 "https://ntfy.example.test/", "https://ntfy.example.test/a b"])
def test_ntfy_mal_configurado_no_esta_disponible(url):
    canal = CanalNtfy(url, post=Post())
    assert canal.disponible is False
    with pytest.raises(SinConfigurar):
        canal.enviar(AVISO)


def test_ntfy_borrar_no_hace_nada():
    post = Post()
    CanalNtfy("https://ntfy.example.test/t", post=post).borrar("s1")
    assert post.llamadas == []


def test_ntfy_por_http_de_verdad(servidor_http):
    CanalNtfy(f"{servidor_http.base}/mi-tema", token=TOKEN).enviar(AVISO)
    [recibido] = servidor_http.recibidos
    assert recibido["ruta"] == "/"
    assert recibido["json"]["topic"] == "mi-tema"
    assert recibido["json"]["title"] == AVISO["title"]
    assert recibido["cabeceras"]["Authorization"] == f"Bearer {TOKEN}"


def test_ntfy_sin_servidor_es_canalerror():
    with pytest.raises(CanalError):
        CanalNtfy("http://127.0.0.1:9/t").enviar(AVISO)


# --- webhook -------------------------------------------------------------------------


def test_webhook_manda_un_json_generico_a_su_url():
    post = Post(204)
    CanalWebhook("https://hooks.example.test/secre?x=1", token=TOKEN, post=post).enviar(AVISO)
    [llamada] = post.llamadas
    assert llamada["url"] == "https://hooks.example.test/secre?x=1"
    assert llamada["json"] == {
        "evento": "aviso", "id": AVISO["id"], "titulo": AVISO["title"],
        "subtitulo": "CI", "cuerpo": AVISO["markdown"], "markdown": True, "grupo": "ci",
        "nivel": "timeSensitive", "url": AVISO["url"],
    }
    assert llamada["cabeceras"]["Authorization"] == f"Bearer {TOKEN}"


def test_webhook_borrar_manda_el_borrado():
    post = Post()
    CanalWebhook("https://hooks.example.test/secre", post=post).borrar("s1")
    assert post.llamadas[0]["json"] == {"evento": "borrado", "id": "s1"}


def test_webhook_nunca_lleva_un_codigo_y_falla_con_un_no_2xx():
    post = Post()
    with pytest.raises(CanalError):
        CanalWebhook("https://hooks.example.test/x", post=post).enviar({"title": "c", "copy": "1234"})
    assert post.llamadas == []
    with pytest.raises(CanalError):
        CanalWebhook("https://hooks.example.test/x", post=Post(302)).enviar(AVISO)
    assert CanalWebhook("hooks.example.test/x").disponible is False


# --- factoría ------------------------------------------------------------------------


def test_por_defecto_es_telegram():
    canal = construir_canal_avisos(entorno={}, telegram=CanalFalso())
    assert isinstance(canal, CanalTelegram) and canal.motivo == ""


@pytest.mark.parametrize("tipo, entorno, esperado", [
    ("ntfy", {"SECRETARIA_NTFY_URL": "https://ntfy.example.test/t"}, CanalNtfy),
    ("webhook", {"SECRETARIA_WEBHOOK_URL": "https://hooks.example.test/x"}, CanalWebhook),
    ("NTFY ", {"SECRETARIA_NTFY_URL": "https://ntfy.example.test/t"}, CanalNtfy),
])
def test_la_factoria_construye_el_canal_pedido(tipo, entorno, esperado):
    assert isinstance(construir_canal_avisos(tipo, entorno=entorno), esperado)


def test_la_factoria_lee_el_tipo_y_el_token_del_entorno():
    post = Post()
    canal = construir_canal_avisos(entorno={"SECRETARIA_CANAL_AVISOS": "ntfy",
                                            "SECRETARIA_NTFY_URL": "https://ntfy.example.test/t",
                                            "SECRETARIA_NTFY_TOKEN": TOKEN}, post=post)
    canal.enviar(AVISO)
    assert post.llamadas[0]["cabeceras"]["Authorization"] == f"Bearer {TOKEN}"


@pytest.mark.parametrize("tipo, entorno", [
    ("ntfy", {}),
    ("ntfy", {"SECRETARIA_NTFY_URL": "no es una url"}),
    ("webhook", {}),
    ("palomas", {}),
])
def test_la_factoria_cae_a_telegram_y_dice_por_que(tipo, entorno):
    canal = construir_canal_avisos(tipo, entorno=entorno, telegram=CanalFalso())
    assert isinstance(canal, CanalTelegram)
    assert tipo.strip() in canal.motivo


def test_la_factoria_bark_con_clave_es_bark_y_sin_clave_cae(servidor_bark):
    con = construir_canal_avisos("bark", entorno={},
                                 bark_config=bark.Config(servidor_bark.url, CLAVE))
    assert isinstance(con, CanalBark)
    sin = construir_canal_avisos("bark", entorno={}, telegram=CanalFalso(),
                                 bark_config=bark.Config(servidor_bark.url, ""))
    assert isinstance(sin, CanalTelegram) and "bark" in sin.motivo


def test_la_factoria_bark_lee_bark_env(tmp_path, servidor_bark, monkeypatch):
    ruta = tmp_path / "bark.env"
    servidor_bark.env(ruta)
    monkeypatch.setenv("SECRETARIA_BARK_ENV", str(ruta))
    canal = construir_canal_avisos("bark", entorno={})
    assert isinstance(canal, CanalBark)
    canal.enviar(AVISO)
    assert servidor_bark.descifrados()[0]["title"] == AVISO["title"]


# --- con el repartidor de siempre ----------------------------------------------------

DIA = datetime(2026, 11, 24, 9, 0, tzinfo=timezone.utc)


def _evento(**cambios) -> Evento:
    base = {"clave": "ci:demo:main:test", "origen": "ci", "grupo": "ci",
            "titulo": "CI rojo en demo (main)", "resumen": "falla «test» en main"}
    base.update(cambios)
    return Evento.desde_dict(base)


def _repartidor(tmp_path, canal_tg, **kw):
    return avisos.Repartidor(tmp_path, reloj=lambda: DIA, telegram=canal_tg,
                             reflejo=lambda *a: True, bot="secre_prueba_bot", reglas=[], **kw)


def test_sin_canal_elegido_el_repartidor_va_a_la_app(tmp_path, monkeypatch):
    monkeypatch.delenv("SECRETARIA_CANAL_AVISOS", raising=False)
    rep = _repartidor(tmp_path, CanalFalso())
    assert isinstance(rep.bark, canales.CanalEnrutado) and rep.bark.modo("ci") == "app"


def test_el_repartidor_usa_el_canal_elegido(tmp_path, monkeypatch, servidor_http):
    monkeypatch.setenv("SECRETARIA_CANAL_AVISOS", "ntfy")
    monkeypatch.setenv("SECRETARIA_NTFY_URL", f"{servidor_http.base}/secre")
    rep = _repartidor(tmp_path, CanalFalso())
    assert isinstance(rep.bark, CanalNtfy)
    assert rep.emitir(_evento()) == "enviado"
    [recibido] = servidor_http.recibidos
    assert recibido["json"]["topic"] == "secre"
    assert recibido["json"]["title"] == "CI rojo en demo (main)"


def test_con_ntfy_un_codigo_no_va_por_ntfy_ni_por_telegram(tmp_path, monkeypatch, servidor_http):
    monkeypatch.setenv("SECRETARIA_CANAL_AVISOS", "ntfy")
    monkeypatch.setenv("SECRETARIA_NTFY_URL", f"{servidor_http.base}/secre")
    falso = CanalFalso()
    rep = _repartidor(tmp_path, falso)
    resultado = rep.emitir(_evento(clave="correo:codigo", grupo="correo",
                                   titulo="Tu código de acceso es 481516"))
    assert resultado == "no-salio"
    assert servidor_http.recibidos == [] and falso.envios == []


def test_con_canal_telegram_el_repartidor_usa_su_bot(tmp_path, monkeypatch):
    monkeypatch.setenv("SECRETARIA_CANAL_AVISOS", "telegram")
    falso = CanalFalso()
    rep = _repartidor(tmp_path, falso)
    assert rep.emitir(_evento()) == "enviado"
    assert falso.envios[0]["texto"].startswith("CI rojo en demo (main)")
    assert rep.emitir(_evento(estado="resuelto")) == "borrado"
    assert falso.borrados == [falso.envios[0]["id"]]


# --- la app por APNs y el enrutador por grupo --------------------------------------------


class CanalDeMentira:
    """Un canal que apunta y falla si se le dice."""

    def __init__(self, nombre: str, disponible: bool = True, falla: bool = False) -> None:
        self.nombre, self._disponible, self.falla = nombre, disponible, falla
        self.enviados: list[dict] = []
        self.borrados: list[str] = []

    @property
    def disponible(self) -> bool:
        return self._disponible

    def enviar(self, aviso):
        if self.falla:
            raise CanalError(f"{self.nombre} caído")
        self.enviados.append(dict(aviso))

    def borrar(self, clave):
        if self.falla:
            raise CanalError(f"{self.nombre} caído")
        self.borrados.append(clave)


def test_el_enrutado_y_la_app_cumplen_la_interfaz(tmp_path):
    assert isinstance(canales.CanalApns(tmp_path, ruta_clave=tmp_path / "c"), CanalAvisos)
    assert isinstance(canales.CanalEnrutado(CanalDeMentira("b"), CanalDeMentira("a")), CanalAvisos)


@pytest.mark.parametrize("canal, por_grupo, grupo, esperado", [
    ("bark", {}, "ci", ("bark",)),
    ("app", {}, "ci", ("app",)),
    ("ambos", {}, "ci", ("app", "bark")),
    ("bark", {"ci": "app"}, "ci", ("app",)),
    ("bark", {"ci": "app"}, "caja", ("bark",)),
    ("app", {"ci": "bark"}, "ci", ("bark",)),
    ("raro", {"ci": "otro"}, "ci", ("bark",)),
])
def test_el_enrutado_elige_por_grupo(canal, por_grupo, grupo, esperado):
    b, a = CanalDeMentira("bark"), CanalDeMentira("app")
    canales.CanalEnrutado(b, a, canal=canal, canales=por_grupo).enviar({**AVISO, "group": grupo})
    assert tuple(c.nombre for c in (a, b) if c.enviados) == esperado


def test_con_app_bark_no_se_toca_aunque_apns_falle_o_no_haya_dispositivos():
    """La persona quitó Bark del iPhone (2026-12-01): un aviso que cae a Bark se pierde
    sin que nadie se entere. Con `app`, el fallo sube y el repartidor decide
    (Telegram si es urgente, si no queda pendiente y se reintenta)."""
    b = CanalDeMentira("bark")
    with pytest.raises(CanalError):
        canales.CanalEnrutado(b, CanalDeMentira("app", falla=True), canal="app").enviar(AVISO)
    with pytest.raises(CanalError):
        canales.CanalEnrutado(b, CanalDeMentira("app", disponible=False), canal="app").enviar(AVISO)
    assert b.enviados == []
    canales.CanalEnrutado(b, CanalDeMentira("app", disponible=False), canal="ambos").enviar(AVISO)
    assert len(b.enviados) == 1


def test_con_app_borrar_no_llama_a_bark():
    b, a = CanalDeMentira("bark"), CanalDeMentira("app")
    canales.CanalEnrutado(b, a, canal="app").borrar("s1")
    assert (a.borrados, b.borrados) == (["s1"], [])
    with pytest.raises(CanalError):
        canales.CanalEnrutado(b, CanalDeMentira("app", disponible=False), canal="app").borrar("s2")
    assert b.borrados == []
    # Si algún grupo sigue en Bark, el borrado lo intenta allí también.
    canales.CanalEnrutado(b, a, canal="app", canales={"ci": "bark"}).borrar("s3")
    assert b.borrados == ["s3"]


def test_con_ambos_basta_uno_y_si_fallan_los_dos_es_canalerror():
    a = CanalDeMentira("app")
    canales.CanalEnrutado(CanalDeMentira("bark", falla=True), a, canal="ambos").enviar(AVISO)
    assert len(a.enviados) == 1
    with pytest.raises(bark.BarkError):
        canales.CanalEnrutado(CanalDeMentira("bark", falla=True), CanalDeMentira("app", falla=True),
                              canal="ambos").enviar(AVISO)


def test_con_app_si_fallan_los_dos_es_barkerror():
    with pytest.raises(bark.BarkError):
        canales.CanalEnrutado(CanalDeMentira("bark", falla=True), CanalDeMentira("app", falla=True),
                              canal="app").enviar(AVISO)


def test_el_enrutado_borra_en_los_dos_y_basta_con_uno():
    b, a = CanalDeMentira("bark", falla=True), CanalDeMentira("app")
    canales.CanalEnrutado(b, a, canal="bark").borrar("s1")
    assert a.borrados == ["s1"]
    with pytest.raises(CanalError):
        canales.CanalEnrutado(b, CanalDeMentira("app", disponible=False)).borrar("s1")


def test_el_enrutado_esta_disponible_con_la_app_aunque_no_haya_bark():
    sin_bark = CanalDeMentira("bark", disponible=False)
    assert canales.CanalEnrutado(sin_bark, CanalDeMentira("app"), canal="app").disponible
    assert not canales.CanalEnrutado(sin_bark, CanalDeMentira("app"), canal="bark").disponible


def test_con_app_sin_dispositivos_no_esta_disponible_aunque_haya_bark():
    con_bark = CanalDeMentira("bark")
    assert not canales.CanalEnrutado(con_bark, CanalDeMentira("app", disponible=False),
                                     canal="app").disponible
    assert canales.CanalEnrutado(con_bark, CanalDeMentira("app", disponible=False), canal="app",
                                 canales={"ci": "ambos"}).disponible


class EmisorApns:
    def __init__(self, estado=200, razon=""):
        self.envios = []
        self.estado, self.razon = estado, razon

    def enviar(self, clave, envios):
        self.envios += envios
        return [{"apns": e["apns"], "estado": self.estado, "razon": self.razon} for e in envios]


@pytest.fixture(autouse=True)
def _sesiones_de_la_secre_vivas(monkeypatch):
    """Las instalaciones de La secre de estos tests no tienen sesión emparejada."""
    from lasecre import apns

    monkeypatch.setattr(apns.Dispositivos, "destinos", apns.Dispositivos.todos)


def _app(tmp_path, emisor, dispositivo=True, **kw):
    from lasecre import apns

    apns.emparejamiento(tmp_path / "clave")
    if dispositivo:
        apns.Dispositivos(tmp_path).registrar("ab" * 32, "produccion", app=apns.NARU,
                                              dispositivo="d_12345678")
    return canales.CanalApns(tmp_path, emisor=emisor, ruta_clave=tmp_path / "clave", **kw)


def test_la_app_manda_el_aviso_cifrable_con_su_fuente_y_el_codigo(tmp_path):
    emisor = EmisorApns()
    app = _app(tmp_path, emisor, agrupar="grupo", fuente_de=lambda sid: {"nombre": sid})
    assert app.disponible
    app.enviar({**AVISO, "aviso": "ab12cd34", "copy": "481516"})
    [envio] = emisor.envios
    assert envio["entorno"] == "produccion" and envio["cuerpo"]["aps"]["thread-id"] == "secre.ci"
    claro = json.loads(envio["claro"])
    assert claro["id"] == "ab12cd34" and claro["copiar"] == "481516"
    assert claro["fuente"] == {"nombre": "ab12cd34"}


def test_la_app_sin_emparejar_o_sin_dispositivos_no_esta_disponible(tmp_path):
    assert not _app(tmp_path, EmisorApns(), dispositivo=False).disponible
    sin_clave = canales.CanalApns(tmp_path / "otro", ruta_clave=tmp_path / "no-existe")
    assert not sin_clave.disponible
    with pytest.raises(SinConfigurar):
        sin_clave.enviar(AVISO)


def test_con_solo_la_app_avisos_emparejada_no_hay_canal(tmp_path):
    """Avisos ya no recibe alertas: sin La secre, el aviso se queda en la Bandeja."""
    from lasecre import apns

    app = _app(tmp_path, EmisorApns(), dispositivo=False)
    apns.Dispositivos(tmp_path).registrar("cd" * 32, "produccion", app=apns.TOPIC)
    assert not app.disponible


def test_la_app_rechazada_es_canalerror_y_quita_el_dispositivo_muerto(tmp_path):
    app = _app(tmp_path, EmisorApns(410, "Unregistered"))
    with pytest.raises(CanalError) as error:
        app.enviar(AVISO)
    assert "Unregistered" in str(error.value) and not app.disponible


def test_la_app_borra_con_un_push_de_fondo(tmp_path):
    emisor = EmisorApns()
    _app(tmp_path, emisor).borrar("s1")
    [envio] = emisor.envios
    assert envio["cabeceras"]["apns-push-type"] == "background"
    assert envio["cuerpo"]["borrar"] == ["s1"] and envio["claro"] is None


def test_sin_canal_en_avisos_toml_el_repartidor_va_a_la_app(tmp_path, monkeypatch):
    """19-12-2026: sin `canal` (una instalación nueva) todo va a La secre, no a Bark."""
    monkeypatch.delenv("SECRETARIA_CANAL_AVISOS", raising=False)
    toml = tmp_path / "avisos.toml"
    toml.write_text('chat = "1"\ncanal = "tema"\n[canales]\nci = "telepatia"\n')
    monkeypatch.setenv("SECRETARIA_AVISOS_TOML", str(toml))
    rep = _repartidor(tmp_path, CanalFalso())
    assert isinstance(rep.bark, canales.CanalEnrutado)
    assert rep.bark.modo("ci") == "app" and rep.bark.modo("caja") == "app"


def test_con_canal_app_en_avisos_toml_el_repartidor_enruta(tmp_path, monkeypatch):
    monkeypatch.delenv("SECRETARIA_CANAL_AVISOS", raising=False)
    toml = tmp_path / "avisos.toml"
    toml.write_text('agrupar = "grupo"\n[canales]\ncaja = "app"\n')
    monkeypatch.setenv("SECRETARIA_AVISOS_TOML", str(toml))
    rep = _repartidor(tmp_path, CanalFalso())
    assert isinstance(rep.bark, canales.CanalEnrutado)
    assert rep.bark.modo("caja") == "app" and rep.bark.modo("ci") == "app"
    assert rep.bark.app.agrupar == "grupo"


def test_el_repartidor_con_app_manda_y_borra_sin_llamar_a_bark(tmp_path, servidor_bark):
    emisor = EmisorApns()
    enrutado = canales.CanalEnrutado(CanalBark(bark.Bark(bark.Config(servidor_bark.url, CLAVE))),
                                     _app(tmp_path, emisor), canal="app")
    rep = _repartidor(tmp_path, CanalFalso(), bark=enrutado)
    assert rep.emitir(_evento()) == "enviado"
    assert servidor_bark.recibidos == []
    claro = json.loads(emisor.envios[0]["claro"])
    assert claro["titulo"] == "CI rojo en demo (main)" and len(claro["id"]) == 8
    assert rep.emitir(_evento(estado="resuelto")) == "borrado"
    assert emisor.envios[-1]["cuerpo"]["borrar"] == [claro["colapso"]]
    assert servidor_bark.recibidos == []
