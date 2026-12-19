"""Los botones de siguiente paso de una respuesta (plan `docs/plan-secre-una/plan.md`,
2.2, 2.5 y fase 6).

La secre puede cerrar una respuesta con una línea

    SIGUIENTE: Añadir recordatorio | Ver la entrega

El plugin la quita del texto que ve la persona (`partir`) y pone hasta tres botones
(`teclado`), cada uno con una ficha de un solo uso (`lasecre.botones`,
acción `siguiente`). Pulsar uno entra en la conversación como si la persona lo
hubiera escrito, y la opción pulsada se queda en el mensaje con un tick
(`pulsado`, «✓ Avisarme cuando abra»); las demás se van.

- Solo la última línea con texto cuenta; una `SIGUIENTE:` a mitad de la
  respuesta se queda donde está.
- Como mucho `MAX` opciones, sin vacías ni repetidas, recortadas a
  `MAX_TEXTO` caracteres.
- Nada irreversible en un botón (`_IRREVERSIBLE`): enviar, borrar, pagar,
  entregar, comprar, cancelar o aprobar se quitan. La guía del SOUL ya lo pide;
  esto es la red. Aunque se colara, pulsarlo solo escribe el texto: la
  aprobación de siempre sigue haciendo falta.
- Mientras se escribe la respuesta (el borrador animado de Telegram), la
  línea a medias tampoco se ve (`en_borrador`).

Sin red ni Hermes aquí.
"""

from __future__ import annotations

import re
from typing import Callable, Sequence

MAX = 3
MAX_TEXTO = 60
MARCA = "SIGUIENTE"
_LINEA = re.compile(r"^\s*(?:\*\*|__)?\s*siguiente\s*:\s*(?:\*\*|__)?\s*(.*?)\s*$", re.I)
# Un verbo que hace algo que no se deshace, al principio de la opción. Con
# `\b` detrás: «Envía el correo» sí, «Entregas de la semana» no.
_IRREVERSIBLE = re.compile(
    r"^\W*(?:env[ií]a(?:lo|la|los|las)?|enviar(?:lo|la)?|m[aá]nda(?:lo|la|los|las)|mandar(?:lo|la)?|"
    r"borra(?:lo|la|los|las)?|borrar(?:lo|la)?|elimina(?:lo|la)?|eliminar(?:lo|la)?|"
    r"paga(?:lo|la)?|pagar(?:lo|la)?|entrega(?:lo|la)?|entregar(?:lo|la)?|compra(?:lo|la)?|"
    r"comprar(?:lo|la)?|cancela(?:lo|la)?|cancelar(?:lo|la)?|aprueba(?:lo|la)?|aprobar(?:lo|la)?|"
    r"firma(?:lo|la)?|firmar(?:lo|la)?)\b", re.I)
# Una fila si todas caben a lo ancho de un móvil; si no, una por fila.
CORTA = 20


def _ultima(texto: str) -> tuple[list[str], int]:
    lineas = (texto or "").rstrip().split("\n")
    return lineas, len(lineas) - 1


def partir(texto: str) -> tuple[str, list[str]]:
    """`(texto sin la línea, opciones)`. Sin línea, el texto tal cual y `[]`."""
    lineas, ultima = _ultima(texto)
    encontrada = _LINEA.match(lineas[ultima]) if lineas else None
    if not encontrada:
        return texto, []
    opciones: list[str] = []
    for cruda in encontrada.group(1).split("|"):
        opcion = " ".join(cruda.strip().strip("*_`").split())
        if len(opcion) > MAX_TEXTO:
            opcion = opcion[:MAX_TEXTO].rsplit(" ", 1)[0].rstrip(" ,.;:")
        if not opcion or _IRREVERSIBLE.match(opcion):
            continue
        if opcion.lower() in {o.lower() for o in opciones}:
            continue
        opciones.append(opcion)
        if len(opciones) == MAX:
            break
    return "\n".join(lineas[:ultima]).rstrip(), opciones


def en_borrador(texto: str) -> str:
    """El borrador sin la línea `SIGUIENTE:`, entera o a medias («SIGUI»)."""
    limpio, _ = partir(texto)
    if limpio != texto:
        return limpio
    lineas, ultima = _ultima(texto)
    cola = lineas[ultima].strip().lstrip("*_").upper()
    if ultima > 0 and len(cola) >= 3 and MARCA.startswith(cola):
        return "\n".join(lineas[:ultima]).rstrip()
    return texto


def teclado(opciones: Sequence[str], ficha: Callable[[str], str]) -> dict | None:
    """El `reply_markup` de las opciones. `ficha(texto)` da el `callback_data`
    («s:siguiente:<ficha>») de cada una."""
    botones = [{"text": opcion[:64], "callback_data": ficha(opcion)} for opcion in opciones[:MAX]]
    if not botones:
        return None
    if all(len(b["text"]) <= CORTA for b in botones):
        return {"inline_keyboard": [botones]}
    return {"inline_keyboard": [[b] for b in botones]}


def pulsado(opcion: str, callback: str) -> dict:
    """El `reply_markup` tras pulsar `opcion`: solo ella, con «✓ » delante.

    Lleva el mismo `callback` (la ficha ya gastada): pulsarlo otra vez solo
    dice «Ya estaba hecho» y el tick se queda."""
    return {"inline_keyboard": [[{"text": f"✓ {opcion}"[:64], "callback_data": callback}]]}


__all__ = ["MAX", "MAX_TEXTO", "en_borrador", "partir", "pulsado", "teclado"]
