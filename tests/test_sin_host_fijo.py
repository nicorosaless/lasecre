"""Ningún host de una caja concreta en el código del núcleo (plan-nucleo §4).

La URL de una instancia sale de `instancia.url_publica` (`[secre].url` de
`instancia.toml`); el código no lleva ninguna escrita."""

from __future__ import annotations

import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
# Cualquier tailnet de verdad (tail + 6 hex), no los de ejemplo (tail1234), y el host del autor.
HOST = re.compile(r"tail[0-9a-f]{6}(?![0-9a-z])|ubuntu-devbox", re.I)


def test_ni_el_nucleo_ni_el_plugin_llevan_el_host_de_una_caja():
    fuera = [f"{p.relative_to(RAIZ)}:{n}" for p in sorted([*(RAIZ / "lasecre").rglob("*.py"),
                                                          *(RAIZ / "plugin").rglob("*.py")])
             for n, linea in enumerate(p.read_text(encoding="utf-8").splitlines(), 1) if HOST.search(linea)]
    assert fuera == []
