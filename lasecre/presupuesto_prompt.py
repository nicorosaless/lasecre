"""Presupuesto del prefijo de `secre-core`: lo que se paga en cada llamada al modelo.

El contrato compacto (`config/secre-core/`) tiene un tope de 10–12K tokens de
prefijo, frente a los ~32K del perfil completo (docs/plan-bonsai-evals-rl.md).
Con 64K de ventana en la receta local, cada token del prefijo es un token
menos de conversación antes de compactar.

Qué se mide:

- el SOUL montado: `SOUL.md` con `persona.md` (por defecto, la plantilla de
  ejemplo) y las fichas de los módulos activos en sus huecos;
- el catálogo núcleo: las herramientas MCP de `NUCLEO`, con su nombre,
  descripción y esquema tal como las sirve `lasecre.mcp_server`;
- lo que se pase en `extra` (más fichas, un volcado de las herramientas de
  Hermes).

Las herramientas propias de Hermes (web, file, clarify…) no viven en este
repo y no se cuentan salvo que se pasen en `extra`. Por eso el núcleo tiene
que quedar muy por debajo del tope, no justo debajo.

La estimación es conservadora y sin tokenizador: 3,5 caracteres por token,
redondeando hacia arriba. El español y el JSON de los esquemas suelen dar
más caracteres por token, así que la cifra real es menor.

    python -m lasecre.presupuesto_prompt [--tope N] [--persona F] [--extra F ...]

Sale con 1 si no cabe.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

CHARS_POR_TOKEN = 3.5
TOPE_TOKENS = 12_000
OBJETIVO_TOKENS = 10_000

MARCA_PERSONA = "@PERSONA@"
MARCA_FICHAS = "@FICHAS_MODULOS@"
SIN_MODULOS = "(ningún módulo activo)"

# El catálogo del núcleo (docs/proyecto-abierto/plan.md, 2.2): memoria con
# fuentes, casos resueltos, aprobación, datos que no pasan por el modelo y
# avisos. Es también el `tools.include` de la receta local de Bonsai.
NUCLEO: tuple[str, ...] = (
    "memoria_buscar", "memoria_leer", "memoria_guardar", "memoria_olvidar",
    "casos_buscar", "casos_leer", "casos_guardar", "casos_resultado",
    "solicitar_aprobacion", "pedir_dato", "eventos_recientes", "avisos_regla",
)


def raiz_repo() -> Path:
    return Path(__file__).resolve().parent.parent


def dir_secre_core(raiz: Path | None = None) -> Path:
    return (raiz or raiz_repo()) / "config" / "secre-core"


def estimar_tokens(texto: str) -> int:
    """Tokens estimados de `texto`: caracteres / 3,5, hacia arriba."""
    return math.ceil(len(texto) / CHARS_POR_TOKEN)


def montar_soul(soul: str, persona: str, fichas: Sequence[str]) -> str:
    """El SOUL con `persona.md` y las fichas de los módulos en sus huecos."""
    if soul.count(MARCA_PERSONA) != 1 or soul.count(MARCA_FICHAS) != 1:
        raise ValueError(f"el SOUL necesita un {MARCA_PERSONA} y un {MARCA_FICHAS}")
    bloque = "\n\n".join(f.strip() for f in fichas if f.strip()) or SIN_MODULOS
    return soul.replace(MARCA_PERSONA, persona.strip()).replace(MARCA_FICHAS, bloque)


def catalogo_nucleo(nombres: Iterable[str] = NUCLEO) -> list[dict]:
    """Las herramientas MCP de `nombres`, en ese orden. KeyError si falta una."""
    from lasecre import mcp_server

    por_nombre = {t["name"]: t for t in mcp_server.TOOLS}
    return [por_nombre[n] for n in nombres]


@dataclass(frozen=True)
class Presupuesto:
    piezas: tuple[tuple[str, int], ...]
    tope: int = TOPE_TOKENS

    @property
    def total(self) -> int:
        return sum(tokens for _, tokens in self.piezas)

    @property
    def cabe(self) -> bool:
        return self.total <= self.tope

    @property
    def margen(self) -> int:
        return self.tope - self.total

    def informe(self) -> str:
        ancho = max(len(n) for n, _ in self.piezas)
        lineas = ["Prefijo de secre-core (estimado a 3,5 caracteres por token):"]
        lineas += [f"  {nombre.ljust(ancho)}  {tokens:>6}" for nombre, tokens in self.piezas]
        lineas.append(f"  {'total'.ljust(ancho)}  {self.total:>6} de {self.tope}")
        lineas.append("  cabe, margen de %d" % self.margen if self.cabe
                      else "  NO CABE: sobran %d" % -self.margen)
        return "\n".join(lineas)


def presupuesto_secre_core(raiz: Path | None = None, persona: Path | None = None,
                           fichas: Sequence[Path] = (), extra: Sequence[Path] = (),
                           nucleo: Iterable[str] = NUCLEO,
                           tope: int = TOPE_TOKENS) -> Presupuesto:
    """Mide SOUL montado + catálogo núcleo (+ `extra`) contra `tope`."""
    core = dir_secre_core(raiz)
    soul = (core / "SOUL.md").read_text(encoding="utf-8")
    texto_persona = (persona or core / "persona.ejemplo.md").read_text(encoding="utf-8")
    textos_fichas = [Path(f).read_text(encoding="utf-8") for f in fichas]
    montado = montar_soul(soul, texto_persona, textos_fichas)
    catalogo = catalogo_nucleo(nucleo)
    piezas = [
        ("SOUL.md + persona" + (f" + {len(fichas)} fichas" if fichas else ""),
         estimar_tokens(montado)),
        (f"catálogo núcleo ({len(catalogo)} herramientas MCP)",
         estimar_tokens(json.dumps(catalogo, ensure_ascii=False))),
    ]
    piezas += [(Path(e).name, estimar_tokens(Path(e).read_text(encoding="utf-8"))) for e in extra]
    return Presupuesto(tuple(piezas), tope)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m lasecre.presupuesto_prompt",
                                     description="Mide el prefijo de secre-core.")
    parser.add_argument("--tope", type=int, default=TOPE_TOKENS)
    parser.add_argument("--persona", type=Path)
    parser.add_argument("--ficha", type=Path, action="append", default=[])
    parser.add_argument("--extra", type=Path, action="append", default=[])
    args = parser.parse_args(argv)
    presupuesto = presupuesto_secre_core(persona=args.persona, fichas=args.ficha,
                                         extra=args.extra, tope=args.tope)
    print(presupuesto.informe())
    return 0 if presupuesto.cabe else 1


if __name__ == "__main__":
    sys.exit(main())


__all__ = ["CHARS_POR_TOKEN", "MARCA_FICHAS", "MARCA_PERSONA", "NUCLEO", "OBJETIVO_TOKENS",
           "Presupuesto", "TOPE_TOKENS", "catalogo_nucleo", "estimar_tokens", "main",
           "montar_soul", "presupuesto_secre_core"]
