"""`/api/ajustes` y `/api/prueba` en `secre-enlace-t3`: la app lee y cambia
cómo le llegan los avisos y se manda uno de prueba.

Todo con el token del emparejamiento; nunca sale un token APNs ni la clave.
La prueba va solo por la app (`CanalApns`) y no se apunta en el historial:
aquí el canal es falso y nada toca APNs.
"""

from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import threading
import urllib.error
import urllib.request
from datetime import datetime, timezone
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from lasecre import apns, avisos, canales, eventos

RUTA = Path(__file__).resolve().parent.parent / "scripts" / "secre-enlace-t3"
TOKEN_APNS = "c0ffee" * 8
# Mediodía en Madrid: fuera de las horas de silencio por defecto.
MEDIODIA = datetime(2026, 11, 30, 11, 0, tzinfo=timezone.utc)
PREVIO = 'canal = "ambos"\nchat = "12345"\n\n[canales]\nci = "app"\n'


def cargar():
    cargador = importlib.machinery.SourceFileLoader("secre_enlace_t3_ajustes", str(RUTA))
    spec = importlib.util.spec_from_loader("secre_enlace_t3_ajustes", cargador)
    modulo = importlib.util.module_from_spec(spec)
    cargador.exec_module(modulo)
    return modulo


@pytest.fixture
def caja(tmp_path, monkeypatch):
    monkeypatch.setenv("SECRETARIA_AVISOS_CLAVE", str(tmp_path / "avisos-clave"))
    monkeypatch.setenv("SECRETARIA_AVISOS_TOML", str(tmp_path / "avisos.toml"))
    (tmp_path / "avisos.toml").write_text(PREVIO, encoding="utf-8")
    emp = apns.emparejamiento()
    # Una instalación de La secre emparejada: Avisos ya no recibe alertas.
    from lasecre.dispositivos import Dispositivos as Sesiones

    sesiones = Sesiones(tmp_path)
    _, sesion = sesiones.canjear(sesiones.ofrecer().codigo_largo, "iPhone de prueba", "ios")
    apns.Dispositivos(tmp_path).registrar(TOKEN_APNS, "sandbox", nombre="iPhone de prueba",
                                          app=apns.NARU, version="202612151050",
                                          dispositivo=sesion.id)
    return tmp_path, emp


class CanalFalso:
    def __init__(self, disponible=True, falla=None):
        self.disponible = disponible
        self.falla = falla
        self.enviados = []

    def enviar(self, aviso):
        if self.falla:
            raise self.falla
        self.enviados.append(dict(aviso))


# --- sin HTTP ------------------------------------------------------------------------


def test_el_estado_lleva_grupos_opciones_y_dispositivos_sin_secretos(caja):
    m = cargar()
    raiz, emp = caja
    estado = m.estado_ajustes(raiz)
    assert estado["ok"] is True
    assert [g["id"] for g in estado["grupos"]] == list(avisos.ORDEN_GRUPOS)
    assert estado["grupos"][0] == {"id": "correo", "nombre": "Correo", "auto": avisos.AUTO["correo"]}
    assert [o["id"] for o in estado["opciones"]] == list(avisos.NIVELES)
    assert set(estado["opciones"][0]) == {"id", "nombre", "detalle"}
    assert set(estado["niveles"]) == set(avisos.ORDEN_GRUPOS)
    assert {"silencio", "agrupar", "canal", "usa_app"} <= set(estado)
    assert estado["dispositivo"]["emparejado"] is True
    assert estado["dispositivo"]["dispositivos"] == [
        {"nombre": "iPhone de prueba", "entorno": "sandbox", "version": "202612151050",
         "visto": estado["dispositivo"]["dispositivos"][0]["visto"]}]
    crudo = json.dumps(estado)
    assert TOKEN_APNS not in crudo and emp.token not in crudo
    assert apns.b64url(emp.clave) not in crudo


def test_sin_emparejar_lo_dice(tmp_path, monkeypatch):
    monkeypatch.setenv("SECRETARIA_AVISOS_CLAVE", str(tmp_path / "no-hay"))
    monkeypatch.setenv("SECRETARIA_AVISOS_TOML", str(tmp_path / "avisos.toml"))
    estado = cargar().estado_ajustes(tmp_path)
    assert estado["dispositivo"] == {"emparejado": False, "dispositivos": []}


def test_la_prueba_de_un_grupo_urgente_sale_time_sensitive(caja):
    m = cargar()
    raiz, _ = caja
    avisos.guardar_ajustes({"niveles": {"ci": "urgente"}})
    canal = CanalFalso()
    codigo, cuerpo = m.probar({"grupo": "ci"}, raiz, canal=canal, ahora=MEDIODIA)
    assert codigo == 200
    assert cuerpo == {"ok": True, "enviado": True, "nivel": "timeSensitive",
                      "interrupcion": "time-sensitive", "noche": False}
    (push,) = canal.enviados
    assert push["level"] == "timeSensitive" and push["group"] == "ci"
    assert push["id"] == "prueba-ci" and push["title"] == "Aviso de prueba"
    assert "aviso" not in push and "t.me" not in json.dumps(push)
    # La prueba no se apunta en el historial.
    assert eventos.Libro(raiz).recientes(limite=10, activos=False) == []


