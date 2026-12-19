"""`scripts/secre-enlace-t3`: el navegador de la secre en la app (contrato-navegador
§3 y §4; fases 2 y 3). El gateway empuja `tarea`, `paso` y `fotograma` por
`/interno/chat/evento`; la app los recibe por el SSE, pide el fotograma a
`GET /api/tareas/<id>/fotograma` y para con `POST /api/tareas/<id>/parar`."""
from __future__ import annotations

import base64
import hashlib
import hmac
import http.client
import json
import threading
import time
from datetime import datetime, timezone
from http.server import ThreadingHTTPServer

import pytest

from lasecre import apns, chat_app
from test_enlace_chat import DUENO, MAC, TAILNET, _modulo

SECRETO = b"secreto-del-webhook"
JPEG = b"\xff\xd8\xff\xe0" + b"j" * 90_000  # más que el tope del chat: un fotograma de verdad


@pytest.fixture
def enlace(tmp_path, monkeypatch):
    from lasecre import rutas

    monkeypatch.setenv("SECRETARIA_AVISOS_CLAVE", str(tmp_path / "avisos-clave"))
    token = apns.emparejamiento().token

    class RutasFalsas:
        raiz_estado = tmp_path
        db_estado = tmp_path / "estado.sqlite3"

    monkeypatch.setattr(rutas, "Rutas", RutasFalsas)
    m = _modulo()
    paradas: list[str] = []
    gateway = {"responde": True}

    def despertar(tarea_id):
        paradas.append(tarea_id)
        return gateway["responde"]

    monkeypatch.setattr(m, "despertar_parada", despertar)

    class Puente(m.Puente):
        acceso_cajita = (DUENO, frozenset({MAC}))
        broker = chat_app.BrokerSSE()
        cola_deshacer = chat_app.ColaDeshacer()
        fotogramas = None
        secreto_interno = SECRETO
        latido_s = 0.05

    servidor = ThreadingHTTPServer(("127.0.0.1", 0), Puente)
    threading.Thread(target=servidor.serve_forever, daemon=True).start()

    class Caja:
        pass

    c = Caja()
    c.m, c.puente, c.puerto, c.paradas, c.gateway = m, Puente, servidor.server_address[1], paradas, gateway
    c.auth = {**TAILNET, "Authorization": f"Bearer {token}"}
    yield c
    servidor.shutdown()
    servidor.server_close()


def pedir(c, metodo, ruta, cuerpo=None, cabeceras=None, crudo=False):
    conexion = http.client.HTTPConnection("127.0.0.1", c.puerto, timeout=10)
    datos = json.dumps(cuerpo).encode() if cuerpo is not None else None
    cab = dict(cabeceras if cabeceras is not None else c.auth)
    if datos is not None:
        cab.setdefault("Content-Type", "application/json")
    conexion.request(metodo, ruta, body=datos, headers=cab)
    r = conexion.getresponse()
    leido = r.read()
    conexion.close()
    if crudo:
        return r.status, leido, dict(r.getheaders())
    try:
        return r.status, json.loads(leido.decode()), dict(r.getheaders())
    except ValueError:
        return r.status, leido.decode(), dict(r.getheaders())


def interno(c, tipo, datos):
    cuerpo = json.dumps({"tipo": tipo, "datos": datos}).encode()
    marca = str(int(time.time()))
    firma = hmac.new(SECRETO, marca.encode() + b"." + cuerpo, hashlib.sha256).hexdigest()
    conexion = http.client.HTTPConnection("127.0.0.1", c.puerto, timeout=10)
    conexion.request("POST", "/interno/chat/evento", body=cuerpo, headers={
        "Content-Type": "application/json", "X-Secre-Marca": marca, "X-Secre-Firma": firma})
    r = conexion.getresponse()
    texto = r.read().decode()
    conexion.close()
    return r.status, json.loads(texto)


def _tarea(estado="trabajando", ident="nav-abc123"):
    return {"id": ident, "titulo": "Mira el Racó", "sitio": "raco.fib.upc.edu",
            "navegador": "upc", "estado": estado, "control": "naru", "paso_actual": None,
            "necesidad": None, "capacidades": {"ver_en_directo": False, "tomar_control": False},
            "cola": None, "iniciada": "2026-12-11T10:00:00+00:00",
            "actualizada": "2026-12-11T10:00:00+00:00", "plazo": None}


def _foto(sensible=False, ident="nav-abc123"):
    datos = {"tarea_id": ident, "sensible": sensible, "ancho": 640, "alto": 400,
             "tomado": datetime(2026, 12, 11, 10, tzinfo=timezone.utc).isoformat()}
    if not sensible:
        datos["jpeg"] = base64.b64encode(JPEG).decode()
    return datos


def _sse(c):
    codigo, texto, _ = pedir(c, "GET", "/api/chat/eventos?once=1")
    assert codigo == 200
    eventos = []
    for bloque in texto.split("\n\n"):
        lineas = dict(linea.split(": ", 1) for linea in bloque.splitlines() if ": " in linea
                      and not linea.startswith(":"))
        if "event" in lineas:
            eventos.append((lineas["event"], json.loads(lineas["data"])))
    return eventos


