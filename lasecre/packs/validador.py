"""Fase automática del gate de PR de un Automation Pack (§6.1 del contrato).

Diez comprobaciones, en este orden; un fallo no impide correr las demás:

1. `manifiesto`: `manifest.toml` existe y es TOML (`tomllib`).
2. `esquema`: cumple §3 (`contrato.Manifest`) y `slug` es el nombre de la carpeta.
3. `estructura`: `vigilante.py` con `class Vigilante`, `README.md`, `tests/` con
   `test_*.py`, `verificador.py` con `class Verificador` si se declara, y ni un enlace simbólico.
4. `codigo_prohibido`: análisis AST de todo `*.py` del pack: `eval`, `exec`,
   `compile`, `__import__`, `subprocess`, `os.system`/`popen`/`exec*`, `socket`,
   `urllib`, `http.client`, `ssl`, `pty`, `ctypes`, `pickle`, `marshal`,
   `importlib`, `open` fuera de `tests/`, `getattr` con nombre no literal y los
   atributos de escape (`__subclasses__`, `__globals__`…). La red solo llega por
   el cliente inyectado (`Contexto.clientes`).
5. `importaciones`: solo biblioteca estándar sin red ni procesos, el SDK
   (`lasecre.packs`, `lasecre.eventos`) y, en `tests/`, `pytest` y
   `pathlib`. Los packs propios (`packs_propios()`, de los módulos) pueden usar `lasecre.*` y el paquete de su módulo.
6. `permisos`: todo dominio literal del código está en `red_dominios` y es
   `https`; con `solo_lectura_api`, ni `.post/.put/.patch/.delete` ni `llamar`
   con funciones que no sean `*_get_*`; en community, `sin_login = true`, sin
   secretos `otp` ni urgencia `critica`.
7. `sin_secretos`: ni tokens, ni claves privadas, ni correos fuera de
   `example.org`, ni DNI/NIE, teléfonos o IBAN en todo el árbol. El motivo dice
   dónde, nunca el valor.
8. `sin_emojis`: en `nombre`, `descripcion` y los textos del código.
9. `tests_hermeticos`: están las diez pruebas obligatorias de §5.
10. `pruebas`: las del pack, en verde, en otro proceso con los sockets cortados
    y el entorno vacío.

`sha256_pack` es el hash determinista del árbol del pack (sin cachés), el que
guarda `packs/catalogo.json` y da el badge `verificada`.
"""

from __future__ import annotations

import ast
import contextlib
import hashlib
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterator, Mapping

import lasecre
from lasecre.util.lectura import es_funcion_de_lectura as es_lectura
from lasecre.packs.contrato import Manifest, ManifestInvalido

COMPROBACIONES = ("manifiesto", "esquema", "estructura", "codigo_prohibido", "importaciones",
                  "permisos", "sin_secretos", "sin_emojis", "tests_hermeticos", "pruebas")

# Packs que viven en este repo y envuelven módulos de `lasecre/`. Un PR
# community no puede tocar esta lista: toca otra carpeta y no es un PR de pack.
# Los packs propios los declaran los módulos (`Modulo.packs`): pueden importar su paquete.
def packs_propios() -> frozenset[str]:
    from lasecre import modulo

    return modulo.union("packs")

PRUEBAS_OBLIGATORIAS = (
    "extrae_del_formato_real", "no_inventa_fechas", "primera_pasada_no_inunda", "idempotente",
    "un_cambio_por_clave", "sin_sesion", "fuente_caida_conserva", "eventos_declarados",
    "verificador_hecho_con_evidencia", "sin_secretos_en_salida")

STDLIB_PERMITIDA = frozenset({
    "__future__", "abc", "base64", "binascii", "bisect", "calendar", "collections",
    "contextlib", "copy", "dataclasses", "datetime", "decimal", "difflib", "enum", "fractions",
    "functools", "hashlib", "heapq", "html", "itertools", "json", "math", "numbers", "operator",
    "re", "statistics", "string", "textwrap", "typing", "unicodedata", "zoneinfo"})
