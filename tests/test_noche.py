"""La noche del núcleo (`lasecre/noche.py`): la capa 1 de `sueno` y la consolidación con el
modelo de la instancia (`consolidacion`, M31), sin rutas ni modelos del autor."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from lasecre import consolidacion as co
from lasecre import diario_memoria as dm
from lasecre import instancia, modelo_fondo, noche
from lasecre.memoria import MemoriaRepo

AHORA = datetime(2026, 12, 17, 4, 45, tzinfo=timezone.utc)


@pytest.fixture
def caja(tmp_path):
    raiz, perfil = tmp_path / "estado", tmp_path / "perfil"
    raiz.mkdir()
    (perfil / "memories").mkdir(parents=True)
    repo = MemoriaRepo(raiz / "memoria", hoy=lambda: AHORA.date())
    repo.inicializar("# Memoria\n")
    co.escribir_prefijo(perfil / "memories" / "MEMORY.md", ["Vive en Terrassa."])
    diario = dm.Diario(repo, reloj=lambda: AHORA - timedelta(hours=8))
    id_ = diario.proponer("personal", "dentista", "Su dentista es la Clínica Sonrisa Norte.",
                          "el usuario, en el chat", dm.USER, None, "propuesta")["id"]
    return raiz, perfil, id_


def test_sin_memoria_todavia_calla_y_no_escribe_nada(tmp_path):
    raiz, perfil = tmp_path / "estado", tmp_path / "perfil"
    r = noche.pasada(raiz, perfil, AHORA, modelo=None)
    assert r == {"ok": True, "estado": "sin_memoria"}
    assert not raiz.exists()


def test_sin_modelo_hace_la_capa_1_y_deja_la_propuesta_pendiente(caja):
    raiz, perfil, _ = caja
    r = noche.pasada(raiz, perfil, AHORA, modelo=None)
    assert r["ok"] is True and r["modelo"] is None
    assert (raiz / "DREAMS.md").exists()
    assert co.leer_prefijo(perfil / "memories" / "MEMORY.md") == ["Vive en Terrassa."]


def test_con_el_modelo_local_la_propuesta_llega_al_prefijo(caja):
    raiz, perfil, id_ = caja
    vistos = []

    def responder(mensajes):
        vistos.append(mensajes)
        return json.dumps({"ops": [{"op": "add", "id": id_}]})

    local = modelo_fondo.ModeloFondo("http://127.0.0.1:8599/v1", "qwen-local", "", en_la_nube=False)
    r = noche.pasada(raiz, perfil, AHORA, modelo=local, responder=responder)
    assert r["modelo"] == "qwen-local" and len(vistos) == 1
    assert co.leer_prefijo(perfil / "memories" / "MEMORY.md")[-1] == "Su dentista es la Clínica Sonrisa Norte."
    assert not co.toca_consolidar(raiz, AHORA + timedelta(minutes=1))


def test_el_modelo_de_la_noche_es_local_salvo_permiso_para_la_nube(tmp_path):
    local = instancia.Instancia(modelo_proveedor="custom", modelo="q", modelo_url="http://127.0.0.1:8599/v1")
    assert modelo_fondo.para_la_noche(local, {}, solo_local=False).nombre == "q"

    nube = instancia.Instancia(modelo_proveedor="openrouter", modelo="algo/m")
    env = {"OPENROUTER_API_KEY": "k"}
    assert modelo_fondo.para_la_noche(nube, env, solo_local=False) is None
    con_permiso = instancia.Instancia(modelo_proveedor="openrouter", modelo="algo/m", consolidar_con_nube=True)
    assert modelo_fondo.para_la_noche(con_permiso, env, solo_local=False).en_la_nube
    assert modelo_fondo.para_la_noche(con_permiso, env, solo_local=True) is None


def test_la_orden_sin_memoria_sale_con_0(tmp_path, monkeypatch, capsys):
    perfil = tmp_path / "perfil"
    perfil.mkdir()
    monkeypatch.setenv("SECRE_PERFIL", str(perfil))
    monkeypatch.setenv("SECRETARIA_RAIZ_ESTADO", str(tmp_path / "estado"))
    monkeypatch.setenv("HOME", str(tmp_path))
    assert noche.main([]) == 0
    assert json.loads(capsys.readouterr().out) == {"ok": True, "estado": "sin_memoria"}
