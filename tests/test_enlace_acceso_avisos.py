"""`/a/`, `/a/<id>` y `GET /api/avisos` de `secre-enlace-t3` con la misma regla
que la cajita (`cajita.permitido`, 2026-12-07): por `tailscale serve`, solo el
dueño del tailnet desde sus IPs; sin `X-Forwarded-For`, solo lo local."""
from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import threading
import urllib.error
import urllib.request
from datetime import datetime, timezone
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from lasecre import eventos

RAIZ = Path(__file__).resolve().parent.parent
DUENO = "marta@example.com"
MAC = "100.64.0.10"


def _modulo():
    ruta = RAIZ / "scripts" / "secre-enlace-t3"
    cargador = importlib.machinery.SourceFileLoader("secre_enlace_t3_acceso", str(ruta))
    spec = importlib.util.spec_from_loader("secre_enlace_t3_acceso", cargador)
    modulo = importlib.util.module_from_spec(spec)
    cargador.exec_module(modulo)
    return modulo


@pytest.fixture
def servidor(tmp_path, monkeypatch):
    from lasecre import rutas

    monkeypatch.setenv("SECRETARIA_AVISOS_TOML", str(tmp_path / "avisos.toml"))
    fila, _ = eventos.Libro(tmp_path).registrar(
        eventos.Evento(clave="correo:1", origen="correo", grupo="correo",
                       titulo="Asunto privado de la universidad"),
        datetime.now(timezone.utc))

    class RutasFalsas:
        raiz_estado = tmp_path

    monkeypatch.setattr(rutas, "Rutas", RutasFalsas)
    m = _modulo()

    class Puente(m.Puente):
        acceso_cajita = (DUENO, frozenset({MAC}))

    http = ThreadingHTTPServer(("127.0.0.1", 0), Puente)
    hilo = threading.Thread(target=http.serve_forever, daemon=True)
    hilo.start()
    yield f"http://127.0.0.1:{http.server_address[1]}", fila
    http.shutdown()
    http.server_close()


def get(url, cabeceras=None):
    peticion = urllib.request.Request(url, headers=cabeceras or {})
    try:
        with urllib.request.urlopen(peticion, timeout=10) as r:
            return r.status, r.read().decode()
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode()


RUTAS = ("/a/", "/a", "/api/avisos", "/api/avisos/")


@pytest.mark.parametrize("ruta", RUTAS + ("/a/{id}",))
@pytest.mark.parametrize("cabeceras", [
    {"X-Forwarded-For": MAC},                                                # sin login
    {"X-Forwarded-For": MAC, "Tailscale-User-Login": "otro@example.com"},    # otro usuario
    {"X-Forwarded-For": "100.64.0.99", "Tailscale-User-Login": DUENO},       # otra IP
    {"Tailscale-User-Login": DUENO, "X-Forwarded-For": f"100.64.0.99, {MAC}"},  # la 1.ª manda
])
def test_por_el_tailnet_sin_ser_el_dueno_desde_sus_ips_es_403(servidor, ruta, cabeceras):
    base, fila = servidor
    codigo, cuerpo = get(base + ruta.format(id=fila.short_id), cabeceras)
    assert codigo == 403
    assert "Asunto privado" not in cuerpo


@pytest.mark.parametrize("ruta", RUTAS + ("/a/{id}",))
def test_el_dueno_desde_su_mac_y_lo_local_entran(servidor, ruta):
    base, fila = servidor
    url = base + ruta.format(id=fila.short_id)
    for cabeceras in ({"X-Forwarded-For": MAC, "Tailscale-User-Login": DUENO}, {}):
        codigo, cuerpo = get(url, cabeceras)
        assert codigo == 200, (ruta, cabeceras)
        assert "Asunto privado" in cuerpo
    if "api" in ruta:
        assert json.loads(get(url)[1])["avisos"]


def test_sin_dueno_conocido_nadie_de_fuera_entra(tmp_path, monkeypatch, servidor):
    base, _ = servidor
    m = _modulo()
    from lasecre import cajita
    assert not cajita.permitido({"x-forwarded-for": MAC, "tailscale-user-login": DUENO},
                                "127.0.0.1", None, frozenset({MAC}))
    assert not cajita.permitido({"x-forwarded-for": MAC, "tailscale-user-login": DUENO},
                                "127.0.0.1", DUENO, frozenset())
    assert m.Puente.acceso_cajita is None  # el de verdad se calcula una vez por proceso


def test_una_ruta_de_aviso_que_no_existe_es_404_tras_el_acceso(servidor):
    base, _ = servidor
    assert get(base + "/a/../etc/passwd")[0] in (403, 404)
    assert get(base + "/a/NOVALE!!")[0] == 404
    assert get(base + "/a/NOVALE!!", {"X-Forwarded-For": "1.2.3.4"})[0] == 403


# --- GET /api/avisos/<id>/ocurrencias: el mismo acceso que /api/avisos ----------------------


@pytest.mark.parametrize("cabeceras", [
    {"X-Forwarded-For": MAC},
    {"X-Forwarded-For": "100.64.0.99", "Tailscale-User-Login": DUENO},
])
def test_ocurrencias_por_el_tailnet_sin_ser_el_dueno_es_403(servidor, cabeceras):
    base, fila = servidor
    codigo, cuerpo = get(f"{base}/api/avisos/{fila.short_id}/ocurrencias", cabeceras)
    assert codigo == 403 and "Asunto privado" not in cuerpo


def test_ocurrencias_del_dueno_y_404_si_no_existe(servidor):
    base, fila = servidor
    for cabeceras in ({"X-Forwarded-For": MAC, "Tailscale-User-Login": DUENO}, {}):
        codigo, cuerpo = get(f"{base}/api/avisos/ev_{fila.short_id}/ocurrencias", cabeceras)
        assert codigo == 200
        datos = json.loads(cuerpo)
        assert datos["ok"] is True and datos["id"] == fila.short_id and datos["veces"] == 1
        assert [o["titulo"] for o in datos["ocurrencias"]] == ["Asunto privado de la universidad"]
        assert datos["sin_detalle"] == 0
    assert get(f"{base}/api/avisos/zzzzzzzz/ocurrencias")[0] == 404
    assert get(f"{base}/api/avisos/zzzzzzzz/ocurrencias", {"X-Forwarded-For": MAC})[0] == 403
