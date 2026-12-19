"""Dominio puro de la secre (`lasecre`).

Nada de este paquete importa Hermes ni toca la red: solo tipos, políticas y
ficheros bajo una raíz inyectada.
"""

import sys as _sys
from pathlib import Path as _Path

# Los módulos de fuera del núcleo (`modulos/<paquete>/`, plan-nucleo §3) se
# importan por su nombre de paquete: `import lasecre` los deja a mano.
_MODULOS = _Path(__file__).resolve().parent.parent / "modulos"
if _MODULOS.is_dir() and str(_MODULOS) not in _sys.path:
    _sys.path.append(str(_MODULOS))
