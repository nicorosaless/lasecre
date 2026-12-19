"""Emparejamiento por dispositivo en `secre-enlace-t3` (contrato v1, §3):
`POST /api/emparejar`, el token de dispositivo en las rutas `/api/*`,
`/api/dispositivos`, `/api/instancia`, `/salud` y el gancho de la web de
bienvenida (`lasecre.asistente_web.manejar`).

El `Puente` de verdad en 127.0.0.1:0 con peticiones HTTP reales.
"""
from __future__ import annotations

import http.client
import importlib.machinery
import importlib.util
import json
import sys
import threading
import types
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest
from tests import privado

from lasecre import apns, chat_app, instancia
from lasecre.dispositivos import Dispositivos

RAIZ = Path(__file__).resolve().parent.parent
DUENO = "marta@example.com"
MAC = "100.64.0.10"
TAILNET = {"X-Forwarded-For": "100.64.0.77", "Tailscale-User-Login": DUENO}


def _modulo():
    ruta = RAIZ / "scripts" / "secre-enlace-t3"
    cargador = importlib.machinery.SourceFileLoader("secre_enlace_t3_emparejar", str(ruta))
    spec = importlib.util.spec_from_loader("secre_enlace_t3_emparejar", cargador)
    modulo = importlib.util.module_from_spec(spec)
    cargador.exec_module(modulo)
    return modulo


class Caja:
    pass


@pytest.fixture
def caja(tmp_path, monkeypatch):
    from lasecre import rutas

    monkeypatch.setenv("SECRETARIA_AVISOS_CLAVE", str(tmp_path / "avisos-clave"))
    monkeypatch.setenv("SECRETARIA_AVISOS_TOML", str(tmp_path / "avisos.toml"))
    monkeypatch.setenv("SECRE_CONEXIONES", str(tmp_path / "conexiones.json"))
    legado = apns.emparejamiento().token

    class RutasFalsas:
        raiz_estado = tmp_path
        db_estado = tmp_path / "estado.sqlite3"

    monkeypatch.setattr(rutas, "Rutas", RutasFalsas)
    m = _modulo()

    class Puente(m.Puente):
        acceso_cajita = (DUENO, frozenset({MAC}))
        broker = chat_app.BrokerSSE()
        cola_deshacer = chat_app.ColaDeshacer()
        limite_emparejar = m.Limite()

    servidor = ThreadingHTTPServer(("127.0.0.1", 0), Puente)
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    c = Caja()
    c.m, c.raiz, c.legado, c.puerto = m, tmp_path, legado, servidor.server_address[1]
    c.disp = Dispositivos(tmp_path)
    yield c
    servidor.shutdown()
    servidor.server_close()


def pedir(caja, metodo, ruta, cuerpo=None, cabeceras=None, crudo: bytes | None = None):
    conexion = http.client.HTTPConnection("127.0.0.1", caja.puerto, timeout=10)
    cab = dict(cabeceras or {})
    datos = crudo
    if cuerpo is not None:
        datos = json.dumps(cuerpo).encode()
    if datos is not None:
        cab.setdefault("Content-Type", "application/json")
    conexion.request(metodo, ruta, body=datos, headers=cab)
    r = conexion.getresponse()
    texto = r.read()
    conexion.close()
    try:
        return r.status, json.loads(texto)
    except ValueError:
        return r.status, texto


def emparejar(caja, codigo, nombre="iPhone de Marta", cabeceras=None):
    return pedir(caja, "POST", "/api/emparejar",
                 {"codigo": codigo, "nombre": nombre, "plataforma": "ios"}, cabeceras)


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def con_instancia(caja, **extra):
    extra.setdefault("modulos", ("t3",))
    return instancia.cambiar(caja.raiz, nombre="Naru", dueno_login=DUENO, dueno_nombre="Marta",
                             url="https://caja.tail1234.ts.net:8469", **extra)


def token_nuevo(caja):
    codigo, datos = emparejar(caja, caja.disp.ofrecer().codigo_largo)
    assert codigo == 200, datos
    return datos["token"], datos["dispositivo"]["id"]


