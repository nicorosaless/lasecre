"""El almacén `pw` para los logins de `web_*`: dominios sin descifrar y TOTP sin salir."""
from __future__ import annotations

import json
import subprocess

import pytest

from lasecre import pw
from lasecre.pw import CredencialesPw, PwError, host_coincide


def _entrada(almacen, nombre, **datos):
    almacen.mkdir(parents=True, exist_ok=True)
    cuerpo = {"username": "ENC[x]", "password": "ENC[y]", "sops": {}, **datos}
    (almacen / f"{nombre}.sops.json").write_text(json.dumps(cuerpo))


def test_hosts_lee_url_y_hosts_en_claro_sin_llamar_a_pw(tmp_path, monkeypatch):
    _entrada(tmp_path, "miseguro", url="https://areaclientes.miseguro.es",
             hosts=["login.miseguro.es"])
    monkeypatch.setattr(pw.subprocess, "run", lambda *a, **k: pytest.fail("no descifra"))
    entrada = CredencialesPw("miseguro", almacen=tmp_path)
    assert entrada.hosts() == ("areaclientes.miseguro.es", "login.miseguro.es")


def test_una_entrada_sin_url_no_tiene_hosts(tmp_path):
    _entrada(tmp_path, "suelta")
    assert CredencialesPw("suelta", almacen=tmp_path).hosts() == ()


@pytest.mark.parametrize("nombre", ["../fuera", "a/b", "", ".oculta"])
def test_un_nombre_con_ruta_no_sale_del_almacen(tmp_path, nombre):
    with pytest.raises(PwError):
        CredencialesPw(nombre, almacen=tmp_path).hosts()


def test_una_entrada_que_no_existe_es_pwerror(tmp_path):
    with pytest.raises(PwError):
        CredencialesPw("nada", almacen=tmp_path).hosts()


@pytest.mark.parametrize("entrada, pagina, esperado", [
    ("miseguro.es", "login.miseguro.es", True),
    ("login.miseguro.es", "login.miseguro.es", True),
    ("miseguro.es", "miseguro.es.malo.example", False),
    ("miseguro.es", "fakemiseguro.es", False),
    ("", "algo.es", False),
])
def test_host_coincide_como_pw_fill(entrada, pagina, esperado):
    assert host_coincide(entrada, pagina) is esperado


def test_totp_sale_envuelto_y_sin_argv_con_el_valor(tmp_path, monkeypatch):
    llamadas = []

    def run(argv, **_kw):
        llamadas.append(argv)
        return subprocess.CompletedProcess(argv, 0, stdout="123456\n", stderr="")

    monkeypatch.setattr(pw.subprocess, "run", run)
    codigo = CredencialesPw("github", almacen=tmp_path).totp()
    assert codigo.revelar() == "123456"
    assert "123456" not in repr(codigo)
    assert llamadas[0][1:] == ["otp", "github", "--stdout"]


def test_un_totp_raro_o_un_fallo_no_citan_la_salida(tmp_path, monkeypatch):
    def run(argv, **_kw):
        return subprocess.CompletedProcess(argv, 0, stdout="no-es-un-codigo-secreto\n", stderr="")

    monkeypatch.setattr(pw.subprocess, "run", run)
    with pytest.raises(PwError) as exc:
        CredencialesPw("github", almacen=tmp_path).totp()
    assert "secreto" not in str(exc.value)

    def falla(argv, **_kw):
        return subprocess.CompletedProcess(argv, 1, stdout="", stderr="github no tiene totp 654321")

    monkeypatch.setattr(pw.subprocess, "run", falla)
    with pytest.raises(PwError) as exc:
        CredencialesPw("github", almacen=tmp_path).totp()
    assert "654321" not in str(exc.value)
