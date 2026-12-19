"""Barrido diario: capturas huérfanas, esperas vencidas y códigos sin recoger.

`python -m lasecre.limpieza`. Lo lanza un timer de usuario una vez al día,
y también se puede lanzar a mano sin miedo: no toca nada vivo.

El inventario de `AlmacenEvidencia` es de memoria a propósito, así que un
proceso nuevo no sabe qué ficheros creó otro. Da igual: el barrido de
huérfanos va por `mtime`, que es justo lo que hace falta cuando el proceso que
los creó ya no existe.
"""

from __future__ import annotations

import argparse
import json
import os
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path

from lasecre.almacen import Almacen
from lasecre.buzon import Buzon
from lasecre.evidencia import AlmacenEvidencia
from lasecre.rutas import Rutas
from lasecre.servicio import ahora_utc


@dataclass(frozen=True, slots=True)
class Barrido:
    evidencias: int
    solicitudes: int
    codigos: int

    @property
    def total(self) -> int:
        return self.evidencias + self.solicitudes + self.codigos

    def como_texto(self) -> str:
        if not self.total:
            return "Nada que limpiar."
        return (
            f"Limpiadas {self.evidencias} evidencias, "
            f"{self.solicitudes} esperas vencidas y {self.codigos} códigos sin recoger."
        )


def limpiar(rutas: Rutas | None = None, ahora: datetime | None = None) -> Barrido:
    """Un barrido completo. Devuelve cuántas cosas se llevó de cada clase."""
    rutas = (rutas or rutas_del_entorno()).preparar()
    instante = ahora or ahora_utc()
    evidencias = len(AlmacenEvidencia(rutas.evidencia).limpiar(instante))
    codigos = len(Buzon(rutas.buzon).barrer(instante))
    with Almacen(rutas.db_estado) as almacen:
        solicitudes = len(almacen.caducar(instante))
    return Barrido(evidencias=evidencias, solicitudes=solicitudes, codigos=codigos)


def rutas_del_entorno() -> Rutas:
    campos: dict[str, Path] = {}
    for variable, campo in (
        ("SECRETARIA_RAIZ_ESTADO", "raiz_estado"),
    ):
        valor = os.environ.get(variable)
        if valor:
            campos[campo] = Path(valor)
    return Rutas(**campos)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="lasecre.limpieza",
        description="Barre evidencias huérfanas, esperas vencidas y códigos sin recoger.",
    )
    parser.add_argument("--json", action="store_true", help="salida legible por máquina")
    argumentos = parser.parse_args(argv)
    barrido = limpiar()
    if argumentos.json:
        print(json.dumps(asdict(barrido), ensure_ascii=False))
    else:
        print(barrido.como_texto())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
