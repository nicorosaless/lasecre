"""Los servicios de la secre en Linux (systemd de usuario) y en macOS (launchd).

La tabla de unidades son las plantillas `config/nucleo/systemd/*.in` ya
renderizadas: de cada una salen el nombre, la orden, el directorio, el entorno,
el reinicio y el horario (`Unidad`). Con systemd se instalan tal cual, como
siempre; con launchd se traducen a un plist por unidad en
`~/Library/LaunchAgents` (`a_plist`). Así una plantilla nueva (un timer más)
vale para los dos sin tocar este fichero, siempre que use lo que se traduce:

    [Service]  ExecStart (una), ExecStartPre, WorkingDirectory, Environment,
               EnvironmentFile, Type=oneshot, Restart, RestartSec, Nice,
               TimeoutStopSec; especificadores %h, %u, %U y %%.
    [Timer]    OnCalendar (días de la semana, `*-MM-DD`, `HH:MM[:00]` con `*`,
               listas, `a..b` y `a/paso`; y daily, hourly, weekly, monthly),
               OnUnitActiveSec/OnUnitInactiveSec (cada N), OnBootSec/OnStartupSec
               (al arrancar), Unit.
    [Install]  WantedBy (arranca al cargar).

Lo que launchd no tiene se ignora: el orden (`After`, `Wants`), los topes de
memoria (`MemoryMax`), `KillMode`, `RandomizedDelaySec`, `Persistent` (launchd
ya lanza al despertar lo que tocó con el Mac dormido) y los códigos de salida
de `RestartPreventExitStatus`. Lo que cambiaría qué se ejecuta o cuándo y no se
sabe traducir lanza `NoTraducible`, para que una plantilla nueva no se instale
mal en silencio.

Cada gestor (`Systemd`, `Launchd`) recibe `correr(orden) -> (código, salida,
error)`, para que los tests lo sustituyan.
"""

from __future__ import annotations

import itertools
import os
import plistlib
import re
import shlex
import subprocess
import sys
import time
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Callable

SISTEMAS = ("systemd", "launchd")
PREFIJO = "org.lasecre"
APP_TAILSCALE = "/Applications/Tailscale.app/Contents/MacOS/Tailscale"
# Lo mínimo para que un servicio de launchd encuentre lo de Homebrew y del sistema.
PATH_MAC = ("/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin", "/usr/sbin", "/sbin")
MAX_HORARIOS = 500

Correr = Callable[[list[str]], tuple[int, str, str]]


class NoTraducible(ValueError):
    """Una unidad usa algo de systemd que no sé pasar a launchd."""


def sistema_defecto(plataforma: str = sys.platform) -> str:
    return "launchd" if plataforma == "darwin" else "systemd"


def tailscale_defecto(env: dict | None = None, plataforma: str = sys.platform) -> str:
    """`SECRE_TAILSCALE`; en macOS sin `tailscale` en el PATH, la CLI de la app."""
    import shutil

    env = os.environ if env is None else env
    if env.get("SECRE_TAILSCALE"):
        return env["SECRE_TAILSCALE"]
    if plataforma == "darwin" and not shutil.which("tailscale", path=env.get("PATH")) \
            and os.access(APP_TAILSCALE, os.X_OK):
        return APP_TAILSCALE
    return "tailscale"


def _correr_de_verdad(orden: list[str]) -> tuple[int, str, str]:
    try:
        p = subprocess.run(orden, capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)
    except FileNotFoundError:
        return 127, "", f"no existe {orden[0]}"
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 1, "", f"{orden[0]}: {type(exc).__name__}"
    return p.returncode, p.stdout, p.stderr


def base(nombre: str) -> str:
    """`lasecre-gateway.service` → `lasecre-gateway`."""
    for sufijo in (".service", ".timer"):
        if nombre.endswith(sufijo):
            return nombre[: -len(sufijo)]
    return nombre


