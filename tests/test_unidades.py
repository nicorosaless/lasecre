"""`lasecre/unidades.py`: la tabla de unidades, la traducción a launchd y los dos gestores."""

from __future__ import annotations

import json
import plistlib
import re
from pathlib import Path

import pytest

from lasecre import actualizar as act
from lasecre import actualizar_cli, doctor, setup
from lasecre import unidades as uni
from tests.test_setup import CLAVE_MODELO, STATUS_OK, Ejecutor, ent  # noqa: F401  (fixture)

RAIZ = Path(__file__).resolve().parent.parent
PLANTILLAS = RAIZ / "config" / "nucleo" / "systemd"
HOME = Path("/Users/marta")


def renderizadas() -> dict[str, str]:
    """Las plantillas de verdad, con un valor de mentira en cada marcador."""
    valores = {"PERFIL": "/Users/marta/.hermes/profiles/lasecre", "ESTADO": "/Users/marta/.local/state/lasecre",
               "REPO": "/Users/marta/.local/share/lasecre/versiones/git-1", "PYTHON": "/v/bin/python",
               "HERMES_VENV": "/v", "PUERTO_ENLACE": "8649", "ZONA": "Europe/Madrid"}
    textos = {}
    for ruta in sorted(PLANTILLAS.glob("*.in")):
        texto = ruta.read_text(encoding="utf-8")
        for marca in set(re.findall(r"@([A-Z][A-Z0-9_]*)@", texto)):
            valores.setdefault(marca, f"/x/{marca.lower()}")
        textos[ruta.name.removesuffix(".in")] = setup.renderizar(texto, valores)
    return textos


# --- la tabla y la traducción ---------------------------------------------------


def test_toda_plantilla_de_systemd_se_traduce_a_un_plist_valido(tmp_path):
    """Una plantilla nueva (un timer más) que launchd no sepa hacer rompe aquí, no en un Mac."""
    textos = renderizadas()
    filas = uni.tabla(textos, HOME)
    esperadas = {n for n in textos if n.endswith(".timer")} | {
        n for n in textos if n.endswith(".service") and n.removesuffix(".service") + ".timer" not in textos}
    assert set(filas) == esperadas
    for nombre, fila in filas.items():
        datos = uni.a_plist(fila, f"org.lasecre.{uni.base(nombre)}", tmp_path)
        leido = plistlib.loads(uni.plist_bytes(datos))
        assert leido["Label"] == f"org.lasecre.{uni.base(nombre)}"
        assert leido["ProgramArguments"] and all(isinstance(a, str) for a in leido["ProgramArguments"])
        assert not any("%" in a or "@" in a for a in leido["ProgramArguments"]), leido["ProgramArguments"]
        assert "/opt/homebrew/bin" in leido["EnvironmentVariables"]["PATH"]
        assert leido["StandardOutPath"].endswith(f"{uni.base(nombre)}.log")


def test_gateway_y_enlace_siempre_en_marcha(tmp_path):
    filas = uni.tabla(renderizadas(), HOME)
    gw = uni.a_plist(filas["lasecre-gateway.service"], "org.lasecre.gateway", tmp_path)
    assert gw["ProgramArguments"] == ["/v/bin/python", "-m", "hermes_cli.main", "gateway", "run"]
    assert gw["WorkingDirectory"] == "/Users/marta/.hermes/profiles/lasecre"
    assert gw["EnvironmentVariables"]["HERMES_HOME"] == "/Users/marta/.hermes/profiles/lasecre"
    assert gw["EnvironmentVariables"]["PATH"].startswith("/v/bin:/usr/local/bin:/usr/bin:/bin")
    assert gw["KeepAlive"] is True and gw["RunAtLoad"] is True and gw["ThrottleInterval"] == 5
    assert gw["ExitTimeOut"] == 60
    assert "StartCalendarInterval" not in gw
    en = uni.a_plist(filas["lasecre-enlace.service"], "org.lasecre.enlace", tmp_path)
    assert en["EnvironmentVariables"]["SECRE_PUERTO_ENLACE"] == "8649"
    assert en["KeepAlive"] is True and en["ThrottleInterval"] == 3


