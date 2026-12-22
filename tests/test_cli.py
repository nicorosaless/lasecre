import json

import pytest

from lasecre import cli
from lasecre.escritorio import Escritorio


@pytest.fixture
def entorno(tmp_path, monkeypatch):
    monkeypatch.setenv("SECRETARIA_RAIZ_ESTADO", str(tmp_path / "estado"))
    monkeypatch.setenv("SECRETARIA_RAIZ_UPC", str(tmp_path / "upc"))
    monkeypatch.setenv("SECRETARIA_PROPIETARIO", "7")
    monkeypatch.setenv("SECRETARIA_DUENO_ESCRITORIO", "hilo:yo")
    return tmp_path


def salida(capsys):
    return json.loads(capsys.readouterr().out)


def test_tomar_y_soltar(entorno, capsys):
    assert cli.main(["tomar", "bajar", "práctica"]) == 0
    assert salida(capsys)["motivo"] == "bajar práctica"
    assert cli.main(["soltar"]) == 0


def test_cua_sin_reserva_no_toca_el_display(entorno, capsys):
    assert cli.main(["cua", "list_windows"]) == 1
    assert salida(capsys)["estado"] == "sin_reserva"


def test_ver_con_el_escritorio_ocupado(entorno, capsys):
    from datetime import datetime, timezone
    otro = Escritorio(entorno / "estado" / "escritorio.json", "secre", lambda: datetime.now(timezone.utc))
    otro.tomar("captura")
    assert cli.main(["ver", "https://raco.fib.upc.edu/"]) == 1
    assert salida(capsys)["dueno"] == "secre"


def test_el_dueno_es_el_worktree(tmp_path):
    assert cli.dueno_por_defecto(tmp_path) == f"hilo:{tmp_path.name}"


# --- secre setup y secre doctor ---------------------------------------------

import io  # noqa: E402
import os  # noqa: E402
import subprocess  # noqa: E402
import sys  # noqa: E402
from pathlib import Path  # noqa: E402

from lasecre import setup  # noqa: E402
from tests.test_setup import CLAVE_COMPOSIO, STATUS_OK, ent  # noqa: E402,F401  (fixture)


@pytest.fixture
def cli_setup(ent, monkeypatch):  # noqa: F811
    monkeypatch.setattr(cli, "_entorno", lambda: ent)
    return ent


def test_setup_composio_lee_la_clave_de_stdin_y_no_la_imprime(cli_setup, capsys, monkeypatch):
    monkeypatch.setattr(sys, "stdin", io.StringIO(CLAVE_COMPOSIO + "\nsobra\n"))
    assert cli.main(["setup", "composio", "--clave-stdin"]) == 0
    salida_ = capsys.readouterr().out
    assert CLAVE_COMPOSIO not in salida_ and len(salida_.strip().splitlines()) == 1
    assert json.loads(salida_)["estado"] == "hecho"
    assert setup.leer_env(cli_setup.env)["COMPOSIO_API_KEY"] == CLAVE_COMPOSIO


def test_setup_modelo_y_modulos(cli_setup, capsys, monkeypatch):
    monkeypatch.setattr(sys, "stdin", io.StringIO("sk-x\n"))
    assert cli.main(["setup", "modelo", "--proveedor", "anthropic", "--modelo", "claude-opus-5-5",
                     "--clave-stdin"]) == 0
    assert salida(capsys)["estado"] == "hecho"
    cli_setup.modulos_validos = lambda: {"upc", "t3"}
    assert cli.main(["setup", "modulos", "--activar", "upc", "t3", "--desactivar", "t3"]) == 0
    assert salida(capsys)["activos"] == ["upc"]


def test_setup_que_falla_sale_con_1(cli_setup, capsys):
    assert cli.main(["setup", "modelo", "--proveedor", "inventado", "--modelo", "x"]) == 1
    assert salida(capsys)["estado"] == "error"


def test_setup_estado_sale_con_0_aunque_falten_pasos(cli_setup, capsys):
    assert cli.main(["setup", "estado"]) == 0
    r = salida(capsys)
    assert r["listo"] is False and [p["paso"] for p in r["pasos"]] == list(setup.PASOS)


