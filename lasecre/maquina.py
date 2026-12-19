"""«Tu ordenador» para la app (`GET /api/instancia` → `maquina`): nombre de
Tailscale, si está conectado, desde cuándo está encendido, versión y commit.

Barato y sin sudo: `tailscale status --json`, `/proc/uptime` y
`git rev-parse --short HEAD`, con caché de `CACHE_S`. Solo biblioteca estándar.
"""

from __future__ import annotations

import json
import os
import subprocess
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

CACHE_S = 60.0
TIMEOUT_S = 3.0
_CACHE: dict = {}
ARRANQUE_SERVICIO = datetime.now(timezone.utc)


def _ejecutar(orden: list[str]) -> str | None:
    try:
        r = subprocess.run(orden, capture_output=True, text=True, timeout=TIMEOUT_S, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout if r.returncode == 0 else None


def _iso(momento: datetime) -> str:
    return momento.astimezone(timezone.utc).isoformat(timespec="seconds")


def _arranque(leer_uptime: Callable[[], str]) -> datetime | None:
    try:
        segundos = float(leer_uptime().split()[0])
    except (OSError, ValueError, IndexError):
        return None
    return (datetime.now(timezone.utc) - timedelta(seconds=segundos)).replace(microsecond=0)


def tailscale(datos: dict | None) -> dict:
    """Nombre corto, conectado, IP y dueño (DisplayName) de `tailscale status --json`."""
    if not isinstance(datos, dict):
        return {"nombre": None, "conectado": False, "ip": None, "dueno": None}
    yo = datos.get("Self") or {}
    nombre = str(yo.get("DNSName") or "").split(".")[0] or yo.get("HostName") or None
    ips = [ip for ip in yo.get("TailscaleIPs") or [] if isinstance(ip, str)]
    ip = next((i for i in ips if "." in i), ips[0] if ips else None)
    usuario = (datos.get("User") or {}).get(str(yo.get("UserID"))) or {}
    conectado = datos.get("BackendState") == "Running" and yo.get("Online", True) is not False
    return {"nombre": nombre, "conectado": conectado, "ip": ip,
            "dueno": usuario.get("DisplayName") or usuario.get("LoginName") or None}


def datos_maquina(repo: Path, version: str, *, ejecutar: Callable[[list[str]], str | None] = _ejecutar,
                  leer_uptime: Callable[[], str] = lambda: Path("/proc/uptime").read_text(),
                  reloj: Callable[[], float] = time.monotonic) -> dict:
    ahora = reloj()
    if _CACHE and ahora - _CACHE["en"] < CACHE_S and _CACHE.get("repo") == str(repo):
        return dict(_CACHE["datos"])
    crudo = ejecutar([os.environ.get("SECRE_TAILSCALE") or "tailscale", "status", "--json"])
    try:
        estado = json.loads(crudo) if crudo else None
    except ValueError:
        estado = None
    ts = tailscale(estado)
    commit = (ejecutar(["git", "-C", str(repo), "rev-parse", "--short", "HEAD"]) or "").strip() or None
    arranque = _arranque(leer_uptime)
    import socket

    datos = {"nombre": ts["nombre"] or socket.gethostname() or "Tu ordenador",
             "tailscale": {"conectado": ts["conectado"], "ip": ts["ip"]},
             "encendido_desde": _iso(arranque) if arranque else None,
             "servicio_desde": _iso(ARRANQUE_SERVICIO),
             "version": version, "commit": commit, "dueno": ts["dueno"]}
    _CACHE.update(en=ahora, repo=str(repo), datos=datos)
    return dict(datos)


def vaciar_cache() -> None:
    _CACHE.clear()