# --- POST /api/emparejar -------------------------------------------------------------


def test_emparejar_con_el_codigo_largo(caja):
    con_instancia(caja)
    codigo, datos = emparejar(caja, caja.disp.ofrecer().codigo_largo, cabeceras=TAILNET)
    assert codigo == 200 and datos["ok"] is True
    assert datos["dispositivo"]["nombre"] == "iPhone de Marta"
    assert datos["dispositivo"]["id"].startswith("d_")
    assert datos["instancia"] == {"nombre": "Naru", "dueno": "Marta",
                                  "url": "https://caja.tail1234.ts.net:8469"}
    assert caja.disp.validar(datos["token"]) is not None


def test_emparejar_con_el_corto_y_sin_instancia(caja):
    corto = caja.disp.ofrecer().codigo_corto.replace("-", "").lower()
    codigo, datos = emparejar(caja, corto)
    assert codigo == 200
    assert datos["instancia"]["nombre"] == "Naru"


@pytest.mark.parametrize("crudo", [b"no es json", b"[]", b'{"nombre": "x"}', b'{"codigo": 7}',
                                   b'{"codigo": "ABCD-EFGH", "nombre": 3}'])
def test_cuerpo_mal_es_400(caja, crudo):
    assert pedir(caja, "POST", "/api/emparejar", crudo=crudo)[0] == 400


def test_desconocido_401_y_ya_usado_410(caja):
    oferta = caja.disp.ofrecer()
    assert emparejar(caja, "ABCD-EFGH")[0] == 401
    assert emparejar(caja, oferta.codigo_largo)[0] == 200
    assert emparejar(caja, oferta.codigo_largo)[0] == 410


def test_mas_de_10_fallos_por_minuto_es_429(caja):
    for _ in range(10):
        assert emparejar(caja, "ABCD-EFGH")[0] == 401
    buena = caja.disp.ofrecer().codigo_largo
    assert emparejar(caja, buena)[0] == 429


def test_el_limite_olvida_lo_de_hace_un_minuto(caja):
    limite = caja.m.Limite(maximo=2, ventana_s=60)
    limite.fallo(ahora=0.0)
    limite.fallo(ahora=1.0)
    assert limite.bloqueado(ahora=30.0)
    assert not limite.bloqueado(ahora=61.5)


def test_por_tailscale_otro_login_es_403_si_hay_dueno(caja):
    oferta = caja.disp.ofrecer()
    otro = {"X-Forwarded-For": MAC, "Tailscale-User-Login": "intruso@example.com"}
    con_instancia(caja)
    assert emparejar(caja, oferta.codigo_largo, cabeceras=otro)[0] == 403
    # La oferta sigue viva para el dueño.
    assert emparejar(caja, oferta.codigo_largo, cabeceras=TAILNET)[0] == 200


def test_sin_dueno_en_la_instancia_no_se_mira_el_login(caja):
    instancia.cambiar(caja.raiz, nombre="Naru")
    otro = {"X-Forwarded-For": MAC, "Tailscale-User-Login": "quien@example.com"}
    assert emparejar(caja, caja.disp.ofrecer().codigo_largo, cabeceras=otro)[0] == 200


def test_ni_el_codigo_ni_el_token_van_al_log(caja, capsys):
    oferta = caja.disp.ofrecer()
    _, datos = emparejar(caja, oferta.codigo_largo)
    pedir(caja, "GET", f"/api/instancia?codigo={oferta.codigo_corto}&token=abc", None,
          bearer(datos["token"]))
    pedir(caja, "POST", f"/api/emparejar?c={oferta.codigo_largo}", {"codigo": "x"})
    err = capsys.readouterr().err
    assert "/api/emparejar" in err
    for secreto in (oferta.codigo_largo, oferta.codigo_corto, datos["token"]):
        assert secreto not in err


# --- el token de dispositivo en las rutas de siempre -----------------------------------


