"""Aviso de límites: cuándo decirle a la persona que se acaba la suscripción.

Recibe las ventanas de uso de la cuenta del proveedor activo (la sesión de 5 h,
la semanal… lo que dé el proveedor) y decide si toca avisar. Avisa una vez por
ventana y periodo cuando queda menos del 20 %; si la ventana se reinicia, o el
uso vuelve a bajar del umbral, se vuelve a vigilar.

Sin red ni Hermes: el script `secre-limites.py` lee el uso y guarda el estado.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo
from lasecre.instancia import zona_local

UMBRAL_RESTANTE = 20.0
MADRID = zona_local()
DIAS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")


@dataclass(frozen=True)
class Ventana:
    etiqueta: str
    usado: float  # porcentaje gastado, 0–100
    reinicio: datetime | None


def _clave(proveedor: str, ventana: Ventana) -> str:
    reinicio = ventana.reinicio.isoformat() if ventana.reinicio else "-"
    return f"{proveedor}|{ventana.etiqueta}|{reinicio}"


# «5 h: queda un 14 %» dicho en una frase: «En las próximas 5 h te queda un 14 %».
_VENTANA = {"5 h": "las próximas 5 h", "semana": "la semana"}


def _cuando(reinicio: datetime | None, ahora: datetime) -> str:
    if reinicio is None:
        return "sin fecha de reinicio"
    local = reinicio.astimezone(MADRID)
    if local.date() == ahora.astimezone(MADRID).date():
        return f"se reinicia hoy a las {local:%H:%M}"
    return f"se reinicia el {DIAS[local.weekday()]} {local.day} a las {local:%H:%M}"


def revisar(proveedor: str, ventanas: list[Ventana], estado: dict,
            ahora: datetime) -> tuple[str | None, dict]:
    """(aviso o None, estado nuevo). `estado` es {clave: True} de lo ya avisado."""
    nuevo = {k: v for k, v in estado.items() if not k.startswith(f"{proveedor}|")}
    avisar = []
    for ventana in ventanas:
        clave = _clave(proveedor, ventana)
        restante = max(0.0, 100.0 - ventana.usado)
        if restante < UMBRAL_RESTANTE:
            if not estado.get(clave):
                avisar.append(ventana)
            nuevo[clave] = True
    if not avisar:
        return None, nuevo
    lineas = [f"Te queda poca cuota en {_NOMBRES.get(proveedor, proveedor)}."]
    for v in avisar:
        ventana = _VENTANA.get(v.etiqueta.lower(), f"la ventana de {v.etiqueta}")
        lineas.append(f"En {ventana} te queda un {max(0, round(100 - v.usado))} % ({_cuando(v.reinicio, ahora)}).")
    return "\n".join(lineas), nuevo


_LIMITE = re.compile(r"\b429\b|rate.?limit|usage limit|quota|too many requests", re.IGNORECASE)


def es_fallo_por_limite(error: str | None) -> bool:
    """Si un fallo del proveedor es por límite de uso (429, cuota, suscripción).

    Con un límite no hay nada que arreglar: se espera al reinicio, del que ya
    avisa `revisar`. Quien lo use calla en vez de escribirle a la persona.
    """
    return bool(error) and bool(_LIMITE.search(error))


# El nombre que usa la persona para cada proveedor de la suscripción.
_NOMBRES = {"openai-codex": "Codex", "anthropic": "Claude", "claude": "Claude"}
