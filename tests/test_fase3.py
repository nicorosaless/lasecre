"""Gate de la fase 3: la vuelta entera, con los dos procesos y sin bot.

Es la simulación más cercana a lo real que se puede montar sin el token de
BotFather: el servidor MCP corre **de verdad** como subproceso, el plugin corre
en este proceso con un gateway fingido, y los dos hablan por la SQLite y el
buzón igual que lo harán dentro de Hermes y de Codex.

Lo que prueba, en un solo camino:

    esperando → trabajando → esperando_2fa → trabajando
              → esperando_aprobacion → trabajando → terminada

y, sobre todo, que los seis dígitos no están en el stdout ni en el stderr del
servidor MCP, ni en los bytes de la base (ni en su WAL), ni en el diario de
recibos, ni en ningún fichero de log que haya aparecido por el camino.
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import threading
import time
import types
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from ayudas import (
    ClarifyGatewayFalso,
    entorno_completo,
    entorno_del_perfil,
    tecleado,
)

from lasecre.almacen import Almacen
from lasecre.rutas import Rutas

RAIZ = Path(__file__).resolve().parent.parent
PLUGIN = RAIZ / "plugin" / "lasecre" / "__init__.py"
DUENO = 7
CODIGO = "314159"


# --- el gateway fingido ---------------------------------------------------


@dataclass
class Fuente:
    chat_id: str = "42"
    user_id: str = str(DUENO)
    chat_type: str = "dm"
    platform: object = None


@dataclass
class Evento:
    text: str
    source: Fuente = field(default_factory=Fuente)


class Adaptador:
    def __init__(self):
        self.enviados: list[tuple[str, str]] = []

    def send(self, chat_id, texto, reply_to=None, metadata=None):
        self.enviados.append((chat_id, texto))


class Gateway:
    def __init__(self):
        self.adapters = {"telegram": Adaptador()}


class ClarifyFalso(types.ModuleType, ClarifyGatewayFalso):
    """El doble realista de `ayudas`: resolver NO borra la entrada."""

    def __init__(self):
        types.ModuleType.__init__(self, "tools.clarify_gateway")
        ClarifyGatewayFalso.__init__(self)


# --- montaje --------------------------------------------------------------


@dataclass
class Escenario:
    proceso: subprocess.Popen
    plugin: object
    gateway: Gateway
    clarify: ClarifyFalso
    entorno: dict
    raiz_estado: Path
    siguiente_id: list


class AppConectada:
    """La secre con el iPhone conectado: guarda el texto de cada tarjeta."""

    def __init__(self):
        self.textos: list[str] = []

    def marcar(self, chat, canal):
        pass

    def tarjeta(self, chat, payload, uid):
        self.textos.append(payload["texto"])
        return {"ok": True, "conectados": 1}

    def secreto(self, chat, datos):
        return {"ok": True, "conectados": 1}


@pytest.fixture
def escenario(tmp_path, monkeypatch):
    clarify = ClarifyFalso()
    paquete = types.ModuleType("tools")
    paquete.clarify_gateway = clarify
    monkeypatch.setitem(sys.modules, "tools", paquete)
    monkeypatch.setitem(sys.modules, "tools.clarify_gateway", clarify)

    entorno = entorno_del_perfil(tmp_path, propietario=DUENO)
    raiz_estado = Path(entorno["SECRETARIA_RAIZ_ESTADO"])

    spec = importlib.util.spec_from_file_location("plugin_fase3", PLUGIN)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    rutas = Rutas(raiz_estado=raiz_estado)
    plugin = modulo.Secretaria(propietario=DUENO, rutas=rutas)
    # Los avisos van solo a La secre (19-12-2026): una app conectada que apunta.
    plugin.app = AppConectada()

    proceso = subprocess.Popen(
        [sys.executable, "-m", "lasecre.mcp_server"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        cwd=str(tmp_path),
        env=entorno_completo({**entorno, "PYTHONPATH": str(RAIZ)}),
    )
    esc = Escenario(proceso, plugin, Gateway(), clarify, entorno, raiz_estado, [1])
    try:
        yield esc
    finally:
        plugin.almacen.cerrar()
        if proceso.poll() is None:
            try:
                proceso.stdin.close()
                proceso.wait(timeout=10)
            except Exception:
                proceso.kill()
                proceso.wait(timeout=5)


def llamar(esc, nombre, argumentos):
    """Una tool, síncrona. Devuelve `structuredContent`."""
    return _pedir(esc, "tools/call", {"name": nombre, "arguments": argumentos})["result"][
        "structuredContent"
    ]


def _pedir(esc, metodo, params=None):
    identificador = esc.siguiente_id[0]
    esc.siguiente_id[0] += 1
    peticion = {"jsonrpc": "2.0", "id": identificador, "method": metodo}
    if params is not None:
        peticion["params"] = params
    esc.proceso.stdin.write(json.dumps(peticion) + "\n")
    esc.proceso.stdin.flush()
    return json.loads(esc.proceso.stdout.readline())


def llamar_en_hilo(esc, nombre, argumentos) -> dict:
    """Una tool que bloquea. Devuelve un dict que se rellena al terminar."""
    caja: dict = {}

    def correr():
        try:
            caja["salida"] = llamar(esc, nombre, argumentos)
        except Exception as exc:  # noqa: BLE001
            caja["error"] = exc

    hilo = threading.Thread(target=correr, daemon=True)
    hilo.start()
    caja["hilo"] = hilo
    return caja


def esperar(condicion, segundos=25.0, cada=0.05):
    limite = time.monotonic() + segundos
    while time.monotonic() < limite:
        valor = condicion()
        if valor:
            return valor
        time.sleep(cada)
    raise AssertionError("la condición no se cumplió a tiempo")


def avisar_y_responder(esc, texto_del_dueno):
    """El vigilante avisa; luego llega el mensaje del propietario."""
    esperar(lambda: esc.plugin.vigilante.paso())
    return esc.plugin.al_entrar(event=Evento(texto_del_dueno), gateway=esc.gateway)


def abrir(esc, descripcion):
    """La tarea del turno, como la abre el plugin en cada mensaje de la persona."""
    from ayudas import abrir_tarea
    from lasecre.servicio import ahora_utc

    with Almacen(esc.raiz_estado / "estado.sqlite3") as almacen:
        return abrir_tarea(almacen, descripcion, ahora_utc())


def historial(esc, tarea_id):
    with Almacen(esc.raiz_estado / "estado.sqlite3") as almacen:
        return [p.razon.value for p in almacen.exigir(tarea_id).historial]


# --- el camino feliz ------------------------------------------------------


def test_una_tarea_recorre_los_seis_estados_y_termina(escenario):
    esc = escenario
    _pedir(esc, "initialize", {"protocolVersion": "2025-06-18"})

    # El propietario escribe: así el plugin aprende su sesión.
    assert esc.plugin.al_entrar(event=Evento("entra en Raco"), gateway=esc.gateway) is None

    tarea = abrir(esc, "matricular PAR")

    # --- 2FA ---
    espera = llamar_en_hilo(esc, "pedir_dato", {"tipo": "codigo", "para_que": "Raco", "destino": "ventana", "ventana": "Raco", "timeout_s": 25})
    veredicto = avisar_y_responder(esc, f"toma, {CODIGO}")
    assert veredicto == {"action": "skip", "reason": "dato recogido"}
    assert "Para Raco" in esc.plugin.app.textos[-1]
    assert esc.gateway.adapters["telegram"].enviados == []
    espera["hilo"].join(30)
    assert {k: espera["salida"].get(k) for k in ("ok", "estado", "entregado")} == {"ok": True, "estado": "trabajando", "entregado": "ventana"}

    # El clarify se resolvió con "OK", nunca con el texto del usuario.
    assert esc.clarify.resueltos[-1][1] == "OK"

    # --- aprobación ---
    permiso = llamar_en_hilo(
        esc, "solicitar_aprobacion", {"accion": "entregar", "detalle": "P1 de PAR"}
    )
    assert avisar_y_responder(esc, "sí")["action"] == "skip"
    assert "P1 de PAR" in esc.plugin.app.textos[-1]
    assert esc.gateway.adapters["telegram"].enviados == []
    permiso["hilo"].join(30)
    # El id de la solicitud deja gastar el sí una vez (guarda_envios).
    assert permiso["salida"] == {"ok": True, "aprobado": True, "estado": "trabajando",
                                 "solicitud": permiso["salida"]["solicitud"]}
    assert permiso["salida"]["solicitud"]

    # --- final ---
    from lasecre.estados import Estado, Razon
    from lasecre.servicio import ahora_utc

    with Almacen(esc.raiz_estado / "estado.sqlite3") as almacen:
        fin = almacen.transicionar(tarea["id"], Estado.TERMINADA, Razon.EXITO, ahora_utc())
    assert fin.estado is Estado.TERMINADA

    assert historial(esc, tarea["id"]) == [
        "inicio",
        "requiere_2fa",
        "codigo_recibido",
        "requiere_aprobacion",
        "aprobada",
        "exito",
    ]
    assert tecleado(Path(esc.entorno["STUB_REGISTRO"])) == [CODIGO]


def test_los_seis_digitos_no_estan_en_ningun_sumidero(escenario):
    esc = escenario
    _pedir(esc, "initialize", {})
    esc.plugin.al_entrar(event=Evento("hola"), gateway=esc.gateway)
    abrir(esc, "entrar en Raco")
    espera = llamar_en_hilo(esc, "pedir_dato", {"tipo": "codigo", "para_que": "Raco", "destino": "ventana", "ventana": "Raco", "timeout_s": 25})
    avisar_y_responder(esc, f"el código es {CODIGO} creo")
    espera["hilo"].join(30)
    assert espera["salida"]["ok"] is True

    salida, errores = esc.proceso.communicate(timeout=25)
    assert CODIGO not in salida, "el código salió por stdout del servidor MCP"
    assert CODIGO not in errores, "el código salió por stderr del servidor MCP"

    esc.plugin.almacen.cerrar()
    revisados = 0
    for fichero in sorted(esc.raiz_estado.rglob("*")):
        if not fichero.is_file():
            continue
        revisados += 1
        assert CODIGO.encode() not in fichero.read_bytes(), fichero
    assert revisados >= 1, "no se revisó la base"


    for log in sorted(Path(esc.entorno["SECRETARIA_RAIZ_UPC"]).parent.rglob("*.log")):
        assert CODIGO not in log.read_text(errors="replace"), log


# --- los dos caminos a fallida --------------------------------------------


def test_fallida_por_timeout_del_2fa(escenario):
    esc = escenario
    _pedir(esc, "initialize", {})
    esc.plugin.al_entrar(event=Evento("hola"), gateway=esc.gateway)
    tarea = abrir(esc, "entrar en Raco")
    salida = llamar(esc, "pedir_dato", {"tipo": "codigo", "para_que": "Raco", "destino": "ventana", "ventana": "Raco", "timeout_s": 0.25})
    assert salida == {"ok": False, "estado": "fallida", "motivo": "timeout"}
    assert historial(esc, tarea["id"]) == ["inicio", "requiere_2fa", "timeout"]
    assert tecleado(Path(esc.entorno["STUB_REGISTRO"])) == []


def test_fallida_por_stop_a_media_espera(escenario):
    esc = escenario
    _pedir(esc, "initialize", {})
    esc.plugin.al_entrar(event=Evento("hola"), gateway=esc.gateway)
    tarea = abrir(esc, "entrar en Raco")
    espera = llamar_en_hilo(esc, "pedir_dato", {"tipo": "codigo", "para_que": "Raco", "destino": "ventana", "ventana": "Raco", "timeout_s": 60})

    esperar(lambda: esc.plugin.vigilante.paso())
    # `/stop` es el built-in de Hermes: el hook lo ve pasar, corta lo nuestro
    # y devuelve `allow` para que Hermes interrumpa el turno.
    assert esc.plugin.al_entrar(event=Evento("/stop"), gateway=esc.gateway) == {
        "action": "allow"
    }

    espera["hilo"].join(40)
    assert espera["salida"] == {"ok": False, "estado": "fallida", "motivo": "cancelada"}
    assert historial(esc, tarea["id"]) == ["inicio", "requiere_2fa", "cancelada"]

    from lasecre.servicio import ahora_utc

    with Almacen(esc.raiz_estado / "estado.sqlite3") as almacen:
        assert almacen.activas() == ()
        assert almacen.pendientes(ahora_utc()) == ()


def test_un_stop_no_deja_codigos_en_el_buzon(escenario):
    esc = escenario
    _pedir(esc, "initialize", {})
    esc.plugin.al_entrar(event=Evento("hola"), gateway=esc.gateway)
    esc.plugin.interceptor.buzon.depositar("suelto", "271828")
    esc.plugin.al_entrar(event=Evento("/stop"), gateway=esc.gateway)
    assert esc.plugin.interceptor.buzon.pendientes() == ()


def test_tras_el_2fa_la_sesion_queda_sin_clarify_pendiente(escenario):
    """Sin esto, el gateway absorbe todo lo que la persona escriba a partir de aquí."""
    esc = escenario
    _pedir(esc, "initialize", {})
    esc.plugin.al_entrar(event=Evento("hola"), gateway=esc.gateway)
    abrir(esc, "entrar en Raco")
    espera = llamar_en_hilo(esc, "pedir_dato", {"tipo": "codigo", "para_que": "Raco", "destino": "ventana", "ventana": "Raco", "timeout_s": 25})
    avisar_y_responder(esc, CODIGO)
    espera["hilo"].join(30)
    assert espera["salida"]["ok"] is True

    sesion = esc.plugin.almacen.sesion()
    assert esc.clarify.get_pending_for_session(sesion.session_key) is None
    # Y el mensaje siguiente sigue su camino normal.
    assert esc.plugin.al_entrar(event=Evento("gracias"), gateway=esc.gateway) is None