# --- leer unidades de systemd ---------------------------------------------------


def leer_ini(texto: str) -> dict[str, list[tuple[str, str]]]:
    """Las secciones de una unidad con sus claves en orden (una clave puede repetirse)."""
    secciones: dict[str, list[tuple[str, str]]] = {}
    actual: list[tuple[str, str]] | None = None
    pendiente = ""
    for linea in texto.splitlines():
        linea = pendiente + linea.strip()
        pendiente = ""
        if linea.endswith("\\"):
            pendiente = linea[:-1] + " "
            continue
        if not linea or linea[0] in "#;":
            continue
        if linea.startswith("[") and linea.endswith("]"):
            actual = secciones.setdefault(linea[1:-1].strip(), [])
        elif "=" in linea and actual is not None:
            clave, valor = linea.split("=", 1)
            actual.append((clave.strip(), valor.strip()))
    return secciones


def _valores(seccion: list[tuple[str, str]], clave: str) -> list[str]:
    return [v for k, v in seccion if k == clave]


def _uno(seccion: list[tuple[str, str]], clave: str, defecto: str = "") -> str:
    vals = _valores(seccion, clave)
    return vals[-1] if vals else defecto


def especificadores(texto: str, home: Path, usuario: str = "", uid: int | None = None) -> str:
    def cambiar(m: re.Match) -> str:
        letra = m.group(1)
        if letra == "%":
            return "%"
        if letra == "h":
            return str(home)
        if letra == "u":
            return usuario or os.environ.get("USER", "")
        if letra == "U":
            return str(os.getuid() if uid is None else uid)
        raise NoTraducible(f"especificador %{letra} sin traducción")

    return re.sub(r"%(.)", cambiar, texto)


_TIEMPOS = {"us": 1e-6, "usec": 1e-6, "ms": 1e-3, "msec": 1e-3, "s": 1, "sec": 1, "second": 1, "seconds": 1,
            "m": 60, "min": 60, "minute": 60, "minutes": 60, "h": 3600, "hr": 3600, "hour": 3600,
            "hours": 3600, "d": 86400, "day": 86400, "days": 86400, "w": 604800, "week": 604800,
            "weeks": 604800}


def segundos(texto: str) -> float:
    """Un lapso de systemd (`90`, `5min`, `1h 30min`, `2h30m`) en segundos."""
    texto = texto.strip()
    if re.fullmatch(r"\d+(\.\d+)?", texto):
        return float(texto)
    total, resto = 0.0, texto.replace(" ", "")
    for numero, unidad in re.findall(r"(\d+(?:\.\d+)?)([a-z]+)", resto):
        if unidad not in _TIEMPOS:
            raise NoTraducible(f"unidad de tiempo desconocida: {unidad}")
        total += float(numero) * _TIEMPOS[unidad]
    if not resto or re.sub(r"\d+(?:\.\d+)?[a-z]+", "", resto):
        raise NoTraducible(f"lapso no válido: {texto}")
    return total


_DIAS = {"mon": 1, "tue": 2, "wed": 3, "thu": 4, "fri": 5, "sat": 6, "sun": 0}
_ATAJOS = {"minutely": "*-*-* *:*:00", "hourly": "*-*-* *:00:00", "daily": "*-*-* 00:00:00",
           "weekly": "Mon *-*-* 00:00:00", "monthly": "*-*-01 00:00:00"}


def _campo(texto: str, minimo: int, maximo: int) -> list[int] | None:
    """`*` → None (cualquiera); `5`, `1,15`, `1..5`, `0/15`, `*/15` → la lista."""
    if texto == "*":
        return None
    salida: set[int] = set()
    for trozo in texto.split(","):
        m = re.fullmatch(r"(\*|\d+)(?:\.\.(\d+))?(?:/(\d+))?", trozo)
        if not m:
            raise NoTraducible(f"valor de calendario no válido: {texto}")
        ini = minimo if m.group(1) == "*" else int(m.group(1))
        fin = int(m.group(2)) if m.group(2) else (maximo if m.group(3) else ini)
        paso = int(m.group(3)) if m.group(3) else 1
        if not (minimo <= ini <= fin <= maximo) or paso < 1:
            raise NoTraducible(f"valor de calendario fuera de rango: {texto}")
        salida.update(range(ini, fin + 1, paso))
    return sorted(salida)


