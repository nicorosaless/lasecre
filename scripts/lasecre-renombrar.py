#!/usr/bin/env python3
"""Renombra el paquete `secretaria` a `lasecre` (docs/lasecre/plan-nucleo.md §2).

Es idempotente: pasarlo dos veces deja lo mismo que una. Una rama que fusione
`P-2612-lasecre-nucleo` lo pasa sobre sí misma para renombrar lo suyo:

    python3 scripts/lasecre-renombrar.py              # aplica
    python3 scripts/lasecre-renombrar.py --comprobar  # 1 si queda algo; no toca nada

Qué cambia:

- el paquete `secretaria/` pasa a `lasecre/` (los ficheros que sigan en
  `secretaria/` tras una fusión se mueven con `git mv`);
- los imports, `-m secretaria.x`, `secretaria.<módulo>` en textos y las rutas
  `secretaria/...`;
- el plugin de Hermes `plugin/secretaria-upc` pasa a `plugin/lasecre`, con su
  nombre en `plugin.yaml` y en `plugins.enabled`;
- las unidades `naru-gateway` y `naru-enlace` pasan a `lasecre-*`;
- el nombre del proyecto en `pyproject.toml`.

Qué no cambia: el servidor MCP `secretaria` (lo ven el modelo y los agentes de
la caja como prefijo de las herramientas), la palabra en prosa, las variables
de Python que se llaman `secretaria` y los nombres de ejecución
`secretaria-upc` (perfil de Hermes, estado, unidades de la caja de la persona), que
se mueven en el paso 3.

En Python decide el tokenizador: un `secretaria` de código solo se renombra
después de `from`/`import` o si el fichero importa el paquete con ese nombre.
Las cadenas y los comentarios pasan por las mismas reglas de texto que el
resto de ficheros.

Solo biblioteca estándar.
"""

from __future__ import annotations

import argparse
import io
import re
import subprocess
import sys
import tokenize
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
VIEJO, NUEVO = "secretaria", "lasecre"

# Este script, su test y el plan describen el renombrado: no se tocan.
EXCLUIDOS = frozenset({
    "scripts/lasecre-renombrar.py",
    "tests/test_lasecre_renombrar.py",
    "docs/lasecre/plan-nucleo.md",
    "tests/test_nucleo_sin_institucion.py",   # su DEUDA nombra rutas a propósito
    # El corte de la caja del autor pasa de lo viejo a lo nuevo: nombra lo viejo a propósito.
    "scripts/corte-lasecre",
    "tests/test_corte_lasecre.py",
    "pruebas/limpia/corte-dentro.sh",
    "docs/lasecre/corte.md",
})

MOVIMIENTOS = (
    ("plugin/secretaria-upc", "plugin/lasecre"),
    ("config/nucleo/systemd/naru-gateway.service.in", "config/nucleo/systemd/lasecre-gateway.service.in"),
    ("config/nucleo/systemd/naru-enlace.service.in", "config/nucleo/systemd/lasecre-enlace.service.in"),
)

# Ficheros en los que la cadena "secretaria" a secas es siempre el paquete
# (en el resto suele ser el nombre del servidor MCP y se deja).
CADENAS_DEL_PAQUETE = frozenset({
    "tests/test_arquitectura.py",
    "tests/test_ci_gate.py",
    "lasecre/packs/validador.py",
    "secretaria/packs/validador.py",
    "scripts/ci-gate.py",
    "evals/fase1/cli.py",
})

# Reglas que valen en cualquier texto, incluidas cadenas y comentarios de Python.
_PLUGIN = [
    (re.compile(r"\b(plugins?)/secretaria-upc\b"), r"\1/lasecre"),
    (re.compile(r"""(["']plugins?["']\s*/\s*)(["'])secretaria-upc\2"""), r"\1\2lasecre\2"),
    (re.compile(r"""\[(["'])secretaria-upc\1\]"""), r"[\1lasecre\1]"),
    (re.compile(r"\bplugin `secretaria-upc`"), "plugin `lasecre`"),
    (re.compile(r"\bnaru-(gateway|enlace)\b"), r"lasecre-\1"),
]
_POR_FICHERO = {
    "pyproject.toml": [
        (re.compile(r'^name = "secretaria-upc"$', re.M), 'name = "lasecre"'),
        (re.compile(r'^packages = \["secretaria"\]$', re.M), 'packages = ["lasecre"]'),
    ],
    "plugin/lasecre/plugin.yaml": [(re.compile(r"^name: secretaria-upc$", re.M), "name: lasecre")],
    "plugin/secretaria-upc/plugin.yaml": [(re.compile(r"^name: secretaria-upc$", re.M), "name: lasecre")],
    "scripts/install-profile.sh": [
        (re.compile(r'"\$DIR_PERFIL/plugins/\$PERFIL"'), '"$DIR_PERFIL/plugins/lasecre"'),
        (re.compile(r'"\$REPO/plugin/\$PERFIL"'), '"$REPO/plugin/lasecre"'),
    ],
}


