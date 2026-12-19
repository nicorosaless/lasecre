"""Cómo está ahora el origen de un aviso (plan-avisos-app, fase 0).

Cuando la persona vuelve de un aviso (`/start ev_<id>`), el plugin mira antes de
contestar si lo que avisó sigue igual: un CI con repo, rama y workflow, su
última ejecución (`lasecre.ci`); un correo, una cuenta o un «YA
TÉCNICO:» con hilo de Gmail, si ya ha contestado, si está archivado o si
sigue en la bandeja (`lasecre.cierre_correo`). La secre empieza por esa
línea («Estado comprobado ahora: …»).

`revisar` devuelve la línea y si con eso el aviso ya está resuelto, para
que el llamador emita `resuelto`; `comprobar`, solo la línea. Vacío si no
sabe o si algo falla: nunca lanza.

`gh` y `gmail` entran inyectados (los de verdad son `ci.gh` y
`cierre_correo.gmail`). Sin red ni dependencias.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable


@dataclass(frozen=True)
class Comprobacion:
    """La línea para el turno, si el aviso ya está resuelto y por qué
    (`verde`, `contestado`, `archivado`)."""

    linea: str = ""
    resuelto: bool = False
    motivo: str = ""


NADA = Comprobacion()


def hace(cuando: datetime | None, ahora: datetime) -> str:
    """«hace 12 min», «hace 3 h», «hace 2 días» o vacío."""
    if cuando is None:
        return ""
    segundos = (ahora - cuando).total_seconds()
    if segundos < 60:
        return "ahora mismo"
    if segundos < 3600:
        return f"hace {int(segundos // 60)} min"
    if segundos < 48 * 3600:
        return f"hace {int(segundos // 3600)} h"
    return f"hace {int(segundos // 86400)} días"


def _ci(fila, gh: Callable, ahora: datetime) -> Comprobacion:
    from lasecre import ci

    ejecucion = ci.ultima_ejecucion(fila, gh)
    if not ejecucion:
        return NADA
    workflow, rama = fila.contexto.get("workflow"), fila.contexto.get("rama")
    cuando = ci._instante(ejecucion.get("updatedAt") or ejecucion.get("createdAt") or "")
    cuando_txt = hace(cuando, ahora)
    cola = f" ({cuando_txt})" if cuando_txt else ""
    estado, conclusion = ejecucion.get("status"), ejecucion.get("conclusion") or ""
    nombre = f"la última ejecución de «{workflow}» en {rama}"
    if estado != "completed":
        empezo = hace(ci._instante(ejecucion.get("createdAt") or ""), ahora)
        return Comprobacion(f"CI: hay una ejecución de «{workflow}» en {rama} en curso"
                            + (f" (empezó {empezo})." if empezo else "."))
    if conclusion == "success":
        resuelto = ci.es_verde_nuevo(fila, ejecucion)
        return Comprobacion(f"CI: {nombre} está en verde{cola}." + (
            "" if resuelto else " Es anterior al fallo del aviso."), resuelto,
            "verde" if resuelto else "")
    if conclusion == "failure":
        return Comprobacion(f"CI: sigue en rojo: {nombre} falló{cola}.")
    return Comprobacion(f"CI: {nombre} terminó como «{conclusion or estado}»{cola}.")


_CORREO = {"contestado": "Correo: ya has contestado en ese hilo.",
           "archivado": "Correo: el hilo está archivado.",
           "bandeja": "Correo: sigue sin contestar en la bandeja."}


def _correo(fila, gmail: Callable) -> Comprobacion:
    from lasecre import cierre_correo

    estado = cierre_correo.estado_hilo(gmail(cierre_correo.hilo_de(fila)))
    if not estado:
        return NADA
    return Comprobacion(_CORREO[estado], estado in ("contestado", "archivado"),
                        estado if estado != "bandeja" else "")


def revisar(fila, *, gh: Callable, gmail: Callable,
            ahora: datetime | None = None) -> Comprobacion:
    """El estado de ahora del origen del aviso. `NADA` si no sabe o falla."""
    from lasecre import cierre_correo

    ahora = ahora or datetime.now(timezone.utc)
    contexto = fila.contexto or {}
    try:
        if fila.grupo == "ci" and contexto.get("repo") and contexto.get("rama") \
                and contexto.get("workflow"):
            return _ci(fila, gh, ahora)
        if fila.grupo in cierre_correo.GRUPOS and cierre_correo.hilo_de(fila):
            return _correo(fila, gmail)
    except Exception:  # noqa: BLE001 — sin gh o sin Gmail: la secre sigue sin la línea
        return NADA
    return NADA


def comprobar(fila, *, gh: Callable, gmail: Callable, ahora: datetime | None = None) -> str:
    """Una línea corta del estado de ahora, o vacío si no sabe."""
    return revisar(fila, gh=gh, gmail=gmail, ahora=ahora).linea


__all__ = ["Comprobacion", "NADA", "comprobar", "hace", "revisar"]
