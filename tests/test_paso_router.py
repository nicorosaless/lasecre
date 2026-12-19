import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from test_plugin import Evento, Fuente

from lasecre import paso_router as paso

pytest_plugins = ["test_plugin"]


def test_aprende_solo_estructura_y_relee(tmp_path, monkeypatch):
    s = SimpleNamespace(propietario=7, rutas=SimpleNamespace(raiz_estado=tmp_path))
    actual = {"a.txt": '{"euros": 42}', "b.txt": '{"euros": 50}'}
    monkeypatch.setattr(
        paso,
        "consultar",
        lambda svc, nombres, visor: {
            "status": "read",
            "sources": {n: actual[n] for n in nombres},
        },
    )
    t = "Suma el campo euros de a.txt y b.txt en el editor"
    assert not paso.conocida(tmp_path, 7, paso.analizar(t))
    assert paso.ejecutar(s, t)["respuesta"] == "92"
    assert "euros" not in next(tmp_path.rglob("*.json")).read_text()
    actual.update({"c.txt": '{"saldo":7}', "d.txt": '{"saldo":6}'})
    nuevo = "Suma el campo saldo de c.txt y d.txt en el editor"
    assert paso.conocida(tmp_path, 7, paso.analizar(nuevo))
    assert not paso.conocida(tmp_path, 8, paso.analizar(nuevo))
    assert paso.ejecutar(s, nuevo)["respuesta"] == "13"
    actual["c.txt"] = '{"saldo": 1,"saldo": 2}'
    assert not paso.ejecutar(s, nuevo)["ok"]


@pytest.mark.parametrize(
    "texto",
    [
        "Paga 3 EUR",
        "Lee la primera línea de ../a.txt en el editor",
        "Lee la primera línea de clave.txt en el editor",
        "Suma el campo total de a.txt y A.txt en el editor",
        "Lee la primera línea de a.txt en el editor y envíala",
    ],
)
def test_fuera_de_alcance(texto):
    assert paso.analizar(texto) is None


def _evento():
    return Evento(
        "Lee la primera línea de acta.txt en el editor",
        Fuente(chat_id="7", platform="telegram"),
    )


def _gateway():
    adapter = SimpleNamespace(
        send=AsyncMock(return_value=SimpleNamespace(success=True)),
        handle_message=AsyncMock(),
    )
    return SimpleNamespace(
        adapters={"telegram": adapter}, _is_user_authorized=lambda f: True
    )


def test_router_verifica_identidad_y_alcance(secretaria, monkeypatch):
    monkeypatch.setenv("SECRETARIA_PASO_ROUTER", "activo")
    monkeypatch.setattr(paso, "conocida", lambda *_: True)
    turno = Mock(return_value="OK")
    monkeypatch.setattr(paso, "turno", turno)
    gateway = _gateway()

    async def probar():
        for campo, valor in [
            ("chat_id", "42"),
            ("user_id", "8"),
            ("chat_type", "group"),
            ("platform", "webhook"),
            ("thread_id", "9"),
        ]:
            e = _evento()
            setattr(e.source, campo, valor)
            secretaria.al_entrar(e, gateway)
            assert secretaria._paso_pendiente is None
        e = _evento()
        e.raw_message = SimpleNamespace(forward_origin=True)
        secretaria.al_entrar(e, gateway)
        assert secretaria._paso_pendiente is None
        gateway._is_user_authorized = lambda _: False
        secretaria.al_entrar(_evento(), gateway)
        assert secretaria._paso_pendiente is None
        turno.assert_not_called()

    asyncio.run(probar())


@pytest.mark.parametrize("resultado", ["dato actual", None])
def test_router_y_reentrada(secretaria, monkeypatch, resultado):
    monkeypatch.setenv("SECRETARIA_PASO_ROUTER", "activo")
    monkeypatch.setattr(paso, "conocida", lambda *_: True)
    monkeypatch.setattr(paso, "turno", lambda *_: resultado)
    gateway = _gateway()
    a = gateway.adapters["telegram"]

    async def probar():
        e = _evento()
        assert secretaria.al_entrar(e, gateway)["action"] == "skip"
        await secretaria._paso_pendiente
        if resultado:
            a.send.assert_awaited_once_with("7", resultado, reply_to="501")
            a.handle_message.assert_not_called()
        else:
            a.handle_message.assert_awaited_once_with(e)
            assert not secretaria.al_entrar(e, gateway)

    asyncio.run(probar())


def test_sin_modulo_y_sin_reserva(secretaria, monkeypatch):
    from lasecre import modulo as modulos
    from lasecre.servicio import Servicio

    monkeypatch.setenv("SECRETARIA_PASO_ROUTER", "activo")
    monkeypatch.setattr(paso, "conocida", lambda *_: True)
    monkeypatch.setattr(modulos, "herramientas_publicadas", lambda _: frozenset())

    async def probar():
        assert not secretaria.al_entrar(_evento(), _gateway())
        assert secretaria._paso_pendiente is None

    asyncio.run(probar())
    with Servicio(rutas=secretaria.rutas, propietario=7) as svc:
        assert svc.escritorio_tomar("ocupado")["ok"]
        assert paso.turno(secretaria.rutas, 7, _evento().text) is None
        assert svc.escritorio_estado()["motivo"] == "ocupado"
        svc.escritorio_soltar()


def test_escritorio_general_requiere_aislamiento(monkeypatch):
    monkeypatch.setenv("DISPLAY", ":0")
    svc = Mock()
    texto = "Lee las ventanas del escritorio aislado"
    assert paso.analizar(texto) is None
    assert not paso.ejecutar(svc, texto)["ok"]
    svc.driver.sesion.assert_not_called()
