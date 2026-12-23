"""Cómo se ve un aviso: un render por grupo.

El cuerpo va en `markdown` (negrita, listas, enlaces, citas): lo corto arriba
(el resumen) y el detalle debajo.

Al tocar el aviso (`url`), su página (`pagina_aviso`, `/a/<short_id>` en
`secre-enlace-t3`), si no hay app. Desde la página se lee entero y se va a la fuente o a la secre. El
recordatorio de una tarjeta que espera abre el chat de la secre a secas.

El `contexto` del evento nunca entra aquí: no sale del Ubuntu.

Sin red ni dependencias.
"""

from __future__ import annotations

import hashlib
import os
import re
from datetime import datetime
from urllib.parse import urlsplit
from lasecre.instancia import zona_local

ZONA = zona_local()
# Los iconos los sirve `secre-enlace-t3` (solo tailnet) en /iconos/<grupo>.png.
SUBTITULOS = {"caja": "Caja", "correo": "Correo", "agenda": "Agenda", "equnovo": "Proyectos",
              "ci": "CI", "t3": "Hilos de T3", "cuentas": "Cuentas y seguridad"}

_FUENTES = (
    ("mail.google.com", "Gmail"), ("github.com", "GitHub"), ("vercel.com", "Vercel"),
    ("render.com", "Render"),
    ("calendar.google.com", "Calendar"), ("todoist.com", "Todoist"), ("linear.app", "Linear"),
    ("t3.codes", "T3"),
)
_ESPECIALES = re.compile(r"([\\`*_\[\]#>~|])")


def _url_instancia() -> str:
    from lasecre.instancia import url_publica
    from lasecre.rutas import raiz_del_entorno

    return url_publica(raiz_del_entorno())


def id_de(clave: str) -> str:
    """El `id` de la notificación de un asunto: estable, corto y sin nada legible. Con él se
    reemplaza o se borra (`apns-collapse-id`)."""
    return "s" + hashlib.sha256(f"secre:{clave}".encode()).hexdigest()[:20]


def base_paginas() -> str:
    """La página de cada aviso (`pagina_aviso`), servida por `secre-enlace-t3`
    en la URL de la instancia."""
    return (os.environ.get("SECRETARIA_PAGINAS_URL") or _url_instancia()).rstrip("/")


def enlace_pagina(short_id: str) -> str:
    base = base_paginas()
    return f"{base}/a/{short_id}" if short_id and base else ""


def icono(grupo: str) -> str:
    paginas = base_paginas()
    base = (os.environ.get("SECRETARIA_ICONOS_URL") or (f"{paginas}/iconos" if paginas else "")).rstrip("/")
    return f"{base}/{grupo}.png"


def escapar(texto: str) -> str:
    """El texto tal cual en Markdown: un «*ya*» del correo no es cursiva."""
    return _ESPECIALES.sub(r"\\\1", " ".join((texto or "").split()))


def fuente(url: str) -> str:
    """«GitHub», «Gmail», «T3»… del sitio de la URL; si no lo conoce, el sitio."""
    try:
        partes = urlsplit(url or "")
    except ValueError:
        return ""
    sitio = (partes.hostname or "").lower()
    if sitio.endswith(".ts.net") and partes.path.startswith("/h/"):
        return "T3"
    from lasecre import modulo

    for dominio, nombre in (*_FUENTES, *((h, n) for h, n, _ in modulo.webs())):
        if sitio == dominio or sitio.endswith("." + dominio):
            return nombre
    return sitio.removeprefix("www.")


def enlace_secre(bot: str, short_id: str = "") -> str:
    if not bot:
        return ""
    return f"https://t.me/{bot}?start=ev_{short_id}" if short_id else f"https://t.me/{bot}"


# --- una línea propia por grupo -------------------------------------------------------


def _caja(evento, veces) -> list[str]:
    return []


def _correo(evento, veces) -> list[str]:
    if evento.copiar:
        return [f"**{escapar(evento.copiar)}**. Toca para copiarlo. Se borra en 15 min."]
    return []


def _agenda(evento, veces) -> list[str]:
    return []


# Quién manda el aviso, como lo dice la persona (no el nombre del origen en código).
_QUIEN = {"jobops": "el agente de ofertas", "kora": "KORA"}


def _proyectos(evento, veces) -> list[str]:
    if evento.origen in ("", "equnovo"):
        return []
    origen = evento.origen.lower()
    quien = _QUIEN.get(origen) or (_QUIEN["jobops"] if origen.startswith("jobops") else evento.origen)
    return [f"Lo manda {escapar(quien)}."]


def _ci(evento, veces) -> list[str]:
    return []


def _t3(evento, veces) -> list[str]:
    return []


def _cuentas(evento, veces) -> list[str]:
    return []


POR_GRUPO = {"caja": _caja, "correo": _correo, "agenda": _agenda, "equnovo": _proyectos,
             "ci": _ci, "t3": _t3, "cuentas": _cuentas}


def markdown(evento, *, veces: int = 1, ultima: datetime | None = None) -> str:
    """El cuerpo del aviso: resumen, la línea del grupo, repeticiones y detalle."""
    arriba = escapar(evento.resumen) if evento.resumen else ""
    lineas = [arriba] if arriba else []
    lineas += POR_GRUPO[evento.grupo](evento, veces)
    if veces > 1:
        cuando = f", la última a las {ultima.astimezone(ZONA):%H:%M}" if ultima else ""
        lineas.append(f"Ha pasado {veces} veces{cuando}.")
    if evento.detalle_md:
        detalle = evento.detalle_md.strip()
        # Un aviso de varias líneas trae su primera línea como resumen y entera en el
        # detalle: arriba no se repite.
        if arriba and detalle.startswith(evento.resumen) and lineas and lineas[0] == arriba:
            lineas = lineas[1:]
        lineas += ["", detalle] if lineas else [detalle]
    texto = "\n".join(lineas).strip()
    return texto or escapar(evento.titulo)


def push(evento, *, id_: str, nivel: str, veces: int = 1, ultima: datetime | None = None,
         bot: str = "", short_id: str = "", app: str = "") -> dict:
    """El aviso de un evento, antes de cifrar. `app`: el esquema de la
    app de avisos del iPhone; tocar el aviso la abre en ese aviso. `aviso`
    lleva el `short_id` para la app (`lasecre.apns`)."""
    secre = "" if (evento.contexto or {}).get("recordatorio") else enlace_secre(bot, short_id)
    titulo = evento.titulo + (f" ×{veces}" if veces > 1 else "")
    datos = {
        "title": titulo, "subtitle": SUBTITULOS[evento.grupo],
        "markdown": markdown(evento, veces=veces, ultima=ultima),
        "group": evento.grupo, "icon": icono(evento.grupo), "level": nivel, "id": id_,
    }
    if short_id:
        datos["aviso"] = short_id
    if evento.copiar:
        datos.update(copy=evento.copiar, ttl=900, isArchive="0")
    elif evento.ttl_s:
        datos["ttl"] = int(evento.ttl_s)
    if not evento.copiar:
        # Un recordatorio abre su aviso como los demás: ya no lleva a Telegram.
        destino = ((f"{app}://a/{short_id}" if app and short_id else "")
                   or enlace_pagina(short_id) or evento.url_externa or secre)
        if destino:
            datos["url"] = destino
    return datos


__all__ = ["POR_GRUPO", "base_paginas", "enlace_pagina",
           "enlace_secre", "escapar", "fuente", "icono", "id_de", "markdown", "push"]