@pytest.mark.parametrize("metodo,ruta,cuerpo", [
    ("GET", "/api/ajustes", None),
    ("GET", "/api/avisos", None),
    ("GET", "/api/chat/historial", None),
    ("GET", "/api/plazos", None),
    ("POST", "/api/chat/mensajes", {"uid": "0f8e4b2a-1111-4222-8333-944455556666", "texto": "hola"}),
])
def test_el_token_de_dispositivo_vale_por_tailscale(caja, monkeypatch, metodo, ruta, cuerpo):
    monkeypatch.setattr(caja.m, "despertar_chat", lambda registro: True)
    token, _ = token_nuevo(caja)
    # Por el tailnet, desde una IP que no está en la lista de la cajita: vale el token.
    codigo, _ = pedir(caja, metodo, ruta, cuerpo, {**TAILNET, **bearer(token)})
    assert codigo in (200, 202)
    codigo, _ = pedir(caja, metodo, ruta, cuerpo, {**TAILNET, **bearer(token + "x")})
    assert codigo in (401, 403)


def test_el_token_de_dispositivo_de_otro_login_no_vale(caja):
    con_instancia(caja)
    token, _ = token_nuevo(caja)
    otro = {"X-Forwarded-For": MAC, "Tailscale-User-Login": "intruso@example.com"}
    assert pedir(caja, "GET", "/api/instancia", None, {**otro, **bearer(token)})[0] == 401
    assert pedir(caja, "GET", "/api/chat/historial", None, {**otro, **bearer(token)})[0] == 403


def test_el_token_de_siempre_sigue_valiendo(caja):
    assert pedir(caja, "GET", "/api/ajustes", None, bearer(caja.legado))[0] == 200
    assert pedir(caja, "GET", "/api/instancia", None, bearer(caja.legado))[0] == 200
    # En el chat, el de siempre sigue pidiendo además la red del dueño.
    lejos = {"X-Forwarded-For": "100.64.0.99", "Tailscale-User-Login": DUENO}
    assert pedir(caja, "GET", "/api/chat/historial", None, {**lejos, **bearer(caja.legado)})[0] == 403
    cerca = {"X-Forwarded-For": MAC, "Tailscale-User-Login": DUENO}
    assert pedir(caja, "GET", "/api/chat/historial", None, {**cerca, **bearer(caja.legado)})[0] == 200


def test_avisos_sin_dueno_ni_token_es_403(caja):
    assert pedir(caja, "GET", "/api/avisos", None, TAILNET)[0] == 403
    assert pedir(caja, "GET", "/api/avisos")[0] == 200  # local


def test_modulo_autorizado_acepta_dispositivos(caja):
    token, _ = token_nuevo(caja)
    emp = apns.leer_emparejamiento()
    assert caja.m.autorizado(f"Bearer {token}", emp, caja.disp)
    assert caja.m.autorizado(f"Bearer {emp.token}", emp, caja.disp)
    assert not caja.m.autorizado(f"Bearer {token}", emp)
    assert not caja.m.autorizado("Bearer nada", None, caja.disp)


# --- /api/dispositivos, /api/instancia, /salud ---------------------------------------


def test_dispositivos_lista_y_revocar(caja):
    token, id_ = token_nuevo(caja)
    otro, id_otro = token_nuevo(caja)
    codigo, datos = pedir(caja, "GET", "/api/dispositivos", None, bearer(token))
    assert codigo == 200
    filas = {d["id"]: d for d in datos["dispositivos"]}
    assert filas[id_]["este"] is True and filas[id_otro]["este"] is False
    assert set(filas[id_]) == {"id", "nombre", "plataforma", "creado", "ultimo_uso", "este"}
    assert token not in json.dumps(datos)
    # El dueño por Tailscale, sin token.
    dueno = {"X-Forwarded-For": MAC, "Tailscale-User-Login": DUENO}
    assert pedir(caja, "GET", "/api/dispositivos", None, dueno)[0] == 200
    assert pedir(caja, "GET", "/api/dispositivos", None, TAILNET)[0] == 401

    codigo, datos = pedir(caja, "POST", f"/api/dispositivos/{id_otro}/revocar", None, bearer(token))
    assert (codigo, datos["ok"]) == (200, True)
    assert pedir(caja, "GET", "/api/instancia", None, bearer(otro))[0] == 401
    assert pedir(caja, "POST", f"/api/dispositivos/{id_otro}/revocar", None, bearer(token))[0] == 404
    assert pedir(caja, "POST", f"/api/dispositivos/{id_}/revocar", None, TAILNET)[0] == 401


