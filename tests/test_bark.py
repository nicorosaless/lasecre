"""Bark como canal propio, cifrado de extremo a extremo (plan-secre-bark, punto 6)."""

from __future__ import annotations

import json

import pytest

from lasecre import bark
from tests.bark_falso import CLAVE, BarkFalso


@pytest.fixture
def servidor():
    falso = BarkFalso()
    yield falso
    falso.cerrar()


def test_cifrar_es_lo_que_documenta_bark():
    """El ejemplo de docs/en-us/encryption.md, en AES-128-CBC, da su mismo texto."""
    hecho = bark.cifrar('{"body": "test", "sound": "birdsong"}', "1234567890123456",
                        "1111111111111111")
    assert hecho == "d3QhjQjP5majvNt5CjsvFWwqqj2gKl96RFj5OO+u6ynTt7lkyigDYNA3abnnCLpr"


def test_cifrar_y_descifrar_con_aes_256():
    texto = json.dumps({"markdown": "**hola** ñ ✅"}, ensure_ascii=False)
    cifrado = bark.cifrar(texto, CLAVE, "abcdefghijklmnop")
    assert "hola" not in cifrado
    assert bark.descifrar(cifrado, CLAVE, "abcdefghijklmnop") == texto


def test_la_config_sale_del_env_y_no_enseña_la_clave(tmp_path, servidor):
    ruta = tmp_path / "bark.env"
    servidor.env(ruta)
    config = bark.Config.leer(ruta)
    assert config.url == servidor.url and config.cifra
    assert CLAVE not in repr(config) and CLAVE not in str(config)


def test_sin_fichero_o_sin_url_no_hay_config(tmp_path):
    assert bark.Config.leer(tmp_path / "no-existe.env") is None
    (tmp_path / "b.env").write_text("OTRA=1\n")
    assert bark.Config.leer(tmp_path / "b.env") is None


@pytest.mark.parametrize("mala", ["corta", "x" * 33])
def test_una_clave_que_no_mide_32_no_cifra(tmp_path, mala):
    (tmp_path / "b.env").write_text(f"BARK_URL=http://127.0.0.1:9/x\nBARK_CIFRADO_CLAVE={mala}\n")
    config = bark.Config.leer(tmp_path / "b.env")
    assert config is not None and not config.cifra


def test_enviar_va_cifrado_y_fuera_solo_queda_el_id(tmp_path, servidor):
    servidor.env(tmp_path / "bark.env")
    canal = bark.Bark(bark.Config.leer(tmp_path / "bark.env"))
    canal.enviar({"title": "CI rojo", "markdown": "**test** falla", "group": "ci",
                  "level": "active", "id": "s123", "icon": "https://x/i.png"})
    [crudo] = servidor.recibidos
    assert set(crudo) == {"ciphertext", "iv", "id"}
    assert crudo["id"] == "s123" and len(crudo["iv"]) == 16
    assert "CI rojo" not in json.dumps(crudo)
    [visto] = servidor.descifrados()
    assert visto["markdown"] == "**test** falla" and visto["group"] == "ci"


def test_cada_push_lleva_un_iv_distinto(tmp_path, servidor):
    servidor.env(tmp_path / "bark.env")
    canal = bark.Bark(bark.Config.leer(tmp_path / "bark.env"))
    canal.enviar({"title": "a", "body": "a", "id": "1"})
    canal.enviar({"title": "a", "body": "a", "id": "1"})
    assert servidor.recibidos[0]["iv"] != servidor.recibidos[1]["iv"]


def test_sin_clave_no_sale_nada(tmp_path, servidor):
    servidor.env(tmp_path / "bark.env", clave=False)
    canal = bark.Bark(bark.Config.leer(tmp_path / "bark.env"))
    assert not canal.disponible
    with pytest.raises(bark.SinClave):
        canal.enviar({"title": "x", "body": "y"})
    assert servidor.recibidos == []


def test_borrar_manda_id_y_delete_sin_contenido(tmp_path, servidor):
    servidor.env(tmp_path / "bark.env")
    bark.Bark(bark.Config.leer(tmp_path / "bark.env")).borrar("s123")
    assert servidor.recibidos == [{"id": "s123", "delete": "1"}]


def test_bark_caido_lanza_sin_la_clave_ni_el_cuerpo(tmp_path, servidor):
    servidor.env(tmp_path / "bark.env")
    servidor.caido = True
    canal = bark.Bark(bark.Config.leer(tmp_path / "bark.env"))
    with pytest.raises(bark.BarkError) as error:
        canal.enviar({"title": "secreto del cuerpo", "body": "x", "id": "1"})
    assert CLAVE not in str(error.value) and "secreto del cuerpo" not in str(error.value)


def test_el_id_es_estable_y_no_enseña_la_clave():
    assert bark.id_de("gmail:hilo-1") == bark.id_de("gmail:hilo-1")
    assert bark.id_de("gmail:hilo-1") != bark.id_de("gmail:hilo-2")
    assert "hilo" not in bark.id_de("gmail:hilo-1")


def test_bark_env_sale_del_home_de_la_cuenta_y_no_de_home(monkeypatch, tmp_path):
    """Los crons de Hermes corren con HOME en el home del perfil."""
    import pwd

    monkeypatch.delenv("SECRETARIA_BARK_ENV")
    monkeypatch.setenv("SECRETARIA_LEGADO", str(tmp_path / "sin-legado.json"))
    monkeypatch.setenv("HOME", str(tmp_path))
    real = pwd.getpwuid(__import__("os").getuid()).pw_dir
    assert str(bark.ruta_env()) == f"{real}/.config/lasecre/bark.env"


def test_bark_env_de_la_caja_del_autor_sale_de_su_legado(monkeypatch, tmp_path):
    import json
    import pwd

    monkeypatch.delenv("SECRETARIA_BARK_ENV")
    legado = tmp_path / "legado.json"
    legado.write_text(json.dumps({"bark_env": "~/.config/otra/bark.env"}))
    monkeypatch.setenv("SECRETARIA_LEGADO", str(legado))
    real = pwd.getpwuid(__import__("os").getuid()).pw_dir
    assert str(bark.ruta_env()) == f"{real}/.config/otra/bark.env"


def test_la_clave_no_va_en_la_linea_de_comandos(monkeypatch):
    """Antes `openssl enc -K <hex>`: la clave se veía en `ps`. Ya no sale del proceso."""
    import subprocess

    def prohibido(*_a, **_k):
        raise AssertionError("cifrar no lanza procesos")

    monkeypatch.setattr(subprocess, "run", prohibido)
    monkeypatch.setattr(subprocess, "Popen", prohibido)
    cifrado = bark.cifrar("hola", CLAVE, "abcdefghijklmnop")
    assert bark.descifrar(cifrado, CLAVE, "abcdefghijklmnop") == "hola"


def test_descifrar_con_otra_clave_falla_sin_enseñarla():
    cifrado = bark.cifrar("hola", CLAVE, "abcdefghijklmnop")
    otra = "z" * 32
    with pytest.raises(bark.BarkError) as error:
        bark.descifrar(cifrado, otra, "abcdefghijklmnop")
    assert otra not in str(error.value) and CLAVE not in str(error.value)
