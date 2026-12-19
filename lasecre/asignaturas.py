"""La asignatura de un plazo tal y como la enseña la app.

Unas fuentes mandan la sigla (`PROP`, `CAP-GIA`); otras, el nombre del curso, a menudo en
MAYÚSCULAS. Aquí se separa la sigla (solo si viene: no se adivina) del nombre, que pasa a
caja normal («Processament del llenguatge»). Sin dependencias.
"""
from __future__ import annotations

import re

_SIGLA = re.compile(r"^[A-ZÀ-Ý0-9][A-ZÀ-Ý0-9·.\-]{0,11}$")
_ENTRE_PARENTESIS = re.compile(r"^(?P<nombre>.+?)\s*\((?P<sigla>[^()]{1,12})\)\s*$")
_ROMANO = re.compile(r"^(?=[IVX])X{0,3}(?:IX|IV|V?I{0,3})$")


def caja_normal(texto: str) -> str:
    """Solo la primera letra en mayúscula; los números romanos se quedan como están."""
    palabras = (texto or "").strip().split()
    fuera = []
    for i, palabra in enumerate(palabras):
        if _ROMANO.match(palabra):
            fuera.append(palabra)
            continue
        baja = palabra.lower()
        fuera.append(baja[:1].upper() + baja[1:] if i == 0 else baja)
    return " ".join(fuera)


def _es_sigla(texto: str) -> bool:
    return " " not in texto and bool(_SIGLA.match(texto))


def partir(texto: str) -> tuple[str, str]:
    """`(sigla, nombre)`. Sigla vacía si no la trae; nombre vacío si solo trae la sigla."""
    texto = (texto or "").strip()
    if not texto:
        return "", ""
    if _es_sigla(texto):
        return texto, ""
    hallado = _ENTRE_PARENTESIS.match(texto)
    if hallado and _es_sigla(hallado["sigla"].strip()):
        return hallado["sigla"].strip(), caja_normal(hallado["nombre"])
    return "", caja_normal(texto)


__all__ = ["caja_normal", "partir"]
