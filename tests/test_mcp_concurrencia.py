"""El servidor MCP atiende en concurrencia (benchmark difícil, 2026-11-19).

`esperar_2fa` arrancó a las 01:33:54; a las 01:34:48 Hermes mandó su `ping` de
keepalive, no llegó respuesta en 30 s porque el bucle leía stdin en serie y
estaba dentro de la tool, y Hermes reconectó. La llamada no volvió hasta que el
arnés la mató a los 900 s. Hermes (`tools/mcp_tool.py`, `_keepalive_probe`)
trata cualquier fallo del ping que no sea -32601 como sesión muerta.
"""
from __future__ import annotations

import io
import json
import queue
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from ayudas import entorno_completo, entorno_del_perfil, instalar_stub

from lasecre.almacen import EstadoSolicitud, TipoSolicitud
from lasecre.buzon import Buzon
from lasecre.cua import CuaDriver
from lasecre.mcp_server import Servidor
from lasecre.rutas import Rutas
from lasecre.servicio import Servicio

RAIZ = Path(__file__).resolve().parent.parent
CODIGO = "271828"
# Lo que el SDK de MCP (`mcp/client/stdio`) espera tras cerrar stdin antes de
# mandar SIGTERM: el servidor tiene que haber salido antes, y limpio.
PLAZO_CIERRE_SDK_S = 2.0


# --- el proceso de verdad --------------------------------------------------


