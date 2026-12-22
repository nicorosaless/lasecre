"""`secre setup`: los pasos para dejar una instancia lista (contrato v1 §4).

Cada paso es una función que devuelve el dict del contrato:

    {"ok": bool, "paso": "<paso>", "estado": "hecho"|"pendiente"|"error",
     "detalle": "…", "accion_humana": {…}}   # accion_humana solo si hace falta

La misma API la usan la CLI (`lasecre/cli.py`), la web de bienvenida
(`lasecre/asistente_web.py`) y el agente del usuario. Todo lo de fuera
(procesos, HTTP, rutas, reloj) entra por `Entorno`, que en producción sale de
las variables de entorno (`Entorno.desde_os`):

- `SECRE_PERFIL`: la ruta del perfil de Hermes (por defecto
  `~/.hermes/profiles/secre`); su último segmento es el nombre del perfil y el
  de la raíz de estado (`~/.local/state/<nombre>`, o `SECRETARIA_RAIZ_ESTADO`).
- `SECRE_TAILSCALE`, `SECRE_SYSTEMCTL`, `SECRE_LAUNCHCTL`: los binarios (en
  macOS, sin `tailscale` en el PATH, la CLI de la app de Tailscale).
- `SECRE_SERVICIOS`: `systemd` (Linux, por defecto) o `launchd` (macOS, por
  defecto allí); `SECRE_LAUNCHD_PREFIJO` cambia las etiquetas de launchd
  (`lasecre/unidades.py`).
- `SECRE_HERMES`: el venv de Hermes Agent; su `bin/hermes` hace el login de
  ChatGPT. Sin ella, el `.hermes` de la versión instalada (lo deja
  `scripts/instalar.sh`), el venv del propio proceso si trae Hermes, o el de
  `~/.hermes/hermes-agent` solo si existe (`hermes_venv_por_defecto`).
- `SECRE_COMPOSIO_URL`: sustituye `https://backend.composio.dev`.
- `SECRE_PUERTO_ENLACE`: el puerto local del enlace (8649).

Los secretos (clave de Composio y del modelo) van al `.env` del perfil (0600) y
no salen nunca en la respuesta.

La API de Composio que se usa (v3.1, cabecera `x-api-key` con la clave del
proyecto, según docs.composio.dev el 10 de diciembre de 2026):

- `GET /api/v3.1/auth_configs?limit=1`: la comprobación barata de la clave.
- `GET /api/v3.1/auth_configs?toolkit_slug=<app>&is_composio_managed=true` y,
  si no hay ninguno activo, `POST /api/v3.1/auth_configs` con
  `{"toolkit": {"slug"}, "auth_config": {"type": "use_composio_managed_auth"}}`
  (responde `{"auth_config": {"id"}}`).
- `GET /api/v3.1/connected_accounts?user_ids=<usuario>&limit=200`: la doc dice
  que `toolkit_slugs`, `statuses` y `user_ids` son listas, pero no cómo van en
  la query; por eso solo se filtra por usuario (un valor) y el resto se filtra
  aquí (`toolkit.slug`, `status == "ACTIVE"`).
- `POST /api/v3.1/connected_accounts/link` con `{auth_config_id, user_id}`:
  devuelve `redirect_url`, el enlace de consentimiento.

El usuario de Composio es `default`, el mismo que usa `lasecre/composio.py`
cuando el proyecto no dice otro.
"""

from __future__ import annotations

import importlib
import json
import os
import re
import secrets
import shlex
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from dataclasses import replace, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable
from urllib.parse import quote

from lasecre import instancia as inst_mod
from lasecre import unidades as uni
from lasecre.util.fs import escribir_atomico

PASOS = ("dueno", "modelo", "composio", "apps", "servicios", "emparejar")
PUERTO_ENLACE = 8649
PUERTO_SERVE = 8469
COMPOSIO_URL = "https://backend.composio.dev"
USUARIO_COMPOSIO = "default"
APPS = {"gmail": "Gmail", "googlecalendar": "Google Calendar"}
SERVICIO_APP = {"gmail": "gmail", "googlecalendar": "google_calendar"}  # el de `conexiones.tabla_para_la_app()`
TIMEOUT_HTTP_S = 15.0
ESPERA_CODIGO_S = 20.0
VIDA_LOGIN_S = 14 * 60  # Hermes espera 15 min al código; uno más viejo no se reutiliza
URL_CODEX = "https://auth.openai.com/codex/device"

# Proveedores de Hermes con clave de API y la variable donde la lee
# (`hermes_cli/auth.py`, `api_key_env_vars`; la primera de cada lista).
PROVEEDORES_CLAVE = {
    "anthropic": "ANTHROPIC_API_KEY",
    "gemini": "GOOGLE_API_KEY",
    "openrouter": "OPENROUTER_API_KEY",
    "deepseek": "DEEPSEEK_API_KEY",
    "openai-api": "OPENAI_API_KEY",
    "xai": "XAI_API_KEY",
    "zai": "GLM_API_KEY",
    "kimi-coding": "KIMI_API_KEY",
    "minimax": "MINIMAX_API_KEY",
    "alibaba": "DASHSCOPE_API_KEY",
    "nvidia": "NVIDIA_API_KEY",
    "huggingface": "HF_TOKEN",
    "lmstudio": "LM_API_KEY",
    "ai-gateway": "AI_GATEWAY_API_KEY",
}
CODEX = "openai-codex"
CUSTOM = "custom"  # OpenAI-compatible con `api:`; la clave, opcional, en SECRE_MODELO_CLAVE
CLAVE_SIN_PROVEEDOR = "SECRE_MODELO_CLAVE"
POR_DEFECTO_CODEX = ("gpt-6.2-sol", "low")

# Los módulos con nombre del contrato §2, por si `lasecre/modulo.py` no está.
MODULOS_CONTRATO = frozenset({"t3", "escritorio", "navegador", "cuotas", "caja",
                              "tareas", "whatsapp", "voz"})

# La capa de la instancia (`config/instancia/`, solo en una instancia privada): lo que una
# instancia añade al núcleo en cada `secre setup servicios`, también al actualizarse.
#   servicios         ejecutable: se lanza después de escribir el perfil del núcleo y antes
#                     de instalar las unidades; puede reescribir el perfil y poner las suyas.
#   nucleo-fuera.txt  unidades del núcleo que la instancia sustituye (una por línea, sin
#                     sufijo): ni se instalan ni se esperan.
CAPA = "instancia"
CAPA_GANCHO = "servicios"
CAPA_FUERA = "nucleo-fuera.txt"

_MARCADOR = re.compile(r"@([A-Z][A-Z0-9_]*)@")
_CLAVE_ENV = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)=(.*)$")
_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
_CODIGO = re.compile(r"\b([A-Z0-9]{4,}-[A-Z0-9]{4,})\b")


class PlantillaIncompleta(ValueError):
    """Una plantilla tiene marcadores `@CLAVE@` sin valor."""

    def __init__(self, faltan: list[str]):
        self.faltan = faltan
        super().__init__("faltan valores para " + ", ".join(f"@{m}@" for m in faltan))


@dataclass(frozen=True)
class Resultado:
    codigo: int
    salida: str
    error: str


def _ejecutar(orden: list[str], entorno: dict | None = None) -> Resultado:
    env = {**os.environ, **(entorno or {})}
    try:
        p = subprocess.run(orden, capture_output=True, text=True, timeout=60, env=env,
                           stdin=subprocess.DEVNULL)
    except FileNotFoundError:
        return Resultado(127, "", f"no existe {orden[0]}")
    except (OSError, subprocess.TimeoutExpired) as exc:
        return Resultado(1, "", f"{orden[0]}: {type(exc).__name__}")
    return Resultado(p.returncode, p.stdout, p.stderr)


