"""Ola 1 de la app Secre en `secre-enlace-t3`: chat (mensajes, historial, SSE),
secretos inline, aprobaciones de un toque con «Deshacer», plazos y conexiones.

El `Puente` de verdad en 127.0.0.1:0 con peticiones HTTP reales. Todo lo nuevo
pide las dos llaves: la red (`cajita.permitido`) y el Bearer del emparejamiento.
"""
from __future__ import annotations

import http.client
import importlib.machinery
import importlib.util
import json
import stat
import threading
from datetime import datetime, timedelta, timezone
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from lasecre import apns, cajita, chat_app, lazos
from lasecre_upc import vigilante_raco

RAIZ = Path(__file__).resolve().parent.parent
DUENO = "marta@example.com"
MAC = "100.64.0.10"
TAILNET = {"X-Forwarded-For": MAC, "Tailscale-User-Login": DUENO}
SECRETO = "sk-live-Zq9xW2vT7pL4mN8r"  # gitleaks:allow (falso)
UID = "0f8e4b2a-1111-4222-8333-944455556666"


def _modulo():
    ruta = RAIZ / "scripts" / "secre-enlace-t3"
    cargador = importlib.machinery.SourceFileLoader("secre_enlace_t3_chat", str(ruta))
    spec = importlib.util.spec_from_loader("secre_enlace_t3_chat", cargador)
    modulo = importlib.util.module_from_spec(spec)
    cargador.exec_module(modulo)
    return modulo


class AprobadorFalso:
    """`consultar(id) -> {"irreversible", "resuelta"} | None`, `resolver(id, decision)`."""

    def __init__(self, fichas: dict[str, bool]):
        self.fichas = fichas
        self.resueltas: list[tuple[str, str]] = []

    def consultar(self, id_):
        if id_ not in self.fichas:
            return None
        return {"irreversible": self.fichas[id_],
                "resuelta": any(r[0] == id_ for r in self.resueltas)}

    def resolver(self, id_, decision):
        self.resueltas.append((id_, decision))
        return "Aprobado" if decision == "aprobar" else "Rechazado"


@pytest.fixture
def caja(tmp_path, monkeypatch):
    from lasecre import rutas

    monkeypatch.setenv("SECRETARIA_AVISOS_CLAVE", str(tmp_path / "avisos-clave"))
    monkeypatch.setenv("SECRE_CONEXIONES", str(tmp_path / "conexiones.json"))
    token = apns.emparejamiento().token

    class RutasFalsas:
        raiz_estado = tmp_path
        db_estado = tmp_path / "estado.sqlite3"

    monkeypatch.setattr(rutas, "Rutas", RutasFalsas)
    m = _modulo()
    despertados: list[dict] = []
    gateway = {"responde": True}

    def despertar(registro):
        despertados.append(registro)
        return gateway["responde"]

    monkeypatch.setattr(m, "despertar_chat", despertar)
    cajitas = cajita.Cajitas(cajita.raiz_de(tmp_path))
    aprobador = AprobadorFalso({"apr-irrev": True, "apr-rev": False})

    class Puente(m.Puente):
        acceso_cajita = (DUENO, frozenset({MAC}))
        entorno_cajita = cajita.Entorno(cajitas=cajitas)
        broker = chat_app.BrokerSSE()
        cola_deshacer = chat_app.ColaDeshacer()
        latido_s = 0.05

    Puente.aprobador = aprobador
    servidor = ThreadingHTTPServer(("127.0.0.1", 0), Puente)
    threading.Thread(target=servidor.serve_forever, daemon=True).start()

    class Caja:
        pass

    c = Caja()
    c.raiz, c.token, c.puerto, c.puente = tmp_path, token, servidor.server_address[1], Puente
    c.despertados, c.gateway, c.cajitas, c.aprobador = despertados, gateway, cajitas, aprobador
    c.auth = {**TAILNET, "Authorization": f"Bearer {token}"}
    from lasecre.dispositivos import Dispositivos
    sesiones = Dispositivos(tmp_path)
    iphone, _ = sesiones.canjear(sesiones.ofrecer().codigo_largo, "Naru", "ios")
    c.iphone = {**TAILNET, "Authorization": f"Bearer {iphone}"}
    yield c
    servidor.shutdown()
    servidor.server_close()


def pedir(c, metodo, ruta, cuerpo=None, cabeceras=None):
    conexion = http.client.HTTPConnection("127.0.0.1", c.puerto, timeout=10)
    datos = json.dumps(cuerpo).encode() if cuerpo is not None else None
    cab = dict(cabeceras if cabeceras is not None else c.auth)
    if datos is not None:
        cab.setdefault("Content-Type", "application/json")
    conexion.request(metodo, ruta, body=datos, headers=cab)
    r = conexion.getresponse()
    texto = r.read().decode()
    conexion.close()
    try:
        return r.status, json.loads(texto), dict(r.getheaders())
    except ValueError:
        return r.status, texto, dict(r.getheaders())


SIN_AUTH = [
    TAILNET,                                                          # sin Bearer
    {"X-Forwarded-For": "100.64.0.99", "Tailscale-User-Login": DUENO},  # otra IP
    {"X-Forwarded-For": MAC, "Tailscale-User-Login": "otro@example.com"},
]
RUTAS_NUEVAS = [("POST", "/api/chat/mensajes", {"uid": UID, "texto": "hola"}),
                ("GET", "/api/chat/historial", None),
                ("GET", "/api/chat/eventos?once=1", None),
                ("POST", "/api/aprobaciones/apr-rev", {"decision": "aprobar"}),
                ("POST", "/api/aprobaciones/apr-rev/deshacer", {}),
                ("GET", "/api/plazos", None),
                ("GET", "/api/conexiones", None)]


