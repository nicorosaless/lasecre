"""En el repo público no queda nada de Nico salvo lo que está en `config/lasecre/permitidos.txt`
(plan-nucleo §4). Se mira lo que lista `scripts/lasecre-exportar --listar`."""

from __future__ import annotations

import re
from pathlib import Path

from tests.test_lasecre_reparto import ex

RAIZ = Path(__file__).resolve().parent.parent
PERMITIDOS = RAIZ / "config" / "lasecre" / "permitidos.txt"
# Sin letra delante: «único» o «unicode» no cuentan; «nicorosales» o «Nico» sí.
PATRON = re.compile(r"(?<![a-záéíóúñü])nico|tail[0-9a-f]{6}(?![0-9a-z])|ubuntu-devbox", re.I)
if ex.LISTA_NEGRA.exists():  # en la instancia, también su lista negra (la del exportador)
    PATRON = ex.patron_lista_negra(ex.terminos_lista_negra())


def permitidos() -> list[tuple[str, str]]:
    # Los de la lista negra privada (`permitidos-instancia.txt`) solo existen en la instancia.
    return ex.permitidos(PERMITIDOS)


def coincidencias() -> list[tuple[str, int, str]]:
    salida = []
    # Lo público y lo que el exportador añade en la raíz (`README.md`, `LICENSE`).
    rutas = {ruta: RAIZ / ruta for ruta, publico in ex.clasificar(ex.versionados()).items() if publico}
    # En la instancia salen de `docs/lasecre/publico/`; en el árbol exportado ya están en la raíz.
    rutas.update({extra: ex.EXTRAS / extra if ex.EXTRAS.exists() else RAIZ / extra for extra in ex.AÑADIDOS})
    for ruta, fichero in rutas.items():
        # La lista de permitidos y este test nombran el patrón a propósito.
        if ruta in ex.NOMBRAN_EL_PATRON:
            continue
        try:
            texto = fichero.read_text(encoding="utf-8")
        except (UnicodeDecodeError, FileNotFoundError, IsADirectoryError):
            continue
        for n, linea in enumerate(texto.splitlines(), 1):
            if PATRON.search(linea):
                salida.append((ruta, n, linea))
    return salida


def test_en_lo_publico_solo_queda_lo_permitido():
    lista = permitidos()
    sueltas = [f"{r}:{n}: {l.strip()[:120]}" for r, n, l in coincidencias()
               if not any(r == pr and trozo in l for pr, trozo in lista)]
    assert sueltas == []


def test_cada_permiso_sigue_haciendo_falta():
    halladas = coincidencias()
    sobran = [(pr, trozo) for pr, trozo in permitidos()
              if not any(r == pr and trozo in l for r, _n, l in halladas)]
    assert sobran == []
