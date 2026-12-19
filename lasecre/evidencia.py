"""Capturas y ficheros temporales: se crean para enseñarlos y se borran solos.

Toda evidencia nace con fecha de caducidad. Entregarla la borra; si nadie la
entrega, `limpiar` la barre pasado el TTL. Las capturas tomadas durante una
ventana 2FA no esperan al TTL: se van en cuanto la ventana se cierra, porque
el código puede estar en pantalla.
"""

from __future__ import annotations

import os
import secrets
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

from lasecre.dosfa import SesionDosFA

TTL_POR_DEFECTO = timedelta(hours=24)
_MODO_DIR = 0o700
_MODO_FICHERO = 0o600


class EvidenciaDesconocida(Exception):
    """La ruta no la creó este almacén: no se toca."""


class YaEntregada(Exception):
    pass


@dataclass(slots=True)
class Evidencia:
    id: str
    ruta: Path
    creada_en: datetime
    ttl: timedelta
    sesion_2fa: SesionDosFA | None = None
    entregada_en: datetime | None = field(default=None)

    @property
    def entregada(self) -> bool:
        return self.entregada_en is not None

    @property
    def expira_en(self) -> datetime:
        return self.creada_en + self.ttl

    def caducada(self, ahora: datetime) -> bool:
        return ahora > self.expira_en


class AlmacenEvidencia:
    """Directorio de trabajo con inventario en memoria.

    El inventario no persiste a propósito: si el proceso muere, los ficheros
    quedan huérfanos y `limpiar` los barre por mtime.
    """

    def __init__(self, raiz: Path | str, ttl: timedelta = TTL_POR_DEFECTO) -> None:
        self.raiz = Path(raiz)
        self.ttl = ttl
        self._inventario: dict[Path, Evidencia] = {}

    def crear(
        self,
        contenido: bytes,
        ahora: datetime,
        sufijo: str = ".png",
        ttl: timedelta | None = None,
        sesion_2fa: SesionDosFA | None = None,
    ) -> Evidencia:
        self._asegurar_raiz()
        ident = secrets.token_hex(16)
        ruta = self.raiz / f"{ident}{sufijo}"
        fd = os.open(ruta, os.O_WRONLY | os.O_CREAT | os.O_EXCL, _MODO_FICHERO)
        with os.fdopen(fd, "wb") as fh:
            fh.write(contenido)
        evidencia = Evidencia(
            id=ident,
            ruta=ruta,
            creada_en=ahora,
            ttl=self.ttl if ttl is None else ttl,
            sesion_2fa=sesion_2fa,
        )
        self._inventario[ruta] = evidencia
        return evidencia

    def entregar(self, ruta: Path | str, ahora: datetime) -> Evidencia:
        """Marca la evidencia como entregada y la borra del disco."""
        clave = Path(ruta)
        evidencia = self._inventario.get(clave)
        if evidencia is None:
            raise EvidenciaDesconocida(f"{clave} no pertenece a {self.raiz}")
        if evidencia.entregada:
            raise YaEntregada(f"{clave} ya se entregó")
        evidencia.entregada_en = ahora
        self._borrar(clave)
        return evidencia

    def pendientes(self, ahora: datetime) -> tuple[Evidencia, ...]:
        return tuple(
            e
            for e in self._inventario.values()
            if not e.entregada and not e.caducada(ahora)
        )

    def limpiar(self, ahora: datetime) -> tuple[Path, ...]:
        """Borra lo caducado y lo huérfano. Devuelve lo que se llevó."""
        borradas: list[Path] = []
        for ruta, evidencia in list(self._inventario.items()):
            if evidencia.entregada or not evidencia.caducada(ahora):
                continue
            self._borrar(ruta)
            del self._inventario[ruta]
            borradas.append(ruta)
        borradas.extend(self._barrer_huerfanos(ahora))
        return tuple(sorted(set(borradas)))

    def limpiar_dosfa_caducadas(self, ahora: datetime) -> tuple[Path, ...]:
        """Barre las capturas atadas a una ventana 2FA que ya no está abierta.

        No espera al TTL: da igual que la ventana se cerrara por uso, por
        cancelación o por tiempo — si el código pudo estar en pantalla, el
        fichero sobra.
        """
        borradas: list[Path] = []
        for ruta, evidencia in list(self._inventario.items()):
            sesion = evidencia.sesion_2fa
            if sesion is None or evidencia.entregada or sesion.pendiente(ahora):
                continue
            self._borrar(ruta)
            del self._inventario[ruta]
            borradas.append(ruta)
        return tuple(sorted(borradas))

    # --- interno ----------------------------------------------------------

    def _asegurar_raiz(self) -> None:
        self.raiz.mkdir(parents=True, exist_ok=True)
        os.chmod(self.raiz, _MODO_DIR)

    def _borrar(self, ruta: Path) -> None:
        try:
            ruta.unlink()
        except FileNotFoundError:
            pass

    def _barrer_huerfanos(self, ahora: datetime) -> list[Path]:
        if not self.raiz.is_dir():
            return []
        limite = (ahora - self.ttl).timestamp()
        sueltos: list[Path] = []
        for ruta in self.raiz.iterdir():
            if ruta in self._inventario or not ruta.is_file():
                continue
            if ruta.stat().st_mtime < limite:
                self._borrar(ruta)
                sueltos.append(ruta)
        return sueltos