@pytest.mark.parametrize("metodo,ruta,cuerpo", RUTAS_NUEVAS)
@pytest.mark.parametrize("cabeceras", range(len(SIN_AUTH)))
def test_sin_las_dos_llaves_es_403(caja, metodo, ruta, cuerpo, cabeceras):
    cab = dict(SIN_AUTH[cabeceras])
    if cabeceras:  # por la red equivocada, ni con el Bearer bueno
        cab["Authorization"] = f"Bearer {caja.token}"
    codigo, _, _ = pedir(caja, metodo, ruta, cuerpo, cab)
    assert codigo == 403
    assert caja.aprobador.resueltas == [] and caja.despertados == []


def test_un_bearer_falso_es_403(caja):
    cab = {**TAILNET, "Authorization": "Bearer " + "x" * 43}
    assert pedir(caja, "GET", "/api/chat/historial", None, cab)[0] == 403


# --- mensajes ------------------------------------------------------------------------


def test_mandar_un_mensaje_lo_guarda_y_despierta(caja):
    codigo, datos, _ = pedir(caja, "POST", "/api/chat/mensajes",
                             {"uid": UID, "texto": "¿Qué tengo mañana?"})
    assert codigo == 202
    assert datos["uid"] == UID and datos["estado"] == "entregado" and datos["duplicado"] is False
    assert isinstance(datos["seq"], int) and datos["seq"] > 0
    assert [d["uid"] for d in caja.despertados] == [UID]
    diario = chat_app.DiarioChat(caja.raiz)
    assert diario.desde(0)[0]["texto"] == "¿Qué tengo mañana?"
    assert diario.desde(0)[0]["entregado"] is True


def test_un_reintento_no_duplica_ni_redespierta(caja):
    _, primero, _ = pedir(caja, "POST", "/api/chat/mensajes", {"uid": UID, "texto": "hola"})
    codigo, otro, _ = pedir(caja, "POST", "/api/chat/mensajes", {"uid": UID, "texto": "hola"})
    assert codigo == 202 and otro["duplicado"] is True and otro["seq"] == primero["seq"]
    assert otro["estado"] == "entregado" and len(caja.despertados) == 1


def test_sin_gateway_queda_en_cola_y_el_reintento_vuelve_a_despertar(caja):
    caja.gateway["responde"] = False
    _, datos, _ = pedir(caja, "POST", "/api/chat/mensajes", {"uid": UID, "texto": "hola"})
    assert datos["estado"] == "en_cola"
    caja.gateway["responde"] = True
    _, otra, _ = pedir(caja, "POST", "/api/chat/mensajes", {"uid": UID, "texto": "hola"})
    assert otra["estado"] == "entregado" and otra["duplicado"] is True
    assert len(caja.despertados) == 2


@pytest.mark.parametrize("cuerpo", [
    {"uid": UID, "texto": "   "}, {"uid": UID}, {"texto": "hola"}, {"uid": "x", "texto": "hola"},
    {"uid": UID, "texto": 3}, {"uid": UID, "texto": "hola", "adjuntos": "no"},
    {"uid": UID, "texto": "x" * 9000},
])
def test_un_mensaje_invalido_es_400(caja, cuerpo):
    codigo, datos, _ = pedir(caja, "POST", "/api/chat/mensajes", cuerpo)
    assert codigo == 400 and datos["ok"] is False
    assert chat_app.DiarioChat(caja.raiz).desde(0) == []


def test_el_dictado_vale_como_texto(caja):
    codigo, datos, _ = pedir(caja, "POST", "/api/chat/mensajes",
                             {"uid": UID, "texto": "", "audio_transcrito": "llama a Marta"})
    assert codigo == 202
    assert chat_app.DiarioChat(caja.raiz).desde(0)[0]["texto"] == "llama a Marta"


def test_los_adjuntos_se_guardan(caja):
    """Por `id` de lo subido (`POST /api/chat/adjuntos`); nombre y tipo los pone el servidor."""
    from lasecre import chat_adjuntos

    ficha = chat_adjuntos.Adjuntos(caja.raiz).guardar("foto.jpg", "image/jpeg", b"\xff\xd8")
    pedir(caja, "POST", "/api/chat/mensajes",
          {"uid": UID, "texto": "mira", "adjuntos": [{"id": ficha["id"], "ruta": "/etc"}]})
    assert chat_app.DiarioChat(caja.raiz).desde(0)[0]["adjuntos"] == [ficha]


def test_despertar_chat_firma_por_la_ruta_del_chat(tmp_path):
    m = _modulo()
    llamadas = []

    def webhook(ruta, cuerpo, request_id, perfil, url):
        llamadas.append((ruta, json.loads(cuerpo), request_id))
        return True

    m._webhook = webhook
    assert m.despertar_chat({"uid": UID, "seq": 7}, perfil=tmp_path)
    ruta, cuerpo, request_id = llamadas[0]
    assert ruta == chat_app.RUTA_WEBHOOK and cuerpo == {"uid": UID, "seq": 7}
    assert request_id.startswith("chat-7-")


def test_sin_ruta_de_webhook_despertar_chat_no_rompe(tmp_path):
    assert _modulo().despertar_chat({"uid": UID, "seq": 1}, perfil=tmp_path) is False


