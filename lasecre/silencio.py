"""«Silenciar todo hasta…» (contrato de la app, §4).

Sustituye a la pantalla de Avisos: la secre decide qué es urgente y se le
corrige hablando; lo único que queda en Configuración es esta hora. Mientras
dura, nada suena ni vibra y todo sigue entrando en la Bandeja. Lo crítico (una
entrega que cierra en menos de una hora, un inicio de sesión que nadie
esperaba) sí suena: lo decide `avisos.nivel`, no la app.

Vive en `<raiz>/silencio.json` (0600) y no en `avisos.toml`: es un dato de la
caja que cambian la app y la secre, no una preferencia que se edita a mano.
Pasada la hora deja de valer sin que nadie lo borre.

Solo biblioteca estándar.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from lasecre.util.fs import escribir_atomico
from lasecre.instancia import zona_local

FICHERO = "silencio.json"
# Más allá de esto no es «silenciar hasta», es apagar la secre.
MAXIMO = timedelta(days=30)
ZONA = zona_local()


class SilencioInvalido(ValueError):
    """La hora no vale; el texto se le puede decir a la persona."""


def _ahora(ahora: datetime | None) -> datetime:
    return ahora or datetime.now(timezone.utc)


def interpretar(valor, ahora: datetime | None = None) -> datetime | None:
    """`None` (quitar el silencio) o una fecha ISO 8601 con zona, futura y a
    menos de `MAXIMO`. `SilencioInvalido` si no."""
    if valor is None:
        return None
    if not isinstance(valor, str) or not valor.strip():
        raise SilencioInvalido("«hasta» es una fecha ISO 8601 con zona o null")
    try:
        hasta = datetime.fromisoformat(valor.strip().replace("Z", "+00:00"))
    except ValueError:
        raise SilencioInvalido("«hasta» es una fecha ISO 8601 con zona o null") from None
    if hasta.tzinfo is None:
        raise SilencioInvalido("«hasta» lleva zona horaria")
    ahora = _ahora(ahora)
    if hasta <= ahora:
        raise SilencioInvalido("«hasta» ya ha pasado")
    if hasta - ahora > MAXIMO:
        raise SilencioInvalido("como mucho, 30 días de silencio")
    return hasta


def leer(raiz: Path, ahora: datetime | None = None) -> datetime | None:
    """Hasta cuándo dura el silencio, o None si no hay o ya pasó."""
    try:
        datos = json.loads((Path(raiz) / FICHERO).read_text(encoding="utf-8"))
        hasta = datetime.fromisoformat(str(datos.get("hasta") or ""))
    except (OSError, ValueError, AttributeError, TypeError):
        return None
    if hasta.tzinfo is None or hasta <= _ahora(ahora):
        return None
    return hasta


def activo(raiz: Path, ahora: datetime | None = None) -> bool:
    return leer(raiz, ahora) is not None


def poner(raiz: Path, hasta: datetime | None) -> datetime | None:
    """Guarda la hora nueva (None lo quita). Devuelve la que había."""
    previa = leer(raiz)
    ruta = Path(raiz) / FICHERO
    Path(raiz).mkdir(parents=True, exist_ok=True)
    datos = {"hasta": hasta.astimezone(ZONA).isoformat(timespec="seconds") if hasta else None}
    escribir_atomico(ruta, json.dumps(datos, ensure_ascii=False))
    return previa


def como_api(raiz: Path, ahora: datetime | None = None) -> dict:
    """`{"ok": true, "hasta": "…" | null}` de `GET|PUT /api/silencio`."""
    hasta = leer(raiz, ahora)
    return {"ok": True, "hasta": hasta.astimezone(ZONA).isoformat(timespec="seconds") if hasta else None}


def texto(hasta: datetime | None, ahora: datetime | None = None) -> str:
    """La frase del `cambio`, en primera persona de la secre."""
    if hasta is None:
        return "He quitado el silencio: vuelvo a avisarte con sonido."
    return f"He silenciado los avisos hasta {_cuando(hasta, _ahora(ahora))}."


_DIAS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")
_MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
          "septiembre", "octubre", "noviembre", "diciembre")


def _cuando(hasta: datetime, ahora: datetime) -> str:
    local, hoy = hasta.astimezone(ZONA), ahora.astimezone(ZONA).date()
    hora = f"{'la' if local.hour == 1 else 'las'} {local:%H:%M}"
    if local.date() == hoy:
        return f"hoy a {hora}"
    if local.date() == hoy + timedelta(days=1):
        return f"mañana a {hora}"
    return f"el {_DIAS[local.weekday()]} {local.day} de {_MESES[local.month - 1]} a {hora}"


__all__ = ["FICHERO", "MAXIMO", "SilencioInvalido", "activo", "como_api", "interpretar", "leer",
           "poner", "texto"]
