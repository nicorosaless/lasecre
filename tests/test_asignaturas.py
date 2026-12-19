"""La asignatura de un plazo para la app: sigla si se sabe y nombre en caja normal."""
from __future__ import annotations

import pytest

from lasecre import asignaturas


@pytest.mark.parametrize("texto, corta, nombre", [
    ("PROP", "PROP", ""),
    ("CAP-GIA", "CAP-GIA", ""),
    ("PROCESSAMENT DEL LLENGUATGE HUMÀ", "", "Processament del llenguatge humà"),
    ("Xarxes de Computadors (XC)", "XC", "Xarxes de computadors"),
    ("ESTADÍSTICA II (EST2)", "EST2", "Estadística II"),
    ("Intel·ligència Artificial", "", "Intel·ligència artificial"),
    ("", "", ""),
])
def test_partir(texto, corta, nombre):
    assert asignaturas.partir(texto) == (corta, nombre)


def test_caja_normal_respeta_numeros_romanos_y_minusculas():
    assert asignaturas.caja_normal("FÍSICA III") == "Física III"
    assert asignaturas.caja_normal("ya está bien") == "Ya está bien"