# --- historial ------------------------------------------------------------------------


def test_el_historial_pagina_hacia_atras(caja):
    seqs = []
    for i in range(5):
        seqs.append(pedir(caja, "POST", "/api/chat/mensajes",
                          {"uid": f"{UID[:-1]}{i}", "texto": f"m{i}"})[1]["seq"])
    codigo, datos, _ = pedir(caja, "GET", "/api/chat/historial?limite=2")
    assert codigo == 200 and [e["seq"] for e in datos["eventos"]] == seqs[-2:]
    assert datos["ultimo_seq"] == seqs[-1]
    _, antes, _ = pedir(caja, "GET", f"/api/chat/historial?antes={seqs[3]}&limite=10")
    assert [e["seq"] for e in antes["eventos"]] == seqs[:3]


def test_el_historial_con_parametros_raros_es_400(caja):
    assert pedir(caja, "GET", "/api/chat/historial?antes=abc")[0] == 400


# --- eventos (SSE) ----------------------------------------------------------------------


def _sse(texto: str) -> list[dict]:
    eventos = []
    for bloque in texto.split("\n\n"):
        campos = {}
        for linea in bloque.splitlines():
            if linea.startswith(":"):
                campos.setdefault("comentario", linea)
                continue
            nombre, _, valor = linea.partition(": ")
            campos[nombre] = valor
        if "data" in campos:
            campos["data"] = json.loads(campos["data"])
        if campos:
            eventos.append(campos)
    return eventos


def test_el_sse_reanuda_desde_el_cursor(caja):
    seqs = [pedir(caja, "POST", "/api/chat/mensajes",
                  {"uid": f"{UID[:-1]}{i}", "texto": f"m{i}"})[1]["seq"] for i in range(3)]
    codigo, texto, cabeceras = pedir(caja, "GET", f"/api/chat/eventos?desde={seqs[0]}&once=1")
    assert codigo == 200 and cabeceras["Content-Type"].startswith("text/event-stream")
    eventos = [e for e in _sse(texto) if "data" in e]
    assert [int(e["id"]) for e in eventos] == seqs[1:]
    assert all(e["event"] == "entrada" for e in eventos)
    assert eventos[0]["data"]["texto"] == "m1"


def test_el_sse_manda_el_snapshot_del_turno_en_curso(caja):
    caja.puente.broker.publicar("delta", {"turno": "t1", "texto": "Mañana tienes "})
    caja.puente.broker.publicar("delta", {"turno": "t1", "texto": "Física"})
    _, texto, _ = pedir(caja, "GET", "/api/chat/eventos?desde=0&once=1")
    snap = [e for e in _sse(texto) if e.get("event") == "snapshot"]
    assert snap and snap[0]["data"] == {"turno": "t1", "texto": "Mañana tienes Física"}


def test_el_sse_no_manda_el_snapshot_de_un_segmento_ya_cerrado(caja):
    """El final ya está en el diario pero el bus aún no lo ha repartido: el
    snapshot de ese segmento pintaría una burbuja que nunca se cierra."""
    caja.puente.broker.publicar("delta", {"turno": "t1", "n": 1, "segmento": "t1:1",
                                          "texto": "Hola", "completo": "Hola"})
    chat_app.DiarioChat(caja.raiz).registrar_salida(
        "final", {"texto": "Hola.", "turno": "t1", "n": 1}, uid="final-t1-1")
    _, texto, _ = pedir(caja, "GET", "/api/chat/eventos?desde=0&once=1")
    eventos = _sse(texto)
    assert [e["event"] for e in eventos if e.get("event")] == ["final"]


def test_el_sse_manda_el_snapshot_si_el_final_es_de_otro_segmento(caja):
    chat_app.DiarioChat(caja.raiz).registrar_salida(
        "final", {"texto": "Miro.", "turno": "t1", "n": 1}, uid="final-t1-1")
    caja.puente.broker.publicar("delta", {"turno": "t1", "n": 2, "segmento": "t1:2",
                                          "texto": "Ya", "completo": "Ya"})
    _, texto, _ = pedir(caja, "GET", "/api/chat/eventos?desde=0&once=1")
    snap = [e for e in _sse(texto) if e.get("event") == "snapshot"]
    assert snap and snap[0]["data"]["segmento"] == "t1:2" and snap[0]["data"]["texto"] == "Ya"


def test_el_sse_en_vivo_late_y_reparte(caja):
    conexion = http.client.HTTPConnection("127.0.0.1", caja.puerto, timeout=5)
    conexion.request("GET", "/api/chat/eventos?desde=0", headers=caja.auth)
    r = conexion.getresponse()
    assert r.status == 200
    assert r.fp.readline() == b": ping\n"  # latido nada más conectar y cada `latido_s`
    caja.puente.broker.publicar("estado", {"fase": "pensando"})
    pedir(caja, "POST", "/api/chat/mensajes", {"uid": UID, "texto": "hola"})
    vistos = []
    while len([v for v in vistos if v.startswith(b"data:")]) < 2:
        linea = r.fp.readline()
        assert linea, "el stream se cerró antes de tiempo"
        vistos.append(linea)
    datos = [json.loads(v[len(b"data: "):]) for v in vistos if v.startswith(b"data:")]
    assert {"fase": "pensando"} in datos
    assert any(d.get("uid") == UID for d in datos)
    conexion.close()


