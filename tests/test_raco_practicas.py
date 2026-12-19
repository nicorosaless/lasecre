from __future__ import annotations

import hashlib
from datetime import date
from pathlib import Path

import pytest

from lasecre_upc.raco.inventario import FechaConFuente
from lasecre_upc.raco.practicas import (
    MARCA_PENDIENTE,
    PracticaPreparada,
    preparar_practica,
)
from tests.apoyo_pdf import pdf_minimo

HOY = date(2026, 9, 8)


@pytest.fixture
def enunciado_pdf(tmp_path: Path) -> Path:
    destino = tmp_path / "descargas" / "p1-enunciado.pdf"
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_bytes(
        pdf_minimo(["Practica 1: OpenMP", "Entrega: 20 de octubre", "Ejercicio 1: paralelizar"])
    )
    return destino


def preparar(tmp_path: Path, originales: list[Path], **kw) -> PracticaPreparada:
    return preparar_practica(
        tmp_path / "upc", "PAR", "Práctica 1: OpenMP", originales, hoy=HOY, **kw
    )


def sha256(ruta: Path) -> str:
    return hashlib.sha256(ruta.read_bytes()).hexdigest()


# --- el árbol --------------------------------------------------------------


def test_crea_la_carpeta_con_el_slug_del_titulo(tmp_path: Path, enunciado_pdf: Path) -> None:
    hecho = preparar(tmp_path, [enunciado_pdf])
    assert hecho.carpeta == tmp_path / "upc" / "PAR" / "practicas" / "practica-1-openmp"
    assert sorted(p.name for p in hecho.carpeta.iterdir()) == [
        "ESTADO.md",
        "RUN.md",
        "original",
        "statement.md",
    ]


def test_copia_el_original_sin_tocarlo(tmp_path: Path, enunciado_pdf: Path) -> None:
    hecho = preparar(tmp_path, [enunciado_pdf])
    copia = hecho.carpeta / "original" / "p1-enunciado.pdf"
    assert copia.read_bytes() == enunciado_pdf.read_bytes()


def test_sha256sums_lleva_el_hash_real_y_va_ordenado(tmp_path: Path, enunciado_pdf: Path) -> None:
    otro = tmp_path / "descargas" / "a-anexo.txt"
    otro.write_text("anexo\n", encoding="utf-8")
    hecho = preparar(tmp_path, [enunciado_pdf, otro])
    sumas = (hecho.carpeta / "original" / "SHA256SUMS").read_text(encoding="utf-8").splitlines()
    assert sumas == [
        f"{sha256(otro)}  a-anexo.txt",
        f"{sha256(enunciado_pdf)}  p1-enunciado.pdf",
    ]


# --- statement.md ----------------------------------------------------------


def test_statement_referencia_el_original_por_ruta_relativa_y_hash(
    tmp_path: Path, enunciado_pdf: Path
) -> None:
    hecho = preparar(tmp_path, [enunciado_pdf])
    texto = (hecho.carpeta / "statement.md").read_text(encoding="utf-8")
    assert "original/p1-enunciado.pdf" in texto
    assert sha256(enunciado_pdf) in texto
    assert str(tmp_path) not in texto  # nada de rutas absolutas del disco


def test_statement_extrae_el_texto_del_pdf_con_pdftotext(
    tmp_path: Path, enunciado_pdf: Path
) -> None:
    texto = (preparar(tmp_path, [enunciado_pdf]).carpeta / "statement.md").read_text("utf-8")
    assert "Practica 1: OpenMP" in texto
    assert "Ejercicio 1: paralelizar" in texto


def test_el_texto_extraido_va_marcado_como_derivado(tmp_path: Path, enunciado_pdf: Path) -> None:
    texto = (preparar(tmp_path, [enunciado_pdf]).carpeta / "statement.md").read_text("utf-8")
    assert "derivad" in texto.lower()
    assert "autoritativ" in texto.lower()


def test_un_md_o_un_txt_se_copian_en_claro(tmp_path: Path) -> None:
    fuente = tmp_path / "descargas" / "enunciado.md"
    fuente.parent.mkdir(parents=True, exist_ok=True)
    fuente.write_text("# Enunciado\n\nHaz la práctica.\n", encoding="utf-8")
    texto = (preparar(tmp_path, [fuente]).carpeta / "statement.md").read_text("utf-8")
    assert "Haz la práctica." in texto


