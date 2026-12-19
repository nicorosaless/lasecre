"""El codemod `scripts/lasecre-renombrar.py` (docs/lasecre/plan-nucleo.md §2)."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
SCRIPT = RAIZ / "scripts" / "lasecre-renombrar.py"

_spec = importlib.util.spec_from_file_location("lasecre_renombrar", SCRIPT)
cm = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cm)

MODS = frozenset({"rutas", "mcp_server", "web", "raco", "util"})
REGLAS = cm.reglas_de_texto(MODS)


def py(fuente: str, rel: str = "x.py") -> str:
    return cm.renombrar_texto(fuente, rel, Path(rel), REGLAS)


def texto(fuente: str, rel: str = "x.md") -> str:
    return cm.renombrar_texto(fuente, rel, Path(rel), REGLAS)


def test_imports_del_paquete():
    fuente = ("from secretaria import rutas\nfrom secretaria.raco.api import X\n"
              "import secretaria.mcp_server as m\nfrom secretaria import (\n    web,\n)\n")
    assert py(fuente) == ("from lasecre import rutas\nfrom lasecre_upc.raco.api import X\n"
                          "import lasecre.mcp_server as m\nfrom lasecre import (\n    web,\n)\n")


def test_una_variable_llamada_secretaria_no_se_toca():
    fuente = ("from secretaria.instancia import P\n"
              "secretaria = Secretaria(P)\n"
              "canal = CanalApp(secretaria.rutas.raiz_estado)\n"
              "def f(secretaria):\n    return secretaria.al_entrar\n")
    assert py(fuente) == fuente.replace("from secretaria.instancia", "from lasecre.instancia")


def test_lo_importado_con_from_no_es_el_paquete():
    fuente = ("from test_plugin import clarify, secretaria  # fixtures\n"
              "from test_plugin import (\n    modulo,\n    secretaria,\n)\n")
    assert py(fuente) == fuente


def test_si_el_fichero_importa_el_paquete_el_nombre_es_el_paquete():
    fuente = "import json, secretaria.rutas\nr = secretaria.rutas.Rutas()\n"
    assert py(fuente) == "import json, lasecre.rutas\nr = lasecre.rutas.Rutas()\n"


def test_import_con_as_no_liga_el_nombre():
    fuente = "import secretaria.web as w\nx = secretaria.rutas\n"
    assert py(fuente) == "import lasecre.web as w\nx = secretaria.rutas\n"


def test_cadenas_modulo_y_ruta_si_servidor_mcp_no():
    fuente = ('cfg = {"secretaria": {"args": ["-m", "secretaria.mcp_server"]}}\n'
              'p = REPO / "secretaria" / "web.py"\n'
              'q = "mcp__secretaria__memoria_leer"\n'
              'n = "secretaria"\n')
    assert py(fuente) == ('cfg = {"secretaria": {"args": ["-m", "lasecre.mcp_server"]}}\n'
                          'p = REPO / "lasecre" / "web.py"\n'
                          'q = "mcp__secretaria__memoria_leer"\n'
                          'n = "secretaria"\n')


def test_ruta_del_plugin_por_partes():
    fuente = ('p = RAIZ / "plugin" / "secretaria-upc" / "__init__.py"\n'
              "e = perfil / 'plugins' / 'secretaria-upc'\n"
              'r = Path.home() / ".local/state" / "secretaria-upc"\n')
    assert py(fuente) == ('p = RAIZ / "plugin" / "lasecre" / "__init__.py"\n'
                          "e = perfil / 'plugins' / 'lasecre'\n"
                          'r = Path.home() / ".local/state" / "secretaria-upc"\n')


def test_cadena_a_secas_en_un_fichero_del_paquete():
    assert py('X = ("secretaria", "voz")\n', "scripts/ci-gate.py") == 'X = ("lasecre", "voz")\n'


def test_fstrings_y_comentarios():
    fuente = ('# ver secretaria/rutas.py y secretaria.web\n'
              'm = f"{x} en secretaria/web.py y {y!r}"\n'
              's = """\nfrom secretaria import web\n"""\n')
    assert py(fuente) == ('# ver lasecre/rutas.py y lasecre.web\n'
                          'm = f"{x} en lasecre/web.py y {y!r}"\n'
                          's = """\nfrom lasecre import web\n"""\n')


def test_prosa_y_nombres_de_ejecucion_no_cambian():
    fuente = ("La secretaria. Usa el MCP `secretaria` y `mcp__secretaria__x`.\n"
              "Estado en ~/.local/state/secretaria-upc y secretaria-upc-raco.service.\n"
              "secretaria.al_entrar es un atributo.\n")
    assert texto(fuente) == fuente


def test_texto_plugin_unidades_y_scripts():
    fuente = ("ExecStart=/usr/bin/python3 -m secretaria.web\n"
              "enlace a plugin/secretaria-upc y plugins/secretaria-upc\n"
              "enabled: [\"secretaria-upc\"]\n"
              "systemctl --user restart naru-gateway.service naru-enlace.service\n"
              "python3 -c 'from secretaria.rutas import Rutas'\n")
    assert texto(fuente, "x.service") == (
        "ExecStart=/usr/bin/python3 -m lasecre.web\n"
        "enlace a plugin/lasecre y plugins/lasecre\n"
        "enabled: [\"lasecre\"]\n"
        "systemctl --user restart lasecre-gateway.service lasecre-enlace.service\n"
        "python3 -c 'from lasecre.rutas import Rutas'\n")


def test_script_sin_extension_con_shebang_de_python():
    fuente = "#!/usr/bin/env python3\nsecretaria = 1\nfrom secretaria import web\n"
    assert cm.renombrar_texto(fuente, "scripts/x", Path("scripts/x"), REGLAS) == (
        "#!/usr/bin/env python3\nsecretaria = 1\nfrom lasecre import web\n")


def test_es_idempotente():
    fuente = ("import secretaria.rutas\nfrom secretaria import web\nx = secretaria.rutas\n"
              'p = REPO / "secretaria"\n# secretaria/web.py\n')
    una = py(fuente)
    assert py(una) == una


def test_el_repo_no_tiene_nada_por_renombrar():
    r = subprocess.run([sys.executable, str(SCRIPT), "--comprobar"], cwd=RAIZ,
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:]


# --- segunda pasada: lo que sale del núcleo a un módulo ---------------------------

def test_mudanza_de_imports_y_rutas():
    fuente = ("from lasecre import apns, vigilante_raco, lazos  # noqa\n"
              "from lasecre import vigilante_raco as vr\n"
              "    from lasecre.raco import api, acceso\n"
              "from lasecre.raco.api import ApiRaco\n"
              "import lasecre.atenea\n"
              "ver lasecre/raco/inventario.py y `python -m lasecre.raco.ingesta`\n")
    assert cm.mudar_texto(fuente) == (
        "from lasecre import apns, lazos  # noqa\n"
        "from lasecre_upc import vigilante_raco\n"
        "from lasecre_upc import vigilante_raco as vr\n"
        "    from lasecre_upc.raco import api, acceso\n"
        "from lasecre_upc.raco.api import ApiRaco\n"
        "import lasecre_upc.atenea\n"
        "ver modulos/lasecre_upc/raco/inventario.py y `python -m lasecre_upc.raco.ingesta`\n")


def test_mudanza_desde_una_rama_sin_renombrar():
    """Una rama vieja pasa de `secretaria.atenea` a `lasecre_upc.atenea` de una vez."""
    fuente = "from secretaria import atenea\nfrom secretaria.raco.api import X\n# secretaria/coach.py\n"
    una = py(fuente)
    assert una == "from lasecre_upc import atenea\nfrom lasecre_upc.raco.api import X\n# modulos/lasecre_upc/coach.py\n"
    assert py(una) == una


def test_lo_que_no_se_muda_no_cambia():
    fuente = "from lasecre import apns\nfrom lasecre import chrome\nlasecre_upc.atenea\n"
    assert cm.mudar_texto(fuente) == fuente


def test_mudanza_con_parentesis():
    fuente = "from lasecre import (\n    acuse,\n    estudio,  # el plan\n    eventos,\n)\nx = 1\n"
    assert cm.mudar_texto(fuente) == ("from lasecre import (\n    acuse,\n    eventos,\n)\n"
                                      "from lasecre_upc import estudio\nx = 1\n")
    assert cm.mudar_texto(cm.mudar_texto(fuente)) == cm.mudar_texto(fuente)


def test_mudanza_que_cambia_de_nombre_conserva_el_nombre_local():
    fuente = "from lasecre.raco import ubuntu\nfrom lasecre.raco import ubuntu as u, acceso\n"
    assert cm.mudar_texto(fuente) == ("from lasecre_upc.raco import chrome as ubuntu\n"
                                      "from lasecre_upc.raco import chrome as u, acceso\n")