def test_el_timer_de_actualizar_es_un_trabajo_con_horario(tmp_path):
    filas = uni.tabla(renderizadas(), HOME)
    assert "lasecre-actualizar.service" not in filas  # lo lleva su timer
    p = uni.a_plist(filas["lasecre-actualizar.timer"], "org.lasecre.actualizar", tmp_path)
    assert p["ProgramArguments"][-3:] == ["lasecre.cli", "actualizar", "--noche"]
    assert p["StartCalendarInterval"] == [{"Hour": 4, "Minute": 30}]
    assert p["RunAtLoad"] is False and "KeepAlive" not in p and p["Nice"] == 10
    assert p["EnvironmentVariables"]["PATH"].startswith("/Users/marta/.local/bin:")


def test_extra_no_pisa_el_entorno_de_la_unidad(tmp_path):
    fila = uni.unidad("x.service", "[Service]\nExecStart=/bin/true\nEnvironment=\"A=1\" B=2\n", HOME)
    p = uni.a_plist(fila, "l", tmp_path, extra={"A": "otro", "SECRE_TAILSCALE": "/app/ts"})
    assert p["EnvironmentVariables"]["A"] == "1" and p["EnvironmentVariables"]["B"] == "2"
    assert p["EnvironmentVariables"]["SECRE_TAILSCALE"] == "/app/ts"


def test_pre_y_fichero_de_entorno_van_por_sh(tmp_path):
    fila = uni.unidad("x.service", "[Service]\nEnvironmentFile=-%h/.env\nExecStartPre=-/bin/mkdir -p /tmp/a b\n"
                      "ExecStart=/usr/bin/env python3 -c 'print(1)'\n", HOME)
    assert fila.orden[:2] == ("/bin/sh", "-c")
    guion = fila.orden[2]
    assert "if [ -f /Users/marta/.env ]; then set -a; . /Users/marta/.env; set +a; fi" in guion
    assert "/bin/mkdir -p /tmp/a b || true" in guion
    assert guion.endswith("exec /usr/bin/env python3 -c 'print(1)'")


@pytest.mark.parametrize("reinicio, esperado", [
    ("always", True), ("on-failure", {"SuccessfulExit": False}), ("on-success", {"SuccessfulExit": True})])
def test_reinicio(tmp_path, reinicio, esperado):
    fila = uni.unidad("x.service", f"[Service]\nExecStart=/bin/true\nRestart={reinicio}\n", HOME)
    p = uni.a_plist(fila, "l", tmp_path)
    assert p["KeepAlive"] == esperado and p["ThrottleInterval"] == 10


def test_sin_restart_no_hay_keepalive(tmp_path):
    p = uni.a_plist(uni.unidad("x.service", "[Service]\nExecStart=/bin/true\n", HOME), "l", tmp_path)
    assert "KeepAlive" not in p and p["RunAtLoad"] is False


def test_timer_con_intervalo_y_al_arrancar(tmp_path):
    textos = {"y.timer": "[Timer]\nOnBootSec=2min\nOnUnitActiveSec=15min\n",
              "y.service": "[Service]\nType=oneshot\nExecStart=/bin/true\n"}
    p = uni.a_plist(uni.tabla(textos, HOME)["y.timer"], "l", tmp_path)
    assert p["StartInterval"] == 900 and p["RunAtLoad"] is True and "KeepAlive" not in p


def test_timer_con_unit_distinto():
    textos = {"y.timer": "[Timer]\nOnCalendar=daily\nUnit=z.service\n", "z.service": "[Service]\nExecStart=/bin/z\n"}
    filas = uni.tabla(textos, HOME)
    assert set(filas) == {"y.timer"} and filas["y.timer"].orden == ("/bin/z",)


@pytest.mark.parametrize("texto, mal", [
    ("[Service]\nExecStart=/bin/a\nExecStart=/bin/b\n", "ExecStart"),
    ("[Service]\nExecStart=/bin/a %t/x\n", "%t"),
])
def test_lo_que_no_se_sabe_traducir_avisa(texto, mal):
    with pytest.raises(uni.NoTraducible, match=mal):
        uni.unidad("x.service", texto, HOME)


def test_timer_sin_su_servicio_avisa():
    with pytest.raises(uni.NoTraducible):
        uni.tabla({"y.timer": "[Timer]\nOnCalendar=daily\n"}, HOME)


