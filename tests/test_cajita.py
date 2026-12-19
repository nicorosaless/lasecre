"""La cajita segura (`lasecre.cajita`): fichas, un solo uso, acceso y página."""
from __future__ import annotations

import stat
import threading
from datetime import timedelta

import pytest
from tests import privado

from lasecre import cajita
from lasecre.cajita import Cajitas, Entorno, Gastada, Inexistente

SECRETO = "s3cr3t-Kd9!pa55"


def _crear(raiz, ahora, **extra):
    datos = dict(etiqueta="API de Ejemplo", motivo="para el script de despliegue",
                 destino="archivo", campos=[{"nombre": "api_key", "etiqueta": "Clave"}],
                 ahora=ahora, dir_archivos=raiz / "secretos")
    datos.update(extra)
    return Cajitas(raiz / "cajitas").crear(**datos)


def test_crear_guarda_la_ficha_por_el_hash_y_nunca_el_token(tmp_path, t0):
    ficha, token = _crear(tmp_path, t0)
    assert cajita.token_valido(token) and len(token) == 43
    raiz = tmp_path / "cajitas"
    assert stat.S_IMODE(raiz.stat().st_mode) == 0o700
    ficheros = list(raiz.iterdir())
    assert [f.name for f in ficheros] == [f"p-{cajita.huella(token)}.json"]
    assert stat.S_IMODE(ficheros[0].stat().st_mode) == 0o600
    assert token not in ficheros[0].read_text()
    assert ficha.caduca_en - ficha.creada_en == timedelta(minutes=15)


@pytest.mark.parametrize("pedido,esperado", [(None, 900), (10, 60), (999999, 3600), (1200, 1200)])
def test_el_ttl_va_de_un_minuto_a_una_hora(pedido, esperado):
    assert cajita.acotar_ttl(pedido) == esperado


def test_abrir_distingue_inexistente_de_gastada(tmp_path, t0):
    ficha, token = _crear(tmp_path, t0)
    cajitas = Cajitas(tmp_path / "cajitas")
    with pytest.raises(Inexistente):
        cajitas.abrir("no-es-un-token", t0)
    with pytest.raises(Inexistente):
        cajitas.abrir("A" * 43, t0)
    assert cajitas.abrir(token, t0).id == ficha.id
    cajitas.consumir(ficha, "usada", t0)
    with pytest.raises(Gastada):
        cajitas.abrir(token, t0)


def test_caducada_es_410_y_queda_cerrada(tmp_path, t0):
    _ficha, token = _crear(tmp_path, t0, ttl_s=60)
    cajitas = Cajitas(tmp_path / "cajitas")
    with pytest.raises(Gastada):
        cajitas.abrir(token, t0 + timedelta(seconds=61))
    with pytest.raises(Gastada):
        cajitas.abrir(token, t0)  # ya no vuelve aunque el reloj vaya atrás