SOLO_EN_TESTS = frozenset({"pytest", "pathlib"})
SDK = ("lasecre.packs", "lasecre.eventos")

MODULOS_PROHIBIDOS = frozenset({
    "subprocess", "socket", "urllib", "http", "ssl", "pty", "ctypes", "pickle", "marshal",
    "importlib", "multiprocessing", "asyncio", "ftplib", "smtplib", "poplib", "imaplib",
    "telnetlib", "xmlrpc", "socketserver", "requests", "httpx", "shelve", "dbm", "cffi"})
NOMBRES_PROHIBIDOS = frozenset({"eval", "exec", "compile", "__import__", "__builtins__",
                                "breakpoint", "globals"})
ATRIBUTOS_ESCAPE = frozenset({"__subclasses__", "__globals__", "__builtins__", "__code__",
                              "__closure__", "__base__", "__bases__", "__mro__",
                              "__getattribute__", "__loader__", "__spec__"})
_OS_PELIGROSO = re.compile(r"^(system|popen|exec\w*|spawn\w*|fork\w*|kill\w*|posix_spawn\w*)$")
METODOS_ESCRITURA = frozenset({"post", "put", "patch", "delete", "request"})
CACHES = frozenset({"__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache"})

_URL = re.compile(r"\b([a-zA-Z][a-zA-Z0-9+.-]*)://([^/\s'\"?#:@]+)")
_EMOJI = re.compile("[\U0001F000-\U0001FAFF☀-➿⬀-⯿‼⁉️]")
_SECRETOS = (
    ("clave privada", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,}|"
                         r"sk-[A-Za-z0-9_-]{20,}|xox[abprs]-[A-Za-z0-9-]{10,}|AKIA[0-9A-Z]{16}|"
                         r"AIza[0-9A-Za-z_-]{35})")),
    ("token", re.compile(r"\b[0-9a-fA-F]{32,}\b")),
    ("token", re.compile(r"(?i)(?:token|secret|password|passwd|api[_-]?key)[\"']?[ \t]*[:=][ \t]*"
                         r"[\"']?(?!<redactado>)[A-Za-z0-9_\-./+]{16,}")),
    ("correo", re.compile(r"[A-Za-z0-9._%+-]+@((?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,})")),
    ("DNI", re.compile(r"\b(?:\d{8}|[XYZ]\d{7})[A-HJ-NP-TV-Z]\b")),
    ("teléfono", re.compile(r"(?<![\w.+])(?:\+34[ \t-]?)?[6789]\d{2}[ \t-]?\d{3}[ \t-]?\d{3}(?!\w)")),
    ("IBAN", re.compile(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){3,7}(?: ?[A-Z0-9]{1,3})?\b")),
)


class CatalogoInvalido(ValueError):
    """`packs/catalogo.json` no tiene el formato esperado."""


class RedCortada(RuntimeError):
    """Una prueba de pack intentó abrir red."""


@dataclass(frozen=True)
class Comprobacion:
    nombre: str
    ok: bool
    motivos: tuple[str, ...] = ()
    omitida: bool = False


