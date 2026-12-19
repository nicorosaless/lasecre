from __future__ import annotations

import pytest

from lasecre.dosfa import (
    Codigo,
    FormatoInvalido,
    RedactorDosFA,
    RemitenteAjeno,
    SesionCaducada,
    SesionDosFA,
    SesionYaUsada,
)

from conftest import RelojFalso

DUENO = 4242
AJENO = 9999
CODIGO = "314159"


def sesion(reloj: RelojFalso, **kw) -> SesionDosFA:
    return SesionDosFA.abrir(propietario=DUENO, ahora=reloj.ahora(), **kw)


# --- el valor Codigo no se filtra -----------------------------------------


def test_codigo_nunca_revela_los_digitos_al_imprimirse(reloj: RelojFalso) -> None:
    c = sesion(reloj).aceptar(CODIGO, DUENO, reloj.ahora())
    for texto in (repr(c), str(c), f"{c}", f"{c!r}", f"{c!s}", "%s" % (c,)):
        assert CODIGO not in texto
        assert texto == "Codigo(<oculto>)"


def test_codigo_revela_solo_por_metodo_explicito(reloj: RelojFalso) -> None:
    c = sesion(reloj).aceptar(CODIGO, DUENO, reloj.ahora())
    assert isinstance(c, Codigo)
    assert c.revelar() == CODIGO


def test_codigo_no_aparece_en_el_repr_de_un_contenedor(reloj: RelojFalso) -> None:
    c = sesion(reloj).aceptar(CODIGO, DUENO, reloj.ahora())
    assert CODIGO not in repr({"codigo": c, "otros": [c]})


def test_codigo_no_aparece_en_el_repr_de_la_sesion(reloj: RelojFalso) -> None:
    s = sesion(reloj)
    s.aceptar(CODIGO, DUENO, reloj.ahora())
    assert CODIGO not in repr(s)
    assert CODIGO not in str(s)


# --- ventana pendiente -----------------------------------------------------


def test_ttl_por_defecto_cinco_minutos(reloj: RelojFalso) -> None:
    s = sesion(reloj)
    assert s.ttl.total_seconds() == 300
    assert s.pendiente(reloj.ahora())
    assert not s.caducado(reloj.ahora())
    reloj.avanzar(seconds=299)
    assert not s.caducado(reloj.ahora())
    reloj.avanzar(seconds=2)
    assert s.caducado(reloj.ahora())
    assert not s.pendiente(reloj.ahora())


def test_caducada_rechaza(reloj: RelojFalso) -> None:
    s = sesion(reloj)
    reloj.avanzar(minutes=6)
    with pytest.raises(SesionCaducada):
        s.aceptar(CODIGO, DUENO, reloj.ahora())


# --- quien, qué, cuántas veces --------------------------------------------


def test_remitente_ajeno_rechazado(reloj: RelojFalso) -> None:
    s = sesion(reloj)
    with pytest.raises(RemitenteAjeno):
        s.aceptar(CODIGO, AJENO, reloj.ahora())
    assert s.pendiente(reloj.ahora())


@pytest.mark.parametrize(
    "texto",
    [
        "314",  # tres
        "314159265",  # nueve
        "",
        "   ",
        "31 41 59",  # espacios interiores
        "31-41-59",
        "abc123",
        "31415a",
        "٣١٤١٥٩",  # dígitos árabes: isdigit() dice sí, ASCII dice no
        "３１４１５９",  # dígitos de ancho completo
        "codigo 314159",
    ],
)
def test_formato_invalido_rechazado(reloj: RelojFalso, texto: str) -> None:
    s = sesion(reloj)
    with pytest.raises(FormatoInvalido):
        s.aceptar(texto, DUENO, reloj.ahora())
    assert s.pendiente(reloj.ahora())


@pytest.mark.parametrize("texto", [CODIGO, f"  {CODIGO}  ", f"{CODIGO}\n", "000000"])
def test_acepta_seis_digitos_con_espacios_alrededor(reloj: RelojFalso, texto: str) -> None:
    c = sesion(reloj).aceptar(texto, DUENO, reloj.ahora())
    assert c.revelar() == texto.strip()


