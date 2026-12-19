"""El puente CDP (`scripts/secre-cdp.mjs`): puerto configurable y pestaña propia."""
from __future__ import annotations

import json
import shutil
import socket
import subprocess

import pytest

from lasecre.chrome import PUENTE

FUENTE = PUENTE.read_text(encoding="utf-8")


def _trozo(accion: str) -> str:
    inicio = FUENTE.index(accion)
    return FUENTE[inicio:FUENTE.index("} else if", inicio + len(accion))]


def test_el_puerto_sale_de_la_peticion_el_argumento_o_el_entorno():
    assert "request.puerto ?? argPuerto ?? process.env.CDP_PORT ?? 9337" in FUENTE
    # Ni una URL con el puerto fijo: todo pasa por BASE y WS.
    assert "127.0.0.1:9337" not in FUENTE


def test_una_pestana_nueva_va_a_una_ventana_propia_sin_activar_en_un_navegador_con_ventana():
    trozo = _trozo("request.action === 'nueva'")
    assert "Target.createTarget" in trozo
    assert "{url:'about:blank', newWindow:true, background:true}" in trozo
    assert "/json/new" not in trozo  # /json/new la pone delante y roba el foco


def test_cerrar_solo_cierra_la_pestana_nombrada():
    trozo = _trozo("request.action === 'cerrar'")
    assert "Target.closeTarget" in trozo and "targetId:tab.id" in trozo


def test_la_captura_mira_el_dom_antes_y_no_saca_png_de_un_login():
    trozo = _trozo("['senal', 'captura'].includes(request.action)")
    antes, _, despues = trozo.partition("Page.captureScreenshot")
    assert "SENSIBLE_JS" in antes and "!sensible" in antes
    assert "senal.password || senal.otp || senal.qr" in antes


def test_rellenar_comprueba_el_dominio_justo_antes_de_teclear():
    trozo = _trozo("request.action === 'rellenar'")
    comprobacion, _, _ = trozo.partition("s.enviar('Input.insertText'")
    assert "request.hosts" in comprobacion and "host_no_coincide" in comprobacion
    assert "protocolo !== 'https:'" in comprobacion


def _puerto_libre() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.mark.skipif(shutil.which("node") is None, reason="sin node")
@pytest.mark.parametrize("como", ["peticion", "argumento", "entorno"])
def test_sin_navegador_en_ese_puerto_falla_sin_salida(como):
    puerto = _puerto_libre()
    peticion = {"action": "senal", "tab": "X"}
    argv, entorno = ["node", str(PUENTE)], None
    if como == "peticion":
        peticion["puerto"] = puerto
    elif como == "argumento":
        argv += ["--puerto", str(puerto)]
    else:
        import os
        entorno = {**os.environ, "CDP_PORT": str(puerto)}
    p = subprocess.run(argv, input=json.dumps(peticion), capture_output=True, text=True,
                       timeout=30, env=entorno)
    assert p.returncode == 1 and p.stdout == ""


@pytest.mark.skipif(shutil.which("node") is None, reason="sin node")
@pytest.mark.parametrize("puerto", [80, 0, "9222; rm", 70000])
def test_un_puerto_raro_no_se_usa(puerto):
    p = subprocess.run(["node", str(PUENTE)], input=json.dumps({"action": "senal", "puerto": puerto}),
                       capture_output=True, text=True, timeout=30)
    assert p.returncode == 1 and p.stdout == ""


# --- un CDP falso, para medir de verdad cuándo acaba el puente ---------------------------