def test_un_formato_que_no_se_sabe_leer_queda_pendiente(tmp_path: Path) -> None:
    fuente = tmp_path / "descargas" / "material.zip"
    fuente.parent.mkdir(parents=True, exist_ok=True)
    fuente.write_bytes(b"PK\x03\x04no soy texto")
    texto = (preparar(tmp_path, [fuente]).carpeta / "statement.md").read_text("utf-8")
    assert "extracción pendiente" in texto


def test_sin_fecha_lo_dice_en_vez_de_inventarla(tmp_path: Path, enunciado_pdf: Path) -> None:
    texto = (preparar(tmp_path, [enunciado_pdf]).carpeta / "statement.md").read_text("utf-8")
    assert "sin plazo confirmado" in texto


def test_con_fecha_la_escribe_con_su_fuente(tmp_path: Path, enunciado_pdf: Path) -> None:
    hecho = preparar(
        tmp_path,
        [enunciado_pdf],
        fecha_entrega=FechaConFuente(date(2026, 10, 20), "Raco > Avisos 08/09", True),
    )
    texto = (hecho.carpeta / "statement.md").read_text("utf-8")
    assert "2026-10-20" in texto and "Raco > Avisos 08/09" in texto


def test_sin_originales_lo_dice_y_no_finge_un_enunciado(tmp_path: Path) -> None:
    texto = (preparar(tmp_path, []).carpeta / "statement.md").read_text("utf-8")
    assert "sin original descargado" in texto


# --- RUN.md y ESTADO.md ----------------------------------------------------


def test_run_md_es_una_plantilla_con_huecos(tmp_path: Path, enunciado_pdf: Path) -> None:
    texto = (preparar(tmp_path, [enunciado_pdf]).carpeta / "RUN.md").read_text("utf-8")
    for seccion in ("Cómo ejecutar", "Dependencias", "Comandos"):
        assert seccion in texto
    assert texto.count(MARCA_PENDIENTE) >= 3


def test_estado_md_dice_preparada_con_fecha_y_que_falta(tmp_path: Path, enunciado_pdf: Path) -> None:
    texto = (preparar(tmp_path, [enunciado_pdf]).carpeta / "ESTADO.md").read_text("utf-8")
    assert "preparada" in texto and "2026-09-08" in texto
    assert "Qué falta" in texto and "RUN.md" in texto


# --- repetir ---------------------------------------------------------------


def test_repetir_no_pisa_un_run_md_ya_escrito(tmp_path: Path, enunciado_pdf: Path) -> None:
    run = preparar(tmp_path, [enunciado_pdf]).carpeta / "RUN.md"
    run.write_text("make -j16\n", encoding="utf-8")
    preparar(tmp_path, [enunciado_pdf])
    assert run.read_text(encoding="utf-8") == "make -j16\n"


def test_repetir_regenera_statement_identico(tmp_path: Path, enunciado_pdf: Path) -> None:
    statement = preparar(tmp_path, [enunciado_pdf]).carpeta / "statement.md"
    antes = statement.read_bytes()
    preparar(tmp_path, [enunciado_pdf])
    assert statement.read_bytes() == antes


# --- lo que se devuelve ----------------------------------------------------


def test_devuelve_artefactos_con_ruta_y_sha256(tmp_path: Path, enunciado_pdf: Path) -> None:
    hecho = preparar(tmp_path, [enunciado_pdf])
    rutas = {Path(a.ruta).name for a in hecho.artefactos}
    assert {"statement.md", "RUN.md", "ESTADO.md", "SHA256SUMS"} <= rutas
    assert all(len(a.sha256) == 64 for a in hecho.artefactos)


def test_el_resumen_nombra_practica_carpeta_y_originales(tmp_path: Path, enunciado_pdf: Path) -> None:
    hecho = preparar(tmp_path, [enunciado_pdf])
    assert "Práctica 1: OpenMP" in hecho.resumen
    assert "practica-1-openmp" in hecho.resumen
    assert "1 original" in hecho.resumen
