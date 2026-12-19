"""«Pingeame cuando acabes»: qué es *acabar* para cada cosa vigilada.

Una vigilancia es una promesa: cuando el objetivo termine, la secre escribe a
La persona por Telegram. La crea quien la pida —la propia secre con
`avisar_al_acabar`, o cualquier otro agente de la caja (T3 o el que sea) con
`scripts/secre-vigilar`— y la cumple el vigilante, que es el único hilo
siempre vivo dentro del gateway.

Solo se vigilan procesos: el objetivo es un **pid** y acabar es que el proceso
muera. Sirve para builds, tests, cualquier comando lanzado a propósito y para
el propio agente que pide el ping, que siempre tiene un pid que dar.

Nada aquí toca la red ni decide a quién avisar: eso es del vigilante y del
plugin. Este módulo solo dice «sigue viva» o «ya está, y por esto».
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path

# Las vigilancias de sesiones medían el silencio; la columna sigue en la tabla
# y este es el valor que se guarda.
UMBRAL_INACTIVIDAD_POR_DEFECTO = 300


class TipoVigilancia(str, Enum):
    """`pid` es el de siempre. Los demás son los triggers v1 (`lasecre.triggers`):
    los evalúa su motor, no `comprobar`."""

    PID = "pid"
    RESPUESTA = "respuesta"      # contestan a un correo que envié
    REMITENTE = "remitente"      # escribe alguien concreto
    PLAZO = "plazo"              # un plazo se acerca
    EVENTO = "evento"            # un evento del calendario se acerca
    FUENTE = "fuente"            # novedad en una fuente que trae un módulo
    TAREA = "tarea"              # acaba una tarea larga de la secre


class EstadoVigilancia(str, Enum):
    VIVA = "viva"
    HECHA = "hecha"
    FALLIDA = "fallida"
    CANCELADA = "cancelada"


class ObjetivoInvalido(Exception):
    pass


@dataclass(frozen=True, slots=True)
class Vigilancia:
    id: str
    tipo: TipoVigilancia
    objetivo: str
    descripcion: str
    estado: EstadoVigilancia
    creada_en: datetime
    expira_en: datetime
    umbral_inactividad_s: int = UMBRAL_INACTIVIDAD_POR_DEFECTO
    avisada: bool = False
    resuelta_en: datetime | None = None
    resultado: str = ""
    # Triggers v1 (`lasecre.triggers`). Una vigilancia `pid` de antes los deja así.
    parametros: dict = field(default_factory=dict)   # por tipo: cuenta, hilo, antelaciones…
    cursor: dict = field(default_factory=dict)       # lo último visto: así una caída no pierde nada
    repetir: bool = False                            # sigue tras cumplirse, hasta `expira_en`
    proxima: datetime | None = None                  # cuándo toca evaluarla
    origen: str = "agente"                           # chat | propuesta | agente
    aviso: str = ""                                  # short_id de su fila «Vigilando»

    def viva(self, ahora: datetime) -> bool:
        return self.estado is EstadoVigilancia.VIVA and ahora <= self.expira_en


@dataclass(frozen=True, slots=True)
class ResultadoVigilancia:
    """Por qué una vigilancia se da por terminada."""

    hecha: bool
    motivo: str


# --- resolución del objetivo -------------------------------------------------


def parsear_objetivo(texto: str) -> tuple[TipoVigilancia, str]:
    """De lo que escribe quien pide a lo que la secre entiende.

    `pid:1234` y un número a secas son un proceso. Todo lo demás no se puede
    vigilar y se dice.
    """
    limpio = texto.strip()
    bajo, _, resto = limpio.partition(":")
    if bajo == "pid" and resto.strip().isdigit():
        return TipoVigilancia.PID, resto.strip()
    if limpio.isdigit():
        return TipoVigilancia.PID, limpio
    raise ObjetivoInvalido(
        f"{limpio!r} no se puede vigilar: solo se pueden vigilar procesos: pid:<n>"
        if limpio
        else "hace falta un objetivo: solo se pueden vigilar procesos: pid:<n>"
    )


# --- comprobación ------------------------------------------------------------


def comprobar(vigilancia: Vigilancia, ahora: datetime, sonda: "Sonda") -> ResultadoVigilancia:
    """`hecha=False` significa: sigue trabajando, vuelve luego."""
    if sonda.existe_pid(int(vigilancia.objetivo)):
        return ResultadoVigilancia(False, "")
    return ResultadoVigilancia(True, f"el proceso {vigilancia.objetivo} ha terminado")


class Sonda:
    """Las preguntas al mundo real, en un solo sitio para poder sustituirlas."""

    def existe_pid(self, pid: int) -> bool:
        return pid > 0 and Path(f"/proc/{pid}").exists()
