"""Pinta una tarjeta en el HTML de la Bot API de Telegram.

Desde plan-secre-bark solo quedan tres clases: `necesito` (algo que espera a
La persona), `caso` (lo aprendido) e `informe` (el buenos días)
(`tarjetas.CLASES`); los avisos van a Bark (`lasecre.pushes`).

La primera línea es la `cabecera` tal cual, una frase que dice qué pasa y qué
tiene que hacer la persona («Tengo listo el correo a Laura sobre el TFG. Míralo:»),
porque esa línea es lo que enseña la notificación del móvil. Nada de
«Etiqueta · asunto» (revisión de la persona del 2026-12-07: «¿Cómo que te
necesito?»). Solo el informe lleva etiqueta, y va como saludo: «Buenos días,
martes 24». Reglas de forma:

- Como mucho 6 líneas visibles (la cabecera y 5 más). Lo demás (el texto de
  un correo que se aprueba, el detalle de un caso) va en una cita plegable,
  `<blockquote expandable>`.
- Los enlaces son botones de URL. Las URLs del texto, sueltas o en Markdown
  (`[texto](url)`), salen del texto y pasan a botones.
- Negrita solo en la cabecera y en una clave por línea (`**clave**`, la
  primera de la línea). En el detalle, ninguna.
- Las horas, sin segundos (un «18:47:33» del texto queda en «18:47»).

Una tarjeta `literal` (una aprobación) se enseña tal cual, solo escapada: sin
sacar enlaces, sin quitar segundos ni marcas de negrita, porque lo que se lee
es lo que se aprueba.

Si Telegram rechaza el HTML («can't parse entities»), `entregar` lo manda otra
vez como texto plano (`pintar_plano`); vale igual para mandar que para editar.
Sin red aquí.
"""

from __future__ import annotations

import html as _html
import re
import unicodedata
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Callable, TypeVar
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from lasecre.tarjetas import Boton, Tarjeta, filas, url_valida
from lasecre.instancia import zona_local

ZONA = zona_local()
LIMITE = 4096  # caracteres de un mensaje de Telegram, ya sin etiquetas
VISIBLES = 6
MAX_BOTONES = 8

Teclado = dict | None
T = TypeVar("T")


@dataclass(frozen=True)
class Estilo:
    emoji: str
    etiqueta: str


# Sin etiqueta por defecto: la cabecera de `necesito` y de `caso` ya es una
# frase. El informe sí la lleva («Buenos días, martes 24»).
ESTILOS = {
    "necesito": Estilo("", ""),
    "informe": Estilo("", "Buenos días"),
    "caso": Estilo("", ""),
}

# Botones con nombre propio para las webs que más salen.
_SITIOS = (
    ("mail.google.com", "Abrir en Gmail"),
    ("github.com", "Abrir en GitHub"),
    ("calendar.google.com", "Abrir en Calendar"),
    ("todoist.com", "Abrir en Todoist"),
)

_ENLACE_MD = re.compile(r"\[([^\]\n]+)\]\((\w+://[^)\s]+)\)")
_URL = re.compile(r"(?:https?|tg)://[^\s<>()\[\]]+")
_NEGRITA = re.compile(r"\*\*(.+?)\*\*")
_SEGUNDOS = re.compile(r"(?<![\d:])(\d{1,2}:\d{2}):\d{2}(?![\d:])")


def hora(instante: datetime) -> str:
    """«18:47»: la hora de Madrid, sin segundos."""
    return f"{instante.astimezone(ZONA):%H:%M}"


# --- una función por clase -----------------------------------------------------------
#
# Cada una recibe la tarjeta y devuelve su `Forma`: cabecera, etiqueta, emoji
# y si admite botones. Lo demás (cuerpo, plegado, enlaces) es común.


@dataclass(frozen=True)
class Forma:
    cabecera: str
    etiqueta: str
    emoji: str
    botones: bool = True


def _base(t: Tarjeta, botones: bool = True) -> Forma:
    estilo = ESTILOS[t.clase]
    return Forma(t.cabecera, t.etiqueta or estilo.etiqueta, estilo.emoji, botones)


def _necesito(t: Tarjeta) -> Forma:
    return _base(t)


def _informe(t: Tarjeta) -> Forma:
    """☀️ el buenos días. Sin botones."""
    return _base(t, botones=False)


def _caso(t: Tarjeta) -> Forma:
    return _base(t)


POR_CLASE: dict[str, Callable[[Tarjeta], Forma]] = {
    "necesito": _necesito, "informe": _informe, "caso": _caso,
}


# --- lo común ------------------------------------------------------------------------


