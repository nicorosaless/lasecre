"""El reparto entre el repo público y la instancia de la persona (`config/lasecre/publico.txt`).

Cada decisión de la persona tiene aquí sus casos: si alguien la deshace en el
manifiesto, su test lo dice."""

from __future__ import annotations

import importlib.machinery
import importlib.util
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
_cargador = importlib.machinery.SourceFileLoader("lasecre_exportar", str(RAIZ / "scripts" / "lasecre-exportar"))
_spec = importlib.util.spec_from_loader("lasecre_exportar", _cargador)
ex = importlib.util.module_from_spec(_spec)
_cargador.exec_module(ex)


def publico(*rutas: str) -> dict[str, bool]:
    return ex.clasificar(list(rutas))


def test_globs():
    r = ex.reglas("a/**\n!a/b/*.txt\nc/*.py\n**/LEEME\n")
    assert ex.es_publico("a/x/y.py", r) and ex.es_publico("a/b/c/d.txt", r)
    assert not ex.es_publico("a/b/x.txt", r)
    assert ex.es_publico("c/x.py", r) and not ex.es_publico("c/d/x.py", r)
    assert ex.es_publico("LEEME", r) and ex.es_publico("p/q/LEEME", r)
    assert not ex.es_publico("otra/cosa", r)


def test_lista_blanca_lo_nuevo_no_sale():
    assert publico("una-carpeta-nueva/fichero.py") == {"una-carpeta-nueva/fichero.py": False}


@pytest.mark.parametrize("ruta", ["lasecre/servicio.py", "plugin/lasecre/__init__.py",
                                  "movil/package.json", "config/nucleo/SOUL.md", "scripts/instalar.sh",
                                  "scripts/secre-enlace-t3", "pyproject.toml"])
def test_el_nucleo_sale(ruta):
    assert publico(ruta)[ruta] is True


@pytest.mark.parametrize("ruta", ["docs/arquitectura-open-source.md", "evals/fase1/cli.py",
                                  "voz/secre/directa.py", "mac/Secre/main.swift",
                                  "config/memoria-semilla.json", "scripts/systemd/secretaria-upc-raco.service",
                                  "AGENTS.md", "README.md"])
def test_lo_de_dueno_y_el_laboratorio_no_sale(ruta):
    assert publico(ruta)[ruta] is False


def test_todo_lo_que_lista_existe():
    """`--listar` solo nombra ficheros versionados (y alguno sale)."""
    salen = [r for r, p in ex.clasificar(ex.versionados()).items() if p]
    assert salen and all((RAIZ / r).is_file() for r in salen)


# --- Telegram: núcleo apagado sin token; el bot de la persona, en la instancia ------------

@pytest.mark.parametrize("ruta", ["lasecre/telegram.py", "tests/test_telegram.py",
                                  "config/nucleo/env.in"])
def test_telegram_el_canal_queda_en_el_nucleo(ruta):
    assert publico(ruta)[ruta] is True


@pytest.mark.parametrize("ruta", ["scripts/secre-e2e-telegram.py", "scripts/vivo/telegram-web-falso.html",
                                  "config/profile-config.yaml", "config/profile.env.template"])
def test_telegram_el_bot_de_dueno_se_queda(ruta):
    assert publico(ruta)[ruta] is False


def test_telegram_sin_token_una_instancia_nueva_no_lo_enciende():
    """La plantilla del `.env` de una instancia nueva deja el token vacío."""
    env = (RAIZ / "config" / "nucleo" / "env.in").read_text(encoding="utf-8")
    assert "\nTELEGRAM_BOT_TOKEN=\n" in env


# --- WhatsApp y escritorio: se publican apagados y con su aviso de riesgo ------------

@pytest.mark.parametrize("ruta", ["lasecre/whatsapp_etiquetas.py", "scripts/install-whatsapp.sh",
                                  "scripts/secre-whatsapp-vincular", "scripts/secre-whatsapp-nuevo.py",
                                  "lasecre/escritorio.py", "lasecre/cua.py", "scripts/verify-xorg-cua.sh",
                                  "scripts/xorg-virtual-display-root.sh"])
def test_whatsapp_y_escritorio_salen(ruta):
    assert publico(ruta)[ruta] is True


@pytest.mark.parametrize("nombre", ["whatsapp", "escritorio"])
def test_whatsapp_y_escritorio_llevan_su_aviso(nombre):
    from lasecre import modulo

    assert len(modulo.MODULOS[nombre].riesgo) > 40


