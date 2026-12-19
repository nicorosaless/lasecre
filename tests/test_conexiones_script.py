"""scripts/secre-conexiones: sondas de mentira, sin red."""
from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import threading
import time
from pathlib import Path

import pytest

from lasecre import conexiones as cx

RAIZ = Path(__file__).resolve().parent.parent


def _cargar():
    cargador = importlib.machinery.SourceFileLoader("secre_conexiones", str(RAIZ / "scripts/secre-conexiones"))
    spec = importlib.util.spec_from_loader("secre_conexiones", cargador)
    modulo = importlib.util.module_from_spec(spec)
    cargador.exec_module(modulo)
    return modulo


script = _cargar()


@pytest.fixture(autouse=True)
def inventario(tmp_path, monkeypatch):
    ruta = tmp_path / "conexiones.json"
    monkeypatch.setenv("SECRE_CONEXIONES", str(ruta))
    return ruta


def _rota():
    raise RuntimeError("invalid_grant: Bearer abc.def.ghi")


def test_sondear_anota_ok_fallos_y_registra_las_que_no_tienen_sonda():
    filas = script.sondear({"todoist": lambda: None, "calendar": _rota, "raco_web": None})
    assert {(f["nombre"], f["ok"]) for f in filas} == {("todoist", True), ("calendar", False), ("raco_web", None)}
    inv = cx.leer()
    assert inv["todoist"]["ultimo_ok"] and inv["calendar"]["clase_error"] == "auth_caducada"
    assert "abc.def.ghi" not in inv["calendar"]["error"]
    assert inv["raco_web"]["tipo"] == "sesion_web" and inv["raco_web"]["ultimo_ok"] is None


def test_la_sonda_buena_no_tapa_el_fallo_nuestro_del_uso_real():
    for _ in range(3):
        cx.anotar("calendar", False, "reason: updatedMinTooLongAgo")
    script.sondear({"calendar": lambda: None})
    assert cx.leer()["calendar"]["clase_error"] == "nuestro"


def test_una_sonda_lenta_falla_por_tiempo_sin_esperarla():
    soltar = threading.Event()
    inicio = time.monotonic()
    filas = script.sondear({"lenta": lambda: soltar.wait(5), "todoist": lambda: None}, plazo=0.2)
    soltar.set()
    assert time.monotonic() - inicio < 2
    (lenta,) = [f for f in filas if f["nombre"] == "lenta"]
    assert lenta["ok"] is False and cx.leer()["lenta"]["clase_error"] == "red"


def test_solo_sondea_una():
    llamadas = []
    filas = script.sondear({"a": lambda: llamadas.append("a"), "b": lambda: llamadas.append("b")}, solo="b")
    assert llamadas == ["b"] and [f["nombre"] for f in filas] == ["b"]
    with pytest.raises(KeyError):
        script.sondear({"a": lambda: None}, solo="zzz")


def test_ver_enseña_estado_y_accion_sin_secretos():
    cx.anotar("todoist", True)
    cx.anotar("calendar", False, "updatedMinTooLongAgo token=supersecreto123")
    cx.registrar("raco_web")
    texto = script.ver()
    assert "calendar" in texto and "arreglo nuestro" in texto and "todoist" in texto
    assert "sin sonda" in texto and "supersecreto123" not in texto


def test_ver_json_es_el_resumen():
    cx.anotar("todoist", True)
    assert json.loads(script.ver(como_json=True)) == cx.resumen()


def test_origen_bark_no_lleva_la_llave():
    assert script.ping_bark("https://api.day.app/LLAVEDELDISPOSITIVO") == "https://api.day.app/ping"
    assert script.ping_bark("http://10.0.0.2:8080/k/") == "http://10.0.0.2:8080/ping"


@pytest.mark.parametrize("texto, error", [
    ('{"own_jid": "x", "state": "ready", "type": "setup_state"}', None),
    ('{"state": "pairing_required"}', "login required"),
    ('{"state": "connecting"}', "no está listo"),
    ("no es json", "ilegible"),
])
def test_estado_whatsapp(texto, error):
    if error is None:
        script.comprobar_whatsapp(texto)
    else:
        with pytest.raises(RuntimeError, match=error):
            script.comprobar_whatsapp(texto)


def test_el_catalogo_de_sondas_cubre_el_catalogo_de_conexiones():
    assert set(script.sondas_reales()) == set(cx.catalogo())


def test_main_sondear_y_ver(capsys, monkeypatch):
    monkeypatch.setattr(script, "sondas_reales", lambda: {"todoist": lambda: None, "calendar": _rota})
    assert script.main(["sondear"]) == 0
    salida = capsys.readouterr().out
    assert "todoist" in salida and "calendar" in salida and "abc.def.ghi" not in salida
    assert script.main(["ver"]) == 0
    assert "Pedir a la persona que vuelva a conectar Google Calendar" in capsys.readouterr().out
    assert script.main(["sondear", "--solo", "nada"]) == 2
