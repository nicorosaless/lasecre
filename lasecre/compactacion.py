"""Compactación nocturna: cuándo se puede resumir la sesión de Telegram.

La sesión de Telegram no se reinicia nunca. Si crece hasta el umbral de
Hermes (`compression.threshold_tokens`, 120k), la compactación salta en mitad
de un turno y la persona espera a que termine el resumen. Este módulo decide si se
puede adelantar de noche: solo si la sesión es grande, lleva al menos media
hora quieta y no hay ni un turno ni otra compactación en marcha. Ante la
duda, no se toca.

El umbral nocturno es bajo a propósito (60k). A las 04:30 la caché de prompt
del proveedor ya está fría, así que compactar de noche no rompe nada que se
fuera a aprovechar: cuesta un resumen con el modelo auxiliar (~10 s) y deja la
primera llamada del día en ~35k (prefijo ~25k + resumen + cola) en vez de
~100k. Con 120k la sesión del DM se quedó 16 días en ~100k sin compactar
(2026-12-05), reenviando ~95k en cada llamada fría.

Sin Hermes: el script `secre-compactar.py` reúne el estado y compacta.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from pathlib import Path

UMBRAL_TOKENS = 60_000
INACTIVIDAD_MINIMA_S = 30 * 60


@dataclass(frozen=True)
class Estado:
    tokens: int  # tamaño de la petición, en tokens
    inactiva_s: float  # segundos desde el último mensaje o actividad
    gateway_vivo: bool
    turnos_en_curso: int | None  # None: no se pudo leer
    compactacion_en_curso: bool


@dataclass(frozen=True)
class Decision:
    compactar: bool
    motivo: str
    # Esperar un poco puede cambiar la respuesta (un turno o una
    # compactación que acaba); por debajo del umbral no tiene sentido.
    reintentar: bool = False


def decidir(estado: Estado, *, umbral: int = UMBRAL_TOKENS,
            inactividad_minima_s: float = INACTIVIDAD_MINIMA_S,
            forzar: bool = False) -> Decision:
    """Compacta solo si es seguro; `forzar` salta el tamaño, nunca la seguridad."""
    if not estado.gateway_vivo:
        return Decision(False, "el gateway no está en marcha")
    if estado.turnos_en_curso is None:
        return Decision(False, "no se sabe si hay turnos en curso")
    if estado.turnos_en_curso > 0:
        return Decision(False, f"{estado.turnos_en_curso} turno(s) en curso",
                        reintentar=True)
    if estado.compactacion_en_curso:
        return Decision(False, "ya hay una compactación en curso", reintentar=True)
    if estado.inactiva_s < inactividad_minima_s:
        minutos = int(estado.inactiva_s // 60)
        return Decision(False, f"activa hace {minutos} min", reintentar=True)
    if estado.tokens < umbral and not forzar:
        return Decision(False, f"{estado.tokens} tokens, por debajo de {umbral}")
    return Decision(True, f"{estado.tokens} tokens, quieta "
                          f"{int(estado.inactiva_s // 60)} min")


def entrada_de_sesion(perfil: Path, clave: str) -> dict:
    """La entrada del gateway para `clave`, tal como la tiene Hermes ahora.

    La fuente es la tabla `gateway_routing` de state.db, con el ámbito del
    directorio `sessions` del perfil (`SessionStore._routing_scope`). El
    `sessions/sessions.json` es un espejo que Hermes solo reescribe al crear,
    cambiar o reiniciar una sesión: su `last_prompt_tokens` se queda viejo
    (2026-12-05: 90 833 del 24-11 frente a 50 147 reales). Solo se usa si
    state.db no tiene la fila. Abre state.db en solo lectura.
    """
    ambito = str((Path(perfil) / "sessions").resolve())
    try:
        conexion = sqlite3.connect(f"file:{Path(perfil) / 'state.db'}?mode=ro", uri=True)
        try:
            fila = conexion.execute(
                "SELECT entry_json FROM gateway_routing WHERE scope = ? AND session_key = ?",
                (ambito, clave),
            ).fetchone()
        finally:
            conexion.close()
        entrada = json.loads(fila[0]) if fila else None
    except (sqlite3.Error, ValueError, TypeError):
        entrada = None
    if isinstance(entrada, dict) and entrada.get("session_id"):
        return entrada
    try:
        espejo = json.loads((Path(perfil) / "sessions/sessions.json").read_text(encoding="utf-8"))
        entrada = espejo.get(clave) if isinstance(espejo, dict) else None
    except (OSError, ValueError):
        entrada = None
    return entrada if isinstance(entrada, dict) and entrada.get("session_id") else {}