def _dias_semana(texto: str) -> list[int]:
    dias: set[int] = set()
    for trozo in texto.lower().split(","):
        a, _, b = trozo.partition("..")
        if a[:3] not in _DIAS or (b and b[:3] not in _DIAS):
            raise NoTraducible(f"día de la semana no válido: {texto}")
        ini, fin = _DIAS[a[:3]], _DIAS[(b or a)[:3]]
        ini, fin = (7 if ini == 0 else ini), (7 if fin == 0 else fin)
        dias.update(d % 7 for d in range(ini, fin + 1))
    return sorted(dias)


def calendario(expresion: str) -> list[dict[str, int]]:
    """`OnCalendar` → la lista de `StartCalendarInterval` de launchd."""
    texto = _ATAJOS.get(expresion.strip().lower(), expresion.strip())
    trozos = texto.split()
    semana = None
    if trozos and re.match(r"[A-Za-z]", trozos[0]):
        semana = _dias_semana(trozos.pop(0))
    fecha, hora = "*-*-*", "00:00:00"
    for t in trozos:
        if ":" in t:
            hora = t
        elif "-" in t:
            fecha = t
        else:
            raise NoTraducible(f"OnCalendar no traducible: {expresion}")
    partes_fecha = fecha.split("-")
    if len(partes_fecha) == 2:
        partes_fecha = ["*", *partes_fecha]
    if len(partes_fecha) != 3 or partes_fecha[0] != "*":
        raise NoTraducible(f"OnCalendar con año o fecha no traducible: {expresion}")
    partes_hora = hora.split(":")
    if len(partes_hora) == 2:
        partes_hora.append("00")
    if len(partes_hora) != 3 or partes_hora[2] not in ("0", "00"):
        raise NoTraducible(f"OnCalendar con segundos no traducible: {expresion}")
    campos = {"Month": _campo(partes_fecha[1], 1, 12), "Day": _campo(partes_fecha[2], 1, 31),
              "Hour": _campo(partes_hora[0], 0, 23), "Minute": _campo(partes_hora[1], 0, 59),
              "Weekday": semana}
    fijos = {k: v for k, v in campos.items() if v is not None}
    total = 1
    for v in fijos.values():
        total *= len(v)
    if total > MAX_HORARIOS:
        raise NoTraducible(f"OnCalendar da {total} horarios en launchd: {expresion}")
    claves = list(fijos)
    return [dict(zip(claves, combinacion)) for combinacion in itertools.product(*fijos.values())]


@dataclass(frozen=True)
class Unidad:
    """Una fila de la tabla: lo que hace falta para arrancar una unidad en cualquier gestor."""

    nombre: str                       # el de systemd: lasecre-gateway.service, lasecre-actualizar.timer
    descripcion: str = ""
    orden: tuple[str, ...] = ()
    directorio: str = ""
    entorno: dict[str, str] = field(default_factory=dict)
    reinicio: str = "no"              # el `Restart=` de systemd
    reinicio_s: float | None = None
    oneshot: bool = False
    al_cargar: bool = False           # arranca al instalar y al iniciar sesión
    horarios: tuple[dict, ...] = ()   # StartCalendarInterval
    cada_s: int | None = None         # StartInterval
    nice: int | None = None
    parar_s: int | None = None

    @property
    def base(self) -> str:
        return base(self.nombre)


