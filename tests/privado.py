"""Pruebas que necesitan lo que se queda en la instancia del autor (`config/lasecre/publico.txt`).

En el repo público esas piezas no están y la prueba se salta; en la instancia
corre igual que siempre.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent


def _falta_modulo(nombre: str) -> bool:
    try:
        return importlib.util.find_spec(nombre) is None
    except ModuleNotFoundError:
        return True


def _faltan(rutas: tuple[str, ...]) -> list[str]:
    return [r for r in rutas if not (RAIZ / r).exists()]


def modulo(nombre: str):
    """Se salta si no está el módulo (`lasecre_t3`, `voz`…)."""
    return pytest.mark.skipif(_falta_modulo(nombre), reason=f"{nombre} se queda en la instancia del autor")


def ficheros(*rutas: str):
    """Se salta si falta alguna de las rutas (relativas a la raíz del repo)."""
    faltan = _faltan(rutas)
    return pytest.mark.skipif(bool(faltan), reason=f"{', '.join(faltan)} se queda en la instancia del autor")


def saltar_sin_modulo(nombre: str) -> None:
    """Como `modulo`, para un caso concreto de un test parametrizado."""
    if _falta_modulo(nombre):
        pytest.skip(f"{nombre} se queda en la instancia del autor")


def saltar_sin(*rutas: str) -> None:
    """Como `ficheros`, para un caso concreto de un test parametrizado."""
    if faltan := _faltan(rutas):
        pytest.skip(f"{', '.join(faltan)} se queda en la instancia del autor")