@dataclass(frozen=True)
class _Piezas:
    cabecera: str
    etiqueta: str
    emoji: str
    visibles: list[str]
    sobran: list[str]  # líneas del cuerpo más allá de la sexta
    detalle: str
    botones: list[list[Boton]]

    literal: bool = False
    pie: str = ""

    @property
    def plegado(self) -> str:
        quitar = (lambda x: x) if self.literal else _sin_negrita
        partes = ["\n".join(quitar(linea) for linea in self.sobran), quitar(self.detalle)]
        return "\n\n".join(p for p in partes if p)


def _sin_emoji_inicial(texto: str) -> str:
    """«⏰ Entrega mañana» → «Entrega mañana». Solo al principio, y solo si
    detrás viene texto: la cabecera ya pone el emoji de la clase."""
    i = 0
    while i < len(texto) and (unicodedata.category(texto[i]) in ("So", "Sk", "Mn", "Cf")
                              or texto[i] in "\ufe0f\u200d"):
        i += 1
    if i == 0 or not texto[i:].strip():
        return texto
    return texto[i:].lstrip()


def _piezas(t: Tarjeta) -> _Piezas:
    pintor = POR_CLASE.get(t.clase)
    if pintor is None:
        raise ValueError(f"clase sin pintor: {t.clase!r}")
    forma = pintor(t)
    if t.literal:
        lineas = [linea.rstrip() for linea in t.cuerpo if linea.strip()]
        return _Piezas(" ".join((forma.cabecera or "").split()), forma.etiqueta, forma.emoji,
                       lineas[:VISIBLES - 1], lineas[VISIBLES - 1:], (t.detalle or "").strip(),
                       _juntar(t.botones, []) if forma.botones else [], literal=True,
                       pie=(t.pie or "").strip())
    enlaces: list[Boton] = []
    cabecera = _sin_negrita(_limpiar(re.sub(r"\s*\n\s*", " ", forma.cabecera or "").strip(),
                                     enlaces))
    cabecera = _sin_emoji_inicial(cabecera)
    lineas = [_limpiar(linea, enlaces) for linea in t.cuerpo]
    lineas = [linea for linea in lineas if linea.strip()]
    detalle = _limpiar_bloque(t.detalle or "", enlaces)
    botones = _juntar(t.botones, enlaces) if forma.botones else []
    return _Piezas(cabecera.strip(), forma.etiqueta, forma.emoji, lineas[:VISIBLES - 1],
                   lineas[VISIBLES - 1:], detalle, botones, pie=(t.pie or "").strip())


_HUECO = "\x00"


def _limpiar(linea: str, enlaces: list[Boton]) -> str:
    """Saca los enlaces a `enlaces` y deja el texto: «[x](url)» → «x», una
    URL suelta desaparece. Quita también los segundos de las horas."""
    def markdown(m: re.Match) -> str:
        enlaces.append(Boton(m.group(1).strip(), m.group(2)))
        return m.group(1)

    def suelta(m: re.Match) -> str:
        url = m.group(0).rstrip(".,;:!?»")
        enlaces.append(Boton(_nombre(url), url))
        return _HUECO + m.group(0)[len(url):]

    linea = _URL.sub(suelta, _ENLACE_MD.sub(markdown, linea))
    if _HUECO in linea:
        linea = re.sub(rf"[ \t]*{_HUECO}[ \t]*", " ", linea).strip()
    return _SEGUNDOS.sub(r"\1", linea).rstrip()


def _limpiar_bloque(texto: str, enlaces: list[Boton]) -> str:
    return "\n".join(_limpiar(linea, enlaces) for linea in texto.strip().splitlines()).strip()


def _nombre(url: str) -> str:
    sitio = (urlsplit(url).hostname or "").lower()
    from lasecre import modulo

    for dominio, nombre in (*_SITIOS, *((h, f"Abrir en {n}") for h, n, _ in modulo.webs())):
        if sitio == dominio or sitio.endswith("." + dominio):
            return nombre
    return "Abrir"




def _juntar(botones, enlaces: list[Boton]) -> list[list[Boton]]:
    """Los botones del productor primero; después, los enlaces sacados del
    texto. Sin repetir URL, solo URLs válidas, `MAX_BOTONES` como mucho."""
    vistas: set[str] = set()
    total = 0
    resultado: list[list[Boton]] = []

    def admitir(boton: Boton) -> bool:
        nonlocal total
        url = (boton.url or "").strip()
        datos = (boton.datos or "").strip()
        if datos:  # de acción: `callback_data`, ≤ 64 bytes (`lasecre.botones`)
            valido, llave = len(datos.encode()) <= 64, "cb:" + datos
        else:
            valido, llave = url_valida(url), url
        if not valido or llave in vistas or total >= MAX_BOTONES or not boton.texto.strip():
            return False
        vistas.add(llave)
        total += 1
        return True

    for fila in filas(botones):
        buena = [Boton(" ".join(b.texto.split())[:64], b.url.strip(), b.datos.strip())
                 for b in fila if admitir(b)]
        if buena:
            resultado.append(buena)
    extra = [b for b in enlaces if admitir(b)]
    resultado.extend(filas(extra))
    return resultado


