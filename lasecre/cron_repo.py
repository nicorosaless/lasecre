"""El repo manda sobre los prompts de los crons desplegados (plan del 2026-12-07).

`config/cron/*.md` es la fuente; `~/.hermes/profiles/secretaria-upc/cron/jobs.json`
lo que corre Hermes. Al desplegar, `scripts/secre-cron-sincronizar --aplicar`
copia cada fichero al `prompt` de su job; `--comprobar` dice cuáles difieren.

Los dos buenos días (laborables y finde) usan el mismo fichero. El job
`correo-importante` de `jobs.json` queda fuera: es un prompt viejo, el de
verdad lo lee `scripts/secre-aviso-correo.py` desde `config/cron`.
"""

from __future__ import annotations

import copy
from pathlib import Path

MAPA = {
    "buenos-dias": "buenos-dias.md",
    "buenos-dias-finde": "buenos-dias.md",
    "eventos-semana": "eventos-semana.md",
}


def _jobs(datos: dict | list) -> list[dict]:
    return datos["jobs"] if isinstance(datos, dict) else datos


def diferencias(datos: dict | list, carpeta: Path) -> list[str]:
    """Los jobs (por nombre) cuyo prompt no es el del repo. Sin mirar el salto final."""
    return [j["name"] for j in _jobs(datos) if j.get("name") in MAPA
            and (j.get("prompt") or "").strip()
            != (carpeta / MAPA[j["name"]]).read_text(encoding="utf-8").strip()]


def aplicar(datos: dict | list, carpeta: Path) -> dict | list:
    """Una copia de `datos` con los prompts del repo. Lo demás, tal cual."""
    nuevo = copy.deepcopy(datos)
    for j in _jobs(nuevo):
        if j.get("name") in MAPA:
            j["prompt"] = (carpeta / MAPA[j["name"]]).read_text(encoding="utf-8")
    return nuevo
