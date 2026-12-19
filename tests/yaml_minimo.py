"""Lector de YAML mínimo para los tests, sin PyYAML.

`AGENTS.md` dice que `pytest` es la única dependencia de desarrollo, y los
tests de las plantillas (`config/profile-config.yaml`,
`config/secre-core/perfil-local-bonsai.yaml`) necesitan leerlas como datos.
Este lector cubre el subconjunto que usan esas plantillas y nada más:

- mapas y listas por sangría (`clave: valor`, `- elemento`, `- clave: valor`);
- listas en flujo `[a, "b", c]`, también partidas en varias líneas y con
  comentarios entre medias, y mapas en flujo vacíos `{}`;
- bloques literales y plegados (`|`, `|-`, `>`, `>-`);
- escalares con la resolución de PyYAML (YAML 1.1): `on`/`off`/`yes`/`no`
  son booleanos, `~` y vacío son `None`, enteros y decimales con punto.

Lo que no entiende lo rechaza con `ErrorYaml` en vez de adivinar: anclas,
etiquetas, claves complejas, mapas en flujo con contenido, documentos
múltiples. Si una plantilla empieza a usar algo de eso, el test falla alto.
`tests/test_secre_core.py` comprueba, cuando PyYAML está instalado, que este
lector y `yaml.safe_load` dan lo mismo para cada plantilla.
"""

from __future__ import annotations

import re

__all__ = ["ErrorYaml", "safe_load"]


class ErrorYaml(ValueError):
    """YAML fuera del subconjunto que entiende este lector."""


_NULOS = {"", "~", "null", "Null", "NULL"}
_VERDADEROS = {"yes", "Yes", "YES", "true", "True", "TRUE", "on", "On", "ON", "y", "Y"}
_FALSOS = {"no", "No", "NO", "false", "False", "FALSE", "off", "Off", "OFF", "n", "N"}
_ENTERO = re.compile(r"\A[-+]?(?:0|[1-9][0-9_]*)\Z")
_DECIMAL = re.compile(r"\A[-+]?(?:[0-9][0-9_]*)?\.[0-9_]+(?:[eE][-+][0-9]+)?\Z")
# PyYAML no resuelve `y`/`n` sueltos como booleanos en 6.x; se dejan como texto.
_VERDADEROS -= {"y", "Y"}
_FALSOS -= {"n", "N"}


def safe_load(texto: str):
    """Como `yaml.safe_load` para el subconjunto descrito arriba."""
    return _Lector(texto).documento()


def _sin_comentario(linea: str) -> str:
    """Quita un comentario `#` que va tras un espacio y fuera de comillas."""
    comilla = ""
    for i, c in enumerate(linea):
        if comilla:
            if c == comilla:
                comilla = ""
            continue
        if c in "'\"" and (i == 0 or linea[i - 1] in " \t[,{:-"):
            comilla = c
        elif c == "#" and (i == 0 or linea[i - 1] in " \t"):
            return linea[:i].rstrip()
    return linea.rstrip()


def _sangria(linea: str) -> int:
    if "\t" in linea[: len(linea) - len(linea.lstrip())]:
        raise ErrorYaml("tabulador en la sangría")
    return len(linea) - len(linea.lstrip(" "))


def _separar_clave(texto: str) -> tuple[str, str] | None:
    """`clave: resto` → (clave, resto); None si la línea no es de mapa."""
    comilla = ""
    for i, c in enumerate(texto):
        if comilla:
            if c == comilla:
                comilla = ""
            continue
        if c in "'\"" and i == 0:
            comilla = c
        elif c in "[{" and i == 0:
            return None
        elif c == ":" and (i + 1 == len(texto) or texto[i + 1] == " "):
            clave = texto[:i].strip()
            if clave[:1] in "'\"":
                clave = _escalar(clave)
            elif clave[:1] in "&*!?|>%@`":
                raise ErrorYaml(f"clave no admitida: {clave!r}")
            return clave, texto[i + 1:].strip()
    return None


