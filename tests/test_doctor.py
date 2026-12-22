"""`secre doctor`: los chequeos del contrato v1 §4."""

from __future__ import annotations

import json
import os
import sys
import types

import pytest

from lasecre import doctor, instancia, setup
from tests.test_setup import CLAVE_COMPOSIO, CLAVE_MODELO, ent  # noqa: F401  (fixture)

SERVE = {"TCP": {"8469": {"HTTPS": True}},
         "Web": {"caja.tail1234.ts.net:8469": {"Handlers": {"/": {"Proxy": "http://127.0.0.1:8649"}}}}}


def _salud(http_composio, raiz):
    """El cliente HTTP: /salud local y por la URL de la instancia (con la huella
    de esta instancia); el resto, Composio. Apunta las URL pedidas en `urls`."""
    def http(metodo, url, cabeceras, cuerpo, timeout):
        http.urls.append(url)
        if url.endswith("/salud"):
            return 200, {"ok": True, "version": "1", "instancia": instancia.huella(raiz)}
        return http_composio(metodo, url, cabeceras, cuerpo, timeout)
    http.urls = []
    return http


@pytest.fixture
def lista(ent):  # noqa: F811
    setup.dueno(ent)
    setup.modelo(ent, "anthropic", modelo="claude-opus-5-5", clave=CLAVE_MODELO)
    setup.composio(ent, CLAVE_COMPOSIO)
    ent.http.conectadas = {"gmail", "googlecalendar"}
    setup.servicios(ent)
    ent.ejecutar.respuestas[("systemctl", "--user", "is-active")] = setup.Resultado(0, "active\nactive\n", "")
    ent.ejecutar.respuestas[("tailscale", "serve", "status", "--json")] = setup.Resultado(0, json.dumps(SERVE), "")
    (ent.raiz / "disp.json").write_text(json.dumps([{"id": "d_1"}]))
    # El gateway en marcha con el plugin dentro: su latido, con su pid.
    ent.ejecutar.respuestas[("systemctl", "--user", "show", setup.GATEWAY)] = setup.Resultado(
        0, "ActiveState=active\nNRestarts=0\nMainPID=4242\n", "")
    from datetime import datetime, timezone
    (ent.raiz / "latido.json").write_text(json.dumps(
        {"cuando": datetime.now(timezone.utc).isoformat(timespec="seconds"), "pid": 4242}))
    ent.composio_falso = ent.http
    ent.http = _salud(ent.http, ent.raiz)
    return ent


def por_id(r):
    return {c["id"]: c for c in r["chequeos"]}


def test_todo_en_orden(lista):
    r = doctor.doctor(lista, a_fondo=True)
    assert r["ok"] is True, [c for c in r["chequeos"] if not c["ok"]]
    ids = [c["id"] for c in r["chequeos"]]
    assert ids[:11] == ["tailscale", "serve", "modelo", "composio", "gmail", "googlecalendar", "servicios",
                        "salud", "plugin", "permisos", "dispositivos"]
    for c in r["chequeos"]:
        assert set(c) == {"id", "ok", "nivel", "detalle", "arreglo"}
    assert CLAVE_COMPOSIO not in json.dumps(r) and CLAVE_MODELO not in json.dumps(r)


def test_sin_a_fondo_ya_ve_gmail_sin_conectar(lista):
    """Un agente que «verifica con secre doctor» tiene que ver si falta Gmail (~0,5 s)."""
    lista.composio_falso.conectadas = {"googlecalendar"}
    r = doctor.doctor(lista)
    assert r["ok"] is False
    assert por_id(r)["gmail"]["ok"] is False and por_id(r)["googlecalendar"]["ok"] is True


def test_a_fondo_ve_gmail_sin_conectar(lista):
    lista.composio_falso.conectadas = {"googlecalendar"}
    r = doctor.doctor(lista, a_fondo=True)
    assert r["ok"] is False
    c = por_id(r)["gmail"]
    assert (c["ok"], c["nivel"]) == (False, "error") and "secre setup apps --conectar gmail" in c["arreglo"]


