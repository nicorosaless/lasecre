from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from lasecre_upc.raco.inventario import (
    Asignatura,
    Documento,
    EstadoEntrega,
    FechaConFuente,
    FuenteAusente,
    Inventario,
    InventarioCorrupto,
    Laboratorio,
    Nota,
    Practica,
    cargar,
    fusionar,
    guardar,
    ruta_inventario,
    slug,
)

PAR = Asignatura(codigo="270AA010", nombre="Paral·lelisme", cuatrimestre="2026Q1")


def fecha(dia: int, fuente: str = "raco/avisos#12", confirmada: bool = False) -> FechaConFuente:
    return FechaConFuente(fecha=date(2026, 10, dia), fuente=fuente, confirmada=confirmada)


def practica(titulo: str, **kw) -> Practica:
    return Practica(asignatura="PAR", titulo=titulo, **kw)


def inventario(**kw) -> Inventario:
    return Inventario(asignatura=PAR, **kw)


# --- toda fecha lleva fuente ----------------------------------------------


def test_fecha_sin_fuente_no_se_construye() -> None:
    with pytest.raises(FuenteAusente):
        FechaConFuente(fecha=date(2026, 10, 1), fuente="", confirmada=True)


def test_fecha_con_fuente_en_blanco_tampoco() -> None:
    with pytest.raises(FuenteAusente):
        FechaConFuente(fecha=date(2026, 10, 1), fuente="   ", confirmada=False)


def test_nota_sin_fuente_no_se_construye() -> None:
    with pytest.raises(FuenteAusente):
        Nota(asignatura="PAR", concepto="Parcial", valor="7.5", fuente="")


def test_las_piezas_son_inmutables() -> None:
    p = practica("Práctica 1")
    with pytest.raises(Exception):
        p.titulo = "otra"  # type: ignore[misc]


# --- claves estables -------------------------------------------------------


def test_slug_normaliza_acentos_y_separadores() -> None:
    assert slug("Práctica 1: Càlcul paral·lel") == "practica-1-calcul-paral-lel"
    assert slug("  LAB  2  ") == "lab-2"


def test_clave_de_entregable_es_asignatura_y_slug() -> None:
    assert practica("Práctica 1").clave == ("PAR", "practica-1")
    assert practica("PRACTICA  1").clave == ("PAR", "practica-1")


def test_clave_de_documento_es_la_url() -> None:
    d = Documento(asignatura="PAR", titulo="Enunciado", url="https://raco/enun.pdf")
    assert d.clave == ("PAR", "https://raco/enun.pdf")


def test_clave_de_nota_es_el_concepto() -> None:
    assert Nota(asignatura="PAR", concepto="Parcial", valor="7.5", fuente="raco/notas").clave == (
        "PAR",
        "parcial",
    )


# --- fusión: idempotencia --------------------------------------------------


def test_fusionar_consigo_mismo_no_cambia_nada() -> None:
    inv = inventario(
        practicas=(practica("P1", fecha_entrega=fecha(1, confirmada=True)),),
        notas=(Nota(asignatura="PAR", concepto="Parcial", valor="7.5", fuente="raco/notas"),),
    )
    assert fusionar(inv, inv) == inv


def test_fusionar_dos_veces_da_lo_mismo_que_una() -> None:
    viejo = inventario(practicas=(practica("P1", fecha_entrega=fecha(1)),))
    nuevo = inventario(practicas=(practica("P1", fecha_entrega=fecha(2, confirmada=True)),))
    una = fusionar(viejo, nuevo)
    assert fusionar(una, nuevo) == una


def test_fusionar_anade_lo_que_no_estaba() -> None:
    viejo = inventario(practicas=(practica("P1"),))
    nuevo = inventario(practicas=(practica("P2"),))
    fundido = fusionar(viejo, nuevo)
    assert [p.titulo for p in fundido.practicas] == ["P1", "P2"]


def test_fusionar_conserva_lo_que_el_nuevo_no_menciona() -> None:
    viejo = inventario(
        laboratorios=(Laboratorio(asignatura="PAR", titulo="Lab 1"),),
        documentos=(Documento(asignatura="PAR", titulo="Guía", url="https://raco/g.pdf"),),
    )
    fundido = fusionar(viejo, inventario())
    assert len(fundido.laboratorios) == 1
    assert len(fundido.documentos) == 1