def _escalar(texto: str):
    texto = texto.strip()
    if texto[:1] == '"':
        if not texto.endswith('"') or len(texto) < 2:
            raise ErrorYaml(f"comillas sin cerrar: {texto!r}")
        cuerpo = texto[1:-1]
        return (cuerpo.replace("\\\\", "\0").replace('\\"', '"').replace("\\n", "\n")
                .replace("\\t", "\t").replace("\0", "\\"))
    if texto[:1] == "'":
        if not texto.endswith("'") or len(texto) < 2:
            raise ErrorYaml(f"comillas sin cerrar: {texto!r}")
        return texto[1:-1].replace("''", "'")
    if texto[:1] in "&*!|>%@`":
        raise ErrorYaml(f"escalar no admitido: {texto!r}")
    if texto in _NULOS:
        return None
    if texto in _VERDADEROS:
        return True
    if texto in _FALSOS:
        return False
    if _ENTERO.match(texto):
        return int(texto.replace("_", ""))
    if _DECIMAL.match(texto):
        return float(texto.replace("_", ""))
    return texto


def _flujo(texto: str):
    """`[a, b, [c]]` o `{}`."""
    texto = texto.strip()
    if texto == "{}":
        return {}
    if not (texto.startswith("[") and texto.endswith("]")):
        raise ErrorYaml(f"flujo no admitido: {texto[:40]!r}")
    dentro = texto[1:-1]
    elementos, actual, profundidad, comilla = [], "", 0, ""
    for c in dentro:
        if comilla:
            actual += c
            if c == comilla:
                comilla = ""
            continue
        if c in "'\"" and not actual.strip():
            comilla = c
        elif c == "[":
            profundidad += 1
        elif c == "]":
            profundidad -= 1
        elif c in "{}":
            raise ErrorYaml("mapas en flujo no admitidos")
        if c == "," and profundidad == 0:
            elementos.append(actual)
            actual = ""
        else:
            actual += c
    if actual.strip():
        elementos.append(actual)
    return [_flujo(e) if e.strip().startswith("[") else _escalar(e) for e in elementos]


