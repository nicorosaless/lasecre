"""Tarjetas y su libro (plan-secre-una, fase 2).

En esta fase el libro solo recuerda clave → mensaje para decidir entre
mandar, callar o editar. La similitud, la ventana de 24 h y el reemitir son
de la fase 3.
"""

from __future__ import annotations

import sqlite3
import stat
from datetime import datetime, timedelta, timezone

import pytest

from lasecre import tarjetas
from lasecre.tarjetas import Boton, Libro, Tarjeta

T0 = datetime(2026, 11, 21, 10, 0, tzinfo=timezone.utc)


@pytest.fixture
def libro(tmp_path):
    return Libro(tmp_path)


# --- la decisión, función pura --------------------------------------------------------


def test_clave_nueva_es_mensaje_nuevo():
    assert tarjetas.comparar(None, "telegram:1", "<b>hola</b>") == tarjetas.NUEVO


def test_misma_clave_mismo_texto_no_se_reenvia(libro):
    libro.anotar("c", "sistema", "telegram:1", "501", "hola", T0)
    assert tarjetas.comparar(libro.buscar("c"), "telegram:1", "hola") == tarjetas.IGUAL


def test_misma_clave_texto_distinto_se_edita(libro):
    libro.anotar("c", "sistema", "telegram:1", "501", "hola", T0)
    assert tarjetas.comparar(libro.buscar("c"), "telegram:1", "adiós") == tarjetas.EDITAR


def test_misma_clave_en_otro_chat_es_nuevo(libro):
    libro.anotar("c", "sistema", "telegram:1", "501", "hola", T0)
    assert tarjetas.comparar(libro.buscar("c"), "telegram:2", "hola") == tarjetas.NUEVO


def test_una_fila_sin_mensaje_es_nuevo(libro):
    libro.anotar("c", "sistema", "telegram:1", None, "hola", T0)
    assert tarjetas.comparar(libro.buscar("c"), "telegram:1", "hola") == tarjetas.NUEVO


# --- el libro --------------------------------------------------------------------------


def test_el_libro_vive_en_la_raiz_de_estado_en_wal_y_privado(tmp_path, libro):
    libro.anotar("c", "correo", "telegram:1", "501", "hola", T0)
    ruta = tmp_path / tarjetas.FICHERO_LIBRO
    assert ruta.name == "tarjetas.sqlite3" and ruta.exists()
    assert stat.S_IMODE(ruta.stat().st_mode) == 0o600
    with sqlite3.connect(ruta) as conexion:
        assert conexion.execute("PRAGMA journal_mode").fetchone()[0] == "wal"


def test_anotar_guarda_mensaje_clase_texto_y_fechas(libro):
    libro.anotar("c", "correo", "telegram:1", "501", "hola", T0)
    libro.anotar("c", "correo", "telegram:1", "501", "hola otra vez", T0 + timedelta(minutes=5))
    fila = libro.buscar("c")
    assert (fila.clave, fila.clase, fila.destino, fila.message_id) == ("c", "correo", "telegram:1", "501")
    assert fila.texto == "hola otra vez"
    assert fila.creada == T0 and fila.actualizada == T0 + timedelta(minutes=5)
    assert fila.veces == 2


def test_una_clave_que_no_existe_es_none(libro):
    assert libro.buscar("nada") is None


def test_ni_el_texto_ni_la_huella_guardan_un_codigo(tmp_path, libro):
    """Un código de seis cifras con su sha256 al lado se saca probando el
    millón de opciones: ni el texto ni la huella pueden dejarlo en disco."""
    import hashlib

    texto = "Tu código de verificación es 482913"
    libro.anotar("c", "correo", "telegram:1", "501", texto, T0)
    fila = libro.buscar("c")
    assert "482913" not in fila.texto
    assert fila.huella != hashlib.sha256(texto.encode()).hexdigest()
    crudo = b"".join(f.read_bytes() for f in tmp_path.iterdir() if f.name.startswith("tarjetas"))
    assert b"482913" not in crudo
    assert hashlib.sha256(texto.encode()).hexdigest().encode() not in crudo
    # Sin huella fiable, un texto con código nunca es «igual»: se edita (si
    # es idéntico, Telegram no cambia nada).
    assert tarjetas.comparar(fila, "telegram:1", texto) == tarjetas.EDITAR


