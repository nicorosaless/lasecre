"""`lasecre.util.fs`: la escritura atómica y el cerrojo que comparten los almacenes."""

from __future__ import annotations

import json
import multiprocessing
import os
import stat
import threading
from pathlib import Path

import pytest

from lasecre.util.fs import cerrojo, escribir_atomico


def _modo(ruta: Path) -> int:
    return stat.S_IMODE(ruta.stat().st_mode)


def test_escribe_texto_y_bytes_en_0600_sin_dejar_temporales(tmp_path):
    ruta = tmp_path / "sub" / "estado.json"
    escribir_atomico(ruta, "ñandú\n")
    assert ruta.read_text(encoding="utf-8") == "ñandú\n"
    assert _modo(ruta) == 0o600
    escribir_atomico(ruta, b"\x00\x01", fsync=True)
    assert ruta.read_bytes() == b"\x00\x01"
    assert [p.name for p in ruta.parent.iterdir()] == ["estado.json"]


def test_el_modo_es_el_de_creacion_y_none_respeta_la_umask(tmp_path):
    previa = os.umask(0o022)
    try:
        escribir_atomico(tmp_path / "publico", "x", modo=0o644)
        escribir_atomico(tmp_path / "por_defecto", "x", modo=None)
    finally:
        os.umask(previa)
    assert _modo(tmp_path / "publico") == 0o644
    assert _modo(tmp_path / "por_defecto") == 0o644


def test_si_falla_deja_el_original_y_borra_el_temporal(tmp_path, monkeypatch):
    ruta = tmp_path / "estado.json"
    ruta.write_text("viejo")

    def falla(*_):
        raise OSError("disco lleno")

    monkeypatch.setattr(os, "replace", falla)
    with pytest.raises(OSError, match="disco lleno"):
        escribir_atomico(ruta, "nuevo")
    assert ruta.read_text() == "viejo"
    assert [p.name for p in tmp_path.iterdir()] == ["estado.json"]


def _sumar(ruta: str, veces: int) -> None:
    for _ in range(veces):
        with cerrojo(Path(ruta + ".lock")):
            try:
                n = json.loads(Path(ruta).read_text())
            except FileNotFoundError:
                n = 0
            escribir_atomico(Path(ruta), json.dumps(n + 1))


def test_escrituras_concurrentes_bajo_el_cerrojo_no_pierden_ninguna(tmp_path):
    """Cuatro procesos con dos hilos cada uno leen, suman y reescriben: ni una
    suma perdida ni un fichero a medias."""
    ruta = str(tmp_path / "contador.json")
    contexto = multiprocessing.get_context("fork")

    def proceso() -> None:
        hilos = [threading.Thread(target=_sumar, args=(ruta, 25)) for _ in range(2)]
        for h in hilos:
            h.start()
        for h in hilos:
            h.join()

    procesos = [contexto.Process(target=proceso) for _ in range(4)]
    for p in procesos:
        p.start()
    for p in procesos:
        p.join(60)
        assert p.exitcode == 0
    assert json.loads(Path(ruta).read_text()) == 4 * 2 * 25
    assert sorted(p.name for p in tmp_path.iterdir()) == ["contador.json", "contador.json.lock"]


def test_el_cerrojo_crea_el_directorio_y_el_fichero_en_0600(tmp_path):
    ruta = tmp_path / "a" / "b.lock"
    with cerrojo(ruta) as descriptor:
        assert isinstance(descriptor, int)
    assert _modo(ruta) == 0o600


def test_sin_bloquear_salta_si_otro_lo_tiene_y_compartidos_conviven(tmp_path):
    ruta = tmp_path / "x.lock"
    with cerrojo(ruta):
        with pytest.raises(BlockingIOError):
            with cerrojo(ruta, bloqueante=False):
                pass
    with cerrojo(ruta, compartido=True), cerrojo(ruta, compartido=True, bloqueante=False):
        with pytest.raises(BlockingIOError):
            with cerrojo(ruta, bloqueante=False):
                pass
    with cerrojo(ruta, bloqueante=False):
        pass
