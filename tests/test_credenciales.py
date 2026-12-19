"""`Credencial` y `Credenciales`: la contraseña no se enseña en ningún texto."""

from __future__ import annotations

from lasecre.credenciales import Credencial, Credenciales

USUARIO = "persona"
PASSWORD = "Contraseña con = y espacios"


def test_el_password_no_aparece_en_repr_ni_str_ni_format() -> None:
    c = Credencial(PASSWORD)
    assert PASSWORD not in repr(c)
    assert PASSWORD not in str(c)
    assert PASSWORD not in f"{c}"
    assert PASSWORD not in "%s" % (c,)


def test_revelar_es_la_unica_salida() -> None:
    assert Credencial(PASSWORD).revelar() == PASSWORD


def test_las_credenciales_enteras_tampoco_se_enseñan() -> None:
    c = Credenciales(usuario=USUARIO, password=Credencial(PASSWORD))
    assert PASSWORD not in repr(c) and PASSWORD not in str(c)
    assert USUARIO in repr(c)  # el usuario no es el secreto
