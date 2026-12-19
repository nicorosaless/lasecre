"""Pulsar una propuesta de vigilar en la app la resuelve la caja, sin despertar al modelo."""

from __future__ import annotations

import pytest

from lasecre import chat_app, propuestas, triggers
from tests.test_enlace_chat import caja, pedir  # noqa: F401 — fixture


@pytest.fixture(autouse=True)
def _reglas(tmp_path, monkeypatch):
    monkeypatch.setenv("SECRETARIA_AVISOS_REGLAS", str(tmp_path / "reglas.toml"))


def test_la_opcion_de_una_propuesta_crea_el_trigger_sin_el_modelo(caja):
    propuestas.proponer(caja.raiz, "remitente", {"direccion": "rosa@x.com", "quien": "Rosa"},
                        "Avísame cuando escriba Rosa", clave="remitente:rosa")
    codigo, datos, _ = pedir(caja, "POST", "/api/chat/mensajes",
                             {"uid": "1f2e3d4c-0000-4000-8000-000000000001",
                              "texto": "Avísame cuando escriba Rosa"})
    assert codigo == 202 and datos["estado"] == "entregado"
    assert caja.despertados == []
    [vivo] = triggers.listar(caja.raiz)
    assert vivo["texto"] == "Te aviso cuando te escriba Rosa"
    finales = [e["payload"]["texto"] for e in chat_app.DiarioChat(caja.raiz).desde(0)
               if e["tipo"] == "final"]
    assert finales == ["Hecho: te aviso cuando te escriba Rosa."]
    # Cualquier otra cosa sigue yendo al modelo.
    pedir(caja, "POST", "/api/chat/mensajes", {"uid": "1f2e3d4c-0000-4000-8000-000000000002",
                                               "texto": "¿Y mañana qué tengo?"})
    assert len(caja.despertados) == 1