@dataclass(frozen=True)
class EntradaCatalogo:
    slug: str
    nombre: str
    version: str
    autor: str
    categoria: str
    permisos: dict
    sha256: str
    verificada: bool
    extra: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Informe:
    ruta: Path
    slug: str
    version: str
    comprobaciones: tuple[Comprobacion, ...]
    sha256: str
    estado_catalogo: str
    revision_seguridad: bool

    @property
    def ok(self) -> bool:
        return all(c.ok for c in self.comprobaciones)

    @property
    def en_verde(self) -> int:
        return sum(1 for c in self.comprobaciones if c.ok and not c.omitida)

    @property
    def verificada(self) -> bool:
        return self.ok and self.en_verde == len(COMPROBACIONES) and self.estado_catalogo == "verificada"

    def como_dict(self) -> dict:
        return {"slug": self.slug, "version": self.version, "ruta": str(self.ruta), "ok": self.ok,
                "verificada": self.verificada, "sha256": self.sha256,
                "estado_catalogo": self.estado_catalogo,
                "revision_seguridad": self.revision_seguridad,
                "comprobaciones": [{"nombre": c.nombre, "ok": c.ok, "omitida": c.omitida,
                                    "motivos": list(c.motivos)} for c in self.comprobaciones]}


# --- ficheros del pack ---------------------------------------------------------------------


def _ignorado(relativa: Path) -> bool:
    return (any(parte in CACHES for parte in relativa.parts)
            or relativa.suffix in (".pyc", ".pyo") or relativa.name == ".DS_Store")


def ficheros(ruta: Path) -> list[Path]:
    """Los ficheros del pack, ordenados y sin cachés (los enlaces simbólicos, también)."""
    ruta = Path(ruta)
    return sorted((p for p in ruta.rglob("*")
                   if (p.is_symlink() or p.is_file()) and not _ignorado(p.relative_to(ruta))),
                  key=lambda p: p.relative_to(ruta).as_posix())


def sha256_pack(ruta: Path | str) -> str:
    """Hash del árbol: una línea `<sha256 del contenido>  <ruta relativa>` por
    fichero, en orden. Cambia si cambia un byte o un nombre; no si cambian cachés."""
    ruta = Path(ruta)
    total = hashlib.sha256()
    for fichero in ficheros(ruta):
        contenido = (b"enlace:" + os.readlink(fichero).encode() if fichero.is_symlink()
                     else fichero.read_bytes())
        total.update(f"{hashlib.sha256(contenido).hexdigest()}  "
                     f"{fichero.relative_to(ruta).as_posix()}\n".encode())
    return total.hexdigest()


def _en_tests(relativa: str) -> bool:
    return relativa.split("/", 1)[0] == "tests"


def _python(ruta: Path) -> list[tuple[str, ast.Module | None, str]]:
    """(ruta relativa, árbol o None, error de sintaxis) de cada `.py`."""
    salida = []
    for fichero in ficheros(ruta):
        if fichero.suffix != ".py" or fichero.is_symlink():
            continue
        relativa = fichero.relative_to(ruta).as_posix()
        try:
            salida.append((relativa, ast.parse(fichero.read_text(encoding="utf-8")), ""))
        except (SyntaxError, UnicodeDecodeError, ValueError) as exc:
            salida.append((relativa, None, f"{relativa}: no se puede analizar ({type(exc).__name__})"))
    return salida


def _nombre_atributo(nodo: ast.AST) -> str:
    """`os.path.join` → "os.path.join"; "" si no es una cadena de nombres."""
    partes = []
    while isinstance(nodo, ast.Attribute):
        partes.append(nodo.attr)
        nodo = nodo.value
    if isinstance(nodo, ast.Name):
        partes.append(nodo.id)
        return ".".join(reversed(partes))
    return ""


def _importados(arbol: ast.Module) -> Iterator[tuple[int, str]]:
    """(línea, módulo completo) de cada importación; `from a import b` da `a.b`."""
    for nodo in ast.walk(arbol):
        if isinstance(nodo, ast.Import):
            for alias in nodo.names:
                yield nodo.lineno, alias.name
        elif isinstance(nodo, ast.ImportFrom):
            if nodo.level:
                yield nodo.lineno, "." * nodo.level + (nodo.module or "")
                continue
            for alias in nodo.names:
                yield nodo.lineno, f"{nodo.module}.{alias.name}"


# --- las comprobaciones -------------------------------------------------------------------


