"""CLI de los Automation Packs.

    python -m lasecre.packs comprobar <ruta_o_slug> [--sin-pruebas] [--json]
    python -m lasecre.packs listar [--json]
    python -m lasecre.packs catalogo [--escribir] [--sin-pruebas]

`comprobar` corre la fase automática del gate (las diez comprobaciones) y dice
si el pack lleva el badge `verificada` (su `sha256` coincide con
`packs/catalogo.json`). Sale con 0 si todo está en verde, 1 si algo falla y 2
si el pack no existe. `listar` enseña el catálogo contra lo instalado.
`catalogo` regenera el catálogo (el job de merge); sin `--escribir`, lo imprime.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from lasecre.packs import validador
from lasecre.packs.contrato import ManifestInvalido, leer_manifest

RAIZ = Path(__file__).resolve().parents[2]


def _ruta_pack(argumento: str, raiz: Path) -> Path | None:
    for candidata in (Path(argumento), raiz / "packs" / argumento):
        if candidata.is_dir():
            return candidata
    return None


def _comprobar(args) -> int:
    ruta = _ruta_pack(args.pack, args.raiz)
    if ruta is None:
        print(f"no encuentro el pack {args.pack!r} (ni como ruta ni en {args.raiz / 'packs'})",
              file=sys.stderr)
        return 2
    informe = validador.comprobar(ruta, ejecutar_pruebas=not args.sin_pruebas)
    if args.json:
        print(json.dumps(informe.como_dict(), ensure_ascii=False, indent=1))
        return 0 if informe.ok else 1
    print(f"{informe.slug} {informe.version} ({ruta})")
    for c in informe.comprobaciones:
        marca = "omitida" if c.omitida else ("ok" if c.ok else "FALLA")
        print(f"  {marca:<7} {c.nombre}")
        if not c.ok or c.omitida:
            for motivo in c.motivos:
                print(f"          {motivo}")
    print(f"{informe.en_verde}/{len(validador.COMPROBACIONES)} comprobaciones en verde")
    print(f"sha256 {informe.sha256}")
    if informe.revision_seguridad:
        print("pide escritura o login: revisión de seguridad obligatoria (§6.3)")
    if informe.verificada:
        print("verificada! (el sha256 coincide con packs/catalogo.json)")
    elif informe.ok:
        print(f"sin badge: {informe.estado_catalogo}"
              + (", pruebas omitidas" if informe.en_verde < len(validador.COMPROBACIONES) else ""))
    return 0 if informe.ok else 1


def _listar(args) -> int:
    raiz_packs = args.raiz / "packs"
    ruta_catalogo = raiz_packs / "catalogo.json"
    try:
        catalogo = validador.cargar_catalogo(ruta_catalogo) if ruta_catalogo.is_file() else {}
    except validador.CatalogoInvalido as exc:
        print(f"catálogo inválido: {exc}", file=sys.stderr)
        return 1
    locales = {p.name: p for p in validador.packs_locales(raiz_packs)}
    filas = []
    for slug in sorted(set(catalogo) | set(locales)):
        entrada, ruta = catalogo.get(slug), locales.get(slug)
        sha = validador.sha256_pack(ruta) if ruta else None
        version, autor = (entrada.version, entrada.autor) if entrada else ("", "")
        if ruta and not entrada:
            try:
                manifest = leer_manifest(ruta)
                version, autor = manifest.pack.version, manifest.pack.autor
            except ManifestInvalido:
                version, autor = "?", "?"
        filas.append({"slug": slug, "version": version, "autor": autor,
                      "estado": validador.estado_catalogo(sha, entrada), "sha256_local": sha,
                      "sha256_catalogo": entrada.sha256 if entrada else None})
    if args.json:
        print(json.dumps(filas, ensure_ascii=False, indent=1))
        return 0
    if not filas:
        print(f"no hay packs en {raiz_packs}")
    for f in filas:
        print(f"{f['slug']:<28} {f['version']:<9} {f['autor']:<16} {f['estado']}")
    return 0


def _catalogo(args) -> int:
    raiz_packs = args.raiz / "packs"
    catalogo = validador.generar_catalogo(raiz_packs, ejecutar_pruebas=not args.sin_pruebas)
    texto = json.dumps(catalogo, ensure_ascii=False, indent=2) + "\n"
    if args.escribir:
        (raiz_packs / "catalogo.json").write_text(texto, encoding="utf-8")
        print(f"{len(catalogo['packs'])} packs en {raiz_packs / 'catalogo.json'}")
    else:
        print(texto, end="")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m lasecre.packs",
                                     description="Automation Packs: gate local y catálogo.")
    parser.add_argument("--raiz", type=Path, default=RAIZ, help=argparse.SUPPRESS)
    sub = parser.add_subparsers(dest="orden", required=True)

    p = sub.add_parser("comprobar", help="corre la fase automática del gate sobre un pack")
    p.add_argument("pack", help="ruta del pack o su slug (packs/<slug>)")
    p.add_argument("--sin-pruebas", action="store_true", help="no corre las pruebas del pack")
    p.add_argument("--json", action="store_true")
    p.add_argument("--raiz", type=Path, default=argparse.SUPPRESS, help="raíz del repo")
    p.set_defaults(func=_comprobar)

    p = sub.add_parser("listar", help="packs del catálogo y su estado en esta caja")
    p.add_argument("--json", action="store_true")
    p.add_argument("--raiz", type=Path, default=argparse.SUPPRESS, help="raíz del repo")
    p.set_defaults(func=_listar)

    p = sub.add_parser("catalogo", help="regenera packs/catalogo.json (job de merge)")
    p.add_argument("--escribir", action="store_true")
    p.add_argument("--sin-pruebas", action="store_true")
    p.add_argument("--raiz", type=Path, default=argparse.SUPPRESS, help="raíz del repo")
    p.set_defaults(func=_catalogo)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
