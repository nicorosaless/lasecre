"""Presupuesto diario de avisos que suenan en el teléfono (Ola 2, W8).

Mantiene las interrupciones proactivas (repaso, lazos, frentes, avisos
secundarios) en un tope diario pequeño (3 por defecto en `Europe/Madrid`).
Al agotarse el presupuesto del día, el aviso sigue entrando al libro y a la
app en modo `passive` — nunca se pierde ni se descarta.

Exenciones estrictas (nunca consumen presupuesto ni se degradan):
- códigos 2FA (`evento.copiar`);
- urgencia `critica`;
- inicios de sesión inesperados (`login_raro`);
- regla explícita `subir` de la persona;
- fechas confirmadas (`contexto.plazo_confirmado is True`) y recordatorios
  (`contexto.recordatorio`);
- correos o alertas de cuentas de urgencia `alta`.
"""

from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from lasecre.util.fs import cerrojo, escribir_atomico
from lasecre.instancia import zona_local

ZONA = zona_local()
PRESUPUESTO_DIARIO = 3
ENV_TOPE = "SECRE_PRESUPUESTO_AVISOS"
NOMBRE_ESTADO = "presupuesto-avisos.json"
_NOMBRE_LOCK = "presupuesto-avisos.lock"
_MODO = 0o600


def tope() -> int:
    """Tope diario de avisos que suenan (<= 0 desactiva el límite)."""
    crudo = os.environ.get(ENV_TOPE, "").strip()
    if not crudo:
        return PRESUPUESTO_DIARIO
    try:
        return int(crudo)
    except ValueError:
        return PRESUPUESTO_DIARIO


def es_exento(evento, *, regla: str = "", login_raro: bool = False) -> bool:
    """True si el evento no debe degradarse ni gastar presupuesto diario."""
    if getattr(evento, "copiar", None) is not None:
        return True
    if login_raro or regla == "subir":
        return True
    urgencia = getattr(evento, "urgencia", "")
    grupo = getattr(evento, "grupo", "")
    if urgencia == "critica":
        return True
    if urgencia == "alta" and grupo in ("correo", "cuentas"):
        return True
    ctx = getattr(evento, "contexto", None)
    if isinstance(ctx, dict):
        if ctx.get("plazo_confirmado") is True or ctx.get("recordatorio"):
            return True
    return False


def _dia(ahora: datetime) -> str:
    return ahora.astimezone(ZONA).strftime("%Y-%m-%d")


def _bloqueo(raiz: Path):
    return cerrojo(raiz / _NOMBRE_LOCK, modo=_MODO)


def _leer(raiz: Path, dia: str) -> list[str]:
    ruta = raiz / NOMBRE_ESTADO
    try:
        datos = json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(datos, dict) or datos.get("dia") != dia:
        return []
    claves = datos.get("claves")
    if not isinstance(claves, list):
        return []
    return [c for c in claves if isinstance(c, str)]


def _guardar(raiz: Path, dia: str, claves: list[str]) -> None:
    ruta = raiz / NOMBRE_ESTADO
    contenido = json.dumps({"dia": dia, "claves": claves}, ensure_ascii=False, indent=2) + "\n"
    escribir_atomico(ruta, contenido, modo=_MODO, fsync=True)


def agotado(raiz: Path, ahora: datetime, *, clave: str = "") -> bool:
    """True si ya se consumió el presupuesto del día (y esta clave no estaba ya contada)."""
    limite = tope()
    if limite <= 0:
        return False
    dia = _dia(ahora)
    try:
        with _bloqueo(Path(raiz)):
            claves = _leer(Path(raiz), dia)
    except OSError:
        return False
    if clave and clave in claves:
        return False
    return len(claves) >= limite


def registrar(raiz: Path, ahora: datetime, clave: str) -> int:
    """Consume un hueco del día para `clave` (idempotente) y devuelve el total usado."""
    limite = tope()
    if limite <= 0:
        return 0
    dia = _dia(ahora)
    ruta_raiz = Path(raiz)
    try:
        with _bloqueo(ruta_raiz):
            claves = _leer(ruta_raiz, dia)
            if clave and clave not in claves:
                claves.append(clave)
                _guardar(ruta_raiz, dia, claves)
            return len(claves)
    except OSError:
        return 0


def reservar(raiz: Path, ahora: datetime, clave: str) -> str:
    """Comprueba y reserva un hueco del día de forma atómica bajo `flock`.

    Devuelve `"nuevo"` si ha reservado un hueco nuevo (el llamador debe llamar
    a `liberar` si el envío falla), `"ya"` si `clave` ya estaba contada hoy o
    el límite está desactivado, o `"lleno"` si el presupuesto ya se agotó.
    """
    limite = tope()
    if limite <= 0:
        return "ya"
    dia = _dia(ahora)
    ruta_raiz = Path(raiz)
    try:
        with _bloqueo(ruta_raiz):
            claves = _leer(ruta_raiz, dia)
            if clave and clave in claves:
                return "ya"
            if len(claves) >= limite:
                return "lleno"
            if clave:
                claves.append(clave)
                _guardar(ruta_raiz, dia, claves)
                return "nuevo"
            return "ya"
    except OSError:
        return "ya"


def liberar(raiz: Path, ahora: datetime, clave: str) -> None:
    """Devuelve un hueco reservado con `reservar` cuando el envío no salió."""
    if not clave or tope() <= 0:
        return
    dia = _dia(ahora)
    ruta_raiz = Path(raiz)
    try:
        with _bloqueo(ruta_raiz):
            claves = _leer(ruta_raiz, dia)
            if clave in claves:
                claves = [c for c in claves if c != clave]
                _guardar(ruta_raiz, dia, claves)
    except OSError:
        pass


__all__ = ["ENV_TOPE", "NOMBRE_ESTADO", "PRESUPUESTO_DIARIO",
           "agotado", "es_exento", "liberar", "registrar", "reservar", "tope"]