def test_la_prueba_por_la_app_de_verdad_con_un_emisor_falso(caja):
    m = cargar()
    raiz, _ = caja
    llamadas = []

    class Emisor:
        def enviar(self, clave, envios):
            llamadas.extend(envios)
            return [{"apns": e["apns"], "estado": 200, "razon": ""} for e in envios]

    canal = canales.CanalApns(raiz, emisor=Emisor())
    codigo, cuerpo = m.probar({"grupo": "correo", "urgencia": "alta"}, raiz, canal=canal,
                              ahora=MEDIODIA)
    assert codigo == 200 and cuerpo["enviado"] is True
    (envio,) = llamadas
    assert envio["apns"] == TOKEN_APNS
    assert envio["cuerpo"]["aps"]["interruption-level"] == cuerpo["interrupcion"]
    claro = json.loads(envio["claro"])
    assert claro["titulo"] == "Aviso de prueba" and "Correo" in claro["cuerpo"]


def test_solo_app_no_llama_al_canal(caja):
    m = cargar()
    raiz, _ = caja
    avisos.guardar_ajustes({"niveles": {"agenda": "solo_app"}})
    canal = CanalFalso()
    codigo, cuerpo = m.probar({"grupo": "agenda"}, raiz, canal=canal, ahora=MEDIODIA)
    assert codigo == 200
    assert cuerpo["ok"] is True and cuerpo["enviado"] is False and cuerpo["nivel"] == "solo_app"
    assert cuerpo["motivo"] and canal.enviados == []


def test_sin_dispositivos_es_409(caja):
    m = cargar()
    raiz, _ = caja
    apns.Dispositivos(raiz).quitar(TOKEN_APNS)
    codigo, cuerpo = m.probar({"grupo": "ci"}, raiz, canal=canales.CanalApns(raiz),
                              ahora=MEDIODIA)
    assert codigo == 409 and cuerpo["ok"] is False


def test_una_segunda_prueba_inmediata_es_429(caja):
    m = cargar()
    raiz, _ = caja
    canal = CanalFalso()
    assert m.probar({"grupo": "ci"}, raiz, canal=canal, ahora=MEDIODIA)[0] == 200
    codigo, cuerpo = m.probar({"grupo": "t3"}, raiz, canal=canal, ahora=MEDIODIA)
    assert codigo == 429 and cuerpo["ok"] is False and len(canal.enviados) == 1


def test_si_apns_falla_es_502_sin_secretos(caja):
    m = cargar()
    raiz, emp = caja
    falla = canales.CanalError(f"token-que-no-debe-salir {emp.token}")
    codigo, cuerpo = m.probar({"grupo": "ci"}, raiz, canal=CanalFalso(falla=falla),
                              ahora=MEDIODIA)
    assert codigo == 502 and cuerpo["ok"] is False
    assert "token-que-no-debe-salir" not in json.dumps(cuerpo)
    assert emp.token not in json.dumps(cuerpo)


@pytest.mark.parametrize("datos", [{"grupo": "nada"}, {"grupo": "ci", "urgencia": "critica"},
                                   {}, ["ci"], {"grupo": 3}])
def test_una_prueba_que_no_vale_es_400(caja, datos):
    m = cargar()
    raiz, _ = caja
    canal = CanalFalso()
    with pytest.raises(m.Invalido):
        m.probar(datos, raiz, canal=canal, ahora=MEDIODIA)
    assert canal.enviados == []


# --- por HTTP ------------------------------------------------------------------------


@pytest.fixture
def servidor(caja, monkeypatch):
    from lasecre import rutas

    raiz, emp = caja

    class RutasFalsas:
        raiz_estado = raiz

    monkeypatch.setattr(rutas, "Rutas", RutasFalsas)
    m = cargar()
    canal = CanalFalso()
    monkeypatch.setattr(m, "canal_de_prueba", lambda raiz, ajustes: canal)
    http = ThreadingHTTPServer(("127.0.0.1", 0), m.Puente)
    threading.Thread(target=http.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{http.server_address[1]}", emp, raiz, canal
    http.shutdown()
    http.server_close()


def pedir(url, metodo="GET", datos=None, token=None, crudo=None):
    cuerpo = crudo if crudo is not None else (json.dumps(datos).encode() if datos is not None else None)
    peticion = urllib.request.Request(url, data=cuerpo, method=metodo)
    if cuerpo is not None:
        peticion.add_header("Content-Type", "application/json")
    if token:
        peticion.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(peticion, timeout=10) as respuesta:
            return respuesta.status, json.loads(respuesta.read())
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read())