# --- segunda pasada: lo que sale del núcleo a un módulo (plan-nucleo §3) ---------
#
# Ficheros que se mudan y sus módulos de Python. Va detrás del renombrado, así
# que una rama vieja pasa de `secretaria.atenea` a `lasecre_upc.atenea` de una vez.
MUDANZAS_DE_MODULOS = {
    "lasecre.raco.api": "lasecre_upc.raco.api",
    "lasecre.raco.ingesta": "lasecre_upc.raco.ingesta",
    "lasecre.raco.practicas": "lasecre_upc.raco.practicas",
    "lasecre.raco.inventario": "lasecre_upc.raco.inventario",
    "lasecre.raco.contexto": "lasecre_upc.raco.contexto",
    "lasecre.atenea": "lasecre_upc.atenea",
    "lasecre.vigilante_raco": "lasecre_upc.vigilante_raco",
    "lasecre.estudio": "lasecre_upc.estudio",
    "lasecre.coach": "lasecre_upc.coach",
    # Tanda 2: la máquina del navegador. Lo genérico se queda en el núcleo
    # (`lasecre.chrome`, `lasecre.credenciales`); el login y los destinos de
    # la UPC van al módulo. `lasecre.raco.ubuntu` era el Chrome con las páginas
    # de la UPC: ahora `lasecre_upc.raco.chrome` (`ChromeUbuntu` sigue como alias).
    "lasecre.raco.acceso": "lasecre_upc.raco.acceso",
    "lasecre.raco.destinos": "lasecre_upc.raco.destinos",
    "lasecre.raco.descargas": "lasecre_upc.raco.descargas",
    "lasecre.raco.ubuntu": "lasecre_upc.raco.chrome",
    "lasecre.raco.credenciales": "lasecre.credenciales",
    "lasecre.totp_local": "lasecre_upc.totp_local",
    # Tanda 3: T3 Code, módulo privado de la instancia (plan-nucleo §6.2).
    "lasecre.t3": "lasecre_t3.t3",
    "lasecre.hilos": "lasecre_t3.hilos",
    "lasecre.panorama": "lasecre_t3.panorama",
    "lasecre.panorama_t3": "lasecre_t3.panorama_t3",
    "lasecre.aviso_t3": "lasecre_t3.aviso_t3",
    "lasecre.ensayo_t3": "lasecre_t3.ensayo_t3",
    "lasecre.proyectos": "lasecre_t3.proyectos",
    "lasecre.mapa_proyectos": "lasecre_t3.mapa_proyectos",
    "lasecre.router": "lasecre_t3.router",
    "lasecre.preferencias": "lasecre_t3.preferencias",
}


def _ruta_de(modulo: str) -> str:
    paquete, _, resto = modulo.partition(".")
    base = paquete if paquete == "lasecre" else f"modulos/{paquete}"
    return f"{base}/{resto.replace('.', '/')}.py"


MUDANZAS_DE_FICHEROS = tuple((_ruta_de(v), _ruta_de(n)) for v, n in MUDANZAS_DE_MODULOS.items())


def _reglas_de_mudanza() -> list[tuple[re.Pattern, str]]:
    reglas = []
    for viejo, nuevo in MUDANZAS_DE_MODULOS.items():
        reglas.append((re.compile(rf"(?<![\w.]){re.escape(viejo)}\b"), nuevo))
        reglas.append((re.compile(rf"(?<![\w-]){re.escape(_ruta_de(viejo))}"), _ruta_de(nuevo)))
    return reglas


def _nombre_mudado(nombre: str, destino: str) -> str:
    """`ubuntu` mudado a `...chrome` -> `chrome as ubuntu` (conserva el nombre local)."""
    partes = nombre.split()
    viejo, nuevo = partes[0], destino.rsplit(".", 1)[1]
    if viejo == nuevo:
        return nombre
    local = partes[2] if len(partes) == 3 and partes[1] == "as" else viejo
    return f"{nuevo} as {local}"


_FROM_IMPORT = re.compile(r"^(?P<sangria>[ \t]*)from (?P<paquete>[\w.]+) import (?P<nombres>[^()\n#]+?)"
                          r"(?P<cola>[ \t]*(?:#.*)?)$", re.M)


