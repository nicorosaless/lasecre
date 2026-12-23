"""Contratos de la app (docs/lasecre/contratos-app.md) contra el enlace de verdad:
§1 Bandeja v3 (campos nuevos, «leído», preguntar por SSE), §3 cambios con
«Deshacer» y §4 «Silenciar todo hasta…»."""

from __future__ import annotations

import http.client
import io
import json
import threading
import time
from datetime import datetime, timedelta, timezone

import pytest

from lasecre import bandeja_preguntar, cambios, eventos, modelo_directo, silencio
from tests.test_enlace_chat import SIN_AUTH, caja, pedir  # noqa: F401 — fixture

GMAIL = {"gmail_hilo": "1a262a9287012db3", "de": "Marta Vidal <marta@example.com>"}


@pytest.fixture(autouse=True)
def _reglas(tmp_path, monkeypatch):
    monkeypatch.setenv("SECRETARIA_AVISOS_REGLAS", str(tmp_path / "reglas.toml"))


def _aviso(raiz, clave, titulo, *, grupo="correo", origen="correo-importante", urgencia="normal",
           contexto=None, cuando=None):
    fila, _ = eventos.Libro(raiz).registrar(eventos.Evento(
        clave=clave, origen=origen, grupo=grupo, titulo=titulo, urgencia=urgencia,
        contexto=contexto or {}), cuando or datetime.now(timezone.utc))
    return fila


def _avisos(caja):
    codigo, datos, _ = pedir(caja, "GET", "/api/avisos")
    assert codigo == 200
    return {a["id"]: a for a in datos["avisos"]}


# --- §1.1 campos nuevos ---------------------------------------------------------------------

def test_un_correo_que_pide_respuesta(caja):
    fila = _aviso(caja.raiz, "gmail:m", "¿Puedes revisar el informe?", contexto=GMAIL)
    a = _avisos(caja)[fila.short_id]
    assert a["pide_respuesta"] is True and a["importante"] is True and a["leido"] is False
    assert a["vigilando"] is False and a["tema"] is None
    assert a["motivo"] == "Pide respuesta · Marta Vidal"
    assert a["origen"] == "correo" and a["productor"] == "correo-importante"
    assert a["vence"] is None and a["vence_fuente"] is None and a["plazo_confirmado"] is False


def test_un_plazo_lleva_fuente_y_si_no_la_tiene_no_hay_vence(caja):
    vence = (datetime.now(timezone.utc) + timedelta(days=3)).replace(microsecond=0).isoformat()
    con = _aviso(caja.raiz, "mod:p3", "Práctica 3 de Redes", grupo="agenda", origen="modulo-x",
                 contexto={"plazo": {"vence": vence, "fuente": "Campus", "plazo_confirmado": True},
                           "origen_app": "campus", "fuente_nombre": "Campus"})
    sin = _aviso(caja.raiz, "mod:otra", "Cita con la tutora", grupo="agenda", origen="modulo-x",
                 contexto={"vence": vence})
    avisos = _avisos(caja)
    a = avisos[con.short_id]
    assert (a["vence"], a["vence_fuente"], a["plazo_confirmado"]) == (vence, "Campus", True)
    assert a["motivo"].startswith("Vence el ") and a["motivo"].endswith(" · Campus")
    assert a["origen"] == "campus"   # lo pone el módulo: el conjunto es abierto
    assert avisos[sin.short_id]["vence"] is None


@pytest.mark.parametrize("titulo, de", [
    ("Confirma la reserva. ¿Vas a venir?", "Reservas <no-reply@example.com>"),       # no lo lee nadie
    ("¿Quieres ampliar el plan?", "Nube <notifications@nube.example>"),
    ("Sube el interés de tu saldo", "Banco <email@news.banco.example>"),
    ("Te pasa las ideas que comentasteis", "Marta Vidal <marta@example.com>"),       # no pide nada
])
def test_un_correo_que_no_espera_respuesta_no_va_a_te_toca(caja, titulo, de):
    fila = _aviso(caja.raiz, "gmail:n", titulo, contexto={**GMAIL, "de": de, "gmail_mensaje": "1"})
    a = _avisos(caja)[fila.short_id]
    assert a["pide_respuesta"] is False and a["importante"] is False
    assert ("responder" in a["acciones"]) is ("marta@" in de)


def test_un_correo_clasificado_en_ci_sigue_siendo_un_correo(caja):
    fila = _aviso(caja.raiz, "gmail:ci", "Migración programada", grupo="ci", contexto={**GMAIL, "gmail_mensaje": "1"})
    assert _avisos(caja)[fila.short_id]["origen"] == "correo"