def _manifiesto(ruta: Path) -> tuple[Comprobacion, dict | None]:
    fichero = ruta / "manifest.toml"
    if not fichero.is_file():
        return Comprobacion("manifiesto", False, ("falta manifest.toml",)), None
    try:
        datos = tomllib.loads(fichero.read_text(encoding="utf-8"))
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as exc:
        return Comprobacion("manifiesto", False, (f"manifest.toml no es TOML válido: {exc}",)), None
    return Comprobacion("manifiesto", True), datos


def _esquema(ruta: Path, datos: dict | None) -> tuple[Comprobacion, Manifest | None]:
    if datos is None:
        return Comprobacion("esquema", False, ("sin manifiesto legible no hay esquema",)), None
    try:
        manifest = Manifest.desde_dict(datos)
    except ManifestInvalido as exc:
        return Comprobacion("esquema", False, tuple(exc.errores)), None
    if manifest.slug != ruta.name:
        return Comprobacion("esquema", False, (
            f"pack.slug ({manifest.slug}) no coincide con la carpeta ({ruta.name})",)), manifest
    return Comprobacion("esquema", True), manifest


def _define_clase(fichero: Path, clase: str) -> bool:
    try:
        arbol = ast.parse(fichero.read_text(encoding="utf-8"))
    except (OSError, SyntaxError, UnicodeDecodeError, ValueError):
        return False
    return any(isinstance(n, ast.ClassDef) and n.name == clase for n in arbol.body)


def _estructura(ruta: Path, manifest: Manifest | None) -> Comprobacion:
    motivos = []
    if not (ruta / "vigilante.py").is_file():
        motivos.append("falta vigilante.py")
    elif not _define_clase(ruta / "vigilante.py", "Vigilante"):
        motivos.append("vigilante.py no define class Vigilante")
    readme = ruta / "README.md"
    if not readme.is_file() or not readme.read_text(encoding="utf-8", errors="replace").strip():
        motivos.append("falta README.md (qué hace, qué lee, qué no lee y cómo probarlo)")
    if not list((ruta / "tests").glob("test_*.py")):
        motivos.append("falta tests/ con al menos un test_*.py")
    hay_verificador = (ruta / "verificador.py").is_file()
    if manifest is not None and manifest.verificador is not None and not hay_verificador:
        motivos.append("el manifiesto declara [verificador] y falta verificador.py")
    if hay_verificador and not _define_clase(ruta / "verificador.py", "Verificador"):
        motivos.append("verificador.py no define class Verificador")
    for fichero in ficheros(ruta):
        if fichero.is_symlink():
            motivos.append(f"{fichero.relative_to(ruta).as_posix()}: enlace simbólico no permitido")
    return Comprobacion("estructura", not motivos, tuple(motivos))


def _codigo_prohibido(fuentes) -> Comprobacion:
    motivos = []
    for relativa, arbol, error in fuentes:
        if arbol is None:
            motivos.append(error)
            continue
        tests = _en_tests(relativa)

        def apunta(nodo, texto):
            motivos.append(f"{relativa}:{nodo.lineno}: {texto}")

        for linea, modulo in _importados(arbol):
            raiz = modulo.lstrip(".").split(".", 1)[0]
            if raiz in MODULOS_PROHIBIDOS:
                motivos.append(f"{relativa}:{linea}: importa {modulo} (red, procesos o carga de código)")
            elif raiz == "os" and _OS_PELIGROSO.match(modulo.rsplit(".", 1)[-1]):
                motivos.append(f"{relativa}:{linea}: importa {modulo}")
        for nodo in ast.walk(arbol):
            if isinstance(nodo, ast.Name) and nodo.id in NOMBRES_PROHIBIDOS:
                apunta(nodo, f"usa {nodo.id}")
            elif isinstance(nodo, ast.Name) and nodo.id == "open" and not tests:
                apunta(nodo, "usa open fuera de tests/ (el estado lo guarda el runtime)")
            elif isinstance(nodo, ast.Attribute):
                if nodo.attr in ATRIBUTOS_ESCAPE:
                    apunta(nodo, f"usa .{nodo.attr}")
                nombre = _nombre_atributo(nodo)
                if nombre.startswith("os.") and _OS_PELIGROSO.match(nodo.attr):
                    apunta(nodo, f"usa {nombre}")
            elif (isinstance(nodo, ast.Call) and isinstance(nodo.func, ast.Name)
                  and nodo.func.id in ("getattr", "setattr", "delattr")):
                nombre = nodo.args[1] if len(nodo.args) > 1 else None
                if not (isinstance(nombre, ast.Constant) and isinstance(nombre.value, str)):
                    apunta(nodo, f"{nodo.func.id} con nombre no literal")
    return Comprobacion("codigo_prohibido", not motivos, tuple(dict.fromkeys(motivos)))