@pytest.mark.parametrize("expresion, esperado", [
    ("*-*-* 04:30", [{"Hour": 4, "Minute": 30}]),
    ("daily", [{"Hour": 0, "Minute": 0}]),
    ("hourly", [{"Minute": 0}]),
    ("weekly", [{"Hour": 0, "Minute": 0, "Weekday": 1}]),
    ("monthly", [{"Day": 1, "Hour": 0, "Minute": 0}]),
    ("Sat,Sun 10:00", [{"Hour": 10, "Minute": 0, "Weekday": 0}, {"Hour": 10, "Minute": 0, "Weekday": 6}]),
    ("Mon..Wed *-*-* 08:00:00", [{"Hour": 8, "Minute": 0, "Weekday": d} for d in (1, 2, 3)]),
    ("Fri..Sun 23:59", [{"Hour": 23, "Minute": 59, "Weekday": d} for d in (0, 5, 6)]),
    ("*-*-* *:00/15", [{"Minute": m} for m in (0, 15, 30, 45)]),
    ("*-*-* *:*/20", [{"Minute": m} for m in (0, 20, 40)]),
    ("*-12-24 18,21:00", [{"Month": 12, "Day": 24, "Hour": h, "Minute": 0} for h in (18, 21)]),
    ("*-*-* 07..09:05", [{"Hour": h, "Minute": 5} for h in (7, 8, 9)]),
])
def test_calendario(expresion, esperado):
    assert uni.calendario(expresion) == esperado


@pytest.mark.parametrize("expresion", ["2027-01-01 00:00", "*-*-* 08:00:30", "*-*-* 25:00", "Lun 10:00",
                                       "*-*-* *:*:*", "mañana"])
def test_calendario_no_traducible(expresion):
    with pytest.raises(uni.NoTraducible):
        uni.calendario(expresion)


@pytest.mark.parametrize("texto, s", [("90", 90), ("5min", 300), ("1h 30min", 5400), ("2h30m", 9000),
                                      ("1d", 86400), ("500ms", 0.5)])
def test_segundos(texto, s):
    assert uni.segundos(texto) == s


def test_sistema_por_plataforma():
    assert uni.sistema_defecto("linux") == "systemd" and uni.sistema_defecto("darwin") == "launchd"


def test_tailscale_de_la_app_en_mac(monkeypatch):
    monkeypatch.setattr(uni.os, "access", lambda ruta, modo: ruta == uni.APP_TAILSCALE)
    assert uni.tailscale_defecto({"PATH": "/nada"}, "darwin") == uni.APP_TAILSCALE
    assert uni.tailscale_defecto({"PATH": "/nada"}, "linux") == "tailscale"
    assert uni.tailscale_defecto({"PATH": "/nada", "SECRE_TAILSCALE": "/x"}, "darwin") == "/x"


# --- los gestores, con un launchctl y un systemctl de mentira -----------------------


class Launchctl:
    """Un launchd en memoria: `print`, `bootstrap`, `bootout`, `kickstart`."""

    def __init__(self):
        self.ordenes: list[list[str]] = []
        self.cargadas: dict[str, dict] = {}
        self.fallos_bootstrap = 0

    def __call__(self, orden):
        self.ordenes.append(list(orden))
        verbo, args = orden[1], orden[2:]
        if verbo == "print":
            if args[0] == "gui/501":
                return 0, "gui/501 = {\n}\n", ""
            d = self.cargadas.get(args[0])
            if d is None:
                return 113, "", f"Could not find service in domain for port"
            texto = (f"{args[0]} = {{\n\tactive count = 1\n\tstate = {d['estado']}\n\n\tprogram = /x\n"
                     f"\truns = {d['runs']}\n\tpid = {d['pid']}\n\tlast exit code = (never exited)\n"
                     "\tendpoints = {\n\t\tstate = active\n\t}\n}\n")
            return 0, texto, ""
        if verbo == "bootstrap":
            if self.fallos_bootstrap:
                self.fallos_bootstrap -= 1
                return 5, "", "Bootstrap failed: 5: Input/output error"
            etiqueta = Path(args[1]).name.removesuffix(".plist")
            datos = plistlib.loads(Path(args[1]).read_bytes())
            self.cargadas[f"{args[0]}/{etiqueta}"] = {
                "estado": "running" if datos.get("KeepAlive") else "not running", "runs": 1, "pid": 4242}
            return 0, "", ""
        if verbo == "bootout":
            return (0, "", "") if self.cargadas.pop(args[0], None) else (3, "", "No such process")
        if verbo == "kickstart":
            d = self.cargadas.get(args[-1])
            if d is None:
                return 113, "", "Could not find service"
            d["runs"] += 1
            return 0, "", ""
        return 1, "", "verbo desconocido"


@pytest.fixture
def ld(tmp_path):
    lc = Launchctl()
    g = uni.Launchd(lc, home=tmp_path, uid=501, dormir=lambda s: None, lanzar=lambda o: lc.ordenes.append(["LANZAR", *o]),
                    servicio_propio="")
    return g, lc


