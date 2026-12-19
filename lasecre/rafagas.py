"""La respuesta de la secre en 1 a 4 burbujas de Telegram (estilo Instinct).

Medido en Instinct (`docs/referencias/2026-12-03-instinct-hallazgos.md`):
escribe la respuesta entera y la suelta en trozos, una idea por mensaje (la
respuesta, el matiz, la pregunta), con 1-3 s entre ellos, y las listas van
juntas «para que no se descuajeringuen».

`partir(texto)` hace eso con la respuesta ya escrita:

- Si el modelo puso la marca `MARCA`, se parte ahí.
- Si no, por párrafos (líneas en blanco), y se vuelven a juntar:
  - una lista o un bloque de código con la frase que los presenta (acaba en
    «:») y las listas seguidas entre sí;
  - un bloque de código nunca se parte por dentro;
  - una alerta corta («⚠️ …», «Ojo: …») con lo que matiza.
- Lo corto (≤ `CORTO` caracteres) sale en una burbuja.
- Como mucho `MAX_BURBUJAS`: las primeras ideas y la última van solas y lo
  del medio, junto.
- Lo que lleva voz o ficheros (`MEDIA:`, `[[audio_as_voice]]`) no se toca.

Solo lo usa el envío de Telegram del plugin. La sesión de Hermes, los evals,
la voz y la app de iOS siguen viendo el mensaje entero. Sin dependencias.
"""

from __future__ import annotations

import re

MARCA = "[[burbuja]]"
MAX_BURBUJAS = 4
# Por debajo de esto no se parte: dos frases cortas en dos burbujas son ruido.
CORTO = 80
# Una alerta de hasta este largo va pegada a lo que matiza.
ALERTA_CORTA = 80

# La marca vale en una línea sola o en medio de una (el modelo no siempre salta).
_MARCA = re.compile(r"[ \t]*\[\[\s*burbuja\s*\]\][ \t]*", re.I)
_INTOCABLE = re.compile(r"MEDIA:|\[\[\s*(audio_as_voice|as_document)\s*\]\]", re.I)
_VALLA = re.compile(r"^[ \t]*(```|~~~)")
_ITEM = re.compile(r"^\s*([•·\-*–]|\d{1,2}[.)])\s+")
_ALERTA = re.compile(r"^\s*(⚠️?|❗|‼️|ojo\b|aviso\b|cuidado\b)", re.I)


def limpiar(texto: str) -> str:
    """El texto sin la marca: lo que se manda si no hay ráfaga."""
    if not isinstance(texto, str) or not _MARCA.search(texto):
        return texto
    return "\n\n".join(_trozos_por_marca(texto))


def partir(texto: str, activo: bool = True) -> list[str]:
    """Las burbujas de una respuesta (1 a `MAX_BURBUJAS`), en orden. Nunca
    devuelve una lista vacía ni pierde texto; lo que no sabe partir lo deja
    entero."""
    if not isinstance(texto, str) or not texto.strip() or _INTOCABLE.search(texto):
        return [texto]
    if _MARCA.search(texto):
        trozos = _trozos_por_marca(texto)
        if not trozos:
            return [texto]
        return [limpiar(texto)] if not activo else _tope(trozos)
    if not activo or len(texto.strip()) <= CORTO:
        return [texto]
    bloques = _juntar(_bloques(texto.strip()))
    if len(bloques) <= 1:
        return [texto]
    return _tope(bloques)


def _trozos_por_marca(texto: str) -> list[str]:
    return [t.strip() for t in _MARCA.split(texto) if t.strip()]


def _tope(trozos: list[str]) -> list[str]:
    if len(trozos) <= MAX_BURBUJAS:
        return trozos
    solos = MAX_BURBUJAS - 2
    return [*trozos[:solos], "\n\n".join(trozos[solos:-1]), trozos[-1]]


def _bloques(texto: str) -> list[str]:
    """Párrafos separados por líneas en blanco; un bloque de código (``` o
    ~~~) va entero aunque tenga líneas en blanco dentro."""
    bloques: list[str] = []
    actual: list[str] = []
    valla = ""
    for linea in texto.splitlines():
        abre = _VALLA.match(linea)
        if valla:
            actual.append(linea)
            if abre and abre.group(1) == valla:
                valla = ""
                bloques.append("\n".join(actual))
                actual = []
            continue
        if abre:
            if actual:
                bloques.append("\n".join(actual))
            actual = [linea]
            valla = abre.group(1)
            continue
        if linea.strip():
            actual.append(linea)
        elif actual:
            bloques.append("\n".join(actual))
            actual = []
    if actual:
        bloques.append("\n".join(actual))
    return [b.strip("\n") for b in bloques if b.strip()]


def _es_lista(bloque: str) -> bool:
    lineas = [ll for ll in bloque.splitlines() if ll.strip()]
    return bool(lineas) and all(_ITEM.match(ll) for ll in lineas)


def _es_codigo(bloque: str) -> bool:
    return bool(_VALLA.match(bloque))


def _es_alerta(bloque: str) -> bool:
    return len(bloque) <= ALERTA_CORTA and "\n" not in bloque and bool(_ALERTA.match(bloque))


def _presenta(bloque: str) -> bool:
    """¿Acaba el bloque presentando lo que viene («…con fecha:»)?"""
    return bloque.rstrip().endswith(":")


def _juntar(bloques: list[str]) -> list[str]:
    """Las ideas: cada bloque, o pegado al anterior si va con él."""
    ideas: list[str] = []
    for bloque in bloques:
        if ideas:
            previo = ideas[-1]
            ultimo = previo.split("\n\n")[-1]
            pegar = (
                ((_es_lista(bloque) or _es_codigo(bloque))
                 and (_presenta(ultimo) or _es_lista(ultimo)))
                or _es_alerta(bloque)
            )
            if pegar:
                ideas[-1] = f"{previo}\n\n{bloque}"
                continue
        ideas.append(bloque)
    return ideas


__all__ = ["ALERTA_CORTA", "CORTO", "MARCA", "MAX_BURBUJAS", "limpiar", "partir"]