def test_instancia_con_toml(caja):
    con_instancia(caja)
    token, _ = token_nuevo(caja)
    codigo, datos = pedir(caja, "GET", "/api/instancia", None, bearer(token))
    assert codigo == 200
    assert datos["nombre"] == "Naru" and datos["dueno"] == "Marta"
    assert datos["modulos"] == ["t3"] and "legado" not in datos
    assert datos["capacidades"] == {"navegador_en_vivo": False, "voz": False}
    assert datos["version"] == caja.m.version()


def test_instancia_legada_y_sin_token(caja):
    token, _ = token_nuevo(caja)
    codigo, datos = pedir(caja, "GET", "/api/instancia", None, bearer(token))
    assert codigo == 200 and datos["modulos"] == [] and datos["legado"] is True
    assert datos["capacidades"]["voz"] is True
    assert pedir(caja, "GET", "/api/instancia")[0] == 401


def test_salud_sin_token(caja):
    from lasecre import rutas

    codigo, datos = pedir(caja, "GET", "/salud", None, TAILNET)
    assert codigo == 200 and datos == {"ok": True, "version": caja.m.version(),
                                       "instancia": instancia.huella(rutas.Rutas().raiz_estado)}
    assert caja.m.version() != ""


# --- la web de bienvenida -------------------------------------------------------------


@pytest.fixture
def web(monkeypatch):
    llamadas = []
    falso = types.ModuleType("lasecre.asistente_web")

    def manejar(metodo, ruta, cabeceras, cuerpo, ip):
        llamadas.append((metodo, ruta, cabeceras, cuerpo, ip))
        if ruta.startswith("/api/setup/nada"):
            return None
        return 200, "text/html; charset=utf-8", "<p>hola</p>".encode()

    falso.manejar = manejar
    monkeypatch.setitem(sys.modules, "lasecre.asistente_web", falso)
    return llamadas


def test_bienvenida_get_raiz(caja, web):
    codigo, cuerpo = pedir(caja, "GET", "/", None, TAILNET)
    assert (codigo, cuerpo) == (200, b"<p>hola</p>")
    metodo, ruta, cabeceras, crudo, ip = web[0]
    assert (metodo, ruta, crudo, ip) == ("GET", "/", b"", "127.0.0.1")
    assert cabeceras["tailscale-user-login"] == DUENO


def test_bienvenida_post_setup(caja, web):
    codigo, _ = pedir(caja, "POST", "/api/setup/dueno?x=1", {"login": DUENO})
    assert codigo == 200
    metodo, ruta, cabeceras, crudo, _ = web[0]
    assert (metodo, ruta) == ("POST", "/api/setup/dueno?x=1")
    assert json.loads(crudo) == {"login": DUENO}
    assert cabeceras["content-type"] == "application/json"


def test_bienvenida_none_o_grande(caja, web):
    assert pedir(caja, "POST", "/api/setup/nada", {})[0] == 404
    grande = b"x" * (caja.m.TOPE_CUERPO + 1)
    assert pedir(caja, "POST", "/api/setup/dueno", crudo=grande)[0] == 413
    assert len(web) == 1


def test_sin_asistente_web_es_404(caja, monkeypatch):
    monkeypatch.setitem(sys.modules, "lasecre.asistente_web", None)  # import → ImportError
    assert pedir(caja, "GET", "/")[0] == 404
    assert pedir(caja, "POST", "/api/setup/dueno", {})[0] == 404


# --- perfil y puerto -----------------------------------------------------------------


def test_perfil_y_puerto_de_las_variables(monkeypatch, tmp_path):
    monkeypatch.setenv("SECRE_PERFIL", str(tmp_path / "profiles" / "secre"))
    monkeypatch.setenv("SECRE_PUERTO_ENLACE", "8700")
    m = _modulo()
    assert m.PERFIL == tmp_path / "profiles" / "secre" and m.PUERTO == 8700
    monkeypatch.delenv("SECRE_PERFIL")
    monkeypatch.delenv("SECRE_PUERTO_ENLACE")
    m = _modulo()
    assert m.PERFIL == Path.home() / ".hermes/profiles/secretaria-upc" and m.PUERTO == 8649


