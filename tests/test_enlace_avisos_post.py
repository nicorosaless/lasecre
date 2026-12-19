"""Los `POST` de la app en `secre-enlace-t3`: no se cuelgan ni hacen esperar (revisión 30-11).

- Un cliente que anuncia más cuerpo del que manda no se queda con el hilo:
  `Puente.timeout` corta el socket.
- `resuelto` y `silenciar` contestan en cuanto el aviso está resuelto en
  local; el borrado en Bark y en la app (APNs, hasta 90 s) va en segundo plano.
"""

from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import socket
import threading
import time
from datetime import datetime, timezone
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from lasecre import apns, eventos

RUTA = Path(__file__).resolve().parent.parent / "scripts" / "secre-enlace-t3"
UID = "0f8e4b2a-1111-4222-8333-944455556666"


def cargar():
    cargador = importlib.machinery.SourceFileLoader("secre_enlace_t3_post", str(RUTA))
    spec = importlib.util.spec_from_loader("secre_enlace_t3_post", cargador)
    modulo = importlib.util.module_from_spec(spec)
    cargador.exec_module(modulo)
    return modulo


@pytest.fixture
def caja(tmp_path, monkeypatch):
    monkeypatch.setenv("SECRETARIA_AVISOS_CLAVE", str(tmp_path / "avisos-clave"))
    monkeypatch.setenv("SECRETARIA_AVISOS_TOML", str(tmp_path / "avisos.toml"))
    monkeypatch.setenv("SECRETARIA_AVISOS_REGLAS", str(tmp_path / "reglas.toml"))
    emp = apns.emparejamiento()
    libro = eventos.Libro(tmp_path)
    fila, _ = libro.registrar(
        eventos.Evento(clave="ci:demo:main", origen="ci", grupo="ci", titulo="CI rojo en demo"),
        datetime.now(timezone.utc))
    libro.marcar(fila.short_id, enviado=True, bark_id="s123")
    return tmp_path, emp, libro.buscar(fila.short_id)


class RepartidorLento:
    """Lo justo de `avisos.Repartidor` para borrar, y tarda."""

    def __init__(self, espera=0.0, falla=False):
        self.espera, self.falla = espera, falla
        self.borrados = []
        self.bark = object()  # no es un CanalEnrutado: mira también la app

    def _borrar(self, fila):
        time.sleep(self.espera)
        if self.falla:
            raise RuntimeError("token-que-no-debe-salir")
        self.borrados.append(("bark", fila.bark_id))
        return "borrado"

    def _app(self):
        repartidor = self

        class App:
            disponible = True

            def borrar(self, clave):
                repartidor.borrados.append(("app", clave))

        return App()


@pytest.mark.parametrize("accion", ["resuelto", "silenciar"])
def test_contesta_resuelto_antes_de_borrar_en_los_canales(caja, accion):
    m = cargar()
    raiz, _, fila = caja
    pendientes, rep = [], RepartidorLento()
    codigo, cuerpo = m.responder(fila.short_id, {"accion": accion, "uid": UID}, raiz,
                                 repartidor=rep, en_fondo=pendientes.append)
    assert (codigo, cuerpo["estado"]) == (200, "resuelto")
    assert eventos.Libro(raiz).buscar(fila.short_id).estado == "resuelto"
    assert rep.borrados == [] and len(pendientes) == 1
    pendientes[0]()
    assert rep.borrados == [("bark", "s123"), ("app", "s123")]


def test_el_borrado_lento_no_retiene_la_respuesta(caja):
    m = cargar()
    raiz, _, fila = caja
    rep = RepartidorLento(espera=3)
    inicio = time.monotonic()
    codigo, _ = m.responder(fila.short_id, {"accion": "resuelto", "uid": UID}, raiz, repartidor=rep)
    assert codigo == 200 and time.monotonic() - inicio < 1.5


def test_un_borrado_que_falla_va_al_log_sin_secretos(caja, capsys):
    m = cargar()
    _, _, fila = caja
    m.borrar_de_los_canales(fila, RepartidorLento(falla=True))
    err = capsys.readouterr().err
    assert "RuntimeError" in err and "token-que-no-debe-salir" not in err


def test_un_aviso_ya_resuelto_no_vuelve_a_borrarse(caja):
    m = cargar()
    raiz, _, fila = caja
    pendientes = []
    m.responder(fila.short_id, {"accion": "resuelto", "uid": UID}, raiz,
                repartidor=RepartidorLento(), en_fondo=pendientes.append)
    m.responder(fila.short_id, {"accion": "resuelto", "uid": "aaaaaaaa-2"}, raiz,
                repartidor=RepartidorLento(), en_fondo=pendientes.append)
    assert len(pendientes) == 1


@pytest.fixture
def servidor(caja, monkeypatch):
    from lasecre import rutas

    raiz, emp, fila = caja

    class RutasFalsas:
        raiz_estado = raiz

    monkeypatch.setattr(rutas, "Rutas", RutasFalsas)
    m = cargar()
    monkeypatch.setattr(m.Puente, "timeout", 0.5)
    http = ThreadingHTTPServer(("127.0.0.1", 0), m.Puente)
    threading.Thread(target=http.serve_forever, daemon=True).start()
    yield http.server_address[1], emp
    http.shutdown()
    http.server_close()


def test_un_cuerpo_que_no_llega_no_cuelga_el_hilo(servidor):
    puerto, emp = servidor
    with socket.create_connection(("127.0.0.1", puerto), timeout=5) as conexion:
        conexion.sendall(("POST /api/dispositivo HTTP/1.1\r\nHost: x\r\n"
                          f"Authorization: Bearer {emp.token}\r\n"
                          "Content-Type: application/json\r\nContent-Length: 100\r\n\r\n"
                          '{"apns":').encode())
        inicio = time.monotonic()
        assert conexion.recv(1024) == b""  # el servidor cierra
        assert time.monotonic() - inicio < 4
    # Y sigue atendiendo.
    with socket.create_connection(("127.0.0.1", puerto), timeout=5) as conexion:
        cuerpo = json.dumps({"apns": "ab" * 32, "entorno": "sandbox"})
        conexion.sendall(("POST /api/dispositivo HTTP/1.1\r\nHost: x\r\n"
                          f"Authorization: Bearer {emp.token}\r\nContent-Type: application/json\r\n"
                          f"Content-Length: {len(cuerpo)}\r\nConnection: close\r\n\r\n{cuerpo}").encode())
        assert conexion.recv(1024).startswith(b"HTTP/1.0 200")


def test_el_puente_lleva_timeout_de_socket():
    assert cargar().Puente.timeout == 15