def test_consumir_lo_gana_uno_solo_aunque_lleguen_a_la_vez(tmp_path, t0):
    ficha, _token = _crear(tmp_path, t0)
    cajitas = Cajitas(tmp_path / "cajitas")
    ganadores, barrera = [], threading.Barrier(16)

    def intentar():
        barrera.wait()
        try:
            cajitas.consumir(ficha, "usada", t0)
            ganadores.append(1)
        except Gastada:
            pass

    hilos = [threading.Thread(target=intentar) for _ in range(16)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()
    assert len(ganadores) == 1


def test_campos_de_uno_a_ocho_y_nombres_limpios(tmp_path, t0):
    with pytest.raises(cajita.CajitaError):
        _crear(tmp_path, t0, campos=[])
    with pytest.raises(cajita.CajitaError):
        _crear(tmp_path, t0, campos=[{"nombre": f"c{i}"} for i in range(9)])
    with pytest.raises(cajita.CajitaError):
        _crear(tmp_path, t0, campos=[{"nombre": "../etc"}])
    with pytest.raises(cajita.CajitaError):
        _crear(tmp_path, t0, campos=["a", "a"])
    with pytest.raises(cajita.CajitaError):
        _crear(tmp_path, t0, url="http://inseguro.example/")


def test_la_pagina_lleva_one_time_code_y_varios_campos_sin_valores(tmp_path, t0):
    ficha, _ = _crear(tmp_path, t0, destino="pw", entrada_pw="ejemplo",
                      url_pw="https://login.example.com", campos=[
                          {"nombre": "username", "etiqueta": "Usuario", "secreto": False},
                          {"nombre": "password", "etiqueta": "Contraseña <b>"},
                          {"nombre": "totp", "etiqueta": "Código", "otp": True, "numerico": True}])
    html = cajita.pagina(ficha, "NONCE")
    assert 'autocomplete=one-time-code' in html and "inputmode=numeric" in html
    assert "type=password" in html and "Mostrar" in html
    assert "Contraseña &lt;b&gt;" in html and "<b>" not in html.split("<main>")[1].split("</h1>")[0]
    assert 'name="c_username"' in html and 'name="c_totp"' in html
    assert "«ejemplo»" in html and "login.example.com" in html
    assert 'nonce="NONCE"' in html and "value=\"" + ficha.csrf in html


def test_cabeceras_estrictas():
    c = cajita.cabeceras_seguras("n0")
    assert c["Cache-Control"].startswith("no-store") and c["Pragma"] == "no-cache"
    assert c["Referrer-Policy"] == "no-referrer" and c["X-Frame-Options"] == "DENY"
    assert "default-src 'none'" in c["Content-Security-Policy"]
    assert "frame-ancestors 'none'" in c["Content-Security-Policy"]
    assert "script-src 'nonce-n0'" in c["Content-Security-Policy"]


# --- acceso ---------------------------------------------------------------------

DUENO = "marta@example.com"
IPS = frozenset({"100.64.0.10", "100.64.0.11"})


@pytest.mark.parametrize("cabeceras,cliente,esperado", [
    ({}, "127.0.0.1", True),  # local directo
    ({}, "100.64.0.10", False),  # sin serve y no local
    ({"x-forwarded-for": "100.64.0.10", "tailscale-user-login": DUENO}, "127.0.0.1", True),
    ({"x-forwarded-for": "100.64.0.99", "tailscale-user-login": DUENO}, "127.0.0.1", False),
    ({"x-forwarded-for": "100.64.0.10"}, "127.0.0.1", False),  # nodo con tag, sin login
    ({"x-forwarded-for": "100.64.0.10", "tailscale-user-login": "otro@x"}, "127.0.0.1", False),
])
@privado.modulo("voz")
def test_solo_el_dueno_desde_sus_ips_como_la_voz(cabeceras, cliente, esperado):
    from voz.app import acceso

    assert cajita.permitido(cabeceras, cliente, DUENO, IPS) is esperado
    # Con lista de IPs, la misma regla que la voz.
    assert acceso.permitido(cabeceras, cliente, DUENO, IPS) is esperado


def test_sin_lista_de_ips_nadie_de_fuera_aunque_lleve_el_login():
    """servidor-casa y acme-demo llegan con el login de la persona."""
    cab = {"x-forwarded-for": "100.64.0.50", "tailscale-user-login": DUENO}
    assert cajita.permitido(cab, "127.0.0.1", DUENO, frozenset()) is False
    assert cajita.permitido(cab, "127.0.0.1", None, IPS) is False


def test_dueno_e_ips_salen_de_la_cajita_o_de_voz_env(tmp_path, monkeypatch):
    env = tmp_path / "voz.env"
    env.write_text("SECRE_VOZ_IPS=100.64.0.10, 100.64.0.11\nSECRE_VOZ_LOGIN=marta@example.com\n")
    for v in ("SECRE_CAJITA_IPS", "SECRE_VOZ_IPS", "SECRE_CAJITA_LOGIN", "SECRE_VOZ_LOGIN"):
        monkeypatch.delenv(v, raising=False)
    assert cajita.ips_permitidas(env) == IPS
    assert cajita.dueno_tailnet(env) == DUENO
    monkeypatch.setenv("SECRE_CAJITA_IPS", "100.64.0.12")
    assert cajita.ips_permitidas(env) == frozenset({"100.64.0.12"})


@pytest.mark.parametrize("cabeceras,esperado", [
    ({}, True),
    ({"origin": "https://caja.test:8469"}, True),
    ({"origin": "http://127.0.0.1:8649", "host": "127.0.0.1:8649"}, True),
    ({"origin": "https://malo.example"}, False),
    ({"origin": "null"}, False),
    ({"sec-fetch-site": "cross-site"}, False),
])
def test_origen(cabeceras, esperado):
    assert cajita.origen_aceptable(cabeceras, "https://caja.test:8469") is esperado


def test_el_token_no_sale_en_el_log():
    linea = '"GET /s/AbC-_123xyzAbC-_123xyzAbC-_123xyzAbC-_12 HTTP/1.1" 200 -'
    assert cajita.tapar_ruta(linea) == '"GET /s/<oculto> HTTP/1.1" 200 -'


# --- archivo y barrido -----------------------------------------------------------


def _entorno(tmp_path, reloj):
    return Entorno(cajitas=Cajitas(tmp_path / "cajitas"), reloj=reloj)


def test_archivo_se_borra_al_caducar_y_al_pedirlo(tmp_path, reloj):
    ficha, token = _crear(tmp_path, reloj(), ttl_s=120)
    entorno = _entorno(tmp_path, reloj)
    r = cajita.atender_post(entorno, token, {"csrf": ficha.csrf, "c_api_key": SECRETO}, {})
    assert r.codigo == 200 and SECRETO not in r.cuerpo
    resultado = entorno.cajitas.resultado(ficha.id)
    ruta = tmp_path / "secretos" / f"{ficha.id}-api_key"
    assert resultado["archivo"] == str(ruta) and ruta.read_text() == SECRETO
    assert stat.S_IMODE(ruta.stat().st_mode) == 0o600
    assert stat.S_IMODE(ruta.parent.stat().st_mode) == 0o700
    entorno.cajitas.barrer(reloj())
    assert ruta.exists()
    reloj.avanzar(seconds=121)
    assert entorno.cajitas.barrer(reloj()) == 1
    assert not ruta.exists() and "archivo" not in entorno.cajitas.resultado(ficha.id)

    ficha2, token2 = _crear(tmp_path, reloj())
    cajita.atender_post(entorno, token2, {"csrf": ficha2.csrf, "c_api_key": SECRETO}, {})
    assert entorno.cajitas.limpiar(ficha2.id) == 1
    assert not (tmp_path / "secretos" / f"{ficha2.id}-api_key").exists()


def test_un_campo_vacio_no_gasta_la_cajita(tmp_path, reloj):
    ficha, token = _crear(tmp_path, reloj())
    entorno = _entorno(tmp_path, reloj)
    r = cajita.atender_post(entorno, token, {"csrf": ficha.csrf, "c_api_key": ""}, {})
    assert r.codigo == 400 and "Falta" in r.cuerpo
    assert cajita.atender_get(entorno, token).codigo == 200


def test_sin_csrf_o_desde_otra_web_es_403_y_no_gasta(tmp_path, reloj):
    ficha, token = _crear(tmp_path, reloj())
    entorno = _entorno(tmp_path, reloj)
    assert cajita.atender_post(entorno, token, {"c_api_key": SECRETO}, {}).codigo == 403
    assert cajita.atender_post(entorno, token, {"csrf": ficha.csrf, "c_api_key": SECRETO},
                               {"origin": "https://malo.example"}).codigo == 403
    assert cajita.atender_get(entorno, token).codigo == 200


def test_la_cajita_de_un_pedir_dato_muere_con_su_espera(tmp_path, reloj):
    from lasecre.almacen import Almacen, TipoSolicitud
    from lasecre.datos import Formato

    with Almacen(tmp_path / "estado.sqlite3") as almacen:
        solicitud = almacen.crear_solicitud(TipoSolicitud.DOSFA, "Entrar en Ejemplo (login.example.com)",
                                            7, reloj(), timeout_s=300, detalle="chrome",
                                            formato=Formato.CODIGO)
    cajitas = Cajitas(tmp_path / "cajitas")
    ficha, token = cajita.para_solicitud(cajitas, solicitud, reloj())
    assert ficha.destino == "chrome" and ficha.host == "login.example.com"
    assert ficha.campos[0].otp and ficha.campos[0].formato == "codigo"
    assert ficha.caduca_en == solicitud.expira_en
    viva = {"si": True}
    entorno = Entorno(cajitas=cajitas, solicitud_viva=lambda _id: viva["si"], reloj=reloj)
    html = cajita.atender_get(entorno, token).cuerpo
    assert "Solo se teclea en login.example.com" in html and "one-time-code" in html
    viva["si"] = False  # la persona contestó por el chat
    assert cajita.atender_get(entorno, token).codigo == 410


def test_campos_publicos_dicen_a_la_app_como_contestar_sin_valores():
    from lasecre.cajita import Campo, campos_publicos

    class Ficha:
        campos = [Campo("usuario", "Usuario", secreto=False), Campo("valor", "Código", otp=True, numerico=True)]

    assert campos_publicos(Ficha()) == [
        {"nombre": "usuario", "etiqueta": "Usuario", "secreto": False, "otp": False, "numerico": False},
        {"nombre": "valor", "etiqueta": "Código", "secreto": True, "otp": True, "numerico": True},
    ]