def _partir_from_import(texto: str) -> str:
    """`from lasecre import a, atenea as x` -> dos líneas si alguno se ha mudado."""
    def cambiar(m: re.Match) -> str:
        paquete = m["paquete"]
        nombres = [n.strip() for n in m["nombres"].split(",") if n.strip()]
        quedan, van = [], {}
        for n in nombres:
            destino = MUDANZAS_DE_MODULOS.get(f"{paquete}.{n.split()[0]}")
            if destino:
                van.setdefault(destino.rsplit(".", 1)[0], []).append(_nombre_mudado(n, destino))
            else:
                quedan.append(n)
        if not van:
            return m.group(0)
        lineas = [f"{m['sangria']}from {paquete} import {', '.join(quedan)}{m['cola']}"] if quedan else []
        lineas += [f"{m['sangria']}from {destino} import {', '.join(ns)}"
                   + ("" if quedan else m["cola"]) for destino, ns in van.items()]
        return "\n".join(lineas)
    return _FROM_IMPORT.sub(cambiar, texto)


_FROM_IMPORT_PARENTESIS = re.compile(
    r"^(?P<sangria>[ \t]*)from (?P<paquete>[\w.]+) import \((?P<cuerpo>[^()]*)\)", re.M)


def _partir_from_import_parentesis(texto: str) -> str:
    """Lo mismo con `from lasecre import (\n    a,\n    atenea,\n)`. Si algo se muda,
    el bloque se rehace un nombre por línea (sus comentarios se pierden)."""
    def cambiar(m: re.Match) -> str:
        paquete, sangria = m["paquete"], m["sangria"]
        nombres = [n.split("#", 1)[0].strip() for l in m["cuerpo"].splitlines() for n in l.split("#", 1)[0].split(",")]
        nombres = [n for n in nombres if n]
        quedan, van = [], {}
        for n in nombres:
            destino = MUDANZAS_DE_MODULOS.get(f"{paquete}.{n.split()[0]}")
            if destino:
                van.setdefault(destino.rsplit(".", 1)[0], []).append(_nombre_mudado(n, destino))
            else:
                quedan.append(n)
        if not van:
            return m.group(0)
        lineas = []
        if quedan:
            lineas.append(f"{sangria}from {paquete} import (")
            lineas += [f"{sangria}    {n}," for n in quedan]
            lineas.append(f"{sangria})")
        lineas += [f"{sangria}from {destino} import {', '.join(ns)}" for destino, ns in van.items()]
        return "\n".join(lineas)
    return _FROM_IMPORT_PARENTESIS.sub(cambiar, texto)


def mudar_texto(texto: str) -> str:
    return _aplicar(_partir_from_import_parentesis(_partir_from_import(texto)), _reglas_de_mudanza())


def _git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=RAIZ, check=True, capture_output=True, text=True).stdout


def modulos() -> frozenset[str]:
    """Los nombres de primer nivel del paquete, esté donde esté."""
    nombres: set[str] = set()
    for carpeta in (RAIZ / NUEVO, RAIZ / VIEJO):
        if not carpeta.is_dir():
            continue
        for hijo in carpeta.iterdir():
            if hijo.suffix == ".py":
                nombres.add(hijo.stem)
            elif hijo.is_dir() and hijo.name != "__pycache__":
                nombres.add(hijo.name)
    return frozenset(nombres)


def reglas_de_texto(mods: frozenset[str]) -> list[tuple[re.Pattern, str]]:
    alternativa = "|".join(sorted(map(re.escape, mods), key=len, reverse=True)) or r"(?!)"
    return [
        (re.compile(r"\b(from|import)(\s+)secretaria\b(?![-\w])"), r"\1\2lasecre"),
        (re.compile(rf"(?<![\w-])secretaria\.(?=(?:{alternativa})\b)"), "lasecre."),
        (re.compile(r"(?<![\w-])secretaria/"), "lasecre/"),
        *_PLUGIN,
    ]


def _aplicar(texto: str, reglas) -> str:
    for patron, cambio in reglas:
        texto = patron.sub(cambio, texto)
    return texto


def es_python(ruta: Path, texto: str) -> bool:
    if ruta.suffix == ".py":
        return True
    if ruta.suffix:
        return False
    primera = texto.split("\n", 1)[0]
    return primera.startswith("#!") and "python" in primera