def _orden(servicio: list[tuple[str, str]], home: Path) -> tuple[str, ...]:
    principales = _valores(servicio, "ExecStart")
    if len(principales) != 1:
        raise NoTraducible(f"hace falta un ExecStart y hay {len(principales)}")
    exp = lambda t: especificadores(t, home)  # noqa: E731

    def limpiar(valor: str) -> tuple[bool, list[str]]:
        opcional = False
        while valor[:1] in "-@+!:":
            opcional |= valor[0] == "-"
            valor = valor[1:]
        return opcional, shlex.split(exp(valor))

    _, principal = limpiar(principales[0])
    previos = [limpiar(v) for v in _valores(servicio, "ExecStartPre")]
    ficheros = []
    for v in _valores(servicio, "EnvironmentFile"):
        opcional = v.startswith("-")
        ficheros.append((opcional, exp(v.lstrip("-"))))
    if not previos and not ficheros:
        return tuple(principal)
    # launchd no tiene ni ExecStartPre ni EnvironmentFile: un sh que hace lo mismo.
    guion = []
    for opcional, ruta in ficheros:
        carga = f"set -a; . {shlex.quote(ruta)}; set +a"
        guion.append(f"if [ -f {shlex.quote(ruta)} ]; then {carga}; fi" if opcional else carga)
    for opcional, orden in previos:
        guion.append(shlex.join(orden) + (" || true" if opcional else " || exit $?"))
    guion.append("exec " + shlex.join(principal))
    return ("/bin/sh", "-c", "; ".join(guion))


def _entorno(servicio: list[tuple[str, str]], home: Path) -> dict[str, str]:
    entorno: dict[str, str] = {}
    for valor in _valores(servicio, "Environment"):
        for asignacion in shlex.split(especificadores(valor, home)):
            clave, igual, dato = asignacion.partition("=")
            if not igual:
                raise NoTraducible(f"Environment no válido: {valor}")
            entorno[clave] = dato
    return entorno


def unidad(nombre: str, texto: str, home: Path, *, temporizador: str | None = None) -> Unidad:
    """La fila de un `.service` (y, si lo lanza un timer, con el horario de su `.timer`)."""
    ini = leer_ini(texto)
    servicio, unit, instalar = ini.get("Service", []), ini.get("Unit", []), ini.get("Install", [])
    directorio = _uno(servicio, "WorkingDirectory").lstrip("-")
    directorio = str(home) if directorio == "~" else especificadores(directorio, home)
    reinicio_s = _uno(servicio, "RestartSec")
    parar = _uno(servicio, "TimeoutStopSec")
    nice = _uno(servicio, "Nice")
    horarios: list[dict] = []
    cada = None
    al_cargar = bool(_valores(instalar, "WantedBy"))
    if temporizador is not None:
        reloj = leer_ini(temporizador).get("Timer", [])
        for expresion in _valores(reloj, "OnCalendar"):
            horarios.extend(calendario(expresion))
        intervalos = [segundos(v) for k in ("OnUnitActiveSec", "OnUnitInactiveSec") for v in _valores(reloj, k)]
        cada = int(min(intervalos)) if intervalos else None
        al_cargar = bool(_valores(reloj, "OnBootSec") or _valores(reloj, "OnStartupSec") or _valores(reloj, "OnActiveSec"))
        if not horarios and cada is None and not al_cargar:
            raise NoTraducible(f"{nombre}: el timer no tiene ni horario ni intervalo")
    return Unidad(
        nombre=nombre, descripcion=_uno(unit, "Description"), orden=_orden(servicio, home),
        directorio=directorio, entorno=_entorno(servicio, home), reinicio=_uno(servicio, "Restart", "no"),
        reinicio_s=segundos(reinicio_s) if reinicio_s else None,
        oneshot=_uno(servicio, "Type") == "oneshot", al_cargar=al_cargar, horarios=tuple(horarios),
        cada_s=cada, nice=int(nice) if nice else None, parar_s=int(segundos(parar)) if parar else None)