def test_launchd_instala_carga_y_no_repite(ld, tmp_path):
    g, lc = ld
    textos = renderizadas()
    unidades = ["lasecre-enlace.service", "lasecre-gateway.service", "lasecre-actualizar.timer"]
    assert g.instalar(textos, unidades) is None
    plist = tmp_path / "Library" / "LaunchAgents" / "org.lasecre.gateway.plist"
    assert plistlib.loads(plist.read_bytes())["Label"] == "org.lasecre.gateway"
    assert (tmp_path / "Library" / "LaunchAgents" / "org.lasecre.actualizar.plist").exists()
    assert (tmp_path / "Library" / "Logs" / "lasecre").is_dir()
    assert ["launchctl", "bootstrap", "gui/501", str(plist)] in lc.ordenes
    assert not any(o[1] == "bootout" for o in lc.ordenes)
    assert g.activas(unidades) == (True, "en marcha")
    lc.ordenes.clear()
    assert g.instalar(textos, unidades) is None  # igual: ni bootout ni bootstrap
    assert not any(o[1] in ("bootout", "bootstrap") for o in lc.ordenes)


def test_launchd_recarga_lo_que_cambia(ld):
    g, lc = ld
    textos = renderizadas()
    g.instalar(textos, ["lasecre-enlace.service", "lasecre-gateway.service"])
    lc.ordenes.clear()
    textos["lasecre-gateway.service"] = textos["lasecre-gateway.service"].replace("RestartSec=5", "RestartSec=7")
    assert g.instalar(textos, ["lasecre-enlace.service", "lasecre-gateway.service"]) is None
    verbos = [(o[1], o[-1]) for o in lc.ordenes if o[1] in ("bootout", "bootstrap")]
    assert [v for v, _ in verbos] == ["bootout", "bootstrap"] and "gateway" in verbos[1][1]


def test_launchd_reintenta_el_bootstrap(ld):
    g, lc = ld
    lc.fallos_bootstrap = 2
    assert g.instalar(renderizadas(), ["lasecre-enlace.service"]) is None
    assert sum(o[1] == "bootstrap" for o in lc.ordenes) == 3


def test_launchd_bootstrap_roto_es_error(ld):
    g, lc = ld
    lc.fallos_bootstrap = 99
    error = g.instalar(renderizadas(), ["lasecre-enlace.service"])
    assert error.startswith("launchctl bootstrap org.lasecre.enlace") and "Input/output" in error


def test_launchd_no_mata_al_trabajo_que_lo_llama(ld):
    """El actualizador corre como `org.lasecre.actualizar` y reescribe su propio plist."""
    g, lc = ld
    textos = renderizadas()
    g.instalar(textos, ["lasecre-actualizar.timer"])
    g.servicio_propio = "org.lasecre.actualizar"
    textos["lasecre-actualizar.timer"] = textos["lasecre-actualizar.timer"].replace("04:30", "05:30")
    lc.ordenes.clear()
    assert g.instalar(textos, ["lasecre-actualizar.timer"]) is None
    assert not any(o[1] in ("bootout", "bootstrap") for o in lc.ordenes)
    [lanzada] = [o for o in lc.ordenes if o[0] == "LANZAR"]
    assert lanzada[1:3] == ["/bin/sh", "-c"] and lanzada[-3:] == [
        "gui/501/org.lasecre.actualizar", "gui/501", str(g.ruta("lasecre-actualizar.timer"))]


def test_launchd_estado_reinicio_y_arranque(ld):
    g, lc = ld
    g.instalar(renderizadas(), ["lasecre-gateway.service", "lasecre-actualizar.timer"])
    assert g.estado("lasecre-gateway.service") == {"activa": True, "reinicios": 0, "pid": 4242}
    assert g.reiniciar(["lasecre-gateway.service"])
    assert ["launchctl", "kickstart", "-k", "gui/501/org.lasecre.gateway"] in lc.ordenes
    assert g.estado("lasecre-gateway.service")["reinicios"] == 1
    assert g.estado("lasecre-actualizar.timer")["activa"] is True  # cargado, esperando su hora
    assert g.arrancar("lasecre-actualizar.service")
    assert lc.ordenes[-1] == ["launchctl", "kickstart", "gui/501/org.lasecre.actualizar"]
    lc.cargadas["gui/501/org.lasecre.gateway"]["estado"] = "not running"
    assert g.activas(["lasecre-gateway.service"]) == (False, "paradas: lasecre-gateway.service")
    assert g.estado("lasecre-enlace.service") == {"activa": False, "reinicios": 0, "pid": 0}