def test_setup_mal_escrito_sale_con_2(cli_setup, capsys):
    assert cli.main(["setup", "volar"]) == 2
    assert cli.main(["setup", "apps", "--conectar"]) == 2


def test_doctor_sale_con_1_si_algo_falla(cli_setup, capsys):
    assert cli.main(["doctor"]) == 1
    r = salida(capsys)
    assert r["ok"] is False and r["chequeos"]


def test_setup_y_doctor_no_cargan_servicio_y_usan_los_binarios_falsos(tmp_path):
    """Proceso aparte: SECRE_TAILSCALE de verdad y sin importar `servicio` ni `cua`."""
    ts = tmp_path / "tailscale"
    ts.write_text("#!/bin/sh\ncat <<'FIN'\n" + json.dumps(STATUS_OK) + "\nFIN\n")
    ts.chmod(0o755)
    sc = tmp_path / "systemctl"
    sc.write_text("#!/bin/sh\nexit 3\n")
    sc.chmod(0o755)
    raiz = Path(__file__).resolve().parent.parent
    entorno = {"PATH": os.environ["PATH"], "HOME": str(tmp_path / "home"), "PYTHONPATH": str(raiz),
               "SECRE_TAILSCALE": str(ts), "SECRE_SYSTEMCTL": str(sc),
               "SECRE_COMPOSIO_URL": "http://127.0.0.1:9", "SECRE_PUERTO_ENLACE": "9"}
    codigo = ("import json, sys; from lasecre import cli\n"
              "a = cli.main(['setup', 'dueno']); b = cli.main(['doctor'])\n"
              "print(json.dumps([a, b, 'lasecre.servicio' in sys.modules, 'lasecre.cua' in sys.modules]))\n")
    p = subprocess.run([sys.executable, "-c", codigo], env=entorno, capture_output=True, text=True, timeout=60)
    lineas = p.stdout.strip().splitlines()
    assert json.loads(lineas[0])["detalle"] == "Marta Pérez (marta@example.com)", p.stderr
    assert json.loads(lineas[-1]) == [0, 1, False, False]
    estado = tmp_path / "home" / ".local" / "state" / "secre" / "instancia.toml"
    assert "marta@example.com" in estado.read_text()


def test_paso_local_por_stdin(entorno, capsys, monkeypatch):
    from io import StringIO
    from lasecre import paso_router

    texto = "Lee la primera línea de agenda.txt en el editor"
    monkeypatch.setattr("sys.stdin", StringIO(texto))
    assert cli.main(["paso"]) == 1
    assert not salida(capsys)["ok"]
    assert cli.main(["tomar", "leer"]) == 0
    salida(capsys)
    monkeypatch.setattr(paso_router, "consultar", lambda *_: {
        "status": "read", "sources": {"agenda.txt": "Tutoría"},
    })
    monkeypatch.setattr("sys.stdin", StringIO(texto + "\n"))
    assert cli.main(["paso"]) == 0
    assert salida(capsys)["respuesta"] == "Tutoría"
    monkeypatch.setattr("sys.stdin", StringIO("Lee las ventanas del escritorio aislado"))
    assert cli.main(["paso"]) == 1
    assert salida(capsys)["estado"] == "requiere_revision"


def test_emparejar_en_la_terminal_ensena_qr_y_codigo(monkeypatch, capsys):
    from lasecre import setup

    monkeypatch.setattr(cli, "_entorno", lambda: None)
    monkeypatch.setattr(setup, "emparejar", lambda ent: {"estado": "hecho", "qr": "[QR]", "url": "https://caja.ts.net:8469",
                                                         "codigo_corto": "ABCD-EFGH"})
    assert cli.main(["emparejar"]) == 0
    texto = capsys.readouterr().out
    assert "[QR]" in texto and "ABCD-EFGH" in texto and "https://caja.ts.net:8469" in texto
    monkeypatch.setattr(setup, "emparejar", lambda ent: {"estado": "pendiente", "detalle": "Aún no hay dirección"})
    assert cli.main(["emparejar"]) == 1