def _importa_el_paquete(fuente: str) -> bool:
    """¿El fichero liga el nombre `secretaria` al paquete (`import secretaria[.x]` sin `as`)?"""
    return re.search(r"^\s*import\s+(?:[\w.]+(?:\s+as\s+\w+)?\s*,\s*)*secretaria(?:\.\w+)*(?![\w.])(?!\s+as\b)",
                     fuente, re.M) is not None


_FSTRING_START = getattr(tokenize, "FSTRING_START", None)
_FSTRING_END = getattr(tokenize, "FSTRING_END", None)


def _tokens(fuente: str) -> list[tokenize.TokenInfo]:
    """Los tokens, con cada f-string como un solo STRING, como en Python 3.11.

    Desde 3.12 el tokenizador parte las f-strings; aquí se vuelven a juntar para
    que el resultado no dependa de la versión de Python que corra el script."""
    crudos = list(tokenize.generate_tokens(io.StringIO(fuente).readline))
    if _FSTRING_START is None:
        return crudos
    lineas = fuente.splitlines(keepends=True)
    salida, profundidad, inicio = [], 0, None
    for tok in crudos:
        if tok.type == _FSTRING_START:
            if profundidad == 0:
                inicio = tok
            profundidad += 1
            continue
        if profundidad:
            if tok.type == _FSTRING_END:
                profundidad -= 1
                if profundidad == 0:
                    (fl, fc), (tl, tc) = inicio.start, tok.end
                    if fl == tl:
                        texto = lineas[fl - 1][fc:tc]
                    else:
                        texto = lineas[fl - 1][fc:] + "".join(lineas[fl:tl - 1]) + lineas[tl - 1][:tc]
                    salida.append(tokenize.TokenInfo(tokenize.STRING, texto, inicio.start, tok.end, inicio.line))
            continue
        salida.append(tok)
    return salida


def renombrar_python(fuente: str, rel: str, reglas) -> str:
    """Renombra por tokens. Si el fichero no se deja tokenizar, solo texto seguro."""
    try:
        tokens = _tokens(fuente)
    except (tokenize.TokenError, IndentationError, SyntaxError):
        return _aplicar(fuente, reglas[:1] + reglas[2:])  # sin la regla de punto
    liga = _importa_el_paquete(fuente)
    cadenas_del_paquete = rel in CADENAS_DEL_PAQUETE
    lineas = fuente.splitlines(keepends=True)
    cambios: list[tuple[int, int, int, int, str]] = []
    # `import a, b` (se renombra cada raíz) o `from a import b` (solo `a`).
    sentencia = None
    previo = antepenultimo = None
    for tok in tokens:
        if tok.type in (tokenize.NEWLINE, tokenize.ENDMARKER) or tok.string == ";":
            sentencia = None
        if tok.type == tokenize.NAME and tok.string in ("import", "from") and sentencia is None and (
                previo is None or previo.type in (tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT)
                or previo.string in (";", ":")):
            sentencia = tok.string
        nuevo = None
        if tok.type == tokenize.NAME and tok.string == VIEJO:
            anterior = previo.string if previo is not None else ""
            if sentencia == "from":
                raiz = anterior == "from"
            elif sentencia == "import":
                raiz = anterior in ("import", ",")
            else:
                raiz = liga and anterior != "."
            if raiz:
                nuevo = NUEVO
        elif tok.type == tokenize.STRING:
            valor = tok.string
            if valor in ('"secretaria"', "'secretaria'") and (
                    cadenas_del_paquete or (previo is not None and previo.string == "/")):
                nuevo = valor.replace(VIEJO, NUEVO)
            elif valor in ('"secretaria-upc"', "'secretaria-upc'") and previo is not None \
                    and previo.string == "/" and antepenultimo is not None \
                    and antepenultimo.string.strip("'\"") in ("plugin", "plugins"):
                nuevo = valor.replace("secretaria-upc", NUEVO)  # RAIZ / "plugin" / "secretaria-upc"
            else:
                otro = _aplicar(valor, reglas)
                nuevo = otro if otro != valor else None
        elif tok.type == tokenize.COMMENT:
            otro = _aplicar(tok.string, reglas)
            nuevo = otro if otro != tok.string else None
        if nuevo is not None:
            cambios.append((*tok.start, *tok.end, nuevo))
        if tok.type not in (tokenize.COMMENT, tokenize.NL):
            antepenultimo, previo = previo, tok
    if not cambios:
        return fuente
    # De atrás adelante para que las columnas sigan valiendo.
    for (fl, fc, tl, tc, nuevo) in sorted(cambios, reverse=True):
        if fl == tl:
            linea = lineas[fl - 1]
            lineas[fl - 1] = linea[:fc] + nuevo + linea[tc:]
        else:  # cadena de varias líneas
            cabeza = lineas[fl - 1][:fc]
            cola = lineas[tl - 1][tc:]
            lineas[fl - 1:tl] = [cabeza + nuevo + cola]
    return "".join(lineas)