def test_lo_escrito_por_otro_proceso_llega_al_sse(caja):
    conexion = http.client.HTTPConnection("127.0.0.1", caja.puerto, timeout=5)
    conexion.request("GET", "/api/chat/eventos?desde=0", headers=caja.auth)
    r = conexion.getresponse()
    # Escribe el gateway, en su proceso: solo el diario, sin el broker de aquí.
    chat_app.DiarioChat(caja.raiz).registrar_salida("final", {"texto": "Hecho."})
    while True:
        linea = r.fp.readline()
        assert linea
        if linea.startswith(b"data:"):
            assert json.loads(linea[6:])["payload"]["texto"] == "Hecho."
            break
    conexion.close()


def test_un_desde_invalido_es_400(caja):
    assert pedir(caja, "GET", "/api/chat/eventos?desde=-x&once=1")[0] == 400


# --- secretos inline ----------------------------------------------------------------------


def _cajita_archivo(c):
    return c.cajitas.crear(etiqueta="Clave de API", motivo="", destino="archivo",
                           campos=[{"nombre": "clave"}], ahora=datetime.now(timezone.utc),
                           dir_archivos=c.raiz / "secretos")


def test_el_secreto_inline_va_a_su_destino_sin_dejar_rastro(caja, capfd):
    ficha, token = _cajita_archivo(caja)
    codigo, datos, _ = pedir(caja, "POST", f"/api/secretos/{token}",
                             {"valores": {"clave": SECRETO}})
    assert codigo == 200
    assert datos == {"ok": True, "cajita_id": ficha.id, "estado": "entregada"}
    fichero = caja.raiz / "secretos" / f"{ficha.id}-clave"
    assert fichero.read_text() == SECRETO
    assert stat.S_IMODE(fichero.stat().st_mode) == 0o600
    eventos = chat_app.DiarioChat(caja.raiz).desde(0)
    assert [(e["tipo"], e["payload"]) for e in eventos] == [
        ("secreto_estado", {"cajita_id": ficha.id, "estado": "entregada"})]
    disco = b"".join(f.read_bytes() for f in caja.raiz.glob("chat.sqlite3*"))
    assert SECRETO.encode() not in disco and token.encode() not in disco
    salida = capfd.readouterr()
    assert token not in salida.err + salida.out and SECRETO not in salida.err + salida.out


def test_el_secreto_inline_es_de_un_solo_uso(caja):
    _, token = _cajita_archivo(caja)
    assert pedir(caja, "POST", f"/api/secretos/{token}", {"valores": {"clave": SECRETO}})[0] == 200
    codigo, datos, _ = pedir(caja, "POST", f"/api/secretos/{token}", {"valores": {"clave": "otro"}})
    assert codigo == 410 and SECRETO not in json.dumps(datos)


def test_el_secreto_inline_sin_llaves_es_403_y_no_gasta(caja):
    ficha, token = _cajita_archivo(caja)
    for cab in SIN_AUTH:
        assert pedir(caja, "POST", f"/api/secretos/{token}", {"valores": {"clave": SECRETO}},
                     cab)[0] == 403
    assert caja.cajitas.abrir(token, datetime.now(timezone.utc)).id == ficha.id


def test_el_secreto_inline_caducado_es_410(caja):
    ficha, token = _cajita_archivo(caja)
    caja.cajitas.cerrar_por_id(ficha.id, "caducada", datetime.now(timezone.utc))
    assert pedir(caja, "POST", f"/api/secretos/{token}", {"valores": {"clave": SECRETO}})[0] == 410


def test_el_secreto_inline_sin_valor_es_400_y_no_gasta(caja):
    ficha, token = _cajita_archivo(caja)
    codigo, datos, _ = pedir(caja, "POST", f"/api/secretos/{token}", {"valores": {}})
    assert codigo == 400 and "Clave de API" in datos["error"]
    assert caja.cajitas.abrir(token, datetime.now(timezone.utc)).id == ficha.id


def test_un_token_que_no_existe_es_404(caja):
    assert pedir(caja, "POST", "/api/secretos/" + "A" * 43, {"valores": {"x": "y"}})[0] == 404
    assert pedir(caja, "POST", "/api/secretos/corto", {"valores": {"x": "y"}})[0] == 404


def test_cancelar_el_secreto_inline(caja):
    ficha, token = _cajita_archivo(caja)
    codigo, datos, _ = pedir(caja, "POST", f"/api/secretos/{token}", {"accion": "cancelar"})
    assert codigo == 200 and datos["estado"] == "cancelada"
    assert chat_app.DiarioChat(caja.raiz).desde(0)[0]["payload"] == {
        "cajita_id": ficha.id, "estado": "cancelada"}


def test_el_log_tapa_el_token_de_la_ruta_de_secretos():
    m = _modulo()
    token = "B" * 43
    assert token not in m.tapar_log(f'"POST /api/secretos/{token} HTTP/1.1" 200 -')
    assert token not in m.tapar_log(f'"GET /s/{token} HTTP/1.1" 200 -')


# --- aprobaciones -------------------------------------------------------------------------


def test_aprobar_algo_reversible_va_ya(caja):
    codigo, datos, _ = pedir(caja, "POST", "/api/aprobaciones/apr-rev", {"decision": "aprobar"})
    assert codigo == 200 and datos["estado"] == "ejecutada"
    assert caja.aprobador.resueltas == [("apr-rev", "aprobar")]
    assert pedir(caja, "POST", "/api/aprobaciones/apr-rev", {"decision": "aprobar"})[1][
        "estado"] == "ejecutada"
    assert len(caja.aprobador.resueltas) == 1