def test_launchd_sin_sesion_grafica_usa_user():
    g = uni.Launchd(lambda o: (113, "", ""), home=Path("/h"), uid=501)
    assert g.objetivo("lasecre-gateway.service") == "user/501/org.lasecre.gateway"


def test_launchd_prefijo_de_prueba_viaja_a_los_servicios(tmp_path):
    g = uni.Launchd(Launchctl(), home=tmp_path, uid=501, prefijo="org.lasecre.prueba", dormir=lambda s: None)
    assert g.etiqueta("lasecre-enlace.service") == "org.lasecre.prueba.enlace"
    g.instalar(renderizadas(), ["lasecre-enlace.service"])
    assert g.variable("lasecre-enlace.service", "SECRE_LAUNCHD_PREFIJO") == "org.lasecre.prueba"
    assert g.variable("lasecre-enlace.service", "SECRE_PUERTO_ENLACE") == "8649"
    assert g.variable("lasecre-enlace.service", "HOME") == str(tmp_path)  # el de quien instala


def test_systemd_hace_lo_de_siempre(tmp_path):
    ordenes = []
    g = uni.Systemd(lambda o: ordenes.append(o) or (0, "active\nactive\n", ""), directorio=tmp_path / "u")
    textos = {"a.service": "[Service]\nEnvironment=\"SECRE_PUERTO_ENLACE=9000\"\nExecStart=/bin/a\n"}
    assert g.instalar(textos, ["a.service"]) is None
    assert ordenes == [["systemctl", "--user", "daemon-reload"], ["systemctl", "--user", "enable", "--now", "a.service"]]
    assert (tmp_path / "u" / "a.service").stat().st_mode & 0o777 == 0o644
    assert g.variable("a.service", "SECRE_PUERTO_ENLACE") == "9000"
    assert g.activas(["a.service", "b.service"]) == (True, "en marcha")
    ordenes.clear()
    g.reiniciar_tras_cambio(["a.service"])
    g.arrancar("a.service")
    assert ordenes == [["systemctl", "--user", "daemon-reload"], ["systemctl", "--user", "reset-failed", "a.service"],
                       ["systemctl", "--user", "restart", "a.service"],
                       ["systemctl", "--user", "start", "--no-block", "a.service"]]
    assert g.orden_logs("a.service") == "journalctl --user -u a.service"


def test_gestor_desde_os():
    assert isinstance(uni.gestor_desde_os({"HOME": "/h", "SECRE_SERVICIOS": "systemd"}), uni.Systemd)
    g = uni.gestor_desde_os({"HOME": "/h", "SECRE_SERVICIOS": "launchd", "SECRE_LAUNCHD_PREFIJO": "p.q",
                             "SECRE_LAUNCHD_DOMINIO": "gui/7", "SECRE_TAILSCALE": "/app/ts"})
    assert isinstance(g, uni.Launchd) and g.objetivo("lasecre-gateway.service") == "gui/7/p.q.gateway"
    assert g.extra["SECRE_TAILSCALE"] == "/app/ts" and g.directorio == Path("/h/Library/LaunchAgents")


# --- setup, doctor y el actualizador con launchd ---------------------------------------


@pytest.fixture
def mac(ent):  # noqa: F811
    """El `ent` de test_setup, en un Mac: launchd de mentira detrás de `ejecutar`."""
    lc = Launchctl()
    base = ent.ejecutar

    def ejecutar(orden, entorno=None):
        if orden[0] == "launchctl":
            base.ordenes.append(list(orden))
            codigo, salida, error = lc(orden)
            return setup.Resultado(codigo, salida, error)
        return base(orden, entorno)

    ejecutar.ordenes, ejecutar.respuestas = base.ordenes, base.respuestas
    ent.ejecutar, ent.servicios, ent.dominio_launchd = ejecutar, "launchd", "gui/501"
    (ent.plantillas / "systemd" / "lasecre-gateway.service.in").write_text(
        "[Service]\nEnvironment=HERMES_HOME=@PERFIL@\nExecStart=@HERMES_VENV@/bin/python\nRestart=always\n"
        "[Install]\nWantedBy=default.target\n")
    (ent.plantillas / "systemd" / "lasecre-enlace.service.in").write_text(
        "[Service]\nExecStart=@PYTHON@ -m x\nEnvironment=\"SECRE_PUERTO_ENLACE=8650\"\nRestart=always\n"
        "[Install]\nWantedBy=default.target\n")
    return ent, lc


