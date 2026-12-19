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


def test_recalcula_sin_repetir_y_solo_reengancha_si_coincide():
    from lasecre.recorridos import Recorrido

    v = {
        "pagina": "https://example.net",
        "modal": False,
        "controles": ["button explorar"],
    }
    w = v | {"controles": ["listitem A", "listitem B"]}
    pasos = [
        {"local": "x", "lectura": "vieja"},
        recordar(v, "button explorar"),
        recordar(w, "listitem A"),
    ]
    for eleccion in ("listitem A", "listitem B"):
        r = Recorrido(pasos)
        gestos = []
        assert (
            r.avanzar(
                v, lambda _: "nueva", lambda c, t, gestos=gestos: gestos.append(c) or w
            )
            == w
        )
        assert gestos == ["button explorar"] and r.cambios == [0]
        assert r.enlazar(w, eleccion, "") == (eleccion == "listitem A")


def test_no_adivina_si_cambia_o_falla():
    from lasecre.recorridos import Recorrido, punto_de_decision

    v = {
        "pagina": "https://example.net",
        "modal": False,
        "controles": ["button explorar"],
    }
    paso = recordar(v, "button explorar")
    for x in ["item 11:15", "Enviar", "Aceptar 15 EUR", "button £12", "listitem turno"]:
        assert punto_de_decision(x)
    for salida in [None, v, {"error": "incertidumbre"}]:
        r = Recorrido([paso])
        assert (
            r.avanzar(v, None, lambda *_, salida=salida: salida) == v
            and r.automaticos == 0
        )
    assert (
        Recorrido([paso]).avanzar(v | {"controles": []}, None, None)["controles"] == []
    )


def test_reutiliza_solo_dentro_del_usuario_y_encargo(tmp_path):
    from lasecre.recorridos import almacen_rutina

    a = almacen_rutina(tmp_path, "persona A", "agenda de mayo")
    b = almacen_rutina(tmp_path, "persona B", "agenda de mayo")
    c = almacen_rutina(tmp_path, "persona A", "agenda de junio")
    assert a != b and a != c
    assert a == almacen_rutina(tmp_path, "persona A", "agenda de mayo")
    assert "persona" not in a.name and "agenda" not in a.name


def test_reparacion_en_otra_aplicacion_no_repite_el_prefijo():
    from lasecre.recorridos import Recorrido

    v = {
        "pagina": "https://example.net/informes",
        "modal": False,
        "controles": ["button Archivo", "button Ayuda"],
    }
    w = v | {"controles": ["listitem Mayo", "listitem Abril"]}
    x = v | {"controles": ["button Vista previa"]}
    fin = v | {"fin": True, "controles": []}
    pasos = [
        recordar(v, "button Archivo"),
        recordar(w, "listitem Mayo"),
        recordar(x, "button Vista previa"),
    ]
    r = Recorrido(pasos)
    clics = []
    assert r.avanzar(v, None, lambda c, t: clics.append(c) or w) == w
    assert r.enlazar(w, "listitem Mayo", "")
    assert r.avanzar(x, None, lambda c, t: clics.append(c) or fin) == fin
    assert clics == ["button Archivo", "button Vista previa"]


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


def test_vista_conserva_errores_importes_y_renumeracion():
    from lasecre.recorridos import VistaCompacta

    v = VistaCompacta()
    fijos = "\n".join(f"#{i} opción de ejemplo" for i in range(10, 40))
    a = {"pagina": "p", "controles": fijos + "\n#1 A 45 EUR\n#2 B\n#3 C"}
    b = {
        "pagina": "p",
        "controles": fijos + "\n#1 B\n#2 A 49 EUR",
        "texto": "Total 49 EUR",
    }
    assert v.reducir(a) == a
    delta = v.reducir(b)
    assert delta["controles"] == "#1 B\n#2 A 49 EUR" and "#3" in delta["vista"]
    assert delta["texto"] == b["texto"] and "vista" not in b
    for extra in ({"error": "bloqueo"}, {"fin": True}, {"pagina": "q"}):
        assert v.reducir(b | extra) == b | extra
    assert v.reducir(b, modal=True) == b
    assert v.reducir(b, modal=True, completa=True) == b
    assert VistaCompacta().reducir(b) == b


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