def test_un_seguimiento_espera_a_otro_y_no_inventa_un_plazo(caja):
    fila, _ = eventos.Libro(caja.raiz).registrar(eventos.Evento(
        clave="lazo:1", origen="lazos", grupo="agenda",
        titulo="¿Lo cerramos o insistimos? Sin respuesta: Re: Fwd: Baja de la suscripción",
        resumen="Dos semanas sin respuesta. Si no dices nada, lo cierro solo en 7 días.",
        contexto={"gmail_hilo": {"cuenta": "google", "hilo": "1a"}}), datetime.now(timezone.utc))
    a = _avisos(caja)[fila.short_id]
    assert a["asunto"] == "Baja de la suscripción" and a["titulo"].startswith("¿Lo cerramos")
    assert a["vence"] is None and a["pide_respuesta"] is False and a["importante"] is False


@pytest.mark.parametrize("titulo, asunto", [
    ("Sin respuesta en «Re: ¿Hay sitio el lunes?»", "¿Hay sitio el lunes?"),
    ("Una semana más sin movimiento: Sin respuesta en «Beca»", "Beca"),
    ("PR web#1 «Arregla el pie»", ""),       # vale tal cual
])
def test_el_asunto_de_un_seguimiento_va_sin_lo_que_se_repite(caja, titulo, asunto):
    fila = _aviso(caja.raiz, "lazo:2", titulo, origen="lazos", grupo="agenda")
    assert _avisos(caja)[fila.short_id]["asunto"] == asunto


def test_lo_vencido_no_es_importante_y_la_fuente_se_lee(caja):
    ayer = (datetime.now(timezone.utc) - timedelta(days=1)).replace(microsecond=0).isoformat()
    fila = _aviso(caja.raiz, "mod:v", "Lab 3 vence en 6 h", grupo="agenda", origen="modulo-x", urgencia="alta",
                  contexto={"plazo": {"vence": ayer, "fuente": "https://campus.example/v2/entregas",
                                      "plazo_confirmado": True}, "fuente_nombre": "Campus"})
    a = _avisos(caja)[fila.short_id]
    assert a["importante"] is False and a["vence_fuente"] == "Campus"


def test_vigilando_tema_e_importante_los_decide_la_secre(caja):
    vig = _aviso(caja.raiz, "vig:1", "Te aviso cuando conteste Rosa", grupo="correo",
                 origen="vigilancia", urgencia="baja", contexto={"vigilando": True})
    ci = _aviso(caja.raiz, "ci:x", "CI rojo en demo", grupo="ci", origen="ci", urgencia="alta")
    eventos.Libro(caja.raiz).anotar(ci.short_id, tema="Trabajo", importante=False)
    avisos = _avisos(caja)
    assert avisos[vig.short_id]["vigilando"] is True and avisos[vig.short_id]["importante"] is True
    assert avisos[vig.short_id]["motivo"] == "Vigilando"
    assert avisos[ci.short_id]["tema"] == "Trabajo" and avisos[ci.short_id]["importante"] is False
    assert avisos[ci.short_id]["origen"] == "sistema"


def test_una_regla_hablada_decide_si_va_en_para_ti(caja):
    from lasecre import reglas_avisos

    ci = _aviso(caja.raiz, "ci:kora", "kora: deploy en rojo", grupo="ci", origen="ci", urgencia="normal")
    ruido = _aviso(caja.raiz, "ci:bot", "dependabot sube una versión", grupo="ci", origen="ci",
                   urgencia="alta")
    assert _avisos(caja)[ci.short_id]["importante"] is False
    reglas_avisos.anadir(reglas_avisos.Regla(accion="subir", repo="kora", palabras=("kora",),
                                             nota="me lo pidió hablando"))
    reglas_avisos.anadir(reglas_avisos.Regla(accion="silenciar", palabras=("dependabot",),
                                             nota="me lo pidió hablando"))
    avisos = _avisos(caja)
    assert avisos[ci.short_id]["importante"] is True
    assert avisos[ruido.short_id]["importante"] is False


# --- §1.2 leído -------------------------------------------------------------------------------

