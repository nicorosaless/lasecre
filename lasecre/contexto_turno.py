"""Lo que va al final de cada mensaje de la persona: el canal y, si toca, las conexiones.

Los mensajes de la app Naru entran en la sesión DM de Telegram de la persona (la
misma conversación), así que Hermes los ve como `platform = telegram` y pone
en el system «You are on … Telegram». El 11 de diciembre de 2026 la secre
contestó desde la app «se abrirá dentro de Telegram» y «te habla por
Telegram». Con `[Canal: Naru]` o `[Canal: Telegram]` al final de cada
mensaje (contexto de `pre_llm_call`, que Hermes añade al mensaje del usuario y
guarda tal cual en el historial) sabe por dónde le hablan sin tocar el prefijo
fijo: el system y las herramientas siguen iguales byte a byte entre turnos.

Las conexiones vivas (`conexiones.json`) van en el mismo sitio, en un bloque
corto, solo cuando cambia lo que falla o cuando la persona pregunta a qué tiene
acceso. Lo estable (qué tiene la secre y para qué) está en la ficha de
herramientas del SOUL.

Solo biblioteca estándar; no importa Hermes.
"""
from __future__ import annotations

import re
import threading
from datetime import datetime
from typing import Mapping

from lasecre import conexiones

CANALES = {"app": "la app", "telegram": "Telegram"}

_ACCESOS = re.compile(
    r"\bacceso|\bconectad[oa]s?\b|\bconexi[oó]n(es)?\b|\bconecta(r|s|rte|rlo|rla)?\b"
    r"|\bintegraci[oó]n|\bqu[eé] (m[aá]s )?puedes hacer\b|\bqu[eé] sabes hacer\b",
    re.IGNORECASE)


def linea_canal(destino: str) -> str:
    """`[Canal: Naru]` para un turno de la app, `[Canal: Telegram]` para uno de
    Telegram; vacío si el turno no es del chat de la persona."""
    nombre = CANALES.get(destino or "")
    return f"[Canal: {nombre}]" if nombre else ""


def pregunta_por_accesos(texto: str) -> bool:
    return bool(_ACCESOS.search(texto or ""))


def _grupos(filas: Mapping[str, Mapping], ahora: datetime) -> dict[str, dict]:
    """Por nombre visible (una conexión puede tener varias filas): cuentas, el peor fallo y si se ha usado."""
    grupos: dict[str, dict] = {}
    for nombre, fila in sorted(filas.items()):
        app = conexiones.para_la_app({**fila, "nombre": fila.get("nombre") or nombre}, ahora)
        if app["clase"] not in ("app", "mcp"):
            continue  # proxy de modelos, avisos push, enlace: piezas internas, no cuentas de la persona
        g = grupos.setdefault(app["nombre_visible"], {"cuentas": [], "fallo": None, "usada": False})
        if app["cuenta"] and app["cuenta"] not in g["cuentas"]:
            g["cuentas"].append(app["cuenta"])
        if fila.get("clase_error"):
            g["fallo"] = g["fallo"] or app["mensaje"]
        if fila.get("ultimo_ok") or fila.get("clase_error"):
            g["usada"] = True
    return grupos


def _nombre(visible: str, cuentas: list[str]) -> str:
    if len(cuentas) > 1:
        return f"{visible} ({', '.join(cuentas[:-1])} y {cuentas[-1]})"
    return f"{visible} ({cuentas[0]})" if cuentas else visible


def _lista(nombres: list[str]) -> str:
    return nombres[0] if len(nombres) == 1 else ", ".join(nombres[:-1]) + " y " + nombres[-1]


def huella(filas: Mapping[str, Mapping], ahora: datetime) -> tuple[tuple[str, str], ...]:
    """Lo que falla ahora, para saber si ha cambiado desde la última vez."""
    return tuple(sorted((v, g["fallo"]) for v, g in _grupos(filas, ahora).items() if g["fallo"]))


def bloque_conexiones(filas: Mapping[str, Mapping], ahora: datetime) -> str:
    """Una línea: lo que va, lo que falla (en palabras, con desde cuándo) y lo
    que nunca se ha usado. Sin comandos, ids ni errores crudos."""
    grupos = _grupos(filas, ahora)
    if not grupos:
        return ("[Conexiones ahora: sin datos del inventario. No des nada por conectado "
                "sin probarlo.]")
    bien = [_nombre(v, g["cuentas"]) for v, g in grupos.items() if g["usada"] and not g["fallo"]]
    mal = [f"{_nombre(v, g['cuentas'])} ({g['fallo'][0].lower()}{g['fallo'][1:]})"
           for v, g in grupos.items() if g["fallo"]]
    sin_usar = [_nombre(v, g["cuentas"]) for v, g in grupos.items() if not g["usada"]]
    partes = []
    if bien:
        partes.append(f"Sin fallos: {_lista(bien)}.")
    if mal:
        partes.append(f"Con fallos: {'; '.join(mal)}.")
    if sin_usar:
        partes.append(f"Sin usar aún: {_lista(sin_usar)}.")
    partes.append("Otras se añaden en la app, Configuración → Conexiones → «Añadir conexión».")
    return "[Conexiones ahora. " + " ".join(partes) + "]"


class ContextoDelTurno:
    """El contexto de cada turno del chat de la persona: el bloque de conexiones si
    se pregunta por ellas o si ha cambiado lo que falla, y la línea del canal
    siempre al final. Recuerda (en memoria) lo último que dijo de las
    conexiones: tras arrancar, solo lo dice si algo falla."""

    def __init__(self) -> None:
        self._cerrojo = threading.Lock()
        self._huella: tuple | None = None

    def contexto(self, destino: str, texto: str, filas: Mapping[str, Mapping],
                 ahora: datetime) -> str | None:
        linea = linea_canal(destino)
        if not linea:
            return None
        actual = huella(filas, ahora)
        with self._cerrojo:
            cambiada = actual != (self._huella if self._huella is not None else ())
            self._huella = actual
        if pregunta_por_accesos(texto) or cambiada:
            return bloque_conexiones(filas, ahora) + "\n\n" + linea
        return linea