# --- T3 Code: privado en la instancia de la persona ------------------------------------

@pytest.mark.parametrize("ruta", ["modulos/lasecre_t3/t3.py", "modulos/lasecre_t3/hilos.py", "modulos/lasecre_t3/panorama_t3.py",
                                  "modulos/lasecre_t3/aviso_t3.py", "modulos/lasecre_t3/mapa_proyectos.py",
                                  "scripts/secre-hilos-t3", "scripts/t3_mcp.py", "scripts/t3-mcp-login",
                                  "tests/test_hilos_t3.py", "tests/test_mcp_t3_nivel2.py",
                                  "tests/fixtures/t3-caches/codexMulti.json"])
def test_t3_se_queda_en_la_instancia(ruta):
    assert publico(ruta)[ruta] is False


def test_t3_el_enlace_de_la_app_si_sale_aunque_se_llame_t3():
    assert publico("scripts/secre-enlace-t3")["scripts/secre-enlace-t3"] is True


def test_la_upc_sale_como_modulo_y_t3_no():
    assert publico("modulos/lasecre_upc/__init__.py")["modulos/lasecre_upc/__init__.py"] is True
    assert publico("modulos/lasecre_t3/__init__.py")["modulos/lasecre_t3/__init__.py"] is False


# --- Módulos del autor: privados en su instancia (plan-nucleo §8) --------------------

PRIVADOS_DEL_AUTOR = ("antigravity", "cuotas", "uso_semanal", "salud", "feedback_trabajo")


@pytest.mark.parametrize("ruta", [f"lasecre/{m}.py" for m in PRIVADOS_DEL_AUTOR]
                         + ["scripts/secre-salud", "scripts/secre-uso-semanal", "config/lista-negra-publico.txt",
                            "tests/test_salud.py", "tests/test_feedback_trabajo.py",
                            "docs/lasecre/publico/README.md"])
def test_lo_del_autor_se_queda_en_la_instancia(ruta):
    assert publico(ruta)[ruta] is False


def test_lo_publico_no_importa_lo_del_autor_sin_red():
    """Quien importe un módulo del autor desde lo público lo hace dentro de un `try`."""
    import ast

    sueltos = []
    for ruta, sale in ex.clasificar(ex.versionados()).items():
        if not sale or not ruta.endswith(".py"):
            continue
        arbol = ast.parse((RAIZ / ruta).read_text(encoding="utf-8"))
        protegidos = {id(n) for t in ast.walk(arbol) if isinstance(t, ast.Try)
                      for b in t.body for n in ast.walk(b)}
        for nodo in ast.walk(arbol):
            nombres = []
            if isinstance(nodo, ast.ImportFrom) and nodo.module:
                nombres = [nodo.module] + [f"{nodo.module}.{a.name}" for a in nodo.names]
            elif isinstance(nodo, ast.Import):
                nombres = [a.name for a in nodo.names]
            if (any(n.split(".")[:2] in (["lasecre", m] for m in PRIVADOS_DEL_AUTOR) for n in nombres)
                    and id(nodo) not in protegidos and not ruta.startswith("tests/")):
                sueltos.append(f"{ruta}:{nodo.lineno}")
    assert sueltos == []


# --- El repo público (§5) --------------------------------------------------------------

REPO = "nicorosaless/lasecre"


@pytest.mark.parametrize("ruta", ["scripts/instalar.sh", "config/lasecre/issues.json",
                                  "movil/src/estado/bienvenida.ts", "movil/modules/naru/ios/NaruNativo.podspec"])
def test_apunta_al_repo_publico(ruta):
    texto = (RAIZ / ruta).read_text(encoding="utf-8")
    assert REPO in texto and "secretaria-upc" not in texto


def test_la_lista_negra_caza_lo_del_autor_y_respeta_los_permitidos(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n# lo pidió Nico\nhost = 'ubuntu-devbox'\n", encoding="utf-8")
    (tmp_path / "b.py").write_text("cuenta = 'zorro-secreto'\nunico = 'unicode'\n", encoding="utf-8")
    (tmp_path / "c.bin").write_bytes(b"\xff\xfe nico")
    patron = ex.patron_lista_negra(["zorro-secreto"])
    halladas = ex.lista_negra(tmp_path, patron, permitidos=[("a.py", "ubuntu-devbox")])
    assert [(r, n) for r, n, _ in halladas] == [("a.py", 2), ("b.py", 1)]
