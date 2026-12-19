"""Las fronteras del código, comprobadas por AST (plan de reducción, §3.2).

- `lasecre/` es el dominio: solo biblioteca estándar y `secretaria`. Nada
  de Hermes (la integración vive en `plugin/`) ni de `modulos/`.
- `modulos/<nombre>/` (aún no existe): cada módulo importa la biblioteca
  estándar, `secretaria` y los módulos que declare en `requiere`.
- Contrato v1, §2: el registro (`modulo.py`) e `instancia.py` son hojas, y el
  núcleo del MCP (`mcp_server`, `servicio`) no importa en el nivel superior el
  código de un módulo: se carga perezosamente, al usar su herramienta.
"""

from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
ESTANDAR = frozenset(sys.stdlib_module_names) | {"__future__"}


def importados(ruta: Path) -> set[str]:
    """Módulos que importa un fichero, con su ruta absoluta (sin los relativos)."""
    nombres = set()
    for nodo in ast.walk(ast.parse(ruta.read_text(), str(ruta))):
        if isinstance(nodo, ast.Import):
            nombres.update(a.name for a in nodo.names)
        elif isinstance(nodo, ast.ImportFrom) and nodo.level == 0 and nodo.module:
            nombres.add(nodo.module)
    return nombres


def importados_arriba(ruta: Path) -> set[str]:
    """Como `importados`, pero solo lo que se importa al importar el fichero:
    fuera de funciones y clases (un `if` o un `try` del nivel superior cuenta)."""
    nombres = set()
    pendientes = list(ast.parse(ruta.read_text(), str(ruta)).body)
    while pendientes:
        nodo = pendientes.pop()
        if isinstance(nodo, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        if isinstance(nodo, ast.If) and ast.unparse(nodo.test) in ("TYPE_CHECKING",
                                                                   "typing.TYPE_CHECKING"):
            pendientes.extend(nodo.orelse)
            continue
        if isinstance(nodo, ast.Import):
            nombres.update(a.name for a in nodo.names)
        elif isinstance(nodo, ast.ImportFrom) and nodo.level == 0 and nodo.module:
            nombres.add(nodo.module)
            nombres.update(f"{nodo.module}.{a.name}" for a in nodo.names)
        else:
            pendientes.extend(ast.iter_child_nodes(nodo))
    return nombres


def ajenos(raiz: Path, permitidos: set[str]) -> list[str]:
    fuera = []
    for ruta in sorted(raiz.rglob("*.py")):
        for nombre in sorted(importados(ruta)):
            if nombre.split(".")[0] not in ESTANDAR | permitidos:
                fuera.append(f"{ruta.relative_to(raiz.parent)}: {nombre}")
    return fuera


def test_el_dominio_solo_importa_la_biblioteca_estandar_y_a_si_mismo():
    assert ajenos(RAIZ / "lasecre", {"lasecre"}) == []


def test_el_registro_y_la_instancia_son_hojas():
    """Sin Hermes (lo cubre el test de arriba) y sin nada del dominio que
    arrastre a un módulo: los lee `secre doctor` en una máquina limpia."""
    hojas = {"lasecre", "lasecre.instancia", "lasecre.rutas", "lasecre.util", "lasecre.util.fs"}
    for fichero in ("modulo.py", "instancia.py", "rutas.py"):
        for nombre in importados(RAIZ / "lasecre" / fichero):
            assert nombre.split(".")[0] in ESTANDAR or nombre in hojas, f"{fichero}: {nombre}"


# El código de los módulos que hoy vive en `lasecre/` (plan §2.1). Lo que
# sigue en el nivel superior de `servicio` y es de un módulo (`vigilancias`,
# `evidencia`) está anotado allí.
CODIGO_DE_MODULOS = (
    "lasecre.todoist",                                     # tareas
    # upc. Sin `raco.credenciales`: es la interfaz de credenciales de `pw` y
    # `totp_local` (secretos, núcleo) y solo vive en `raco/` por historia.
    *(f"lasecre.raco.{m}" for m in ("acceso", "api", "contexto", "descargas", "destinos",
                                       "ingesta", "inventario", "practicas", "ubuntu")),
    "lasecre_upc.atenea", "lasecre_upc.estudio",
    "lasecre.web",                                       # navegador
    "lasecre.cua", "lasecre.cua_paso", "lasecre.escritorio",  # escritorio
    "lasecre_t3.t3", "lasecre_t3.panorama_t3", "lasecre_t3.hilos",  # t3
    "lasecre.auditoria", "lasecre.salud",               # caja
    "lasecre.casos", "lasecre.lazos",                   # casos, pendientes
)
NUCLEO_DEL_MCP = ("mcp_server.py", "servicio.py", "modulo.py", "instancia.py")


def _de_un_modulo(nombre: str) -> bool:
    return any(nombre == m or nombre.startswith(m + ".") for m in CODIGO_DE_MODULOS)


def test_el_nucleo_del_mcp_no_importa_modulos_en_el_nivel_superior():
    fuera = [f"{f}: {n}" for f in NUCLEO_DEL_MCP
             for n in sorted(importados_arriba(RAIZ / "lasecre" / f)) if _de_un_modulo(n)]
    assert fuera == []


def test_importar_el_mcp_no_carga_ningun_modulo():
    """Lo mismo, medido: el proceso de verdad, en un intérprete limpio."""
    salida = subprocess.run(
        [sys.executable, "-c", "import sys, lasecre.mcp_server; print(*sorted(sys.modules))"],
        capture_output=True, text=True, cwd=RAIZ, check=True).stdout.split()
    assert sorted(n for n in salida if _de_un_modulo(n)) == []


def test_el_chequeo_de_nivel_superior_ve_ifs_y_no_funciones(tmp_path):
    (tmp_path / "a.py").write_text(
        "import json\nif True:\n    from lasecre import web\n"
        "def f():\n    from lasecre.raco import api\n"
        "class C:\n    import lasecre.cua\n"
        "if TYPE_CHECKING:\n    from lasecre.web import Web\n")
    assert importados_arriba(tmp_path / "a.py") == {"json", "lasecre", "lasecre.web"}


def test_el_chequeo_caza_un_import_de_hermes(tmp_path):
    (tmp_path / "malo.py").write_text(
        "import json\nfrom agent.auxiliary_client import x\nfrom . import vecino\n")
    assert importados(tmp_path / "malo.py") == {"json", "agent.auxiliary_client"}
    assert ajenos(tmp_path, {"lasecre"}) != []


def _requiere(paquete: Path) -> set[str]:
    """Los `requiere=(...)` de la llamada a `Modulo(...)` del `__init__.py`, leídos por AST."""
    inicio = paquete / "__init__.py"
    if not inicio.is_file():
        return set()
    for nodo in ast.walk(ast.parse(inicio.read_text())):
        if isinstance(nodo, ast.Call) and getattr(nodo.func, "id", "") == "Modulo":
            for kw in nodo.keywords:
                if kw.arg == "requiere":
                    return set(ast.literal_eval(kw.value))
    return set()


def fallos_de_modulos(raiz_modulos: Path) -> list[str]:
    """Un paquete de `modulos/` importa la biblioteca estándar, el núcleo, a sí
    mismo y los paquetes (`lasecre_<nombre>`) de los módulos que requiere."""
    fallos = []
    if not raiz_modulos.is_dir():
        return fallos
    for paquete in sorted(p for p in raiz_modulos.iterdir() if p.is_dir() and p.name != "__pycache__"):
        vecinos = {paquete.name} | {f"lasecre_{r}" for r in _requiere(paquete)}
        for ruta in sorted(paquete.rglob("*.py")):
            for nombre in sorted(importados(ruta)):
                raiz = nombre.split(".")[0]
                if raiz in ESTANDAR or raiz == "lasecre" or raiz in vecinos:
                    continue
                fallos.append(f"{ruta.relative_to(raiz_modulos.parent)}: {nombre}")
    return fallos


def test_cada_modulo_importa_solo_lo_que_declara():
    assert fallos_de_modulos(RAIZ / "modulos") == []


def test_el_chequeo_de_modulos_caza_una_dependencia_sin_declarar(tmp_path):
    modulos = tmp_path / "modulos"
    (modulos / "lasecre_tareas").mkdir(parents=True)
    (modulos / "lasecre_tareas" / "__init__.py").write_text(
        'def modulo():\n    return Modulo("tareas", "", frozenset(), requiere=("secretos",))\n')
    (modulos / "lasecre_tareas" / "a.py").write_text(
        "from lasecre import memoria\nfrom lasecre_tareas import b\n"
        "from lasecre_secretos import caja\nimport lasecre_navegador\n")
    assert fallos_de_modulos(modulos) == ["modulos/lasecre_tareas/a.py: lasecre_navegador"]


def test_el_nucleo_no_importa_ningun_modulo_de_fuera():
    """Plan-nucleo §3: `lasecre/` y el plugin no nombran los paquetes de
    `modulos/`; los descubre el registro. La dirección es módulo -> núcleo."""
    externos = {p.name for p in (RAIZ / "modulos").iterdir() if (p / "__init__.py").is_file()}
    fuera = []
    for ruta in sorted([*(RAIZ / "lasecre").rglob("*.py"), RAIZ / "plugin" / "lasecre" / "__init__.py"]):
        for nombre in importados(ruta):
            if nombre.split(".")[0] in externos:
                fuera.append(f"{ruta.relative_to(RAIZ)}: {nombre}")
    assert externos and fuera == []
