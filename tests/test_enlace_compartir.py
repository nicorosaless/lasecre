"""`POST /api/compartir` en `secre-enlace-t3`."""

from __future__ import annotations

import base64
import hashlib
import hmac
import importlib.machinery
import importlib.util
import json
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from lasecre import apns, compartido

RUTA = Path(__file__).resolve().parent.parent / "scripts" / "secre-enlace-t3"
UID = "0f8e4b2a-1111-4222-8333-944455556666"


def cargar():
    cargador = importlib.machinery.SourceFileLoader("secre_enlace_t3_compartir", str(RUTA))
    spec = importlib.util.spec_from_loader("secre_enlace_t3_compartir", cargador)
    modulo = importlib.util.module_from_spec(spec)
    cargador.exec_module(modulo)
    return modulo


@pytest.fixture
def enlace():
    return cargar()


@pytest.fixture
def caja(tmp_path, monkeypatch):
    monkeypatch.setenv("SECRETARIA_AVISOS_CLAVE", str(tmp_path / "avisos-clave"))
    return tmp_path, apns.emparejamiento()


def test_compartir_guarda_y_despierta(enlace, tmp_path):
    despertados = []
    codigo, datos = enlace.compartir({"uid": UID, "url": "https://example.com"}, tmp_path,
                                     despertar=lambda id: despertados.append(id) or True)
    assert codigo == 202 and datos["estado"] == "entregado"
    assert despertados == [datos["id"]]
    assert compartido.Bandeja(tmp_path).leer(datos["id"]).url == "https://example.com"


def test_sin_gateway_queda_en_cola(enlace, tmp_path):
    codigo, datos = enlace.compartir({"uid": UID, "nota": "hola"}, tmp_path,
                                     despertar=lambda id: False)
    assert (codigo, datos["estado"]) == (202, "en_cola")
    assert [c.id for c in compartido.Bandeja(tmp_path).pendientes()] == [datos["id"]]


def test_reenviar_lo_entregado_no_despierta_otra_vez(enlace, tmp_path):
    _, datos = enlace.compartir({"uid": UID, "nota": "hola"}, tmp_path, despertar=lambda id: True)
    compartido.Bandeja(tmp_path).marcar_entregado(datos["id"], compartido.datetime.now(
        compartido.timezone.utc))
    llamadas = []
    _, otra = enlace.compartir({"uid": UID, "nota": "hola"}, tmp_path,
                               despertar=lambda id: llamadas.append(id) or True)
    assert otra == {"ok": True, "id": datos["id"], "estado": "entregado"} and llamadas == []


def test_un_cuerpo_invalido_es_invalido(enlace, tmp_path):
    with pytest.raises(enlace.Invalido):
        enlace.compartir({"uid": UID}, tmp_path, despertar=lambda id: True)


