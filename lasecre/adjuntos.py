"""Qué texto lleva una foto que la persona manda sin escribir nada.

Hermes rellena el texto vacío de una imagen con «What do you see in this
image?» (`agent/image_routing.py`). El modelo lo lee como una petición de la persona
y describe la foto, aunque la persona la mandara porque la secre se la había pedido
para hacer una imagen. Este texto deja claro que la persona no ha escrito nada y
remite a lo que hubiera pendiente en la conversación.

Si la persona escribe algo, su texto manda y no se toca: «¿qué ves aquí?» se sigue
contestando describiendo la foto.
"""

from __future__ import annotations

from collections.abc import Iterable

TEXTO_FOTO_SIN_PIE = (
    "[La persona ha mandado esta foto sin escribir nada. Si en la conversación hay "
    "una petición pendiente que la necesitaba, como una imagen de esta persona "
    "o una edición, hazla ahora con esta foto. Si no hay nada pendiente, "
    "pregúntale qué quiere hacer con ella.]"
)


def texto_de_foto_sin_pie(texto: str, tipo: str, tipos_medio: Iterable[str]) -> str | None:
    """El texto que debe llevar el mensaje, o `None` si se deja como está."""
    if texto.strip():
        return None
    es_imagen = tipo == "photo" or any(m.startswith("image/") for m in tipos_medio)
    return TEXTO_FOTO_SIN_PIE if es_imagen else None
