"""Prompt cache por CLIProxyAPI: las instrucciones, al principio del `input`.

Medido el 2026-11-30 con un proxy espejo delante de CLIProxyAPI
(127.0.0.1:8317) y peticiones reenviadas con variantes: Hermes manda un
prefijo estable byte a byte (`instructions`, `tools` y el principio de
`input` iguales en cada ronda, mismo `prompt_cache_key`), pero el modelo que
hay detrás de CLIProxyAPI coloca `instructions` *después* de `input`. Cada
mensaje nuevo cambia lo que va antes del SOUL, y solo se reaprovechan las
herramientas: 11.776 tokens de ~22.500 en todas las llamadas, también la 2.ª,
3.ª y 4.ª de un turno.

- Misma petición dos veces: 22.272 en caché (el backend guarda al momento).
- Un mensaje más al final: 11.776 (las herramientas solamente).
- Algo distinto al final de `instructions`: 22.272 (luego van al final).
- `instructions` como primer mensaje `developer` de `input`, y un mensaje
  más al final: 22.272 de 22.555 (99 %).

Así que el plugin, como middleware `llm_request` de Hermes, manda las
instrucciones como primer mensaje `developer` y `instructions` vacío. Para el
modelo es lo mismo (las dos son instrucciones del desarrollador); para la
caché, el prefijo pasa a ser herramientas + SOUL + historial.

Va en `extra_body`, no en `input`: Hermes vuelve a validar `input` justo antes
de llamar (`_preflight_codex_input_items`, solo `user`/`assistant`) y pasa
`extra_body` tal cual; el SDK de OpenAI lo funde sobre el cuerpo, así que
`extra_body.input` sustituye a `input` en el cable. Si otra versión dejara de
mandar `extra_body`, la petición queda como antes: sin caché del SOUL, pero
sin romper nada.

`prompt_cache_key`: Hermes la saca de instrucciones + herramientas *y* de la
sesión, así que la primera llamada de cada sesión nueva (un cron, un /new, el
bench) cae en una clave fría y no aprovecha nada (0 en caché). Con el SOUL ya
delante, herramientas + SOUL son el mismo prefijo para todas las sesiones de
la secre: la clave sale solo de ese contenido y todas lo comparten (lo que
recomienda OpenAI para peticiones con un prefijo largo común).

Y la clave sale solo de la parte estable del system (SOUL + guía de Hermes;
`build_system_prompt_parts`, `agent/system_prompt.py`), no de la cola volátil
que Hermes pone al final: índice de skills, MEMORY, USER y la fecha
(«Conversation started: …», cambia cada día). Con la cola dentro, cada día y
cada nota nueva de MEMORY estrenaban clave y la primera llamada caía en un
cubo frío aunque herramientas + SOUL (el ~90 % del prefijo) fueran iguales.
El middleware no ve el agente (`_cached_system_prompt_static`), así que la
parte estable se saca cortando el texto en la primera cabecera de la cola.
"""
from __future__ import annotations

import hashlib
import json


# Cabeceras con las que empieza cada bloque de la cola volátil del system de
# Hermes (`agent/system_prompt.py`, `tools/memory_tool.py:MEMORY_BLOCK_HEADERS`,
# `agent/prompt_builder.py:build_skills_system_prompt`), en el orden en que van.
_COLA_VOLATIL = ("## Skills (mandatory)\n", "MEMORY (your personal notes)",
                 "USER PROFILE (who the user is)", "Conversation started: ")


def parte_estable(instrucciones: str) -> str:
    """El system sin la cola volátil: hasta el bloque (separado por una línea
    en blanco) donde empieza la primera cabecera de la cola, o todo si no hay."""
    corte = len(instrucciones)
    for cabecera in _COLA_VOLATIL:
        i = instrucciones.find(cabecera)
        if 0 <= i < corte:
            corte = i
    if corte < len(instrucciones):
        bloque = instrucciones.rfind("\n\n", 0, corte)
        corte = bloque if bloque >= 0 else corte
    return instrucciones[:corte].rstrip()


def clave_de_cache(instrucciones: str, herramientas) -> str:
    """Clave estable para el prefijo herramientas + SOUL, sin la sesión ni la
    cola volátil del system."""
    h = hashlib.sha256()
    h.update(json.dumps(herramientas, ensure_ascii=False, sort_keys=True, default=str).encode())
    h.update(b"\0")
    h.update(parte_estable(instrucciones).encode())
    return "pck_secre_" + h.hexdigest()[:24]


def instrucciones_al_principio(peticion, api_mode: str) -> dict | None:
    """La petición con `extra_body` que manda `instructions` como primer
    mensaje `developer` de `input`, o None si no hay nada que mover (otro
    transporte, sin instrucciones o sin lista de `input`), con la
    `prompt_cache_key` compartida entre sesiones si Hermes mandaba una. No
    modifica `peticion`."""
    if api_mode != "codex_responses" or not isinstance(peticion, dict):
        return None
    instrucciones = peticion.get("instructions")
    entrada = peticion.get("input")
    if not isinstance(instrucciones, str) or not instrucciones or not isinstance(entrada, list):
        return None
    extra = peticion.get("extra_body")
    if extra is not None and not isinstance(extra, dict):
        return None
    nueva = dict(peticion)
    if "prompt_cache_key" in peticion:
        nueva["prompt_cache_key"] = clave_de_cache(instrucciones, peticion.get("tools"))
    nueva["extra_body"] = {**(extra or {}), "instructions": "",
                           "input": [{"role": "developer", "content": instrucciones}, *entrada]}
    return nueva


