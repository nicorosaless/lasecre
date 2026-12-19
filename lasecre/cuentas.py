"""Los alias de las cuentas de Gmail y Calendar conectadas en Composio.

Una instancia con una sola cuenta no necesita alias: las herramientas usan la
única conectada (`cuenta` None). Con varias, cada una tiene su alias y la
primera es la de por defecto: `SECRETARIA_CUENTAS=personal,trabajo`. Sin la
variable, `google`.
"""

from __future__ import annotations

import os

VAR = "SECRETARIA_CUENTAS"


def alias() -> tuple[str, ...]:
    """Los alias, la primera la de por defecto."""
    valor = os.environ.get(VAR, "")
    lista = tuple(a.strip() for a in valor.split(",") if a.strip())
    return lista or ("google",)


def por_defecto() -> str:
    return alias()[0]


def etiqueta(a: str) -> str:
    """Cómo se ve un alias: corto en mayúsculas, si no con mayúscula inicial."""
    a = (a or "").strip()
    return a.upper() if 0 < len(a) <= 3 else a[:1].upper() + a[1:]


def validas(extra: str = "") -> str:
    """«"google" o "trabajo"» (y lo que se añada, p. ej. «"ambas"»), para los errores."""
    nombres = [f'"{a}"' for a in alias()] + ([f'"{extra}"'] if extra else [])
    return ", ".join(nombres[:-1]) + " o " + nombres[-1] if len(nombres) > 1 else nombres[0]


def texto_de_cuenta() -> str:
    """Lo que dicen las descripciones del MCP: « cuenta: google (defecto) o trabajo.»"""
    primera, *resto = alias()
    return f" cuenta: {primera} (defecto)" + (f" o {', '.join(resto)}" if resto else "") + "."
