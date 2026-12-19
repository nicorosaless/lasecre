"""El modelo de la instancia para lo que corre de fondo: el lector y la noche.

Sale de `instancia.toml` (`[modelo]`) y la clave del `.env` del perfil, sin pasar por
Hermes: una llamada `POST <url>/chat/completions` (el dialecto de OpenAI), sin
herramientas y sin el prefijo de la secre, para que una pasada cueste lo que dice su
presupuesto.

- `custom` (con `[modelo] url`): esa URL y `SECRE_MODELO_CLAVE`, si la hay.
- Los proveedores de `URLS`, que tienen API compatible con OpenAI: su URL y su clave
  (`setup.PROVEEDORES_CLAVE`). Sin clave, no hay modelo.
- `anthropic`: su API de mensajes (`POST <url>/messages`, `x-api-key`), sin SDK porque
  el dominio es solo biblioteca estándar.
- Los demás (p. ej. `openai-codex`, que entra con la cuenta de ChatGPT y no tiene URL
  propia): no hay modelo de fondo. El lector sigue con sus reglas (0 tokens) y la noche
  hace solo la capa 1.

Privacidad (`[privacidad]`):

- `para_el_lector`: con `solo_local`, solo un modelo en loopback.
- `para_la_noche`: el local; el de la nube solo con `consolidar_con_nube` y sin
  `solo_local` (`consolidacion.elegir_modelo`, M31).

La clave nunca sale en un error ni en un log. Solo biblioteca estándar.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Callable, Mapping

from lasecre import consolidacion
from lasecre import instancia as inst_mod

# Proveedores de Hermes con API compatible con OpenAI y su URL base.
URLS = {
    "openai-api": "https://api.openai.com/v1",
    "openrouter": "https://openrouter.ai/api/v1",
    "deepseek": "https://api.deepseek.com/v1",
    "xai": "https://api.x.ai/v1",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai",
    "anthropic": "https://api.anthropic.com/v1",
}
# Los que no hablan el dialecto de OpenAI.
DIALECTOS = {"anthropic": "anthropic"}
VERSION_ANTHROPIC = "2023-06-01"
MAX_TOKENS = 16000
TIEMPO_S = 120.0


class ModeloError(Exception):
    """El modelo no contestó o contestó algo ilegible. Nunca lleva la clave."""


@dataclass(frozen=True)
class ModeloFondo:
    url: str
    nombre: str
    clave: str = field(default="", repr=False)
    en_la_nube: bool = True
    dialecto: str = "openai"


def de_la_instancia(inst: inst_mod.Instancia | None, env: Mapping[str, str]) -> ModeloFondo | None:
    """El modelo de `[modelo]` si se le puede hablar directamente; si no, None."""
    from lasecre.setup import variable_clave

    if inst is None or not inst.modelo_proveedor or not inst.modelo:
        return None
    clave = (env.get(variable_clave(inst.modelo_proveedor)) or "").strip()
    if inst.modelo_url:
        url = inst.modelo_url
    elif inst.modelo_proveedor in URLS and clave:
        url = URLS[inst.modelo_proveedor]
    else:
        return None
    dialecto = "openai" if inst.modelo_url else DIALECTOS.get(inst.modelo_proveedor, "openai")
    return ModeloFondo(url.rstrip("/"), inst.modelo, clave, en_la_nube=not consolidacion.es_local(url),
                       dialecto=dialecto)


def para_el_lector(inst: inst_mod.Instancia | None, env: Mapping[str, str], solo_local: bool) -> ModeloFondo | None:
    modelo = de_la_instancia(inst, env)
    if modelo is None or (solo_local and modelo.en_la_nube):
        return None
    return modelo


def para_la_noche(inst: inst_mod.Instancia | None, env: Mapping[str, str], solo_local: bool) -> ModeloFondo | None:
    modelo = de_la_instancia(inst, env)
    if modelo is None:
        return None
    if not modelo.en_la_nube:
        return modelo
    permite = bool(inst and inst.consolidar_con_nube)
    return modelo if permite and not solo_local else None


Post = Callable[[str, dict, dict, float], dict]


def _post(url: str, cabeceras: dict, cuerpo: dict, tiempo: float) -> dict:
    peticion = urllib.request.Request(url, data=json.dumps(cuerpo).encode(), headers=cabeceras, method="POST")
    with urllib.request.urlopen(peticion, timeout=tiempo) as r:  # noqa: S310 — URL de la configuración
        return json.loads(r.read().decode())


def responder(modelo: ModeloFondo, esfuerzo: str = "low", tiempo: float = TIEMPO_S,
              post: Post | None = None) -> Callable[[list[dict]], str]:
    """`responder(mensajes) -> texto`. En loopback (llama.cpp) va el esfuerzo de
    razonamiento; a la nube, solo lo estándar (`model`, `messages`)."""
    enviar = post or _post
    if modelo.dialecto == "anthropic":
        return _responder_anthropic(modelo, tiempo, enviar)

    def _responder(mensajes: list[dict]) -> str:
        cabeceras = {"Content-Type": "application/json"}
        if modelo.clave:
            cabeceras["Authorization"] = f"Bearer {modelo.clave}"
        cuerpo: dict = {"model": modelo.nombre, "messages": mensajes, "stream": False}
        if not modelo.en_la_nube:
            cuerpo["reasoning_effort"] = esfuerzo
            cuerpo["chat_template_kwargs"] = {"reasoning_effort": esfuerzo}
        try:
            datos = enviar(modelo.url + "/chat/completions", cabeceras, cuerpo, tiempo)
        except urllib.error.HTTPError as error:
            raise ModeloError(f"el modelo respondió HTTP {error.code}") from None
        except Exception as error:  # noqa: BLE001 — el texto del error puede llevar la clave
            raise ModeloError(f"no pude hablar con el modelo ({type(error).__name__})") from None
        try:
            texto = datos["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError):
            texto = None
        if not isinstance(texto, str) or not texto.strip():
            raise ModeloError("el modelo no devolvió texto")
        return texto

    return _responder


def _responder_anthropic(modelo: ModeloFondo, tiempo: float, enviar: Post) -> Callable[[list[dict]], str]:
    """La API de mensajes de Anthropic: el sistema va aparte y la respuesta son bloques
    (se juntan los de texto; los de pensamiento se ignoran). Sin `thinking` ni esfuerzo:
    cada modelo usa los suyos por defecto, que es lo que todos aceptan."""

    def _responder(mensajes: list[dict]) -> str:
        cabeceras = {"Content-Type": "application/json", "x-api-key": modelo.clave,
                     "anthropic-version": VERSION_ANTHROPIC}
        sistema = "\n\n".join(m["content"] for m in mensajes if m.get("role") == "system")
        cuerpo: dict = {"model": modelo.nombre, "max_tokens": MAX_TOKENS,
                        "messages": [m for m in mensajes if m.get("role") != "system"]}
        if sistema:
            cuerpo["system"] = sistema
        try:
            datos = enviar(modelo.url + "/messages", cabeceras, cuerpo, tiempo)
        except urllib.error.HTTPError as error:
            raise ModeloError(f"el modelo respondió HTTP {error.code}") from None
        except Exception as error:  # noqa: BLE001 — el texto del error puede llevar la clave
            raise ModeloError(f"no pude hablar con el modelo ({type(error).__name__})") from None
        if not isinstance(datos, dict) or datos.get("stop_reason") == "refusal":
            raise ModeloError("el modelo no quiso contestar")
        bloques = datos.get("content") if isinstance(datos.get("content"), list) else []
        texto = "".join(b.get("text", "") for b in bloques if isinstance(b, dict) and b.get("type") == "text")
        if not texto.strip():
            raise ModeloError("el modelo no devolvió texto")
        return texto

    return _responder


def resumir(modelo: ModeloFondo, **kw) -> Callable[[str, str], str]:
    """`resumir(sistema, usuario) -> texto`, la forma que pide `frentes.ExtractorLLM`."""
    r = responder(modelo, **kw)
    return lambda sistema, usuario: r([{"role": "system", "content": sistema},
                                       {"role": "user", "content": usuario}])


__all__ = ["ModeloError", "ModeloFondo", "URLS", "de_la_instancia", "para_el_lector", "para_la_noche",
           "responder", "resumir"]