def renombrar_texto(texto: str, rel: str, ruta: Path, reglas) -> str:
    if es_python(ruta, texto):
        nuevo = renombrar_python(texto, rel, reglas)
    else:
        nuevo = _aplicar(texto, reglas)
    return mudar_texto(_aplicar(nuevo, _POR_FICHERO.get(rel, [])))


def movimientos_pendientes() -> list[tuple[str, str]]:
    """(origen, destino) de lo que aún está en su sitio viejo, fichero a fichero."""
    pendientes = []
    versionados = _git("ls-files", "-z").split("\0")
    for viejo, nuevo in ((VIEJO, NUEVO), *MOVIMIENTOS):
        for f in versionados:
            if f == viejo or f.startswith(viejo + "/"):
                pendientes.append((f, nuevo + f[len(viejo):]))
    return pendientes


def mudanzas_pendientes() -> list[tuple[str, str]]:
    """Ficheros de `MUDANZAS_DE_FICHEROS` que siguen en su sitio viejo (también
    con el nombre de antes del renombrado, `secretaria/...`)."""
    versionados = set(_git("ls-files", "-z").split("\0"))
    pendientes = []
    for viejo, nuevo in MUDANZAS_DE_FICHEROS:
        for origen in (viejo, VIEJO + viejo[len(NUEVO):]):
            if origen in versionados:
                pendientes.append((origen, nuevo))
    return pendientes


def ficheros() -> list[str]:
    salida = _git("ls-files", "-z")
    return [f for f in salida.split("\0") if f and f not in EXCLUIDOS]


def _leer(ruta: Path) -> str | None:
    try:
        datos = ruta.read_bytes()
    except (FileNotFoundError, IsADirectoryError):
        return None
    if b"\0" in datos[:8192]:
        return None
    try:
        return datos.decode("utf-8")
    except UnicodeDecodeError:
        return None


def correr(comprobar: bool) -> int:
    pendientes = movimientos_pendientes() + mudanzas_pendientes()
    if comprobar:
        for origen, destino in pendientes:
            print(f"sin mover: {origen} -> {destino}")
    else:
        for origen, destino in pendientes:
            if (RAIZ / destino).exists():
                print(f"error: {destino} ya existe; mueve {origen} a mano", file=sys.stderr)
                return 2
            (RAIZ / destino).parent.mkdir(parents=True, exist_ok=True)
            _git("mv", origen, destino)
        # Lo que queda del paquete viejo: solo cachés de bytecode sin versionar.
        for viejo in (RAIZ / VIEJO, RAIZ / "plugin/secretaria-upc"):
            if viejo.is_dir() and not _git("ls-files", "--", str(viejo.relative_to(RAIZ))).strip():
                for cache in sorted(viejo.rglob("__pycache__"), reverse=True):
                    for f in cache.iterdir():
                        f.unlink()
                    cache.rmdir()
                for d in sorted((p for p in viejo.rglob("*") if p.is_dir()), reverse=True):
                    if not any(d.iterdir()):
                        d.rmdir()
                if not any(viejo.iterdir()):
                    viejo.rmdir()

    mudados = {m.rsplit(".", 1)[1] for m in MUDANZAS_DE_MODULOS if m.count(".") == 1}
    reglas = reglas_de_texto(modulos() | mudados)
    tocados = []
    for rel in ficheros():
        ruta = RAIZ / rel
        texto = _leer(ruta)
        if texto is None:
            continue
        nuevo = renombrar_texto(texto, rel, ruta, reglas)
        if nuevo != texto:
            tocados.append(rel)
            if not comprobar:
                ruta.write_text(nuevo, encoding="utf-8")
    if comprobar:
        for rel in tocados:
            print(f"por renombrar: {rel}")
        quedan = bool(pendientes or tocados)
        print("queda algo por renombrar" if quedan else "nada por renombrar")
        return 1 if quedan else 0
    print(f"movidos {len(pendientes)} ficheros, reescritos {len(tocados)}")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    p.add_argument("--comprobar", action="store_true",
                   help="no toca nada; sale con 1 si queda algo por renombrar")
    a = p.parse_args(argv)
    return correr(a.comprobar)


if __name__ == "__main__":
    sys.exit(main())