def _importacion_permitida(modulo: str, *, tests: bool, propio: bool) -> bool:
    if modulo.startswith("."):
        return False
    raiz = modulo.split(".", 1)[0]
    if raiz in STDLIB_PERMITIDA or (tests and raiz in SOLO_EN_TESTS):
        return True
    if raiz == "lasecre":
        return propio or any(modulo == s or modulo.startswith(s + ".") for s in SDK)
    if raiz.startswith("lasecre_"):   # el paquete de un módulo (`modulos/lasecre_<x>`): solo los propios
        return propio
    return False


def _importaciones(fuentes, *, propio: bool) -> Comprobacion:
    motivos = []
    for relativa, arbol, _ in fuentes:
        if arbol is None:
            continue
        for linea, modulo in _importados(arbol):
            if not _importacion_permitida(modulo, tests=_en_tests(relativa), propio=propio):
                motivos.append(f"{relativa}:{linea}: {modulo} no está entre las importaciones permitidas")
    return Comprobacion("importaciones", not motivos, tuple(motivos))


def _textos(arbol: ast.Module) -> Iterator[tuple[int, str]]:
    for nodo in ast.walk(arbol):
        if isinstance(nodo, ast.Constant) and isinstance(nodo.value, str):
            yield nodo.lineno, nodo.value


def _permisos(fuentes, manifest: Manifest | None, *, propio: bool) -> Comprobacion:
    if manifest is None:
        return Comprobacion("permisos", False, ("sin manifiesto válido no se pueden contrastar",))
    permisos = manifest.permisos
    motivos = []
    if not propio:
        if not permisos.sin_login:
            motivos.append("permisos.sin_login = false no se acepta en packs community (v1)")
        for secreto in manifest.secretos:
            if secreto.campo == "otp":
                motivos.append(f"secreto {secreto.nombre}: campo otp no se acepta en packs community")
        for clase in manifest.emite:
            if clase.urgencia_max == "critica":
                motivos.append(f"emite {clase.clase}: urgencia critica solo en packs propios")
    for relativa, arbol, _ in fuentes:
        if arbol is None or _en_tests(relativa):
            continue
        for linea, texto in _textos(arbol):
            for esquema, host in _URL.findall(texto):
                if esquema.lower() != "https":
                    motivos.append(f"{relativa}:{linea}: {esquema}:// no permitido; solo https")
                elif host.lower() not in permisos.red_dominios:
                    motivos.append(f"{relativa}:{linea}: {host} no está en red_dominios")
        if not permisos.solo_lectura_api:
            continue
        for nodo in ast.walk(arbol):
            if not isinstance(nodo, ast.Call) or not isinstance(nodo.func, ast.Attribute):
                continue
            if nodo.func.attr in METODOS_ESCRITURA:
                motivos.append(f"{relativa}:{nodo.lineno}: .{nodo.func.attr}( con solo_lectura_api")
            elif nodo.func.attr == "llamar" and nodo.args:
                funcion = nodo.args[0]
                if isinstance(funcion, ast.Constant) and isinstance(funcion.value, str):
                    if not es_lectura(funcion.value):
                        motivos.append(f"{relativa}:{nodo.lineno}: llamar({funcion.value!r}) "
                                       "no es una función de lectura")
    return Comprobacion("permisos", not motivos, tuple(dict.fromkeys(motivos)))


