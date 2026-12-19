"""`lasecre.boveda`: guardar en `pw` sin que un valor toque argv.

El `sops` de aquí es un doble: apunta su argv y su stdin en ficheros del test y
devuelve un JSON «cifrado» con `url` y `hosts` en claro, como el de verdad.
"""
from __future__ import annotations

import json
import stat
import textwrap

import pytest

from lasecre.boveda import BovedaError, GuardarPw, existe

SECRETO = "Pa55-w0rd!sup3r"
TOTP = "JBSWY3DPEHPK3PXP"


@pytest.fixture
def sops_falso(tmp_path):
    registro = tmp_path / "sops-registro.jsonl"
    script = tmp_path / "bin" / "sops"
    script.parent.mkdir()
    script.write_text(textwrap.dedent(f"""\
        #!/usr/bin/env python3
        import json, sys
        entrada = sys.stdin.read()
        with open({str(registro)!r}, "a") as fh:
            fh.write(json.dumps({{"argv": sys.argv[1:], "stdin": entrada}}) + "\\n")
        if sys.argv[1] == "encrypt":
            datos = json.loads(entrada)
            cifrado = {{k: (v if k in ("url", "hosts") else "ENC[AES256_GCM,data:xx]")
                        for k, v in datos.items()}}
            cifrado["sops"] = {{"age": [], "unencrypted_regex": "^(url|hosts)$"}}
            print(json.dumps(cifrado))
        elif sys.argv[1] == "set":
            pass
        else:
            sys.exit(3)
        """))
    script.chmod(0o755)
    return script, registro


def _llamadas(registro):
    return [json.loads(linea) for linea in registro.read_text().splitlines()]


def test_entrada_nueva_va_por_stdin_y_devuelve_solo_metadatos(tmp_path, sops_falso):
    sops, registro = sops_falso
    almacen = tmp_path / "pw"
    almacen.mkdir()
    salida = GuardarPw(almacen, sops=str(sops)).guardar(
        "ejemplo", "https://login.example.com/entrar", ["sso.example.com"],
        {"username": "marta", "password": SECRETO, "totp": TOTP})
    assert salida == {"ok": True, "estado": "guardado", "entrada": "ejemplo", "accion": "nueva",
                      "hosts": ["login.example.com", "sso.example.com"],
                      "campos": ["password", "totp", "username"]}
    assert SECRETO not in repr(salida) and TOTP not in repr(salida)
    (llamada,) = _llamadas(registro)
    assert SECRETO not in " ".join(llamada["argv"]) and TOTP not in " ".join(llamada["argv"])
    assert llamada["argv"][-1] == "/dev/stdin"
    assert "entries/ejemplo.sops.json" in llamada["argv"]
    assert json.loads(llamada["stdin"])["password"] == SECRETO
    fichero = almacen / "entries" / "ejemplo.sops.json"
    assert stat.S_IMODE(fichero.stat().st_mode) == 0o600
    assert SECRETO not in fichero.read_text()
    assert existe("ejemplo", almacen)


def test_entrada_existente_se_actualiza_campo_a_campo_con_value_stdin(tmp_path, sops_falso):
    sops, registro = sops_falso
    almacen = tmp_path / "pw"
    (almacen / "entries").mkdir(parents=True)
    (almacen / "entries" / "ejemplo.sops.json").write_text(json.dumps(
        {"url": "https://login.example.com", "password": "ENC[...]", "sops": {}}))
    salida = GuardarPw(almacen, sops=str(sops)).guardar("ejemplo", "", ["otra.example.com"],
                                                        {"password": SECRETO})
    assert salida["accion"] == "actualizada" and salida["entrada"] == "ejemplo"
    llamadas = _llamadas(registro)
    assert llamadas[0]["argv"] == ["set", "--value-stdin", "entries/ejemplo.sops.json", '["password"]']
    assert json.loads(llamadas[0]["stdin"]) == SECRETO
    assert llamadas[1]["argv"][-1] == '["hosts"]'
    for llamada in llamadas:
        assert SECRETO not in " ".join(llamada["argv"])


def test_fallos_sin_citar_la_salida(tmp_path, sops_falso):
    sops, _ = sops_falso
    with pytest.raises(BovedaError, match="almacén"):
        GuardarPw(tmp_path / "pw", sops=str(sops)).guardar("x", "https://a.example", [],
                                                           {"password": SECRETO})
    (tmp_path / "pw").mkdir()
    with pytest.raises(BovedaError, match="url"):
        GuardarPw(tmp_path / "pw", sops=str(sops)).guardar("nueva", "", [], {"password": SECRETO})
    with pytest.raises(BovedaError):
        GuardarPw(tmp_path / "pw", sops=str(sops)).guardar("../x", "https://a.example", [],
                                                           {"password": SECRETO})
    with pytest.raises(BovedaError):
        GuardarPw(tmp_path / "pw", sops=str(sops)).guardar("x", "https://a.example", [],
                                                           {"url": SECRETO})
    roto = tmp_path / "roto"
    roto.write_text(f"#!/bin/sh\necho {SECRETO} >&2\nexit 1\n")
    roto.chmod(0o755)
    with pytest.raises(BovedaError) as error:
        GuardarPw(tmp_path / "pw", sops=str(roto)).guardar("x", "https://a.example", [],
                                                           {"password": SECRETO})
    assert SECRETO not in str(error.value)
