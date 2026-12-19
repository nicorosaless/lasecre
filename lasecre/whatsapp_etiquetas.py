"""Las decisiones del LLM sobre los mensajes de WhatsApp, como datos.

El cron `whatsapp-importante` acaba su respuesta con una línea
`IMPORTANTES: m2, m5` (o `IMPORTANTES: -`). Aquí se separa esa línea del aviso
que ve la persona y se convierte, con las etiquetas de la pasada que dejó
`secre-whatsapp-nuevo.py`, en una fila por mensaje: la etiqueta de verdad con
la que se calibra el umbral de localjev. Un [SILENT] es «ninguno importante».

Sin ficheros ni Hermes: el plugin lee y escribe.
"""

from __future__ import annotations

import re

_LINEA = re.compile(r"^\s*IMPORTANTES:\s*(?P<lista>.*?)\s*$", re.IGNORECASE | re.MULTILINE)
_ETIQUETA = re.compile(r"\bm\d+\b", re.IGNORECASE)


def separar(respuesta: str) -> tuple[str, set[str] | None]:
    """(texto para la persona, etiquetas importantes) o (texto, None) si no hay línea."""
    encontradas = list(_LINEA.finditer(respuesta or ""))
    if not encontradas:
        return respuesta, None
    ultima = encontradas[-1]
    importantes = {e.lower() for e in _ETIQUETA.findall(ultima["lista"])}
    texto = (respuesta[: ultima.start()] + respuesta[ultima.end():]).strip()
    return texto, importantes


def decisiones(pendiente: dict, importantes: set[str], origen: str) -> list[dict]:
    """Una fila por mensaje de la pasada: {pasada, etiqueta, chat, id, importante, origen}."""
    return [{"pasada": pendiente["pasada"], "etiqueta": etiqueta, "chat": chat, "id": id_,
             "importante": etiqueta in importantes, "origen": origen}
            for etiqueta, (chat, id_) in sorted(pendiente.get("etiquetas", {}).items(),
                                                 key=lambda e: int(e[0][1:]))]


_SILENCIO = {"[SILENT]", "SILENT", "NO_REPLY", "NO REPLY"}


def es_silencio(texto: str) -> bool:
    return (texto or "").strip().strip(".").upper() in _SILENCIO


def registrar(raiz, respuesta: str) -> str:
    """Guarda las decisiones de la pasada pendiente y devuelve el aviso sin la
    línea IMPORTANTES (o [SILENT]). Lo usan el plugin y el cron ligero.

    `raiz` es el directorio de estado (whatsapp-visto.json y
    whatsapp-decisiones.jsonl). Un silencio sin línea cuenta como «ninguno».
    """
    import json
    from pathlib import Path

    raiz = Path(raiz)
    texto, importantes = separar(respuesta)
    if importantes is None and es_silencio(texto):
        importantes = set()
    visto = raiz / "whatsapp-visto.json"
    try:
        estado = json.loads(visto.read_text())
    except (OSError, ValueError):
        estado = {}
    pendiente = estado.pop("pendiente", None)
    if pendiente and importantes is not None:
        registro = raiz / "whatsapp-decisiones.jsonl"
        nuevo = not registro.exists()
        with registro.open("a", encoding="utf-8") as f:
            f.writelines(json.dumps(fila, ensure_ascii=False) + "\n"
                         for fila in decisiones(pendiente, importantes, "llm"))
        if nuevo:
            registro.chmod(0o600)
        visto.write_text(json.dumps(estado))
    return texto.strip() or "[SILENT]"
