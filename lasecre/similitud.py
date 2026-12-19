"""Similitud de textos cortos, solo con la biblioteca estándar.

Plan `docs/plan-secre-una/plan.md`, secciones 2.3 y 5.2. Dos usos:

- **Claves de tarjeta.** Un aviso que no trae clave se compara con los de su
  clase de las últimas 24 horas: texto normalizado (`normalizar`), trigramas
  de caracteres (`trigramas`) y Jaccard. Con `UMBRAL` (0,8) o más, es el
  mismo aviso. La normalización quita lo que cambia entre dos repeticiones
  del mismo asunto: números de ejecución, hashes, fechas y horas.
- **Búsqueda** (biblioteca de casos, fase 10, y `MemoriaRepo.buscar`). `BM25`
  ordena documentos por relevancia para una consulta, con los términos de
  `tokenizar_busqueda`, que sí conserva cifras y códigos (`429`, `P3`, `v2`).

Normalizar quita todas las cifras: el texto normalizado nunca lleva un código
de verificación, así que se puede guardar. `tokenizar_busqueda` no: sus
términos solo viven en memoria mientras dura una búsqueda.
"""

from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter
from typing import Callable, Sequence

UMBRAL = 0.8

# Lo que se quita antes de comparar, en este orden: primero lo que lleva
# separadores propios (fechas, horas), después hashes y números.
_FECHA = re.compile(r"\b\d{4}-\d{1,2}-\d{1,2}(?:t[\d:.]+z?)?\b|\b\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}\b")
_HORA = re.compile(r"\b\d{1,2}:\d{2}(?::\d{2})?(?:\s?[ap]\.?m\.?)?\b")
# Un hash: siete o más caracteres hexadecimales con al menos una cifra.
_HASH = re.compile(r"\b(?=[0-9a-f]*\d)[0-9a-f]{7,}\b")
# Cualquier palabra con cifras: «#4127», «v2», «run-88».
_CON_CIFRAS = re.compile(r"\S*\d\S*")
_NO_PALABRA = re.compile(r"[^a-z\s]+")
_NO_ALFANUMERICO = re.compile(r"[^a-z0-9]+")

# Palabras que no dicen de qué va un texto (castellano y algo de catalán).
VACIAS = frozenset("""
a al algo algun alguna alguno ante antes aqui asi aun cada como con contra cual cuando de del desde
donde dos el ella ello en entre era es esa ese eso esta estaba estan este esto estoy fue ha han hay
hace hacer he hemos hoy la las le les lo los mas me mi mis mismo muy nada ni no nos nuestro o otra
otro para pero poco por porque que quien se sea segun ser si siempre sin sobre solo son su sus tambien
tan tanto te tengo tiene todo todos tu tus un una uno unos unas ya yo creo dice dicen sale salen pasa
ahora vez veces otra luego mucho muchos poder puede puedo quiero va van voy queda quedo esta estar
da dan dar doy dio di
ese esa estos estas eso aquello i amb per els les una uns es del dels pero aixo
""".split())

_SUFIJOS = ('amientos', 'imientos', 'amiento', 'imiento', 'aciones', 'uciones', 'acion', 'ucion',
            'adoras', 'adores', 'adora', 'ador', 'ancias', 'ancia', 'mente', 'ando', 'iendo',
            'aron', 'ieron', 'aban', 'ados', 'idos', 'adas', 'idas', 'ado', 'ido', 'ada', 'ida',
            'an', 'en', 'ar', 'er', 'ir', 'as', 'es', 'os', 'a', 'e', 'o', 's')


def _sin_acentos(texto: str) -> str:
    descompuesto = unicodedata.normalize("NFKD", texto)
    return "".join(c for c in descompuesto if not unicodedata.combining(c))


def normalizar(texto: str | None) -> str:
    """Minúsculas, sin acentos, sin números de ejecución, hashes, fechas ni
    horas, y solo letras separadas por un espacio."""
    if not texto:
        return ""
    bajo = _sin_acentos(texto).lower()
    for patron in (_FECHA, _HORA, _HASH, _CON_CIFRAS):
        bajo = patron.sub(" ", bajo)
    return " ".join(_NO_PALABRA.sub(" ", bajo).split())


def trigramas(texto: str | None) -> set[str]:
    """Los trigramas de caracteres del texto ya normalizado, con un espacio a
    cada lado para que cuenten los bordes."""
    normal = normalizar(texto)
    if not normal:
        return set()
    relleno = f" {normal} "
    return {relleno[i:i + 3] for i in range(len(relleno) - 2)}