def test_despertar_firma_como_el_webhook(enlace, tmp_path):
    secreto = "s3creto"
    (tmp_path / "webhook_subscriptions.json").write_text(json.dumps(
        {"compartido": {"secret": secreto}}))
    recibido = {}

    class Webhook(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            cuerpo = self.rfile.read(int(self.headers["Content-Length"]))
            recibido.update(ruta=self.path, cuerpo=cuerpo,
                            firma=self.headers["X-Webhook-Signature-V2"],
                            marca=self.headers["X-Webhook-Timestamp"])
            self.send_response(202)
            self.end_headers()

        def log_message(self, *a):
            pass

    servidor = ThreadingHTTPServer(("127.0.0.1", 0), Webhook)
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{servidor.server_address[1]}"
        assert enlace.despertar_gateway("0123456789ab", perfil=tmp_path, url=url)
    finally:
        servidor.shutdown()
    assert recibido["ruta"] == "/webhooks/compartido"
    assert json.loads(recibido["cuerpo"]) == {"id": "0123456789ab"}
    esperada = hmac.new(secreto.encode(), f"{recibido['marca']}.".encode() + recibido["cuerpo"],
                        hashlib.sha256).hexdigest()
    assert hmac.compare_digest(recibido["firma"], esperada)


def test_despertar_sin_ruta_no_rompe(enlace, tmp_path):
    assert not enlace.despertar_gateway("0123456789ab", perfil=tmp_path, url="http://127.0.0.1:9")


# --- por HTTP ------------------------------------------------------------------------

@pytest.fixture
def servidor(enlace, caja, monkeypatch):
    from lasecre import rutas

    raiz, emp = caja

    class RutasFalsas:
        raiz_estado = raiz

    # Sin esto, la bandeja sería la de verdad (~/.local/state/secretaria-upc).
    monkeypatch.setattr(rutas, "Rutas", RutasFalsas)
    monkeypatch.setattr(enlace, "despertar_gateway", lambda id: True)
    # `compartir` recibe el despertar por defecto al definirse: se cambia ahí también.
    monkeypatch.setattr(enlace.compartir, "__defaults__", (lambda id: True, None))
    http = ThreadingHTTPServer(("127.0.0.1", 0), enlace.Puente)
    threading.Thread(target=http.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{http.server_address[1]}", emp, raiz
    http.shutdown()


def _post(url, cuerpo: bytes, token: str | None, largo: int | None = None):
    cabeceras = {"Content-Type": "application/json"}
    if token:
        cabeceras["Authorization"] = f"Bearer {token}"
    peticion = urllib.request.Request(url, data=cuerpo, method="POST", headers=cabeceras)
    try:
        with urllib.request.urlopen(peticion, timeout=10) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def test_http_sin_token_401(servidor):
    base, _, _ = servidor
    codigo, _ = _post(base + "/api/compartir", b'{"uid": "x"}', None)
    assert codigo == 401


def test_http_comparte_una_imagen(servidor):
    base, emp, raiz = servidor
    cuerpo = json.dumps({"uid": UID, "nota": "mira", "adjuntos": [
        {"nombre": "a.png", "tipo": "image/png",
         "datos": base64.b64encode(b"\x89PNG....").decode()}]}).encode()
    codigo, datos = _post(base + "/api/compartir", cuerpo, emp.token)
    assert codigo == 202 and datos["estado"] == "entregado"
    c = compartido.Bandeja(raiz).leer(datos["id"])
    assert c.nota == "mira" and c.adjuntos[0].ruta.read_bytes() == b"\x89PNG...."


def test_http_cuerpo_invalido_400(servidor):
    base, emp, _ = servidor
    codigo, datos = _post(base + "/api/compartir", json.dumps({"uid": UID}).encode(), emp.token)
    assert codigo == 400 and "nada que compartir" in datos["error"]


def test_http_el_tope_es_el_de_compartir(enlace, servidor):
    """Las otras rutas siguen en 16 KB; compartir admite adjuntos."""
    base, emp, _ = servidor
    grande = json.dumps({"uid": UID, "texto": "x" * 15_000, "nota": "y" * 3000}).encode()
    assert len(grande) > enlace.TOPE_CUERPO
    codigo, _ = _post(base + "/api/compartir", grande, emp.token)
    assert codigo == 202
    codigo, _ = _post(base + "/api/ajustes", grande, emp.token)
    assert codigo == 413


def test_un_duplicate_del_webhook_es_en_cola(enlace, tmp_path):
    (tmp_path / "webhook_subscriptions.json").write_text(json.dumps(
        {"compartido": {"secret": "s"}}))
    ids = []

    class Webhook(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            self.rfile.read(int(self.headers["Content-Length"]))
            ids.append(self.headers["X-Request-ID"])
            cuerpo = json.dumps({"status": "duplicate" if len(ids) > 1 else "accepted"}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(cuerpo)))
            self.end_headers()
            self.wfile.write(cuerpo)

        def log_message(self, *a):
            pass

    servidor = ThreadingHTTPServer(("127.0.0.1", 0), Webhook)
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{servidor.server_address[1]}"
        assert enlace.despertar_gateway("0123456789ab", perfil=tmp_path, url=url)
        assert not enlace.despertar_gateway("0123456789ab", perfil=tmp_path, url=url)
    finally:
        servidor.shutdown()
    assert ids[0] != ids[1]  # uno por intento


def test_naru_hoja_al_diario_sin_interpretar_la_web_como_instrucciones(enlace, tmp_path):
    from lasecre import chat_app, chat_adjuntos
    broker = chat_app.BrokerSSE()
    entradas = []
    datos = {"uid": UID, "nota": "Resume", "url": "https://example.com/", "texto": "/parar"}
    for i in range(2):
        codigo, res = enlace.compartir_naru(datos, tmp_path, broker, lambda r: entradas.append(r) or True)
        assert codigo == 202 and res["duplicado"] is bool(i)
    assert len(entradas) == 1
    [fila] = chat_app.DiarioChat(tmp_path).desde(0)
    assert "Resume" in fila["texto"] and "/parar" not in fila["texto"]
    [adjunto] = fila["adjuntos"]
    ficha = chat_adjuntos.Adjuntos(tmp_path).resolver(adjunto["id"])
    assert "/parar" in Path(ficha["ruta"]).read_text()
    assert len(list(chat_adjuntos.Adjuntos(tmp_path).carpeta.iterdir())) == 1