class Proceso:
    """El servidor en un subproceso, con un lector que separa las respuestas."""

    def __init__(self, tmp_path: Path) -> None:
        self.entorno = entorno_del_perfil(tmp_path)
        self.raiz_estado = Path(self.entorno["SECRETARIA_RAIZ_ESTADO"])
        self.p = subprocess.Popen(
            [sys.executable, "-m", "lasecre.mcp_server"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            cwd=str(tmp_path),
            env=entorno_completo({**self.entorno, "PYTHONPATH": str(RAIZ)}),
        )
        self.lineas: list[str] = []
        self._cola: queue.Queue[dict] = queue.Queue()
        self._lector = threading.Thread(target=self._leer, daemon=True)
        self._lector.start()

    def _leer(self) -> None:
        for linea in self.p.stdout:
            self.lineas.append(linea)
            self._cola.put(json.loads(linea))

    def mandar(self, mensaje: dict) -> None:
        self.p.stdin.write(json.dumps(mensaje) + "\n")
        self.p.stdin.flush()

    def esperar(self, identificador, plazo_s: float = 5.0) -> dict:
        """La respuesta con ese id; las demás que lleguen se guardan."""
        limite = time.monotonic() + plazo_s
        while True:
            for vista in list(self._vistas):
                if vista.get("id") == identificador:
                    self._vistas.remove(vista)
                    return vista
            restante = limite - time.monotonic()
            if restante <= 0:
                raise AssertionError(f"sin respuesta para id={identificador!r} en {plazo_s} s")
            try:
                self._vistas.append(self._cola.get(timeout=restante))
            except queue.Empty:
                pass

    _vistas: list[dict]

    def iniciar(self) -> None:
        self._vistas = []
        self.mandar({"jsonrpc": "2.0", "id": "i", "method": "initialize", "params": {}})
        self.esperar("i")
        self.mandar({"jsonrpc": "2.0", "method": "notifications/initialized"})
        # La tarea del turno la abre el plugin (`papeleo`), no una herramienta.
        from ayudas import abrir_tarea
        from lasecre.almacen import Almacen
        from lasecre.servicio import ahora_utc

        with Almacen(self.raiz_estado / "estado.sqlite3") as almacen:
            abrir_tarea(almacen, "entrar en Raco", ahora_utc())

    def solicitudes(self, tipo: str = "dosfa", vivas: bool = True) -> list[tuple[str, str]]:
        db = self.raiz_estado / "estado.sqlite3"
        if not db.exists():
            return []
        con = sqlite3.connect(db, timeout=5)
        try:
            filtro = " AND estado IN ('pendiente','avisada')" if vivas else ""
            return con.execute(
                f"SELECT id, estado FROM solicitudes WHERE tipo=?{filtro}", (tipo,)
            ).fetchall()
        except sqlite3.Error:
            return []
        finally:
            con.close()

    def tareas(self) -> list[str]:
        con = sqlite3.connect(self.raiz_estado / "estado.sqlite3", timeout=5)
        try:
            return [f[0] for f in con.execute("SELECT estado FROM tareas")]
        finally:
            con.close()

    def esperar_solicitud(self, plazo_s: float = 10.0) -> str:
        limite = time.monotonic() + plazo_s
        while time.monotonic() < limite:
            vivas = self.solicitudes()
            if vivas:
                return vivas[0][0]
            time.sleep(0.02)
        raise AssertionError("la tool no llegó a abrir la solicitud")

    def cerrar(self) -> None:
        if self.p.poll() is None:
            try:
                self.p.stdin.close()
            except OSError:
                pass
            try:
                self.p.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.p.kill()
                self.p.wait(timeout=5)


def _llamada(identificador, nombre: str, argumentos: dict) -> dict:
    return {
        "jsonrpc": "2.0",
        "id": identificador,
        "method": "tools/call",
        "params": {"name": nombre, "arguments": argumentos},
    }


@pytest.fixture
def proceso(tmp_path):
    p = Proceso(tmp_path)
    try:
        p.iniciar()
        yield p
    finally:
        p.cerrar()


def test_un_ping_se_contesta_mientras_una_tool_espera_a_marta(proceso):
    proceso.mandar(_llamada(3, "pedir_dato", {"tipo": "codigo", "para_que": "Raco", "destino": "ventana", "ventana": "Raco", "timeout_s": 60}))
    proceso.esperar_solicitud()
    inicio = time.monotonic()
    proceso.mandar({"jsonrpc": "2.0", "id": 4, "method": "ping"})
    assert proceso.esperar(4, plazo_s=2.0)["result"] == {}
    assert time.monotonic() - inicio < 1.0
    # tools/list e initialize, igual: Hermes cae a list_tools si el ping falla.
    proceso.mandar({"jsonrpc": "2.0", "id": 5, "method": "tools/list"})
    assert proceso.esperar(5, plazo_s=2.0)["result"]["tools"]


def test_dos_llamadas_concurrentes_devuelven_cada_una_su_id(proceso):
    proceso.mandar(_llamada(3, "pedir_dato", {"tipo": "codigo", "para_que": "Raco", "destino": "ventana", "ventana": "Raco", "timeout_s": 60}))
    solicitud = proceso.esperar_solicitud()
    proceso.mandar(_llamada(4, "escritorio_estado", {}))
    rapida = proceso.esperar(4, plazo_s=2.0)
    assert rapida["result"]["structuredContent"]["ok"] is True
    from lasecre.almacen import Almacen
    with Almacen(proceso.raiz_estado / "estado.sqlite3") as almacen:
        assert [t.estado.value for t in almacen.activas()] == ["esperando_2fa"]

    Buzon(proceso.raiz_estado / "buzon").depositar(solicitud, CODIGO)
    lenta = proceso.esperar(3, plazo_s=10.0)
    assert {k: lenta["result"]["structuredContent"].get(k) for k in ("ok", "estado", "entregado")} == {"ok": True, "estado": "trabajando", "entregado": "ventana"}
    assert CODIGO not in "".join(proceso.lineas)


def test_un_stdin_cerrado_durante_una_espera_termina_sin_colgarse(proceso):
    """Lo que hace Hermes al reconectar: cierra stdin y da 2 s antes del SIGTERM."""
    proceso.mandar(_llamada(3, "pedir_dato", {"tipo": "codigo", "para_que": "Raco", "destino": "ventana", "ventana": "Raco", "timeout_s": 60}))
    proceso.esperar_solicitud()
    inicio = time.monotonic()
    proceso.p.stdin.close()
    proceso.p.wait(timeout=10)
    assert time.monotonic() - inicio < PLAZO_CIERRE_SDK_S
    assert proceso.p.returncode == 0
    # Sin solicitud colgando: el intercept ya no se tragaría un mensaje de la persona.
    assert proceso.solicitudes() == []
    assert [e for _i, e in proceso.solicitudes(vivas=False)] == ["caducada"]
    assert "esperando_2fa" not in proceso.tareas()
    assert "Traceback" not in proceso.p.stderr.read()


def test_un_sigterm_durante_una_espera_tambien_cierra_la_solicitud(proceso):
    proceso.mandar(_llamada(3, "pedir_dato", {"tipo": "codigo", "para_que": "Raco", "destino": "ventana", "ventana": "Raco", "timeout_s": 60}))
    proceso.esperar_solicitud()
    proceso.p.terminate()
    proceso.p.wait(timeout=PLAZO_CIERRE_SDK_S)
    assert proceso.solicitudes() == []


def test_notifications_cancelled_corta_la_espera_sin_responder(proceso):
    proceso.mandar(_llamada(3, "solicitar_aprobacion", {"accion": "enviar", "detalle": "correo"}))
    limite = time.monotonic() + 10
    while not proceso.solicitudes("aprobacion") and time.monotonic() < limite:
        time.sleep(0.02)
    assert proceso.solicitudes("aprobacion")
    proceso.mandar({
        "jsonrpc": "2.0",
        "method": "notifications/cancelled",
        "params": {"requestId": 3, "reason": "el usuario paró"},
    })
    limite = time.monotonic() + 3
    while proceso.solicitudes("aprobacion") and time.monotonic() < limite:
        time.sleep(0.02)
    assert proceso.solicitudes("aprobacion") == []
    # El servidor sigue vivo, y la llamada cancelada no lleva respuesta (spec MCP).
    time.sleep(0.2)
    proceso.mandar({"jsonrpc": "2.0", "id": 4, "method": "ping"})
    proceso.esperar(4, plazo_s=2.0)
    assert all(json.loads(l).get("id") != 3 for l in proceso.lineas)


# --- en proceso ------------------------------------------------------------


@pytest.fixture
def servicio(tmp_path, reloj):
    stub, _registro, entorno = instalar_stub(tmp_path)
    driver = CuaDriver(binario=stub, entorno={**entorno, "PATH": "/usr/bin"})
    rutas = Rutas(raiz_estado=tmp_path / "estado")
    with Servicio(rutas, driver=driver, reloj=reloj.ahora, propietario=7, intervalo_s=0.01) as s:
        yield s


class SalidaATrozos(io.StringIO):
    """Un stdout que suelta el GIL a mitad de cada write, como una tubería llena."""

    def write(self, texto: str) -> int:
        for i in range(0, len(texto), 7):
            super().write(texto[i:i + 7])
            time.sleep(0)
        return len(texto)


def test_las_lineas_de_la_salida_no_se_mezclan(servicio):
    peticiones = []
    for n in range(40):
        peticiones.append({"jsonrpc": "2.0", "id": f"p{n}", "method": "ping"})
        peticiones.append(_llamada(f"c{n}", "escritorio_estado", {}))
        peticiones.append(_llamada(f"m{n}", "memoria_buscar", {"consulta": "nada"}))
    entrada = io.StringIO("".join(json.dumps(p) + "\n" for p in peticiones))
    salida = SalidaATrozos()
    Servidor(servicio, entrada, salida).servir()
    lineas = salida.getvalue().splitlines()
    respuestas = [json.loads(l) for l in lineas]  # una línea JSON entera cada vez
    assert sorted(r["id"] for r in respuestas) == sorted(p["id"] for p in peticiones)
    assert all("result" in r for r in respuestas)


def test_las_tools_del_escritorio_no_se_cruzan_y_las_demas_no_esperan(servicio):
    """Chrome y el display :0 son uno: dos gestos a la vez se pisan la pestaña."""
    dentro = []
    cruces = []
    lento = threading.Event()

    def gesto(*_a, **_k):
        dentro.append(1)
        if len(dentro) > 1:
            cruces.append(1)
        lento.wait(0.3)
        dentro.pop()
        return {"ok": True}

    servidor = Servidor(servicio, io.StringIO(), io.StringIO())
    servidor._acciones["navegar_raco"] = gesto
    servidor._acciones["leer_raco"] = gesto
    hilos = [
        threading.Thread(target=servidor.atender, args=(json.dumps(_llamada(1, "navegar_raco", {"url": "x"})),)),
        threading.Thread(target=servidor.atender, args=(json.dumps(_llamada(2, "leer_raco", {})),)),
    ]
    for h in hilos:
        h.start()
    time.sleep(0.05)
    inicio = time.monotonic()
    rapida = servidor.atender(json.dumps(_llamada(3, "escritorio_estado", {})))
    assert time.monotonic() - inicio < 0.2 and rapida["result"]["structuredContent"]["ok"]
    for h in hilos:
        h.join(5)
    assert cruces == []


def _vivas(servicio, tipo):
    return servicio.almacen.pendientes(servicio.reloj(), tipo)


def test_dos_pedir_dato_a_la_vez_no_se_pisan(servicio):
    """El intercept da el código a la ventana más reciente: dos abiertas a la vez
    y el primer código acabaría tecleado donde no tocaba."""
    salidas = {}

    def pedir(nombre):
        salidas[nombre] = servicio.pedir_dato("codigo", "Raco", "ventana", ventana="Raco", timeout_s=20)

    hilos = [threading.Thread(target=pedir, args=(n,)) for n in ("a", "b")]
    for h in hilos:
        h.start()
    buzon = Buzon(servicio.rutas.buzon)
    for _vuelta in range(2):
        limite = time.monotonic() + 5
        while not _vivas(servicio, TipoSolicitud.DOSFA) and time.monotonic() < limite:
            time.sleep(0.01)
        time.sleep(0.1)  # da tiempo a que la otra, si pudiera, abriese la suya
        vivas = _vivas(servicio, TipoSolicitud.DOSFA)
        assert len(vivas) == 1
        # Lo que hace el intercept (`_consumir_codigo`): deposita y resuelve.
        buzon.depositar(vivas[0].id, CODIGO)
        servicio.almacen.resolver(vivas[0].id, EstadoSolicitud.CONCEDIDA, servicio.reloj())
    for h in hilos:
        h.join(10)
    assert salidas["a"]["ok"] and salidas["b"]["ok"]


def test_dos_aprobaciones_a_la_vez_no_se_pisan(servicio):
    """Con dos permisos vivos, el intercept no sabe a cuál va un «sí» y no da ninguno."""
    salidas = {}

    def pedir(nombre):
        salidas[nombre] = servicio.solicitar_aprobacion("enviar", f"correo {nombre}", timeout_s=20)

    hilos = [threading.Thread(target=pedir, args=(n,)) for n in ("a", "b")]
    for h in hilos:
        h.start()
    for _vuelta in range(2):
        limite = time.monotonic() + 5
        while not _vivas(servicio, TipoSolicitud.APROBACION) and time.monotonic() < limite:
            time.sleep(0.01)
        time.sleep(0.1)
        vivas = _vivas(servicio, TipoSolicitud.APROBACION)
        assert len(vivas) == 1
        servicio.almacen.resolver(vivas[0].id, EstadoSolicitud.CONCEDIDA, servicio.reloj())
    for h in hilos:
        h.join(10)
    assert salidas["a"]["aprobado"] and salidas["b"]["aprobado"]