def test_naru_push_alta_rotacion_y_revocacion(caja):
    token, ident = token_nuevo(caja)
    registro = {"app": apns.NARU, "apns": "a"*64, "entorno": "produccion"}
    assert pedir(caja, "POST", "/api/dispositivo", registro, bearer(caja.legado))[0] == 400
    assert pedir(caja, "POST", "/api/dispositivo", registro)[0] == 401
    cab = {**TAILNET, **bearer(token)}
    estado, res = pedir(caja, "POST", "/api/dispositivo", registro, cab)
    assert estado == 200 and apns.de_b64url(res["clave"]) == apns.clave_naru(apns.leer_emparejamiento(), ident)
    assert registro["apns"] in apns.Dispositivos(caja.raiz).destinos()
    _, ajustes = pedir(caja, "GET", "/api/ajustes", cabeceras=cab)
    assert res["clave"] not in str(ajustes) and registro["apns"] not in str(ajustes)
    assert pedir(caja, "POST", "/api/dispositivo", {"app": apns.NARU, "desactivar": True}, cab)[0] == 200
    assert not apns.Dispositivos(caja.raiz).todos()
    assert pedir(caja, "POST", "/api/dispositivo", registro, cab)[0] == 200
    assert pedir(caja, "POST", f"/api/dispositivos/{ident}/revocar", {}, cab)[0] == 200
    assert not apns.Dispositivos(caja.raiz).todos()
    assert pedir(caja, "POST", "/api/dispositivo", registro, cab)[0] == 401


@privado.modulo("lasecre_t3")
def test_actividad_privada_y_respuesta_solo_una_vez(caja, monkeypatch):
    from lasecre import tarjetas
    from lasecre_t3 import t3
    from datetime import datetime, timezone
    token, _ = token_nuevo(caja)
    cab = {**TAILNET, **bearer(token)}
    contexto = {"clase": "hilo", "threadId": "h", "titulo": "Prueba", "peticion": {
        "requestId": "p", "preguntas": [{"id": "q", "pregunta": "Elige",
        "opciones": [{"etiqueta": "Azul", "valor": "blue"}]}]}}
    libro = tarjetas.Libro(caja.raiz)
    libro.poner("hilo:h", "necesito", "telegram", "1", "Prueba", datetime.now(timezone.utc),
                estado="pregunta", contexto=contexto)
    assert pedir(caja, "GET", "/api/actividad")[0] == 403
    codigo, res = pedir(caja, "GET", "/api/actividad", cabeceras=cab)
    assert codigo == 200 and res["hilos"][0]["preguntas"][0]["opciones"] == ["Azul"]
    llamadas = []
    monkeypatch.setattr(t3, "token", lambda: "falso")
    monkeypatch.setattr(t3.T3Mcp, "__init__", lambda self, token: None)
    monkeypatch.setattr(t3.T3Mcp, "llamar", lambda self, herramienta, **kw: llamadas.append(kw))
    def responder(p, valor):
        return pedir(caja, "POST", "/api/actividad/responder",
                     {"id": "h", "peticion": p, "respuestas": {"q": valor}}, cab)[0]
    assert responder("vieja", 0) == 409
    assert responder("p", -1) == 400
    assert responder("p", 0) == 200
    assert responder("p", 0) == 409
    assert len(llamadas) == 1 and llamadas[0]["answers"] == {"q": "blue"}
    assert pedir(caja, "GET", "/api/actividad", cabeceras=cab)[1]["hilos"] == []


def test_instancia_anuncia_la_voz_solo_con_su_modulo(caja):
    con_instancia(caja, modulos=("t3", "voz"))
    token, _ = token_nuevo(caja)
    codigo, datos = pedir(caja, "GET", "/api/instancia", None, bearer(token))
    assert codigo == 200 and datos["capacidades"]["voz"] is True
