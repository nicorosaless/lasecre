"""Lo que la instancia del autor tenía por defecto y una instalación nueva no tiene.

`config/legado-autor.json` vive solo en la instancia privada (no sale al repo público,
`config/lasecre/publico.txt`): rutas y hosts de su caja que el código usaba antes de que
existieran `instancia.toml` y las variables de entorno. En cualquier otro ordenador no está y
`valor()` da el defecto, así que nada depende de la máquina del autor.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

FICHERO = Path(__file__).resolve().parent.parent / "config" / "legado-autor.json"


def valor(clave: str, defecto=None, *, fichero: Path | None = None):
    """El valor de `clave` en el legado del autor (`SECRETARIA_LEGADO` cambia el fichero)."""
    ruta = fichero or Path(os.environ.get("SECRETARIA_LEGADO") or FICHERO)
    try:
        datos = json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return defecto
    return datos.get(clave, defecto) if isinstance(datos, dict) else defecto
