#!/usr/bin/env python3
"""secre-whatsapp-umbral — ¿se puede ya saltar el LLM con localjev?

Junta la puntuación local de cada mensaje (whatsapp-mensajes.jsonl) con la
decisión del LLM (whatsapp-decisiones.jsonl) y dice qué umbral no habría
perdido ningún aviso y cuántas llamadas habría ahorrado. No cambia nada: la
cascada se activa a mano cuando haya datos suficientes (docs/whatsapp-secre.md).

    python3 scripts/secre-whatsapp-umbral.py [--recall 1.0]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lasecre.cascada import Par, elegir  # noqa: E402

ESTADO = Path.home() / ".local/state/secretaria-upc"


def leer(ruta: Path) -> list[dict]:
    try:
        return [json.loads(l) for l in ruta.read_text().splitlines() if l.strip()]
    except OSError:
        return []


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--recall", type=float, default=1.0)
    args = parser.parse_args()
    puntuados = {(m["pasada"], m["etiqueta"]): m.get("p_local") for m in leer(ESTADO / "whatsapp-mensajes.jsonl")}
    pares = [Par(d["pasada"], puntuados[(d["pasada"], d["etiqueta"])], d["importante"])
             for d in leer(ESTADO / "whatsapp-decisiones.jsonl")
             if puntuados.get((d["pasada"], d["etiqueta"])) is not None]
    u = elegir(pares, args.recall)
    print(f"{u.mensajes} mensajes con decisión del LLM y puntuación local, {u.importantes} importantes.")
    if u.valor is None:
        print("Todavía no hay umbral: hacen falta mensajes que el LLM juzgue importantes.")
        return
    print(f"Umbral: {u.valor} (recall {u.recall:.0%}). Se habría ahorrado el LLM en "
          f"{u.pasadas_ahorradas:.0%} de las pasadas.")
    if u.importantes < 30:
        print("Con menos de 30 importantes el umbral no es fiable: sigue en modo sombra.")


if __name__ == "__main__":
    main()
