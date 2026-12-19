"""Máquina de estados de una tarea de la secretaria.

Seis estados y nada más. Las aristas legales están tabuladas junto con las
razones que las justifican, así que una transición sin sentido —"aprobada"
saliendo de `esperando_2fa`— es tan ilegal como una arista inexistente.

`Tarea` es inmutable: `transicionar` devuelve una tarea nueva y el historial
es el registro completo de cómo se llegó hasta aquí.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime
from enum import Enum
from typing import Mapping


class Estado(str, Enum):
    ESPERANDO = "esperando"
    TRABAJANDO = "trabajando"
    ESPERANDO_2FA = "esperando_2fa"
    ESPERANDO_APROBACION = "esperando_aprobacion"
    TERMINADA = "terminada"
    FALLIDA = "fallida"

    @property
    def es_terminal(self) -> bool:
        return self in _TERMINALES


class Razon(str, Enum):
    INICIO = "inicio"
    REQUIERE_2FA = "requiere_2fa"
    REQUIERE_APROBACION = "requiere_aprobacion"
    CODIGO_RECIBIDO = "codigo_recibido"
    APROBADA = "aprobada"
    RECHAZADA = "rechazada"
    TIMEOUT = "timeout"
    EXITO = "exito"
    ERROR = "error"
    CANCELADA = "cancelada"


_TERMINALES: frozenset[Estado] = frozenset({Estado.TERMINADA, Estado.FALLIDA})

# Arista -> razones que la justifican. `CANCELADA` no aparece aquí: cancelar es
# una arista universal desde cualquier estado vivo (el /stop de Telegram).
_ARISTAS: Mapping[tuple[Estado, Estado], frozenset[Razon]] = {
    (Estado.ESPERANDO, Estado.TRABAJANDO): frozenset({Razon.INICIO}),
    (Estado.TRABAJANDO, Estado.ESPERANDO_2FA): frozenset({Razon.REQUIERE_2FA}),
    (Estado.TRABAJANDO, Estado.ESPERANDO_APROBACION): frozenset({Razon.REQUIERE_APROBACION}),
    (Estado.TRABAJANDO, Estado.TERMINADA): frozenset({Razon.EXITO}),
    (Estado.TRABAJANDO, Estado.FALLIDA): frozenset({Razon.ERROR}),
    (Estado.ESPERANDO_2FA, Estado.TRABAJANDO): frozenset({Razon.CODIGO_RECIBIDO}),
    (Estado.ESPERANDO_2FA, Estado.FALLIDA): frozenset({Razon.TIMEOUT}),
    (Estado.ESPERANDO_APROBACION, Estado.TRABAJANDO): frozenset({Razon.APROBADA}),
    (Estado.ESPERANDO_APROBACION, Estado.FALLIDA): frozenset({Razon.RECHAZADA}),
}


class TransicionIlegal(Exception):
    """Se intentó una arista que la máquina no tiene, o con una razón ajena."""

    def __init__(self, origen: Estado, destino: Estado, razon: Razon) -> None:
        super().__init__(
            f"transición ilegal {origen.value} -> {destino.value} por {razon.value}"
        )
        self.origen = origen
        self.destino = destino
        self.razon = razon


def destinos_legales(origen: Estado) -> frozenset[Estado]:
    """Destinos alcanzables desde `origen`, incluida la cancelación."""
    if origen.es_terminal:
        return frozenset()
    tabulados = {destino for (o, destino) in _ARISTAS if o is origen}
    return frozenset(tabulados | {Estado.FALLIDA})


def razones_legales(origen: Estado, destino: Estado) -> frozenset[Razon]:
    if origen.es_terminal:
        return frozenset()
    razones = set(_ARISTAS.get((origen, destino), frozenset()))
    if destino is Estado.FALLIDA:
        razones.add(Razon.CANCELADA)
    return frozenset(razones)


@dataclass(frozen=True, slots=True)
class Transicion:
    origen: Estado
    destino: Estado
    razon: Razon
    en: datetime
    detalle: str = ""


@dataclass(frozen=True, slots=True)
class Tarea:
    id: str
    descripcion: str
    estado: Estado
    creada_en: datetime
    actualizada_en: datetime
    historial: tuple[Transicion, ...] = field(default=())

    @classmethod
    def nueva(cls, id: str, descripcion: str, ahora: datetime) -> "Tarea":
        return cls(
            id=id,
            descripcion=descripcion,
            estado=Estado.ESPERANDO,
            creada_en=ahora,
            actualizada_en=ahora,
        )

    @classmethod
    def en_estado(
        cls, id: str, descripcion: str, estado: Estado, ahora: datetime
    ) -> "Tarea":
        """Rehidratación desde almacenamiento (o atajo de test)."""
        return cls(
            id=id,
            descripcion=descripcion,
            estado=estado,
            creada_en=ahora,
            actualizada_en=ahora,
        )

    @property
    def esta_viva(self) -> bool:
        return not self.estado.es_terminal

    def transicionar(
        self,
        destino: Estado,
        razon: Razon,
        ahora: datetime,
        detalle: str = "",
    ) -> "Tarea":
        if razon not in razones_legales(self.estado, destino):
            raise TransicionIlegal(self.estado, destino, razon)
        paso = Transicion(
            origen=self.estado, destino=destino, razon=razon, en=ahora, detalle=detalle
        )
        return replace(
            self,
            estado=destino,
            actualizada_en=ahora,
            historial=self.historial + (paso,),
        )

    def cancelar(self, ahora: datetime, detalle: str = "") -> "Tarea":
        """Corta la tarea desde cualquier estado vivo. Es el `/stop` de Telegram."""
        return self.transicionar(Estado.FALLIDA, Razon.CANCELADA, ahora, detalle)