# --- lo que empuja el gateway ----------------------------------------------------------


def test_la_tarea_y_el_paso_van_al_bus_y_el_sse_reenvia_la_tarea_al_conectar(enlace):
    sub = enlace.puente.broker.suscribir()
    assert interno(enlace, "tarea", _tarea())[0] == 200
    assert interno(enlace, "paso", {"tarea_id": "nav-abc123", "n": 1, "frase": "Miro el Racó"})[0] == 200
    assert sub.siguiente(timeout=2)[0] == "tarea"
    assert sub.siguiente(timeout=2)[0] == "paso"
    enlace.puente.broker.cancelar(sub)
    assert ("tarea", _tarea()) in _sse(enlace)


@pytest.mark.parametrize("tipo,datos", [
    ("tarea", {"estado": "trabajando"}),           # sin id
    ("paso", {"n": 1}),                            # sin tarea
    ("fotograma", {"tarea_id": "../../x", "sensible": True}),
    ("fotograma", {"tarea_id": "nav-1", "sensible": False, "jpeg": "no!"}),
])
def test_un_evento_del_navegador_mal_formado_es_400(enlace, tipo, datos):
    assert interno(enlace, tipo, datos)[0] == 400


def test_el_fotograma_no_viaja_por_el_sse_y_se_sirve_con_las_dos_llaves(enlace):
    sub = enlace.puente.broker.suscribir()
    assert interno(enlace, "fotograma", _foto())[0] == 200
    tipo, evento = sub.siguiente(timeout=2)
    enlace.puente.broker.cancelar(sub)
    assert tipo == "fotograma" and "jpeg" not in evento and evento["sensible"] is False
    assert evento["url"].startswith("/api/tareas/nav-abc123/fotograma?f=")
    codigo, cuerpo, cab = pedir(enlace, "GET", evento["url"], crudo=True)
    assert codigo == 200 and cuerpo == JPEG
    assert cab["Content-Type"] == "image/jpeg" and "no-store" in cab["Cache-Control"]
    assert pedir(enlace, "GET", evento["url"], cabeceras=TAILNET)[0] == 403
    assert pedir(enlace, "GET", "/api/tareas/nav-abc123/fotograma?f=otro")[0] == 404
    assert pedir(enlace, "GET", "/api/tareas/nav-abc123/fotograma?f=%C3%B1")[0] == 404


def test_si_leer_el_fotograma_falla_es_un_500_y_no_un_corte(enlace, monkeypatch):
    class Rotos:
        def leer(self, tarea_id, ident):
            raise RuntimeError("x")

    monkeypatch.setattr(enlace.puente, "fotogramas", Rotos())
    codigo, cuerpo, _ = pedir(enlace, "GET", "/api/tareas/nav-abc123/fotograma?f=a")
    assert codigo == 500 and cuerpo["ok"] is False


def test_el_fotograma_sensible_sale_sin_url(enlace):
    sub = enlace.puente.broker.suscribir()
    interno(enlace, "fotograma", _foto(sensible=True))
    _, evento = sub.siguiente(timeout=2)
    enlace.puente.broker.cancelar(sub)
    assert evento["sensible"] is True and evento["url"] is None


def test_el_fotograma_no_toca_el_disco(enlace, tmp_path):
    interno(enlace, "fotograma", _foto())
    for fichero in tmp_path.rglob("*"):
        if fichero.is_file():
            assert JPEG[:200] not in fichero.read_bytes()


# --- lo que pide la app ------------------------------------------------------------------


def test_get_tareas_y_get_una_tarea_con_sus_pasos(enlace):
    interno(enlace, "tarea", _tarea())
    interno(enlace, "paso", {"tarea_id": "nav-abc123", "n": 1, "frase": "Miro el Racó"})
    codigo, datos, _ = pedir(enlace, "GET", "/api/tareas?vivas=1")
    assert codigo == 200 and [t["id"] for t in datos["tareas"]] == ["nav-abc123"]
    codigo, datos, _ = pedir(enlace, "GET", "/api/tareas/nav-abc123")
    assert codigo == 200 and datos["tarea"]["estado"] == "trabajando"
    assert [p["n"] for p in datos["pasos"]] == [1]
    assert pedir(enlace, "GET", "/api/tareas/nav-otra")[0] == 404
    assert pedir(enlace, "GET", "/api/tareas", cabeceras=TAILNET)[0] == 403


def test_vivas_deja_fuera_las_cerradas(enlace):
    interno(enlace, "tarea", _tarea("hecha", "nav-vieja"))
    interno(enlace, "tarea", _tarea())
    _, datos, _ = pedir(enlace, "GET", "/api/tareas?vivas=1")
    assert [t["id"] for t in datos["tareas"]] == ["nav-abc123"]
    _, datos, _ = pedir(enlace, "GET", "/api/tareas")
    assert len(datos["tareas"]) == 2