def _cdp_falso(eventos_de_navegar, tras="Page.navigate", evaluaciones=None, respuestas=None):
    """HTTP (/json/*) y WebSocket mínimos: responde `{}` a todo y, con la
    orden `tras`, emite `eventos_de_navegar` (el primero antes de responder;
    cada uno, un nombre o `(nombre, frameId)`). La pestaña es «T», que es
    también el id de su marco principal. `evaluaciones`: lo que devuelve cada
    `Runtime.evaluate`, por orden (el último se repite); `respuestas`, el
    resultado de otras órdenes. Devuelve (puerto, parar)."""
    evaluaciones = list(evaluaciones or ["{}"])
    respuestas = respuestas or {}
    import base64
    import hashlib
    import threading

    srv = socket.socket()
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", 0))
    srv.listen(8)
    puerto = srv.getsockname()[1]
    ws = f"ws://127.0.0.1:{puerto}"

    def enviar(c, datos):
        b = json.dumps(datos).encode()
        cab = bytes([0x81, len(b)]) if len(b) < 126 else bytes([0x81, 126]) + len(b).to_bytes(2, "big")
        c.sendall(cab + b)

    def leer_trama(c):
        cab = c.recv(2)
        if len(cab) < 2:
            return None
        n = cab[1] & 0x7F
        if n == 126:
            n = int.from_bytes(c.recv(2), "big")
        elif n == 127:
            n = int.from_bytes(c.recv(8), "big")
        mascara = c.recv(4) if cab[1] & 0x80 else b"\0\0\0\0"
        datos = b""
        while len(datos) < n:
            datos += c.recv(n - len(datos))
        if cab[0] & 0x0F == 8:
            return None
        return bytes(x ^ mascara[i % 4] for i, x in enumerate(datos))

    def atender(c):
        with c:
            pet = b""
            while b"\r\n\r\n" not in pet:
                trozo = c.recv(4096)
                if not trozo:
                    return
                pet += trozo
            linea, *cabeceras = pet.decode().split("\r\n")
            ruta = linea.split()[1]
            if ruta.startswith("/json"):
                cuerpo = {"Browser": "Chrome/1", "User-Agent": "Mozilla Chrome/1",
                          "webSocketDebuggerUrl": f"{ws}/devtools/browser/B"}
                if ruta.startswith("/json/list"):
                    cuerpo = [{"id": "T", "type": "page", "url": "about:blank",
                               "webSocketDebuggerUrl": f"{ws}/devtools/page/T"}]
                b = json.dumps(cuerpo).encode()
                c.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: "
                          + str(len(b)).encode() + b"\r\nConnection: close\r\n\r\n" + b)
                return
            clave = next(h.split(":", 1)[1].strip() for h in cabeceras
                         if h.lower().startswith("sec-websocket-key"))
            acepta = base64.b64encode(hashlib.sha1(
                (clave + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()).decode()
            c.sendall(("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n"
                       f"Connection: Upgrade\r\nSec-WebSocket-Accept: {acepta}\r\n\r\n").encode())
            while (trama := leer_trama(c)) is not None:
                msg = json.loads(trama)
                if msg["method"] == "Runtime.evaluate":
                    valor = evaluaciones.pop(0) if len(evaluaciones) > 1 else evaluaciones[0]
                    resultado = {"result": {"result": {"type": "string", "value": valor}}}
                else:
                    resultado = {"result": respuestas[msg["method"]]} if msg["method"] in respuestas else {}
                if msg["method"] == tras and msg["params"].get("type") in (None, "keyUp", "mouseReleased"):
                    evento = (lambda e: {"method": e, "params": {"frameId": "T"}} if isinstance(e, str)
                              else {"method": e[0], "params": {"frameId": e[1]}})
                    for e in eventos_de_navegar[:1]:
                        enviar(c, evento(e))
                    enviar(c, {"id": msg["id"], "result": {"frameId": "T"}})
                    for e in eventos_de_navegar[1:]:
                        enviar(c, evento(e))
                    continue
                enviar(c, {"id": msg["id"], **(resultado or {"result": {}})})

    vivo = True

    def bucle():
        while vivo:
            try:
                c, _ = srv.accept()
            except OSError:
                return
            threading.Thread(target=atender, args=(c,), daemon=True).start()

    threading.Thread(target=bucle, daemon=True).start()

    def parar():
        nonlocal vivo
        vivo = False
        srv.close()

    return puerto, parar


@pytest.mark.skipif(shutil.which("node") is None, reason="sin node")
def test_navegar_acaba_en_cuanto_responde_sin_esperar_temporizadores_huerfanos():
    """Regresión (2026-12-05): tras responder, el proceso seguía vivo ~17 s
    esperando los `setTimeout` de `esperar()` que ya nadie escuchaba; cada
    `web_abrir` tardaba ~21 s en vez de ~4 s."""
    import os
    import time

    puerto, parar = _cdp_falso(["Page.frameStartedLoading", "Page.loadEventFired"])
    try:
        inicio = time.monotonic()
        p = subprocess.run(["node", str(PUENTE)], capture_output=True, text=True, timeout=60,
                           env={**os.environ, "SECRE_CDP_ESCALA_MS": "0.05"},
                           input=json.dumps({"action": "navegar", "tab": "T", "puerto": puerto,
                                             "url": "https://example.com"}))
        duracion = time.monotonic() - inicio
    finally:
        parar()
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout)["ok"] is True
    # ~2,5 s de margen (escalado en test) para ver si empieza otra carga; nunca los 20 s del tope.
    assert duracion < 8, duracion


@pytest.mark.skipif(shutil.which("node") is None, reason="sin node")
@pytest.mark.parametrize("peticion", [
    {"action": "teclear", "ref": 1, "texto": "hola"},
    {"action": "rellenar", "selector": "#x", "texto": "hola"},
])
def test_escribir_sin_enter_no_espera_una_navegacion(peticion):
    """Sin Enter no hay carga: el puente no espera los 3 s de tope de
    `frameStartedLoading` (ni el respiro de 1,2 s) en cada campo."""
    import time

    puerto, parar = _cdp_falso([])
    try:
        inicio = time.monotonic()
        # El CDP falso contesta "{}" a todo Runtime.evaluate: el elemento
        # «existe» para el puente (punto y foco con valor truthy).
        p = subprocess.run(["node", str(PUENTE)], capture_output=True, text=True, timeout=60,
                           input=json.dumps({"tab": "T", "puerto": puerto, **peticion}))
        duracion = time.monotonic() - inicio
    finally:
        parar()
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == {"ok": True}
    assert duracion < 2, duracion


def _puente(peticion, eventos, tras, **falso):
    import os
    import time

    puerto, parar = _cdp_falso(eventos, tras, **falso)
    try:
        inicio = time.monotonic()
        p = subprocess.run(["node", str(PUENTE)], capture_output=True, text=True, timeout=60,
                           env={**os.environ, "SECRE_CDP_ESCALA_MS": "0.05"},
                           input=json.dumps({"tab": "T", "puerto": puerto, **peticion}))
        return p, time.monotonic() - inicio
    finally:
        parar()


@pytest.mark.skipif(shutil.which("node") is None, reason="sin node")
def test_un_login_de_spa_que_cambia_de_ruta_sin_recargar_no_espera_20_s():
    """En vivo (2026-12-05, demo.ejemplo.com): tras la contraseña y el Intro,
    la SPA cambia de ruta sin recargar (`navigatedWithinDocument`, sin
    `loadEventFired`) y `rellenar` tardaba 22,6 s."""
    p, duracion = _puente(
        {"action": "rellenar", "selector": "#x", "texto": "v", "enter": True},
        ["Page.frameStartedLoading", "Page.navigatedWithinDocument", "Page.frameStoppedLoading"],
        "Input.dispatchKeyEvent")
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == {"ok": True}
    assert duracion < 6, duracion


@pytest.mark.skipif(shutil.which("node") is None, reason="sin node")
def test_un_iframe_que_carga_tras_un_clic_no_cuenta_como_navegacion():
    """Un iframe (anuncio, CAPTCHA) que empieza a cargar no es una carga de la
    página: el clic no espera el `loadEventFired` del marco principal."""
    p, duracion = _puente({"action": "clic", "ref": 1},
                          [("Page.frameStartedLoading", "IFRAME")], "Input.dispatchMouseEvent")
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == {"ok": True}
    # 3 s de tope para ver si navega + 1,2 s de respiro; nunca los 20 s.
    assert duracion < 7, duracion


# --- clic_descarga acotado (revisión de Fable 5.2) ----------------------------------------
# `Browser.setDownloadBehavior` es de todo el navegador (Helium lo usan la persona y
# otros agentes): solo cuentan las descargas que nacen tras el clic en los
# marcos de la pestaña propia, se cancelan si pasan del tope o del tiempo, y
# el comportamiento se restaura pase lo que pase.


def _cdp_descargas(guion):
    """Un CDP falso con pestaña «T» (marcos T y F1) y sesión de navegador. Tras
    el clic (`mouseReleased` en la pestaña), manda por la sesión del navegador
    los eventos de `guion`: `(método, params)`. Devuelve (puerto, recibidos,
    parar): `recibidos` son las órdenes que mandó el puente, `(ruta, método,
    params)`."""
    import base64
    import hashlib
    import threading
    import time

    srv = socket.socket()
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", 0))
    srv.listen(8)
    puerto = srv.getsockname()[1]
    ws = f"ws://127.0.0.1:{puerto}"
    recibidos, conexiones = [], {}
    # Como Chrome 155 (Helium, medido el 2026-12-09): los eventos Browser.download*
    # solo salen mientras el último setDownloadBehavior lleva eventsEnabled.
    eventos_navegador = {"activos": False}

    def enviar(c, datos):
        b = json.dumps(datos).encode()
        cab = bytes([0x81, len(b)]) if len(b) < 126 else bytes([0x81, 126]) + len(b).to_bytes(2, "big")
        c.sendall(cab + b)

    def leer_trama(c):
        cab = c.recv(2)
        if len(cab) < 2:
            return None
        n = cab[1] & 0x7F
        if n == 126:
            n = int.from_bytes(c.recv(2), "big")
        mascara = c.recv(4) if cab[1] & 0x80 else b"\0\0\0\0"
        datos = b""
        while len(datos) < n:
            datos += c.recv(n - len(datos))
        if cab[0] & 0x0F == 8:
            return None
        return bytes(x ^ mascara[i % 4] for i, x in enumerate(datos))

    def guion_tras_el_clic():
        time.sleep(0.02)
        for paso in guion:
            metodo, params = paso[0], paso[1]
            quien = paso[2] if len(paso) > 2 else "browser"
            if quien == "browser" and not eventos_navegador["activos"]:
                continue
            enviar(conexiones[quien], {"method": metodo, "params": params})
            time.sleep(0.01)

    def atender(c):
        with c:
            pet = b""
            while b"\r\n\r\n" not in pet:
                trozo = c.recv(4096)
                if not trozo:
                    return
                pet += trozo
            linea, *cabeceras = pet.decode().split("\r\n")
            ruta = linea.split()[1]
            if ruta.startswith("/json"):
                cuerpo = {"Browser": "Chrome/1", "User-Agent": "Mozilla Chrome/1",
                          "webSocketDebuggerUrl": f"{ws}/devtools/browser/B"}
                if ruta.startswith("/json/list"):
                    cuerpo = [{"id": "T", "type": "page", "url": "https://x.example/",
                               "webSocketDebuggerUrl": f"{ws}/devtools/page/T"}]
                b = json.dumps(cuerpo).encode()
                c.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: "
                          + str(len(b)).encode() + b"\r\nConnection: close\r\n\r\n" + b)
                return
            clave = next(h.split(":", 1)[1].strip() for h in cabeceras
                         if h.lower().startswith("sec-websocket-key"))
            acepta = base64.b64encode(hashlib.sha1(
                (clave + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()).decode()
            c.sendall(("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n"
                       f"Connection: Upgrade\r\nSec-WebSocket-Accept: {acepta}\r\n\r\n").encode())
            quien = "browser" if "/browser/" in ruta else "page"
            conexiones[quien] = c
            while (trama := leer_trama(c)) is not None:
                msg = json.loads(trama)
                recibidos.append((quien, msg["method"], msg.get("params") or {}))
                if msg["method"] == "Browser.setDownloadBehavior":
                    eventos_navegador["activos"] = bool((msg.get("params") or {}).get("eventsEnabled"))
                if msg["method"] == "Runtime.evaluate":
                    resultado = {"result": {"type": "object", "value": {"x": 1, "y": 1}}}
                elif msg["method"] == "Page.getFrameTree":
                    resultado = {"frameTree": {"frame": {"id": "T"},
                                               "childFrames": [{"frame": {"id": "F1"}}]}}
                else:
                    resultado = {}
                enviar(c, {"id": msg["id"], "result": resultado})
                if msg["method"] == "Input.dispatchMouseEvent" and \
                        (msg.get("params") or {}).get("type") == "mouseReleased":
                    threading.Thread(target=guion_tras_el_clic, daemon=True).start()

    vivo = True

    def bucle():
        while vivo:
            try:
                c, _ = srv.accept()
            except OSError:
                return
            threading.Thread(target=atender, args=(c,), daemon=True).start()

    threading.Thread(target=bucle, daemon=True).start()

    def parar():
        nonlocal vivo
        vivo = False
        srv.close()

    return puerto, recibidos, parar


def _descargar(guion, **peticion):
    puerto, recibidos, parar = _cdp_descargas(guion)
    try:
        p = subprocess.run(["node", str(PUENTE)], capture_output=True, text=True, timeout=60,
                           input=json.dumps({"action": "clic_descarga", "tab": "T", "puerto": puerto,
                                             "ref": 8, "carpeta": "/tmp/x", "limite": 50,
                                             "espera_inicio_ms": 150, "tope_ms": 350,
                                             **peticion}))
    finally:
        parar()
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout), recibidos


def _comportamientos(recibidos):
    return [params.get("behavior") for quien, metodo, params in recibidos
            if metodo == "Browser.setDownloadBehavior"]


def _cancelados(recibidos):
    return [params.get("guid") for quien, metodo, params in recibidos if metodo == "Browser.cancelDownload"]


@pytest.mark.skipif(shutil.which("node") is None, reason="sin node")
def test_solo_cuenta_lo_que_nace_en_los_marcos_de_la_pestana_y_lo_ajeno_se_devuelve():
    salida, recibidos = _descargar([
        ("Browser.downloadWillBegin", {"guid": "g1", "frameId": "F1", "suggestedFilename": "factura.pdf"}),
        ("Browser.downloadWillBegin", {"guid": "g2", "frameId": "OTRA", "suggestedFilename": "de-marta.zip"}),
        ("Browser.downloadProgress", {"guid": "g1", "state": "completed", "receivedBytes": 10, "totalBytes": 10}),
        ("Browser.downloadProgress", {"guid": "g2", "state": "completed", "receivedBytes": 99, "totalBytes": 99}),
    ])
    assert salida["ok"] is True and salida["ficheros"] == [{"guid": "g1", "nombre": "factura.pdf"}]
    assert salida["ajenas"] == [{"guid": "g2", "nombre": "de-marta.zip", "estado": "completed"}]
    assert _comportamientos(recibidos)[0] == "allowAndName" and _comportamientos(recibidos)[-1] == "default"
    assert _cancelados(recibidos) == []


@pytest.mark.skipif(shutil.which("node") is None, reason="sin node")
def test_lo_que_pasa_del_tope_se_cancela_mientras_baja():
    salida, recibidos = _descargar([
        ("Browser.downloadWillBegin", {"guid": "g1", "frameId": "T", "suggestedFilename": "enorme.zip"}),
        ("Browser.downloadProgress", {"guid": "g1", "state": "inProgress", "receivedBytes": 60, "totalBytes": 0}),
        ("Browser.downloadProgress", {"guid": "g1", "state": "canceled", "receivedBytes": 60, "totalBytes": 0}),
    ])
    assert _cancelados(recibidos) == ["g1"]
    assert salida == {"ok": False, "estado": "descarga_demasiado_grande", "ajenas": []}
    assert _comportamientos(recibidos)[-1] == "default"


@pytest.mark.skipif(shutil.which("node") is None, reason="sin node")
def test_si_no_empieza_lo_dice_con_la_pista_y_restaura():
    salida, recibidos = _descargar([])
    assert salida["ok"] is False and salida["estado"] == "sin_descarga"
    assert "vuelve a pulsar" in salida["siguiente"]
    assert _comportamientos(recibidos) == ["allowAndName", "default"]


@pytest.mark.skipif(shutil.which("node") is None, reason="sin node")
def test_una_descarga_que_no_acaba_a_tiempo_se_cancela():
    salida, recibidos = _descargar([
        ("Browser.downloadWillBegin", {"guid": "g1", "frameId": "T", "suggestedFilename": "lento.pdf"}),
        ("Browser.downloadProgress", {"guid": "g1", "state": "inProgress", "receivedBytes": 1, "totalBytes": 40}),
    ])
    assert _cancelados(recibidos) == ["g1"]
    assert salida["ok"] is False and salida["estado"] == "descarga_fallida"
    assert _comportamientos(recibidos)[-1] == "default"


def test_subir_comprueba_el_dominio_justo_antes_de_poner_el_fichero():
    trozo = _trozo("['clic', 'teclear', 'subir'].includes(request.action)")
    comprobacion, _, _ = trozo.partition("DOM.setFileInputFiles")
    assert "request.hosts" in comprobacion and "host_no_coincide" in comprobacion
    assert "protocolo !== 'https:'" in comprobacion


@pytest.mark.skipif(shutil.which("node") is None, reason="sin node")
def test_en_vivo_el_final_llega_tras_restaurar_y_por_la_pagina():
    """Prueba en vivo (2026-12-09, Helium, pypi.org → files.pythonhosted.org):
    cada evento llega por la pestaña (Page.*) y por el navegador (Browser.*);
    tras restaurar el comportamiento sin eventsEnabled, el navegador deja de
    avisar y el «completed» solo llega por la pestaña. El puente decía
    descarga_fallida con el fichero ya en la carpeta."""
    g = "2bcaa14c-4217-4ce1-b535-5dc1db216961"
    nace = {"frameId": "T", "guid": g, "suggestedFilename": "six-1.17.0-py2.py3-none-any.whl",
            "url": "https://files.pythonhosted.org/packages/six-1.17.0-py2.py3-none-any.whl"}
    va = {"guid": g, "totalBytes": 11050, "receivedBytes": 11050, "state": "inProgress"}
    salida, recibidos = _descargar([
        ("Page.downloadWillBegin", nace, "page"), ("Browser.downloadWillBegin", nace),
        ("Page.downloadProgress", {**va, "receivedBytes": 0}, "page"),
        ("Browser.downloadProgress", {**va, "receivedBytes": 0}),
        ("Page.downloadProgress", va, "page"), ("Browser.downloadProgress", va),
        ("Page.downloadProgress", {**va, "state": "completed"}, "page"),
        ("Browser.downloadProgress", {**va, "state": "completed"}),
    ], limite=50 * 1024 * 1024)
    assert salida["ok"] is True, salida
    assert salida["ficheros"] == [{"guid": g, "nombre": "six-1.17.0-py2.py3-none-any.whl"}]
    assert _comportamientos(recibidos)[-1] == "default" and _cancelados(recibidos) == []



def _dom(url="https://atenea.upc.edu/my", **k):
    return json.dumps({"url": url, "titulo": "", "marcos": 0, "cargada": True, "password": False, "otp": False,
                       "qr": False, "captcha": False, **k})


METRICAS = {"Page.getLayoutMetrics": {"cssVisualViewport": {"clientWidth": 1280, "clientHeight": 800}},
            "Page.captureScreenshot": {"data": "SlBFRw=="}}


@pytest.mark.skipif(shutil.which("node") is None, reason="sin node")
@pytest.mark.parametrize("despues, sale", [
    (_dom(), True),
    (_dom(marcos=1), False),                         # apareció un marco que no se pudo inspeccionar
    (_dom(password=True), False),                     # salió un login mientras se capturaba
    (_dom(url="https://atenea.upc.edu/login"), False),  # cambió de página
])
def test_el_fotograma_se_tira_si_tras_capturar_la_pagina_es_sensible_o_es_otra(despues, sale):
    p, _ = _puente({"action": "fotograma"}, [], "nada", evaluaciones=[_dom(), despues], respuestas=METRICAS)
    assert p.returncode == 0, p.stderr
    salida = json.loads(p.stdout)
    assert ("jpeg" in salida) is sale
    assert salida["sensible"] is (not sale)


@pytest.mark.skipif(shutil.which("node") is None, reason="sin node")
def test_el_puente_no_da_por_cerrada_una_pestana_si_chrome_rechaza_el_cierre():
    puerto, parar = _cdp_falso([], respuestas={"Target.closeTarget": {"success": False}})
    try:
        def cerrar(tab):
            return subprocess.run(["node", str(PUENTE)], capture_output=True, timeout=8,
                                  text=True, input=json.dumps({"action": "cerrar", "puerto": puerto, "tab": tab}))
        assert cerrar("T").returncode != 0
        assert json.loads(cerrar("ausente").stdout)["estado"] == "ya_cerrada"
    finally:
        parar()


@pytest.mark.skipif(shutil.which("node") is None, reason="sin node")
def test_acceso_en_iphone_solo_en_el_origen_aprobado_aunque_pw_admita_ambos():
    peticion = dict(action="rellenar", hosts=["naru.test", "documentos.test"],
                    origenAcceso="naru.test", selector="input", texto="prueba")
    p, _ = _puente(peticion, [], "nada", evaluaciones=[
        json.dumps(["https:", "documentos.test"]), "https://documentos.test"])
    assert p.returncode == 0
    assert json.loads(p.stdout) == {"ok": False, "estado": "host_no_coincide"}
