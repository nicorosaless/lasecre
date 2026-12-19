"""Puente JSON entre la memoria y `secre-web` (pantalla Memoria).

La web no toca los Markdown: lee y olvida por aquí, para que cada cambio
pase por `MemoriaRepo` (bloqueo, versión y commit en git).

    python -m lasecre.memoria_web listar
    python -m lasecre.memoria_web olvidar TEMA CLAVE VERSION

Las dos imprimen un JSON en stdout. `olvidar` exige la versión que se leyó: si
la nota cambió mientras tanto, devuelve un conflicto en vez de borrar.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

from lasecre.memoria import MemoriaError, MemoriaRepo

RAIZ = Path(os.environ.get("SECRE_MEMORIA", Path.home() / ".local/state/secretaria-upc/memoria"))
_LINEA = re.compile(r"^- (?P<texto>.*?) \[id: (?P<clave>[a-z][a-z0-9_-]*); source: (?P<fuente>[^;\]]*)"
                    r"; added: (?P<alta>\d{4}-\d{2}-\d{2})(?:; expires: (?P<caduca>\d{4}-\d{2}-\d{2}))?\]$")


def entradas(texto: str) -> list[dict]:
    """Las líneas de una nota. Las que no llevan `[id: …]` salen con clave None
    (texto libre: se ven, pero no se olvidan desde la web)."""
    salida = []
    for linea in texto.splitlines():
        if not linea.startswith("- "):
            continue
        m = _LINEA.match(linea)
        if m:
            salida.append(m.groupdict())
        else:
            salida.append({"texto": linea[2:], "clave": None, "fuente": None, "alta": None, "caduca": None})
    return salida


def listar(repo: MemoriaRepo) -> dict:
    temas = []
    for tema in repo.temas():
        nota = repo.leer(tema)
        temas.append({"tema": tema, "version": nota["version"], "entradas": entradas(nota["texto"])})
    return {"ok": True, "temas": temas}


def olvidar(repo: MemoriaRepo, tema: str, clave: str, version: str) -> dict:
    try:
        return repo.olvidar(tema, clave, version)
    except MemoriaError as error:
        return {"ok": False, "estado": "error", "motivo": str(error)}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = p.add_subparsers(dest="orden", required=True)
    sub.add_parser("listar")
    o = sub.add_parser("olvidar")
    o.add_argument("tema")
    o.add_argument("clave")
    o.add_argument("version")
    a = p.parse_args(argv)
    repo = MemoriaRepo(RAIZ)
    resultado = listar(repo) if a.orden == "listar" else olvidar(repo, a.tema, a.clave, a.version)
    print(json.dumps(resultado, ensure_ascii=False))
    return 0 if resultado.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