def test_servicio_parado_es_error(lista):
    lista.ejecutar.respuestas[("systemctl", "--user", "is-active")] = setup.Resultado(3, "active\ninactive\n", "")
    r = doctor.doctor(lista)
    assert r["ok"] is False and "lasecre-gateway.service" in por_id(r)["servicios"]["detalle"]


def test_permisos_abiertos_es_error(lista):
    os.chmod(lista.env, 0o644)
    c = por_id(doctor.doctor(lista))["permisos"]
    assert c["ok"] is False and "chmod 600" in c["arreglo"]


def test_busqueda_web_sin_proxy_con_ddgs_instalado(lista):
    c = por_id(doctor.doctor(lista))["web"]
    assert c["ok"] is True and c["nivel"] == "aviso"
    assert "DuckDuckGo" in c["detalle"] and "sin clave" in c["detalle"]
    orden = [str(lista.hermes_venv / "bin" / "python"), "-c", "import ddgs"]
    assert orden in lista.ejecutar.ordenes


def test_busqueda_web_sin_proxy_ni_ddgs_lo_dice_y_da_el_arreglo(lista):
    lista.ejecutar.respuestas[(str(lista.hermes_venv / "bin" / "python"), "-c", "import ddgs")] = \
        setup.Resultado(1, "", "ModuleNotFoundError: No module named 'ddgs'")
    r = doctor.doctor(lista)
    c = por_id(r)["web"]
    assert r["ok"] is True  # sin búsqueda la secre funciona: es un aviso
    assert (c["ok"], c["nivel"]) == (False, "aviso")
    assert "No puede buscar en internet" in c["detalle"]
    assert "uv pip install" in c["arreglo"] and "ddgs" in c["arreglo"]
    assert str(lista.hermes_venv / "bin" / "python") in c["arreglo"]


def test_busqueda_web_con_el_proxy_de_openai(lista):
    setup.poner_env(lista.env, "CLIPROXY_API_KEY", "clave-del-proxy")
    c = por_id(doctor.doctor(lista))["web"]
    assert c["ok"] is True and "OpenAI" in c["detalle"]
    assert "clave-del-proxy" not in json.dumps(c)
    assert ["-c", "import ddgs"] not in [o[1:] for o in lista.ejecutar.ordenes]


def test_sin_dispositivos_es_solo_un_aviso(lista):
    (lista.raiz / "disp.json").unlink()
    r = doctor.doctor(lista)
    assert r["ok"] is True
    assert por_id(r)["dispositivos"] == {"id": "dispositivos", "ok": False, "nivel": "aviso",
                                         "detalle": "Aún no hay ningún iPhone emparejado",
                                         "arreglo": "secre setup emparejar"}


def test_salud_caida(lista):
    http = lista.http
    lista.http = lambda m, u, c, b, t: (0, None) if u.endswith("/salud") else http(m, u, c, b, t)
    r = doctor.doctor(lista)
    assert r["ok"] is False and por_id(r)["salud"]["ok"] is False


def test_salud_de_otra_instancia_no_cuenta(lista):
    """Otra instancia de la misma máquina (p. ej. la de antes) contesta en el mismo puerto."""
    http = lista.http
    lista.http = lambda m, u, c, b, t: ((200, {"ok": True, "version": "1", "instancia": "0" * 16})
                                        if u.endswith("/salud") else http(m, u, c, b, t))
    c = por_id(doctor.doctor(lista))["salud"]
    assert c["ok"] is False and "otra instancia" in c["detalle"]


def test_salud_sin_huella_no_cuenta(lista):
    """Un enlace viejo, que no dice de qué instancia es, tampoco da el verde."""
    http = lista.http
    lista.http = lambda m, u, c, b, t: ((200, {"ok": True, "version": "1"})
                                        if u.endswith("/salud") else http(m, u, c, b, t))
    assert por_id(doctor.doctor(lista))["salud"]["ok"] is False