# --- fusión: fechas --------------------------------------------------------


def test_una_fecha_confirmada_no_baja_a_sin_confirmar() -> None:
    viejo = inventario(practicas=(practica("P1", fecha_entrega=fecha(1, "raco/aviso", True)),))
    nuevo = inventario(practicas=(practica("P1", fecha_entrega=fecha(1, "correo", False)),))
    p = fusionar(viejo, nuevo).practicas[0]
    assert p.fecha_entrega == fecha(1, "raco/aviso", True)
    assert p.conflicto is False


def test_una_fecha_sin_confirmar_sube_cuando_llega_confirmada() -> None:
    viejo = inventario(practicas=(practica("P1", fecha_entrega=fecha(1, "correo", False)),))
    nuevo = inventario(practicas=(practica("P1", fecha_entrega=fecha(1, "raco/aviso", True)),))
    p = fusionar(viejo, nuevo).practicas[0]
    assert p.fecha_entrega.confirmada is True
    assert p.fecha_entrega.fuente == "raco/aviso"


def test_dos_fechas_distintas_se_guardan_las_dos_y_marcan_conflicto() -> None:
    viejo = inventario(practicas=(practica("P1", fecha_entrega=fecha(1, "correo")),))
    nuevo = inventario(practicas=(practica("P1", fecha_entrega=fecha(9, "raco/avisos")),))
    p = fusionar(viejo, nuevo).practicas[0]
    assert p.conflicto is True
    assert p.fecha_entrega == fecha(1, "correo")
    assert p.fechas_alternativas == (fecha(9, "raco/avisos"),)


def test_en_conflicto_manda_la_confirmada_y_la_otra_queda_de_alternativa() -> None:
    viejo = inventario(practicas=(practica("P1", fecha_entrega=fecha(1, "correo", False)),))
    nuevo = inventario(practicas=(practica("P1", fecha_entrega=fecha(9, "raco/aviso", True)),))
    p = fusionar(viejo, nuevo).practicas[0]
    assert p.fecha_entrega == fecha(9, "raco/aviso", True)
    assert p.fechas_alternativas == (fecha(1, "correo", False),)
    assert p.conflicto is True


def test_una_fecha_nueva_donde_no_habia_ninguna_entra_sin_conflicto() -> None:
    viejo = inventario(practicas=(practica("P1"),))
    nuevo = inventario(practicas=(practica("P1", fecha_entrega=fecha(3)),))
    p = fusionar(viejo, nuevo).practicas[0]
    assert p.fecha_entrega == fecha(3)
    assert p.conflicto is False


def test_el_nuevo_sin_fecha_no_borra_la_que_habia() -> None:
    viejo = inventario(practicas=(practica("P1", fecha_entrega=fecha(3, "raco", True)),))
    nuevo = inventario(practicas=(practica("P1"),))
    assert fusionar(viejo, nuevo).practicas[0].fecha_entrega == fecha(3, "raco", True)


def test_una_alternativa_repetida_no_se_duplica() -> None:
    viejo = inventario(practicas=(practica("P1", fecha_entrega=fecha(1, "correo")),))
    nuevo = inventario(practicas=(practica("P1", fecha_entrega=fecha(9, "raco")),))
    una = fusionar(viejo, nuevo)
    dos = fusionar(una, nuevo)
    assert dos.practicas[0].fechas_alternativas == (fecha(9, "raco"),)


# --- fusión: resto de campos ----------------------------------------------


def test_el_estado_lo_manda_el_nuevo() -> None:
    viejo = inventario(practicas=(practica("P1", estado=EstadoEntrega.PENDIENTE),))
    nuevo = inventario(practicas=(practica("P1", estado=EstadoEntrega.ENTREGADA),))
    assert fusionar(viejo, nuevo).practicas[0].estado is EstadoEntrega.ENTREGADA