def _ejecutar_capa(orden: list[str], entorno: dict | None = None) -> Resultado:
    """Como `_ejecutar`, con más plazo: el gancho de la capa de la instancia
    (`config/instancia/servicios`) instala unidades y crons, y tarda minutos."""
    env = {**os.environ, **(entorno or {})}
    try:
        p = subprocess.run(orden, capture_output=True, text=True, timeout=1800, env=env,
                           stdin=subprocess.DEVNULL)
    except FileNotFoundError:
        return Resultado(127, "", f"no existe {orden[0]}")
    except (OSError, subprocess.TimeoutExpired) as exc:
        return Resultado(1, "", f"{orden[0]}: {type(exc).__name__}")
    return Resultado(p.returncode, p.stdout, p.stderr)


def _http(metodo: str, url: str, cabeceras: dict, cuerpo: bytes | None, timeout: float) -> tuple[int, Any]:
    """(estado HTTP, JSON o None). Estado 0: no hubo respuesta."""
    from lasecre.util import http

    peticion = urllib.request.Request(url, data=cuerpo, headers=cabeceras, method=metodo)
    try:
        r = http.pedir(peticion, timeout=timeout)
    except (OSError, urllib.error.URLError, ValueError):
        return 0, None
    try:
        return r.estado, r.json()
    except ValueError:
        return r.estado, None


