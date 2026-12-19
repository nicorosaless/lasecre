"""Migraciones del estado entre versiones (`docs/lasecre/plan-instalar.md` §2.2, paso 5).

`ESQUEMA` es la versión del formato del estado que entiende este código.
Subirlo es la única forma de cambiar el formato de algo que ya está en disco,
y obliga a añadir en `MIGRACIONES[n]` la función que pasa de `n-1` a `n`.
El actualizador, al ver un esquema mayor, copia el estado antes de migrar
y lo restaura si la versión nueva no pasa la prueba de salud.

`secre migrar` aplica lo pendiente y apunta el esquema en `<raiz>/esquema`.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

from lasecre.util.fs import escribir_atomico

ESQUEMA = 0
MIGRACIONES: dict[int, Callable[[Path], None]] = {}
FICHERO = "esquema"


def leido(raiz: Path) -> int:
    try:
        return int((Path(raiz) / FICHERO).read_text(encoding="utf-8").strip() or 0)
    except (OSError, ValueError):
        return 0


def migrar(raiz: Path, hasta: int = ESQUEMA, migraciones: dict | None = None) -> dict:
    migraciones = MIGRACIONES if migraciones is None else migraciones
    raiz = Path(raiz)
    desde = leido(raiz)
    if desde > hasta:
        return {"ok": False, "detalle": f"El estado está en el esquema {desde} y este código solo entiende "
                                        f"hasta el {hasta}: vuelve a una versión más nueva"}
    hechas = []
    for n in range(desde + 1, hasta + 1):
        if n not in migraciones:
            return {"ok": False, "detalle": f"Falta la migración al esquema {n}"}
        migraciones[n](raiz)
        escribir_atomico(raiz / FICHERO, f"{n}\n", modo=0o600)
        hechas.append(n)
    return {"ok": True, "esquema": hasta, "migraciones": hechas,
            "detalle": f"Esquema {hasta}" + (f" (migrado desde {desde})" if hechas else "")}


def main(raiz: Path) -> int:
    salida = migrar(raiz)
    print(json.dumps(salida, ensure_ascii=False))
    return 0 if salida["ok"] else 1
