"""El plugin carga en un gateway que no tiene `lasecre` en su Python.

Hermes importa `<perfil>/plugins/lasecre/__init__.py` (un symlink al repo) desde su
propio venv, sin el repo en `sys.path` ni `PYTHONPATH`. El plugin tiene que añadir
el repo antes de su primer `from lasecre…`; si no, el gateway arranca sin el plugin
y la app no recibe respuestas (pruebas/e2e/demo.sh, 20 de diciembre de 2026).
"""
import os
import subprocess
import sys
import textwrap
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent


def test_el_plugin_carga_sin_el_repo_en_sys_path(tmp_path):
    plugins = tmp_path / "perfil" / "plugins"
    plugins.mkdir(parents=True)
    (plugins / "lasecre").symlink_to(REPO / "plugin" / "lasecre")
    # Como `hermes_cli.plugins._load_directory_module`: por fichero, como
    # `hermes_plugins.lasecre`, con -I (sin cwd, sin PYTHONPATH, sin site del usuario).
    codigo = textwrap.dedent(f"""
        import importlib.util, sys, types
        assert importlib.util.find_spec("lasecre") is None, "lasecre ya importable: la prueba no vale"
        sys.modules["hermes_plugins"] = types.ModuleType("hermes_plugins")
        sys.modules["hermes_plugins"].__path__ = []
        carpeta = {str(plugins / "lasecre")!r}
        spec = importlib.util.spec_from_file_location(
            "hermes_plugins.lasecre", carpeta + "/__init__.py", submodule_search_locations=[carpeta])
        m = importlib.util.module_from_spec(spec)
        sys.modules["hermes_plugins.lasecre"] = m
        spec.loader.exec_module(m)
        assert callable(getattr(m, "register", None))
        print("cargado")
    """)
    entorno = {k: v for k, v in os.environ.items()
               if k not in ("PYTHONPATH", "SECRETARIA_REPO")}
    r = subprocess.run([sys.executable, "-I", "-c", codigo], capture_output=True, text=True,
                       cwd=tmp_path, env={**entorno, "HOME": str(tmp_path)}, timeout=120)
    assert r.returncode == 0 and "cargado" in r.stdout, r.stderr[-2000:]