def jaccard(a: set, b: set) -> float:
    """|a ∩ b| / |a ∪ b|; dos vacíos no se parecen (0)."""
    if not a and not b:
        return 0.0
    return len(a & b) / len(a | b)


def parecido(a: str | None, b: str | None) -> float:
    """Jaccard de los trigramas de dos textos."""
    return jaccard(trigramas(a), trigramas(b))


def palabras(texto: str | None) -> list[str]:
    """Las palabras del texto normalizado (para BM25)."""
    return normalizar(texto).split()


def tokenizar_busqueda(texto: str | None, vacias: frozenset[str] | tuple = VACIAS) -> list[str]:
    """Los términos de búsqueda de un texto: minúsculas, sin acentos ni signos
    y sin palabras vacías, pero **con** cifras y códigos («429», «P3», «v2»,
    «8317»). Quita lo que no identifica nada: fechas, horas y hashes. Un
    término de una sola letra o cifra no cuenta."""
    if not texto:
        return []
    bajo = _sin_acentos(texto).lower()
    for patron in (_FECHA, _HORA, _HASH):
        bajo = patron.sub(" ", bajo)
    return [t for t in _NO_ALFANUMERICO.split(bajo) if len(t) > 1 and t not in vacias]


def raiz(palabra: str) -> str:
    """Raíz ligera: quita la terminación más larga que deje cuatro letras."""
    palabra = _sin_acentos(palabra).lower()
    for sufijo in _SUFIJOS:
        if palabra.endswith(sufijo) and len(palabra) - len(sufijo) >= 4:
            return palabra[:-len(sufijo)]
    return palabra


class BM25:
    """BM25 de Okapi sobre una lista fija de documentos.

    `puntuar(consulta)` da una puntuación por documento, en su orden;
    `buscar(consulta, n)` los `n` mejores con puntuación positiva, como
    `(índice, puntuación)`. IDF con +1 para que no salga negativa. `analizar`
    parte un texto en términos (por defecto, `palabras`); los términos repetidos
    de la consulta cuentan una vez.
    """

    def __init__(self, documentos: Sequence[str], k1: float = 1.5, b: float = 0.75,
                 analizar: Callable[[str], list[str]] | None = None) -> None:
        self.k1, self.b = k1, b
        self._analizar = analizar or palabras
        self._docs = [Counter(self._analizar(d)) for d in documentos]
        self._largos = [sum(c.values()) for c in self._docs]
        total = len(self._docs)
        self._media = (sum(self._largos) / total) if total else 0.0
        presencia: Counter = Counter()
        for doc in self._docs:
            presencia.update(doc.keys())
        self._total = total
        self._idf = {t: math.log(1 + (total - n + 0.5) / (n + 0.5)) for t, n in presencia.items()}

    def idf(self, termino: str) -> float:
        """El IDF de un término; uno que no sale en ningún documento, el máximo."""
        if termino in self._idf:
            return self._idf[termino]
        return math.log(1 + (self._total + 0.5) / 0.5)

    def techo(self, consulta: str) -> float:
        """Una cota de lo que puede puntuar la consulta: cada término distinto
        aporta como mucho idf · (k1 + 1). Dividir por ella deja la puntuación en
        [0, 1] sin depender de cuántos documentos hay; los términos que no salen
        en ningún documento también cuentan, porque son lo que no encaja."""
        return sum(self.idf(t) * (self.k1 + 1) for t in dict.fromkeys(self._analizar(consulta)))

    def puntuar(self, consulta: str) -> list[float]:
        terminos = list(dict.fromkeys(self._analizar(consulta)))
        resultado = []
        for doc, largo in zip(self._docs, self._largos):
            puntos = 0.0
            for termino in terminos:
                f = doc.get(termino, 0)
                if not f:
                    continue
                norma = 1 - self.b + self.b * (largo / self._media if self._media else 0)
                puntos += self._idf[termino] * f * (self.k1 + 1) / (f + self.k1 * norma)
            resultado.append(puntos)
        return resultado

    def buscar(self, consulta: str, n: int = 5) -> list[tuple[int, float]]:
        puntos = self.puntuar(consulta)
        orden = sorted((i for i, p in enumerate(puntos) if p > 0), key=lambda i: -puntos[i])
        return [(i, puntos[i]) for i in orden[:n]]


__all__ = ["BM25", "UMBRAL", "VACIAS", "jaccard", "normalizar", "palabras", "parecido", "raiz",
           "tokenizar_busqueda", "trigramas"]
