"""Recuento de llamadas a herramientas de la secre (plan de reducción, §1.3).

Lee el `state.db` del perfil de Hermes en solo lectura (`mode=ro`): sirve con
el gateway en marcha y no puede tocar nada. Cuenta cada llamada del asistente
por nombre, en la ventana pedida y desde siempre, con el origen de la sesión
(telegram, cron, cli…). Una llamada por `tool_call` cuenta también para la
herramienta a la que apunta. Las del MCP `secretaria` salen sin su prefijo.

No cuenta lo que llaman los agentes de la caja (Claude Code, Codex): eso no
pasa por este `state.db`.

    python -m lasecre.uso [--dias 30] [--json]
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

PREFIJO = "mcp__secretaria__"
DB_POR_DEFECTO = Path.home() / ".hermes/profiles/secretaria-upc/state.db"


def _nombre(crudo: str) -> str:
    return crudo[len(PREFIJO):] if crudo.startswith(PREFIJO) else crudo


def _llamadas(tool_calls: str):
    """(nombre, via_tool_call) de cada llamada de un mensaje; lo ilegible se salta."""
    try:
        lista = json.loads(tool_calls)
    except ValueError:
        return
    for llamada in lista if isinstance(lista, list) else ():
        funcion = (llamada or {}).get("function") or {}
        nombre = funcion.get("name")
        if not nombre:
            continue
        yield nombre, False
        if nombre == "tool_call":
            try:
                destino = json.loads(funcion.get("arguments") or "{}").get("name")
            except (ValueError, AttributeError):
                destino = None
            if destino:
                yield destino, True


def contar(db: Path, dias: int = 30, ahora: float | None = None) -> dict[str, dict]:
    desde = (time.time() if ahora is None else ahora) - dias * 86_400
    total: Counter[str] = Counter()
    ventana: Counter[str] = Counter()
    via: Counter[str] = Counter()
    origen: dict[str, Counter[str]] = defaultdict(Counter)
    con = sqlite3.connect(f"file:{Path(db)}?mode=ro", uri=True)
    try:
        filas = con.execute(
            "SELECT m.tool_calls, m.timestamp, COALESCE(s.source, '?') FROM messages m"
            " LEFT JOIN sessions s ON s.id = m.session_id"
            " WHERE m.role = 'assistant' AND m.tool_calls IS NOT NULL AND m.tool_calls != ''")
        for tool_calls, marca, fuente in filas:
            for crudo, por_tool_call in _llamadas(tool_calls):
                nombre = _nombre(crudo)
                total[nombre] += 1
                if marca >= desde:
                    ventana[nombre] += 1
                    origen[nombre][fuente] += 1
                    via[nombre] += por_tool_call
    finally:
        con.close()
    return {n: {"ventana": ventana[n], "total": total[n],
                "por_origen": dict(origen[n].most_common()), "via_tool_call": via[n]}
            for n in sorted(total, key=lambda n: (-ventana[n], -total[n], n))}


def _catalogo() -> list[str]:
    from lasecre.mcp_server import TOOLS
    return [t["name"] for t in TOOLS]


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="secre-uso", description=__doc__.split("\n")[0])
    p.add_argument("--db", type=Path, default=DB_POR_DEFECTO)
    p.add_argument("--dias", type=int, default=30)
    p.add_argument("--ahora", type=float, help="marca Unix del final de la ventana")
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    if not a.db.is_file():
        print(f"no encuentro el state.db: {a.db}", file=sys.stderr)
        return 1
    recuento = contar(a.db, a.dias, a.ahora)
    sin_llamadas = [n for n in _catalogo() if not recuento.get(n, {}).get("ventana")]
    if a.json:
        print(json.dumps({"dias": a.dias, "herramientas": recuento,
                          "catalogo_sin_llamadas": sin_llamadas},
                         ensure_ascii=False, indent=1, sort_keys=True))
        return 0
    print(f"Llamadas de la secre en {a.dias} días (y desde siempre)")
    for nombre, d in recuento.items():
        if not d["ventana"]:
            continue
        origen = ", ".join(f"{o} {n}" for o, n in d["por_origen"].items())
        extra = f"; {d['via_tool_call']} por tool_call" if d["via_tool_call"] else ""
        print(f"  {nombre:<32} {d['ventana']:>5}  ({origen}{extra})  total {d['total']}")
    print(f"\nDel catálogo sin llamadas en {a.dias} días ({len(sin_llamadas)}):")
    for nombre in sin_llamadas:
        print(f"  {nombre:<32} total {recuento.get(nombre, {}).get('total', 0)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
