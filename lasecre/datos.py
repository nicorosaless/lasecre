"""Qué puede pedirle la secre a la persona por chat y cómo se reconoce en su respuesta.

`pedir_dato` sustituye a `esperar_2fa`, que solo aceptaba seis cifras: el
código de Telegram tiene cinco, los SMS de bancos y de Google van de cuatro a
ocho, algunos llevan letras («G-123456») y para entrar en Telegram Web hace
falta antes el número de teléfono. Cuatro formatos cubren eso:

- `codigo`: de 4 a 8 cifras; la persona puede mandarlas con espacios o guiones.
- `alfanumerico`: de 4 a 16 letras, cifras o guiones, con al menos una cifra
  (sin la cifra, «vale» o «gracias» serían un código).
- `telefono`: de 9 a 15 cifras, o de 6 a 15 con prefijo `+`; se normaliza a
  `+34…` (sin prefijo, un código de seis cifras no se tomaría por teléfono).
- `texto`: una línea corta, no secreta y de larga duración (un nombre de
  usuario, una dirección). Nunca una contraseña: esas van por `pw`.

La tolerancia es del canal: Telegram junta mensajes seguidos y la persona escribe
«el código es 54321». Lo que sale de aquí ya está normalizado, y el buzón y
quien lo teclea lo vuelven a validar con `validar`, que es estricto. Y se
falla cerrado: si el mensaje lleva una tirada de cifras que no se entiende
(dos candidatos, un número de más), es `ambiguo` y no llega al modelo.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum


class Formato(str, Enum):
    CODIGO = "codigo"
    ALFANUMERICO = "alfanumerico"
    TELEFONO = "telefono"
    TEXTO = "texto"

    @classmethod
    def desde(cls, crudo: str | None) -> "Formato":
        """El formato por su nombre; sin nombre, `codigo` (las filas de antes)."""
        if not crudo:
            return cls.CODIGO
        try:
            return cls(str(crudo).strip().lower())
        except ValueError:
            raise ValueError(
                f"tipo de dato desconocido {crudo!r}: codigo, alfanumerico, telefono o texto."
                " Las contraseñas no se piden por chat: van por pw."
            ) from None


DESCRIPCION = {
    Formato.CODIGO: "el código (solo las cifras)",
    Formato.ALFANUMERICO: "el código tal cual",
    Formato.TELEFONO: "el número de teléfono",
    Formato.TEXTO: "el dato, en una línea",
}

_CODIGO = re.compile(r"\A[0-9]{4,8}\Z")
_CODIGO_SUELTO = re.compile(r"(?<![0-9A-Za-z])[0-9](?:[ -]?[0-9]){3,7}(?![0-9A-Za-z])")
# Una tirada de cifras con separadores (espacios, puntos, guiones): «612 345 678».
_TIRADA = re.compile(r"[0-9](?:[ .-]?[0-9])*")
_TELEFONO_SUELTO = re.compile(r"\+?[0-9][0-9\s().-]{4,22}[0-9]")
_ALFANUMERICO = re.compile(r"\A(?=[A-Za-z0-9-]*[0-9])[A-Za-z0-9](?:[A-Za-z0-9-]{2,14})[A-Za-z0-9]\Z")
_TELEFONO = re.compile(r"\A(?:\+[0-9]{6,15}|[0-9]{9,15})\Z")
_SEPARADORES_TELEFONO = re.compile(r"[\s().-]")
_MAX_TEXTO = 200


@dataclass(frozen=True, slots=True, repr=False)
class Extraccion:
    """Lo que se sacó de un mensaje. `ambiguo`: parecía un dato pero no uno solo."""

    valor: str | None = None
    ambiguo: bool = False

    def __repr__(self) -> str:
        estado = "ambiguo" if self.ambiguo else ("con valor" if self.valor else "vacío")
        return f"Extraccion(<{estado}>)"

    __str__ = __repr__


_NADA = Extraccion()


def validar(formato: Formato, valor: str) -> bool:
    """¿`valor`, ya normalizado, es de este formato? Estricto: sin espacios."""
    if not isinstance(valor, str):
        return False
    if formato is Formato.CODIGO:
        return bool(_CODIGO.match(valor))
    if formato is Formato.ALFANUMERICO:
        return bool(_ALFANUMERICO.match(valor))
    if formato is Formato.TELEFONO:
        return bool(_TELEFONO.match(valor))
    return _texto_valido(valor)


def extraer(formato: Formato, texto: str) -> Extraccion:
    """El dato del mensaje de la persona, normalizado, o por qué no lo hay."""
    limpio = (texto or "").strip()
    if not limpio:
        return _NADA
    if formato is Formato.CODIGO:
        return _extraer_codigo(limpio)
    if formato is Formato.ALFANUMERICO:
        return _extraer_alfanumerico(limpio)
    if formato is Formato.TELEFONO:
        return _extraer_telefono(limpio)
    return Extraccion(limpio) if _texto_valido(limpio) else _NADA


def parece_codigo(texto: str) -> bool:
    """¿Podría llevar un dato de los que se piden? Para fallar cerrado.

    Una tirada de 4 a 15 cifras (con espacios, puntos o guiones en medio) o una
    ficha de letras y cifras de 4 o más. «son las 12:30» no lo es.
    """
    texto = texto or ""
    for tirada in _TIRADA.finditer(texto):
        if 4 <= sum(c.isdigit() for c in tirada.group(0)) <= 15:
            return True
    for ficha in texto.split():
        ficha = ficha.strip(".,;:!?¿¡\"'()")
        if (len(ficha) >= 4 and any(c.isdigit() for c in ficha) and any(c.isalpha() for c in ficha)
                and re.fullmatch(r"[A-Za-z0-9-]+", ficha)):
            return True
    return False


_PALABRA_DE_CODIGO = re.compile(
    r"(?i)\b(?:c[oó]digo|code|verificaci[oó]n|verification|otp|pin|2fa|contrase[nñ]a)\b")
_VALOR_DE_CODIGO = re.compile(
    r"(?<![\w-])(?:\d(?:[ .-]?\d){3,9}|(?=[A-Za-z0-9]*\d)(?=[A-Za-z0-9]*[A-Za-z])[A-Za-z0-9]{4,10})(?![\w-])")


def lleva_codigo_de_verificacion(texto: str) -> bool:
    """¿Es un aviso que entrega un código («el código de X es 482913»)?

    Más estrecho que `parece_codigo`: hace falta la palabra (código, PIN,
    verificación…) y, en los 80 caracteres siguientes, un valor de 4 a 10
    cifras o una ficha de letras y cifras. Así el buenos días, con horas y
    fechas, no cuenta. Para que esos avisos no se guarden en la sesión
    (2026-11-24).
    """
    texto = texto or ""
    for palabra in _PALABRA_DE_CODIGO.finditer(texto):
        if _VALOR_DE_CODIGO.search(texto[palabra.end():palabra.end() + 80]):
            return True
    return False


def _extraer_codigo(texto: str) -> Extraccion:
    entero = re.sub(r"[ -]", "", texto)
    if _CODIGO.match(entero):
        return Extraccion(entero)
    candidatos = {re.sub(r"[ -]", "", m.group(0)) for m in _CODIGO_SUELTO.finditer(texto)}
    candidatos = {c for c in candidatos if _CODIGO.match(c)}
    return _uno(candidatos, texto)


def _extraer_alfanumerico(texto: str) -> Extraccion:
    compacto = re.sub(r"\s", "", texto)
    if len(texto.split()) <= 3 and _ALFANUMERICO.match(compacto):
        return Extraccion(compacto)
    fichas = {f.strip(".,;:!?¿¡\"'()") for f in texto.split()}
    return _uno({f for f in fichas if _ALFANUMERICO.match(f)}, texto)


def _extraer_telefono(texto: str) -> Extraccion:
    candidatos = {_SEPARADORES_TELEFONO.sub("", m.group(0)) for m in _TELEFONO_SUELTO.finditer(texto)}
    return _uno({c for c in candidatos if _TELEFONO.match(c)}, texto)


def _uno(candidatos: set[str], texto: str) -> Extraccion:
    """Un candidato es el dato; varios, o cifras sin candidato, son ambiguos."""
    if len(candidatos) == 1:
        return Extraccion(candidatos.pop())
    if candidatos or parece_codigo(texto):
        return Extraccion(None, ambiguo=True)
    return _NADA


def _texto_valido(valor: str) -> bool:
    return (
        0 < len(valor) <= _MAX_TEXTO
        and "\n" not in valor
        and "\r" not in valor
        and not valor.startswith("/")
        and valor == valor.strip()
    )


TAPADO = "<oculto>"
_FICHA_CON_CIFRA = re.compile(r"(?<![A-Za-z0-9-])(?=[A-Za-z0-9-]*[0-9])(?=[A-Za-z0-9-]*[A-Za-z])"
                              r"[A-Za-z0-9][A-Za-z0-9-]{3,}(?![A-Za-z0-9-])")


def tapar(texto: str) -> str:
    """Tapa lo que podría ser un dato pedido: tiradas de 4 a 15 cifras (con
    separadores, y el `+` delante) y fichas de letras con cifras de 4 o más.

    Para lo que ve el modelo justo después de entregar un dato; «paso 2 de 3»
    se queda como está.
    """
    def cifras(m: re.Match) -> str:
        n = sum(c.isdigit() for c in m.group(0))
        return TAPADO if 4 <= n <= 15 else m.group(0)

    texto = re.sub(r"\+?[0-9](?:[ .-]?[0-9])*", cifras, texto or "")
    return _FICHA_CON_CIFRA.sub(TAPADO, texto)


_TIRADA_ALFANUMERICA = re.compile(r"[A-Za-z0-9](?:[ .-]?[A-Za-z0-9])*")


def tapar_valores(texto: str, valores) -> str:
    """Tapa solo los datos que se acaban de entregar, con o sin separadores.

    Benchmark difícil, 2026-11-19: tras teclear el código, `tapar` borraba
    todas las cifras de la página siguiente («4 de diciembre de <oculto>») y
    la secre no podía leer el plazo. Si se sabe qué valor se entregó, basta
    con taparlo a él: el resto de la pantalla no lo lleva.
    """
    buscados = {re.sub(r"[ .-]", "", v).lower() for v in valores if v}
    if not buscados:
        return texto or ""

    def quizas(m: re.Match) -> str:
        trozo = m.group(0)
        plano = re.sub(r"[ .-]", "", trozo).lower()
        if plano in buscados:
            return TAPADO
        # Una tirada más larga que contiene el dato («Código482913»): solo el dato.
        for b in buscados:
            if b in plano:
                return re.sub(r"(?i)" + r"[ .-]?".join(map(re.escape, b)), TAPADO, trozo)
        return trozo

    return _TIRADA_ALFANUMERICA.sub(quizas, texto or "")