def test_salud_mira_el_puerto_de_su_unidad(lista):
    """El puerto es el que la unidad instalada da al enlace, no el de por defecto."""
    unidad = lista.unidades / "lasecre-enlace.service"
    unidad.write_text('[Service]\nEnvironment="SECRE_PUERTO_ENLACE=18649"\nExecStart=x\n')
    lista.ejecutar.respuestas[("tailscale", "serve", "status", "--json")] = setup.Resultado(
        0, json.dumps(SERVE).replace("8649", "18649"), "")
    r = por_id(doctor.doctor(lista))
    assert r["salud"]["ok"] is True and "127.0.0.1:18649" in r["salud"]["detalle"]
    assert r["serve"]["ok"] is True
    assert "http://127.0.0.1:18649/salud" in lista.http.urls
    assert not any(":8649/" in u for u in lista.http.urls)


def test_tailscale_sin_sesion(ent):  # noqa: F811
    ent.ejecutar.respuestas[("tailscale", "status", "--json")] = setup.Resultado(
        0, json.dumps({"BackendState": "NeedsLogin"}), "")
    c = por_id(doctor.doctor(ent))["tailscale"]
    assert c["ok"] is False and "tailscale up" in c["arreglo"]


def test_añade_los_chequeos_de_los_modulos(lista, monkeypatch):
    falso = types.ModuleType("lasecre.modulo")
    falso.chequeos = lambda raiz: [{"id": "upc", "ok": False, "nivel": "aviso", "detalle": "sin sesión",
                                    "arreglo": "entra en el Racó"}]
    monkeypatch.setitem(sys.modules, "lasecre.modulo", falso)
    r = doctor.doctor(lista)
    assert por_id(r)["upc"]["detalle"] == "sin sesión" and r["ok"] is True


def test_un_modulo_roto_no_tumba_al_doctor(lista, monkeypatch):
    falso = types.ModuleType("lasecre.modulo")
    falso.chequeos = lambda raiz: 1 / 0
    monkeypatch.setitem(sys.modules, "lasecre.modulo", falso)
    c = por_id(doctor.doctor(lista))["modulos"]
    assert c["ok"] is False and c["nivel"] == "aviso"


def test_instancia_rota_es_un_chequeo(ent):  # noqa: F811
    ent.raiz.mkdir(parents=True)
    instancia.ruta(ent.raiz).write_text("[dueno\n")
    r = doctor.doctor(ent)
    assert r["ok"] is False and por_id(r)["instancia"]["ok"] is False


def test_busqueda_web_con_solo_local_no_usa_el_proxy(lista):
    """M10: con «No sacar nada de mi equipo», aunque haya proxy, se busca sin la nube."""
    setup.poner_env(lista.env, "CLIPROXY_API_KEY", "clave-del-proxy")
    instancia.cambiar(lista.raiz, solo_local=True)
    c = por_id(doctor.doctor(lista))["web"]
    assert c["ok"] is True and "OpenAI" not in c["detalle"]
    assert "DuckDuckGo" in c["detalle"] and "sin sacar nada a la nube" in c["detalle"]


def test_busqueda_web_con_el_searxng_de_la_instancia(lista):
    instancia.cambiar(lista.raiz, busqueda_searxng_url="http://127.0.0.1:8888")
    c = por_id(doctor.doctor(lista))["web"]
    assert c["ok"] is True and "SearXNG (http://127.0.0.1:8888)" in c["detalle"]


def test_sin_trafilatura_lo_dice_con_el_arreglo(lista):
    python = str(lista.hermes_venv / "bin" / "python")
    lista.ejecutar.respuestas[(python, "-c", "import trafilatura, readability")] = \
        setup.Resultado(1, "", "ModuleNotFoundError: No module named 'trafilatura'")
    c = por_id(doctor.doctor(lista))["web"]
    assert c["ok"] is True and "modo básico" in c["detalle"] and "trafilatura" in c["detalle"]