def _lanzar(orden: list[str], entorno: dict, log: Path) -> int:
    """Lanza un proceso suelto (sin TTY) con su salida a `log`; devuelve el pid.

    Sin TTY, Python guarda lo que imprime hasta llenar el buffer: Hermes enseña el código de
    ChatGPT y se queda esperando, así que sin `PYTHONUNBUFFERED` el código no llega nunca al log.
    """
    log.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(log, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        p = subprocess.Popen(orden, env={**os.environ, "PYTHONUNBUFFERED": "1", **entorno}, stdin=subprocess.DEVNULL,
                             stdout=fd, stderr=subprocess.STDOUT, start_new_session=True)
    finally:
        os.close(fd)
    return p.pid


def _vivo(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _trae_hermes(venv: Path) -> bool:
    return (venv / "bin" / "python").exists() and (venv / "bin" / "hermes").exists()


def hermes_venv_por_defecto(home: Path, repo: Path) -> Path:
    """El venv de Hermes cuando no hay `SECRE_HERMES`. Nunca uno que no existe,
    salvo que no haya ninguno: entonces `sys.prefix`, y `servicios` lo dice
    claro (`Entorno.hermes_listo`) en vez de escribir una unidad rota."""
    propio = Path(sys.prefix)
    for candidato in (repo / ".hermes", propio, home / ".hermes" / "hermes-agent" / "venv"):
        if _trae_hermes(candidato):
            return candidato.resolve()
    return propio


@dataclass
class Entorno:
    home: Path
    perfil: Path
    raiz: Path
    repo: Path
    unidades: Path
    plantillas: Path
    tailscale: str = "tailscale"
    systemctl: str = "systemctl"
    servicios: str = "systemd"          # o "launchd" (macOS)
    launchctl: str = "launchctl"
    prefijo_launchd: str = uni.PREFIJO
    dominio_launchd: str = ""
    hermes_venv: Path = Path("/nonexistent/hermes-venv")
    composio_url: str = COMPOSIO_URL
    puerto: int = PUERTO_ENLACE
    python: str = sys.executable
    ejecutar: Callable[..., Resultado] = _ejecutar
    ejecutar_capa: Callable[..., Resultado] = _ejecutar_capa
    http: Callable[..., tuple[int, Any]] = _http
    lanzar: Callable[[list[str], dict, Path], int] = _lanzar
    vivo: Callable[[int], bool] = _vivo
    dormir: Callable[[float], None] = time.sleep
    ahora: Callable[[], float] = time.time
    espera_codigo_s: float = ESPERA_CODIGO_S
    # Las de A1 (`lasecre/dispositivos.py`, `lasecre/util/qr.py`); None: se importan al usarlas.
    dispositivos: Callable[[Path], Any] | None = None
    enlace: Callable[[str, str], str] | None = None
    qr_texto: Callable[[str], str] | None = None
    qr_svg: Callable[[str], str] | None = None
    _modulos_validos: Callable[[], set[str]] | None = field(default=None, repr=False)
    # La capa de la instancia (`config/instancia` de la versión): solo existe en una
    # versión de una instancia privada (el repo público no la trae, config/lasecre/publico.txt).
    # La pone `desde_os`; un Entorno hecho a mano (los tests) no tiene capa.
    capa: Path | None = None

    @property
    def nombre_perfil(self) -> str:
        return self.perfil.name

    @property
    def hermes(self) -> str:
        return str(self.hermes_venv / "bin" / "hermes")

    @property
    def env(self) -> Path:
        return self.perfil / ".env"

    @property
    def es_mac(self) -> bool:
        return self.servicios == "launchd"

    def gestor(self):
        """systemd de usuario o launchd, con `ejecutar` de este entorno."""
        def correr(orden: list[str]) -> tuple[int, str, str]:
            r = self.ejecutar(orden)
            return r.codigo, r.salida, r.error

        if self.es_mac:
            return uni.Launchd(correr, launchctl=self.launchctl, home=self.home, prefijo=self.prefijo_launchd,
                               dominio=self.dominio_launchd, dormir=self.dormir,
                               extra={"SECRE_TAILSCALE": self.tailscale} if self.tailscale != "tailscale" else {})
        return uni.Systemd(correr, systemctl=self.systemctl, directorio=self.unidades)

    @classmethod
    def desde_os(cls, env: dict | None = None) -> "Entorno":
        env = os.environ if env is None else env
        home = Path(env.get("HOME") or Path.home())
        perfil = Path(env.get("SECRE_PERFIL") or home / ".hermes" / "profiles" / "secre").expanduser()
        raiz = Path(env.get("SECRETARIA_RAIZ_ESTADO") or home / ".local" / "state" / perfil.name)
        repo = Path(__file__).resolve().parent.parent
        return cls(
            home=home, perfil=perfil, raiz=raiz, repo=repo,
            unidades=home / ".config" / "systemd" / "user",
            plantillas=repo / "config" / "nucleo",
            tailscale=uni.tailscale_defecto(env),
            systemctl=env.get("SECRE_SYSTEMCTL") or "systemctl",
            servicios=env.get("SECRE_SERVICIOS") or uni.sistema_defecto(),
            launchctl=env.get("SECRE_LAUNCHCTL") or "launchctl",
            prefijo_launchd=env.get("SECRE_LAUNCHD_PREFIJO") or uni.PREFIJO,
            dominio_launchd=env.get("SECRE_LAUNCHD_DOMINIO") or "",
            hermes_venv=Path(env.get("SECRE_HERMES") or hermes_venv_por_defecto(home, repo)),
            composio_url=(env.get("SECRE_COMPOSIO_URL") or COMPOSIO_URL).rstrip("/"),
            puerto=int(env.get("SECRE_PUERTO_ENLACE") or PUERTO_ENLACE),
            capa=repo / "config" / CAPA,
        )

    def hermes_listo(self) -> str | None:
        """None si el venv de Hermes y el Python del enlace existen; si no, qué falta.

        `servicios` lo mira antes de escribir nada: una unidad con un
        `ExecStart` que no existe deja el gateway en 203/EXEC."""
        python = self.hermes_venv / "bin" / "python"
        if not python.exists():
            return (f"No encuentro Hermes en {self.hermes_venv} (falta bin/python). "
                    "Vuelve a lanzar scripts/instalar.sh o pon SECRE_HERMES con su venv")
        if not Path(self.python).exists():
            return f"No encuentro el Python del enlace ({self.python})"
        return None

    # --- dependencias perezosas ------------------------------------------

    def _dispositivos(self):
        if self.dispositivos is not None:
            return self.dispositivos(self.raiz)
        from lasecre.dispositivos import Dispositivos
        return Dispositivos(self.raiz)

    def _enlace(self, url: str, codigo: str) -> str:
        if self.enlace is not None:
            return self.enlace(url, codigo)
        from lasecre import dispositivos
        return dispositivos.enlace(url, codigo)

    def _qr_texto(self, datos: str) -> str:
        if self.qr_texto is not None:
            return self.qr_texto(datos)
        from lasecre.util import qr
        return qr.texto_terminal(datos)

    def _qr_svg(self, datos: str) -> str:
        if self.qr_svg is not None:
            return self.qr_svg(datos)
        from lasecre.util import qr
        return qr.svg(datos)


def _modulos_reales(ent: Entorno) -> set[str]:
    """Los de `lasecre/modulo.py` (o los del contrato si aún no está) y los slugs de los packs."""
    try:
        nombres = set(importlib.import_module("lasecre.modulo").MODULOS)
    except (ImportError, AttributeError):
        nombres = set(MODULOS_CONTRATO)
    try:
        catalogo = json.loads((ent.repo / "packs" / "catalogo.json").read_text(encoding="utf-8"))
        nombres |= {p["slug"] for p in catalogo.get("packs", []) if isinstance(p, dict) and p.get("slug")}
    except (OSError, ValueError, AttributeError, TypeError):
        pass
    return nombres


# `ent.modulos_validos()` da los nombres válidos; en tests se sustituye con `ent.modulos_validos = f`.
Entorno.modulos_validos = property(  # type: ignore[attr-defined]
    lambda self: self._modulos_validos or (lambda: _modulos_reales(self)),
    lambda self, f: setattr(self, "_modulos_validos", f),
)


# --- respuestas ----------------------------------------------------------

def _paso(paso: str, estado: str, detalle: str, accion: dict | None = None, **extra) -> dict:
    r = {"ok": estado != "error", "paso": paso, "estado": estado}
    if accion:
        r["accion_humana"] = accion
    r["detalle"] = detalle
    r.update(extra)
    return r


def _instancia(ent: Entorno) -> inst_mod.Instancia | None:
    return inst_mod.leer(ent.raiz)


def _cambiar(ent: Entorno, **cambios) -> inst_mod.Instancia:
    ent.raiz.mkdir(parents=True, exist_ok=True)
    os.chmod(ent.raiz, 0o700)
    return inst_mod.cambiar(ent.raiz, **cambios)


# --- .env y plantillas ---------------------------------------------------

def leer_env(ruta: Path) -> dict[str, str]:
    try:
        lineas = Path(ruta).read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return {}
    valores = {}
    for linea in lineas:
        m = _CLAVE_ENV.match(linea.strip())
        if m:
            valores[m.group(1)] = m.group(2).strip().strip("'\"")
    return valores


def _escribir_env(ruta: Path, texto: str) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    escribir_atomico(ruta, texto, modo=0o600)
    os.chmod(ruta, 0o600)


def poner_env(ruta: Path, clave: str, valor: str) -> None:
    """Pone `clave=valor` en el `.env` (0600): cambia su línea o la añade."""
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", clave) or any(c in valor for c in "\r\n\0"):
        raise ValueError("clave o valor no válidos para un .env")
    ruta = Path(ruta)
    lineas = ruta.read_text(encoding="utf-8").splitlines() if ruta.exists() else []
    nueva, puesta = f"{clave}={valor}", False
    for i, linea in enumerate(lineas):
        m = _CLAVE_ENV.match(linea.strip())
        if m and m.group(1) == clave:
            lineas[i], puesta = nueva, True
    if not puesta:
        lineas.append(nueva)
    _escribir_env(ruta, "\n".join(lineas) + "\n")


def completar_env(ruta: Path, plantilla: str) -> list[str]:
    """Añade las claves de `plantilla` que falten. Nunca toca una línea que ya está."""
    ruta = Path(ruta)
    actual = ruta.read_text(encoding="utf-8") if ruta.exists() else ""
    hay = set(leer_env(ruta))
    faltan = [l.strip() for l in plantilla.splitlines()
              if (m := _CLAVE_ENV.match(l.strip())) and m.group(1) not in hay]
    if faltan or not ruta.exists():
        if actual and not actual.endswith("\n"):
            actual += "\n"
        _escribir_env(ruta, actual + "".join(f"{l}\n" for l in faltan))
    else:
        os.chmod(ruta, 0o600)
    return [l.split("=", 1)[0] for l in faltan]


def renderizar(texto: str, valores: dict[str, str]) -> str:
    """Sustituye cada `@CLAVE@`; si alguna no tiene valor, `PlantillaIncompleta`."""
    faltan = sorted({m for m in _MARCADOR.findall(texto) if valores.get(m) is None})
    if faltan:
        raise PlantillaIncompleta(faltan)
    return _MARCADOR.sub(lambda m: str(valores[m.group(1)]), texto)


# --- tailscale -----------------------------------------------------------

def _tailscale_estado(ent: Entorno) -> tuple[dict | None, str]:
    r = ent.ejecutar([ent.tailscale, "status", "--json"])
    if r.codigo == 127:
        return None, "Tailscale no está instalado"
    try:
        datos = json.loads(r.salida)
    except ValueError:
        return None, (r.error.strip() or "Tailscale no responde")[:200]
    return (datos if isinstance(datos, dict) else None), ""


def _tailscale_usuario(datos: dict) -> tuple[str, str] | None:
    yo = datos.get("Self") or {}
    usuario = (datos.get("User") or {}).get(str(yo.get("UserID")))
    if not isinstance(usuario, dict) or not usuario.get("LoginName"):
        return None
    return usuario["LoginName"], usuario.get("DisplayName") or usuario["LoginName"]


def _tailscale_pendiente(datos: dict | None, motivo: str, mac: bool = False) -> dict:
    url = (datos or {}).get("AuthURL")
    if url:
        accion = {"tipo": "enlace", "url": url, "texto": "Entra en Tailscale"}
    elif mac:
        accion = {"tipo": "orden", "orden": "open -a Tailscale",
                  "texto": "Abre la app de Tailscale y entra con tu cuenta"}
    else:
        accion = {"tipo": "orden", "orden": "sudo tailscale up", "texto": "Conecta esta máquina a Tailscale"}
    return _paso("dueno", "pendiente", motivo, accion)


def _tailscale_listo(ent: Entorno) -> tuple[dict | None, dict | None]:
    """(datos, None) si Tailscale está en marcha con sesión; si no, (datos, respuesta pendiente)."""
    datos, motivo = _tailscale_estado(ent)
    if datos is None:
        return None, _tailscale_pendiente(None, motivo, ent.es_mac)
    if datos.get("BackendState") != "Running" or not _tailscale_usuario(datos):
        return datos, _tailscale_pendiente(datos, "Tailscale no tiene la sesión abierta", ent.es_mac)
    return datos, None


# --- pasos ---------------------------------------------------------------

def dueno(ent: Entorno, login: str | None = None) -> dict:
    """El dueño: `login` o el de la sesión de Tailscale de esta máquina."""
    if login:
        login = login.strip()
        inst = _cambiar(ent, dueno_login=login)
        return _paso("dueno", "hecho", f"{inst.dueno_nombre or login} ({login})"
                     if inst.dueno_nombre else login)
    datos, pendiente = _tailscale_listo(ent)
    if pendiente:
        return pendiente
    login, nombre = _tailscale_usuario(datos)
    _cambiar(ent, dueno_login=login, dueno_nombre=nombre)
    return _paso("dueno", "hecho", f"{nombre} ({login})")


def _estado_dueno(ent: Entorno) -> dict:
    inst = _instancia(ent)
    if inst and inst.dueno_login:
        nombre = inst.dueno_nombre
        return _paso("dueno", "hecho", f"{nombre} ({inst.dueno_login})" if nombre else inst.dueno_login)
    _, pendiente = _tailscale_listo(ent)
    return pendiente or _paso("dueno", "pendiente", "Falta guardar el dueño: secre setup dueno")


def _codex_conectado(ent: Entorno) -> bool:
    """Hermes guarda el login de ChatGPT en `<perfil>/auth.json` (`providers` o `credential_pool`)."""
    try:
        datos = json.loads((ent.perfil / "auth.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if not isinstance(datos, dict):
        return False
    return bool((datos.get("providers") or {}).get(CODEX) or (datos.get("credential_pool") or {}).get(CODEX))


def _login_codex_log(ent: Entorno) -> Path:
    return ent.raiz / "setup" / "login-codex.log"


def _login_codex_meta(ent: Entorno) -> Path:
    return ent.raiz / "setup" / "login-codex.json"


def _codigo_del_log(ruta: Path) -> tuple[str, str] | None:
    try:
        texto = _ANSI.sub("", ruta.read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return None
    url = re.search(r"https://\S+/codex/device\S*", texto)
    tras = texto.split("code", 1)[1] if "code" in texto else texto
    codigo = _CODIGO.search(tras)
    return (url.group(0) if url else URL_CODEX, codigo.group(1)) if codigo else None


def _orden_codex(ent: Entorno) -> dict:
    """La orden a mano, con la ruta entera: `hermes` no está en el PATH de nadie
    (instalar.sh solo deja `secre`)."""
    orden = f"HERMES_HOME={shlex.quote(str(ent.perfil))} {shlex.quote(ent.hermes)} auth add {CODEX}"
    return {"tipo": "orden", "orden": orden, "texto": "Entra con tu cuenta de ChatGPT"}


def _accion_codigo(url: str, codigo: str) -> dict:
    return {"tipo": "codigo", "url": url, "codigo": codigo,
            "texto": "Entra con tu cuenta de ChatGPT y escribe el código"}


def _login_en_curso(ent: Entorno) -> dict | None:
    try:
        meta = json.loads(_login_codex_meta(ent).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if ent.ahora() - float(meta.get("inicio", 0)) > VIDA_LOGIN_S or not ent.vivo(int(meta.get("pid", 0))):
        return None
    hallado = _codigo_del_log(_login_codex_log(ent))
    return _accion_codigo(*hallado) if hallado else None


def _login_codex(ent: Entorno) -> dict:
    """Lanza `hermes auth add openai-codex` sin TTY y lee de su salida el código de dispositivo.

    Hermes imprime la URL y el código y se queda esperando (hasta 15 min) a
    que la persona lo escriba; cuando lo hace, guarda la sesión en el
    `auth.json` del perfil. Si el código no sale a tiempo, la orden a mano.
    """
    en_curso = _login_en_curso(ent)
    if en_curso:
        return en_curso
    ent.perfil.mkdir(parents=True, exist_ok=True)
    os.chmod(ent.perfil, 0o700)
    log = _login_codex_log(ent)
    log.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(log.parent, 0o700)
    try:
        pid = ent.lanzar([ent.hermes, "auth", "add", CODEX], {"HERMES_HOME": str(ent.perfil)}, log)
    except OSError:
        return _orden_codex(ent)
    escribir_atomico(_login_codex_meta(ent), json.dumps({"pid": pid, "inicio": ent.ahora()}), modo=0o600)
    limite = time.monotonic() + ent.espera_codigo_s
    while True:
        hallado = _codigo_del_log(log)
        if hallado:
            return _accion_codigo(*hallado)
        if not ent.vivo(pid) or time.monotonic() >= limite:
            return _orden_codex(ent)
        ent.dormir(0.3)


# Dónde lista cada proveedor sus modelos con la clave de la persona (las URL base
# de `hermes_cli/auth.py` + `/models`, formato OpenAI `{"data": [{"id"}]}` salvo
# donde se dice). Sin entrada: no se sugiere nada y el ID se escribe a mano.
# La respuesta valida la clave de paso: 401/403 es que no vale.
LISTADO_MODELOS: dict[str, tuple[str, str]] = {
    "anthropic": ("https://api.anthropic.com/v1/models?limit=1000", "anthropic"),
    "gemini": ("https://generativelanguage.googleapis.com/v1beta/models?pageSize=1000", "google"),
    "openrouter": ("https://openrouter.ai/api/v1/models", "bearer"),
    "openai-api": ("https://api.openai.com/v1/models", "bearer"),
    "deepseek": ("https://api.deepseek.com/v1/models", "bearer"),
    "xai": ("https://api.x.ai/v1/models", "bearer"),
    "nvidia": ("https://integrate.api.nvidia.com/v1/models", "bearer"),
    "huggingface": ("https://router.huggingface.co/v1/models", "bearer"),
    "ai-gateway": ("https://ai-gateway.vercel.sh/v1/models", "bearer"),
    "lmstudio": ("http://127.0.0.1:1234/v1/models", "bearer"),
}
# El listado de OpenRouter es público: la clave se comprueba aparte.
COMPROBAR_CLAVE = {"openrouter": "https://openrouter.ai/api/v1/key"}
MAX_MODELOS = 500


def _cabeceras_modelos(estilo: str, clave: str) -> dict:
    cab = {"accept": "application/json"}
    if not clave:
        return cab
    if estilo == "anthropic":
        return {**cab, "x-api-key": clave, "anthropic-version": "2023-06-01"}
    if estilo == "google":
        return {**cab, "x-goog-api-key": clave}
    return {**cab, "authorization": f"Bearer {clave}"}


def _ids_modelos(datos: Any) -> list[str]:
    if not isinstance(datos, dict):
        return []
    ids = []
    for m in datos.get("data") or []:
        if isinstance(m, dict) and isinstance(m.get("id"), str):
            ids.append(m["id"])
    for m in datos.get("models") or []:  # Gemini: {"models": [{"name": "models/…", "supportedGenerationMethods"}]}
        if not isinstance(m, dict) or not isinstance(m.get("name"), str):
            continue
        metodos = m.get("supportedGenerationMethods")
        if metodos is None or "generateContent" in metodos:
            ids.append(m["name"].removeprefix("models/"))
    return sorted(set(ids))[:MAX_MODELOS]


def modelos_disponibles(ent: Entorno, proveedor: str, clave: str | None = None, api: str | None = None) -> dict:
    """Los modelos que ofrece `proveedor` a esta clave (o a la guardada en el `.env`).

    `{"ok", "proveedor", "modelos": [...], "clave": "valida"|"rechazada"|"sin_comprobar", "detalle"}`.
    Nunca inventa IDs: sin endpoint de listado, `modelos` va vacío. La clave no sale."""
    proveedor = (proveedor or "").strip()
    base = {"ok": True, "proveedor": proveedor}
    if proveedor == CODEX:
        return {**base, "modelos": [POR_DEFECTO_CODEX[0]], "clave": "sin_comprobar",
                "detalle": "Con ChatGPT no hace falta clave; el recomendado ya va puesto"}
    if proveedor not in PROVEEDORES_CLAVE and proveedor != CUSTOM:
        return {"ok": False, "proveedor": proveedor, "modelos": [], "clave": "sin_comprobar",
                "detalle": f"No conozco el proveedor «{proveedor}»"}
    clave = (clave or "").strip() or leer_env(ent.env).get(variable_clave(proveedor), "")
    if proveedor == CUSTOM:
        if not (api or "").startswith(("http://", "https://")):
            return {**base, "modelos": [], "clave": "sin_comprobar", "detalle": "Falta la URL (…/v1)"}
        url, estilo = api.rstrip("/") + "/models", "bearer"
    elif proveedor in LISTADO_MODELOS:
        url, estilo = LISTADO_MODELOS[proveedor]
    else:
        return {**base, "modelos": [], "clave": "sin_comprobar",
                "detalle": f"{proveedor} no da la lista de modelos: escribe el ID tal como lo da su web"}
    if not clave and proveedor not in (CUSTOM, "lmstudio"):
        return {**base, "modelos": [], "clave": "sin_comprobar", "detalle": f"Falta la clave de {proveedor}"}
    cab = _cabeceras_modelos(estilo, clave)
    estado, datos = ent.http("GET", url, cab, None, TIMEOUT_HTTP_S)
    if estado == 200 and proveedor in COMPROBAR_CLAVE and clave:
        estado_clave, _ = ent.http("GET", COMPROBAR_CLAVE[proveedor], cab, None, TIMEOUT_HTTP_S)
        if estado_clave in (401, 403):
            estado = estado_clave
    if estado in (401, 403):
        return {**base, "modelos": [], "clave": "rechazada", "detalle": f"{proveedor} no acepta esa clave"}
    if estado != 200:
        motivo = f"HTTP {estado}" if estado else "sin respuesta"
        return {**base, "modelos": [], "clave": "sin_comprobar",
                "detalle": f"No pude pedir la lista a {proveedor} ({motivo}); escribe el ID a mano"}
    modelos = _ids_modelos(datos)
    return {**base, "modelos": modelos, "clave": "valida" if clave else "sin_comprobar",
            "detalle": f"{len(modelos)} modelo(s) de {proveedor}"}


def variable_clave(proveedor: str | None) -> str:
    """La variable del `.env` con la clave del modelo (`@MODELO_CLAVE_ENV@`)."""
    return PROVEEDORES_CLAVE.get(proveedor or "", CLAVE_SIN_PROVEEDOR)


GATEWAY = "lasecre-gateway.service"


def modelo(ent: Entorno, proveedor: str, modelo: str | None = None, razonamiento: str | None = None,
           clave: str | None = None, api: str | None = None) -> dict:
    """Elige el modelo. La clave (si la hay) va al `.env`; el proveedor y el modelo a
    `instancia.toml`, de donde `servicios` los pasa al `config.yaml` del perfil."""
    proveedor = (proveedor or "").strip()
    if proveedor == CODEX:
        modelo = modelo or POR_DEFECTO_CODEX[0]
        razonamiento = razonamiento or POR_DEFECTO_CODEX[1]
    elif proveedor not in PROVEEDORES_CLAVE and proveedor != CUSTOM:
        return _paso("modelo", "error", f"No conozco el proveedor «{proveedor}». Vale {CODEX}, {CUSTOM} "
                     "(con --api) o uno de: " + ", ".join(sorted(PROVEEDORES_CLAVE)))
    elif not modelo:
        return _paso("modelo", "error", "Falta el modelo (--modelo)")
    if proveedor == CUSTOM and not (api or "").startswith(("http://", "https://")):
        return _paso("modelo", "error", "Con custom hace falta --api http(s)://…/v1")
    aviso = ""
    if proveedor != CODEX:
        variable = variable_clave(proveedor)
        if clave:
            if any(c in clave for c in "\r\n\0"):
                return _paso("modelo", "error", "La clave no es válida")
            # Antes de guardar: el listado del proveedor dice si la clave vale y qué modelos hay.
            lista = modelos_disponibles(ent, proveedor, clave=clave, api=api)
            if lista["clave"] == "rechazada":
                return _paso("modelo", "error", lista["detalle"])
            if lista["modelos"] and modelo not in lista["modelos"]:
                aviso = f" (ojo: «{modelo}» no sale en la lista de {proveedor}; revisa el nombre)"
            try:
                poner_env(ent.env, variable, clave.strip())
            except ValueError:
                return _paso("modelo", "error", "La clave no es válida")
        elif proveedor != CUSTOM and not leer_env(ent.env).get(variable):
            return _paso("modelo", "error", f"Falta la clave de {proveedor} (--clave-stdin)")
    _cambiar(ent, modelo_proveedor=proveedor, modelo=modelo, razonamiento=razonamiento,
             modelo_url=api if proveedor == CUSTOM else None)
    detalle = f"{proveedor} · {modelo}" + (f" · {razonamiento}" if razonamiento else "") + aviso
    gestor = ent.gestor()
    if gestor.instalada(GATEWAY):  # ya hay servicios: el perfil y el gateway, al día
        hecho = servicios(ent)
        if hecho["estado"] != "hecho":
            return _paso("modelo", "error", f"{detalle}; al reescribir el perfil: {hecho['detalle']}")
        if not gestor.reiniciar([GATEWAY]):
            return _paso("modelo", "error", f"{detalle}; no pude reiniciar {GATEWAY}")
    if proveedor == CODEX and not _codex_conectado(ent):
        return _paso("modelo", "pendiente", detalle + ": falta entrar con ChatGPT", _login_codex(ent))
    return _paso("modelo", "hecho", detalle)


def _estado_modelo(ent: Entorno) -> dict:
    inst = _instancia(ent)
    if not inst or not inst.modelo_proveedor:
        return _paso("modelo", "pendiente", "Falta elegir el modelo")
    detalle = f"{inst.modelo_proveedor} · {inst.modelo}"
    if inst.modelo_proveedor == CODEX:
        if _codex_conectado(ent):
            return _paso("modelo", "hecho", detalle)
        return _paso("modelo", "pendiente", detalle + ": falta entrar con ChatGPT", _login_en_curso(ent))
    variable = PROVEEDORES_CLAVE.get(inst.modelo_proveedor)
    if variable and not leer_env(ent.env).get(variable):
        return _paso("modelo", "pendiente", detalle + ": falta la clave")
    return _paso("modelo", "hecho", detalle)


def _composio(ent: Entorno, metodo: str, ruta: str, clave: str, cuerpo: dict | None = None) -> tuple[int, Any]:
    cabeceras = {"x-api-key": clave, "accept": "application/json"}
    datos = None
    if cuerpo is not None:
        cabeceras["content-type"] = "application/json"
        datos = json.dumps(cuerpo).encode()
    return ent.http(metodo, ent.composio_url + ruta, cabeceras, datos, TIMEOUT_HTTP_S)


def comprobar_composio(ent: Entorno, clave: str) -> tuple[bool | None, str]:
    """(True, …) clave buena; (False, …) rechazada; (None, …) no se pudo saber."""
    estado, _ = _composio(ent, "GET", "/api/v3.1/auth_configs?limit=1", clave)
    if estado == 200:
        return True, "La clave de Composio vale"
    if estado in (401, 403):
        return False, "Composio no acepta esa clave"
    return None, f"No pude hablar con Composio (HTTP {estado})" if estado else "No pude hablar con Composio"


# Directo a sus claves: la portada (platform.composio.dev) enseña otro producto, sin ellas o con
# una que no vale aquí. Pasa por el login y vuelve.
COMPOSIO_CLAVES = "https://dashboard.composio.dev/~/project/settings/api-keys"
SOLO_LEE = "Esa clave solo deja leer. Crea otra en Composio y marca «Write All»"
_ACCION_CLAVE_COMPOSIO = {"tipo": "enlace", "url": COMPOSIO_CLAVES,
                          "texto": "Crea una clave de API en Composio, con «Write All» marcado"}


def composio_solo_lee(ent: Entorno, clave: str) -> bool:
    """Composio crea las claves de solo lectura si no se marca «Write All». Mira el permiso antes
    que el cuerpo, así que con uno vacío contesta 403 (sin permiso) o 400 (con él) y no crea nada."""
    return any(_composio(ent, "POST", ruta, clave, {})[0] == 403 for ruta in (
        "/api/v3.1/auth_configs", "/api/v3.1/connected_accounts/link", "/api/v3.1/tools/execute/GMAIL_FETCH_EMAILS"))


def composio(ent: Entorno, clave: str | None = None) -> dict:
    nueva = bool(clave)
    clave = (clave or leer_env(ent.env).get("COMPOSIO_API_KEY") or "").strip()
    if not clave:
        return _paso("composio", "pendiente", "Falta la clave de Composio", _ACCION_CLAVE_COMPOSIO)
    valida, detalle = comprobar_composio(ent, clave)
    if not valida:
        return _paso("composio", "error", detalle)
    if nueva and composio_solo_lee(ent, clave):
        return _paso("composio", "error", SOLO_LEE)
    if nueva:
        try:
            poner_env(ent.env, "COMPOSIO_API_KEY", clave)
        except ValueError:
            return _paso("composio", "error", "La clave no es válida")
    return _paso("composio", "hecho", detalle)


def _conectadas(ent: Entorno, clave: str) -> set[str] | None:
    estado, datos = _composio(ent, "GET", f"/api/v3.1/connected_accounts?user_ids={quote(USUARIO_COMPOSIO)}"
                              "&limit=200", clave)
    if estado != 200 or not isinstance(datos, dict) or not isinstance(datos.get("items"), list):
        return None
    return {(c.get("toolkit") or {}).get("slug") for c in datos["items"]
            if isinstance(c, dict) and c.get("status") == "ACTIVE" and not c.get("is_disabled")}


def _auth_config(ent: Entorno, clave: str, app: str) -> str | None:
    estado, datos = _composio(ent, "GET", f"/api/v3.1/auth_configs?toolkit_slug={quote(app)}"
                              "&is_composio_managed=true", clave)
    if estado == 200 and isinstance(datos, dict):
        for c in datos.get("items") or []:
            if isinstance(c, dict) and c.get("id") and c.get("status", "ENABLED") == "ENABLED":
                return c["id"]
    estado, datos = _composio(ent, "POST", "/api/v3.1/auth_configs", clave,
                              {"toolkit": {"slug": app}, "auth_config": {"type": "use_composio_managed_auth"}})
    if estado in (200, 201) and isinstance(datos, dict):
        return (datos.get("auth_config") or {}).get("id")
    return None


def _enlace_conexion(ent: Entorno, clave: str, app: str, volver: str | None = None) -> str | None:
    id_config = _auth_config(ent, clave, app)
    if not id_config:
        return None
    cuerpo = {"auth_config_id": id_config, "user_id": USUARIO_COMPOSIO}
    if volver:
        cuerpo["callback_url"] = volver  # la app: el navegador vuelve solo
    estado, datos = _composio(ent, "POST", "/api/v3.1/connected_accounts/link", clave, cuerpo)
    if estado in (200, 201) and isinstance(datos, dict):
        return datos.get("redirect_url")
    return None


def apps(ent: Entorno, conectar: str | None = None, *, crear_enlace: bool = True,
         volver: str | None = None) -> dict:
    """Gmail y Calendar conectados en Composio. Con `conectar` (o la primera que falte),
    el enlace de consentimiento como `accion_humana`. `volver`: adónde vuelve el
    navegador tras el permiso (la app, `secre://…`), ya validado por quien llama."""
    if conectar is not None and conectar not in APPS:
        return _paso("apps", "error", f"Solo sé conectar {', '.join(APPS)}")
    clave = leer_env(ent.env).get("COMPOSIO_API_KEY")
    if not clave:
        return _paso("apps", "pendiente", "Primero la clave de Composio")
    conectadas = _conectadas(ent, clave)
    if conectadas is None:
        return _paso("apps", "error", "No pude leer las conexiones de Composio")
    despertar_lector(ent, conectadas)
    estados = {app: ("conectado" if app in conectadas else "sin conectar") for app in APPS}
    detalle = "; ".join(f"{app}: {e}" for app, e in estados.items())
    faltan = [app for app in APPS if app not in conectadas]
    if not faltan:
        return _paso("apps", "hecho", detalle, apps=estados)
    objetivo = conectar if conectar in faltan else (None if conectar else faltan[0])
    if objetivo is None or not crear_enlace:
        return _paso("apps", "pendiente", detalle, apps=estados)
    url = _enlace_conexion(ent, clave, objetivo, volver)
    if not url:
        return _paso("apps", "error", f"Composio no me dio el enlace para {APPS[objetivo]}; {detalle}",
                     apps=estados)
    return _paso("apps", "pendiente", detalle, {"tipo": "enlace", "url": url, "texto": f"Conecta {APPS[objetivo]}"},
                 apps=estados)


def despertar_lector(ent: Entorno, conectadas: set[str]) -> bool:
    """La primera pasada del lector (`lasecre/lector.py`) en cuanto hay una app conectada que
    aún no ha leído, sin esperar a su timer: así «Esta semana» ya trae lo de los últimos 30
    días. Sin la unidad instalada, nada. Arrancarla con una pasada en curso no lanza otra
    (`start --no-block` en systemd, `kickstart` en launchd). True si la lanzó."""
    from lasecre import lector, unidades_nucleo

    nuevas = {app for app in conectadas if app in APPS}
    gestor = ent.gestor()
    if not nuevas or not gestor.instalada(unidades_nucleo.LECTOR):
        return False
    try:
        vistas = set(json.loads((ent.raiz / lector.ESTADO).read_text(encoding="utf-8")).get("toolkits") or [])
    except (OSError, ValueError, AttributeError, TypeError):
        vistas = set()
    if nuevas <= vistas:
        return False
    return gestor.arrancar(unidades_nucleo.LECTOR)


def conexiones_apps(ent: Entorno) -> list[dict]:
    """Gmail y Calendar como filas de `GET /api/conexiones` (la pestaña Conexiones
    de la app en una instancia nueva). Sin claves ni enlaces de consentimiento:
    `accion` es la orden que lo arregla en la máquina (el enlace no la manda a la
    app); `mensaje` y `necesita_accion` son lo que lee la persona.

    `nombre` es el id del toolkit y, con clave de Composio, `conectar` también:
    la app conecta con `POST /api/conexiones/<nombre>/conectar` desde la fila."""
    clave = leer_env(ent.env).get("COMPOSIO_API_KEY")
    conectadas = _conectadas(ent, clave) if clave else None
    filas = []
    for app, nombre in APPS.items():
        if not clave:
            ok, error, accion = False, "Falta la clave de Composio", "secre setup composio --clave-stdin"
            mensaje, necesita = "Sin configurar todavía", False
        elif conectadas is None:
            ok, error, accion = False, "No pude preguntar a Composio", "secre doctor"
            mensaje, necesita = "No se pudo comprobar", False
        else:
            ok = app in conectadas
            error, accion = ("", None) if ok else ("Sin conectar", f"secre setup apps --conectar {app}")
            mensaje, necesita = ("Conectada", False) if ok else ("Sin conectar", True)
        filas.append({"nombre": app, "tipo": "composio", "ok": ok, "error": error, "accion": accion,
                      "nombre_visible": nombre, "servicio": SERVICIO_APP[app], "cuenta": None,
                      "clase": "app", "mensaje": mensaje, "necesita_accion": necesita,
                      "conectar": app if clave else None})
    return filas


def modulos(ent: Entorno, activar: list[str] | None = None, desactivar: list[str] | None = None,
            acepto_riesgo: bool = False) -> dict:
    """Activa y desactiva módulos. Uno con `riesgo` (WhatsApp, escritorio) solo
    se activa con `acepto_riesgo`; sin él, no se cambia nada y la respuesta
    trae el aviso para que la persona lo lea y diga que sí."""
    from lasecre import modulo as mod

    activar, desactivar = list(activar or []), list(desactivar or [])
    validos = ent.modulos_validos()
    desconocidos = sorted(set(activar + desactivar) - validos)
    if desconocidos:
        return _paso("modulos", "error", "No existen: " + ", ".join(desconocidos)
                     + ". Hay: " + ", ".join(sorted(validos)))
    inst = _instancia(ent) or inst_mod.Instancia()
    con_riesgo = [m for m in activar if m not in inst.modulos and m not in desactivar
                  and m in mod.MODULOS and mod.MODULOS[m].riesgo]
    if con_riesgo and not acepto_riesgo:
        texto = "\n\n".join(mod.MODULOS[m].riesgo for m in con_riesgo)
        orden = "secre setup modulos " + " ".join(f"--activar {m}" for m in activar) + " --acepto-riesgo"
        return _paso("modulos", "pendiente", "Antes de activar " + ", ".join(con_riesgo) + ", lee el aviso",
                     {"tipo": "riesgo", "texto": texto, "orden": orden})
    activos = [m for m in inst.modulos if m not in desactivar]
    activos += [m for m in activar if m not in activos and m not in desactivar]  # desactivar gana
    if activar or desactivar or _instancia(ent) is None:
        _cambiar(ent, modulos=activos)
    return _paso("modulos", "hecho", ("Activos: " + ", ".join(activos)) if activos else "Solo el núcleo",
                 activos=activos)


# --- servicios -----------------------------------------------------------

def soul_de_modulos(ent: Entorno, inst: inst_mod.Instancia, dueno: str) -> str:
    """`@SOUL_MODULOS@`: lo que aporta al SOUL cada módulo activo (`Modulo.soul`)."""
    from lasecre import modulo

    activos = modulo._con_requisitos(frozenset(inst.modulos))
    trozos = [m.soul(ent, dueno) for n, m in modulo.MODULOS.items() if n in activos and m.soul is not None]
    return "\n\n".join(t for t in trozos if t)


def bloque_respaldo(inst: inst_mod.Instancia) -> str:
    """`@MODELO_RESPALDO@`: el `fallback_model` de Hermes, o un comentario si no hay."""
    if inst.modelo_respaldo and inst.modelo_respaldo_proveedor:
        return (f"fallback_model:\n  provider: {inst.modelo_respaldo_proveedor}\n"
                f"  model: {inst.modelo_respaldo}\n")
    return "# Sin modelo de respaldo todavía.\n"


def _valores(ent: Entorno, inst: inst_mod.Instancia) -> dict[str, str]:
    """Los marcadores de `config/nucleo/README.md`. Un valor None deja el marcador sin valor.

    Sin modelo elegido, el recomendado (`gpt-6.2-sol` low por ChatGPT): el
    instalador arranca la web antes de que la persona elija, y `modelo` vuelve
    a escribir el perfil después."""
    proveedor = inst.modelo_proveedor or CODEX
    if not inst.modelo_proveedor:
        inst = replace(inst, modelo=POR_DEFECTO_CODEX[0], razonamiento=POR_DEFECTO_CODEX[1])
    dueno = inst.dueno_nombre or inst.dueno_login or "la persona que te instaló"
    valores = {
        "PERFIL": str(ent.perfil), "ESTADO": str(ent.raiz), "REPO": str(ent.repo), "PYTHON": ent.python,
        "HERMES_VENV": str(ent.hermes_venv), "PUERTO_ENLACE": str(ent.puerto), "ZONA": inst.zona,
        "DUENO_NOMBRE": dueno,
        "SOUL_MODULOS": soul_de_modulos(ent, inst, dueno),
        "MODELO_PROVEEDOR": proveedor, "MODELO": inst.modelo if proveedor else None,
        "MODELO_URL": (inst.modelo_url or "") if proveedor else None,
        "MODELO_CLAVE_ENV": variable_clave(proveedor) if proveedor else None,
        # Solo se escribe si al `.env` le falta (`completar_env`): no cambia después.
        "CLAVE_API_SERVER": secrets.token_urlsafe(32),
        "MODELO_RESPALDO": bloque_respaldo(inst),
    }
    return {k: v for k, v in valores.items() if v is not None}


_PASO_POR_MARCADOR = {"MODELO_PROVEEDOR": "modelo", "MODELO": "modelo", "MODELO_URL": "modelo",
                      "MODELO_CLAVE_ENV": "modelo", "DUENO_NOMBRE": "dueno"}
_SUFIJOS = (".in", ".template")
_SOLO_SI_FALTA = "webhook_subscriptions.json"  # lleva los secretos HMAC: no se rehacen


def _sin_sufijo(nombre: str) -> str:
    for sufijo in _SUFIJOS:
        if nombre.endswith(sufijo):
            return nombre[: -len(sufijo)]
    return nombre


def _es_env(rel: Path) -> bool:
    return _sin_sufijo(rel.name) in ("env", ".env")


def _destino(ent: Entorno, rel: Path) -> Path:
    nombre = _sin_sufijo(rel.name)
    if rel.parts[0] == "systemd":
        return ent.gestor().ruta(nombre)
    return ent.env if _es_env(rel) else ent.perfil / rel.parent / nombre


def nucleo_fuera(ent: Entorno) -> set[str]:
    """Las unidades del núcleo que sustituye la capa de la instancia (`nucleo-fuera.txt`)."""
    if ent.capa is None:
        return set()
    try:
        lineas = (ent.capa / CAPA_FUERA).read_text(encoding="utf-8").splitlines()
    except OSError:
        return set()
    return {l.split("#", 1)[0].strip() for l in lineas if l.split("#", 1)[0].strip()}


def _unidad_base(rel: Path) -> str:
    nombre = _sin_sufijo(rel.name)
    for sufijo in (".service", ".timer"):
        nombre = nombre.removesuffix(sufijo)
    return nombre


def _plantillas(ent: Entorno) -> list[Path]:
    fuera = nucleo_fuera(ent)
    return sorted(p.relative_to(ent.plantillas) for p in ent.plantillas.rglob("*")
                  if p.is_file() and p.name != "README.md" and not p.name.startswith(".")
                  and not (p.relative_to(ent.plantillas).parts[0] == "systemd"
                           and _unidad_base(p.relative_to(ent.plantillas)) in fuera))


def _capa(ent: Entorno, inst: inst_mod.Instancia) -> str | None:
    """Lanza el gancho de la capa de la instancia, si la versión lo trae. None, o el error."""
    gancho = ent.capa / CAPA_GANCHO if ent.capa is not None else None
    if gancho is None or not gancho.is_file():
        return None
    entorno = {"SECRE_REPO": str(ent.repo), "SECRE_PERFIL": str(ent.perfil),
               "SECRETARIA_RAIZ_ESTADO": str(ent.raiz), "SECRE_HERMES": str(ent.hermes_venv),
               "SECRE_PYTHON": ent.python, "SECRE_PUERTO_ENLACE": str(ent.puerto),
               "SECRE_SYSTEMCTL": ent.systemctl, "SECRE_TAILSCALE": ent.tailscale,
               "SECRE_ZONA": inst.zona, "HOME": str(ent.home)}
    r = ent.ejecutar_capa([str(gancho)], entorno)
    if r.codigo != 0:
        cola = (r.error or r.salida).strip().splitlines()[-3:]
        return f"La capa de la instancia ({CAPA}/{CAPA_GANCHO}) falla: " + " | ".join(cola)[:400]
    return None


def unidades_previstas(ent: Entorno) -> list[str]:
    """Las unidades que `servicios` instala; de cada `.timer`, el timer y no su servicio."""
    nombres = [_sin_sufijo(rel.name) for rel in _plantillas(ent) if rel.parts[0] == "systemd"]
    nombres = [n for n in nombres if n.endswith((".service", ".timer"))]
    timers = {n.removesuffix(".timer") for n in nombres if n.endswith(".timer")}
    return [n for n in nombres if not (n.endswith(".service") and n.removesuffix(".service") in timers)
            and "@." not in n]


def _enlazar_plugin(ent: Entorno) -> None:
    """`<perfil>/plugins/lasecre` → `<repo>/plugin/lasecre` (lo pide `config/nucleo`)."""
    enlace = ent.perfil / "plugins" / "lasecre"
    destino = ent.repo / "plugin" / "lasecre"
    if enlace.is_symlink() and Path(os.readlink(enlace)) == destino:
        return
    enlace.parent.mkdir(parents=True, exist_ok=True)
    if enlace.is_symlink() or enlace.is_file():
        enlace.unlink()
    elif enlace.exists():
        shutil.rmtree(enlace)
    enlace.symlink_to(destino)


def servicios(ent: Entorno) -> dict:
    """Perfil de Hermes desde `config/nucleo/`, servicios (systemd de usuario o
    launchd, `lasecre/unidades.py`) y `tailscale serve`.

    Seguro de repetir: reescribe lo que sale de plantilla, nunca pisa una
    línea del `.env` (solo añade claves que falten) y `enable --now` (o el
    `bootstrap` de lo que cambió) y `tailscale serve` son idempotentes.
    """
    if not ent.plantillas.is_dir():
        return _paso("servicios", "error", f"No encuentro las plantillas en {ent.plantillas}")
    falta = ent.hermes_listo()
    if falta:  # antes de escribir: una unidad a un binario que no existe es un 203/EXEC
        return _paso("servicios", "error", falta)
    inst = _instancia(ent) or inst_mod.Instancia()
    valores = _valores(ent, inst)
    # Los secretos solo se generan si su fichero no existe; si existe, ni se renderiza.
    rels = [rel for rel in _plantillas(ent)
            if not (_sin_sufijo(rel.name) == _SOLO_SI_FALTA and _destino(ent, rel).exists())]
    if any(_sin_sufijo(rel.name) == _SOLO_SI_FALTA for rel in rels):
        valores |= {"SECRETO_CHAT_APP": secrets.token_urlsafe(32),
                    "SECRETO_COMPARTIDO": secrets.token_urlsafe(32)}
    try:
        rendidas = [(rel, _destino(ent, rel),
                     renderizar((ent.plantillas / rel).read_text(encoding="utf-8"), valores)) for rel in rels]
    except PlantillaIncompleta as exc:
        pasos = sorted({_PASO_POR_MARCADOR[m] for m in exc.faltan if m in _PASO_POR_MARCADOR})
        return _paso("servicios", "error", str(exc) + "".join(f"; antes: secre setup {p}" for p in pasos))

    for ruta in (ent.perfil, ent.raiz):
        ruta.mkdir(parents=True, exist_ok=True)
        os.chmod(ruta, 0o700)
    notas = []
    textos_unidades: dict[str, str] = {}
    for rel, destino, texto in rendidas:
        if _es_env(rel):
            anadidas = completar_env(ent.env, texto)
            if anadidas:
                notas.append(f".env: {len(anadidas)} clave(s) nuevas")
            continue
        if rel.parts[0] == "systemd":
            textos_unidades[_sin_sufijo(rel.name)] = texto
            continue
        if not destino.exists() or destino.read_text(encoding="utf-8") != texto:
            escribir_atomico(destino, texto, modo=0o600)
        os.chmod(destino, 0o600)
    if not ent.env.exists():
        _escribir_env(ent.env, "")
    _enlazar_plugin(ent)
    # Antes de habilitar las unidades: el gateway arranca ya con el perfil de la instancia.
    error = _capa(ent, inst)
    if error:
        return _paso("servicios", "error", error)

    unidades = unidades_previstas(ent)
    error = ent.gestor().instalar(textos_unidades, unidades)
    if error:
        return _paso("servicios", "error", error)

    r = ent.ejecutar([ent.tailscale, "serve", "--bg", f"--https={PUERTO_SERVE}", f"http://127.0.0.1:{ent.puerto}"])
    if r.codigo != 0:
        return _paso("servicios", "error", f"tailscale serve: {(r.error or r.salida).strip()[:300]}")
    datos, _ = _tailscale_estado(ent)
    dns = ((datos or {}).get("Self") or {}).get("DNSName", "").rstrip(".")
    if not dns:
        return _paso("servicios", "error", "Tailscale no me dice el nombre de esta máquina (DNSName)")
    url = f"https://{dns}:{PUERTO_SERVE}"
    _cambiar(ent, url=url)
    detalle = f"{len(unidades)} unidad(es) en marcha; {url}" + "".join(f"; {n}" for n in notas)
    return _paso("servicios", "hecho", detalle, url=url, unidades=unidades)


ENLACE = "lasecre-enlace.service"


def puerto_instalado(ent: Entorno) -> int:
    """El puerto en el que escucha el enlace de esta instancia: el de su unidad
    instalada y, sin ella, el del entorno (`SECRE_PUERTO_ENLACE` o 8649)."""
    valor = ent.gestor().variable(ENLACE, "SECRE_PUERTO_ENLACE") or ""
    return int(valor) if valor.isdigit() and len(valor) <= 5 else ent.puerto


def unidades_activas(ent: Entorno, unidades: list[str]) -> tuple[bool, str]:
    return ent.gestor().activas(unidades)


def _estado_servicios(ent: Entorno) -> dict:
    inst = _instancia(ent)
    unidades = unidades_previstas(ent) if ent.plantillas.is_dir() else []
    gestor = ent.gestor()
    if not inst or not inst.url or not unidades or not all(gestor.instalada(u) for u in unidades):
        return _paso("servicios", "pendiente", "Falta instalar los servicios: secre setup servicios")
    activas, detalle = unidades_activas(ent, unidades)
    if not activas:
        return _paso("servicios", "error", f"Servicios {detalle}")
    return _paso("servicios", "hecho", f"{inst.url}", url=inst.url)


# --- emparejar y estado --------------------------------------------------

def _iso(valor) -> str:
    return valor.isoformat() if isinstance(valor, datetime) else str(valor)


def oferta(ent: Entorno, nombre: str | None = None) -> dict | None:
    """Una oferta nueva con su enlace; None si la instancia aún no tiene URL."""
    inst = _instancia(ent)
    if not inst or not inst.url:
        return None
    o = ent._dispositivos().ofrecer(nombre)
    return {"enlace": ent._enlace(inst.url, o.codigo_largo), "codigo_corto": o.codigo_corto,
            "url": inst.url, "caduca": _iso(o.caduca)}


def emparejar(ent: Entorno, nombre: str | None = None) -> dict:
    o = oferta(ent, nombre)
    if o is None:
        return _paso("emparejar", "pendiente", "Aún no hay dirección: secre setup servicios")
    r = {"ok": True, "paso": "emparejar", "estado": "hecho", **o}
    r["qr"] = ent._qr_texto(o["enlace"])
    return r


def _estado_emparejar(ent: Entorno) -> dict:
    try:
        n = len(ent._dispositivos().lista())
    except (ImportError, OSError, ValueError):
        n = 0
    if n:
        return _paso("emparejar", "hecho", f"{n} dispositivo(s) emparejado(s)")
    return _paso("emparejar", "pendiente", "Aún no hay ningún iPhone emparejado")


def _estado_composio(ent: Entorno) -> dict:
    if not leer_env(ent.env).get("COMPOSIO_API_KEY"):
        return _paso("composio", "pendiente", "Falta la clave de Composio", _ACCION_CLAVE_COMPOSIO)
    return composio(ent)


def estado(ent: Entorno) -> dict:
    """Todos los pasos en orden, sin cambiar nada (salvo lo que lee de fuera)."""
    pasos = [_estado_dueno(ent), _estado_modelo(ent), _estado_composio(ent),
             apps(ent, crear_enlace=False), _estado_servicios(ent), _estado_emparejar(ent)]
    return {"ok": all(p["ok"] for p in pasos), "listo": all(p["estado"] == "hecho" for p in pasos),
            "pasos": pasos}