def test_aprobar_algo_irreversible_espera_y_se_puede_deshacer(caja):
    codigo, datos, _ = pedir(caja, "POST", "/api/aprobaciones/apr-irrev", {"decision": "aprobar", "confirmacion": "apr-irrev"}, caja.iphone)
    assert codigo == 202 and datos["estado"] == "pendiente_deshacer" and datos["segundos"] == 10
    assert caja.aprobador.resueltas == []
    codigo, datos, _ = pedir(caja, "POST", "/api/aprobaciones/apr-irrev/deshacer", {})
    assert codigo == 200 and datos["estado"] == "cancelada"
    caja.puente.cola_deshacer.flush(datetime.now(timezone.utc) + timedelta(seconds=11))
    assert caja.aprobador.resueltas == []


def test_lo_irreversible_se_ejecuta_al_vencer(caja):
    pedir(caja, "POST", "/api/aprobaciones/apr-irrev", {"decision": "aprobar", "confirmacion": "apr-irrev"}, caja.iphone)
    caja.puente.cola_deshacer.flush(datetime.now(timezone.utc) + timedelta(seconds=10))
    assert caja.aprobador.resueltas == [("apr-irrev", "aprobar")]
    _, datos, _ = pedir(caja, "POST", "/api/aprobaciones/apr-irrev/deshacer", {})
    assert datos["estado"] == "ya_ejecutada"


def test_rechazar_va_ya(caja):
    _, datos, _ = pedir(caja, "POST", "/api/aprobaciones/apr-irrev", {"decision": "rechazar"})
    assert datos["estado"] == "ejecutada"
    assert caja.aprobador.resueltas == [("apr-irrev", "rechazar")]


def test_una_aprobacion_ya_resuelta_en_otro_sitio_es_idempotente(caja):
    caja.aprobador.resueltas.append(("apr-rev", "aprobar"))  # p. ej. por Telegram
    codigo, datos, _ = pedir(caja, "POST", "/api/aprobaciones/apr-rev", {"decision": "aprobar"})
    assert codigo == 200 and datos["estado"] == "ejecutada" and datos["repetida"] is True
    assert len(caja.aprobador.resueltas) == 1


def test_aprobaciones_invalidas(caja):
    assert pedir(caja, "POST", "/api/aprobaciones/no-existe", {"decision": "aprobar"})[0] == 404
    assert pedir(caja, "POST", "/api/aprobaciones/apr-rev", {"decision": "sesion"})[0] == 400
    assert pedir(caja, "POST", "/api/aprobaciones/apr-rev", {})[0] == 400
    assert pedir(caja, "POST", "/api/aprobaciones/no-existe/deshacer", {})[0] == 404
    assert caja.aprobador.resueltas == []


# --- plazos ---------------------------------------------------------------------------------


def _plazos_de_prueba(raiz: Path):
    entregas = {
        "raco:PROP:p1": {"id": "PROP:p1", "fuente": "raco", "asignatura": "PROP",
                         "titulo": "Entrega 1", "plazo_iso": "2099-12-20T23:59:00+01:00",
                         "entregada": False, "url": "https://raco", "modificada_iso": None},
        "atenea:9": {"id": "9", "fuente": "atenea", "asignatura": "IA", "titulo": "Práctica",
                     "plazo_iso": "2026-12-10T12:00:00+01:00", "entregada": False,
                     "url": "https://atenea/9", "modificada_iso": None},
        "atenea:10": {"id": "10", "fuente": "atenea", "asignatura": "IA", "titulo": "Hecha",
                      "plazo_iso": "2026-12-12T12:00:00+01:00", "entregada": True,
                      "url": "https://atenea/10", "modificada_iso": None},
        "raco:XC:d": {"id": "XC:d", "fuente": "raco", "asignatura": "XC", "titulo": "Declarada",
                      "plazo_iso": "2026-12-15T12:00:00+01:00", "entregada": False,
                      "declarada": True, "url": "", "modificada_iso": None},
        "raco:XC:s": {"id": "XC:s", "fuente": "raco", "asignatura": "XC", "titulo": "Sin fecha",
                      "plazo_iso": None, "entregada": False, "url": "", "modificada_iso": None},
    }
    estado = vigilante_raco.estado_vacio()
    estado["entregas"] = entregas
    vigilante_raco.guardar_estado(raiz, estado)
    base = lazos.Lazos(raiz)
    vence = datetime(2026, 12, 11, 9, 0, tzinfo=timezone.utc)
    base.abrir("manual", "m:1", "Respuesta del tribunal", vence_en=vence, vence=vence,
               vence_fuente="correo del 2026-12-01", plazo_confirmado=True)
    base.abrir("manual", "m:2", "Sin confirmar", vence_en=vence, vence=vence,
               vence_fuente="supuesto", plazo_confirmado=False)


