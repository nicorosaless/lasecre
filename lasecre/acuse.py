"""El acuse inmediato: «En ello…» en cuanto llega un mensaje de la persona.

Decisión de la persona del 2026-11-18 (punto 5): al recibir un mensaje, en menos de
2 s aparece un «en ello…» que se va editando con el progreso y se sustituye
por la respuesta. Antes, lo primero visible era la burbuja de pasos de Hermes,
que nace con la primera herramienta: mediana de 10,7 s desde el mensaje, y
ninguno de 54 turnos por debajo de 2 s.

El plugin manda el acuse desde `pre_gateway_dispatch` y envuelve
`TelegramAdapter.send`. Esta clase solo lleva la cuenta, por `(chat, tema)`:

- el rastro de pasos de la secre (`lasecre.narracion`, fase E) **adopta**
  el acuse con `adoptar`: lo edita con cada paso y al acabar lo deja plegado
  encima de la respuesta, así que nadie lo borra;
- la primera burbuja de pasos de Hermes (un envío sin `notify`, hoy apagada
  con `tool_progress: off`) también lo adopta: en vez de un mensaje nuevo, se edita el acuse con los pasos y Hermes
  sigue editándolo y lo borra al acabar (`cleanup_progress`), como siempre;
- si no hay pasos, la respuesta final (`notify=True`) **borra** el acuse;
- si el turno acaba sin respuesta ([SILENT], error), se borra al acabar;
- si la burbuja llega antes de que el acuse tenga id, el acuse sobra y se
  borra en cuanto sale.

Sin Hermes ni red: el plugin hace las llamadas.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from enum import Enum

TEXTO = "En ello…"


class Envio(Enum):
    PROGRESO = "progreso"  # burbuja de pasos o mensaje de estado del turno
    FINAL = "final"  # la respuesta (Hermes la marca con notify)
    OTRO = "otro"  # streaming editable, entrega de cron…: no se toca


@dataclass
class _Acuse:
    abierto: float
    mensaje: str | None = None
    adoptado: bool = False
    sobra: bool = False


class Acuses:
    CADUCA_S = 600.0

    def __init__(self) -> None:
        self._acuses: dict[tuple[str, str], _Acuse] = {}
        self._cerrojo = threading.Lock()

    @staticmethod
    def clase(metadata: dict | None) -> Envio:
        meta = metadata or {}
        if meta.get("notify"):
            return Envio.FINAL
        if meta.get("expect_edits") or meta.get("job_id"):
            return Envio.OTRO
        return Envio.PROGRESO

    def abrir(self, chat: str, tema: str, ahora: float | None = None) -> None:
        with self._cerrojo:
            self._acuses[(str(chat), str(tema or ""))] = _Acuse(_reloj(ahora))

    def abierto(self, chat: str, tema: str) -> bool:
        with self._cerrojo:
            return (str(chat), str(tema or "")) in self._acuses

    def enviado(self, chat: str, tema: str, mensaje: str, ahora: float | None = None) -> str | None:
        """El acuse ya está en el chat. `borrar` si una burbuja se le adelantó."""
        with self._cerrojo:
            acuse = self._acuses.get((str(chat), str(tema or "")))
            if acuse is None:
                return "borrar"
            if acuse.sobra:
                self._acuses.pop((str(chat), str(tema or "")), None)
                return "borrar"
            acuse.mensaje = str(mensaje)
            return None

    def fallido(self, chat: str, tema: str) -> None:
        with self._cerrojo:
            self._acuses.pop((str(chat), str(tema or "")), None)

    def al_enviar(self, chat: str, tema: str, clase: Envio,
                  ahora: float | None = None) -> tuple[str, str] | None:
        """Qué hacer con el acuse ante un envío de Hermes: editarlo, borrarlo o nada."""
        clave = (str(chat), str(tema or ""))
        with self._cerrojo:
            acuse = self._acuses.get(clave)
            if acuse is None or acuse.adoptado or clase is Envio.OTRO:
                return None
            if _reloj(ahora) - acuse.abierto > self.CADUCA_S:
                self._acuses.pop(clave, None)
                return None
            if acuse.mensaje is None:
                # Aún no ha salido: que salga y se borre solo.
                acuse.sobra = True
                return None
            if clase is Envio.PROGRESO:
                acuse.adoptado = True
                return "editar", acuse.mensaje
            self._acuses.pop(clave, None)
            return "borrar", acuse.mensaje

    def adoptar(self, chat: str, tema: str, ahora: float | None = None) -> str | None:
        """El rastro de la secre se queda con el acuse. Devuelve su id, o None
        si no hay acuse o aún no ha salido (entonces sobra y se borra al salir)."""
        clave = (str(chat), str(tema or ""))
        with self._cerrojo:
            acuse = self._acuses.get(clave)
            if acuse is None or acuse.adoptado:
                return None
            if _reloj(ahora) - acuse.abierto > self.CADUCA_S:
                self._acuses.pop(clave, None)
                return None
            if acuse.mensaje is None:
                acuse.sobra = True
                return None
            acuse.adoptado = True
            return acuse.mensaje

    def al_acabar(self, chat: str, tema: str) -> str | None:
        """El turno ha acabado. Devuelve el id a borrar si nadie lo adoptó."""
        with self._cerrojo:
            acuse = self._acuses.pop((str(chat), str(tema or "")), None)
            if acuse is None or acuse.adoptado:
                return None
            if acuse.mensaje is None:
                acuse.sobra = True
                self._acuses[(str(chat), str(tema or ""))] = acuse
                return None
            return acuse.mensaje


def _reloj(ahora: float | None) -> float:
    return time.monotonic() if ahora is None else ahora