def tabla(textos: dict[str, str], home: Path) -> dict[str, Unidad]:
    """De `{nombre: texto renderizado}` a `{nombre: Unidad}`, con las mismas claves
    que instala systemd: un `.timer` se lleva su servicio; un servicio con timer no
    aparece por su cuenta."""
    filas: dict[str, Unidad] = {}
    con_timer = set()
    for nombre, texto in textos.items():
        if not nombre.endswith(".timer"):
            continue
        destino = _uno(leer_ini(texto).get("Timer", []), "Unit", base(nombre) + ".service")
        if destino not in textos:
            raise NoTraducible(f"{nombre} lanza {destino}, que no está")
        con_timer.add(destino)
        filas[nombre] = replace(unidad(destino, textos[destino], home, temporizador=texto), nombre=nombre)
    for nombre, texto in textos.items():
        if nombre.endswith(".service") and nombre not in con_timer and "@." not in nombre:
            filas[nombre] = unidad(nombre, texto, home)
    return filas


def a_plist(u: Unidad, etiqueta: str, logs: Path, extra: dict[str, str] | None = None) -> dict:
    """La fila como plist de launchd (un dict para `plistlib`)."""
    entorno = dict(u.entorno)
    for clave, valor in (extra or {}).items():
        entorno.setdefault(clave, valor)
    rutas = [r for r in entorno.get("PATH", "").split(":") if r]
    entorno["PATH"] = ":".join(rutas + [r for r in PATH_MAC if r not in rutas])
    datos: dict = {"Label": etiqueta, "ProgramArguments": list(u.orden), "EnvironmentVariables": entorno,
                   "StandardOutPath": str(logs / f"{u.base}.log"),
                   "StandardErrorPath": str(logs / f"{u.base}.log"), "RunAtLoad": u.al_cargar}
    if u.directorio:
        datos["WorkingDirectory"] = u.directorio
    if u.horarios:
        datos["StartCalendarInterval"] = list(u.horarios)
    if u.cada_s:
        datos["StartInterval"] = u.cada_s
    if not u.oneshot and not u.nombre.endswith(".timer"):
        if u.reinicio == "always":
            datos["KeepAlive"] = True
        elif u.reinicio in ("on-failure", "on-abnormal", "on-abort", "on-watchdog"):
            datos["KeepAlive"] = {"SuccessfulExit": False}
        elif u.reinicio == "on-success":
            datos["KeepAlive"] = {"SuccessfulExit": True}
        if "KeepAlive" in datos:
            datos["ThrottleInterval"] = max(1, int(u.reinicio_s if u.reinicio_s is not None else 10))
    if u.nice is not None:
        datos["Nice"] = u.nice
    if u.parar_s is not None:
        datos["ExitTimeOut"] = u.parar_s
    return datos


def plist_bytes(datos: dict) -> bytes:
    return plistlib.dumps(datos, fmt=plistlib.FMT_XML, sort_keys=True)


# --- los gestores ----------------------------------------------------------------


