"""Traspaso de un código 2FA (o de otro dato pedido) desde Telegram hasta su destino.

El código entra por un canal que se registra y se relee (chat, logs, capturas),
así que el dominio impone tres cosas: el valor no se imprime nunca, la ventana
es corta y de un solo uso, y mientras la ventana está abierta un redactor tapa
cualquier tirada de cuatro a ocho cifras en cualquier texto que vaya a un
sumidero. El formato de lo que se espera lo define `lasecre.datos`; sin
formato, una ventana espera un código de 4 a 8 cifras.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum

from lasecre.datos import Formato, validar

TTL_POR_DEFECTO = timedelta(minutes=5)
MARCA_OCULTA = "<2fa-oculto>"

_SEIS_DIGITOS = re.compile(r"(?<![0-9])[0-9]{6}(?![0-9])")
# Lo que tapa el redactor: cualquier código numérico posible (Telegram usa 5).
_CODIGO_NUMERICO = re.compile(r"(?<![0-9])[0-9]{4,8}(?![0-9])")


def buscar_seis_digitos(texto: str) -> str | None:
    """Extrae la primera tirada aislada de seis dígitos, o None.

    Telegram agrupa mensajes de texto consecutivos en un solo evento, así que
    el código puede llegar pegado a otras palabras. El intercept busca aquí y
    entrega el resultado a `SesionDosFA.aceptar`, que sigue exigiendo los seis
    dígitos a solas: la tolerancia es del canal, no de la ventana.
    """
    encontrado = _SEIS_DIGITOS.search(texto)
    return encontrado.group(0) if encontrado else None


class DosFARechazado(Exception):
    """Base de todos los rechazos. Su mensaje jamás incluye el texto recibido."""


class RemitenteAjeno(DosFARechazado):
    pass


class FormatoInvalido(DosFARechazado):
    pass


class SesionCaducada(DosFARechazado):
    pass


class SesionYaUsada(DosFARechazado):
    pass


class EstadoSesion(str, Enum):
    PENDIENTE = "pendiente"
    USADA = "usada"
    CANCELADA = "cancelada"


@dataclass(frozen=True, slots=True, repr=False)
class Codigo:
    """El dato recibido, que solo el adaptador que lo entrega puede leer."""

    _digitos: str = field(repr=False)

    def revelar(self) -> str:
        """Única salida del valor. La usa el adaptador del navegador, nadie más."""
        return self._digitos

    def __repr__(self) -> str:
        return "Codigo(<oculto>)"

    __str__ = __repr__

    def __format__(self, spec: str) -> str:
        return repr(self)


@dataclass(slots=True, repr=False)
class SesionDosFA:
    """Ventana abierta esperando un código de un remitente concreto."""

    propietario: int
    abierta_en: datetime
    ttl: timedelta = TTL_POR_DEFECTO
    estado: EstadoSesion = EstadoSesion.PENDIENTE
    formato: Formato = Formato.CODIGO

    @classmethod
    def abrir(
        cls,
        propietario: int,
        ahora: datetime,
        ttl: timedelta = TTL_POR_DEFECTO,
        formato: Formato = Formato.CODIGO,
    ) -> "SesionDosFA":
        return cls(propietario=propietario, abierta_en=ahora, ttl=ttl, formato=formato)

    @property
    def expira_en(self) -> datetime:
        return self.abierta_en + self.ttl

    def caducado(self, ahora: datetime) -> bool:
        return ahora > self.expira_en

    def pendiente(self, ahora: datetime) -> bool:
        return self.estado is EstadoSesion.PENDIENTE and not self.caducado(ahora)

    def cancelar(self, ahora: datetime) -> None:
        if self.estado is EstadoSesion.PENDIENTE:
            self.estado = EstadoSesion.CANCELADA

    def aceptar(self, texto: str, remitente_id: int, ahora: datetime) -> Codigo:
        """Consume la ventana. El orden de comprobación no filtra nada del texto."""
        if self.estado is not EstadoSesion.PENDIENTE:
            raise SesionYaUsada("la ventana 2FA ya se consumió o se canceló")
        if self.caducado(ahora):
            raise SesionCaducada("la ventana 2FA expiró")
        if remitente_id != self.propietario:
            raise RemitenteAjeno("remitente no autorizado para esta ventana 2FA")
        limpio = texto.strip()
        if not validar(self.formato, limpio):
            raise FormatoInvalido(f"no es un dato de tipo {self.formato.value}")
        self.estado = EstadoSesion.USADA
        return Codigo(limpio)

    def __repr__(self) -> str:
        return (
            f"SesionDosFA(propietario={self.propietario!r}, formato={self.formato.value!r}, "
            f"estado={self.estado.value!r}, expira_en={self.expira_en.isoformat()!r})"
        )

    __str__ = __repr__


class RedactorDosFA:
    """Tapa tiradas de 4 a 8 cifras mientras alguna sesión registrada siga viva.

    Fuera de la ventana no toca nada: un redactor permanente convertiría
    cualquier número de factura o matrícula en ruido.
    """

    def __init__(self, marca: str = MARCA_OCULTA) -> None:
        self._marca = marca
        self._sesiones: list[SesionDosFA] = []

    def registrar(self, sesion: SesionDosFA) -> None:
        self._sesiones.append(sesion)

    def purgar(self, ahora: datetime) -> None:
        self._sesiones = [s for s in self._sesiones if s.pendiente(ahora)]

    def hay_pendiente(self, ahora: datetime) -> bool:
        return any(s.pendiente(ahora) for s in self._sesiones)

    def contiene_codigo(self, texto: str, ahora: datetime) -> bool:
        return self.hay_pendiente(ahora) and _CODIGO_NUMERICO.search(texto) is not None

    def redactar(self, texto: str, ahora: datetime) -> str:
        if not self.hay_pendiente(ahora):
            return texto
        return _CODIGO_NUMERICO.sub(self._marca, texto)