def test_marcar_como_leido_y_que_un_repetido_vuelva_a_sin_leer(caja):
    antes = datetime.now(timezone.utc) - timedelta(minutes=10)
    fila = _aviso(caja.raiz, "gmail:l", "Turnos de enero", contexto=GMAIL, cuando=antes)
    ruta = f"/api/avisos/{fila.short_id}/accion"
    codigo, datos, _ = pedir(caja, "POST", ruta, {"accion": "leido", "uid": "leer-0001"})
    assert codigo == 200 and datos["ok"] is True and datos["estado"] == "leido"
    assert datos["repetida"] is False
    assert pedir(caja, "POST", ruta, {"accion": "leido", "uid": "leer-0001"})[1]["repetida"] is True
    assert _avisos(caja)[fila.short_id]["leido"] is True
    # Leer no cambia el estado ni manda nada a la app.
    assert eventos.Libro(caja.raiz).buscar(fila.short_id).estado == "abierto"
    assert cambios.Cambios(caja.raiz).ultimo_n() == 0
    _aviso(caja.raiz, "gmail:l", "Turnos de enero", contexto=GMAIL,
           cuando=datetime.now(timezone.utc) + timedelta(seconds=1))
    assert _avisos(caja)[fila.short_id]["leido"] is False
    assert pedir(caja, "POST", "/api/avisos/zzzzzzzz/accion", {"accion": "leido"})[0] == 404


# --- §1.3 preguntar ---------------------------------------------------------------------------

class ModeloFalso:
    """`stream(mensajes)` con trozos fijos; apunta lo que recibe y si se cerró."""

    def __init__(self, trozos, pausa=0.0, falla=False):
        self.trozos, self.pausa, self.falla = trozos, pausa, falla
        self.mensajes, self.cerrado, self.dados = None, threading.Event(), 0

    def stream(self, mensajes):
        self.mensajes = mensajes
        try:
            if self.falla:
                raise modelo_directo.ModeloCaido("No he podido hablar con el modelo.")
            for trozo in self.trozos:
                if self.pausa:
                    time.sleep(self.pausa)
                self.dados += 1
                yield trozo
        finally:
            self.cerrado.set()


def _sse(texto: str) -> list[tuple[str, dict]]:
    salida, tipo = [], None
    for linea in texto.splitlines():
        if linea.startswith("event: "):
            tipo = linea[7:]
        elif linea.startswith("data: ") and tipo:
            salida.append((tipo, json.loads(linea[6:])))
            tipo = None
    return salida


def _preguntar(caja, cuerpo, cabeceras=None):
    conexion = http.client.HTTPConnection("127.0.0.1", caja.puerto, timeout=10)
    cab = {**(cabeceras if cabeceras is not None else caja.auth), "Content-Type": "application/json"}
    conexion.request("POST", "/api/bandeja/preguntar", body=json.dumps(cuerpo).encode(), headers=cab)
    r = conexion.getresponse()
    return r.status, r.getheader("Content-Type"), r.read().decode()


def test_preguntar_responde_por_sse_con_sus_fuentes(caja):
    fila = _aviso(caja.raiz, "gmail:p", "Entrega de la práctica 3", contexto=GMAIL)
    caja.puente.modelo_preguntar = ModeloFalso(
        ["Te falta ", "la **práctica 3**.\n\nFUEN", f"TES: {fila.short_id}, inventado9"])
    codigo, tipo, cuerpo = _preguntar(caja, {"pregunta": "¿Qué me falta?", "uid": "preg-0001"})
    assert codigo == 200 and tipo.startswith("text/event-stream")
    eventos_sse = _sse(cuerpo)
    texto = "".join(d["texto"] for t, d in eventos_sse if t == "delta")
    assert texto.strip() == "Te falta la **práctica 3**."
    assert ("fuentes", {"ids": [fila.short_id]}) in eventos_sse
    assert eventos_sse[-1] == ("fin", {})
    sistema = caja.puente.modelo_preguntar.mensajes[0]["content"]
    assert f"[{fila.short_id}] Entrega de la práctica 3" in sistema and "Nico" not in sistema


def test_preguntar_sin_modelo_o_con_el_modelo_caido_da_error_en_palabras(caja):
    caja.puente.modelo_preguntar = ModeloFalso([], falla=True)
    _, _, cuerpo = _preguntar(caja, {"pregunta": "¿Algo?"})
    assert _sse(cuerpo) == [("error", {"mensaje": "No he podido hablar con el modelo."})]


@pytest.mark.parametrize("cuerpo", [{}, {"pregunta": ""}, {"pregunta": "x" * 1001},
                                    {"pregunta": "hola", "uid": "mal uid"}])
def test_preguntar_mal_pedido_es_400(caja, cuerpo):
    caja.puente.modelo_preguntar = ModeloFalso(["x"])
    assert _preguntar(caja, cuerpo)[0] == 400


@pytest.mark.parametrize("cabeceras", SIN_AUTH)
def test_preguntar_pide_las_dos_llaves(caja, cabeceras):
    caja.puente.modelo_preguntar = ModeloFalso(["x"])
    assert _preguntar(caja, {"pregunta": "hola"}, cabeceras)[0] == 403


