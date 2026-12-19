"""¿Es de lectura una llamada a función de un servicio web (estilo Moodle)?

La usan el contrato de packs (`ClienteRedRestringido.llamar`), su validador y
los conectores que llaman funciones por nombre. Solo biblioteca estándar.
"""

from __future__ import annotations

import re

_LECTURA = re.compile(r"^[a-z]+(_[a-z0-9]+)*_get(_[a-z0-9]+)*$")
_PROHIBIDO = re.compile(r"(^|_)(save|submit|update|delete|create|send|set|add|remove|start|process|view)(_|$)")


def es_funcion_de_lectura(funcion: str) -> bool:
    """`*_get_*` y sin ningún verbo que escriba o deje rastro (`view` marca como visto)."""
    return bool(_LECTURA.match(funcion)) and not _PROHIBIDO.search(funcion)