def _sin_secretos(ruta: Path) -> Comprobacion:
    motivos = []
    for fichero in ficheros(ruta):
        if fichero.is_symlink():
            continue
        relativa = fichero.relative_to(ruta).as_posix()
        try:
            texto = fichero.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            motivos.append(f"{relativa}: binario; un pack solo lleva texto")
            continue
        for numero, linea in enumerate(texto.splitlines(), 1):
            for tipo, patron in _SECRETOS:
                for m in patron.finditer(linea):
                    if tipo == "correo" and m.group(1).lower() == "example.org":
                        continue   # anonimizado: persona-a@example.org
                    if tipo == "DNI" and set(m.group(0)[:-1]) <= set("XYZ0"):
                        continue   # anonimizado: ceros
                    motivos.append(f"{relativa}:{numero}: posible {tipo}")
    return Comprobacion("sin_secretos", not motivos, tuple(dict.fromkeys(motivos)))


def _sin_emojis(fuentes, manifest: Manifest | None) -> Comprobacion:
    motivos = []
    if manifest is not None:
        for campo in ("nombre", "descripcion"):
            if _EMOJI.search(getattr(manifest.pack, campo)):
                motivos.append(f"pack.{campo} lleva emojis")
    for relativa, arbol, _ in fuentes:
        if arbol is None or _en_tests(relativa):
            continue
        for linea, texto in _textos(arbol):
            if _EMOJI.search(texto):
                motivos.append(f"{relativa}:{linea}: texto con emojis")
    return Comprobacion("sin_emojis", not motivos, tuple(dict.fromkeys(motivos)))


def _tests_hermeticos(fuentes) -> Comprobacion:
    nombres = set()
    for relativa, arbol, _ in fuentes:
        if arbol is None or not _en_tests(relativa):
            continue
        nombres |= {n.name for n in ast.walk(arbol)
                    if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                    and n.name.startswith("test_")}
    faltan = [p for p in PRUEBAS_OBLIGATORIAS
              if not any(n == f"test_{p}" or n.startswith(f"test_{p}_") for n in nombres)]
    return Comprobacion("tests_hermeticos", not faltan,
                        tuple(f"falta la prueba obligatoria test_{p}" for p in faltan))


# --- correr las pruebas con la red cortada --------------------------------------------------


@contextlib.contextmanager
def red_cortada() -> Iterator[None]:
    """Mientras dura, abrir un socket o resolver un nombre lanza `RedCortada`."""

    def cortado(*_args, **_kwargs):
        raise RedCortada("las pruebas de un pack no tienen red")

    nombres = ("socket", "create_connection", "getaddrinfo", "gethostbyname", "socketpair",
               "create_server")
    originales = {n: getattr(socket, n) for n in nombres if hasattr(socket, n)}
    try:
        for nombre in originales:
            setattr(socket, nombre, cortado)
        yield
    finally:
        for nombre, original in originales.items():
            setattr(socket, nombre, original)


_PILA_RED = contextlib.ExitStack()


def pytest_configure(config) -> None:  # plugin del gate: `-p lasecre.packs.validador`
    _PILA_RED.enter_context(red_cortada())


def pytest_unconfigure(config) -> None:
    _PILA_RED.close()