class Systemd:
    """systemd de usuario: lo de siempre (`systemctl --user`)."""

    nombre = "systemd"

    def __init__(self, correr: Correr = _correr_de_verdad, *, systemctl: str = "systemctl",
                 directorio: Path | None = None) -> None:
        self.correr = correr
        self.systemctl = systemctl
        self.directorio = Path(directorio or Path.home() / ".config" / "systemd" / "user")

    def _ctl(self, *args: str) -> tuple[int, str, str]:
        return self.correr([self.systemctl, "--user", *args])

    def ruta(self, nombre: str) -> Path:
        return self.directorio / nombre

    def instalada(self, nombre: str) -> bool:
        return self.ruta(nombre).exists()

    def instalar(self, textos: dict[str, str], unidades: list[str]) -> str | None:
        """Escribe las unidades, `daemon-reload` y `enable --now`. None, o el error."""
        from lasecre.util.fs import escribir_atomico

        for nombre, texto in textos.items():
            destino = self.ruta(nombre)
            if not destino.exists() or destino.read_text(encoding="utf-8") != texto:
                escribir_atomico(destino, texto, modo=0o644)
            os.chmod(destino, 0o644)
        for args in (("daemon-reload",), ("enable", "--now", *unidades) if unidades else None):
            if args is None:
                continue
            codigo, salida, error = self._ctl(*args)
            if codigo != 0:
                return f"systemctl {args[0]}: {(error or salida).strip()[:300]}"
        return None

    def variable(self, nombre: str, clave: str) -> str | None:
        try:
            texto = self.ruta(nombre).read_text(encoding="utf-8")
        except OSError:
            return None
        m = re.search(rf"^Environment=\"?{re.escape(clave)}=([^\"\n]*)\"?\s*$", texto, re.M)
        return m.group(1) if m else None

    def activas(self, unidades: list[str]) -> tuple[bool, str]:
        if not unidades:
            return False, "sin unidades"
        codigo, salida, _ = self._ctl("is-active", *unidades)
        estados = salida.split()
        paradas = [u for u, e in zip(unidades, estados + ["?"] * len(unidades)) if e != "active"]
        return (not paradas and codigo == 0), ("paradas: " + ", ".join(paradas)) if paradas else "en marcha"

    def estado(self, nombre: str) -> dict:
        codigo, salida, _ = self._ctl("show", nombre, "-p", "ActiveState", "-p", "NRestarts", "-p", "MainPID")
        props = dict(l.split("=", 1) for l in salida.splitlines() if "=" in l) if codigo == 0 else {}
        return {"activa": props.get("ActiveState") == "active",
                "reinicios": int(props.get("NRestarts") or 0) if (props.get("NRestarts") or "0").isdigit() else 0,
                "pid": int(props.get("MainPID") or 0) if (props.get("MainPID") or "0").isdigit() else 0}

    def reiniciar(self, unidades: list[str]) -> bool:
        return self._ctl("restart", *unidades)[0] == 0

    def reiniciar_tras_cambio(self, unidades: list[str]) -> None:
        """Tras `secre setup servicios` de otra versión (el actualizador)."""
        self._ctl("daemon-reload")
        # Una versión que no arranca agota el StartLimitBurst y systemd rechaza
        # el siguiente arranque («start-limit-hit»): sin esto, volver atrás falla.
        self._ctl("reset-failed", *unidades)
        self._ctl("restart", *unidades)

    def arrancar(self, nombre: str) -> bool:
        """Lanza una unidad (una oneshot) sin esperar a que acabe."""
        return self._ctl("start", "--no-block", nombre)[0] == 0

    def orden_reiniciar(self, unidades: list[str]) -> str:
        return f"systemctl --user restart {' '.join(unidades)}"

    def orden_logs(self, nombre: str) -> str:
        return f"journalctl --user -u {nombre}"


_SH_RECARGAR = ('i=0; while [ "$i" -lt 720 ] && "$0" print "$1" 2>/dev/null | grep -q "state = running"; '
                'do sleep 5; i=$((i+1)); done; "$0" bootout "$1" >/dev/null 2>&1; "$0" bootstrap "$2" "$3"')


def _lanzar_suelto(orden: list[str]) -> None:
    subprocess.Popen(orden, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True)