def test_los_botones_cuentan_para_decidir(libro):
    teclado = {"inline_keyboard": [[{"text": "Abrir", "url": "https://e.test"}]]}
    libro.anotar("c", "hilo", "telegram:1", "501", "hola", T0, teclado=teclado)
    fila = libro.buscar("c")
    assert tarjetas.comparar(fila, "telegram:1", "hola", teclado) == tarjetas.IGUAL
    assert tarjetas.comparar(fila, "telegram:1", "hola", None) == tarjetas.EDITAR


def test_el_fichero_nace_privado_aunque_la_umask_sea_abierta(tmp_path):
    import os

    vieja = os.umask(0o022)
    try:
        Libro(tmp_path).buscar("x")
    finally:
        os.umask(vieja)
    assert stat.S_IMODE((tmp_path / tarjetas.FICHERO_LIBRO).stat().st_mode) == 0o600


def test_dos_libros_sobre_el_mismo_fichero_se_ven(tmp_path):
    Libro(tmp_path).anotar("c", "hilo", "telegram:1", "9", "x", T0)
    assert Libro(tmp_path).buscar("c").message_id == "9"


# --- la tarjeta ------------------------------------------------------------------------


def test_una_tarjeta_de_clase_desconocida_no_vale():
    with pytest.raises(ValueError):
        Tarjeta(clase="chisme", clave="x", cabecera="y")


def test_una_tarjeta_sin_clave_no_vale():
    with pytest.raises(ValueError):
        Tarjeta(clase="correo", clave="", cabecera="y")


def test_botones_sueltos_o_en_filas():
    sueltos = tarjetas.Tarjeta("necesito", "k", "x", botones=[Boton("a", "https://e.test/a")])
    assert sueltos.botones == (Boton("a", "https://e.test/a"),)
    assert tarjetas.boton_de("Abrir=https://e.test/b") == Boton("Abrir", "https://e.test/b")
    with pytest.raises(ValueError):
        tarjetas.boton_de("sin igual")


def test_el_libro_guarda_el_contexto_y_encuentra_la_tarjeta_por_su_mensaje(tmp_path):
    libro = Libro(tmp_path)
    contexto = {"clase": "hilo", "threadId": "mcp:1", "peticion": {"requestId": "r1"}}
    libro.poner("hilo:mcp:1", "necesito", "telegram:42", "701", "✋ x", T0, contexto=contexto)
    libro.poner("hilo:mcp:2", "hilo", "telegram:43", "701", "🧵 y", T0)
    assert libro.buscar("hilo:mcp:1").contexto == contexto
    assert libro.por_mensaje("701", chat="42").clave == "hilo:mcp:1"
    assert libro.por_mensaje("701", chat="43").clave == "hilo:mcp:2"
    assert libro.por_mensaje("702", chat="42") is None
    assert libro.buscar("hilo:mcp:2").contexto == {}


def test_marcar_deja_el_texto_nuevo_sin_tocar_el_mensaje(tmp_path):
    libro = Libro(tmp_path)
    libro.poner("hilo:mcp:1", "necesito", "telegram:42", "701", "✋ x", T0,
                contexto={"threadId": "mcp:1"}, estado="pregunta")
    libro.marcar("hilo:mcp:1", "✋ x\n✅ Respondido", "resuelto", T0 + timedelta(minutes=1))
    fila = libro.buscar("hilo:mcp:1")
    assert (fila.texto, fila.estado, fila.message_id) == ("✋ x\n✅ Respondido", "resuelto", "701")
    assert fila.contexto == {"threadId": "mcp:1"}
