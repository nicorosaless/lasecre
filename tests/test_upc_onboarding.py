"""El nodo «Racó y Atenea» del onboarding: solo con el módulo activo y encendido
solo con credenciales que han funcionado de verdad."""
from __future__ import annotations

from types import SimpleNamespace

import lasecre_upc
from lasecre import instancia
from lasecre import modulo as mod


def _ent(tmp_path, modulos=None):
    raiz = tmp_path / "estado"
    raiz.mkdir()
    if modulos is not None:
        instancia.guardar(raiz, instancia.Instancia(dueno_login="ana@example.com", modulos=modulos))
    return SimpleNamespace(raiz=raiz)


def test_sin_activar_upc_no_hay_nodo(tmp_path):
    assert lasecre_upc._onboarding(_ent(tmp_path, modulos=["voz"])) == ()


def test_activado_sale_el_nodo(tmp_path):
    (nodo,) = lasecre_upc._onboarding(_ent(tmp_path, modulos=["upc"]))
    assert nodo.id == "upc"


def test_sin_credenciales_no_esta_encendido(tmp_path, monkeypatch):
    monkeypatch.setattr(mod, "chequeos", lambda raiz: [])
    from lasecre import conexiones

    monkeypatch.setattr(conexiones, "leer", lambda ruta=None: {})
    (nodo,) = lasecre_upc._onboarding(_ent(tmp_path, modulos=["upc"]))
    assert nodo.sonda()[0] == "apagado"


def test_estado_segun_las_sondas_del_inventario():
    assert lasecre_upc._estado_credenciales({})[0] == "apagado"
    assert lasecre_upc._estado_credenciales({"raco_api": {"ultimo_ok": "2026-12-17T10:00:00+00:00"}})[0] == "encendido"
    assert lasecre_upc._estado_credenciales({"atenea": {"ultimo_ok": "x", "clase_error": "credencial"}})[0] == "error"
    assert lasecre_upc._estado_credenciales({"gmail_google": {"ultimo_ok": "x"}})[0] == "apagado"
