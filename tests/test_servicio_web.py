"""`web_*` en el `Servicio`: captura en memoria, aprobación y `pedir_dato` a la pestaña web."""
from __future__ import annotations

import pytest
from ayudas import instalar_stub
from test_servicio import BotFalso, responder_2fa
from test_web import PNG, Pestana, pagina

from lasecre.cua import CuaDriver
from lasecre.rutas import Rutas
from lasecre.servicio import SecretariaError, Servicio
from lasecre.web import SELECTOR_CODIGO, Web


@pytest.fixture
def bot():
    return BotFalso()


@pytest.fixture
def servicio(tmp_path, bot, reloj):
    stub, _registro, entorno = instalar_stub(tmp_path)
    driver = CuaDriver(binario=stub, entorno={**entorno, "PATH": "/usr/bin"})
    rutas = Rutas(raiz_estado=tmp_path / "estado")
    with Servicio(rutas, driver=driver, telegram=bot, reloj=reloj.ahora, propietario=7,
                  intervalo_s=0.01) as s:
        yield s


class PestanaConCampo(Pestana):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.hosts_vistos = []

    def tiene_campo(self, selector):
        return selector == SELECTOR_CODIGO and self.actual["otp"]


def _con_pestanas(servicio, **pestanas):
    todas = {n: Pestana(pagina("about:blank")) for n in ("raco", "helium")} | pestanas
    web = servicio._web()
    web._pestana_de = lambda navegador: todas[navegador]
    web.pausa = lambda: None
    return todas


def test_web_captura_se_manda_desde_memoria_sin_dejar_ficheros(servicio, bot):
    _con_pestanas(servicio, helium=Pestana(pagina("about:blank")))
    servicio.web_abrir("https://example.com/")
    salida = servicio.web_captura("así va")
    assert salida["ok"] and salida["enviada"] and "png" not in salida
    assert bot.fotos == [(PNG, "así va")]
    assert not list(servicio.rutas.evidencia.rglob("*.png"))


def test_web_captura_de_un_login_no_sale(servicio, bot):
    _con_pestanas(servicio, helium=Pestana(pagina("https://example.com/", password=True)))
    servicio.web_abrir("https://example.com/")
    salida = servicio.web_captura("x")
    assert salida["ok"] is False and bot.fotos == []


def test_un_pago_sin_si_manda_evidencia_y_no_pulsa(servicio, bot, monkeypatch):
    p = Pestana(pagina("https://tienda.example/carrito", titulo="Tienda · Carrito"))
    p.descripciones[5] = {"etiqueta": "Pagar ahora", "resumen": "Total 14,50 €", "enlace": ""}
    _con_pestanas(servicio, helium=p)
    pedidas = []
    monkeypatch.setattr(servicio, "solicitar_aprobacion",
                        lambda accion, detalle, **_: pedidas.append((accion, detalle))
                        or {"ok": False, "aprobado": False, "estado": "rechazada"})
    servicio.web_abrir("https://tienda.example/carrito")
    salida = servicio.web_pulsar(5)
    assert salida["ok"] is False and p.clics == []
    assert pedidas[0][0] == "irreversible" and "tienda.example" in pedidas[0][1]
    assert len(bot.fotos) == 1 and "Antes de aprobar" in bot.fotos[0][1]


def test_pedir_dato_lleva_el_codigo_a_la_pestana_web_con_el_dominio_fijado(servicio):
    p = PestanaConCampo(pagina("https://login.example.com/2fa", otp=True))
    _con_pestanas(servicio, helium=p)
    servicio.web_abrir("https://login.example.com/2fa")
    responder_2fa(servicio, "54321")
    salida = servicio.pedir_dato("codigo", "entrar en Ejemplo", "chrome", selector=SELECTOR_CODIGO,
                                 pestana="web", timeout_s=5)
    assert salida["ok"] and salida["entregado"] == "chrome"
    assert p.rellenos == [(SELECTOR_CODIGO, "54321", True, ("login.example.com",))]
    assert "54321" not in repr(salida)
    asunto = servicio.almacen.conexion.execute("SELECT asunto FROM solicitudes").fetchone()[0]
    assert "login.example.com" in asunto


def test_pedir_dato_a_la_pestana_web_sin_pestana_no_molesta_a_marta(servicio):
    _con_pestanas(servicio)
    with pytest.raises(SecretariaError):
        servicio.pedir_dato("codigo", "x", "chrome", selector=SELECTOR_CODIGO, pestana="web")
    assert servicio.almacen.pendientes(servicio.reloj()) == ()


def test_un_solo_driver_web_por_servicio(servicio):
    assert servicio._web() is servicio._web() and isinstance(servicio._web(), Web)