def test_si_la_app_corta_se_deja_de_generar(caja):
    import socket

    modelo = ModeloFalso([f"trozo {i} " for i in range(1000)], pausa=0.02)  # 20 s enteros
    caja.puente.modelo_preguntar = modelo
    cuerpo = json.dumps({"pregunta": "larga"}).encode()
    cabeceras = "".join(f"{k}: {v}\r\n" for k, v in caja.auth.items())
    enchufe = socket.create_connection(("127.0.0.1", caja.puerto), timeout=10)
    enchufe.sendall(f"POST /api/bandeja/preguntar HTTP/1.1\r\nHost: x\r\n{cabeceras}"
                    f"Content-Type: application/json\r\nContent-Length: {len(cuerpo)}\r\n\r\n"
                    .encode() + cuerpo)
    leido = b""
    while b"event: delta" not in leido:
        leido += enchufe.recv(4096)
    enchufe.close()
    assert modelo.cerrado.wait(3), "el modelo siguió generando tras el corte"
    assert modelo.dados < 200


# --- §3 cambios con «Deshacer» ----------------------------------------------------------------

def _leer_hasta(r, evento: str, segundos: float = 4.0) -> dict:
    fin, visto = time.monotonic() + segundos, []
    while time.monotonic() < fin:
        linea = r.fp.readline().decode().strip()
        visto.append(linea)
        if linea == f"event: {evento}":
            return json.loads(r.fp.readline().decode().removeprefix("data: "))
    pytest.fail(f"no llegó el evento {evento}: {visto[-5:]}")


def test_un_cambio_de_la_secre_llega_por_sse_y_se_deshace(caja):
    caja.puente.sondeo_s = 0.05
    viejo = cambios.Cambios(caja.raiz).registrar("avisos", "De antes de conectar.")
    conexion = http.client.HTTPConnection("127.0.0.1", caja.puerto, timeout=5)
    conexion.request("GET", "/api/chat/eventos?desde=0", headers=caja.auth)
    r = conexion.getresponse()
    r.fp.readline()
    time.sleep(0.15)
    hasta = datetime.now(timezone.utc) + timedelta(hours=8)
    silencio.poner(caja.raiz, hasta)
    c = cambios.Cambios(caja.raiz).registrar("silencio", silencio.texto(hasta),
                                             {"op": "silencio", "hasta": None})
    datos = _leer_hasta(r, "cambio")
    conexion.close()
    assert datos["id"] == c.id != viejo.id
    assert datos["que"] == "silencio" and datos["deshacer"] is True
    assert datos["texto"].startswith("He silenciado los avisos hasta")
    assert datetime.fromisoformat(datos["caduca"]) > datetime.now(timezone.utc)
    ruta = f"/api/cambios/{c.id}/deshacer"
    codigo, respuesta, _ = pedir(caja, "POST", ruta, {"uid": "desh-0001"})
    assert codigo == 200 and respuesta["texto"] == "Lo he dejado como estaba."
    assert silencio.leer(caja.raiz) is None
    assert pedir(caja, "POST", ruta, {"uid": "desh-0001"})[0] == 200
    codigo, respuesta, _ = pedir(caja, "POST", ruta, {"uid": "desh-0002"})
    assert codigo == 409 and respuesta["ok"] is False


def test_deshacer_caducado_desconocido_o_mal_pedido(caja):
    viejo = cambios.Cambios(caja.raiz).registrar(
        "silencio", "Viejo.", {"op": "silencio", "hasta": None},
        ahora=datetime.now(timezone.utc) - timedelta(minutes=1))
    codigo, datos, _ = pedir(caja, "POST", f"/api/cambios/{viejo.id}/deshacer", {"uid": "desh-0003"})
    assert codigo == 409 and datos["error"] == "Ya no se puede deshacer."
    assert pedir(caja, "POST", "/api/cambios/c_00000000/deshacer", {"uid": "desh-0004"})[0] == 404
    assert pedir(caja, "POST", f"/api/cambios/{viejo.id}/deshacer", {"uid": "x"})[0] == 400
    assert pedir(caja, "GET", f"/api/cambios/{viejo.id}/deshacer")[0] == 405


# --- §4 silencio --------------------------------------------------------------------------------

