"""Módulos que viven fuera del núcleo, en `modulos/<paquete>/` (plan-nucleo §3).

Un módulo externo es un paquete con `modulo() -> Modulo`: sus herramientas del MCP con su
esquema y su código (`acciones`), sus filas de Conexiones y del inventario.
El núcleo los descubre y no importa ninguno por su nombre."""

from __future__ import annotations

import ast
import io
import json
import sys
import textwrap
from pathlib import Path

import pytest

from lasecre import conectar, conexiones, modulo

RAIZ = Path(__file__).resolve().parent.parent

FALSO = textwrap.dedent('''
    def _acciones(servicio):
        def eco(texto):
            return {"ok": True, "eco": texto, "raiz": str(servicio.rutas.raiz_estado)}
        return {"falso_eco": eco}


    def modulo():
        from lasecre.modulo import Modulo

        return Modulo(
        "falso", "Un módulo de prueba", frozenset({"falso_eco"}),
        esquemas=({"name": "falso_eco", "description": "Devuelve el texto.",
                   "inputSchema": {"type": "object", "properties": {"texto": {"type": "string"}},
                                   "required": ["texto"], "additionalProperties": False}},),
        acciones=_acciones,
        escritorio=frozenset({"falso_eco"}),
        conexiones=(("falso", "Lo falso", "falso", "Pruebas", "Para probar.", "Se configura aquí.",
                     ("falso_api",)),),
        inventario=(("falso_api", "api", "Vuelve a probar."),),
    )
''')


def _paquete(raiz: Path, nombre: str, cuerpo: str) -> None:
    (raiz / nombre).mkdir(parents=True)
    (raiz / nombre / "__init__.py").write_text(cuerpo, encoding="utf-8")


@pytest.fixture
def externos(tmp_path, monkeypatch):
    raiz = tmp_path / "modulos"
    _paquete(raiz, "lasecre_falso", FALSO)
    monkeypatch.syspath_prepend(str(raiz))
    yield raiz
    sys.modules.pop("lasecre_falso", None)


def test_descubre_un_paquete_con_modulo(externos):
    encontrados, rotos = modulo.descubrir(externos)
    assert rotos == {} and list(encontrados) == ["falso"]
    m = encontrados["falso"]
    assert m.herramientas == {"falso_eco"} and m.esquemas[0]["name"] == "falso_eco"


def test_un_paquete_roto_no_tumba_a_los_demas(externos):
    _paquete(externos, "lasecre_roto", "raise RuntimeError('mal')\n")
    _paquete(externos, "lasecre_sin_modulo", "X = 1\n")
    encontrados, rotos = modulo.descubrir(externos)
    assert list(encontrados) == ["falso"]
    assert set(rotos) == {"lasecre_roto", "lasecre_sin_modulo"} and "mal" in rotos["lasecre_roto"]
    sys.modules.pop("lasecre_roto", None)
    sys.modules.pop("lasecre_sin_modulo", None)


def test_un_esquema_que_no_declara_sus_herramientas_es_un_roto(externos):
    _paquete(externos, "lasecre_cojo", FALSO.replace('"falso"', '"cojo"', 1)
             .replace('frozenset({"falso_eco"}),\n    esquemas', 'frozenset({"otra"}),\n    esquemas'))
    encontrados, rotos = modulo.descubrir(externos)
    assert "cojo" not in encontrados and "lasecre_cojo" in rotos
    sys.modules.pop("lasecre_cojo", None)


def test_registrado_publica_herramienta_y_corre_su_accion(externos, monkeypatch, tmp_path):
    from lasecre import mcp_server
    from lasecre.rutas import Rutas
    from lasecre.servicio import Servicio

    falso = modulo.descubrir(externos)[0]["falso"]
    monkeypatch.setitem(modulo.MODULOS, "falso", falso)
    monkeypatch.setattr(mcp_server, "TOOLS", mcp_server.TOOLS + falso.esquemas)
    raiz = tmp_path / "estado"
    with Servicio(Rutas(home=tmp_path, raiz_estado=raiz),
                  propietario=7, intervalo_s=0.01) as servicio:
        servidor = mcp_server.Servidor(servicio, entrada=io.StringIO(), salida=io.StringIO())
        lista = servidor.atender(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}))
        llamada = servidor.atender(json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {
            "name": "falso_eco", "arguments": {"texto": "hola"}}}))
    assert "falso_eco" in {t["name"] for t in lista["result"]["tools"]}
    contenido = json.loads(llamada["result"]["content"][0]["text"])
    assert contenido == {"ok": True, "eco": "hola", "raiz": str(raiz)}
    assert "falso_eco" in mcp_server.herramientas_de_escritorio()


def test_sus_conexiones_salen_en_el_marketplace_y_el_inventario(externos, monkeypatch):
    falso = modulo.descubrir(externos)[0]["falso"]
    monkeypatch.setitem(modulo.MODULOS, "falso", falso)
    lista = conectar.catalogo([], {}, [{"nombre": "falso_api", "ok": True}], {}, desde_la_app=True)
    fila = next(f for f in lista if f["id"] == "falso")
    assert fila["propia"] is True and fila["conectada"] is True
    assert conexiones.catalogo()["falso_api"] == ("api", "Vuelve a probar.")


def test_los_paquetes_de_modulos_son_hojas():
    """El nivel superior del `__init__` de cada paquete solo importa la
    biblioteca estándar: el registro lo lee en cualquier máquina, y lo pesado
    (y `lasecre.modulo`) se importa dentro de `modulo()` y de `acciones`."""
    raiz = RAIZ / "modulos"
    inits = sorted(raiz.glob("*/__init__.py")) if raiz.is_dir() else []
    assert inits
    for init in inits:
        arbol = ast.parse(init.read_text(encoding="utf-8"))
        for nodo in arbol.body:
            if isinstance(nodo, ast.ImportFrom):
                raiz_nombre = (nodo.module or "").split(".")[0]
                assert nodo.level == 0 and raiz_nombre in sys.stdlib_module_names | {"__future__"}, \
                    f"{init}: {nodo.module}"
            if isinstance(nodo, ast.Import):
                for a in nodo.names:
                    assert a.name.split(".")[0] in sys.stdlib_module_names, f"{init}: {a.name}"
        assert any(isinstance(n, ast.FunctionDef) and n.name == "modulo" for n in arbol.body), init


def test_da_igual_quien_se_importe_primero():
    """Importar un módulo de fuera antes que el registro no lo deja roto."""
    import subprocess

    codigo = ("import lasecre, lasecre_upc.vigilante_raco; from lasecre import modulo; "
              "print('upc' in modulo.MODULOS, sorted(modulo.ROTOS))")
    salida = subprocess.run([sys.executable, "-c", codigo], cwd=RAIZ, capture_output=True, text=True,
                            check=True).stdout.split()
    assert salida == ["True", "[]"]
