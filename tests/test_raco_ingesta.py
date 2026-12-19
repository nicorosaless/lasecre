from __future__ import annotations

from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from lasecre_upc.raco.contexto import leer_yaml
from lasecre_upc.raco.ingesta import ingerir, main
from lasecre_upc.raco.inventario import (
    Asignatura,
    Documento,
    FechaConFuente,
    Inventario,
    Laboratorio,
    Practica,
    cargar,
    guardar,
    ruta_inventario,
)
from tests.apoyo_pdf import pdf_minimo

AHORA = datetime(2026, 9, 8, 12, 0, tzinfo=timezone.utc)
HOY = date(2026, 9, 8)
PAR = Asignatura(codigo="270AA010", nombre="Paral·lelisme", cuatrimestre="2026Q1")


def descarga_par(raiz: Path, *, confirmada_p2: bool = False) -> Path:
    """Un scrape de Raco tal y como lo dejaría el agente: JSON + ficheros."""
    dir_asig = raiz / "PAR"
    dir_asig.mkdir(parents=True, exist_ok=True)
    (dir_asig / "p1-enunciado.pdf").write_bytes(
        pdf_minimo(["Practica 1: OpenMP", "Ejercicio 1: paralelizar el bucle"])
    )
    (dir_asig / "guia.md").write_text("# Guía docente\n", encoding="utf-8")
    guardar(
        Inventario(
            asignatura=PAR,
            practicas=(
                Practica(
                    asignatura="PAR",
                    titulo="Práctica 1: OpenMP",
                    enunciado_url="https://raco.fib.upc.edu/par/p1.pdf",
                    fecha_entrega=FechaConFuente(date(2026, 10, 20), "Raco > Avisos 08/09", True),
                ),
                Practica(
                    asignatura="PAR",
                    titulo="Práctica 2: MPI",
                    fecha_entrega=FechaConFuente(
                        date(2026, 11, 15), "Raco > Tablón (sin fecha oficial)", confirmada_p2
                    ),
                ),
            ),
            laboratorios=(Laboratorio(asignatura="PAR", titulo="Lab 1"),),
            documentos=(
                Documento("PAR", "Enunciado P1", "https://raco.fib.upc.edu/par/p1.pdf", "p1-enunciado.pdf"),
                Documento("PAR", "Guía docente", "https://raco.fib.upc.edu/par/guia", "guia.md"),
            ),
        ),
        dir_asig / "inventario.json",
    )
    return raiz


def ingerir_par(tmp_path: Path, **kw) -> object:
    descargas = descarga_par(tmp_path / "descargas", **kw)
    return ingerir(
        descargas,
        tmp_path / "upc",
        ahora=AHORA,
        hoy=HOY,
    )


# --- el árbol que queda ----------------------------------------------------


def test_deja_el_layout_de_la_asignatura(tmp_path: Path) -> None:
    ingerir_par(tmp_path)
    asig = tmp_path / "upc" / "PAR"
    assert sorted(p.name for p in (asig / "context").iterdir()) == [
        "course.md",
        "deadlines.yaml",
        "grading.md",
        "inventario.json",
        "notes.md",
        "projects.md",
    ]
    assert (asig / "practicas" / "practica-1-openmp" / "statement.md").exists()
    assert (asig / "laboratorios" / "lab-1" / "ESTADO.md").exists()


def test_los_documentos_se_mueven_y_dejan_de_estar_en_descargas(tmp_path: Path) -> None:
    ingerir_par(tmp_path)
    assert not (tmp_path / "descargas" / "PAR" / "guia.md").exists()
    assert (tmp_path / "upc" / "PAR" / "documentos" / "guia.md").exists()


def test_el_inventario_guardado_gana_ruta_local_y_hash(tmp_path: Path) -> None:
    ingerir_par(tmp_path)
    inv = cargar(ruta_inventario(tmp_path / "upc", "PAR"))
    guia = next(d for d in inv.documentos if d.titulo == "Guía docente")
    assert guia.ruta_local == "PAR/documentos/guia.md"
    assert guia.sha256 and len(guia.sha256) == 64


def test_la_practica_con_enunciado_se_prepara_con_su_original(tmp_path: Path) -> None:
    ingerir_par(tmp_path)
    carpeta = tmp_path / "upc" / "PAR" / "practicas" / "practica-1-openmp"
    assert (carpeta / "original" / "p1-enunciado.pdf").exists()
    statement = (carpeta / "statement.md").read_text(encoding="utf-8")
    assert "Ejercicio 1: paralelizar el bucle" in statement
    assert "2026-10-20" in statement and "Raco > Avisos 08/09" in statement