def test_un_solo_uso(reloj: RelojFalso) -> None:
    s = sesion(reloj)
    s.aceptar(CODIGO, DUENO, reloj.ahora())
    assert not s.pendiente(reloj.ahora())
    with pytest.raises(SesionYaUsada):
        s.aceptar("999999", DUENO, reloj.ahora())


def test_cancelar_cierra_la_ventana(reloj: RelojFalso) -> None:
    s = sesion(reloj)
    s.cancelar(reloj.ahora())
    assert not s.pendiente(reloj.ahora())
    with pytest.raises(SesionYaUsada):
        s.aceptar(CODIGO, DUENO, reloj.ahora())


def test_ttl_configurable(reloj: RelojFalso) -> None:
    from datetime import timedelta

    s = sesion(reloj, ttl=timedelta(seconds=30))
    reloj.avanzar(seconds=31)
    assert s.caducado(reloj.ahora())


# --- redactor --------------------------------------------------------------


def test_redactor_tapa_cualquier_run_de_cuatro_a_ocho_digitos_mientras_hay_pendiente(
    reloj: RelojFalso,
) -> None:
    r = RedactorDosFA()
    r.registrar(sesion(reloj))
    salida = r.redactar(f"escribe {CODIGO} en el campo y luego 54321", reloj.ahora())
    assert CODIGO not in salida
    assert "54321" not in salida
    assert salida.count("<2fa-oculto>") == 2


def test_redactor_no_parte_numeros_mas_largos(reloj: RelojFalso) -> None:
    r = RedactorDosFA()
    r.registrar(sesion(reloj))
    assert r.redactar("factura 123456789 de x", reloj.ahora()) == "factura 123456789 de x"


def test_redactor_es_transparente_sin_sesiones_pendientes(reloj: RelojFalso) -> None:
    r = RedactorDosFA()
    assert r.redactar(f"nada que tapar {CODIGO}", reloj.ahora()) == f"nada que tapar {CODIGO}"
    s = sesion(reloj)
    r.registrar(s)
    reloj.avanzar(minutes=6)
    assert r.redactar(CODIGO, reloj.ahora()) == CODIGO


def test_redactor_detecta_si_un_texto_lleva_codigo(reloj: RelojFalso) -> None:
    r = RedactorDosFA()
    assert not r.contiene_codigo(CODIGO, reloj.ahora())
    r.registrar(sesion(reloj))
    assert r.contiene_codigo(f"ok {CODIGO}", reloj.ahora())
    assert r.contiene_codigo("ok 12345", reloj.ahora())
    assert not r.contiene_codigo("ok 123", reloj.ahora())
    assert r.hay_pendiente(reloj.ahora())


def test_redactor_olvida_sesiones_muertas(reloj: RelojFalso) -> None:
    r = RedactorDosFA()
    s = sesion(reloj)
    r.registrar(s)
    s.aceptar(CODIGO, DUENO, reloj.ahora())
    r.purgar(reloj.ahora())
    assert not r.hay_pendiente(reloj.ahora())
    assert r.redactar(CODIGO, reloj.ahora()) == CODIGO


# --- formatos de pedir_dato ---------------------------------------------------


def test_el_codigo_de_telegram_de_cinco_cifras_se_acepta(reloj: RelojFalso) -> None:
    assert sesion(reloj).aceptar("54321", DUENO, reloj.ahora()).revelar() == "54321"


def test_una_sesion_de_telefono_acepta_el_numero_normalizado(reloj: RelojFalso) -> None:
    from lasecre.datos import Formato

    s = sesion(reloj, formato=Formato.TELEFONO)
    assert s.aceptar("+34600112233", DUENO, reloj.ahora()).revelar() == "+34600112233"


def test_una_sesion_de_codigo_no_acepta_un_telefono(reloj: RelojFalso) -> None:
    with pytest.raises(FormatoInvalido):
        sesion(reloj).aceptar("+34600112233", DUENO, reloj.ahora())
