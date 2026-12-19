"""La carpeta de la UPC: una subcarpeta por asignatura con su contexto.

Por defecto `~/src/upc`; `SECRETARIA_RAIZ_UPC` la cambia. Como cualquier ruta
del perfil, no puede caer bajo `~/.hermes` (`lasecre.rutas._vigilar`).
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from lasecre.rutas import _vigilar

VAR_RAIZ = "SECRETARIA_RAIZ_UPC"
FICHEROS_CONTEXTO: tuple[str, ...] = (
    "course.md",
    "grading.md",
    "deadlines.yaml",
    "projects.md",
    "notes.md",
)

# Zona prohibida: el estado del perfil default de Hermes.


class AsignaturaInvalida(Exception):
    """El nombre de asignatura no es un solo segmento de ruta."""


def raiz(home: Path | None = None) -> Path:
    """`$SECRETARIA_RAIZ_UPC` o `~/src/upc`."""
    valor = os.environ.get(VAR_RAIZ, "").strip()
    return _vigilar(Path(valor).expanduser() if valor else (home or Path.home()) / "src" / "upc")


def _validar_asignatura(nombre: str) -> str:
    limpio = nombre.strip()
    if not limpio or limpio in (".", ".."):
        raise AsignaturaInvalida(f"nombre vacío o relativo: {nombre!r}")
    if limpio.startswith("."):
        raise AsignaturaInvalida(f"nombre oculto: {nombre!r}")
    if "/" in limpio or "\\" in limpio or os.sep in limpio or "\0" in limpio:
        raise AsignaturaInvalida(f"el nombre debe ser un solo segmento: {nombre!r}")
    return limpio


@dataclass(frozen=True, slots=True)
class Asignatura:
    nombre: str
    raiz: Path

    @property
    def contexto(self) -> Path:
        return self.raiz / "context"

    @property
    def practicas(self) -> Path:
        return self.raiz / "practicas"

    @property
    def laboratorios(self) -> Path:
        return self.raiz / "laboratorios"

    @property
    def curso(self) -> Path:
        return self.contexto / "course.md"

    @property
    def evaluacion(self) -> Path:
        return self.contexto / "grading.md"

    @property
    def plazos(self) -> Path:
        return self.contexto / "deadlines.yaml"

    @property
    def proyectos(self) -> Path:
        return self.contexto / "projects.md"

    @property
    def notas(self) -> Path:
        return self.contexto / "notes.md"

    @property
    def ficheros_contexto(self) -> tuple[Path, ...]:
        return tuple(self.contexto / nombre for nombre in FICHEROS_CONTEXTO)

    def rutas_conocidas(self) -> tuple[Path, ...]:
        return (
            self.raiz,
            self.contexto,
            self.practicas,
            self.laboratorios,
            *self.ficheros_contexto,
        )


def asignatura(raiz_upc: Path, nombre: str) -> Asignatura:
    limpio = _validar_asignatura(nombre)
    return Asignatura(nombre=limpio, raiz=_vigilar(Path(raiz_upc) / limpio))


def crear_asignatura(raiz_upc: Path, nombre: str) -> Asignatura:
    """Crea el esqueleto de directorios. Los ficheros de contexto los
    escribe quien tenga algo que decir en ellos."""
    a = asignatura(raiz_upc, nombre)
    for directorio in (a.contexto, a.practicas, a.laboratorios):
        directorio.mkdir(parents=True, exist_ok=True)
    return a
