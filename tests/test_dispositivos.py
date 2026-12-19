"""`lasecre.dispositivos`: ofertas de emparejamiento y tokens por dispositivo
(contrato v1, §3)."""
from __future__ import annotations

import base64
import hashlib
import json
import re
import stat
from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

import pytest

from lasecre import dispositivos as d

CORTO = re.compile(r"^[0-9ABCDEFGHJKMNPQRSTVWXYZ]{4}-[0-9ABCDEFGHJKMNPQRSTVWXYZ]{4}$")


@pytest.fixture
def disp(tmp_path):
    return d.Dispositivos(tmp_path)


def test_una_oferta_trae_codigo_largo_corto_y_caduca_a_los_10_minutos(disp, t0):
    oferta = disp.ofrecer(ahora=t0)
    assert len(base64.urlsafe_b64decode(oferta.codigo_largo + "=")) == 32
    assert CORTO.match(oferta.codigo_corto)
    assert oferta.caduca == t0 + timedelta(minutes=10)
    assert disp.ofrecer(ahora=t0).codigo_largo != oferta.codigo_largo


def test_canjear_con_el_largo_da_token_y_dispositivo(disp, t0):
    oferta = disp.ofrecer(ahora=t0)
    token, dispositivo = disp.canjear(oferta.codigo_largo, "iPhone de Marta", "ios",
                                      ahora=t0 + timedelta(minutes=9))
    assert len(base64.urlsafe_b64decode(token + "=")) == 32
    assert re.fullmatch(r"d_[0-9a-f]{8}", dispositivo.id)
    assert (dispositivo.nombre, dispositivo.plataforma) == ("iPhone de Marta", "ios")
    assert dispositivo.creado == dispositivo.ultimo_uso
    assert dispositivo.creado.endswith("+00:00")
    assert disp.validar(token, ahora=t0 + timedelta(minutes=9)) == dispositivo


@pytest.mark.parametrize("forma", [str, lambda c: c.replace("-", ""),
                                   lambda c: c.replace("-", "").lower(),
                                   lambda c: " " + c.lower() + " "])
def test_canjear_con_el_corto_sin_guion_ni_mayusculas(disp, t0, forma):
    oferta = disp.ofrecer(ahora=t0)
    token, _ = disp.canjear(forma(oferta.codigo_corto), "iPhone", "ios", ahora=t0)
    assert disp.validar(token, ahora=t0) is not None


def test_un_codigo_que_no_existe(disp, t0):
    disp.ofrecer(ahora=t0)
    with pytest.raises(d.CodigoDesconocido):
        disp.canjear("ABCD-EFGH", "iPhone", "ios", ahora=t0)
    with pytest.raises(d.CodigoDesconocido):
        disp.canjear("x" * 43, "iPhone", "ios", ahora=t0)
    with pytest.raises(d.CodigoDesconocido):
        disp.canjear("", "iPhone", "ios", ahora=t0)


def test_un_solo_uso_y_caduca(disp, t0):
    oferta = disp.ofrecer(ahora=t0)
    disp.canjear(oferta.codigo_corto, "iPhone", "ios", ahora=t0)
    with pytest.raises(d.CodigoCaducado):
        disp.canjear(oferta.codigo_largo, "Otro", "ios", ahora=t0)
    vieja = disp.ofrecer(ahora=t0)
    with pytest.raises(d.CodigoCaducado):
        disp.canjear(vieja.codigo_largo, "iPhone", "ios", ahora=t0 + timedelta(minutes=10, seconds=1))
    assert len(disp.lista(ahora=t0)) == 1


def test_el_nombre_de_la_oferta_manda_sobre_el_de_la_app(disp, t0):
    oferta = disp.ofrecer("iPhone de Marta", ahora=t0)
    _, dispositivo = disp.canjear(oferta.codigo_largo, "iPhone", "ios", ahora=t0)
    assert dispositivo.nombre == "iPhone de Marta"


