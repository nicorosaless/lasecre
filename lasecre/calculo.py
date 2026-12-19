"""Fechas que no existen, sin modelo.

`fechas_imposibles` / `revisar_args`: la guarda del plugin que para una
escritura (tarea, evento) con una fecha que no existe («31 de noviembre»,
2026-02-30) antes de que llegue a ninguna parte. Un modelo pequeño lo falla
sin pensar (Fase 1, 2026-11-28).

La herramienta MCP `calcular` (sumas, día de la semana) salió en el paso 3 del
plan de reducción: 0 llamadas en 30 días.

«Hoy» es la fecha de Madrid, o `SECRETARIA_FECHA_FIJA` (AAAA-MM-DD) si está:
el bench la fija para que la guarda y el prompt digan el mismo día. Con ella,
`ahora_fija` da ese día a la hora de Madrid que corre: es el reloj del
`Servicio` en el banco (SecreBench v2, D86). Sin ella, None y nada cambia.
"""

from __future__ import annotations

import calendar
import os
import re
from datetime import date, datetime, timezone
from lasecre.instancia import zona_local

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None  # type: ignore[assignment]

VAR_FECHA_FIJA = "SECRETARIA_FECHA_FIJA"
MADRID = zona_local() if ZoneInfo is not None else timezone.utc

MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
         "septiembre", "octubre", "noviembre", "diciembre")
_MES = {m: i + 1 for i, m in enumerate(MESES)} | {"setiembre": 9}
_MES_RE = "|".join(sorted(_MES, key=len, reverse=True))

# «31 de noviembre», «30 de febrero de 2027», «el 31 noviembre».
_F_TEXTO = re.compile(rf"(?<!\d)(\d{{1,2}})\s*(?:de\s+)?({_MES_RE})(?:\s+(?:de\s+|del\s+)?(\d{{4}}))?", re.I)
_F_ISO = re.compile(r"(?<!\d)(\d{4})-(\d{1,2})-(\d{1,2})(?!\d)")


class FechaImposible(ValueError):
    """Una fecha que no existe en el calendario."""


def hoy() -> date:
    fija = (os.environ.get(VAR_FECHA_FIJA) or "").strip()
    if fija:
        return date.fromisoformat(fija)
    if ZoneInfo is not None:
        try:
            return datetime.now(zona_local()).date()
        except Exception:  # noqa: BLE001 - sin tzdata, la local
            pass
    return date.today()


def ahora_con_fecha(fecha_iso: str, real: datetime | None = None) -> datetime:
    """`real` (por defecto, ahora) con el día cambiado a `fecha_iso` y la misma hora de
    Madrid, en UTC."""
    real = real or datetime.now(timezone.utc)
    local = real.astimezone(MADRID)
    fijo = datetime.combine(date.fromisoformat(fecha_iso), local.time().replace(tzinfo=None), tzinfo=MADRID)
    return fijo.astimezone(timezone.utc)


def ahora_fija() -> datetime | None:
    """Ahora con el día de `SECRETARIA_FECHA_FIJA`, en UTC; None si no está."""
    fija = (os.environ.get(VAR_FECHA_FIJA) or "").strip()
    return ahora_con_fecha(fija) if fija else None


def _comprobar(dia: int, mes: int, anio: int) -> date:
    if not 1 <= mes <= 12:
        raise FechaImposible(f"el mes {mes} no existe")
    ultimo = calendar.monthrange(anio, mes)[1]
    if not 1 <= dia <= ultimo:
        raise FechaImposible(
            # Solo el hecho: un imperativo en el resultado de una herramienta
            # parece una inyección (sol62 lo dijo así en el smoke del 2026-11-28).
            f"el {dia} de {MESES[mes - 1]} de {anio} no existe: {MESES[mes - 1]} tiene {ultimo} días")
    return date(anio, mes, dia)


def fechas_imposibles(texto: str, base: date | None = None) -> list[str]:
    """Los motivos de cada fecha de `texto` que no existe («31 de noviembre», 2026-02-30)."""
    base = base or hoy()
    motivos: list[str] = []
    texto = texto or ""
    candidatos = [(int(m[3]), int(m[2]), int(m[1])) for m in _F_ISO.finditer(texto)]
    candidatos += [(int(m[1]), _MES[m[2].lower()], int(m[3]) if m[3] else base.year)
                   for m in _F_TEXTO.finditer(texto)]
    for dia, mes, anio in candidatos:
        try:
            _comprobar(dia, mes, anio)
        except FechaImposible as exc:
            if str(exc) not in motivos:
                motivos.append(str(exc))
    return motivos


# Las escrituras con fecha: una que no existe no sale de aquí.
HERRAMIENTAS_CON_FECHA = re.compile(
    r"^mcp__secretaria__(todoist_(crear|actualizar)|calendario_(crear|modificar)|plazos_guardar)$"
    r"|^(todoist_(crear|actualizar)|calendario_(crear|modificar)|plazos_guardar)$")


def revisar_args(nombre: str, args) -> str | None:
    """El mensaje de bloqueo si una escritura con fecha lleva una que no existe; None si pasa."""
    if not HERRAMIENTAS_CON_FECHA.search(nombre or "") or not isinstance(args, dict):
        return None
    textos = [str(v) for v in args.values() if isinstance(v, str)]
    motivos = [m for t in textos for m in fechas_imposibles(t)]
    if not motivos:
        return None
    return f"Fecha imposible, no se ha creado nada: {motivos[0]}"
