"""`lasecre.clave_apns`: guardar y cambiar la clave APNs sin que su contenido salga."""

from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from lasecre import clave_apns

RAIZ = Path(__file__).resolve().parent.parent


def _der_len(n: int) -> bytes:
    return bytes([n]) if n < 0x80 else bytes([0x81, n])


def _tlv(tag: int, valor: bytes) -> bytes:
    return bytes([tag]) + _der_len(len(valor)) + valor


def pem_ec(curva: bytes = clave_apns._OID_P256, escalar: bytes | None = None) -> bytes:
    """Una PKCS#8 EC de usar y tirar, montada a mano (el test no necesita `cryptography`)."""
    escalar = escalar or os.urandom(32)
    ec_priv = _tlv(0x30, _tlv(0x02, b"\x01") + _tlv(0x04, escalar))
    algoritmo = _tlv(0x30, clave_apns._OID_EC + curva)
    der = _tlv(0x30, _tlv(0x02, b"\x00") + algoritmo + _tlv(0x04, ec_priv))
    cuerpo = base64.encodebytes(der).decode().strip()
    return f"-----BEGIN PRIVATE KEY-----\n{cuerpo}\n-----END PRIVATE KEY-----\n".encode()


@pytest.fixture
def origen(tmp_path: Path) -> Path:
    ruta = tmp_path / "descargas" / "AuthKey_ABCDE12345.p8"
    ruta.parent.mkdir()
    ruta.write_bytes(pem_ec())
    return ruta


@pytest.fixture
def raiz(tmp_path: Path) -> Path:
    r = tmp_path / "estado"
    r.mkdir()
    return r


def _todo_el_texto(*cosas) -> str:
    return "\n".join(json.dumps(c, ensure_ascii=False) if not isinstance(c, str) else c for c in cosas)


def test_instala_con_permisos_y_sin_contenido_en_la_salida(tmp_path, origen, raiz):
    from lasecre import instancia

    destino = tmp_path / "config" / "lasecre" / "apns"
    salida = clave_apns.instalar(origen, raiz, equipo="TEAM123456", topic="com.ejemplo.app", destino=destino)
    assert salida["ok"] is True and salida["kid"] == "ABCDE12345"
    guardada = destino / "AuthKey_ABCDE12345.p8"
    assert guardada.read_bytes() == origen.read_bytes()
    assert guardada.stat().st_mode & 0o777 == 0o600
    assert destino.stat().st_mode & 0o777 == 0o700
    assert sorted(x.name for x in destino.iterdir()) == ["AuthKey_ABCDE12345.p8"]  # nada más
    inst = instancia.leer(raiz)
    assert (inst.apns_kid, inst.apns_equipo, inst.apns_topic) == ("ABCDE12345", "TEAM123456", "com.ejemplo.app")
    toml = instancia.ruta(raiz).read_text()
    assert "[apns]" in toml and 'kid = "ABCDE12345"' in toml
    cuerpo = origen.read_text().splitlines()[1]
    assert cuerpo[:16] not in _todo_el_texto(salida, toml)


def test_cambiar_la_clave_quita_la_vieja_y_el_jwt(tmp_path, origen, raiz):
    destino = tmp_path / "apns"
    clave_apns.instalar(origen, raiz, equipo="TEAM123456", topic="com.ejemplo.app", destino=destino)
    (destino / "jwt.json").write_text("{}")
    nueva = tmp_path / "AuthKey_ZZZZZ99999.p8"
    nueva.write_bytes(pem_ec())
    salida = clave_apns.instalar(nueva, raiz, equipo="TEAM123456", topic="com.ejemplo.app", destino=destino)
    assert salida["ok"] and salida["kid"] == "ZZZZZ99999"
    assert sorted(p.name for p in destino.iterdir()) == ["AuthKey_ZZZZZ99999.p8"]


def test_borrar_original(tmp_path, origen, raiz):
    clave_apns.instalar(origen, raiz, equipo="TEAM123456", topic="com.ejemplo.app",
                        destino=tmp_path / "apns", borrar_original=True)
    assert not origen.exists()


@pytest.mark.parametrize("contenido, motivo", [
    (b"hola", "BEGIN PRIVATE KEY"),
    (b"-----BEGIN PRIVATE KEY-----\n%%%\n-----END PRIVATE KEY-----\n", "base64"),
    (pem_ec(curva=bytes.fromhex("06052b81040022")), "P-256"),  # secp384r1
    (b"x" * 10_000, "demasiado grande"),
])
def test_rechaza_lo_que_no_es_una_p8_sin_ensenarlo(tmp_path, raiz, contenido, motivo):
    ruta = tmp_path / "AuthKey_ABCDE12345.p8"
    ruta.write_bytes(contenido)
    with pytest.raises(clave_apns.ClaveInvalida) as exc:
        clave_apns.instalar(ruta, raiz, equipo="TEAM123456", topic="com.ejemplo.app", destino=tmp_path / "apns")
    assert motivo in str(exc.value)
    assert not (tmp_path / "apns").exists() or not list((tmp_path / "apns").iterdir())
    from lasecre import instancia
    assert instancia.leer(raiz) is None


