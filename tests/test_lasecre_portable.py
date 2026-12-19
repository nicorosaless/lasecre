"""El repo público funciona en el ordenador de cualquiera, no solo en el del autor.

`scripts/lasecre-exportar` (`portabilidad`) busca en lo que sale lo que ata el código a una
máquina concreta: casas absolutas, hosts de una flota (`algo-devbox`), IPs de Tailscale de
verdad, `~/.config/agents`, la instancia privada (`secretaria-upc`) y la zona horaria escrita a
fuego. Las excepciones, con su porqué, en `config/lasecre/portable.txt`; las que empiezan por
«pendiente:» las quita otro arreglo y pueden dejar de hacer falta sin romper nada.

Los nombres del autor (personas, proyectos, hosts) no se escriben aquí: los caza la lista negra
privada (`tests/test_lasecre_sin_nico.py`)."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.test_lasecre_reparto import ex

RAIZ = Path(__file__).resolve().parent.parent


def reglas_de(ruta: str, texto: str) -> list[str]:
    return [regla for regla, _n, _l in ex.portabilidad_lineas(ruta, texto)]


@pytest.mark.parametrize("ruta, linea, regla", [
    ("lasecre/x.py", 'CASA = "/home/pepe/src/cosa"', "casa"),
    ("lasecre/x.py", "ruta = '/Users/pepe/Library'", "casa"),
    ("lasecre/x.py", 'MAC = "un-devbox"', "host"),
    ("movil/README.md", "abre http://100.99.12.34:8469", "ip-tailscale"),
    ("lasecre/x.py", 'ENV = "~/.config/agents/bark.env"', "config-agents"),
    ("lasecre/x.py", 'ESTADO = "~/.local/state/secretaria-upc"', "instancia-autor"),
    ("lasecre/x.py", 'ZONA = ZoneInfo("Europe/Madrid")', "zona-fija"),
])
def test_cada_regla_caza_lo_suyo(ruta, linea, regla):
    assert reglas_de(ruta, linea) == [regla]


@pytest.mark.parametrize("ruta, linea", [
    ("tests/test_x.py", 'casa = "/home/marta"'),          # casas inventadas en los tests
    ("pruebas/limpia/x.sh", "cd /home/marta"),
    ("lasecre/x.py", 'URL = "https://raco.fib.upc.edu/home/portada"'),  # una ruta de URL no es una casa
    ("lasecre/x.py", 'ip = "100.64.0.10"'),                # la IP de los ejemplos
    ("lasecre/x.py", 'ip = "10.0.0.1"; otra = "100.200.1.1"'),  # fuera de 100.64.0.0/10
    ("lasecre/instancia.py", 'zona: str = "Europe/Madrid"  # por defecto'),
    ("tests/test_x.py", 'ZONA = ZoneInfo("Europe/Madrid")'),
])
def test_lo_legitimo_no_salta(ruta, linea):
    assert reglas_de(ruta, linea) == []


def _publicos() -> dict[str, Path]:
    rutas = {r: RAIZ / r for r, publico in ex.clasificar(ex.versionados()).items() if publico}
    rutas.update({extra: ex.EXTRAS / extra if ex.EXTRAS.exists() else RAIZ / extra for extra in ex.AÑADIDOS})
    return rutas


def _halladas() -> list[tuple[str, str, int, str]]:
    salida = []
    for ruta, fichero in _publicos().items():
        if ruta in ex.NOMBRAN_EL_PATRON:
            continue
        try:
            texto = fichero.read_text(encoding="utf-8")
        except (UnicodeDecodeError, FileNotFoundError, IsADirectoryError):
            continue
        salida += [(regla, ruta, n, linea) for regla, n, linea in ex.portabilidad_lineas(ruta, texto)]
    return salida


def test_lo_publico_no_depende_de_la_maquina_del_autor():
    permitidos = ex.permitidos_portables()
    sueltas = [f"{regla} {r}:{n}: {l.strip()[:120]}" for regla, r, n, l in _halladas()
               if not any(r == pr and trozo in l for pr, trozo, _ in permitidos)]
    assert sueltas == [], "\n".join(["Ata el repo público a una máquina (arréglalo o justifícalo en "
                                     "config/lasecre/portable.txt):", *sueltas])


def test_cada_excepcion_sigue_haciendo_falta():
    halladas = _halladas()
    sobran = [(pr, trozo) for pr, trozo, porque in ex.permitidos_portables()
              if not porque.startswith("pendiente:")
              and not any(r == pr and trozo in l for _regla, r, _n, l in halladas)]
    assert sobran == []


def test_el_exportador_lo_mira_sobre_el_arbol(tmp_path):
    (tmp_path / "lasecre").mkdir()
    (tmp_path / "lasecre" / "a.py").write_text('IP = "100.99.1.2"\nZ = "Europe/Madrid"\n', encoding="utf-8")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "t.py").write_text('Z = "Europe/Madrid"\n', encoding="utf-8")
    assert [(r, f, n) for r, f, n, _ in ex.portabilidad(tmp_path, [])] == [
        ("ip-tailscale", "lasecre/a.py", 1), ("zona-fija", "lasecre/a.py", 2)]
    assert [r for r, *_ in ex.portabilidad(tmp_path, [("lasecre/a.py", "Europe/Madrid", "pendiente: x")])] \
        == ["ip-tailscale"]
