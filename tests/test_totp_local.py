import json
import traceback

import pytest

from lasecre_upc.totp_local import AutenticadorError, AutenticadorLocal, CredencialesLocales, generar_codigo, main


@pytest.mark.parametrize("instante,esperado", [
    (59, "287082"), (1111111109, "081804"), (1111111111, "050471"),
    (1234567890, "005924"), (2000000000, "279037"), (20000000000, "353130"),
])
def test_totp_sha1_coincide_con_vectores_rfc6238_en_seis_digitos(instante, esperado):
    # Clave pública de los vectores RFC 6238, codificada en base32.
    codigo = generar_codigo("GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ", instante)
    assert codigo.revelar() == esperado
    assert esperado not in repr(codigo)


def proveedor(tmp_path, *, falla=False, secret="GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"):  # gitleaks:allow (falso)
    configuracion = tmp_path / "totp.sops.json"
    configuracion.write_text("encrypted placeholder")
    configuracion.chmod(0o600)
    sops = tmp_path / "sops"
    sops.write_text("#!/usr/bin/env python3\nimport sys\n"
        + ("print('SECRET-MUST-NOT-LEAK', file=sys.stderr)\nsys.exit(1)\n" if falla
           else "print(" + repr(json.dumps({"secret": secret})) + ")\n"))
    sops.chmod(0o700)
    return AutenticadorLocal(configuracion, sops=sops)


def test_configuracion_cifrada_produce_codigo_sin_revelarlo_en_estado(tmp_path):
    autenticador = proveedor(tmp_path)
    assert autenticador.codigo(59).revelar() == "287082"
    assert autenticador.comprobar() == {"ok": True, "estado": "configurado_localmente"}


def test_un_error_de_descifrado_no_filtra_salida_externa(tmp_path):
    with pytest.raises(AutenticadorError) as error:
        proveedor(tmp_path, falla=True).codigo()
    assert "SECRET-MUST-NOT-LEAK" not in "".join(traceback.format_exception(error.value))
    assert error.value.__context__ is None


def test_configuracion_legible_por_otros_se_rechaza(tmp_path):
    autenticador = proveedor(tmp_path)
    autenticador.configuracion.chmod(0o644)
    with pytest.raises(AutenticadorError, match="permisos"):
        autenticador.codigo()


def test_clave_invalida_no_aparece_en_la_excepcion(tmp_path):
    with pytest.raises(AutenticadorError) as error:
        proveedor(tmp_path, secret="SECRET-MUST-NOT-LEAK").codigo()
    assert "SECRET-MUST-NOT-LEAK" not in str(error.value)


def test_confirmar_no_muestra_codigo_en_un_canal_capturado(monkeypatch, capsys):
    monkeypatch.setattr("sys.argv", ["secre-auth", "confirmar"])
    assert main() == 1
    respuesta = json.loads(capsys.readouterr().out)
    assert respuesta["ok"] is False
    assert "terminal humana" in respuesta["mensaje"]


def test_login_cifrado_preserva_password_y_no_lo_expone(tmp_path):
    configuracion = tmp_path / "login.sops.json"
    configuracion.write_text("encrypted placeholder")
    configuracion.chmod(0o600)
    sops = tmp_path / "sops"
    sops.write_text("#!/usr/bin/env python3\nprint(" + repr(json.dumps({
        "usuario": "marta", "password": " password-test ",
    })) + ")\n")
    sops.chmod(0o700)
    datos = CredencialesLocales(configuracion, sops=sops).cargar()
    assert datos.usuario == "marta"
    assert datos.password.revelar() == " password-test "
    assert "password-test" not in repr(datos)
