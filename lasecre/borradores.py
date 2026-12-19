"""Borradores de Gmail en su hilo, sin enviar nunca (Ola 1, W2).

Un borrador de respuesta tiene que quedar dentro del hilo real: suelto, la persona
lo manda como un correo nuevo sin el historial. Por eso:

- una respuesta (asunto con «Re:», `es_respuesta` o `responder_a_message_id`)
  exige `thread_id`, o lo saca del mensaje al que responde; sin hilo no se
  crea nada;
- con `thread_id` el asunto no se manda: `GMAIL_CREATE_EMAIL_DRAFT` abre un
  hilo nuevo si lleva `subject`, y Gmail pone él solo el «Re: …» del hilo;
- si Gmail no encuentra el hilo, Composio no falla: crea el borrador suelto.
  Se comprueba el `threadId` que vuelve y la `nota` lo dice.

El enlace sale de `productores.gmail_borrador` (`#drafts?compose=<mensaje>`
en la cuenta que toca), nunca del `display_url` de Composio
(`/u/0/#drafts/r-…`, que no abre nada).

Solo `GMAIL_CREATE_EMAIL_DRAFT` y, para buscar el hilo, una lectura de
metadatos. Este módulo no envía: el envío sigue pidiendo el sí de la persona.
Biblioteca estándar; no importa Hermes. `ejecutar(slug, datos, cuenta) ->
data` es `Composio().ejecutar` salvo en los tests.
"""

from __future__ import annotations

import json
import os
import re
from typing import Callable

from lasecre import cuentas
from lasecre.composio import AppError
from lasecre.productores import CUENTAS, gmail_borrador
from lasecre.instancia import zona_local

CREAR = "GMAIL_CREATE_EMAIL_DRAFT"
LEER_MENSAJE = "GMAIL_FETCH_MESSAGE_BY_MESSAGE_ID"
ZONA = zona_local().key
# Las direcciones de las cuentas de Gmail conectadas en Composio, si se conocen:
# en JSON `{"<alias>": "<dirección>", ...}` (otra instancia o el mundo de prueba de
# SecreBench, D83; si está y no se entiende, no se crea nada), o una por alias con
# `SECRETARIA_EMAIL_<ALIAS>` (p. ej. SECRETARIA_EMAIL_GOOGLE). Sin ninguna, la que
# devuelva Composio al crear el borrador.
VAR_EMAILS = "SECRETARIA_EMAIL_CUENTAS"


def _email_de(cuenta: str | None) -> str:
    return os.environ.get(f"SECRETARIA_EMAIL_{(cuenta or '').upper()}", "").strip() if cuenta else ""

_DIRECCION = re.compile(r"^[^@\s<>,]+@[^@\s<>,]+\.[^@\s<>,]+$")
_RESPUESTA = re.compile(r"^\s*re\s*:", re.I)

Ejecutar = Callable[[str, dict, str], dict]

DESCRIPCION_TOOL = ("Guarda un borrador en Gmail, nunca lo envía. Para responder, thread_id o "
                    "responder_a_message_id: queda en su hilo. Devuelve url para la persona.")
_TEXTO = {"type": "string"}
PROPIEDADES_TOOL = {"para": _TEXTO, "asunto": _TEXTO, "cuerpo": _TEXTO,
                    "cuenta": {**_TEXTO, "enum": list(CUENTAS)}, "thread_id": _TEXTO,
                    "responder_a_message_id": _TEXTO, "cc": _TEXTO}
OBLIGATORIOS_TOOL = ["para", "cuerpo"]


def _direcciones(texto: str) -> list[str]:
    return [d.strip() for d in (texto or "").split(",") if d.strip()]


def _sin_control(texto: str) -> bool:
    return not any(ord(c) < 32 or ord(c) == 127 for c in (texto or ""))


def _valida(direccion: str) -> bool:
    # «Ana <ana@x.es>» también vale: se mira lo de dentro de los <>, pero nunca
    # se permiten saltos ni caracteres de control (evita inyección de cabeceras).
    if not _sin_control(direccion):
        return False
    dentro = re.search(r"<([^<>]+)>\s*$", direccion)
    return bool(_DIRECCION.match((dentro.group(1) if dentro else direccion).strip()))


def _texto(valor) -> str:
    return valor.strip() if isinstance(valor, str) else ""


def _ids(data: dict) -> tuple[str, str, str]:
    """(draft_id, message_id, thread_id) de la respuesta de Composio, venga
    plana (`id`, `message.id`, `message.threadId`) o envuelta en
    `response_data`/`draft`."""
    for envoltorio in ("response_data", "draft"):
        if isinstance(data.get(envoltorio), dict) and not data.get("id"):
            data = data[envoltorio]
    mensaje = data.get("message") if isinstance(data.get("message"), dict) else {}
    draft_id = _texto(data.get("id")) or _texto(data.get("draft_id")) or _texto(data.get("draftId"))
    message_id = (_texto(mensaje.get("id")) or _texto(data.get("message_id"))
                  or _texto(data.get("messageId")))
    thread_id = (_texto(mensaje.get("threadId")) or _texto(mensaje.get("thread_id"))
                 or _texto(data.get("thread_id")) or _texto(data.get("threadId")))
    return draft_id, message_id, thread_id


