from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from lasecre_upc.raco.contexto import (
    YamlNoSoportado,
    escribir_contexto,
    leer_yaml,
    volcar_yaml,
)
from lasecre_upc.raco.inventario import (
    Asignatura,
    Documento,
    EstadoEntrega,
    FechaConFuente,
    Inventario,
    Laboratorio,
    Nota,
    Practica,
)

PAR = Asignatura(codigo="270AA010", nombre="Paral·lelisme", cuatrimestre="2026Q1")


def inventario_completo() -> Inventario:
    return Inventario(
        asignatura=PAR,
        practicas=(
            Practica(
                asignatura="PAR",
                titulo="Práctica 1: OpenMP",
                enunciado_url="https://raco.fib.upc.edu/par/p1.pdf",
                fecha_entrega=FechaConFuente(date(2026, 10, 20), "Raco > Avisos 08/09", True),
                estado=EstadoEntrega.EN_CURSO,
            ),
            Practica(
                asignatura="PAR",
                titulo="Práctica 2: MPI",
                fecha_entrega=FechaConFuente(date(2026, 11, 15), "comentario en clase"),
                fechas_alternativas=(FechaConFuente(date(2026, 11, 20), "Atenea"),),
                conflicto=True,
            ),
        ),
        laboratorios=(Laboratorio(asignatura="PAR", titulo="Lab 1"),),
        notas=(Nota("PAR", "Parcial", "7.5", "Raco > Notas 09/10"),),
        documentos=(
            Documento("PAR", "Guía docente", "https://raco/guia.pdf", "PAR/documentos/guia.pdf", "ab12"),
        ),
    )


# --- el subconjunto de YAML ------------------------------------------------


def test_ida_y_vuelta_de_la_lista_plana() -> None:
    items = [
        {"titulo": 'P1 "OpenMP"', "fecha": date(2026, 10, 20), "fuente": "Raco: avisos", "confirmada": True},
        {"titulo": "Lab 1", "fecha": date(2026, 11, 1), "fuente": "correo\\adjunto", "confirmada": False},
    ]
    assert leer_yaml(volcar_yaml(items)) == items


def test_lista_vacia_va_y_vuelve() -> None:
    assert leer_yaml(volcar_yaml([])) == []


def test_los_comentarios_y_las_lineas_en_blanco_se_ignoran() -> None:
    texto = '# cabecera\n\n- titulo: "P1"\n  fecha: 2026-10-20\n  fuente: "raco"\n  confirmada: true\n'
    assert leer_yaml(texto) == [
        {"titulo": "P1", "fecha": date(2026, 10, 20), "fuente": "raco", "confirmada": True}
    ]


@pytest.mark.parametrize(
    "texto",
    [
        "hola\n",  # escalar suelto
        "- hola\n",  # lista de escalares
        '- titulo: "P1"\n  extra:\n    anidado: "x"\n',  # anidamiento
        '---\n- titulo: "P1"\n',  # multidocumento
        '- titulo: "P1"\n\ttab: "x"\n',  # tabulador
        "- titulo: P1\n",  # cadena sin comillas
        '- titulo: "P1"\n  titulo: "P2"\n',  # clave repetida
        '- titulo: &ancla "P1"\n',  # ancla
        '  titulo: "P1"\n',  # continuación sin item
        '- titulo: "P1"\n  fecha: 20-10-2026\n',  # fecha fuera de ISO
        '- titulo: "sin cerrar\n',  # comilla sin cerrar
    ],
)
def test_lo_que_esta_fuera_del_subconjunto_se_rechaza(texto: str) -> None:
    with pytest.raises(YamlNoSoportado):
        leer_yaml(texto)


def test_volcar_rechaza_un_valor_de_tipo_no_soportado() -> None:
    with pytest.raises(YamlNoSoportado):
        volcar_yaml([{"titulo": "P1", "fecha": 3.5}])


# --- los cinco ficheros ----------------------------------------------------


def test_escribe_los_cinco_ficheros(tmp_path: Path) -> None:
    escritos = escribir_contexto(inventario_completo(), tmp_path / "upc", "PAR")
    contexto = tmp_path / "upc" / "PAR" / "context"
    assert sorted(p.name for p in escritos) == [
        "course.md",
        "deadlines.yaml",
        "grading.md",
        "notes.md",
        "projects.md",
    ]
    assert all(p.parent == contexto and p.exists() for p in escritos)


