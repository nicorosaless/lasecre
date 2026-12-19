"""Qué puede hacer la secretaria sola y qué espera un sí por Telegram.

La lista de acciones es cerrada: si aparece una acción nueva hay que
clasificarla aquí, y esa es justamente la conversación que queremos forzar.
Entregar, enviar, borrar y todo lo irreversible esperan aprobación.

`comando` (fase 5, `docs/plan-secre-una/plan.md`, 2.5) es lo único reversible
que espera un sí: un comando o una herramienta de un hilo o de un turno que la
secre quiere confirmar antes de lanzar. Es lo único que admite «🕐 Esta
sesión» (`lasecre.guarda_envios.admite_sesion`). Envíos, entregas, borrados
y pagos (`irreversible`) van siempre de uno en uno: `IRREVERSIBLES`.
"""

from __future__ import annotations

import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import Enum

TTL_POR_DEFECTO = timedelta(minutes=10)


class Accion(str, Enum):
    LEER = "leer"
    CAPTURAR = "capturar"
    NAVEGAR = "navegar"
    DESCARGAR = "descargar"
    ESCRIBIR = "escribir"   # en las carpetas propias de la persona; no pide nada
    ENTREGAR = "entregar"
    ENVIAR = "enviar"
    BORRAR = "borrar"
    IRREVERSIBLE = "irreversible"
    COMANDO = "comando"


# Lo que no se puede deshacer: una aprobación por acción, nunca «Esta sesión».
IRREVERSIBLES: frozenset[Accion] = frozenset(
    {Accion.ENTREGAR, Accion.ENVIAR, Accion.BORRAR, Accion.IRREVERSIBLE}
)

ACCIONES_CON_APROBACION: frozenset[Accion] = IRREVERSIBLES | {Accion.COMANDO}


def requiere_aprobacion(accion: Accion) -> bool:
    return accion in ACCIONES_CON_APROBACION


def es_irreversible(accion) -> bool:
    """¿Va de una en una? Lo que no es una `Accion` conocida, también: falla
    cerrado, y nada que no se sepa clasificar gana «Esta sesión»."""
    try:
        accion = Accion(accion)
    except ValueError:
        return True
    return accion not in ACCIONES_CON_APROBACION - IRREVERSIBLES


class EstadoAprobacion(str, Enum):
    PENDIENTE = "pendiente"
    CONCEDIDA = "concedida"
    RECHAZADA = "rechazada"


class NoRequiereAprobacion(Exception):
    """Pedir permiso para leer es un error de programación, no un caso de uso."""


class AprobacionRechazada(Exception):
    """Base de los rechazos al resolver una aprobación."""


class TokenInvalido(AprobacionRechazada):
    pass


class AprobadorAjeno(AprobacionRechazada):
    pass


class AprobacionCaducada(AprobacionRechazada):
    pass


class AprobacionYaResuelta(AprobacionRechazada):
    pass


@dataclass(slots=True, repr=False)
class Aprobacion:
    accion: Accion
    propietario: int
    token: str
    solicitada_en: datetime
    ttl: timedelta = TTL_POR_DEFECTO
    estado: EstadoAprobacion = EstadoAprobacion.PENDIENTE
    resuelta_en: datetime | None = None

    @classmethod
    def solicitar(
        cls,
        accion: Accion,
        propietario: int,
        ahora: datetime,
        ttl: timedelta = TTL_POR_DEFECTO,
    ) -> "Aprobacion":
        if not requiere_aprobacion(accion):
            raise NoRequiereAprobacion(f"{accion.value} no espera aprobación")
        return cls(
            accion=accion,
            propietario=propietario,
            token=secrets.token_urlsafe(16),
            solicitada_en=ahora,
            ttl=ttl,
        )

    @property
    def expira_en(self) -> datetime:
        return self.solicitada_en + self.ttl

    @property
    def concedida(self) -> bool:
        return self.estado is EstadoAprobacion.CONCEDIDA

    def caducada(self, ahora: datetime) -> bool:
        return ahora > self.expira_en

    def pendiente(self, ahora: datetime) -> bool:
        return self.estado is EstadoAprobacion.PENDIENTE and not self.caducada(ahora)

    def conceder(self, token: str, remitente_id: int, ahora: datetime) -> "Aprobacion":
        return self._resolver(token, remitente_id, ahora, EstadoAprobacion.CONCEDIDA)

    def rechazar(self, token: str, remitente_id: int, ahora: datetime) -> "Aprobacion":
        return self._resolver(token, remitente_id, ahora, EstadoAprobacion.RECHAZADA)

    def _resolver(
        self, token: str, remitente_id: int, ahora: datetime, destino: EstadoAprobacion
    ) -> "Aprobacion":
        if self.estado is not EstadoAprobacion.PENDIENTE:
            raise AprobacionYaResuelta(f"la aprobación ya está {self.estado.value}")
        if self.caducada(ahora):
            raise AprobacionCaducada("la ventana de aprobación expiró")
        if remitente_id != self.propietario:
            raise AprobadorAjeno("solo el propietario aprueba")
        if not secrets.compare_digest(token, self.token):
            raise TokenInvalido("token de aprobación inválido")
        self.estado = destino
        self.resuelta_en = ahora
        return self

    def __repr__(self) -> str:
        return (
            f"Aprobacion(accion={self.accion.value!r}, propietario={self.propietario!r}, "
            f"estado={self.estado.value!r}, expira_en={self.expira_en.isoformat()!r})"
        )
