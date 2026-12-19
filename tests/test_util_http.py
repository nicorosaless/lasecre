"""`lasecre.util.http`: urlopen con conexiones keep-alive, contra un servidor local."""

from __future__ import annotations

import json
import socket
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from lasecre.util import http


class _Manejador(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def setup(self) -> None:
        super().setup()
        self.server.conexiones += 1

    def log_message(self, *_) -> None:
        pass

    def _responder(self, estado: int, cuerpo: dict, cerrar: bool = False) -> None:
        crudo = json.dumps(cuerpo).encode()
        self.send_response(estado)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(crudo)))
        self.end_headers()
        self.wfile.write(crudo)
        self.close_connection = cerrar  # sin avisar: la conexión del pool queda muerta

    def do_GET(self) -> None:
        self.server.peticiones.append(("GET", self.path, self.headers, b""))
        if self.path == "/falla":
            self._responder(404, {"error": "no está"})
        elif self.path in ("/v2/jo", "/fuera"):
            # La API del Racó responde 301 a cada ruta sin barra final.
            destino = "/v2/jo/" if self.path == "/v2/jo" else "http://otro.invalid/x"
            self.send_response(301)
            self.send_header("Location", destino)
            self.send_header("Content-Length", "0")
            self.end_headers()
        else:
            self._responder(200, {"ruta": self.path}, cerrar=self.path == "/cierra")

    def do_POST(self) -> None:
        cuerpo = self.rfile.read(int(self.headers["Content-Length"]))
        self.server.peticiones.append(("POST", self.path, self.headers, cuerpo))
        self._responder(201, {"recibido": cuerpo.decode()})


@pytest.fixture
def servidor():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _Manejador)
    srv.daemon_threads = True
    srv.conexiones, srv.peticiones = 0, []
    hilo = threading.Thread(target=srv.serve_forever, daemon=True)
    hilo.start()
    yield srv, f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()
    srv.server_close()
    http.vaciar()


def test_dos_get_seguidos_van_por_la_misma_conexion(servidor):
    srv, base = servidor
    primera = http.abrir(base + "/uno?x=1", timeout=5)
    segunda = http.abrir(urllib.request.Request(base + "/dos"), timeout=5)
    assert (primera.estado, primera.json()) == (200, {"ruta": "/uno?x=1"})
    assert segunda.json() == {"ruta": "/dos"}
    assert primera.cabeceras["content-type"] == "application/json"
    assert srv.conexiones == 1


def test_las_cabeceras_son_las_de_urlopen(servidor):
    srv, base = servidor
    http.abrir(urllib.request.Request(base + "/a", data=b"x=1"), timeout=5)
    http.abrir(urllib.request.Request(base + "/b", data=b"{}", method="POST",
                                      headers={"Content-Type": "application/json",
                                               "User-Agent": "codex-cli"}), timeout=5)
    (_, _, primera, cuerpo), (_, _, segunda, _) = srv.peticiones
    assert cuerpo == b"x=1"
    assert primera["User-Agent"] == f"Python-urllib/{urllib.request.__version__}"
    assert primera["Content-Type"] == "application/x-www-form-urlencoded"
    assert (segunda["Content-Type"], segunda["User-Agent"]) == ("application/json", "codex-cli")


def test_un_post_no_reutiliza_una_conexion_del_pool(servidor):
    srv, base = servidor
    http.abrir(base + "/a", timeout=5)
    respuesta = http.abrir(urllib.request.Request(base + "/b", data=b"hola"), timeout=5)
    assert (respuesta.estado, respuesta.json()) == (201, {"recibido": "hola"})
    assert srv.conexiones == 2


def test_si_el_servidor_cerro_la_conexion_ociosa_el_get_se_repite_por_otra(servidor):
    srv, base = servidor
    http.abrir(base + "/cierra", timeout=5)
    assert http.abrir(base + "/otra", timeout=5).json() == {"ruta": "/otra"}
    assert srv.conexiones == 2


def test_un_error_http_es_HTTPError_como_en_urlopen_y_pedir_lo_devuelve(servidor):
    _, base = servidor
    with pytest.raises(urllib.error.HTTPError) as error:
        http.abrir(base + "/falla", timeout=5)
    assert error.value.code == 404
    assert json.loads(error.value.read()) == {"error": "no está"}
    assert error.value.headers["Content-Type"] == "application/json"
    respuesta = http.pedir(base + "/falla", timeout=5)
    assert (respuesta.estado, respuesta.json()) == (404, {"error": "no está"})


def test_sin_servidor_es_URLError_como_en_urlopen():
    with socket.socket() as libre:
        libre.bind(("127.0.0.1", 0))
        puerto = libre.getsockname()[1]
    with pytest.raises(urllib.error.URLError) as error:
        http.abrir(f"http://127.0.0.1:{puerto}/", timeout=5)
    assert isinstance(error.value.reason, ConnectionRefusedError)


def test_un_get_sigue_la_redireccion_al_mismo_host_como_urlopen(servidor):
    """Revisión del 9-12: sin esto, toda la API del Racó daba respuesta_no_json."""
    srv, base = servidor
    respuesta = http.abrir(urllib.request.Request(base + "/v2/jo", headers={"Authorization": "Bearer t"}),
                           timeout=5)
    assert (respuesta.estado, respuesta.json()) == (200, {"ruta": "/v2/jo/"})
    assert [r[1] for r in srv.peticiones] == ["/v2/jo", "/v2/jo/"]
    assert srv.peticiones[1][2]["Authorization"] == "Bearer t"


def test_una_redireccion_a_otro_host_no_se_sigue(servidor):
    _, base = servidor
    respuesta = http.pedir(urllib.request.Request(base + "/fuera", headers={"Authorization": "Bearer t"}),
                           timeout=5)
    assert respuesta.estado == 301
    with pytest.raises(urllib.error.HTTPError):
        http.abrir(base + "/fuera", timeout=5)


def test_un_post_no_deja_su_conexion_en_el_pool(servidor):
    _, base = servidor
    for _ in range(3):
        http.abrir(urllib.request.Request(base + "/b", data=b"hola"), timeout=5)
    srv, _ = servidor
    pool = http._POOLS[("http", "127.0.0.1", srv.server_address[1])]
    assert pool._libres == []