def test_plazos_combina_y_ordena(caja):
    _plazos_de_prueba(caja.raiz)
    codigo, datos, _ = pedir(caja, "GET", "/api/plazos")
    assert codigo == 200
    titulos = [p["titulo"] for p in datos["plazos"]]
    assert titulos == ["Práctica", "Respuesta del tribunal", "Hecha", "Declarada", "Entrega 1",
                       "Sin fecha"]
    por = {p["titulo"]: p for p in datos["plazos"]}
    assert por["Práctica"]["estado_entrega"] == "pendiente"
    assert por["Hecha"]["estado_entrega"] == "entregada"
    assert por["Declarada"]["estado_entrega"] == "declarada"
    assert por["Entrega 1"]["estado_entrega"] == "desconocido"
    assert por["Entrega 1"]["fuente"] == vigilante_raco.FUENTE_RACO
    assert por["Práctica"]["fuente"] == vigilante_raco.FUENTE_ATENEA
    assert por["Respuesta del tribunal"]["fuente"] == "correo del 2026-12-01"
    assert all(p["plazo_confirmado"] for p in datos["plazos"] if p["titulo"] != "Sin fecha")
    assert por["Sin fecha"]["plazo_confirmado"] is False and por["Sin fecha"]["fecha"] is None


def test_plazos_lleva_nombres_humanos_y_vencido(caja):
    """Aditivo: `fuente_nombre`, `asignatura_corta`, `asignatura_nombre` y `vencido`."""
    _plazos_de_prueba(caja.raiz)
    estado = vigilante_raco.leer_estado(caja.raiz)
    estado["entregas"]["atenea:11"] = {
        "id": "11", "fuente": "atenea", "asignatura": "PROCESSAMENT DEL LLENGUATGE",
        "titulo": "Vieja", "plazo_iso": "2020-01-10T12:00:00+01:00", "entregada": False,
        "url": "", "modificada_iso": None}
    vigilante_raco.guardar_estado(caja.raiz, estado)
    por = {p["titulo"]: p for p in pedir(caja, "GET", "/api/plazos")[1]["plazos"]}
    assert por["Entrega 1"]["fuente_nombre"] == "El Racó"
    assert por["Práctica"]["fuente_nombre"] == "Atenea"
    assert por["Respuesta del tribunal"]["fuente_nombre"] == "La secre"
    assert por["Entrega 1"]["asignatura_corta"] == "PROP"
    assert por["Entrega 1"]["asignatura_nombre"] == ""
    assert por["Vieja"]["asignatura_corta"] == ""
    assert por["Vieja"]["asignatura_nombre"] == "Processament del llenguatge"
    assert por["Vieja"]["asignatura"] == "PROCESSAMENT DEL LLENGUATGE"  # lo de antes, igual
    assert por["Vieja"]["vencido"] is True
    assert por["Sin fecha"]["vencido"] is False
    assert por["Entrega 1"]["vencido"] is False


def test_plazos_sin_datos_es_una_lista_vacia(caja):
    assert pedir(caja, "GET", "/api/plazos")[1] == {"ok": True, "plazos": []}


CALENDAR_410 = 'ComposioError: 410 updatedMinTooLongAgo'


# --- conexiones -------------------------------------------------------------------------------


def test_conexiones_sin_secretos(caja):
    from lasecre import conexiones

    ruta = caja.raiz / "conexiones.json"
    conexiones.anotar("gmail_google", False, "401 invalid access_token=ya29.SECRETOTOKEN", ruta=ruta)
    conexiones.anotar("telegram", True, ruta=ruta)
    # Una fila escrita a mano con un token en claro tampoco sale.
    datos = json.loads(ruta.read_text())
    datos["conexiones"]["telegram"]["token"] = "bot123:SECRETOTOKEN"
    ruta.write_text(json.dumps(datos))
    codigo, cuerpo, _ = pedir(caja, "GET", "/api/conexiones")
    assert codigo == 200
    assert "SECRETOTOKEN" not in json.dumps(cuerpo)
    por = {c["nombre"]: c for c in cuerpo["conexiones"]}
    assert por["gmail_google"]["clase_error"] == "auth_caducada"
    assert set(por["telegram"]) <= {"nombre", "tipo", "ok", "ultimo_ok", "ultimo_error", "error",
                                    "clase_error", "desde", "fallos_seguidos", "abierto",
                                    "nombre_visible", "servicio", "cuenta", "clase", "mensaje",
                                    "necesita_accion", "detalle", "conectar", "vieja"}
    assert por["telegram"]["ok"] is True and por["gmail_google"]["ok"] is False


def test_conexiones_para_la_app_en_palabras_y_sin_accion(caja):
    """R8: la app recibe nombre, servicio, cuenta, clase y estado en palabras; nunca `accion`,
    que es texto para el modelo («Pedir a la persona…», «arreglo nuestro»)."""
    from lasecre import conexiones

    ruta = caja.raiz / "conexiones.json"
    conexiones.anotar("gmail_upc", False, "401 invalid_grant", ruta=ruta)
    conexiones.anotar("calendar", False, CALENDAR_410, ruta=ruta)
    conexiones.anotar("cliproxy", True, ruta=ruta)
    codigo, cuerpo, _ = pedir(caja, "GET", "/api/conexiones")
    assert codigo == 200
    assert all("accion" not in c for c in cuerpo["conexiones"])
    assert "arreglo nuestro" not in json.dumps(cuerpo) and "Pedir a la persona" not in json.dumps(cuerpo)
    por = {c["nombre"]: c for c in cuerpo["conexiones"]}
    assert por["gmail_upc"].items() >= {"nombre_visible": "Gmail", "servicio": "gmail", "cuenta": "UPC",
                                        "clase": "app", "mensaje": "Hay que volver a iniciar sesión",
                                        "necesita_accion": True}.items()
    assert por["calendar"]["mensaje"].startswith("Tu cuenta está bien; la secre no lee los cambios")
    assert por["calendar"]["conectar"] == "googlecalendar" and por["gmail_upc"]["detalle"]
    assert por["calendar"]["necesita_accion"] is False
    assert por["cliproxy"]["clase"] == "servicio" and por["cliproxy"]["mensaje"] == "Conectada"


