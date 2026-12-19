from contextlib import nullcontext
from unittest.mock import Mock

from lasecre.lectura_ligera import consultar


def test_sin_reserva_no_mira():
    svc = Mock()
    svc.escritorio.usar.return_value = nullcontext(None)
    svc.escritorio_estado.return_value = {"estado": "libre"}
    decidir = Mock()
    r = consultar(svc, ["agenda.txt"], pregunta="hora", decidir=decidir)
    assert r["status"] == "handoff" and r["calls"] == 0
    svc.driver.sesion.assert_not_called()
    decidir.assert_not_called()


def test_alcance_antes_de_capturar():
    svc = Mock()
    for archivos, visor in [
        (["../privado.txt"], ""),
        (["a.txt", "A.txt"], ""),
        (["clave.txt"], ""),
        ([], "/foto.png"),
        (["a.txt"], "token.png"),
    ]:
        assert consultar(svc, archivos, visor)["status"] == "handoff"
    svc.escritorio.usar.assert_not_called()


def test_descubrimiento_exige_display_dedicado(monkeypatch):
    from lasecre.descubrimiento import explorar

    svc = Mock()
    for display, permiso in [
        (":0", ":0"),
        (":0.0", ":0.0"),
        (":81", ":82"),
        (":81", ""),
    ]:
        monkeypatch.setenv("DISPLAY", display)
        monkeypatch.setenv("SECRETARIA_PASO_AISLADO", permiso)
        assert explorar(svc)["reason"] == "scope_required"
    svc.escritorio.usar.assert_not_called()


def test_descubrimiento_con_reserva_ajena(monkeypatch, tmp_path):
    from lasecre.descubrimiento import explorar

    monkeypatch.setenv("DISPLAY", ":96")
    monkeypatch.setenv("SECRETARIA_PASO_AISLADO", ":96")
    svc = Mock()
    svc.rutas.raiz_estado = tmp_path
    svc.escritorio.usar.return_value = nullcontext({"estado": "ocupado"})
    decidir = Mock()
    assert explorar(svc, "consulta", decidir)["status"] == "handoff"
    svc.driver.sesion.assert_not_called()
    decidir.assert_not_called()


def test_ocr_exige_confirmacion_independiente(monkeypatch):
    from lasecre import cua_ocr

    puntos = [("acta.txt", (1, 2)), ("otra.txt", (8, 2))]
    monkeypatch.setattr(cua_ocr, "leer", lambda *_: puntos)
    assert cua_ocr.buscar(None, [1], "acta.txt", ["acta.txt", "otra.txt"]) == [(1, 2)]
    for paneles in [[], ["acta.txt"], ["acta.txt", "otra.txt", "Acta.txt"]]:
        assert len(cua_ocr.buscar(None, [1], "acta.txt", paneles)) == 2


def test_universal_no_captura_login_ni_web():
    import pytest

    from lasecre.descubrimiento import Explorador

    sesion = Mock()
    ventana = {"window_id": 51, "pid": 1223, "title": "Notes", "app_name": "demo"}
    for e in [
        {"role": "password text"},
        {"role": "document web"},
        {"role": "label", "label": "contraseña"},
    ]:
        sesion.llamar.return_value = {
            "window_title": "Notes",
            "elements": [e],
            "tree_markdown": "",
        }
        with pytest.raises(ValueError):
            Explorador(Mock(), True).estado(sesion, ventana)
        assert not sesion.llamar.call_args.args[1]["include_screenshot"]


def test_universal_sin_pestanas_no_toca_botones():
    from lasecre.descubrimiento import Explorador

    e = Explorador(Mock(), True)
    sesion = Mock()
    datos = {
        "tree_markdown": '- label = "Saldo 3"',
        "elements": [{"role": "button", "label": "Enviar", "actions": ["click"]}],
    }
    assert (
        e._leer_generica(
            sesion, {"title": "Nota", "window_id": 51}, datos, ("demo", "Nota")
        )
        == "Saldo 3"
    )
    sesion.llamar.assert_not_called()


def test_menu_qr_solo_documento_sin_imagen():
    import pytest

    from lasecre.descubrimiento import Explorador

    e = Explorador(Mock(), True)
    sesion = Mock()
    v = {"pid": 42, "window_id": 51, "title": "Doc", "app_name": "demo"}
    sesion.llamar.return_value = {
        "window_title": "Doc",
        "elements": [],
        "tree_markdown": '- menu item = "QR"',
    }
    e.estado(sesion, v)
    with pytest.raises(ValueError):
        e.estado(sesion, v, True)
    assert sesion.llamar.call_count == 1
    sesion.llamar.return_value["tree_markdown"] += '\n- label = "QR"'
    with pytest.raises(ValueError):
        e.estado(sesion, v)
