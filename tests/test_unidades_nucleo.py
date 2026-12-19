"""Las unidades del núcleo (`lasecre/unidades_nucleo.py`): una tabla con nombre, orden y
horario, y las plantillas de systemd en `config/nucleo/systemd/` que la cumplen.
`secre setup servicios` las instala (dos veces, igual) y `secre doctor` las mira."""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from lasecre import doctor, setup
from lasecre import unidades_nucleo as unidades

REPO = Path(__file__).resolve().parent.parent
SYSTEMD = REPO / "config" / "nucleo" / "systemd"
STATUS_OK = {"BackendState": "Running",
             "Self": {"UserID": 1, "DNSName": "caja.tail1234.ts.net.", "HostName": "caja"},
             "User": {"1": {"ID": 1, "LoginName": "marta@example.com", "DisplayName": "Marta"}}}


def _seccion(texto: str, nombre: str) -> dict[str, list[str]]:
    dentro, valores = False, {}
    for linea in texto.splitlines():
        if linea.startswith("["):
            dentro = linea.strip() == f"[{nombre}]"
        elif dentro and "=" in linea and not linea.startswith("#"):
            k, v = linea.split("=", 1)
            valores.setdefault(k.strip(), []).append(v.strip())
    return valores


def _segundos(texto: str) -> int:
    n, unidad = re.fullmatch(r"(\d+)(s|min|h)", texto).groups()
    return int(n) * {"s": 1, "min": 60, "h": 3600}[unidad]


def test_la_tabla_tiene_lo_que_hace_falta_y_en_orden():
    nombres = [u.nombre for u in unidades.UNIDADES]
    assert nombres == ["lasecre-gateway", "lasecre-enlace", "lasecre-lector", "lasecre-noche",
                       "lasecre-actualizar"]
    for u in unidades.UNIDADES:
        assert u.orden and u.descripcion
        assert (u.horario is None) == (u.tipo == "servicio")


@pytest.mark.parametrize("u", unidades.UNIDADES, ids=lambda u: u.nombre)
def test_cada_unidad_de_la_tabla_es_su_plantilla(u):
    servicio = (SYSTEMD / f"{u.nombre}.service.in").read_text(encoding="utf-8")
    exec_start = _seccion(servicio, "Service")["ExecStart"]
    assert exec_start == [" ".join(u.orden)]
    timer = SYSTEMD / f"{u.nombre}.timer.in"
    if u.horario is None:
        assert not timer.exists()
        assert _seccion(servicio, "Service")["Type"] == ["simple"]
        return
    assert _seccion(servicio, "Service")["Type"] == ["oneshot"]
    t = _seccion(timer.read_text(encoding="utf-8"), "Timer")
    h = u.horario
    if h.cada_s is not None:
        assert [_segundos(v) for v in t["OnActiveSec"] + t["OnUnitInactiveSec"]] == [h.primera_s, h.cada_s]
    else:
        assert t["OnCalendar"] == [f"*-*-* {h.a_las:%H:%M}"] and t["Persistent"] == ["true"]
    assert [_segundos(v) for v in t.get("RandomizedDelaySec", ["0s"])] == [h.al_azar_s]


def test_no_hay_plantillas_fuera_de_la_tabla():
    en_disco = {re.sub(r"\.(service|timer)\.in$", "", p.name) for p in SYSTEMD.glob("*.in")}
    assert en_disco == {u.nombre for u in unidades.UNIDADES}


def test_las_de_fondo_corren_con_el_estado_y_el_perfil_de_la_instancia():
    for nombre in ("lasecre-lector", "lasecre-noche"):
        texto = (SYSTEMD / f"{nombre}.service.in").read_text(encoding="utf-8")
        for variable in ("SECRE_PERFIL=@PERFIL@", "SECRETARIA_RAIZ_ESTADO=@ESTADO@", "TZ=@ZONA@"):
            assert variable in texto
        assert re.search(r"^MemoryMax=\d+[MG]$", texto, re.M)
        assert re.search(r"^TimeoutStartSec=\d+", texto, re.M)


class Ejecutor:
    def __init__(self):
        self.ordenes = []

    def __call__(self, orden, entorno=None):
        self.ordenes.append(list(orden))
        if orden[:3] == ["tailscale", "status", "--json"]:
            return setup.Resultado(0, json.dumps(STATUS_OK), "")
        if "is-active" in orden:
            n = len(orden) - orden.index("is-active") - 1
            return setup.Resultado(0, "active\n" * n, "")
        return setup.Resultado(0, "", "")