def _pruebas(ruta: Path, ejecutar: bool) -> Comprobacion:
    if not ejecutar:
        return Comprobacion("pruebas", True, ("omitida (--sin-pruebas)",), omitida=True)
    if not (ruta / "tests").is_dir():
        return Comprobacion("pruebas", False, ("no hay tests/",))
    raiz_repo = str(Path(lasecre.__file__).resolve().parent.parent)
    with tempfile.TemporaryDirectory(prefix="gate-pack-") as casa:
        rutas_python = os.pathsep.join((raiz_repo, str(Path(raiz_repo) / "modulos")))
        entorno = {"PATH": os.defpath, "PYTHONPATH": rutas_python, "HOME": casa, "TMPDIR": casa,
                   "LANG": "C.UTF-8", "TZ": "UTC", "PYTHONDONTWRITEBYTECODE": "1"}
        orden = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
                 "-p", "lasecre.packs.validador", "-c", os.devnull, "--rootdir", str(ruta),
                 str(ruta / "tests")]
        try:
            hecho = subprocess.run(orden, cwd=casa, env=entorno, capture_output=True, text=True,
                                   timeout=300, check=False)
        except subprocess.TimeoutExpired:
            return Comprobacion("pruebas", False, ("las pruebas pasan de 300 s",))
    lineas = [l for l in hecho.stdout.splitlines() if l.strip()]
    resumen = lineas[-1] if lineas else (hecho.stderr.strip().splitlines() or ["sin salida"])[-1]
    if hecho.returncode == 0:
        return Comprobacion("pruebas", True, (resumen.strip("= "),))
    fallidas = [l.split(" - ", 1)[0] for l in lineas if l.startswith(("FAILED ", "ERROR "))]
    if hecho.returncode == 5:
        fallidas = ["no se ha recogido ninguna prueba"]
    return Comprobacion("pruebas", False, tuple(fallidas or [resumen.strip("= ")]))


# --- catálogo ---------------------------------------------------------------------------------


_CAMPOS_CATALOGO = {"slug": str, "nombre": str, "version": str, "autor": str, "categoria": str,
                    "permisos": dict, "sha256": str, "verificada": bool}
_SHA = re.compile(r"^[0-9a-f]{64}$")


def entrada_catalogo(manifest: Manifest, sha256: str, *, verificada: bool = True) -> dict:
    pack = manifest.pack
    return {"slug": pack.slug, "nombre": pack.nombre, "version": pack.version, "autor": pack.autor,
            "licencia": pack.licencia, "categoria": pack.categoria, "descripcion": pack.descripcion,
            "permisos": manifest.permisos.como_dict(), "sha256": sha256, "verificada": verificada}


def leer_catalogo(datos: object) -> dict[str, EntradaCatalogo]:
    if not isinstance(datos, Mapping) or datos.get("version") != 1 or not isinstance(
            datos.get("packs"), list):
        raise CatalogoInvalido("el catálogo es {\"version\": 1, \"packs\": [...]}")
    entradas: dict[str, EntradaCatalogo] = {}
    for i, crudo in enumerate(datos["packs"]):
        if not isinstance(crudo, Mapping):
            raise CatalogoInvalido(f"packs[{i}] no es un objeto")
        for campo, tipo in _CAMPOS_CATALOGO.items():
            if not isinstance(crudo.get(campo), tipo):
                raise CatalogoInvalido(f"packs[{i}].{campo} falta o no es {tipo.__name__}")
        if not _SHA.match(crudo["sha256"]):
            raise CatalogoInvalido(f"packs[{i}].sha256 no es un sha256 en hexadecimal")
        if crudo["slug"] in entradas:
            raise CatalogoInvalido(f"packs[{i}].slug repetido: {crudo['slug']}")
        entradas[crudo["slug"]] = EntradaCatalogo(
            **{c: crudo[c] for c in _CAMPOS_CATALOGO},
            extra={k: v for k, v in crudo.items() if k not in _CAMPOS_CATALOGO})
    return entradas