class Launchd:
    """launchd (macOS): un LaunchAgent por unidad en `~/Library/LaunchAgents`,
    cargado en `gui/<uid>` (o `user/<uid>` sin sesión gráfica)."""

    nombre = "launchd"

    def __init__(self, correr: Correr = _correr_de_verdad, *, launchctl: str = "launchctl",
                 home: Path | None = None, agentes: Path | None = None, logs: Path | None = None,
                 prefijo: str = PREFIJO, uid: int | None = None, dominio: str = "",
                 extra: dict[str, str] | None = None, dormir: Callable[[float], None] = time.sleep,
                 lanzar: Callable[[list[str]], None] = _lanzar_suelto, servicio_propio: str | None = None) -> None:
        self.correr = correr
        self.launchctl = launchctl
        self.home = Path(home or Path.home())
        self.directorio = Path(agentes or self.home / "Library" / "LaunchAgents")
        self.logs = Path(logs or self.home / "Library" / "Logs" / "lasecre")
        self.prefijo = prefijo
        self.uid = os.getuid() if uid is None else uid
        self._dominio = dominio
        self.extra = dict(extra or {})
        if prefijo != PREFIJO:  # que los servicios (el enlace, el actualizador) usen las mismas etiquetas
            self.extra.setdefault("SECRE_LAUNCHD_PREFIJO", prefijo)
        # launchd da a sus trabajos el HOME de la cuenta, no el de quien instala:
        # con un HOME aislado (pruebas) los servicios acabarían en el de verdad.
        self.extra.setdefault("HOME", str(self.home))
        self.dormir = dormir
        self.lanzar = lanzar
        # launchd pone XPC_SERVICE_NAME a la etiqueta del trabajo que lanza.
        self.servicio_propio = os.environ.get("XPC_SERVICE_NAME", "") if servicio_propio is None \
            else servicio_propio

    def etiqueta(self, nombre: str) -> str:
        corto = base(nombre)
        corto = corto[len("lasecre-"):] if corto.startswith("lasecre-") else corto
        return f"{self.prefijo}.{corto}"

    @property
    def dominio(self) -> str:
        if not self._dominio:
            gui = f"gui/{self.uid}"
            self._dominio = gui if self.correr([self.launchctl, "print", gui])[0] == 0 else f"user/{self.uid}"
        return self._dominio

    def objetivo(self, nombre: str) -> str:
        return f"{self.dominio}/{self.etiqueta(nombre)}"

    def ruta(self, nombre: str) -> Path:
        return self.directorio / f"{self.etiqueta(nombre)}.plist"

    def instalada(self, nombre: str) -> bool:
        return self.ruta(nombre).exists()

    def _print(self, nombre: str) -> tuple[int, str]:
        codigo, salida, _ = self.correr([self.launchctl, "print", self.objetivo(nombre)])
        return codigo, salida

    def instalar(self, textos: dict[str, str], unidades: list[str]) -> str | None:
        """Traduce, escribe los plist y carga los que cambian (`bootout` + `bootstrap`)."""
        from lasecre.util.fs import escribir_atomico

        try:
            filas = tabla(textos, self.home)
        except NoTraducible as exc:
            return f"launchd: {exc}"
        self.logs.mkdir(parents=True, exist_ok=True)
        self.directorio.mkdir(parents=True, exist_ok=True)
        for nombre in unidades:
            if nombre not in filas:
                return f"launchd: no hay plantilla para {nombre}"
            datos = plist_bytes(a_plist(filas[nombre], self.etiqueta(nombre), self.logs, self.extra))
            ruta = self.ruta(nombre)
            cambiada = not ruta.exists() or ruta.read_bytes() != datos
            if cambiada:
                escribir_atomico(ruta, datos, modo=0o644)
            os.chmod(ruta, 0o644)
            cargada = self._print(nombre)[0] == 0
            if cargada and not cambiada:
                continue
            if cargada and self.etiqueta(nombre) == self.servicio_propio:
                # Es el trabajo que corre esto (el actualizador): recargarlo lo
                # mataría. Se recarga solo cuando acabe.
                self.lanzar(["/bin/sh", "-c", _SH_RECARGAR, self.launchctl, self.objetivo(nombre),
                             self.dominio, str(ruta)])
                continue
            if cargada:
                self.correr([self.launchctl, "bootout", self.objetivo(nombre)])
            error = ""
            for _ in range(5):  # bootout acaba en segundo plano: bootstrap puede fallar un momento
                codigo, salida, error = self.correr([self.launchctl, "bootstrap", self.dominio, str(ruta)])
                if codigo == 0:
                    break
                error = (error or salida).strip()
                self.dormir(1)
            else:
                return f"launchctl bootstrap {self.etiqueta(nombre)}: {error[:300]}"
        return None

    def variable(self, nombre: str, clave: str) -> str | None:
        try:
            datos = plistlib.loads(self.ruta(nombre).read_bytes())
        except (OSError, ValueError, plistlib.InvalidFileException):
            return None
        valor = (datos.get("EnvironmentVariables") or {}).get(clave)
        return str(valor) if valor is not None else None

    def estado(self, nombre: str) -> dict:
        codigo, salida = self._print(nombre)
        if codigo != 0:
            return {"activa": False, "reinicios": 0, "pid": 0}

        def primero(clave: str) -> str:
            m = re.search(rf"^\s*{clave} = (\S+)", salida, re.M)
            return m.group(1) if m else ""

        pid, runs = primero("pid"), primero("runs")
        # Un timer está «activo» si está cargado, esperando su hora (como en systemd).
        activa = nombre.endswith(".timer") or primero("state") == "running"
        return {"activa": activa, "reinicios": max(0, int(runs) - 1) if runs.isdigit() else 0,
                "pid": int(pid) if pid.isdigit() else 0}

    def activas(self, unidades: list[str]) -> tuple[bool, str]:
        if not unidades:
            return False, "sin unidades"
        paradas = [u for u in unidades if not self.estado(u)["activa"]]
        return not paradas, ("paradas: " + ", ".join(paradas)) if paradas else "en marcha"

    def reiniciar(self, unidades: list[str]) -> bool:
        return all([self.correr([self.launchctl, "kickstart", "-k", self.objetivo(u)])[0] == 0
                    for u in unidades])

    def reiniciar_tras_cambio(self, unidades: list[str]) -> None:
        self.reiniciar(unidades)

    def arrancar(self, nombre: str) -> bool:
        return self.correr([self.launchctl, "kickstart", self.objetivo(nombre)])[0] == 0

    def orden_reiniciar(self, unidades: list[str]) -> str:
        return "; ".join(f"launchctl kickstart -k {self.objetivo(u)}" for u in unidades)

    def orden_logs(self, nombre: str) -> str:
        return f"tail -n 100 {self.logs / (base(nombre) + '.log')}"


