"""La carpeta de la UPC: una subcarpeta por asignatura (`lasecre_upc.carpeta`)."""

from __future__ import annotations

from pathlib import Path

import pytest

from lasecre.rutas import FugaDeAislamiento
from lasecre_upc import carpeta


def test_raiz_por_defecto_y_con_variable(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv(carpeta.VAR_RAIZ, raising=False)
    assert carpeta.raiz(tmp_path) == tmp_path / "src" / "upc"
    monkeypatch.setenv(carpeta.VAR_RAIZ, str(tmp_path / "apuntes"))
    assert carpeta.raiz(tmp_path) == tmp_path / "apuntes"


def test_la_carpeta_no_puede_caer_bajo_hermes(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv(carpeta.VAR_RAIZ, str(tmp_path / ".hermes" / "upc"))
    with pytest.raises(FugaDeAislamiento):
        carpeta.raiz(tmp_path)


def test_una_asignatura_no_cae_bajo_hermes(tmp_path: Path) -> None:
    for p in carpeta.asignatura(tmp_path / "src" / "upc", "PAR").rutas_conocidas():
        assert ".hermes" not in p.parts


def test_ficheros_de_contexto_del_contrato() -> None:
    assert carpeta.FICHEROS_CONTEXTO == (
        "course.md",
        "grading.md",
        "deadlines.yaml",
        "projects.md",
        "notes.md",
    )


def test_layout_de_una_asignatura(tmp_path: Path) -> None:
    a = carpeta.asignatura(tmp_path / "src" / "upc", "PAR")
    base = tmp_path / "src" / "upc" / "PAR"
    assert isinstance(a, carpeta.Asignatura)
    assert a.raiz == base
    assert a.contexto == base / "context"
    assert a.practicas == base / "practicas"
    assert a.laboratorios == base / "laboratorios"
    assert a.curso == base / "context" / "course.md"
    assert a.evaluacion == base / "context" / "grading.md"
    assert a.plazos == base / "context" / "deadlines.yaml"
    assert a.proyectos == base / "context" / "projects.md"
    assert a.notas == base / "context" / "notes.md"
    assert a.ficheros_contexto == tuple(base / "context" / n for n in carpeta.FICHEROS_CONTEXTO)


def test_crear_asignatura_hace_los_directorios_y_ningun_fichero(tmp_path: Path) -> None:
    a = carpeta.crear_asignatura(tmp_path / "src" / "upc", "PAR")
    assert a.contexto.is_dir() and a.practicas.is_dir() and a.laboratorios.is_dir()
    assert not any(p.is_file() for p in a.raiz.rglob("*"))


def test_crear_asignatura_es_idempotente(tmp_path: Path) -> None:
    carpeta.crear_asignatura(tmp_path / "src" / "upc", "PAR")
    carpeta.crear_asignatura(tmp_path / "src" / "upc", "PAR")


@pytest.mark.parametrize(
    "nombre",
    ["", "   ", "..", "../otro", "PAR/sub", "/abs", "a\\b", ".", ".oculta", "con\0nulo"],
)
def test_nombre_de_asignatura_invalido(tmp_path: Path, nombre: str) -> None:
    with pytest.raises(carpeta.AsignaturaInvalida):
        carpeta.asignatura(tmp_path / "src" / "upc", nombre)