# --- lo de antes sigue igual ------------------------------------------------------------------


def test_las_rutas_de_antes_siguen_ahi(caja):
    assert pedir(caja, "GET", "/api/avisos", None, {"X-Forwarded-For": "1.2.3.4"})[0] == 403
    assert pedir(caja, "POST", "/api/compartir", {"uid": UID}, {})[0] == 401
    assert pedir(caja, "POST", "/api/nada", {}, caja.auth)[0] == 404


def test_el_aprobador_real_va_por_el_resolutor_de_telegram(tmp_path):
    from lasecre.almacen import Almacen, EstadoSolicitud, TipoSolicitud
    from lasecre.permisos import Accion

    db = tmp_path / "estado.sqlite3"
    ahora = datetime.now(timezone.utc)
    with Almacen(db) as almacen:
        enviar = almacen.crear_solicitud(TipoSolicitud.APROBACION, "enviar", 42, ahora,
                                         timeout_s=120, detalle="correo", accion=Accion.ENVIAR)
        dosfa = almacen.crear_solicitud(TipoSolicitud.DOSFA, "código", 42, ahora)
    m = _modulo()
    aprobador = m.AprobadorAlmacen(db)
    assert aprobador.consultar("no-existe") is None
    assert aprobador.consultar(dosfa.id) is None  # un 2FA no se aprueba desde aquí
    assert aprobador.consultar(enviar.id) == {"irreversible": True, "resuelta": False}
    assert aprobador.resolver(enviar.id, "aprobar").startswith("Aprobado")
    with Almacen(db) as almacen:
        assert almacen.solicitud(enviar.id).estado is EstadoSolicitud.CONCEDIDA
    assert aprobador.consultar(enviar.id)["resuelta"] is True
    with pytest.raises(m.AprobacionNoVale):
        aprobador.resolver(enviar.id, "rechazar")


def test_conexiones_de_una_instancia_nueva_traen_gmail_y_calendar(caja, monkeypatch):
    """Con `instancia.toml`, Conexiones enseña lo de Composio (sin claves) antes que el inventario."""
    from lasecre import instancia, setup

    instancia.guardar(caja.raiz, instancia.Instancia(dueno_login="dueno@example.com"))
    filas = [{"nombre": "Gmail", "tipo": "composio", "ok": True, "error": "", "accion": None}]
    llamadas = []
    monkeypatch.setattr(setup, "conexiones_apps", lambda ent: (llamadas.append(1), filas)[1])
    m = _modulo()
    m._CACHE_APPS.clear()
    codigo, cuerpo, _ = pedir(caja, "GET", "/api/conexiones")
    assert codigo == 200 and cuerpo["conexiones"][0]["nombre"] == "Gmail"
    assert "accion" not in cuerpo["conexiones"][0]  # la orden de la máquina no viaja a la app
    pedir(caja, "GET", "/api/conexiones")
    assert len(llamadas) == 1  # un minuto de caché: no pregunta a Composio en cada carga


def test_conexiones_en_la_caja_de_dueno_no_preguntan_a_composio(caja, monkeypatch):
    from lasecre import setup

    monkeypatch.setattr(setup, "conexiones_apps", lambda ent: (_ for _ in ()).throw(AssertionError("no")))
    assert pedir(caja, "GET", "/api/conexiones")[0] == 200

def test_aprobar_irreversible_exige_iphone_y_confirmacion_de_esta_solicitud(caja):
    ruta = "/api/aprobaciones/apr-irrev"
    for cab, confirmacion in [(caja.auth, "apr-irrev"), (caja.iphone, None), (caja.iphone, "otra")]:
        assert pedir(caja, "POST", ruta, {"decision": "aprobar", "confirmacion": confirmacion}, cab)[0] == 403
    assert pedir(caja, "GET", ruta)[0] == 403
    assert pedir(caja, "GET", ruta, cabeceras=caja.iphone)[1]["estado"] == "pendiente"
    assert pedir(caja, "POST", ruta, {"decision": "aprobar", "confirmacion": "apr-irrev"}, caja.iphone)[0] == 202
    assert pedir(caja, "GET", ruta, cabeceras=caja.iphone)[1]["estado"] == "pendiente_deshacer"
    assert not caja.aprobador.resueltas
    assert pedir(caja, "POST", ruta + "/deshacer", {}, caja.iphone)[1]["estado"] == "cancelada"
    assert pedir(caja, "GET", ruta, cabeceras=caja.iphone)[1]["estado"] == "pendiente"


def test_reconexion_recupera_cajita_viva_solo_para_el_iphone(caja):
    from lasecre.almacen import Almacen, TipoSolicitud
    import secrets

    clave = secrets.token_bytes(32)
    caja.puente.secreto_interno = clave
    ahora = datetime.now(timezone.utc)
    with Almacen(caja.raiz / "estado.sqlite3") as almacen:
        sol = almacen.crear_solicitud(TipoSolicitud.DOSFA, "Prueba", 42, ahora, timeout_s=90)
    ficha, token = cajita.para_solicitud(caja.cajitas, sol, ahora, clave_naru=clave)
    caja.puente.entorno_cajita = cajita.Entorno(cajitas=caja.cajitas, solicitud_viva=lambda i: i == sol.id)
    diario = chat_app.DiarioChat(caja.raiz)
    diario.registrar_salida("tarjeta", {"clase": "necesito", "solicitud_id": sol.id, "cajita_id": ficha.id})
    ruta = "/api/chat/eventos?desde=1&once=1"
    def recuperada(cab):
        codigo, datos, _ = pedir(caja, "GET", ruta, cabeceras=cab)
        return codigo == 200 and any(e.get("event") == "secreto" and e["data"]["token"] == token for e in _sse(datos))
    assert not recuperada(caja.auth)
    assert recuperada(caja.iphone)
    assert token.encode() not in b"".join(r.read_bytes() for r in caja.raiz.glob("chat.sqlite3*"))
    caja.cajitas.cerrar_por_id(ficha.id, "cancelada", ahora)
    assert not recuperada(caja.iphone)