def cargar_catalogo(ruta: Path | str) -> dict[str, EntradaCatalogo]:
    try:
        datos = json.loads(Path(ruta).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise CatalogoInvalido(f"no se puede leer el catálogo: {type(exc).__name__}") from None
    return leer_catalogo(datos)


def estado_catalogo(sha_local: str | None, entrada: EntradaCatalogo | None) -> str:
    if sha_local is None:
        return "no instalado"
    if entrada is None:
        return "sin publicar"
    if not entrada.verificada:
        return "no verificada"
    return "verificada" if entrada.sha256 == sha_local else "modificado en local"


# --- el gate ----------------------------------------------------------------------------------


def comprobar(ruta: Path | str, *, ejecutar_pruebas: bool = True, catalogo: Path | str | None = None,
              propios: frozenset[str] | None = None) -> Informe:
    """Las diez comprobaciones sobre el pack de `ruta`. `catalogo`, por defecto
    `<ruta>/../catalogo.json`, decide el badge."""
    ruta = Path(ruta).resolve()
    c_manifiesto, datos = _manifiesto(ruta)
    c_esquema, manifest = _esquema(ruta, datos)
    propio = ruta.name in (packs_propios() if propios is None else propios)
    fuentes = _python(ruta)
    comprobaciones = (
        c_manifiesto, c_esquema, _estructura(ruta, manifest), _codigo_prohibido(fuentes),
        _importaciones(fuentes, propio=propio), _permisos(fuentes, manifest, propio=propio),
        _sin_secretos(ruta), _sin_emojis(fuentes, manifest), _tests_hermeticos(fuentes),
        _pruebas(ruta, ejecutar_pruebas))
    sha = sha256_pack(ruta)
    ruta_catalogo = Path(catalogo) if catalogo is not None else ruta.parent / "catalogo.json"
    entradas: dict[str, EntradaCatalogo] = {}
    if ruta_catalogo.is_file():
        try:
            entradas = cargar_catalogo(ruta_catalogo)
        except CatalogoInvalido:
            entradas = {}
    permisos = manifest.permisos if manifest is not None else None
    revision = permisos is not None and (bool(permisos.escritura) or not permisos.solo_lectura_api
                                         or not permisos.sin_login)
    return Informe(ruta=ruta, slug=manifest.slug if manifest else ruta.name,
                   version=manifest.pack.version if manifest else "",
                   comprobaciones=comprobaciones, sha256=sha,
                   estado_catalogo=estado_catalogo(sha, entradas.get(ruta.name)),
                   revision_seguridad=revision)


def packs_locales(raiz_packs: Path) -> list[Path]:
    """Las carpetas de `packs/` con manifiesto (sin `_plantilla` ni ocultas)."""
    if not raiz_packs.is_dir():
        return []
    return sorted(p for p in raiz_packs.iterdir()
                  if p.is_dir() and not p.name.startswith(("_", ".")) and (p / "manifest.toml").is_file())


def generar_catalogo(raiz_packs: Path, *, ejecutar_pruebas: bool = True) -> dict:
    """El catálogo que escribe el job de merge: los packs que pasan el gate."""
    packs = []
    for ruta in packs_locales(raiz_packs):
        informe = comprobar(ruta, ejecutar_pruebas=ejecutar_pruebas)
        if informe.ok:
            manifest = Manifest.desde_toml((ruta / "manifest.toml").read_text(encoding="utf-8"))
            packs.append(entrada_catalogo(manifest, informe.sha256,
                                          verificada=informe.en_verde == len(COMPROBACIONES)))
    return {"version": 1, "packs": packs}


__all__ = ["COMPROBACIONES", "CatalogoInvalido", "Comprobacion", "EntradaCatalogo", "Informe",
           "packs_propios", "PRUEBAS_OBLIGATORIAS", "RedCortada", "cargar_catalogo", "comprobar",
           "entrada_catalogo", "estado_catalogo", "ficheros", "generar_catalogo", "leer_catalogo",
           "packs_locales", "red_cortada", "sha256_pack"]
