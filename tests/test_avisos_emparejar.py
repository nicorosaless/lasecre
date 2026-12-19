"""`secre-avisos-emparejar`: el enlace para emparejar la app, por el bot y sin dejar rastro."""

from __future__ import annotations

import importlib.machinery
import importlib.util
import stat
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from lasecre import apns

RUTA = Path(__file__).resolve().parent.parent / "scripts" / "secre-avisos-emparejar"


class Bot:
    """`avisos.CanalBot` de mentira: apunta lo que manda y lo que borra."""

    def __init__(self, falla=False):
        self.envios, self.borrados, self.falla = [], [], falla

    def enviar(self, destino, texto, teclado=None, silencioso=False, html=False):
        if self.falla:
            raise RuntimeError("sendMessage: HTTP 400 " + texto)
        self.envios.append({"destino": destino, "texto": texto, "teclado": teclado, "html": html})
        return "321"

    def borrar(self, destino, mensaje):
        self.borrados.append((destino, mensaje))


@pytest.fixture
def m(tmp_path, monkeypatch):
    monkeypatch.setenv("SECRETARIA_AVISOS_CLAVE", str(tmp_path / "avisos-clave"))
    toml = tmp_path / "avisos.toml"
    toml.write_text('chat = "12345"\n')
    monkeypatch.setenv("SECRETARIA_AVISOS_TOML", str(toml))
    monkeypatch.delenv("SECRETARIA_PAGINAS_URL", raising=False)
    from lasecre import apns, instancia

    instancia.cambiar(tmp_path / "estado", url="https://caja.ejemplo.ts.net:8469")
    monkeypatch.setattr(apns, "_url_instancia", lambda: instancia.url_publica(tmp_path / "estado"))
    cargador = importlib.machinery.SourceFileLoader("secre_avisos_emparejar", str(RUTA))
    spec = importlib.util.spec_from_loader("secre_avisos_emparejar", cargador)
    modulo = importlib.util.module_from_spec(spec)
    cargador.exec_module(modulo)
    return modulo


def _enlace(texto: str) -> str:
    import html

    return html.unescape(texto.split("<code>")[1].split("</code>")[0])


def test_manda_el_enlace_al_chat_de_avisos_y_programa_el_borrado(m, tmp_path, capsys):
    bot, programados = Bot(), []
    assert m.main([], canal=bot, programar=lambda msg, dest: programados.append((msg, dest)) or True) == 0
    [envio] = bot.envios
    assert envio["destino"] == "telegram:12345" and envio["html"] is True
    emp = apns.leer_emparejamiento()
    assert stat.S_IMODE((tmp_path / "avisos-clave").stat().st_mode) == 0o600
    enlace = urlsplit(_enlace(envio["texto"]))
    assert (enlace.scheme, enlace.netloc) == ("secreavisos", "emparejar")
    consulta = parse_qs(enlace.query)
    assert consulta["clave"] == [apns.b64url(emp.clave)] and consulta["token"] == [emp.token]
    assert consulta["base"] == ["https://caja.ejemplo.ts.net:8469"]
    assert "emparejar Avisos" in envio["texto"] and "10 min" in envio["texto"]
    assert programados == [("321", "telegram:12345")]
    salida = capsys.readouterr()
    for secreto in (emp.token, apns.b64url(emp.clave), "secreavisos://"):
        assert secreto not in salida.out + salida.err


def test_dos_veces_es_la_misma_clave_y_rotar_la_cambia(m):
    bot = Bot()
    m.main([], canal=bot, programar=lambda *a: True)
    m.main([], canal=bot, programar=lambda *a: True)
    primero, segundo = (_enlace(e["texto"]) for e in bot.envios)
    assert primero == segundo
    m.main(["--rotar"], canal=bot, programar=lambda *a: True)
    assert _enlace(bot.envios[-1]["texto"]) != primero
    assert "deja de valer" in bot.envios[-1]["texto"]


def test_en_seco_no_crea_ni_manda_nada(m, tmp_path, capsys):
    bot = Bot()
    assert m.main(["--seco"], canal=bot, listo=lambda: True) == 0
    assert m.main(["--seco", "--rotar"], canal=bot, listo=lambda: True) == 0
    assert bot.envios == [] and not (tmp_path / "avisos-clave").exists()
    assert "mandaría" in capsys.readouterr().out
    assert m.main(["--seco"], canal=bot, listo=lambda: False) == 1
    assert "no mandaría" in capsys.readouterr().out


def test_en_seco_con_clave_no_la_enseña(m, capsys):
    emp = apns.emparejamiento()
    m.main(["--seco"], canal=Bot(), listo=lambda: True)
    salida = capsys.readouterr()
    assert "ya hay" in salida.out and emp.token not in salida.out + salida.err


def test_si_telegram_falla_no_enseña_el_enlace(m, capsys):
    assert m.main([], canal=Bot(falla=True), programar=lambda *a: True) == 1
    emp = apns.leer_emparejamiento()
    salida = capsys.readouterr()
    assert "RuntimeError" in salida.err and emp.token not in salida.out + salida.err


def test_sin_borrado_programado_lo_dice(m, capsys):
    assert m.main([], canal=Bot(), programar=lambda *a: False) == 0
    assert "bórralo a mano" in capsys.readouterr().err


def test_borrar_quita_el_mensaje(m):
    bot = Bot()
    assert m.main(["--borrar", "321", "--destino", "telegram:12345"], canal=bot) == 0
    assert bot.borrados == [("telegram:12345", "321")]


def test_programar_borrado_no_lleva_secretos_en_argv(m, monkeypatch):
    vistos = []

    class Proceso:
        returncode = 0

    monkeypatch.setattr(m.shutil, "which", lambda _: "/usr/bin/systemd-run")
    monkeypatch.setattr(m.subprocess, "run", lambda argv, **kw: vistos.append(argv) or Proceso())
    assert m.programar_borrado("321", "telegram:12345")
    [argv] = vistos
    assert "--on-active=600" in argv and argv[-4:] == ["--borrar", "321", "--destino",
                                                       "telegram:12345"]
    assert not any("secreavisos" in a or "clave" in a for a in argv)