def test_setup_servicios_en_mac(mac):
    ent, lc = mac
    setup.dueno(ent)
    r = setup.servicios(ent)
    assert r["estado"] == "hecho", r
    agentes = ent.home / "Library" / "LaunchAgents"
    assert sorted(p.name for p in agentes.iterdir()) == ["org.lasecre.enlace.plist", "org.lasecre.gateway.plist"]
    assert not ent.unidades.exists()  # nada de systemd
    assert not any(o[0] == "systemctl" for o in ent.ejecutar.ordenes)
    assert ["tailscale", "serve", "--bg", "--https=8469", "http://127.0.0.1:8649"] in ent.ejecutar.ordenes
    assert setup.puerto_instalado(ent) == 8650
    assert setup._estado_servicios(ent)["estado"] == "hecho"
    ent.ejecutar.ordenes.clear()
    assert setup.modelo(ent, "anthropic", modelo="claude-opus-5-5", clave=CLAVE_MODELO)["estado"] == "hecho"
    assert ["launchctl", "kickstart", "-k", "gui/501/org.lasecre.gateway"] in ent.ejecutar.ordenes


def test_doctor_en_mac_da_arreglos_de_launchd(mac):
    ent, lc = mac
    setup.dueno(ent)
    setup.servicios(ent)
    c = doctor._servicios(ent)
    assert c["ok"] and "en marcha" in c["detalle"]
    lc.cargadas["gui/501/org.lasecre.gateway"]["estado"] = "not running"
    c = doctor._servicios(ent)
    assert not c["ok"] and c["detalle"] == "paradas: lasecre-gateway.service"
    assert "launchctl kickstart -k gui/501/org.lasecre.enlace" in c["arreglo"]
    assert "systemctl" not in c["arreglo"] and "Library/Logs/lasecre/lasecre-enlace.log" in c["arreglo"]
    assert doctor._salud(ent)["arreglo"].startswith("launchctl kickstart -k gui/501/org.lasecre.enlace")


def test_doctor_tailscale_en_mac_no_pide_sudo(mac):
    ent, _ = mac
    ent.ejecutar.respuestas[("tailscale", "status", "--json")] = setup.Resultado(
        0, json.dumps({"BackendState": "NeedsLogin"}), "")
    c = doctor._tailscale(ent, None)
    assert not c["ok"] and "sudo" not in c["arreglo"] and "Tailscale" in c["arreglo"]


def test_actualizador_con_launchd_reinicia_por_kickstart(tmp_path):
    lc = Launchctl()
    for e in ("gateway", "enlace"):
        lc.cargadas[f"gui/501/org.lasecre.{e}"] = {"estado": "running", "runs": 1, "pid": 77}

    class Mac(act.Sistema):
        def ejecutar(self, orden, *, env=None, entrada=None, cwd=None, timeout=900):
            if orden[0] == "launchctl":
                codigo, salida, error = lc(orden)
                return codigo, salida + error
            if orden[0] == "lsof":
                return 0, "p77\nfcwd\nn/Users/marta/.local/share/lasecre/versiones/git-2\n"
            return 0, ""

    sis = Mac(env={"HOME": str(tmp_path), "SECRE_SERVICIOS": "launchd", "SECRE_LAUNCHD_DOMINIO": "gui/501"})
    sis.gestor.reiniciar_tras_cambio(list(act.UNIDADES))
    assert [o for o in lc.ordenes if o[1] == "kickstart"] == [
        ["launchctl", "kickstart", "-k", "gui/501/org.lasecre.gateway"],
        ["launchctl", "kickstart", "-k", "gui/501/org.lasecre.enlace"]]
    assert sis.unidad("lasecre-enlace.service") == {"activa": True, "reinicios": 1, "pid": 77}
    assert sis.cwd(77) == "/Users/marta/.local/share/lasecre/versiones/git-2"
    lc.cargadas["gui/501/org.lasecre.actualizar"] = {"estado": "not running", "runs": 0, "pid": 0}
    a = act.Actualizador(raiz=tmp_path, perfil=tmp_path, disp=act.Disposicion(tmp_path / "l"), sistema=sis)
    assert actualizar_cli.ejecutar(["--en-segundo-plano"], a=a)["ok"] is True
    assert lc.ordenes[-1] == ["launchctl", "kickstart", "gui/501/org.lasecre.actualizar"]