def test_parar_avisa_al_gateway_y_anula_lo_que_esperaba_su_deshacer(enlace):
    interno(enlace, "tarea", _tarea())
    hechas = []
    enlace.puente.cola_deshacer.programar("apr-1", "aprobar", irreversible=True,
                                          ejecutar=lambda: hechas.append(1))
    codigo, datos, _ = pedir(enlace, "POST", "/api/tareas/nav-abc123/parar", {})
    assert codigo == 202 and datos["estado"] == "parando"
    assert datos["aprobaciones_anuladas"] == ["apr-1"]
    assert enlace.paradas == ["nav-abc123"]
    assert enlace.puente.cola_deshacer.estado("apr-1")["estado"] == "cancelada"


def test_parar_el_turno_en_curso_sin_tarea(enlace):
    codigo, _, _ = pedir(enlace, "POST", "/api/tareas/actual/parar", {})
    assert codigo == 202 and enlace.paradas == ["actual"]


def test_parar_una_tarea_cerrada_o_desconocida(enlace):
    interno(enlace, "tarea", _tarea("hecha"))
    assert pedir(enlace, "POST", "/api/tareas/nav-abc123/parar", {})[0] == 409
    assert pedir(enlace, "POST", "/api/tareas/nav-otra/parar", {})[0] == 404
    assert enlace.paradas == []


def test_parar_sin_gateway_es_503(enlace):
    enlace.gateway["responde"] = False
    assert pedir(enlace, "POST", "/api/tareas/actual/parar", {})[0] == 503


def test_parar_pide_las_dos_llaves(enlace):
    assert pedir(enlace, "POST", "/api/tareas/actual/parar", {}, cabeceras=TAILNET)[0] == 403
    assert enlace.paradas == []


def test_despertar_parada_va_por_la_ruta_del_chat(enlace, tmp_path, monkeypatch):
    m = _modulo()
    llamadas = []
    monkeypatch.setattr(m, "_webhook", lambda ruta, cuerpo, rid, perfil, url:
                        llamadas.append((ruta, json.loads(cuerpo), rid)) or True)
    assert m.despertar_parada("nav-abc123", perfil=tmp_path, url="http://x") is True
    ruta, cuerpo, rid = llamadas[0]
    assert ruta == "chat-app" and cuerpo == {"parar": "nav-abc123"} and rid.startswith("parar-")


def test_al_pedir_acceso_se_retira_la_foto_y_se_recuperan_los_pasos(enlace):
    interno(enlace, "tarea", {**_tarea(), "fase_web": "consulta"})
    interno(enlace, "paso", {"tarea_id": "nav-abc123", "n": 1, "frase": "Consulto"})
    interno(enlace, "fotograma", _foto())
    url = next(d["url"] for tipo, d in _sse(enlace) if tipo == "fotograma")
    interno(enlace, "tarea", {**_tarea("esperandote"), "fase_web": "verificacion", "cajita_id": "c1"})
    interno(enlace, "fotograma", _foto())
    assert pedir(enlace, "GET", url, crudo=True)[0] == 404
    eventos = _sse(enlace)
    assert not any(tipo == "fotograma" for tipo, d in eventos)
    assert any(tipo == "paso" and d["n"] == 1 for tipo, d in eventos)
    interno(enlace, "tarea", {**_tarea("hecha"), "fase_web": "cerrada"})
    assert all("cajita_id" not in d for tipo, d in _sse(enlace) if tipo == "tarea")


def test_control_del_iphone_sin_fotos_ni_permiso_en_sse(enlace, tmp_path):
    from lasecre.control_web import ControlWeb, huella, reserva
    from lasecre.dispositivos import Dispositivos
    from lasecre.tareas_navegador import Fotogramas

    class Pagina:
        tab = "tab"

        def imagen(self, origen):
            return dict(jpeg="imagen-privada", vista="interna", ancho=100, alto=90)

    ds = Dispositivos(tmp_path)
    token, _ = ds.canjear(ds.ofrecer().codigo_largo, "Prueba", "ios")
    auth = {**TAILNET, "Authorization": f"Bearer {token}"}
    enlace.puente.control_web = ControlWeb(tmp_path, enlace.puente.broker, Fotogramas(), fabrica=lambda _: Pagina())
    tarea = dict(_tarea(), origen="example.org", pestana=huella("tab"), capacidades={"tomar_control": True})
    interno(enlace, "tarea", tarea)
    ruta = "/api/tareas/nav-abc123/control"
    tomar = {"accion": "tomar", "identificado": True}
    assert pedir(enlace, "POST", ruta, tomar)[0] == 403
    codigo, datos, cab = pedir(enlace, "POST", ruta, tomar, auth)
    assert codigo == 200 and datos["jpeg"] == "imagen-privada"
    assert "no-store" in cab["Cache-Control"]
    interno(enlace, "tarea", tarea)
    interno(enlace, "fotograma", _foto())
    _, cuerpo, _ = pedir(enlace, "GET", "/api/chat/eventos?once=1", cabeceras=auth)
    assert "imagen-privada" not in cuerpo and datos["permiso"] not in cuerpo and "event: fotograma" not in cuerpo
    assert enlace.puente.broker.tareas()[0]["control"] == "tu"
    assert pedir(enlace, "POST", ruta.replace("control", "parar"), {}, auth)[0] == 202
    assert not reserva(tmp_path)
