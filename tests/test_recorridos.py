from lasecre.recorridos import recordar, recuperar, resolver


def test_reubica_y_rechaza_ambiguedad_y_cambios():
    control = "Opción A 37,50 €"
    v = {
        "pagina": "https://example.org/a",
        "modal": False,
        "controles": [control, "Opción B"],
    }
    p = recordar(v, control)
    assert control not in str(p)
    assert resolver(v["controles"], "#1") == control
    assert resolver(v["controles"], "opción") is None
    assert recuperar(v | {"controles": ["C", control]}, p) == control
    for cambio in [
        {"modal": True},
        {"fin": True},
        {"pagina": "https://example.net/a"},
        {"controles": [control, control]},
        {"controles": ["Opción A 57,50 €"]},
    ]:
        assert recuperar(v | cambio, p) is None


def test_reutiliza_solo_dentro_del_usuario_y_encargo(tmp_path):
    from lasecre.recorridos import almacen_rutina

    a = almacen_rutina(tmp_path, "persona A", "agenda de mayo")
    b = almacen_rutina(tmp_path, "persona B", "agenda de mayo")
    c = almacen_rutina(tmp_path, "persona A", "agenda de junio")
    assert a != b and a != c
    assert a == almacen_rutina(tmp_path, "persona A", "agenda de mayo")
    assert "persona" not in a.name and "agenda" not in a.name


def test_perfiles_aislan_datos_y_encargos(tmp_path):
    import pytest

    from lasecre.recorridos import almacen_rutina
    from lasecre.util.fs import escribir_atomico

    ruta = almacen_rutina(tmp_path, "a", "Consulta #1")
    escribir_atomico(ruta, b"[]")
    assert ruta.stat().st_mode & 0o077 == 0
    assert not almacen_rutina(tmp_path, "b", "Consulta #1").exists()
    assert not almacen_rutina(tmp_path, "a", "Consulta #2").exists()
    with pytest.raises(ValueError):
        almacen_rutina(tmp_path, "", "Consulta #1")


def test_lote_solo_incluye_documentos_autorizados_unicos():
    from lasecre.recorridos import documentos_lote

    nombres = ["a.txt", "b.txt", "a.txt", "c.txt", "../z.txt", "privado.txt", "d.pdf"]
    assert documentos_lote(nombres, {"a.txt", "c.txt", "../z.txt", "d.pdf"}) == [
        "c.txt"
    ]
    assert documentos_lote(nombres, set()) == []
    assert documentos_lote(["A.txt", "a.txt"], {"a.txt"}) == []
    assert documentos_lote(["x.txt"], {"X.txt"}) == []
    assert documentos_lote(["a.txt", "b.txt"], {"a.txt", "b.txt"}, limite=1) == []
