"""Actualizar el backend a prueba y volver atrás solo (`docs/lasecre/plan-instalar.md` §2-§3).

En disco (`scripts/instalar.sh` lo deja así):

    ~/.local/share/lasecre/
      versiones/<v>/              código de esa versión (solo lectura) y VERSION.json
      versiones/<v>/.hermes   ->  ../../hermes/<commit>/venv
      hermes/<commit>/            Hermes fijado y su venv
      actual, anterior        ->  versiones/<v>
      instantaneas/<v>/           estado y perfil antes de una migración

Una actualización: elegir la versión del canal (índice → manifiesto firmado con
`ssh-keygen -Y`), prepararla sin tocar lo que corre, cambiar `actual`,
regenerar las unidades (`secre setup servicios` de la versión nueva; systemd
de usuario o launchd, `lasecre/unidades.py`),
reiniciar y probar la salud: las unidades en marcha, `/salud` del enlace y, si
la versión de antes lo tenía, el plugin de la secre latiendo dentro del gateway
nuevo (`caidas.plugin_en_gateway`; un Hermes que no carga el plugin contesta
igual y deja el chat mudo, incidente del 20-12-2026). Si la salud falla, `actual` vuelve a la de antes,
se restaura la instantánea si la hubo, se reinicia, y la versión queda marcada
como mala en esta máquina.

Quien actualiza es el proceso de la versión que corre (la buena conocida): lo
que haga la nueva no le afecta. Todo lo que toca el sistema pasa por
`Sistema`, que los tests sustituyen.

El estado vive en `<raiz>/actualizacion.json`; nunca lleva secretos.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from lasecre import unidades as uni
from lasecre.util.fs import cerrojo, escribir_atomico

CANALES = ("nightly", "estable")
NAMESPACE = "lasecre-version"
IDENTIDAD = "lasecre"
UNIDADES = ("lasecre-gateway.service", "lasecre-enlace.service")
GATEWAY = UNIDADES[0]
SIN_PLUGIN = "el gateway arrancó sin el plugin de la secre"
FICHERO_ESTADO = "actualizacion.json"
HISTORIAL = 20
FASES = ("buscando", "bajando", "preparando", "esperando", "cambiando", "probando",
         "hecho", "vuelta_atras", "al_dia", "error")
_REPO = Path(__file__).resolve().parent.parent
_DEFECTO = _REPO / "config" / "lasecre" / "actualizar.json"
_FIRMANTES_REPO = _REPO / "config" / "lasecre" / "firmantes"
TOPE_DESCARGA = 200 * 1024 * 1024


# Sin `config/lasecre/dependencias-extra.txt` (versiones viejas), estas.
DEPENDENCIAS_EXTRA = ("ddgs", "trafilatura", "readability-lxml")
FICHERO_DEPENDENCIAS = "dependencias-extra.txt"


def dependencias_extra(config: Path) -> list[str]:
    """Los paquetes de `<config>/dependencias-extra.txt` (los mismos que instala
    `scripts/instalar.sh`): uno por línea, `#` comenta."""
    try:
        lineas = (Path(config) / FICHERO_DEPENDENCIAS).read_text(encoding="utf-8").splitlines()
    except OSError:
        return list(DEPENDENCIAS_EXTRA)
    return [l.split("#", 1)[0].strip() for l in lineas if l.split("#", 1)[0].strip()]


class ErrorActualizar(RuntimeError):
    """Algo impide actualizar; el mensaje se puede enseñar tal cual."""


def _ahora() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


# --- manifiestos ------------------------------------------------------------------


@dataclass(frozen=True)
class Manifiesto:
    version: str
    canal: str
    secuencia: int
    commit: str
    hermes: str
    esquema: int
    tarball_url: str
    tarball_sha256: str
    app_minima: str = ""
    publicada: str = ""

    @classmethod
    def de_json(cls, datos: bytes, base: str = "") -> "Manifiesto":
        try:
            d = json.loads(datos)
            tarball = d["tarball"]
            m = cls(version=str(d["version"]), canal=str(d["canal"]), secuencia=int(d["secuencia"]),
                    commit=str(d["commit"]), hermes=str(d["hermes"]), esquema=int(d.get("esquema", 0)),
                    tarball_url=urllib.parse.urljoin(base, str(tarball["url"])),
                    tarball_sha256=str(tarball["sha256"]).lower(),
                    app_minima=str(d.get("app_minima") or ""), publicada=str(d.get("publicada") or ""))
        except (ValueError, KeyError, TypeError) as exc:
            raise ErrorActualizar(f"manifiesto mal formado ({type(exc).__name__})") from None
        if m.canal not in CANALES:
            raise ErrorActualizar(f"canal desconocido en el manifiesto: {m.canal}")
        if not m.version or "/" in m.version or m.version.startswith("."):
            raise ErrorActualizar("versión no válida en el manifiesto")
        if len(m.tarball_sha256) != 64 or len(m.hermes) != 40:
            raise ErrorActualizar("hash del tarball o commit de Hermes no válidos")
        return m


def firmantes(env: dict | None = None) -> Path | None:
    """Las claves públicas de publicación: la del usuario (`~/.config/lasecre/firmantes`) o la del repo."""
    env = os.environ if env is None else env
    base = env.get("XDG_CONFIG_HOME") or str(Path(env.get("HOME") or Path.home()) / ".config")
    for ruta in (Path(base) / "lasecre" / "firmantes", _FIRMANTES_REPO):
        try:
            if any(l.strip() and not l.lstrip().startswith("#") for l in ruta.read_text().splitlines()):
                return ruta
        except OSError:
            continue
    return None


# --- disposición en disco ------------------------------------------------------------


@dataclass(frozen=True)
class Disposicion:
    base: Path

    @classmethod
    def defecto(cls, env: dict | None = None) -> "Disposicion":
        env = os.environ if env is None else env
        propia = env.get("LASECRE_DIR")
        home = Path(env.get("HOME") or Path.home())
        return cls(Path(propia) if propia else home / ".local" / "share" / "lasecre")

    @property
    def versiones(self) -> Path:
        return self.base / "versiones"

    @property
    def actual(self) -> Path:
        return self.base / "actual"

    @property
    def anterior(self) -> Path:
        return self.base / "anterior"

    def vdir(self, version: str) -> Path:
        return self.versiones / version

    def apunta(self, enlace: Path) -> str | None:
        try:
            destino = os.readlink(enlace)
        except OSError:
            return None
        return Path(destino).name

    def info(self, version: str | None) -> dict:
        if not version:
            return {}
        try:
            return json.loads((self.vdir(version) / "VERSION.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"version": version}

    def enlazar(self, enlace: Path, version: str) -> None:
        temporal = enlace.with_name(f".{enlace.name}.{os.getpid()}.tmp")
        temporal.unlink(missing_ok=True)
        os.symlink(f"versiones/{version}", temporal)
        os.replace(temporal, enlace)


# --- estado -------------------------------------------------------------------------------


@dataclass
class Estado:
    canal: str = "estable"
    automatico: bool = True
    fuente: str = ""
    malas: list[str] = field(default_factory=list)
    historial: list[dict] = field(default_factory=list)
    fase: str = ""
    version_en_curso: str = ""
    disponible: dict = field(default_factory=dict)
    ultimo_uid: str = ""

    @classmethod
    def leer(cls, raiz: Path) -> "Estado":
        try:
            base = json.loads(_DEFECTO.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            base = {}
        try:
            propio = json.loads((Path(raiz) / FICHERO_ESTADO).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            propio = {}
        d = {**base, **propio}
        canal = d.get("canal") if d.get("canal") in CANALES else "estable"
        return cls(canal=canal, automatico=bool(d.get("automatico", True)), fuente=str(d.get("fuente") or ""),
                   malas=[str(v) for v in d.get("malas", [])], historial=list(d.get("historial", [])),
                   fase=str(d.get("fase") or ""), version_en_curso=str(d.get("version_en_curso") or ""),
                   disponible=d.get("disponible") if isinstance(d.get("disponible"), dict) else {},
                   ultimo_uid=str(d.get("ultimo_uid") or ""))

    def guardar(self, raiz: Path) -> None:
        datos = {"canal": self.canal, "automatico": self.automatico, "fuente": self.fuente,
                 "malas": self.malas[-50:], "historial": self.historial[-HISTORIAL:],
                 "fase": self.fase, "version_en_curso": self.version_en_curso,
                 "disponible": self.disponible, "ultimo_uid": self.ultimo_uid, "cambiado": _ahora()}
        escribir_atomico(Path(raiz) / FICHERO_ESTADO, json.dumps(datos, ensure_ascii=False, indent=2) + "\n",
                         modo=0o600)

    @property
    def ultimo(self) -> dict | None:
        return self.historial[-1] if self.historial else None


# --- el sistema (lo que los tests sustituyen) ---------------------------------------------


class Sistema:
    """Procesos, red, servicios (systemd o launchd) y reloj. Los métodos devuelven datos, no imprimen."""

    def __init__(self, env: dict | None = None) -> None:
        self.env = dict(os.environ if env is None else env)
        self.systemctl = self.env.get("SECRE_SYSTEMCTL") or "systemctl"
        self.gestor = uni.gestor_desde_os(self.env, self._correr)

    def _correr(self, orden: list[str]) -> tuple[int, str, str]:
        codigo, salida = self.ejecutar(orden, timeout=120)
        return codigo, salida, ""

    def ejecutar(self, orden: list[str], *, env: dict | None = None, entrada: bytes | None = None,
                 cwd: Path | None = None, timeout: float = 900) -> tuple[int, str]:
        try:
            r = subprocess.run(orden, input=entrada, capture_output=True, env=env or self.env,
                               cwd=cwd, timeout=timeout)
        except (OSError, subprocess.TimeoutExpired) as exc:
            return 127, type(exc).__name__
        return r.returncode, (r.stdout + r.stderr).decode("utf-8", "replace")

    def bajar(self, url: str, tope: int = TOPE_DESCARGA) -> bytes:
        try:
            with urllib.request.urlopen(url, timeout=60) as r:  # noqa: S310 (URL de la configuración)
                datos = r.read(tope + 1)
        except (OSError, urllib.error.URLError, ValueError) as exc:
            raise ErrorActualizar(f"no puedo bajar {url} ({type(exc).__name__})") from None
        if len(datos) > tope:
            raise ErrorActualizar(f"{url} es demasiado grande")
        return datos

    def salud(self, puerto: int, huella: str | None = None) -> bool:
        """`/salud` responde `ok` y, si se da `huella`, es el de esta instancia y no otro en el puerto."""
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{puerto}/salud", timeout=5) as r:
                datos = json.loads(r.read())
        except (OSError, ValueError, urllib.error.URLError):
            return False
        if not isinstance(datos, dict) or datos.get("ok") is not True:
            return False
        return huella is None or datos.get("instancia") in (None, huella)

    def plugin(self, raiz: Path, pid: int) -> bool:
        """El plugin de la secre late dentro del gateway `pid` (`caidas.plugin_en_gateway`)."""
        from lasecre import caidas

        return caidas.plugin_en_gateway(raiz, pid) is True

    def unidad(self, nombre: str) -> dict:
        return self.gestor.estado(nombre)

    def cwd(self, pid: int) -> str:
        try:
            return os.readlink(f"/proc/{pid}/cwd")
        except OSError:
            pass
        if not pid:
            return ""
        # macOS no tiene /proc: lsof da el directorio de trabajo (línea «n<ruta>»).
        codigo, salida = self.ejecutar(["lsof", "-a", "-p", str(pid), "-d", "cwd", "-Fn"], timeout=30)
        rutas = [l[1:] for l in salida.splitlines() if l.startswith("n")] if codigo == 0 else []
        return rutas[0] if rutas else ""

    def esperar(self, segundos: float) -> None:
        time.sleep(segundos)

    def reloj(self) -> float:
        return time.monotonic()


# --- el actualizador -------------------------------------------------------------------------


@dataclass
class Opciones:
    arranque_s: float = 90.0     # hasta que todo responde
    ventana_s: float = 120.0     # cuánto tiene que aguantar sin reiniciarse
    paso_s: float = 3.0
    ocupada_s: float = 300.0     # actividad del chat más reciente que esto = ocupada
    espera_ocupada_s: float = 1800.0


class Actualizador:
    def __init__(self, *, raiz: Path, perfil: Path, disp: Disposicion | None = None,
                 sistema: Sistema | None = None, puerto: int = 8649, opciones: Opciones | None = None,
                 avisar=None, informar=None) -> None:
        self.raiz = Path(raiz)
        self.perfil = Path(perfil)
        self.disp = disp or Disposicion.defecto()
        self.sis = sistema or Sistema()
        self.puerto = puerto
        self.op = opciones or Opciones()
        self.avisar = avisar or (lambda texto: None)
        # Con la vuelta atrás, el borrador del issue (lasecre.issues): solo lo que hace falta.
        self.informar = informar or (lambda contexto: None)

    def _huella(self) -> str:
        from lasecre import instancia

        return instancia.huella(self.raiz)

    # -- estado y fases --

    def estado(self) -> Estado:
        return Estado.leer(self.raiz)

    def _fase(self, fase: str, version: str = "") -> None:
        est = self.estado()
        est.fase, est.version_en_curso = fase, version
        est.guardar(self.raiz)

    def _registrar(self, version: str, resultado: str, motivo: str = "", desde: str = "") -> dict:
        est = self.estado()
        entrada = {"version": version, "resultado": resultado, "cuando": _ahora(), "motivo": motivo,
                   "desde": desde}
        est.historial.append(entrada)
        if resultado == "vuelta_atras" and version not in est.malas:
            est.malas.append(version)
        est.fase, est.version_en_curso = resultado, ""
        est.guardar(self.raiz)
        return entrada

    def resumen(self) -> dict:
        est = self.estado()
        actual = self.disp.apunta(self.disp.actual)
        return {"ok": True, "actual": self.disp.info(actual) or {"version": actual},
                "anterior": self.disp.apunta(self.disp.anterior), "canal": est.canal,
                "automatico": est.automatico, "fuente": est.fuente, "fase": est.fase,
                "version_en_curso": est.version_en_curso, "malas": est.malas, "ultimo": est.ultimo}

    # -- buscar --

    def buscar(self) -> Manifiesto | None:
        """La versión que toca instalar del canal, o `None` si ya está al día."""
        est = self.estado()
        if not est.fuente:
            raise ErrorActualizar("no hay fuente de versiones configurada (secre actualizar --fuente <url>)")
        base = est.fuente.rstrip("/") + "/"
        indice_url = urllib.parse.urljoin(base, f"canales/{est.canal}.json")
        try:
            indice = json.loads(self.sis.bajar(indice_url, tope=64 * 1024))
            url = urllib.parse.urljoin(indice_url, str(indice["manifiesto"]))
        except (ValueError, KeyError, TypeError):
            raise ErrorActualizar(f"índice del canal {est.canal} mal formado") from None
        datos = self.sis.bajar(url, tope=64 * 1024)
        firma = self.sis.bajar(url + ".sig", tope=16 * 1024)
        self.verificar(datos, firma)
        m = Manifiesto.de_json(datos, base=url)
        if m.canal != est.canal:
            raise ErrorActualizar(f"el índice de {est.canal} apunta a una versión de {m.canal}")
        actual = self.disp.info(self.disp.apunta(self.disp.actual))
        nueva = not (m.version == actual.get("version") or m.secuencia <= int(actual.get("secuencia") or 0)
                     or m.version in est.malas)
        est = self.estado()
        est.disponible = ({"version": m.version, "canal": m.canal, "secuencia": m.secuencia,
                           "publicada": m.publicada, "comprobado": _ahora()} if nueva
                          else {"comprobado": _ahora()})
        est.guardar(self.raiz)
        return m if nueva else None

    def verificar(self, datos: bytes, firma: bytes) -> None:
        ruta = firmantes(self.sis.env)
        if ruta is None:
            raise ErrorActualizar("esta instalación no tiene la clave pública de publicación")
        with tempfile.NamedTemporaryFile(prefix="lasecre-firma-", suffix=".sig") as f:
            f.write(firma)
            f.flush()
            codigo, salida = self.sis.ejecutar(
                ["ssh-keygen", "-Y", "verify", "-f", str(ruta), "-I", IDENTIDAD, "-n", NAMESPACE, "-s", f.name],
                entrada=datos, timeout=30)
        if codigo != 0:
            raise ErrorActualizar("la firma del manifiesto no es válida")

    # -- preparar --

    def preparar(self, m: Manifiesto) -> Path:
        vdir = self.disp.vdir(m.version)
        if (vdir / "VERSION.json").exists() and (vdir / ".hermes").exists():
            return vdir
        self._fase("bajando", m.version)
        tar = self.sis.bajar(m.tarball_url)
        if hashlib.sha256(tar).hexdigest() != m.tarball_sha256:
            raise ErrorActualizar("el tarball no coincide con el hash del manifiesto")
        self._fase("preparando", m.version)
        self.disp.versiones.mkdir(parents=True, exist_ok=True)
        tmp = Path(tempfile.mkdtemp(prefix=f".{m.version}.", dir=self.disp.versiones))
        try:
            with tempfile.TemporaryFile() as f:
                f.write(tar)
                f.seek(0)
                with tarfile.open(fileobj=f, mode="r:*") as t:
                    t.extractall(tmp, filter="data")
            info = {"version": m.version, "commit": m.commit, "canal": m.canal, "secuencia": m.secuencia,
                    "esquema": m.esquema, "hermes": m.hermes, "app_minima": m.app_minima, "origen": "canal"}
            (tmp / "VERSION.json").write_text(json.dumps(info, indent=2) + "\n", encoding="utf-8")
            venv = self.hermes(m.hermes, tmp / "config" / "lasecre" / "hermes-parches")
            os.symlink(os.path.relpath(venv, tmp.parent / m.version), tmp / ".hermes")
            _solo_lectura(tmp)
            shutil.rmtree(vdir, ignore_errors=True)
            os.replace(tmp, vdir)
        except BaseException:
            shutil.rmtree(tmp, ignore_errors=True)
            raise
        codigo, salida = self._secre(vdir, ["doctor"], solo_estatico=True)
        if codigo == 127:
            raise ErrorActualizar("la versión nueva no arranca su CLI")
        return vdir

    def hermes(self, commit: str, parches: Path | None = None) -> Path:
        """Hermes fijado (más los parches de la versión) en `hermes/<id>/venv`; lo reutiliza si ya está."""
        lista = sorted(parches.glob("*.patch")) if parches and parches.is_dir() else []
        dir_ = self.disp.base / "hermes" / hermes_id(commit, lista)
        venv = dir_ / "venv"
        extra = dependencias_extra(parches.parent if parches else _REPO / "config" / "lasecre")
        uv = shutil.which("uv", path=self.sis.env.get("PATH")) or str(Path.home() / ".local" / "bin" / "uv")
        env = {**self.sis.env, "UV_NO_CONFIG": "1", "VIRTUAL_ENV": str(venv)}
        if (dir_ / ".listo").exists() and (venv / "bin" / "python").exists():
            self._dependencias_extra(dir_, extra, uv, env)
            return venv
        repo = self.sis.env.get("HERMES_REPO") or "https://github.com/NousResearch/hermes-agent.git"
        extras = self.sis.env.get("HERMES_EXTRAS") or "messaging,mcp,anthropic,cli"
        dir_.mkdir(parents=True, exist_ok=True)
        git = ["git", "-C", str(dir_)]
        pasos = [
            [*git, "init", "--quiet"],
            [*git, "fetch", "--quiet", "--depth", "1", repo, commit],
            [*git, "-c", "advice.detachedHead=false", "checkout", "--quiet", "--force", "FETCH_HEAD"],
            [*git, "clean", "-fdq", "-e", "venv"],
            *([*git, "apply", str(p)] for p in lista),
            [uv, "venv", "--quiet", str(venv), "--python", "3.11"],
            [uv, "pip", "install", "--quiet", "-e", f".[{extras}]"],
        ]
        for orden in pasos:
            if orden[1] == "venv" and (venv / "bin" / "python").exists():
                continue
            codigo, salida = self.sis.ejecutar(orden, env=env, cwd=dir_, timeout=1800)
            if codigo != 0:
                raise ErrorActualizar(f"no he podido preparar Hermes {commit[:7]} ({' '.join(orden[:4])[:80]})")
        (dir_ / ".listo").touch()
        self._dependencias_extra(dir_, extra, uv, env)
        return venv

    def _dependencias_extra(self, dir_: Path, extra: list[str], uv: str, env: dict) -> None:
        """Las de `dependencias-extra.txt`, también en un Hermes ya preparado si la
        lista cambió (`.extras` guarda la última instalada). Si fallan no se para la
        actualización: `secre doctor` avisa de que la secre no busca en internet."""
        sello = dir_ / ".extras"
        texto = "\n".join(extra) + "\n"
        if not extra or (sello.exists() and sello.read_text(encoding="utf-8") == texto):
            return
        codigo, _ = self.sis.ejecutar([uv, "pip", "install", "--quiet", *extra], env=env, cwd=dir_, timeout=1800)
        if codigo == 0:
            sello.write_text(texto, encoding="utf-8")
        else:
            print("actualizar: no he podido instalar " + ", ".join(extra) + " (mira: secre doctor)", file=sys.stderr)

    # -- ejecutar con una versión concreta --

    def _env_version(self, vdir: Path) -> dict:
        venv = Path(os.path.realpath(vdir / ".hermes"))
        return {**self.sis.env, "PYTHONPATH": str(vdir), "SECRE_PERFIL": str(self.perfil),
                "SECRE_HERMES": str(venv), "SECRETARIA_RAIZ_ESTADO": str(self.raiz)}

    def _secre(self, vdir: Path, args: list[str], solo_estatico: bool = False,
               timeout: float = 300) -> tuple[int, str]:
        venv = Path(os.path.realpath(vdir / ".hermes"))
        if solo_estatico:
            orden = [str(venv / "bin" / "python"), "-c", "import lasecre.cli, lasecre.setup, lasecre.doctor"]
        else:
            orden = [str(venv / "bin" / "python"), "-m", "lasecre.cli", *args]
        return self.sis.ejecutar(orden, env=self._env_version(vdir), cwd=vdir, timeout=timeout)

    def _doctor_errores(self, vdir: Path) -> set[str] | None:
        codigo, salida = self._secre(vdir, ["doctor"])
        try:
            datos = json.loads(salida.strip().splitlines()[-1])
        except (ValueError, IndexError):
            return None
        return {c["id"] for c in datos.get("chequeos", [])
                if not c.get("ok") and c.get("nivel", "error") == "error"}

    # -- ocupada --

    def ocupada(self) -> bool:
        ultima = 0.0
        for ruta in self.raiz.glob("chat*.sqlite3*"):
            try:
                ultima = max(ultima, ruta.stat().st_mtime)
            except OSError:
                pass
        return time.time() - ultima < self.op.ocupada_s

    # -- cambiar y probar --

    def _activar(self, vdir: Path) -> None:
        # Con la capa de una instancia (config/instancia/servicios) tarda minutos, no segundos.
        codigo, salida = self._secre(vdir, ["setup", "servicios"], timeout=1800)
        if codigo != 0:
            raise ErrorActualizar("secre setup servicios falla con esta versión")
        self.sis.gestor.reiniciar_tras_cambio(list(UNIDADES))

    def _plugin_vivo(self) -> bool:
        return self.sis.plugin(self.raiz, self.sis.unidad(GATEWAY)["pid"])

    def probar(self, vdir: Path, errores_antes: set[str] | None, exigir_plugin: bool = False) -> str:
        """'' si la versión está sana; si no, el motivo. Con `exigir_plugin`, el
        gateway reiniciado tiene que llevar dentro el plugin de la secre."""
        limite = self.sis.reloj() + self.op.arranque_s
        destino = os.path.realpath(vdir)
        while True:
            unidades = {u: self.sis.unidad(u) for u in UNIDADES}
            enlace = unidades["lasecre-enlace.service"]
            listo = (all(u["activa"] for u in unidades.values())
                     and os.path.realpath(self.sis.cwd(enlace["pid"]) or "/") == destino
                     and self.sis.salud(self.puerto, self._huella())
                     and (not exigir_plugin
                          or self.sis.plugin(self.raiz, unidades[GATEWAY]["pid"])))
            if listo:
                break
            if self.sis.reloj() >= limite:
                caidas = [u for u, d in unidades.items() if not d["activa"]]
                if caidas:
                    return f"no arranca: {', '.join(caidas)}"
                if os.path.realpath(self.sis.cwd(enlace["pid"]) or "/") != destino:
                    return "el enlace no corre la versión nueva"
                if not self.sis.salud(self.puerto, self._huella()):
                    return "/salud no responde"
                return SIN_PLUGIN
            self.sis.esperar(self.op.paso_s)
        base = {u: d["reinicios"] for u, d in unidades.items()}
        fin = self.sis.reloj() + self.op.ventana_s
        while self.sis.reloj() < fin:
            self.sis.esperar(self.op.paso_s)
            for u in UNIDADES:
                d = self.sis.unidad(u)
                if not d["activa"] or d["reinicios"] > base[u]:
                    return f"{u} se reinicia sola"
        if not self.sis.salud(self.puerto, self._huella()):
            return "/salud deja de responder"
        if exigir_plugin and not self._plugin_vivo():
            return SIN_PLUGIN
        if errores_antes is not None:
            despues = self._doctor_errores(vdir)
            nuevos = sorted((despues or set()) - errores_antes) if despues is not None else ["doctor"]
            if nuevos:
                return "secre doctor falla en " + ", ".join(nuevos)
        return ""

    # -- instantáneas --

    def _instantanea(self, version: str) -> Path:
        """Copia entera del estado y del perfil; solo cuando sube el esquema (puede ser de GB)."""
        destino = self.disp.base / "instantaneas" / version
        hace_falta = sum(_tamano(r) for r in (self.raiz, self.perfil))
        self.disp.base.mkdir(parents=True, exist_ok=True)
        if shutil.disk_usage(self.disp.base).free < hace_falta * 1.2 + 512 * 1024 * 1024:
            raise ErrorActualizar(f"no hay sitio para copiar el estado antes de migrar "
                                  f"({hace_falta // (1024 * 1024)} MB)")
        shutil.rmtree(destino, ignore_errors=True)
        destino.mkdir(parents=True, mode=0o700)
        for nombre, origen in (("estado", self.raiz), ("perfil", self.perfil)):
            if origen.exists():
                shutil.copytree(origen, destino / nombre, symlinks=True,
                                ignore=shutil.ignore_patterns("cache", "*.lock", "logs", FICHERO_ESTADO))
        return destino

    def _restaurar(self, instantanea: Path) -> None:
        for nombre, destino in (("estado", self.raiz), ("perfil", self.perfil)):
            copia = instantanea / nombre
            if not copia.exists():
                continue
            estado_act = (self.raiz / FICHERO_ESTADO).read_bytes() if nombre == "estado" and \
                (self.raiz / FICHERO_ESTADO).exists() else None
            shutil.rmtree(destino, ignore_errors=True)
            shutil.copytree(copia, destino, symlinks=True)
            if estado_act is not None:
                escribir_atomico(destino / FICHERO_ESTADO, estado_act, modo=0o600)

    # -- todo junto --

    def actualizar(self, *, noche: bool = False) -> dict:
        with cerrojo(self.raiz / "actualizar.lock"):
            return self._actualizar(noche=noche)

    def _actualizar(self, *, noche: bool) -> dict:
        est = self.estado()
        if noche and not est.automatico:
            return {"ok": True, "resultado": "apagada", "detalle": "Las actualizaciones automáticas están apagadas"}
        self._fase("buscando")
        try:
            m = self.buscar()
        except ErrorActualizar as exc:
            self._fase("error")
            return {"ok": False, "resultado": "error", "detalle": str(exc)}
        if m is None:
            self._fase("al_dia")
            return {"ok": True, "resultado": "al_dia", "detalle": "Ya tienes la última versión del canal"}
        previa = self.disp.apunta(self.disp.actual)
        try:
            vdir = self.preparar(m)
        except ErrorActualizar as exc:
            return {"ok": False, **self._registrar(m.version, "error", str(exc), previa)}
        if noche:
            esperado = 0.0
            while self.ocupada() and esperado < self.op.espera_ocupada_s:
                self._fase("esperando", m.version)
                self.sis.esperar(60)
                esperado += 60
            if self.ocupada():
                self._fase("esperando", m.version)
                return {"ok": True, "resultado": "aplazada", "detalle": "La secre está ocupada; mañana lo intento"}
        return self._cambiar(m.version, vdir, previa, esquema_nuevo=m.esquema)

    def _cambiar(self, version: str, vdir: Path, previa: str | None, esquema_nuevo: int) -> dict:
        previa_dir = self.disp.vdir(previa) if previa else None
        errores_antes = self._doctor_errores(previa_dir) if previa_dir else None
        # Como con el doctor, solo cuenta lo que empeora: si el gateway de antes
        # no llevaba el plugin, a la nueva no se le exige.
        plugin_antes = self._plugin_vivo()
        esquema_previo = int(self.disp.info(previa).get("esquema") or 0) if previa else 0
        try:
            instantanea = self._instantanea(previa) if previa and esquema_nuevo > esquema_previo else None
        except ErrorActualizar as exc:
            return {"ok": False, **self._registrar(version, "error", str(exc), previa or "")}
        self._fase("cambiando", version)
        if previa:
            self.disp.enlazar(self.disp.anterior, previa)
        self.disp.enlazar(self.disp.actual, version)
        motivo = ""
        codigo, salida = self._secre(vdir, ["migrar"])
        if codigo != 0:
            motivo = "la migración del estado falla"
        if not motivo:
            try:
                self._activar(vdir)
            except ErrorActualizar as exc:
                motivo = str(exc)
        if not motivo:
            self._fase("probando", version)
            motivo = self.probar(vdir, errores_antes, exigir_plugin=plugin_antes)
        if not motivo:
            entrada = self._registrar(version, "hecho", "", previa or "")
            est = self.estado()
            est.disponible = {}
            est.guardar(self.raiz)
            self._podar()
            self.avisar(f"La secre se ha actualizado a {version}.")
            return {"ok": True, **entrada}
        return self._volver(version, previa, instantanea, motivo, exigir_plugin=plugin_antes)

    def _volver(self, version: str, previa: str | None, instantanea: Path | None, motivo: str,
                exigir_plugin: bool = False) -> dict:
        if not previa:
            entrada = self._registrar(version, "error", motivo)
            return {"ok": False, **entrada}
        self._fase("vuelta_atras", version)
        self.disp.enlazar(self.disp.actual, previa)
        if instantanea is not None:
            self._restaurar(instantanea)
        try:
            self._activar(self.disp.vdir(previa))
            sigue_mal = self.probar(self.disp.vdir(previa), None, exigir_plugin=exigir_plugin)
        except ErrorActualizar as exc:
            sigue_mal = str(exc)
        if sigue_mal:
            motivo = f"{motivo}; y la versión anterior tampoco arranca: {sigue_mal}"
        entrada = self._registrar(version, "vuelta_atras", motivo, previa)
        self.avisar(f"He probado la versión {version}, fallaba ({motivo}) y he vuelto a {previa}.")
        try:
            self.informar({"version": version, "desde": previa, "motivo": motivo,
                           "canal": self.estado().canal, "fase": "probando"})
        except Exception:  # noqa: BLE001 — el informe no puede romper la vuelta atrás
            pass
        return {"ok": False, **entrada}

    def volver(self) -> dict:
        """`secre actualizar --volver`: a la versión anterior, a propósito."""
        with cerrojo(self.raiz / "actualizar.lock"):
            actual, previa = self.disp.apunta(self.disp.actual), self.disp.apunta(self.disp.anterior)
            if not previa or previa == actual:
                return {"ok": False, "detalle": "No hay versión anterior a la que volver"}
            self.disp.enlazar(self.disp.anterior, actual)
            self.disp.enlazar(self.disp.actual, previa)
            try:
                self._activar(self.disp.vdir(previa))
                motivo = self.probar(self.disp.vdir(previa), None)
            except ErrorActualizar as exc:
                motivo = str(exc)
            entrada = self._registrar(previa, "hecho" if not motivo else "error", motivo or "vuelta a mano", actual)
            return {"ok": not motivo, **entrada}

    def _podar(self) -> None:
        """Se quedan `actual` y `anterior`; lo demás (y sus instantáneas) se borra."""
        vivas = {self.disp.apunta(self.disp.actual), self.disp.apunta(self.disp.anterior)}
        for vdir in self.disp.versiones.iterdir() if self.disp.versiones.exists() else ():
            if vdir.name.startswith(".") or vdir.name in vivas:
                continue
            _escribible(vdir)
            shutil.rmtree(vdir, ignore_errors=True)
        inst = self.disp.base / "instantaneas"
        for copia in inst.iterdir() if inst.exists() else ():
            if copia.name not in vivas:
                shutil.rmtree(copia, ignore_errors=True)


def hermes_id(commit: str, parches: list[Path]) -> str:
    """El mismo nombre que da `scripts/instalar.sh` (`hermes_id`): commit y hash de los parches."""
    if not parches:
        return commit
    h = hashlib.sha256(b"".join(p.read_bytes() for p in parches)).hexdigest()[:8]
    return f"{commit}-{h}"


def _tamano(raiz: Path) -> int:
    total = 0
    for dirpath, _, filenames in os.walk(raiz):
        for nombre in filenames:
            try:
                total += (Path(dirpath) / nombre).lstat().st_size
            except OSError:
                pass
    return total


def _solo_lectura(raiz: Path) -> None:
    for dirpath, dirnames, filenames in os.walk(raiz):
        for nombre in filenames:
            ruta = Path(dirpath) / nombre
            if not ruta.is_symlink():
                os.chmod(ruta, ruta.stat().st_mode & ~0o222)
        if Path(dirpath) != raiz:
            os.chmod(dirpath, Path(dirpath).stat().st_mode & ~0o222)


def _escribible(raiz: Path) -> None:
    for dirpath, dirnames, filenames in os.walk(raiz):
        os.chmod(dirpath, Path(dirpath).stat().st_mode | 0o200)


def cambiar(raiz: Path, *, canal: str | None = None, automatico: bool | None = None,
            fuente: str | None = None) -> Estado:
    est = Estado.leer(raiz)
    if canal is not None:
        if canal not in CANALES:
            raise ErrorActualizar(f"canal desconocido: {canal} (nightly o estable)")
        est.canal = canal
    if automatico is not None:
        est.automatico = automatico
    if fuente is not None:
        est.fuente = fuente.strip()
    est.guardar(raiz)
    return est