def test_silencio_get_y_put(caja):
    assert pedir(caja, "GET", "/api/silencio")[1] == {"ok": True, "hasta": None}
    hasta = (datetime.now(timezone.utc) + timedelta(hours=10)).replace(microsecond=0)
    codigo, datos, _ = pedir(caja, "PUT", "/api/silencio", {"hasta": hasta.isoformat()})
    assert codigo == 200 and datetime.fromisoformat(datos["hasta"]) == hasta
    assert pedir(caja, "GET", "/api/silencio")[1]["hasta"] == datos["hasta"]
    # Lo pone la app: no es un cambio de la secre.
    assert cambios.Cambios(caja.raiz).ultimo_n() == 0
    assert pedir(caja, "PUT", "/api/silencio", {"hasta": None})[1] == {"ok": True, "hasta": None}


@pytest.mark.parametrize("cuerpo", [{}, {"hasta": "mañana"}, {"hasta": "2020-01-01T00:00:00+01:00"},
                                    {"hasta": "2026-12-16T08:00:00"}])
def test_silencio_mal_pedido_es_400(caja, cuerpo):
    assert pedir(caja, "PUT", "/api/silencio", cuerpo)[0] == 400


@pytest.mark.parametrize("metodo, ruta, cuerpo", [
    ("GET", "/api/silencio", None), ("PUT", "/api/silencio", {"hasta": None}),
    ("POST", "/api/cambios/c_00000000/deshacer", {})])
@pytest.mark.parametrize("cabeceras", SIN_AUTH)
def test_silencio_y_deshacer_piden_las_dos_llaves(caja, metodo, ruta, cuerpo, cabeceras):
    assert pedir(caja, metodo, ruta, cuerpo, cabeceras)[0] == 403


# --- el modelo con respaldo (sin red) ------------------------------------------------------------

class Respuesta(io.BytesIO):
    pass


def _stream(*textos):
    lineas = [f"data: {json.dumps({'choices': [{'delta': {'content': t}}]})}\n" for t in textos]
    return Respuesta(("".join(lineas) + "data: [DONE]\n").encode())


def test_el_respaldo_entra_solo_si_el_principal_falla_antes_del_primer_token():
    pedidas = []

    def abrir(peticion, tiempo):
        pedidas.append((peticion.full_url, peticion.get_header("Authorization")))
        if "principal" in peticion.full_url:
            raise OSError("caído")
        return _stream("Hola", " mundo")

    modelo = modelo_directo.Modelo([modelo_directo.Destino("http://principal/v1", "k1"),
                                    modelo_directo.Destino("http://respaldo/v1", "k2", nombre="respaldo")],
                                   abrir=abrir)
    assert "".join(modelo.stream([{"role": "user", "content": "hola"}])) == "Hola mundo"
    assert modelo.usado == "respaldo"
    assert pedidas == [("http://principal/v1/chat/completions", "Bearer k1"),
                       ("http://respaldo/v1/chat/completions", "Bearer k2")]


def test_si_todos_fallan_el_error_no_lleva_la_clave():
    def abrir(peticion, tiempo):
        raise OSError("401 para la clave sk-secreta")

    modelo = modelo_directo.Modelo([modelo_directo.Destino("http://a/v1", "sk-secreta")], abrir=abrir)
    with pytest.raises(modelo_directo.ModeloCaido) as error:
        list(modelo.stream([]))
    assert "sk-secreta" not in str(error.value)


def test_el_modelo_sale_del_entorno_y_del_env_del_perfil(tmp_path):
    assert modelo_directo.desde_entorno({}) is None
    (tmp_path / ".env").write_text("API_SERVER_KEY=clave-del-perfil\nAPI_SERVER_PORT=9911\n")
    modelo = modelo_directo.desde_entorno({"SECRE_PERFIL": str(tmp_path)})
    [destino] = modelo.destinos
    assert destino.url == "http://127.0.0.1:9911/v1" and destino.clave == "clave-del-perfil"
    assert "clave-del-perfil" not in repr(destino)
    con_respaldo = modelo_directo.desde_entorno({"SECRE_PERFIL": str(tmp_path),
                                                 "SECRE_MODELO_RESPALDO_URL": "http://r/v1"})
    assert [d.nombre for d in con_respaldo.destinos] == ["principal", "respaldo"]


def test_el_contexto_de_preguntar_lleva_ids_y_fuentes(tmp_path):
    vence = (datetime.now(timezone.utc) + timedelta(days=2)).replace(microsecond=0).isoformat()
    fila = _aviso(tmp_path, "mod:x", "Lab 12", grupo="agenda", origen="modulo-x",
                  contexto={"plazo": {"vence": vence, "fuente": "Campus", "plazo_confirmado": False}})
    texto, ids = bandeja_preguntar.contexto(tmp_path)
    assert fila.short_id in ids
    assert f"vence {vence} (fuente: Campus; sin confirmar)" in texto