def _sin_negrita(texto: str) -> str:
    return texto.replace("**", "")


def _una_negrita(linea: str) -> str:
    """Escapa la línea y pone en negrita su primera `**clave**`; las demás
    marcas se quitan."""
    m = _NEGRITA.search(linea)
    if not m:
        return _e(_sin_negrita(linea))
    return (_e(_sin_negrita(linea[:m.start()])) + f"<b>{_e(m.group(1))}</b>"
            + _e(_sin_negrita(linea[m.end():])))


def _e(texto: str) -> str:
    return _html.escape(texto, quote=False)


def _teclado(botones: list[list[Boton]]) -> Teclado:
    if not botones:
        return None
    return {"inline_keyboard": [[{"text": b.texto, "callback_data": b.datos} if b.datos
                                 else {"text": b.texto, "url": b.url} for b in fila]
                                for fila in botones]}


def _primera(p: _Piezas, html: bool) -> str:
    # Plan del 2026-12-07: ningún aviso empieza por emoji ni es una ficha
    # «Etiqueta · asunto». La cabecera es una frase; si la clase lleva
    # etiqueta (el informe), va delante como un saludo: «Buenos días, martes 24».
    if p.etiqueta and p.cabecera:
        inicio = f"{p.etiqueta}, {p.cabecera}"
    else:
        inicio = p.cabecera or p.etiqueta
    if p.emoji:
        inicio = f"{p.emoji} {inicio}"
    return _e(inicio) if html else inicio


def _recortar(texto: str, sobra: int) -> str:
    if sobra <= 0:
        return texto
    return texto[:max(0, len(texto) - sobra - 1)].rstrip() + "…"


def pintar(tarjeta: Tarjeta) -> tuple[str, Teclado]:
    """`(html, teclado)` de la tarjeta, listo para `sendMessage` con
    `parse_mode=HTML` y `reply_markup`. `teclado` es None si no hay botones."""
    p = _piezas(tarjeta)
    linea_html = _e if p.literal else _una_negrita
    visible = "\n".join([_primera(p, html=True)] + [linea_html(linea) for linea in p.visibles])
    pie = f"\n{_e(p.pie)}" if p.pie else ""
    largo = len(a_texto(visible)) + len(p.pie) + (1 if p.pie else 0)
    if largo > LIMITE:  # no debería: son 6 líneas; se corta en plano
        return _e(_recortar(a_texto(visible), largo - LIMITE)), _teclado(p.botones)
    if not p.plegado:
        return visible + pie, _teclado(p.botones)
    plegado = _recortar(p.plegado, largo + 1 + len(p.plegado) - LIMITE)
    return (f"{visible}\n<blockquote expandable>{_e(plegado)}</blockquote>{pie}",
            _teclado(p.botones))


def pintar_plano(tarjeta: Tarjeta) -> tuple[str, Teclado]:
    """La misma tarjeta sin formato, para cuando Telegram rechaza el HTML.

    Sin plegado posible, todo va seguido; el detalle, tras una línea en blanco.
    """
    p = _piezas(tarjeta)
    quitar = (lambda x: x) if p.literal else _sin_negrita
    lineas = [_primera(p, html=False)] + [quitar(linea) for linea in p.visibles + p.sobran]
    texto = "\n".join(lineas)
    if p.detalle:
        texto = f"{texto}\n\n{quitar(p.detalle)}"
    if p.pie:
        texto = f"{texto}\n\n{p.pie}"
    return _recortar(texto, len(texto) - LIMITE), _teclado(p.botones)


def a_texto(html: str) -> str:
    """El texto que se ve de un HTML de Telegram: sin etiquetas ni escapes."""
    return _html.unescape(re.sub(r"<[^>]+>", "", html))


_DE_FORMATO = ("can't parse", "unsupported start tag", "unexpected end tag", "can't find end")


def es_error_de_formato(error: Exception) -> bool:
    """¿Telegram ha rechazado el HTML? («Bad Request: can't parse entities…»)."""
    texto = str(error).lower()
    return any(marca in texto for marca in _DE_FORMATO)


def entregar(tarjeta: Tarjeta, enviar: Callable[[str, Teclado, bool], T]) -> T:
    """Manda la tarjeta con `enviar(texto, teclado, html)`: en HTML y, si
    Telegram rechaza el formato, otra vez en texto plano. Otro error sube tal
    cual."""
    html, teclado = pintar(tarjeta)
    try:
        return enviar(html, teclado, True)
    except Exception as error:  # noqa: BLE001 — solo se trata el de formato
        if not es_error_de_formato(error):
            raise
    texto, teclado = pintar_plano(tarjeta)
    return enviar(texto, teclado, False)
