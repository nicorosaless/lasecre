"""La tarea de cada turno, sin el modelo.

Antes el alma obligaba al modelo a abrir una tarea (`tarea_iniciar`) y a
cerrarla (`tarea_transicion`) en cada encargo: 80 mensajes del asistente en
tres días no hacían otra cosa (P-2610-secre-eficiencia, fase 3). Ahora cada
mensaje de la persona abre una tarea, así `/estado` y `/parar` siguen viendo qué está
haciendo. Al acabar el turno se cierra: terminada si fue bien, fallida si
falló o se interrumpió. Si quedó esperando un 2FA o una aprobación, no se toca.

Los recibos (`receipts.jsonl`) salieron en el paso 3 del plan de reducción:
nadie los leía. El fichero viejo se queda donde estaba.

Sin Hermes: el plugin traduce sus hooks a estas llamadas.
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Callable

from lasecre.almacen import Almacen, nuevo_id
from lasecre.estados import Estado, Razon, Tarea

_SEIS_DIGITOS = re.compile(r"\d{6}")


def es_fallo(salida) -> bool:
    """¿La herramienta dice que falló? error, isError, ok false dentro de un MCP
    o un código de salida distinto de 0. Lo usa el plugin para no contar como
    hecho un gesto de escritorio que falló."""
    if isinstance(salida, str):
        texto = salida.strip()
        if texto.lower().startswith(("error", "traceback")):
            return True
        try:
            salida = json.loads(texto)
        except ValueError:
            return False
    if isinstance(salida, dict):
        if salida.get("error") or salida.get("isError") or salida.get("success") is False:
            return True
        # Un ok false de un MCP llega como resultado normal: {"result": {…}}.
        dentro = salida.get("result")
        if isinstance(dentro, str):
            try:
                dentro = json.loads(dentro)
            except ValueError:
                dentro = None
        if isinstance(dentro, dict) and (dentro.get("ok") is False or dentro.get("isError")):
            return True
        codigo = salida.get("exit_code", salida.get("returncode"))
        if isinstance(codigo, int) and codigo != 0:
            return True
    return False


class Papeleo:
    def __init__(self, almacen: Almacen, reloj: Callable[[], datetime]) -> None:
        self.almacen = almacen
        self.reloj = reloj
        self._tareas: dict[str, str] = {}   # turno -> id de tarea

    # --- tareas --------------------------------------------------------------

    def empezar_turno(self, turno: str, mensaje: str) -> str:
        ahora = self.reloj()
        texto = _SEIS_DIGITOS.sub("······", " ".join((mensaje or "").split()))[:80]
        # Nace ya trabajando y se guarda una vez: el mismo historial que crear
        # y transicionar, con un fsync delante del turno y no dos.
        tarea = Tarea.nueva(nuevo_id(), f"mensaje de la persona: {texto or '(sin texto)'}", ahora)
        tarea = self.almacen.guardar(tarea.transicionar(Estado.TRABAJANDO, Razon.INICIO, ahora))
        self._tareas[turno] = tarea.id
        return tarea.id

    def acabar_turno(self, turno: str, *, fallo: bool = False, interrumpido: bool = False) -> Estado | None:
        tarea_id = self._tareas.pop(turno, None)
        tarea = self.almacen.leer(tarea_id) if tarea_id else None
        if tarea is None or tarea.estado is not Estado.TRABAJANDO:
            return tarea.estado if tarea else None  # esperando 2FA o aprobación, o ya cerrada
        if interrumpido:
            destino, razon = Estado.FALLIDA, Razon.CANCELADA
        elif fallo:
            destino, razon = Estado.FALLIDA, Razon.ERROR
        else:
            destino, razon = Estado.TERMINADA, Razon.EXITO
        return self.almacen.transicionar(tarea.id, destino, razon, self.reloj()).estado
