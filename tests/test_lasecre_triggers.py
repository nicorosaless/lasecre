"""Triggers v1 (`lasecre.triggers`): cada tipo con su fuente falsa, la fila
«Vigilando» de la Bandeja, el «Deshacer» y las propuestas (`lasecre.propuestas`)."""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from lasecre import cambios, chat_app, eventos, pagina_aviso, plazos_app, propuestas, triggers
from lasecre.almacen import Almacen
from lasecre.vigilancias import EstadoVigilancia

T0 = datetime(2026, 12, 15, 9, 0, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def _reglas(tmp_path, monkeypatch):
    monkeypatch.setenv("SECRETARIA_AVISOS_REGLAS", str(tmp_path / "reglas.toml"))


class CorreoFalso:
    def __init__(self):
        self.hilos: dict[str, list[dict]] = {}
        self.bandeja: list[dict] = []
        self.caido = False
        self.busquedas: list[tuple[str, str]] = []

    def hilo(self, cuenta, hilo):
        if self.caido:
            raise RuntimeError("Composio caído")
        return self.hilos.get(hilo, [])

    def buscar(self, cuenta, consulta):
        if self.caido:
            raise RuntimeError("Composio caído")
        self.busquedas.append((cuenta, consulta))
        return list(self.bandeja)


def _msg(id_, de, asunto, cuando, etiquetas=("INBOX",), hilo="h1"):
    return {"messageId": id_, "threadId": hilo, "sender": de, "subject": asunto,
            "messageTimestamp": cuando.isoformat(), "labelIds": list(etiquetas)}


class Caja:
    def __init__(self, raiz: Path):
        self.raiz = raiz
        self.almacen = Almacen(raiz / "estado.sqlite3")
        self.libro = eventos.Libro(raiz)
        self.correo = CorreoFalso()
        self.agenda: list[dict] = []
        self.lecturas_calendario = 0
        self.modulos: dict = {}
        self.emitidos: list[eventos.Evento] = []
        self.ahora = T0

        def calendario(desde, hasta):
            self.lecturas_calendario += 1
            return list(self.agenda)

        def emitir(evento):
            self.emitidos.append(evento)
            self.libro.registrar(evento, self.ahora)
            return "enviado"

        self.motor = triggers.Motor(raiz, self.almacen, emitir=emitir, reloj=lambda: self.ahora,
                                    fuentes=triggers.Fuentes(correo=self.correo, calendario=calendario,
                                                             modulos=self.modulos))

    def crear(self, tipo, **parametros):
        return triggers.crear(self.raiz, tipo, parametros, ahora=self.ahora, almacen=self.almacen,
                              fuentes=self.modulos, descripcion=parametros.pop("descripcion", ""))

    def pasar(self, minutos: float = 0, **kw):
        self.ahora += timedelta(minutes=minutos)
        return self.motor.pasada(self.ahora, **kw)

    def vig(self, id_):
        return self.almacen.vigilancia(id_)

    def bandeja(self):
        return {a["id"]: a for a in pagina_aviso.api(
            self.libro.recientes(limite=100, activos=False), bot="", ahora=self.ahora)["avisos"]}


@pytest.fixture
def caja(tmp_path):
    return Caja(tmp_path)


# --- crear, la Bandeja y «Deshacer» ----------------------------------------------------------

def test_crear_pone_la_fila_vigilando_y_cuenta_el_cambio(caja):
    hecho = caja.crear("respuesta", hilo="18c0ffee", quien="Rosa", asunto="Turnos de enero")
    assert hecho["texto"] == "Te aviso cuando conteste Rosa a «Turnos de enero»"
    assert hecho["cambio"]["deshacer"] is True and hecho["cambio"]["que"] == "avisos"
    v = caja.vig(hecho["id"])
    fila = caja.bandeja()[v.aviso]
    assert fila["vigilando"] is True and fila["importante"] is True and fila["motivo"] == "Vigilando"
    # El mismo otra vez no duplica.
    assert caja.crear("respuesta", hilo="18c0ffee", quien="Rosa")["repetido"] is True
    # Deshacer lo cancela y saca la fila de «Vigilando».
    cambios.Cambios(caja.raiz).deshacer(hecho["cambio"]["id"])
    assert caja.vig(hecho["id"]).estado is EstadoVigilancia.CANCELADA
    assert caja.bandeja()[v.aviso]["vigilando"] is False


@pytest.mark.parametrize("tipo, parametros, error", [
    ("nada", {}, "el tipo es"), ("respuesta", {"hilo": "x"}, "hilo"),
    ("remitente", {"direccion": "rosa"}, "dirección"), ("plazo", {}, "plazo"),
    ("evento", {"evento": "e1", "antelacion_min": 0}, "antelación"),
    ("fuente", {"fuente": "otra.cosa"}, "no hay ninguna fuente"), ("tarea", {"tarea": "x"}, "nav-"),
    ("pid", {"pid": "abc"}, "pid")])
def test_lo_que_no_vale_se_dice(caja, tipo, parametros, error):
    with pytest.raises(triggers.TriggerInvalido, match=error):
        caja.crear(tipo, **parametros)


def test_hay_un_tope_de_triggers_vivos(caja, monkeypatch):
    monkeypatch.setattr(triggers, "MAX_POR_TIPO", 2)
    caja.crear("remitente", direccion="a@x.com")
    caja.crear("remitente", direccion="b@x.com")
    with pytest.raises(triggers.TriggerInvalido, match="demasiadas"):
        caja.crear("remitente", direccion="c@x.com")


# --- respuesta ---------------------------------------------------------------------------

def test_respuesta_avisa_cuando_contesta_otro_y_se_cierra(caja):
    hecho = caja.crear("respuesta", hilo="18c0ffee", quien="Rosa", asunto="Turnos")
    caja.correo.hilos["18c0ffee"] = [_msg("m1", "Yo <yo@x.com>", "Turnos", T0, ("SENT",))]
    assert caja.pasar() == []
    # Una respuesta automática no cuenta.
    caja.correo.hilos["18c0ffee"].append(_msg("m2", "Rosa <rosa@x.com>", "Fuera de la oficina",
                                               T0 + timedelta(minutes=3)))
    assert caja.pasar(5) == []
    assert caja.vig(hecho["id"]).proxima == caja.ahora + timedelta(minutes=5)
    caja.correo.hilos["18c0ffee"].append(_msg("m3", "Rosa Puig <rosa@x.com>", "Re: Turnos",
                                               T0 + timedelta(minutes=8)))
    [disparado] = caja.pasar(5)
    assert disparado.titulo == "Ha contestado Rosa"
    [evento] = caja.emitidos
    assert evento.urgencia == "alta" and evento.contexto["gmail_hilo"] == "18c0ffee"
    assert caja.vig(hecho["id"]).estado is EstadoVigilancia.HECHA
    avisos = caja.bandeja()
    assert avisos[disparado.short_id]["pide_respuesta"] is True
    assert avisos[caja.vig(hecho["id"]).aviso]["vigilando"] is False
    assert caja.pasar(10) == []   # cerrado: no vuelve a avisar


def test_si_la_fuente_falla_no_cierra_y_espera_cada_vez_mas(caja):
    hecho = caja.crear("respuesta", hilo="18c0ffee", quien="Rosa")
    caja.correo.caido = True
    caja.pasar()
    primera = caja.vig(hecho["id"])
    assert primera.estado is EstadoVigilancia.VIVA and primera.cursor["fallos"] == 1
    assert primera.proxima == caja.ahora + timedelta(minutes=5)
    caja.pasar(5)
    assert caja.vig(hecho["id"]).proxima == caja.ahora + timedelta(minutes=10)
    caja.correo.caido = False
    caja.pasar(10)
    assert "fallos" not in caja.vig(hecho["id"]).cursor


# --- remitente ----------------------------------------------------------------------------

def test_remitente_una_busqueda_para_todos_y_sin_repetir(caja):
    a = caja.crear("remitente", direccion="rosa@x.com", quien="Rosa")
    caja.crear("remitente", direccion="marta@y.com", quien="Marta")
    caja.pasar()
    assert caja.correo.busquedas == [("google", "from:(marta@y.com OR rosa@x.com) newer_than:2d")]
    caja.correo.bandeja = [_msg("m1", "Rosa <rosa@x.com>", "¿Comemos?", T0 + timedelta(minutes=2)),
                           _msg("m2", "Yo <yo@x.com>", "Re", T0 + timedelta(minutes=3), ("SENT",)),
                           _msg("m0", "Rosa <rosa@x.com>", "De ayer", T0 - timedelta(days=1))]
    [disparado] = caja.pasar(5)
    assert disparado.titulo == "Te ha escrito Rosa"
    assert caja.pasar(5) == []   # el mismo mensaje no avisa dos veces
    assert caja.vig(a["id"]).estado is EstadoVigilancia.VIVA   # sigue: es de los que repiten


# --- plazo ---------------------------------------------------------------------------------

def _plazo(caja, horas: float, confirmado=True):
    vence = (T0 + timedelta(hours=horas)).astimezone(triggers.ZONA)
    return plazos_app.guardar_plazo(caja.raiz, {
        "titulo": "Práctica 3 de Redes", "fecha": vence.strftime("%Y-%m-%dT%H:%M"),
        "fuente": "el enunciado", "plazo_confirmado": confirmado}, ahora=T0)


def test_plazo_avisa_un_dia_y_dos_horas_antes(caja):
    plazo = _plazo(caja, 30)
    hecho = caja.crear("plazo", plazo=plazo["id"], titulo=plazo["titulo"])
    assert caja.pasar() == []
    [a24] = caja.pasar(6 * 60 + 1)
    assert a24.titulo.startswith("«Práctica 3 de Redes» vence mañana a las")
    assert caja.emitidos[-1].urgencia == "alta"
    assert caja.emitidos[-1].contexto["plazo"]["plazo_confirmado"] is True
    assert caja.pasar(60) == []
    [a2] = caja.pasar(21 * 60)
    assert a2.titulo.startswith("«Práctica 3 de Redes» vence hoy a las")
    assert caja.vig(hecho["id"]).estado is EstadoVigilancia.HECHA


def test_plazo_tras_una_caida_un_solo_aviso_y_critico_si_queda_menos_de_una_hora(caja):
    plazo = _plazo(caja, 30, confirmado=False)
    caja.crear("plazo", plazo=plazo["id"])
    caja.pasar()
    [unico] = caja.pasar(29 * 60 + 15)   # «apagada» casi todo el día
    assert caja.emitidos[-1].urgencia == "critica"
    assert "no está confirmada" in caja.emitidos[-1].resumen
    assert unico.tipo == "plazo"


def test_plazo_pedido_solo_por_id_lleva_su_titulo(caja):
    plazo = _plazo(caja, 30)
    assert caja.crear("plazo", plazo=plazo["id"])["texto"] == \
        "Te aviso antes de que venza «Práctica 3 de Redes»"


def test_plazo_que_desaparece_cierra_sin_avisar(caja):
    plazo = _plazo(caja, 30)
    hecho = caja.crear("plazo", plazo=plazo["id"])
    plazos_app.borrar_plazo(caja.raiz, plazo["id"])
    assert caja.pasar() == []
    assert caja.vig(hecho["id"]).resultado == "ese plazo ya no está en Plazos"


# --- evento --------------------------------------------------------------------------------

def test_evento_avisa_media_hora_antes_y_lee_el_calendario_cada_15_min(caja):
    inicio = T0 + timedelta(hours=2)
    caja.agenda = [{"id": "ev1", "titulo": "Dentista", "inicio": inicio.isoformat()}]
    hecho = caja.crear("evento", evento="ev1")
    assert caja.pasar() == [] and caja.lecturas_calendario == 1
    assert caja.pasar(5) == [] and caja.lecturas_calendario == 1
    # Se mueve media hora antes: se ve en la lectura siguiente.
    caja.agenda[0]["inicio"] = (inicio - timedelta(minutes=30)).isoformat()
    [aviso] = caja.pasar(60)
    assert caja.lecturas_calendario == 2
    assert aviso.titulo == "«Dentista» empieza hoy a las 11:30"   # 10:30 UTC
    assert caja.vig(hecho["id"]).estado is EstadoVigilancia.HECHA


def test_evento_borrado_del_calendario_se_cierra(caja):
    caja.agenda = [{"id": "ev2", "titulo": "Cena", "inicio": (T0 + timedelta(hours=5)).isoformat()}]
    hecho = caja.crear("evento", evento="ev2")
    caja.pasar()
    caja.agenda = []
    assert caja.pasar(16) == []
    assert caja.vig(hecho["id"]).resultado == "el evento ya no está en el calendario"


# --- fuente (punto de extensión) -------------------------------------------------------------

@dataclass(frozen=True)
class FuenteFalsa:
    id: str = "novedad"
    nombre: str = "Novedad falsa"
    filtros: tuple[str, ...] = ("tema",)
    intervalo_s: float = 600.0

    def describir(self, parametros):
        return f"Te aviso de lo nuevo de {parametros.get('tema', 'todo')}"

    def comprobar(self, raiz, parametros, cursor, ahora):
        nuevos = json.loads((Path(raiz) / "falsa.json").read_text()) if (Path(raiz) / "falsa.json").exists() else []
        vistos = set(cursor.get("vistos") or [])
        disparos = tuple(triggers.Disparo(f"Nuevo: {n}") for n in nuevos if n not in vistos)
        return triggers.Resultado(disparos, cursor={"vistos": sorted(vistos | set(nuevos))})


def test_una_fuente_de_un_modulo_se_registra_y_se_evalua_a_su_ritmo(caja):
    assert isinstance(FuenteFalsa(), triggers.FuenteTrigger)
    caja.modulos["falso.novedad"] = FuenteFalsa()
    hecho = caja.crear("fuente", fuente="falso.novedad", tema="Redes", otra="no es un filtro")
    assert hecho["texto"] == "Te aviso de lo nuevo de Redes"
    assert caja.vig(hecho["id"]).parametros == {"fuente": "falso.novedad", "tema": "Redes"}
    caja.pasar()
    (caja.raiz / "falsa.json").write_text('["Lab 12"]')
    assert caja.pasar(5) == []        # su intervalo es de 10 min
    [d] = caja.pasar(6)
    assert d.titulo == "Nuevo: Lab 12" and caja.vig(hecho["id"]).estado is EstadoVigilancia.VIVA


def test_la_fuente_de_la_universidad_viene_del_modulo(caja):
    from lasecre_upc import vigilante_raco

    fuentes = triggers.fuentes_de_modulos()
    assert "upc.novedad" in fuentes
    caja.modulos.update(fuentes)
    estado = vigilante_raco.estado_vacio()
    estado["entregas"]["atenea:1"] = {"id": "1", "fuente": "atenea", "asignatura": "XC - Xarxes",
                                      "titulo": "Lab 1", "plazo_iso": "2026-12-20T23:59:00+01:00"}
    vigilante_raco.guardar_estado(caja.raiz, estado)
    hecho = caja.crear("fuente", fuente="upc.novedad", asignatura="xarxes", donde="atenea")
    assert hecho["texto"] == "Te aviso cuando haya algo nuevo de xarxes en Atenea"
    assert caja.pasar() == []     # la primera vez, la línea base
    estado["entregas"]["atenea:2"] = {"id": "2", "fuente": "atenea", "asignatura": "XC - Xarxes",
                                      "titulo": "Lab 2", "plazo_iso": "2026-12-22T23:59:00+01:00"}
    estado["entregas"]["raco:9"] = {"id": "9", "fuente": "raco", "asignatura": "XC - Xarxes",
                                    "titulo": "Otra", "plazo_iso": None}
    estado["entregas"]["atenea:1"]["plazo_iso"] = "2026-12-21T23:59:00+01:00"
    vigilante_raco.guardar_estado(caja.raiz, estado)
    disparos = caja.pasar(6)
    assert sorted(d.titulo for d in disparos) == ["Cambia el plazo de Lab 1 (XC - Xarxes)",
                                                  "Novedad en XC - Xarxes: Lab 2"]
    aviso = caja.bandeja()[disparos[0].short_id]
    assert aviso["origen"] == "atenea" and aviso["vence_fuente"] == "Atenea"


# --- tarea y pid ---------------------------------------------------------------------------

def test_tarea_del_navegador_avisa_al_acabar(caja):
    hecho = caja.crear("tarea", tarea="nav-abc123", descripcion="Buscar vuelos a Lisboa")
    caja.motor.anotar_tarea({"id": "nav-abc123", "estado": "trabajando"})
    assert caja.pasar() == []
    caja.motor.anotar_tarea({"id": "nav-abc123", "estado": "fallida", "motivo": "La web no carga."})
    [d] = caja.pasar(1)
    assert d.titulo == "No he podido terminar «Buscar vuelos a Lisboa»"
    assert caja.bandeja()[d.short_id]["motivo"] == "Lo estaba vigilando"
    assert caja.emitidos[-1].urgencia == "alta"
    assert caja.vig(hecho["id"]).estado is EstadoVigilancia.HECHA


def test_pid_pedido_desde_la_app_va_a_la_bandeja_y_el_de_un_agente_no(caja):
    import subprocess

    from lasecre.vigilante import Vigilante

    proceso = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        hecho = caja.crear("pid", pid=proceso.pid, descripcion="la copia de seguridad")
        avisos_fin = []

        class Interceptor:
            almacen = caja.almacen
            buzon = type("B", (), {"barrer": staticmethod(lambda ahora: None)})()

        caja.almacen.sin_avisar = lambda ahora: []
        caja.almacen.sesion = lambda: None
        vig = Vigilante(Interceptor(), lambda s, ses: None, reloj=lambda: caja.ahora,
                        avisar_fin=lambda v, s: avisos_fin.append(v.id) or True, motor=caja.motor)
        vig.paso()
        assert caja.vig(hecho["id"]).estado is EstadoVigilancia.VIVA
        proceso.kill()
        proceso.wait()
        vig.paso()
        assert caja.vig(hecho["id"]).estado is EstadoVigilancia.HECHA
        assert caja.emitidos[-1].titulo == "Ha terminado «la copia de seguridad»"
        assert avisos_fin == [hecho["id"]]
    finally:
        proceso.kill()


def test_lo_que_vence_sin_cumplirse_sale_de_vigilando(caja):
    hecho = caja.crear("tarea", tarea="nav-zzz", descripcion="algo")
    caja.pasar(25 * 60)
    v = caja.vig(hecho["id"])
    assert v.estado is EstadoVigilancia.FALLIDA and v.resultado == "venció"
    assert caja.bandeja()[v.aviso]["vigilando"] is False


# --- propuestas ------------------------------------------------------------------------------

def _tarjetas(raiz):
    return [e for e in chat_app.DiarioChat(raiz).desde(0) if e["tipo"] == "tarjeta"]


def test_un_correo_que_pregunta_trae_su_propuesta_y_pulsarla_crea_el_trigger(caja):
    args = {"tool_slug": "GMAIL_SEND_EMAIL", "arguments": {
        "recipient_email": "Rosa Puig <rosa@x.com>", "subject": "Turnos de enero",
        "body": "Hola Rosa, ¿me confirmas los turnos de enero?"}}
    propuesta = propuestas.tras_herramienta(caja.raiz, "mcp_composio_multi_execute", args,
                                            json.dumps({"data": {"threadId": "18c0ffee"}}), "ok",
                                            ahora=T0)
    assert propuesta["opcion"] == "Avísame cuando conteste Rosa Puig"
    [tarjeta] = _tarjetas(caja.raiz)
    assert tarjeta["payload"]["clase"] == "siguiente"
    assert tarjeta["payload"]["opciones"] == ["Avísame cuando conteste Rosa Puig", "No hace falta"]
    # La misma cosa no se propone dos veces; un «gracias» no espera respuesta.
    assert propuestas.tras_herramienta(caja.raiz, "x", args, '{"threadId": "18c0ffee"}', "ok") is None
    gracias = {"tool_slug": "GMAIL_SEND_EMAIL", "arguments": {
        "recipient_email": "rosa@x.com", "subject": "Re: turnos", "body": "Gracias"}}
    assert propuestas.tras_herramienta(caja.raiz, "x", gracias, '{"threadId": "otro123"}', "ok") is None
    hecho = propuestas.atender(caja.raiz, "avísame cuando conteste rosa puig", ahora=T0,
                               almacen=caja.almacen)
    assert hecho["respuesta"] == "Hecho: te aviso cuando conteste Rosa Puig a «Turnos de enero»."
    v = caja.almacen.vigilancia(hecho["trigger"]["id"])
    assert v.origen == "propuesta" and v.parametros["hilo"] == "18c0ffee"
    finales = [e for e in chat_app.DiarioChat(caja.raiz).desde(0) if e["tipo"] == "final"]
    assert finales[-1]["payload"]["texto"] == hecho["respuesta"]
    assert propuestas.atender(caja.raiz, "Avísame cuando conteste Rosa Puig", ahora=T0) is None


def test_tres_no_seguidos_apagan_ese_tipo_y_pedirlo_lo_enciende(caja):
    for n in range(3):
        propuestas.proponer(caja.raiz, "plazo", {"plazo": f"manual:m_0000000{n}"}, "Avísame un día antes",
                            clave=f"plazo:{n}", ahora=T0)
        hecho = propuestas.atender(caja.raiz, "No hace falta", ahora=T0)
        assert hecho["rechazo"] is True
    assert "No te lo vuelvo a proponer" in hecho["respuesta"]
    assert propuestas.proponer(caja.raiz, "plazo", {}, "Avísame", clave="plazo:9", ahora=T0) is None
    plazo = _plazo(caja, 40)
    triggers.crear(caja.raiz, "plazo", {"plazo": plazo["id"]}, origen="chat", ahora=T0,
                   almacen=caja.almacen)
    assert propuestas.proponer(caja.raiz, "plazo", {}, "Avísame", clave="plazo:10", ahora=T0) is not None


def test_plazo_evento_y_tarea_larga_traen_su_propuesta(caja):
    plazo = propuestas.tras_herramienta(caja.raiz, "mcp_secretaria_plazos_guardar", {"titulo": "X"},
                                        {"ok": True, "plazo": {"id": "manual:m_1234abcd", "titulo": "X",
                                                               "fecha": "2026-12-20"}}, "ok", ahora=T0)
    assert plazo["opcion"] == "Avísame un día antes" and plazo["parametros"]["antelaciones_min"] == [1440]
    evento = propuestas.tras_herramienta(caja.raiz, "calendario_crear", {},
                                         {"ok": True, "id": "ev9", "titulo": "Dentista"}, "ok", ahora=T0)
    assert evento["opcion"] == "Avísame 30 min antes"
    corta = {"id": "nav-1", "estado": "trabajando", "iniciada": T0.isoformat()}
    assert propuestas.tarea_en_curso(caja.raiz, corta, T0 + timedelta(seconds=90)) is None
    larga = propuestas.tarea_en_curso(caja.raiz, corta, T0 + timedelta(minutes=3))
    assert larga["opcion"] == "Avísame cuando acabe"
    assert propuestas.tras_herramienta(caja.raiz, "plazos_guardar", {}, {"ok": False}, "ok") is None


# --- por el enlace y por la herramienta -----------------------------------------------------

def test_la_herramienta_vigilar(tmp_path):
    from ayudas import instalar_stub

    from lasecre.cua import CuaDriver
    from lasecre.mcp_server import Servidor
    from lasecre.rutas import Rutas
    from lasecre.servicio import Servicio
    from tests.conftest import RelojFalso

    stub, _registro, entorno = instalar_stub(tmp_path)
    driver = CuaDriver(binario=stub, entorno={**entorno, "PATH": "/usr/bin"})
    rutas = Rutas(raiz_estado=tmp_path / "estado")
    with Servicio(rutas, driver=driver, reloj=RelojFalso().ahora, propietario=7,
                  intervalo_s=0.01) as servicio:
        servidor = Servidor(servicio, entrada=sys.stdin, salida=sys.stdout)

        def llamar(**a):
            r = servidor.atender(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                             "params": {"name": "vigilar", "arguments": a}}))
            return r["result"]["structuredContent"]

        hecho = llamar(tipo="remitente", direccion="Rosa@X.com", quien="Rosa")
        assert hecho["ok"] and hecho["texto"] == "Te aviso cuando te escriba Rosa"
        assert llamar(tipo="fuente", fuente="upc.novedad", filtros={"asignatura": "Redes"})["ok"]
        assert [v["tipo"] for v in llamar(accion="listar")["vigilando"]] == ["remitente", "fuente"]
        cancelado = llamar(accion="cancelar", id=hecho["id"])
        assert cancelado["cambio"]["texto"] == "Ya no vigilo esto: te aviso cuando te escriba Rosa."
        assert llamar(accion="cancelar", id=hecho["id"])["ok"] is False
        assert llamar(tipo="remitente", direccion="nadie")["ok"] is False