# --- llama-server y chat_completions (M23) -------------------------------------------------
#
# Medido el miércoles 16 de diciembre de 2026 con Qwen4-35B-A3B (D51) en
# llama-server b13171, reenviando las primeras peticiones reales de Hermes de
# dos sesiones del banco (docs/2026-12-15-f2-harness-transporte.md, paso 3 de
# «Hermes solo»). Qwen4 es híbrido (atención lineal y completa): llama-server
# no puede recortar su estado a cualquier prefijo común, solo volver a un
# checkpoint. Los guarda al principio del último mensaje y a `n_ubatch` (1024)
# del final del prompt. La plantilla pone las tools antes del system.
#
# - Sesión B tras sesión A, tal cual: 0 tokens en caché de ~24 400 (34 s de
#   prefill), aunque comparten el 90,8 % del prompt: el `cwd` del bloque
#   «Host:» del system cae a ~2 200 tokens del final, antes de los dos
#   checkpoints.
# - Solo cambia la fecha del system («Conversation started:»): 23 393 (2 s).
# - El bloque «Host:» y la fecha, al principio del mensaje del usuario:
#   24 071 en caché (1 s).
#
# En producción el `cwd` del gateway no cambia, pero la fecha sí, cada día, y
# en el banco cada intento tiene su `cwd`. Así que el plugin, como middleware
# `llm_request`, saca esos bloques del system y los pone delante del primer
# mensaje del usuario: el system pasa a ser igual en todas las sesiones y lo
# que cambia queda detrás del checkpoint del último mensaje. Dentro de una
# sesión no cambia nada: el primer mensaje del usuario es siempre el mismo.
#
# La MEMORY y el USER PROFILE de Hermes (M30) van igual desde el miércoles 16
# de diciembre de 2026: se siguen congelando al empezar la sesión (Hermes
# guarda la foto en `load_from_disk`), pero una nota nueva ya no obliga a
# recalcular las tools y el system en la sesión siguiente. El bloque empieza
# con la línea de `═` y su cabecera (`tools/memory_tool.py:_render_block`) y
# llega hasta el siguiente bloque de memoria o la fecha: una entrada puede
# llevar líneas en blanco.

BLOQUES_VOLATILES = ("Host: ", "Conversation started: ")
CABECERAS_MEMORIA = ("MEMORY (your personal notes)", "USER PROFILE (who the user is)")
_SEPARADOR_MEMORIA = "═" * 46
CABECERA_ENTORNO = "[Entorno de esta sesión, del sistema]"


def _es_memoria(texto: str, i: int) -> bool:
    return texto.startswith(_SEPARADOR_MEMORIA + "\n", i) and any(
        texto.startswith(c, i + len(_SEPARADOR_MEMORIA) + 1) for c in CABECERAS_MEMORIA)


def _trozos(texto: str) -> list[tuple[str, bool]]:
    """El system en bloques separados por línea en blanco, con si se mueve. Un bloque
    de memoria va entero, aunque lleve líneas en blanco dentro."""
    trozos, i = [], 0
    while i < len(texto):
        if _es_memoria(texto, i):
            candidatos = [len(texto), texto.find("\n\nConversation started: ", i)]
            j = texto.find("\n\n" + _SEPARADOR_MEMORIA + "\n", i + 1)
            while j >= 0 and not _es_memoria(texto, j + 2):
                j = texto.find("\n\n" + _SEPARADOR_MEMORIA + "\n", j + 1)
            candidatos.append(j)
            fin = min(c for c in candidatos if c > i)
            trozos.append((texto[i:fin], True))
        else:
            fin = texto.find("\n\n", i)
            fin = len(texto) if fin < 0 else fin
            parte = texto[i:fin]
            trozos.append((parte, parte.startswith(BLOQUES_VOLATILES)))
        i = fin + 2
    return trozos


def _con_bloque(contenido, bloque: str):
    if isinstance(contenido, str):
        return f"{bloque}\n\n{contenido}"
    if isinstance(contenido, list):
        return [{"type": "text", "text": bloque}, *contenido]
    return None


def volatil_al_usuario(peticion, api_mode: str) -> dict | None:
    """La petición `chat_completions` con los bloques de `BLOQUES_VOLATILES` y la
    memoria (`CABECERAS_MEMORIA`) del system delante del primer mensaje del
    usuario, o None si no hay nada que mover. No modifica `peticion`."""
    if api_mode != "chat_completions" or not isinstance(peticion, dict):
        return None
    mensajes = peticion.get("messages")
    if not isinstance(mensajes, list) or not mensajes:
        return None
    sistema = mensajes[0] if isinstance(mensajes[0], dict) else {}
    if sistema.get("role") != "system" or not isinstance(sistema.get("content"), str):
        return None
    i_usuario = next((i for i, m in enumerate(mensajes)
                      if isinstance(m, dict) and m.get("role") == "user"), None)
    if i_usuario is None:
        return None
    trozos = _trozos(sistema["content"])
    movidas = [t for t, mover in trozos if mover]
    if not movidas:
        return None
    usuario = _con_bloque(mensajes[i_usuario].get("content"),
                          CABECERA_ENTORNO + "\n" + "\n\n".join(movidas))
    if usuario is None:
        return None
    nuevos = list(mensajes)
    nuevos[0] = {**sistema, "content": "\n\n".join(t for t, mover in trozos if not mover)}
    nuevos[i_usuario] = {**mensajes[i_usuario], "content": usuario}
    return {**peticion, "messages": nuevos}