@pytest.mark.parametrize("token", [None, "malo" * 10])
@pytest.mark.parametrize("metodo,ruta,datos", [
    ("GET", "/api/ajustes", None), ("POST", "/api/ajustes", {"agrupar": "grupo"}),
    ("POST", "/api/prueba", {"grupo": "ci"})])
def test_sin_token_o_con_uno_malo_es_401(servidor, token, metodo, ruta, datos):
    base, _, raiz, canal = servidor
    antes = (raiz / "avisos.toml").read_text()
    codigo, cuerpo = pedir(base + ruta, metodo, datos, token)
    assert codigo == 401 and cuerpo["ok"] is False
    assert (raiz / "avisos.toml").read_text() == antes and canal.enviados == []


def test_get_devuelve_los_siete_grupos_en_orden_sin_tokens(servidor):
    base, emp, _, _ = servidor
    codigo, cuerpo = pedir(base + "/api/ajustes", token=emp.token)
    assert codigo == 200 and cuerpo["ok"] is True
    assert [g["id"] for g in cuerpo["grupos"]] == list(avisos.ORDEN_GRUPOS) and len(cuerpo["grupos"]) == 7
    crudo = json.dumps(cuerpo)
    assert TOKEN_APNS not in crudo and emp.token not in crudo and apns.b64url(emp.clave) not in crudo


def test_post_guarda_preserva_lo_demas_y_devuelve_el_estado(servidor):
    base, emp, raiz, _ = servidor
    cambios = {"niveles": {"correo": "urgente"}, "agrupar": "grupo"}
    codigo, cuerpo = pedir(base + "/api/ajustes", "POST", cambios, emp.token)
    assert codigo == 200 and cuerpo["ok"] is True
    assert cuerpo["niveles"]["correo"] == "urgente" and cuerpo["agrupar"] == "grupo"
    assert [g["id"] for g in cuerpo["grupos"]] == list(avisos.ORDEN_GRUPOS)
    leidos = avisos.Ajustes.leer()
    assert leidos.nivel_de("correo") == "urgente" and leidos.agrupar == "grupo"
    assert leidos.canal == "ambos" and leidos.chat == "12345" and dict(leidos.canales) == {"ci": "app"}
    assert pedir(base + "/api/ajustes", token=emp.token)[1] == cuerpo


@pytest.mark.parametrize("crudo", [b'{"niveles": {"correo": "a tope"}}', b'["correo"]',
                                   b'{"agrupar": "nunca"}', b"no es json"])
def test_post_que_no_vale_es_400_y_no_toca_el_fichero(servidor, crudo):
    base, emp, raiz, _ = servidor
    antes = (raiz / "avisos.toml").read_bytes()
    codigo, cuerpo = pedir(base + "/api/ajustes", "POST", token=emp.token, crudo=crudo)
    assert codigo == 400 and cuerpo["ok"] is False and cuerpo["error"]
    assert (raiz / "avisos.toml").read_bytes() == antes


def test_prueba_por_http(servidor):
    base, emp, _, canal = servidor
    codigo, cuerpo = pedir(base + "/api/prueba", "POST", {"grupo": "ci"}, emp.token)
    assert codigo == 200 and cuerpo["enviado"] is True and len(canal.enviados) == 1
    assert pedir(base + "/api/prueba", "POST", {"grupo": "ci"}, emp.token)[0] == 429
    assert pedir(base + "/api/prueba", "POST", {"grupo": "x"}, emp.token)[0] == 400


def test_prueba_de_naru_solo_al_iphone_que_la_pide(caja, monkeypatch):
    from lasecre.dispositivos import Dispositivos

    raiz, _ = caja
    sesiones = Dispositivos(raiz)
    registros = apns.Dispositivos(raiz)
    recibidos = []

    class Emisor:
        def __init__(self, **_):  # el de verdad recibe raiz y timeout
            pass

        def enviar(self, clave, envios):
            recibidos.extend(e["apns"] for e in envios)
            return [{"estado": 200} for e in envios]

    monkeypatch.setattr(apns, "EmisorScript", Emisor)
    for letra in ("b", "c"):
        _, movil = sesiones.canjear(sesiones.ofrecer().codigo_largo, "Naru", "ios")
        registros.registrar(letra * 64, "produccion", app=apns.NARU, dispositivo=movil.id)
    assert cargar().probar({"grupo": "ci"}, raiz, dispositivo=movil)[0] == 200
    assert recibidos == ["c" * 64]
    registros.desvincular(movil.id)
    assert cargar().probar({"grupo": "ci"}, raiz, dispositivo=movil)[0] != 200
    assert recibidos == ["c" * 64]