def test_reconexion_recupera_la_cajita_suelta_de_pedir_secreto(caja):
    """`pedir_secreto` ya no va por Telegram: su cajita, sin espera detrás,
    también vuelve al reabrir La secre mientras siga sin usar."""
    import secrets

    clave = secrets.token_bytes(32)
    caja.puente.secreto_interno = clave
    ahora = datetime.now(timezone.utc)
    ficha, token = caja.cajitas.crear(etiqueta="API", motivo="", destino="archivo",
                                      campos=[{"nombre": "valor", "etiqueta": "API"}], ahora=ahora,
                                      ttl_s=300, dir_archivos=caja.raiz / "secretos",
                                      clave_naru=clave)
    caja.puente.entorno_cajita = cajita.Entorno(cajitas=caja.cajitas, solicitud_viva=lambda i: False)
    diario = chat_app.DiarioChat(caja.raiz)
    diario.registrar_salida("tarjeta", {"clase": "necesito", "cajita_id": ficha.id})
    ruta = "/api/chat/eventos?desde=1&once=1"

    def recuperada():
        codigo, datos, _ = pedir(caja, "GET", ruta, cabeceras=caja.iphone)
        return codigo == 200 and any(e.get("event") == "secreto" and e["data"]["token"] == token
                                     for e in _sse(datos))
    assert recuperada()
    caja.cajitas.cerrar_por_id(ficha.id, "cancelada", ahora)
    assert not recuperada()


def test_revocar_el_iphone_durante_deshacer_impide_la_concesion(caja):
    from lasecre.dispositivos import Dispositivos
    ruta = "/api/aprobaciones/apr-irrev"
    assert pedir(caja, "POST", ruta, {"decision": "aprobar", "confirmacion": "apr-irrev"}, caja.iphone)[0] == 202
    sesiones = Dispositivos(caja.raiz)
    assert sesiones.revocar(sesiones.lista()[0].id)
    assert caja.puente.cola_deshacer.flush(datetime.now(timezone.utc) + timedelta(seconds=12)) == []
    assert not caja.aprobador.resueltas


def test_al_volver_el_gateway_recupera_entradas_en_orden_sin_repetir(caja):
    caja.gateway["responde"] = False
    diario = chat_app.DiarioChat(caja.raiz)
    diario.registrar_entrada("antigua-001", "Anterior", ahora=datetime.now(timezone.utc) - timedelta(days=2))
    for uid in ("nuevo-001", "nuevo-002"):
        assert pedir(caja, "POST", "/api/chat/mensajes", {"uid": uid, "texto": "Prueba"})[1]["estado"] == "en_cola"
    aceptados = []
    for _ in range(2):
        _modulo().repartir_chat(chat_app.DiarioChat(caja.raiz), lambda r: aceptados.append(r["uid"]) or True)
    assert aceptados == ["nuevo-001", "nuevo-002"]
    assert not diario.sin_entregar(datetime.now(timezone.utc))


def test_solo_recibe_peticion_de_codigo_el_iphone_vigente_incluso_en_vivo(caja):
    from lasecre.dispositivos import Dispositivos

    def recibir(cab, revocar=False):
        from contextlib import closing
        with closing(http.client.HTTPConnection("127.0.0.1", caja.puerto, timeout=5)) as conexion:
            conexion.request("GET", "/api/chat/eventos", headers=cab)
            r = conexion.getresponse()
            assert r.status == 200 and r.fp.readline() == b": ping\n"
            if revocar:
                ds = Dispositivos(caja.raiz)
                ds.revocar(ds.lista()[0].id)
            caja.puente.broker.publicar("secreto", {"cajita_id": "id", "token": "prueba"})
            caja.puente.broker.publicar("estado", {"fase": "fin"})
            while linea := r.fp.readline():
                if linea.startswith(b"event: "):
                    return linea.strip()
    assert recibir(caja.auth) == b"event: estado"
    assert recibir(caja.iphone) == b"event: secreto"
    assert recibir(caja.iphone, True) == b"event: estado"


def test_el_gateway_puede_avisar_de_una_nota_del_sistema_ya_guardada():
    """La nota de «Has parado la respuesta» (tipo `sistema`) está en el diario con
    su `seq`, como un `final`: el enlace la acepta para despertar el SSE al momento."""
    from lasecre import chat_app

    modulo = _modulo()
    broker = chat_app.BrokerSSE()
    codigo, respuesta = modulo.evento_interno(
        {"tipo": "sistema", "datos": {"seq": 7, "tipo": "sistema", "texto": "Has parado la respuesta."}},
        broker)
    assert codigo == 200 and respuesta["ok"]
    with pytest.raises(modulo.Invalido):
        modulo.evento_interno({"tipo": "sistema", "datos": {"texto": "sin seq"}}, broker)
