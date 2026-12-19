"""Fechas enteras en los textos: «11 dic» → «11 de diciembre».

La persona quiere las fechas enteras (2026-12-08) y es mecánico: no cambia lo
que dice. Lo usan el digest y los avisos de los módulos.
"""

from __future__ import annotations

import re

_MESES = {"ene": "enero", "feb": "febrero", "mar": "marzo", "abr": "abril", "may": "mayo",
          "jun": "junio", "jul": "julio", "ago": "agosto", "sep": "septiembre",
          "sept": "septiembre", "oct": "octubre", "nov": "noviembre", "dic": "diciembre"}
_MES_CORTO = re.compile(r"\b(\d{1,2})\s+(ene|feb|mar|abr|may|jun|jul|ago|sept?|oct|nov|dic)\b",
                        re.IGNORECASE)


def meses_enteros(texto: str) -> str:
    return _MES_CORTO.sub(lambda m: f"{m.group(1)} de {_MESES[m.group(2).lower()]}", texto)