@pytest.fixture
def ent(tmp_path):
    home = tmp_path / "home"
    (tmp_path / "venv" / "bin").mkdir(parents=True)
    for binario in ("python", "hermes"):
        (tmp_path / "venv" / "bin" / binario).write_text("#!/bin/sh\n")
    return setup.Entorno(
        home=home, perfil=home / ".hermes" / "profiles" / "lasecre", raiz=home / ".local" / "state" / "lasecre",
        repo=REPO, unidades=home / ".config" / "systemd" / "user", plantillas=REPO / "config" / "nucleo",
        hermes_venv=tmp_path / "venv", composio_url="https://composio.falso", ejecutar=Ejecutor(),
        http=lambda *a, **k: (404, None), lanzar=lambda *a: pytest.fail("no se lanza nada"),
        dormir=lambda s: None)


def test_servicios_instala_y_arranca_los_timers_y_la_segunda_pasada_no_cambia_nada(ent):
    r = setup.servicios(ent)
    assert r["estado"] == "hecho", r
    esperadas = unidades.a_habilitar()
    assert set(r["unidades"]) == set(esperadas)
    for nombre in ("lasecre-lector.timer", "lasecre-noche.timer", "lasecre-lector.service",
                   "lasecre-noche.service"):
        assert (ent.unidades / nombre).exists()
    habilitar = [o for o in ent.ejecutar.ordenes if o[:4] == ["systemctl", "--user", "enable", "--now"]]
    assert "lasecre-lector.timer" in habilitar[-1] and "lasecre-lector.service" not in habilitar[-1]

    antes = {p.name: (p.read_text(), p.stat().st_mtime_ns) for p in ent.unidades.iterdir()}
    r2 = setup.servicios(ent)
    assert r2["estado"] == "hecho"
    assert {p.name: (p.read_text(), p.stat().st_mtime_ns) for p in ent.unidades.iterdir()} == antes


def test_las_unidades_previstas_son_las_de_la_tabla(ent):
    assert sorted(setup.unidades_previstas(ent)) == sorted(unidades.a_habilitar())


def test_doctor_mira_los_timers(ent):
    setup.servicios(ent)
    chequeo = next(c for c in doctor.doctor(ent)["chequeos"] if c["id"] == "servicios")
    assert chequeo["ok"] and "lasecre-lector.timer" in chequeo["detalle"]
    (ent.unidades / "lasecre-noche.timer").unlink()
    chequeo = next(c for c in doctor.doctor(ent)["chequeos"] if c["id"] == "servicios")
    assert not chequeo["ok"] and "lasecre-noche.timer" in chequeo["detalle"]


# --- la primera pasada al conectar ---------------------------------------------------------


def _composio_con(*toolkits):
    def http(metodo, url, cabeceras, cuerpo, timeout):
        if metodo == "GET" and "/connected_accounts" in url:
            return 200, {"items": [{"id": f"ca_{t}", "status": "ACTIVE", "toolkit": {"slug": t}} for t in toolkits]}
        return 404, None
    return http


def _arranques(ent):
    return [o for o in ent.ejecutar.ordenes if o[:3] == ["systemctl", "--user", "start"]]


def test_al_conectar_gmail_el_lector_hace_su_primera_pasada_ya(ent):
    setup.servicios(ent)
    setup.poner_env(ent.env, "COMPOSIO_API_KEY", "ak_x")
    ent.http = _composio_con("gmail")
    setup.apps(ent, crear_enlace=False)
    assert _arranques(ent) == [["systemctl", "--user", "start", "--no-block", "lasecre-lector.service"]]


def test_no_despierta_al_lector_si_ya_leyo_esas_apps_ni_sin_apps(ent):
    setup.servicios(ent)
    setup.poner_env(ent.env, "COMPOSIO_API_KEY", "ak_x")
    ent.http = _composio_con()
    setup.apps(ent, crear_enlace=False)
    assert _arranques(ent) == []
    ent.raiz.mkdir(parents=True, exist_ok=True)
    (ent.raiz / "lector-estado.json").write_text(json.dumps({"toolkits": ["gmail"]}))
    ent.http = _composio_con("gmail")
    setup.apps(ent, crear_enlace=False)
    assert _arranques(ent) == []
    # Conecta también Calendar: esa todavía no la ha leído.
    ent.http = _composio_con("gmail", "googlecalendar")
    setup.apps(ent, crear_enlace=False)
    assert len(_arranques(ent)) == 1


def test_sin_la_unidad_instalada_no_arranca_nada(ent):
    ent.perfil.mkdir(parents=True)
    setup.poner_env(ent.env, "COMPOSIO_API_KEY", "ak_x")
    ent.http = _composio_con("gmail")
    setup.apps(ent, crear_enlace=False)
    assert _arranques(ent) == []