class _Lector:
    def __init__(self, texto: str) -> None:
        if "\n---" in "\n" + texto.lstrip("﻿"):
            raise ErrorYaml("documentos múltiples no admitidos")
        self.lineas = texto.splitlines()
        self.i = 0

    # --- líneas ---------------------------------------------------------------

    def _mirar(self) -> tuple[int, str] | None:
        """La siguiente línea con contenido (sangría, texto sin comentario)."""
        while self.i < len(self.lineas):
            cruda = self.lineas[self.i]
            limpia = _sin_comentario(cruda)
            if limpia.strip():
                return _sangria(cruda), limpia.strip()
            self.i += 1
        return None

    def _reemplazar(self, sangria: int, texto: str) -> None:
        self.lineas[self.i] = " " * sangria + texto

    # --- nodos ----------------------------------------------------------------

    def documento(self):
        siguiente = self._mirar()
        if siguiente is None:
            return None
        valor = self._nodo(siguiente[0])
        if self._mirar() is not None:
            raise ErrorYaml(f"línea {self.i + 1}: sangría inesperada")
        return valor

    def _nodo(self, sangria: int):
        _s, texto = self._mirar()
        if texto == "-" or texto.startswith("- "):
            return self._lista(sangria)
        if _separar_clave(texto) is None:
            # Un escalar suelto (o flujo) como valor de bloque.
            self.i += 1
            return self._valor_en_linea(texto, sangria - 1)
        return self._mapa(sangria)

    def _mapa(self, sangria: int) -> dict:
        resultado: dict = {}
        while (siguiente := self._mirar()) is not None:
            s, texto = siguiente
            if s < sangria:
                break
            if s > sangria:
                raise ErrorYaml(f"línea {self.i + 1}: sangría inesperada")
            if texto == "-" or texto.startswith("- "):
                break
            partes = _separar_clave(texto)
            if partes is None:
                raise ErrorYaml(f"línea {self.i + 1}: se esperaba «clave: valor»")
            clave, resto = partes
            if clave in resultado:
                raise ErrorYaml(f"clave repetida: {clave!r}")
            self.i += 1
            resultado[clave] = self._valor(resto, sangria, en_mapa=True)
        return resultado

    def _lista(self, sangria: int) -> list:
        resultado: list = []
        while (siguiente := self._mirar()) is not None:
            s, texto = siguiente
            if s != sangria or not (texto == "-" or texto.startswith("- ")):
                if s > sangria:
                    raise ErrorYaml(f"línea {self.i + 1}: sangría inesperada")
                break
            resto = texto[1:].lstrip(" ")
            if not resto:
                self.i += 1
                resultado.append(self._valor("", sangria, en_mapa=False))
                continue
            dentro = sangria + (len(texto) - len(resto))
            if (resto == "-" or resto.startswith("- ")
                    or (_separar_clave(resto) is not None and resto[:1] not in "[{|>")):
                # `- clave: valor` (o `- - x`): el resto es un nodo a la sangría del texto.
                self._reemplazar(dentro, resto)
                resultado.append(self._nodo(dentro))
            else:
                self.i += 1
                resultado.append(self._valor_en_linea(resto, sangria))
        return resultado

    def _valor(self, resto: str, sangria: int, en_mapa: bool):
        if resto:
            return self._valor_en_linea(resto, sangria)
        siguiente = self._mirar()
        if siguiente is None:
            return None
        s, texto = siguiente
        es_lista = texto == "-" or texto.startswith("- ")
        if s > sangria or (en_mapa and s == sangria and es_lista):
            return self._nodo(s)
        return None

    def _valor_en_linea(self, resto: str, sangria: int):
        if resto[:1] in "|>":
            return self._bloque(resto, sangria)
        if resto[:1] in "[{":
            return self._flujo_multilinea(resto)
        return _escalar(resto)

    def _flujo_multilinea(self, inicio: str):
        texto = inicio
        while _desequilibrado(texto):
            if self.i >= len(self.lineas):
                raise ErrorYaml("lista en flujo sin cerrar")
            texto += " " + _sin_comentario(self.lineas[self.i]).strip()
            self.i += 1
        return _flujo(texto)

    def _bloque(self, cabecera: str, sangria: int) -> str:
        m = re.fullmatch(r"([|>])([-+]?)", cabecera.strip())
        if not m:
            raise ErrorYaml(f"cabecera de bloque no admitida: {cabecera!r}")
        estilo, mordida = m.groups()
        crudas: list[str] = []
        while self.i < len(self.lineas):
            cruda = self.lineas[self.i]
            if cruda.strip() and _sangria(cruda) <= sangria:
                break
            crudas.append(cruda)
            self.i += 1
        while crudas and not crudas[-1].strip():
            crudas.pop()
            # Las líneas vacías del final cuentan para `+`, que no se usa aquí.
        if not crudas:
            return ""
        base = min(_sangria(l) for l in crudas if l.strip())
        lineas = [l[base:] if l.strip() else "" for l in crudas]
        if estilo == "|":
            cuerpo = "\n".join(lineas)
        else:
            cuerpo = _plegar(lineas)
        if mordida == "+":
            raise ErrorYaml("bloques con «+» no admitidos")
        return cuerpo if mordida == "-" else cuerpo + "\n"


def _desequilibrado(texto: str) -> bool:
    profundidad, comilla = 0, ""
    for c in texto:
        if comilla:
            if c == comilla:
                comilla = ""
        elif c in "'\"":
            comilla = c
        elif c in "[{":
            profundidad += 1
        elif c in "]}":
            profundidad -= 1
    return profundidad > 0


def _plegar(lineas: list[str]) -> str:
    """Plegado de `>`: las líneas seguidas se unen con un espacio y cada línea
    vacía es un salto. Las líneas más sangradas no se pliegan."""
    salida = ""
    anterior_normal = False
    for linea in lineas:
        if not linea:
            salida += "\n"
            anterior_normal = False
            continue
        sangrada = linea.startswith((" ", "\t"))
        if salida and anterior_normal and not sangrada:
            salida += " "
        elif salida and not salida.endswith("\n"):
            salida += "\n"
        salida += linea
        anterior_normal = not sangrada
    return salida