def test_course_md_lleva_asignatura_y_documentos(tmp_path: Path) -> None:
    escribir_contexto(inventario_completo(), tmp_path / "upc", "PAR")
    texto = (tmp_path / "upc" / "PAR" / "context" / "course.md").read_text(encoding="utf-8")
    assert "270AA010" in texto and "Paral·lelisme" in texto and "2026Q1" in texto
    assert "Guía docente" in texto and "PAR/documentos/guia.pdf" in texto and "ab12" in texto


def test_grading_md_lleva_columna_de_fuente(tmp_path: Path) -> None:
    escribir_contexto(inventario_completo(), tmp_path / "upc", "PAR")
    texto = (tmp_path / "upc" / "PAR" / "context" / "grading.md").read_text(encoding="utf-8")
    cabecera = next(l for l in texto.splitlines() if l.startswith("| Concepto"))
    assert "Fuente" in cabecera
    assert "Raco > Notas 09/10" in texto


def test_deadlines_yaml_es_la_lista_plana_del_contrato(tmp_path: Path) -> None:
    escribir_contexto(inventario_completo(), tmp_path / "upc", "PAR")
    plazos = leer_yaml((tmp_path / "upc" / "PAR" / "context" / "deadlines.yaml").read_text("utf-8"))
    assert [sorted(p) for p in plazos] == [["confirmada", "fecha", "fuente", "titulo"]] * 2
    assert plazos[0] == {
        "titulo": "Práctica 1: OpenMP",
        "fecha": date(2026, 10, 20),
        "fuente": "Raco > Avisos 08/09",
        "confirmada": True,
    }
    assert plazos[1]["confirmada"] is False


def test_un_entregable_sin_fecha_no_aparece_en_deadlines(tmp_path: Path) -> None:
    escribir_contexto(inventario_completo(), tmp_path / "upc", "PAR")
    plazos = leer_yaml((tmp_path / "upc" / "PAR" / "context" / "deadlines.yaml").read_text("utf-8"))
    assert "Lab 1" not in [p["titulo"] for p in plazos]


def test_projects_md_lleva_estado_y_avisa_del_conflicto(tmp_path: Path) -> None:
    escribir_contexto(inventario_completo(), tmp_path / "upc", "PAR")
    texto = (tmp_path / "upc" / "PAR" / "context" / "projects.md").read_text(encoding="utf-8")
    assert "en_curso" in texto and "Lab 1" in texto
    assert "conflicto" in texto.lower() and "2026-11-20" in texto


def test_un_inventario_vacio_no_miente_con_tablas_vacias(tmp_path: Path) -> None:
    escribir_contexto(Inventario(asignatura=PAR), tmp_path / "upc", "PAR")
    contexto = tmp_path / "upc" / "PAR" / "context"
    assert "Sin notas" in (contexto / "grading.md").read_text(encoding="utf-8")
    assert leer_yaml((contexto / "deadlines.yaml").read_text(encoding="utf-8")) == []


# --- regeneración ----------------------------------------------------------


def test_regenerar_con_la_misma_entrada_da_los_mismos_bytes(tmp_path: Path) -> None:
    inv = inventario_completo()
    escribir_contexto(inv, tmp_path / "upc", "PAR")
    contexto = tmp_path / "upc" / "PAR" / "context"
    antes = {p.name: p.read_bytes() for p in contexto.iterdir()}
    escribir_contexto(inv, tmp_path / "upc", "PAR")
    assert {p.name: p.read_bytes() for p in contexto.iterdir()} == antes


def test_notes_md_nace_vacio_y_no_se_pisa_nunca(tmp_path: Path) -> None:
    escribir_contexto(inventario_completo(), tmp_path / "upc", "PAR")
    notas = tmp_path / "upc" / "PAR" / "context" / "notes.md"
    assert notas.read_text(encoding="utf-8") == ""
    notas.write_text("lo que escribió la persona a mano\n", encoding="utf-8")
    escribir_contexto(inventario_completo(), tmp_path / "upc", "PAR")
    assert notas.read_text(encoding="utf-8") == "lo que escribió la persona a mano\n"


def test_regenerar_refleja_una_fecha_que_cambia(tmp_path: Path) -> None:
    inv = inventario_completo()
    escribir_contexto(inv, tmp_path / "upc", "PAR")
    movida = Practica(
        asignatura="PAR",
        titulo="Práctica 1: OpenMP",
        fecha_entrega=FechaConFuente(date(2026, 10, 27), "Raco > Avisos 12/09", True),
    )
    escribir_contexto(
        Inventario(asignatura=PAR, practicas=(movida, inv.practicas[1])), tmp_path / "upc", "PAR"
    )
    plazos = leer_yaml((tmp_path / "upc" / "PAR" / "context" / "deadlines.yaml").read_text("utf-8"))
    assert plazos[0]["fecha"] == date(2026, 10, 27)