def test_en_disco_solo_hashes_y_0600(disp, tmp_path, t0):
    oferta = disp.ofrecer(ahora=t0)
    token, _ = disp.canjear(oferta.codigo_largo, "iPhone", "ios", ahora=t0)
    fichero = tmp_path / "dispositivos.json"
    crudo = fichero.read_text()
    assert stat.S_IMODE(fichero.stat().st_mode) == 0o600
    for secreto in (token, oferta.codigo_largo, oferta.codigo_corto,
                    oferta.codigo_corto.replace("-", "")):
        assert secreto not in crudo
    assert hashlib.sha256(token.encode()).hexdigest() in crudo
    json.loads(crudo)


def test_otra_instancia_de_la_clase_ve_lo_mismo(tmp_path, t0):
    oferta = d.Dispositivos(tmp_path).ofrecer(ahora=t0)
    token, dispositivo = d.Dispositivos(tmp_path).canjear(oferta.codigo_largo, "iPhone", "ios",
                                                           ahora=t0)
    assert d.Dispositivos(tmp_path).validar(token, ahora=t0) == dispositivo


def test_validar_un_token_falso_o_vacio(disp, t0):
    oferta = disp.ofrecer(ahora=t0)
    token, _ = disp.canjear(oferta.codigo_largo, "iPhone", "ios", ahora=t0)
    assert disp.validar(token + "x", ahora=t0) is None
    assert disp.validar("", ahora=t0) is None
    assert disp.validar(oferta.codigo_largo, ahora=t0) is None


def test_el_uso_renueva_como_mucho_una_vez_por_hora(disp, tmp_path, t0):
    oferta = disp.ofrecer(ahora=t0)
    token, _ = disp.canjear(oferta.codigo_largo, "iPhone", "ios", ahora=t0)
    fichero = tmp_path / "dispositivos.json"
    antes = fichero.stat().st_mtime_ns
    assert disp.validar(token, ahora=t0 + timedelta(minutes=59)).ultimo_uso == t0.isoformat()
    assert fichero.stat().st_mtime_ns == antes
    renovado = disp.validar(token, ahora=t0 + timedelta(hours=1, minutes=1))
    assert renovado.ultimo_uso == (t0 + timedelta(hours=1, minutes=1)).isoformat()
    assert disp.lista(ahora=t0)[0].ultimo_uso == renovado.ultimo_uso


def test_caduca_a_los_30_dias_sin_uso_y_el_uso_lo_alarga(disp, t0):
    oferta = disp.ofrecer(ahora=t0)
    token, _ = disp.canjear(oferta.codigo_largo, "iPhone", "ios", ahora=t0)
    assert disp.validar(token, ahora=t0 + timedelta(days=29)) is not None
    assert disp.validar(token, ahora=t0 + timedelta(days=58)) is not None
    assert disp.validar(token, ahora=t0 + timedelta(days=88, seconds=1)) is None


def test_lista_y_revocar(disp, t0):
    a = disp.canjear(disp.ofrecer(ahora=t0).codigo_largo, "iPhone", "ios", ahora=t0)
    b = disp.canjear(disp.ofrecer(ahora=t0).codigo_largo, "iPad", "ios", ahora=t0)
    assert [x.nombre for x in disp.lista(ahora=t0)] == ["iPhone", "iPad"]
    assert disp.revocar(a[1].id, ahora=t0) is True
    assert disp.revocar(a[1].id, ahora=t0) is False
    assert disp.validar(a[0], ahora=t0) is None
    assert disp.validar(b[0], ahora=t0) is not None
    assert [x.id for x in disp.lista(ahora=t0)] == [b[1].id]


def test_sin_fichero_no_hay_nada(disp, t0):
    assert disp.lista() == []
    assert disp.validar("y" * 43, ahora=t0) is None
    assert disp.revocar("d_00000000") is False


def test_enlace_con_url_codificada():
    enlace = d.enlace("https://caja.tail1234.ts.net:8469", "abc_-XYZ")
    partes = urlsplit(enlace)
    assert (partes.scheme, partes.netloc) == ("secre", "emparejar")
    assert "u=https%3A%2F%2Fcaja.tail1234.ts.net%3A8469" in enlace
    consulta = parse_qs(partes.query)
    assert consulta == {"u": ["https://caja.tail1234.ts.net:8469"], "c": ["abc_-XYZ"]}
