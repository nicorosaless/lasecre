"""Umbral de la cascada: cuándo puede saltarse el LLM un mensaje de WhatsApp.

localjev puntúa cada mensaje con p(merece aviso). El LLM decide de verdad y su
decisión queda guardada (lasecre/whatsapp_etiquetas.py). Con esos pares se
elige el umbral más alto que no deja fuera ningún mensaje que el LLM juzgó
importante: por debajo, el mensaje no necesitaría LLM. El ahorro se mide por
pasadas, porque el LLM se llama una vez por pasada: solo se ahorra la llamada
si todos los mensajes de la pasada quedan por debajo.

Sin ficheros: `scripts/secre-whatsapp-umbral.py` lee los registros.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Par:
    pasada: int
    p_local: float
    importante: bool


@dataclass(frozen=True)
class Umbral:
    valor: float | None   # None: con estos datos no hay umbral seguro
    recall: float          # importantes que siguen yendo al LLM
    pasadas_ahorradas: float
    importantes: int
    mensajes: int


def elegir(pares: list[Par], recall_minimo: float = 1.0, margen: float = 0.02) -> Umbral:
    """El umbral más alto con recall >= recall_minimo, menos un margen de seguridad."""
    positivos = sorted(p.p_local for p in pares if p.importante)
    pasadas = {p.pasada for p in pares}
    if not pares or not positivos:
        return Umbral(None, 1.0, 0.0, len(positivos), len(pares))
    # El k-ésimo positivo más bajo que hay que conservar fija el corte.
    permitidos = int(len(positivos) * (1 - recall_minimo) + 1e-9)
    valor = max(0.0, positivos[permitidos] - margen)
    conservados = sum(p >= valor for p in positivos)
    ahorradas = sum(all(p.p_local < valor for p in pares if p.pasada == n) for n in pasadas)
    return Umbral(round(valor, 4), conservados / len(positivos), ahorradas / len(pasadas),
                  len(positivos), len(pares))
