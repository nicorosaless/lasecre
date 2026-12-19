"""Hermes con un modelo local de ventana corta (32K): compactar antes de llegar al tope.

Hermes no acepta modelos de menos de 64K de contexto (`MINIMUM_CONTEXT_LENGTH`
en `agent/model_metadata.py` de Hermes 802c0e3d). Lo comprueba dos veces:

- **El principal**, al crear el agente (`agent_init.py`): con la ventana que
  dice `model.context_length`, o la que detecte en el servidor.
- **El auxiliar de compresión**, la primera vez que va a compactar
  (`conversation_compression.check_compression_model_feasibility`): con la que
  detecta en `llama-server` (`/v1/models`, `meta.n_ctx`) si
  `auxiliary.compression.context_length` no la fija.

Con Qwen4 a 32K, el F2 del martes 15 de diciembre de 2026 vio lo segundo:
«Auxiliary compression model … has a context window of 32,768 tokens, which is
below the minimum 64,000». Cualquier sesión que pasa de 32K muere en vez de
compactar.

**El arreglo, solo de configuración** (`bloques`):

- se declaran 64K al principal y al auxiliar, para pasar las dos comprobaciones;
- `compression.threshold_tokens` se calcula con la ventana **real**: Hermes
  compacta antes de cada llamada si la petición pasa de ahí (la comprobación de
  presión previa de `conversation_loop`), así que nunca manda más de la ventana;
- el resumen lo hace el mismo servidor y cabe: resume menos que el umbral, y
  el umbral deja sitio para su instrucción y su salida (`max_summary_tokens`
  es el 5 % de la ventana declarada, unos 3 200).

El margen cubre que Hermes estima los tokens por caracteres y el tokenizador
de Qwen4 cuenta más en español: el umbral es el 62 % de la ventana real y la
poda de salidas viejas de tools empieza en el 48 %.

Biblioteca estándar únicamente; sin Hermes.
"""
from __future__ import annotations

import copy

MINIMO_HERMES = 64_000
FRACCION_UMBRAL = 0.62
FRACCION_PODA = 0.48


def necesita(ventana_real: int | None) -> bool:
    return bool(ventana_real) and int(ventana_real) < MINIMO_HERMES


def bloques(ventana_real: int) -> dict:
    """Lo que hay que fijar en `config.yaml` para un modelo local de `ventana_real` tokens."""
    ventana_real = int(ventana_real)
    declarada = max(ventana_real, MINIMO_HERMES)
    return {
        "model": {"context_length": declarada},
        "compression": {"enabled": True,
                        "threshold_tokens": int(ventana_real * FRACCION_UMBRAL),
                        "proactive_prune_tokens": int(ventana_real * FRACCION_PODA)},
        "auxiliary": {"compression": {"context_length": declarada}},
    }


def aplicar(cfg: dict, ventana_real: int | None) -> dict:
    """`cfg` (copia) con los bloques de `bloques` si la ventana es corta; si no, igual."""
    nueva = copy.deepcopy(cfg)
    if not necesita(ventana_real):
        return nueva
    for seccion, valores in bloques(int(ventana_real)).items():
        destino = nueva.setdefault(seccion, {})
        if not isinstance(destino, dict):
            destino = nueva[seccion] = {}
        for clave, valor in valores.items():
            if isinstance(valor, dict):
                sub = destino.setdefault(clave, {})
                if not isinstance(sub, dict):
                    sub = destino[clave] = {}
                sub.update(valor)
            else:
                destino[clave] = valor
    return nueva


def problemas(cfg: dict, ventana_real: int | None) -> list[str]:
    """Qué le falta a `cfg` para que una sesión larga compacte en vez de morir."""
    if not necesita(ventana_real):
        return []
    e = []
    umbral = (cfg.get("compression") or {}).get("threshold_tokens")
    if not isinstance(umbral, int) or umbral > int(int(ventana_real) * FRACCION_UMBRAL):
        e.append(f"compression.threshold_tokens {umbral!r} no deja sitio en {ventana_real}")
    if (cfg.get("compression") or {}).get("enabled") is False:
        e.append("compression.enabled está apagado")
    aux = ((cfg.get("auxiliary") or {}).get("compression") or {}).get("context_length")
    if not isinstance(aux, int) or aux < MINIMO_HERMES:
        e.append("auxiliary.compression.context_length no pasa el mínimo de Hermes")
    principal = (cfg.get("model") or {}).get("context_length")
    if not isinstance(principal, int) or principal < MINIMO_HERMES:
        e.append("model.context_length no pasa el mínimo de Hermes")
    return e


__all__ = ["FRACCION_PODA", "FRACCION_UMBRAL", "MINIMO_HERMES", "aplicar", "bloques", "necesita",
           "problemas"]