def test_sin_kid_en_el_nombre_pide_kid(tmp_path, raiz):
    ruta = tmp_path / "clave.p8"
    ruta.write_bytes(pem_ec())
    with pytest.raises(clave_apns.ClaveInvalida, match="--kid"):
        clave_apns.instalar(ruta, raiz, equipo="TEAM123456", topic="com.ejemplo.app", destino=tmp_path / "a")
    salida = clave_apns.instalar(ruta, raiz, kid="abcde12345", equipo="TEAM123456", topic="com.ejemplo.app",
                                 destino=tmp_path / "a")
    assert salida["kid"] == "ABCDE12345"


def test_estado(tmp_path, origen, raiz):
    destino = tmp_path / "apns"
    assert clave_apns.estado(raiz, destino)["ok"] is False
    clave_apns.instalar(origen, raiz, equipo="", topic="com.ejemplo.app", destino=destino)
    falta_equipo = clave_apns.estado(raiz, destino)
    assert not falta_equipo["ok"] and "--equipo" in falta_equipo["arreglo"]
    clave_apns.instalar(origen, raiz, equipo="TEAM123456", topic="com.ejemplo.app", destino=destino)
    os.chmod(destino / "AuthKey_ABCDE12345.p8", 0o644)
    assert "permisos" in clave_apns.estado(raiz, destino)["detalle"]
    os.chmod(destino / "AuthKey_ABCDE12345.p8", 0o600)
    assert clave_apns.estado(raiz, destino)["ok"] is True


def test_el_repo_trae_la_clave_compartida():
    d = clave_apns.defecto()
    assert d == {"topic": "com.nicorosales.naru", "equipo": "WBTW48ZU96", "kid": "FSZQ684VML"}


def test_desde_pw_directo_a_su_sitio(tmp_path, raiz, monkeypatch):
    import base64

    pem = pem_ec()
    pw = tmp_path / "pw"
    pw.write_text("#!/bin/sh\n[ \"$1 $2 $3\" = 'get lasecre-apns-p8 --stdout' ] || exit 1\n"
                  f"echo '{base64.b64encode(pem).decode()}'\n")
    pw.chmod(0o755)
    monkeypatch.setenv("LASECRE_PW", str(pw))
    destino = tmp_path / "apns"
    salida = clave_apns.instalar_desde_pw(raiz, destino=destino)
    assert salida["ok"] and salida["kid"] == "FSZQ684VML" and salida["equipo"] == "WBTW48ZU96"
    assert (destino / "AuthKey_FSZQ684VML.p8").read_bytes() == pem
    assert sorted(x.name for x in destino.iterdir()) == ["AuthKey_FSZQ684VML.p8"]
    with pytest.raises(clave_apns.ClaveInvalida, match="otra"):
        clave_apns.instalar_desde_pw(raiz, "otra", destino=destino)


def test_cli_setup_apns_no_imprime_la_clave(tmp_path, origen):
    env = {**os.environ, "HOME": str(tmp_path), "XDG_CONFIG_HOME": str(tmp_path / "cfg"),
           "SECRETARIA_RAIZ_ESTADO": str(tmp_path / "estado"), "PYTHONPATH": str(RAIZ)}
    r = subprocess.run([sys.executable, "-m", "lasecre.cli", "setup", "apns", "--p8", str(origen),
                        "--equipo", "TEAM123456"], capture_output=True, text=True, env=env, cwd=tmp_path)
    assert r.returncode == 0, r.stderr
    salida = json.loads(r.stdout)
    assert salida["ok"] is True and salida["kid"] == "ABCDE12345"
    cuerpo = origen.read_text().splitlines()[1]
    assert cuerpo[:16] not in r.stdout + r.stderr
    assert (tmp_path / "cfg" / "lasecre" / "apns" / "AuthKey_ABCDE12345.p8").exists()
    assert 'kid = "ABCDE12345"' in (tmp_path / "estado" / "instancia.toml").read_text()

    r = subprocess.run([sys.executable, "-m", "lasecre.cli", "setup", "apns", "--p8",
                        str(tmp_path / "no-existe.p8")], capture_output=True, text=True, env=env, cwd=tmp_path)
    assert r.returncode == 1
    assert json.loads(r.stdout)["ok"] is False


def test_pegada_por_la_entrada_usa_el_id_de_la_app(tmp_path, raiz, monkeypatch, capsys):
    """El `.p8` está en el portátil y la secre en un servidor: se pega, sin fichero que copiar."""
    import io
    from types import SimpleNamespace

    from lasecre import cli

    pem = pem_ec()
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setattr(cli, "_entorno", lambda: SimpleNamespace(raiz=raiz))
    monkeypatch.setattr(sys, "stdin", SimpleNamespace(buffer=io.BytesIO(pem)))
    assert cli.main(["setup", "apns", "--p8-stdin"]) == 0
    kid = clave_apns.defecto()["kid"]
    assert (tmp_path / "config" / "lasecre" / "apns" / f"AuthKey_{kid}.p8").read_bytes() == pem
    assert pem.decode().splitlines()[1][:16] not in capsys.readouterr().out