def emails_de_cuenta() -> dict[str, str]:
    """Las direcciones de las cuentas de `SECRETARIA_EMAIL_CUENTAS`; sin ella, ninguna."""
    valor = os.environ.get(VAR_EMAILS)
    if not valor:
        return {}
    try:
        datos = json.loads(valor)
    except ValueError:
        datos = None
    if not isinstance(datos, dict) or not all(
            isinstance(k, str) and isinstance(v, str) for k, v in datos.items()):
        raise AppError(f"{VAR_EMAILS} no es un JSON {{cuenta: dirección}}; no se ha creado nada")
    return datos


def _hilo_del_mensaje(ejecutar: Ejecutar, message_id: str, cuenta: str) -> str:
    data = ejecutar(LEER_MENSAJE, {"message_id": message_id, "format": "metadata",
                                   "user_id": "me"}, cuenta)
    hilo = _texto(data.get("threadId")) or _texto(data.get("thread_id"))
    if not hilo:
        raise AppError(f"Gmail no dio el hilo del mensaje {message_id}: sin hilo el borrador "
                       "quedaría suelto; no se ha creado")
    return hilo


def crear_borrador(para: str, asunto: str, cuerpo: str, *, cuenta: str | None = "google",
                   cuenta_email: str = "", thread_id: str = "", cc: str = "",
                   responder_a_message_id: str = "", es_respuesta: bool = False,
                   ejecutar: Ejecutar | None = None) -> dict:
    """Crea un borrador en Gmail (nunca lo envía) y devuelve `{ok, draft_id,
    message_id, thread_id, cuenta, cuenta_email, url, nota}`. Cualquier fallo
    es `AppError` y entonces no se ha creado nada."""
    # None: una instancia nueva, con la única cuenta de Gmail del toolkit.
    if cuenta is not None and cuenta not in CUENTAS:
        raise AppError(f'cuenta es {cuentas.validas()}, no «{cuenta}»')
    if asunto and not _sin_control(asunto):
        raise AppError("El asunto no puede contener saltos de línea ni caracteres de control")
    emails = emails_de_cuenta()
    destinatarios = _direcciones(para)
    copias = _direcciones(cc)
    malas = [d for d in destinatarios + copias if not _valida(d)]
    if not destinatarios or malas:
        raise AppError("Falta una dirección de correo válida en para/cc"
                       + (f": {', '.join(malas)}" if malas else ""))
    thread_id, responder = _texto(thread_id), _texto(responder_a_message_id)
    respuesta = es_respuesta or bool(responder) or bool(_RESPUESTA.match(asunto or ""))
    if ejecutar is None:
        from lasecre.composio import Composio

        ejecutar = Composio().ejecutar
    if respuesta and not thread_id:
        if not responder:
            raise AppError("Una respuesta necesita thread_id (o responder_a_message_id) para "
                           "quedar en su hilo; sin él el borrador saldría suelto")
        thread_id = _hilo_del_mensaje(ejecutar, responder, cuenta)

    datos: dict = {"recipient_email": destinatarios[0]}
    if destinatarios[1:]:
        datos["extra_recipients"] = destinatarios[1:]
    if copias:
        datos["cc"] = copias
    if thread_id:
        # Con subject, Composio abre un hilo nuevo; Gmail pone el «Re: …».
        datos.update(thread_id=thread_id, timezone=ZONA)
    elif asunto:
        datos["subject"] = asunto
    datos.update(body=cuerpo or "", user_id="me")

    data = ejecutar(CREAR, datos, cuenta)
    draft_id, message_id, hilo = _ids(data if isinstance(data, dict) else {})
    email = _texto(cuenta_email) or emails.get(cuenta or "", "") or _email_de(cuenta)
    if thread_id and hilo and hilo != thread_id:
        nota = (f"Borrador guardado, pero suelto: Gmail no encontró el hilo {thread_id} y lo "
                f"puso en otro ({hilo}). Díselo a la persona; no lo envíes así.")
    elif thread_id:
        nota = f"Borrador guardado en el hilo {thread_id} de {email or 'Gmail'}. No se ha enviado."
    else:
        nota = f"Borrador nuevo guardado en {email or 'Gmail'}. No se ha enviado."
    return {"ok": True, "draft_id": draft_id, "message_id": message_id,
            "thread_id": hilo or thread_id, "cuenta": cuenta, "cuenta_email": email,
            "url": gmail_borrador(message_id=message_id, thread_id=hilo or thread_id,
                                  cuenta_email=email),
            "nota": nota}


__all__ = ["CREAR", "DESCRIPCION_TOOL", "OBLIGATORIOS_TOOL",
           "PROPIEDADES_TOOL", "VAR_EMAILS", "crear_borrador", "emails_de_cuenta"]