def test_una_url_nueva_no_se_pierde_ni_se_borra_con_none() -> None:
    viejo = inventario(practicas=(practica("P1", enunciado_url="https://raco/p1.pdf"),))
    nuevo = inventario(practicas=(practica("P1"),))
    assert fusionar(viejo, nuevo).practicas[0].enunciado_url == "https://raco/p1.pdf"


def test_un_documento_gana_ruta_local_y_hash_al_fusionar() -> None:
    viejo = inventario(documentos=(Documento("PAR", "Enunciado", "https://raco/p1.pdf"),))
    nuevo = inventario(
        documentos=(
            Documento("PAR", "Enunciado", "https://raco/p1.pdf", ruta_local="PAR/x.pdf", sha256="ab"),
        )
    )
    d = fusionar(viejo, nuevo).documentos[0]
    assert d.ruta_local == "PAR/x.pdf" and d.sha256 == "ab"


def test_una_nota_nueva_sustituye_a_la_vieja_con_su_fuente() -> None:
    viejo = inventario(notas=(Nota("PAR", "Parcial", "5.0", "raco/notas 1 oct"),))
    nuevo = inventario(notas=(Nota("PAR", "Parcial", "7.5", "raco/notas 9 oct"),))
    n = fusionar(viejo, nuevo).notas[0]
    assert (n.valor, n.fuente) == ("7.5", "raco/notas 9 oct")


# --- persistencia ----------------------------------------------------------


def test_ruta_del_inventario_cuelga_del_context_de_la_asignatura(tmp_path: Path) -> None:
    assert ruta_inventario(tmp_path / "upc", "PAR") == tmp_path / "upc" / "PAR" / "context" / "inventario.json"


def test_ida_y_vuelta_por_json(tmp_path: Path) -> None:
    inv = inventario(
        practicas=(
            practica(
                "Práctica 1",
                enunciado_url="https://raco/p1.pdf",
                fecha_entrega=fecha(1, "raco/avisos", True),
                estado=EstadoEntrega.EN_CURSO,
                fechas_alternativas=(fecha(9, "correo"),),
                conflicto=True,
            ),
        ),
        laboratorios=(Laboratorio("PAR", "Lab 1", fecha_entrega=fecha(5, "raco")),),
        notas=(Nota("PAR", "Parcial", "7.5", "raco/notas"),),
        documentos=(Documento("PAR", "Enunciado", "https://raco/p1.pdf", "PAR/p1.pdf", "abc"),),
    )
    destino = tmp_path / "inv.json"
    guardar(inv, destino)
    assert cargar(destino) == inv


def test_guardar_es_determinista_byte_a_byte(tmp_path: Path) -> None:
    inv = inventario(practicas=(practica("P1", fecha_entrega=fecha(1)),))
    a, b = tmp_path / "a.json", tmp_path / "b.json"
    guardar(inv, a)
    guardar(inv, b)
    assert a.read_bytes() == b.read_bytes()


def test_cargar_un_json_sin_fuente_en_la_fecha_es_corrupto(tmp_path: Path) -> None:
    destino = tmp_path / "inv.json"
    destino.write_text(
        '{"asignatura": {"codigo": "1", "nombre": "x", "cuatrimestre": "2026Q1"},'
        ' "practicas": [{"asignatura": "PAR", "titulo": "P1", "enunciado_url": null,'
        ' "fecha_entrega": {"fecha": "2026-10-01", "fuente": "", "confirmada": true},'
        ' "estado": "pendiente", "fechas_alternativas": [], "conflicto": false}],'
        ' "laboratorios": [], "notas": [], "documentos": []}',
        encoding="utf-8",
    )
    with pytest.raises(InventarioCorrupto):
        cargar(destino)


def test_cargar_lo_que_no_es_un_inventario_es_corrupto(tmp_path: Path) -> None:
    destino = tmp_path / "inv.json"
    destino.write_text("[]", encoding="utf-8")
    with pytest.raises(InventarioCorrupto):
        cargar(destino)


def test_cargar_un_fichero_que_no_existe_da_inventario_vacio_de_esa_asignatura(tmp_path: Path) -> None:
    vacio = cargar(tmp_path / "no-esta.json", asignatura=PAR)
    assert vacio == inventario()