def gestor_desde_os(env: dict | None = None, correr: Correr = _correr_de_verdad):
    """El gestor de esta máquina. `SECRE_SERVICIOS` (systemd|launchd) lo fuerza;
    `SECRE_SYSTEMCTL`, `SECRE_LAUNCHCTL`, `SECRE_LAUNCHD_PREFIJO` y
    `SECRE_LAUNCHD_DOMINIO` cambian los binarios y las etiquetas (pruebas)."""
    env = os.environ if env is None else env
    home = Path(env.get("HOME") or Path.home())
    sistema = env.get("SECRE_SERVICIOS") or sistema_defecto()
    if sistema == "launchd":
        tailscale = tailscale_defecto(env)
        return Launchd(correr, launchctl=env.get("SECRE_LAUNCHCTL") or "launchctl", home=home,
                       prefijo=env.get("SECRE_LAUNCHD_PREFIJO") or PREFIJO,
                       dominio=env.get("SECRE_LAUNCHD_DOMINIO") or "",
                       extra={"SECRE_TAILSCALE": tailscale} if tailscale != "tailscale" else {},
                       servicio_propio=env.get("XPC_SERVICE_NAME", ""))
    return Systemd(correr, systemctl=env.get("SECRE_SYSTEMCTL") or "systemctl",
                   directorio=home / ".config" / "systemd" / "user")