def test_una_practica_sin_enunciado_descargado_lo_dice_en_vez_de_fingirlo(tmp_path: Path) -> None:
    ingerir_par(tmp_path)
    statement = (
        tmp_path / "upc" / "PAR" / "practicas" / "practica-2-mpi" / "statement.md"
    ).read_text(encoding="utf-8")
    assert "sin original descargado" in statement


def test_deadlines_recoge_las_dos_fechas_con_su_estado_de_confirmacion(tmp_path: Path) -> None:
    ingerir_par(tmp_path)
    plazos = leer_yaml(
        (tmp_path / "upc" / "PAR" / "context" / "deadlines.yaml").read_text(encoding="utf-8")
    )
    assert [(p["titulo"], p["confirmada"]) for p in plazos] == [
        ("Práctica 1: OpenMP", True),
        ("Práctica 2: MPI", False),
    ]


# --- resumen ---------------------------------------------------------------


def test_el_resumen_lleva_los_ficheros_de_contexto_con_su_sha(tmp_path: Path) -> None:
    resultado = ingerir_par(tmp_path)
    par = resultado.asignaturas[0]
    assert par.asignatura == "PAR" and "PAR" in par.texto
    assert any(a.ruta.endswith("deadlines.yaml") and len(a.sha256) == 64 for a in par.artefactos)
    assert not (tmp_path / "receipts.jsonl").exists()


# --- repetir ---------------------------------------------------------------


def test_repetir_la_ingesta_no_cambia_un_solo_byte(tmp_path: Path) -> None:
    ingerir_par(tmp_path)
    contexto = tmp_path / "upc" / "PAR" / "context"
    antes = {p.name: p.read_bytes() for p in sorted(contexto.iterdir())}
    ingerir_par(tmp_path)
    assert {p.name: p.read_bytes() for p in sorted(contexto.iterdir())} == antes


def test_repetir_no_duplica_practicas_ni_documentos(tmp_path: Path) -> None:
    ingerir_par(tmp_path)
    ingerir_par(tmp_path)
    inv = cargar(ruta_inventario(tmp_path / "upc", "PAR"))
    assert len(inv.practicas) == 2 and len(inv.documentos) == 2
    carpetas = list((tmp_path / "upc" / "PAR" / "practicas").iterdir())
    assert len(carpetas) == 2


def test_una_fecha_ya_confirmada_no_la_degrada_un_scrape_posterior(tmp_path: Path) -> None:
    ingerir_par(tmp_path, confirmada_p2=True)
    ingerir_par(tmp_path, confirmada_p2=False)
    inv = cargar(ruta_inventario(tmp_path / "upc", "PAR"))
    p2 = next(p for p in inv.practicas if p.titulo == "Práctica 2: MPI")
    assert p2.fecha_entrega.confirmada is True


# --- bordes ----------------------------------------------------------------


def test_un_directorio_sin_inventario_se_salta_y_se_reporta(tmp_path: Path) -> None:
    descargas = descarga_par(tmp_path / "descargas")
    (descargas / "BASURA").mkdir()
    resultado = ingerir(
        descargas,
        tmp_path / "upc",
        ahora=AHORA,
        hoy=HOY,
    )
    assert resultado.saltadas == ("BASURA",)
    assert [r.asignatura for r in resultado.asignaturas] == ["PAR"]


def test_un_directorio_de_descargas_que_no_existe_es_un_error(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        ingerir(tmp_path / "no-esta", tmp_path / "upc", ahora=AHORA, hoy=HOY)


# --- la CLI ----------------------------------------------------------------


def test_la_cli_ingiere_y_resume(tmp_path: Path, capsys) -> None:
    descargas = descarga_par(tmp_path / "descargas")
    codigo = main(
        [
            str(descargas),
            "--upc",
            str(tmp_path / "upc"),
            "--hoy",
            "2026-09-08",
        ]
    )
    salida = capsys.readouterr().out
    assert codigo == 0
    assert "PAR" in salida and "2 prácticas" in salida
    assert (tmp_path / "upc" / "PAR" / "context" / "deadlines.yaml").exists()
