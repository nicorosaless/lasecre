"""Traspaso en la misma pestaña, sin perfiles de usuario ni red."""
import json
import threading
import time
from types import SimpleNamespace

import pytest

from lasecre import control_web as cw
from lasecre.chat_app import BrokerSSE
from lasecre.tareas_navegador import Fotogramas
from lasecre.web import Web, GENERICO

URL = "https://example.org/inicio"
IOS = SimpleNamespace(id="uno", plataforma="ios")
TOMAR = {"accion": "tomar", "identificado": True}


class Chrome:
    url = URL
    enlace = "https://example.org/otra"
    sensible = False
    tab = "pestana"
    gestos = 0

    def senal(self):
        return {"url": self.url, "cargada": True, "password": self.sensible}

    def elementos(self):
        return {"elementos": []}

    def _llamar(self, action, **d):
        if action == "fotograma":
            return dict(self.senal(), jpeg="imagen-privada", ancho=100, alto=200, vista=json.dumps([self.url]))
        if action == "control":
            self.gestos += 1
            return dict(ok=d["vista"] == json.dumps([self.url]), url=self.url, enlace=self.enlace, etiqueta="Leer")
        assert action == "navegar"
        self.url = d["url"]
        return {"ok": True}


@pytest.fixture
def sesion(tmp_path, monkeypatch):
    monkeypatch.setenv("PW_STORE", str(tmp_path / "pw"))
    chrome = Chrome()
    monkeypatch.setattr("lasecre.web.PestanaCdp", lambda *_: chrome)
    Web(tmp_path)._guardar_perfil(GENERICO)
    broker = BrokerSSE()
    for ident in ("nav-a", "nav-b"):
        broker.publicar("tarea", dict(id=ident, estado="trabajando", origen="example.org",
                        pestana=cw.huella(chrome.tab), capacidades={"tomar_control": True}))
    ahora = [time.time()]
    c = cw.ControlWeb(tmp_path, broker, Fotogramas(), reloj=lambda: ahora[0])
    yield c, chrome, ahora
    if c.timer:
        c.timer.cancel()


def test_exclusion_devolucion_y_relectura(sesion, tmp_path, monkeypatch):
    c, chrome, _ = sesion
    post = lambda d: c.procesar("nav-a", "control", d, IOS)
    assert post({"accion": "tomar"})[0] == 409
    codigo, respuesta = post(TOMAR)
    assert codigo == 200
    permiso = respuesta["permiso"]
    assert permiso not in json.dumps(c.broker.tareas()) + (tmp_path / cw.RESERVA).read_text()
    assert c.procesar("nav-b", "control", TOMAR, IOS)[0] == 409
    assert c.procesar("nav-a", "control", TOMAR, SimpleNamespace(id="otro", plataforma="ios"))[0] == 409
    web = Web(tmp_path)
    assert web.pestana_dato() is None
    assert web.cerrar()["estado"] == web.estado()["estado"] == "control_usuario"
    assert post(dict(accion="devolver", permiso="otro"))[0] == 409
    entrada = dict(permiso=permiso, tipo="toque", x=.5, y=.5, seq=1)
    assert c.procesar("nav-a", "entrada", entrada, IOS)[0] == 200
    assert chrome.url == chrome.enlace
    assert c.procesar("nav-a", "entrada", entrada, IOS)[0] == 409
    assert chrome.gestos == 1
    inicio = threading.Event()
    real = cw.reserva
    def leer(raiz):
        r = real(raiz)
        inicio.set()
        return r
    monkeypatch.setattr(cw, "reserva", leer)
    resultado = []
    hilo = threading.Thread(target=lambda: resultado.append(cw.esperar_devolucion(tmp_path, {"id": "nav-a"})), daemon=True)
    hilo.start()
    assert inicio.wait(2) and not resultado
    assert post(dict(accion="devolver", permiso=permiso))[0] == 200
    hilo.join(2)
    assert resultado[0]["action"] == "block"
    assert web.cerrar()["estado"] == "pagina_cambiada"
    web._pestanas[GENERICO.navegador] = chrome
    assert web.estado(texto=False)["url"] == chrome.enlace
    assert not (tmp_path / cw.REFRESCAR).exists()


@pytest.mark.parametrize("destino", ["https://example.org/delete", "https://example.org/checkout",
                                     "https://localhost/", "http://example.org/", "javascript:void(0)", ""])
def test_solo_enlaces_de_consulta(sesion, destino):
    c, chrome, _ = sesion
    chrome.enlace = destino
    permiso = c.procesar("nav-a", "control", TOMAR, IOS)[1]["permiso"]
    for seq, x in enumerate([-1, 0.1, True, 2], 1):
        assert c.procesar("nav-a", "entrada", dict(tipo="toque", seq=seq, x=x, y=.5, permiso=permiso), IOS)[0] == 409
    assert chrome.url == URL


def test_caducar_recuperar_y_parar(sesion, tmp_path):
    c, chrome, ahora = sesion
    chrome.sensible = True
    assert c.procesar("nav-a", "control", TOMAR, IOS)[0] == 409
    chrome.sensible = False
    permiso = c.procesar("nav-a", "control", TOMAR, IOS)[1]["permiso"]
    ahora[0] += 301
    c.caducar()
    assert c.broker.tareas()[-1]["control"] == "nadie"
    assert Web(tmp_path).cerrar()["estado"] == "control_usuario"
    assert c.procesar("nav-a", "entrada", dict(tipo="ver", permiso=permiso, seq=1), IOS)[0] == 409
    assert c.procesar("nav-a", "control", TOMAR, IOS)[1]["permiso"] != permiso
    chrome.tab = "otra"
    assert c.procesar("nav-a", "control", TOMAR, IOS)[0] == 409
    c.cancelar("actual")
    assert not cw.reserva(tmp_path)
    assert c.broker.tareas()[-1]["estado"] == "parada"


def test_reinicio_recupera_pausa_sin_reutilizar_permiso(sesion, tmp_path):
    c, chrome, _ = sesion
    anterior = c.procesar("nav-a", "control", TOMAR, IOS)[1]["permiso"]
    c.timer.cancel()
    nuevo = cw.ControlWeb(tmp_path, BrokerSSE(), Fotogramas())
    assert nuevo.broker.tareas()[0]["control"] == "nadie"
    assert nuevo.procesar("nav-a", "entrada", dict(tipo="ver", permiso=anterior, seq=1), IOS)[0] == 409
    assert nuevo.procesar("nav-a", "control", TOMAR, IOS)[1]["permiso"] != anterior
    nuevo.evento({"id": "nav-a", "estado": "parada"})
    assert not cw.reserva(tmp_path)


def test_peticion_de_control_despues_del_titulo():
    from lasecre.tareas_navegador import TareasNavegador
    nav = TareasNavegador(lambda *_: None)
    nav.abrir_turno("t", "Abre https://example.org/" + "a" * 100 + " y dame el control")
    nav.empezar_paso("t", "mcp__secretaria__web_abrir", {"url": URL})
    assert nav.pide_control()
    nav.cerrar_turno("t", interrumpido=True)
    assert not nav.pide_control()


def test_dominio_confirmado_una_vez_e_historial_acotado(sesion):
    c, chrome, ahora = sesion
    permiso = c.procesar("nav-a", "control", TOMAR, IOS)[1]["permiso"]
    def gesto(tipo, **datos):
        return c.procesar("nav-a", "entrada", dict(tipo=tipo, seq=c.seq+1, permiso=permiso, **datos), IOS)
    chrome.enlace = "https://otro.org/pagina"
    codigo, oferta = gesto("toque", x=.2, y=.1)
    assert codigo == 200 and oferta["destino"] == "otro.org" and chrome.url == URL
    assert gesto("continuar", confirmacion="incorrecta")[0] == 409
    _, oferta = gesto("direccion", url=chrome.enlace)
    ahora[0] += 31
    assert gesto("continuar", confirmacion=oferta["confirmacion"])[0] == 409
    _, oferta = gesto("direccion", url=chrome.enlace)
    assert gesto("continuar", confirmacion=oferta["confirmacion"])[1]["sitio"] == "otro.org"
    assert chrome.url == chrome.enlace
    assert gesto("continuar", confirmacion=oferta["confirmacion"])[0] == 409
    assert gesto("atras")[1]["adelante"] and chrome.url == URL
    assert gesto("adelante")[1]["atras"] and chrome.url == chrome.enlace
    assert gesto("direccion", url="https://otro.org/delete")[0] == 409
    assert gesto("direccion", url="https://localhost/")[0] == 409
    assert gesto("direccion", url="https://otro.org/?token=privado")[0] == 409
    chrome.sensible = True
    oculta = gesto("ver")[1]
    assert oculta["privada"] and not oculta["jpeg"]
    assert c.procesar("nav-a", "control", dict(accion="devolver", permiso=permiso), IOS)[0] == 200
    assert not c.historial and not c.pendiente


def test_refresco_no_prorroga_permiso(sesion, tmp_path):
    c, _, ahora = sesion
    permiso = c.procesar("nav-a", "control", TOMAR, IOS)[1]["permiso"]
    fin = cw.reserva(tmp_path)["hasta"]
    ahora[0] += 100
    assert c.procesar("nav-a", "entrada", dict(tipo="ver", permiso=permiso, seq=1), IOS)[0] == 200
    assert cw.reserva(tmp_path)["hasta"] == fin


def test_guardar_solo_en_el_login_visible_del_dominio_confirmado(sesion, monkeypatch):
    from lasecre.boveda import GuardarPw

    c, chrome, _ = sesion
    chrome.sensible = True
    c.broker.publicar("tarea", dict(id="nav-a", fase_web="acceso"))
    codigo, acceso = c.procesar("nav-a", "control", TOMAR, IOS)
    assert codigo == 200 and acceso["cuenta"] == "nueva" and not acceso["jpeg"]
    datos = dict(accion="guardar_cuenta", confirmar="example.org", permiso=acceso["permiso"],
                 username="prueba", password="solo-sintetico")
    escrituras = []
    def guardar(self, nombre, url, hosts, valores, *, solo_nueva):
        assert solo_nueva and not hosts
        escrituras.append(url)
    monkeypatch.setattr(GuardarPw, "guardar", guardar)
    def post(**cambios):
        return c.procesar("nav-a", "control", {**datos, **cambios}, IOS)[0]
    assert post(confirmar="otro.example") == post(permiso="no") == 409
    chrome.url = "https://otro.example/"
    assert post() == 409
    chrome.url = URL
    chrome.sensible = False
    assert post() == 409
    chrome.sensible = True
    assert post() == 200
    assert escrituras == ["https://example.org/"]
    assert datos["password"] not in repr(c.broker.tareas())


def test_alta_exclusiva_no_pisa_una_entrada_concurrente(tmp_path):
    from lasecre.boveda import BovedaError, GuardarPw

    archivo = tmp_path / "entries/nueva.sops.json"
    archivo.parent.mkdir()
    def cifrar(*args, **kwargs):
        archivo.write_text("anterior")
        return SimpleNamespace(stdout='{"sops": {}}', returncode=0)
    guardar = GuardarPw(tmp_path, sops="sops", ejecutar=cifrar, subir=False)
    for _ in range(2):
        with pytest.raises(BovedaError):
            guardar.guardar("nueva", "https://example.org/", (), {"username": "demo"}, solo_nueva=True)
        assert archivo.read_text() == "anterior"
        assert list(archivo.parent.iterdir()) == [archivo]


def test_buscador_solo_get_del_sitio_y_una_vez(sesion, monkeypatch):
    c, chrome, _ = sesion
    permiso = c.procesar("nav-a", "control", TOMAR, IOS)[1]["permiso"]
    original = chrome._llamar
    def llamada(action, **datos):
        if action == "control":
            return dict(ok=True, url=URL, buscar="https://example.org/buscar?oculto=si", campo="q")
        return original(action, **datos)
    monkeypatch.setattr(chrome, "_llamar", llamada)
    def gesto(tipo, **datos):
        return c.procesar("nav-a", "entrada", dict(tipo=tipo, seq=c.seq+1, permiso=permiso, **datos), IOS)
    _, r = gesto("toque", x=.2, y=.1)
    assert gesto("buscar", consulta=r["consulta"], texto="uno dos")[0] == 200
    assert chrome.url == "https://example.org/buscar?q=uno+dos"
    assert gesto("buscar", consulta=r["consulta"], texto="tres")[0] == 409


def test_modo_invalido_no_cambia_control_ni_reserva(sesion, tmp_path):
    c, _, _ = sesion
    assert c.procesar("nav-a", "control", dict(TOMAR, modo="otro"), IOS)[0] == 409
    assert cw.reserva(tmp_path) is None
    _, foto = c.procesar("nav-a", "control", TOMAR, IOS)
    assert foto["modo"] == "escritorio"
    permiso = foto["permiso"]
    gesto = dict(permiso=permiso, seq=1, tipo="modo", modo="otro")
    assert c.procesar("nav-a", "entrada", gesto, IOS)[0] == 409
    assert c.procesar("nav-a", "control", dict(accion="devolver", permiso=permiso), IOS)[0] == 200


def test_reconectar_no_fecha_una_pausa_antigua_como_respuesta_nueva(sesion, tmp_path):
    c, _, ahora = sesion
    fecha = "2026-12-12T08:20:00+00:00"
    c.broker.publicar("tarea", dict(id="nav-a", iniciada=fecha))
    assert c.procesar("nav-a", "control", TOMAR, IOS)[0] == 200
    c.timer.cancel()
    ahora[0] += cw.DURACION + 1
    nuevo = cw.ControlWeb(tmp_path, BrokerSSE(), Fotogramas(), reloj=lambda: ahora[0])
    assert nuevo.broker.tareas()[0]["iniciada"] == fecha


def test_edicion_de_un_solo_uso_y_sin_valores_en_el_diario(sesion, tmp_path, monkeypatch):
    c, chrome, ahora = sesion
    permiso = c.procesar("nav-a", "control", TOMAR, IOS)[1]["permiso"]
    secuencia = iter(range(1, 20))

    def gesto(tipo, **datos):
        return c.procesar("nav-a", "entrada", dict(tipo=tipo, seq=next(secuencia), permiso=permiso, **datos), IOS)

    campo = dict(nodo=1, firma="huella", campo=dict(tipo="text", etiqueta="Ciudad"))
    monkeypatch.setattr(cw.Pestana, "actuar", lambda *_: campo)
    monkeypatch.setattr(c, "_hijas", lambda p: {})
    escritos = []
    monkeypatch.setattr(c, "_interaccion", lambda p, ed, valor: escritos.append(valor) or {"ok": True})

    def tocar():
        return gesto("toque", x=.5, y=.5)[1]["edicion"]

    def aplicar(edicion, confirmado=True):
        return gesto("aplicar", edicion=edicion, confirmado=confirmado, valor="dato de prueba")[0]

    assert aplicar(tocar(), False) == 409
    vieja = tocar()
    ahora[0] += 121
    assert aplicar(vieja) == 409
    anterior = tocar()
    tocar()
    assert aplicar(anterior) == 409
    valida = tocar()
    assert aplicar(valida) == 200 and aplicar(valida) == 409
    assert escritos == ["dato de prueba"]
    estado = json.dumps(c.broker.tareas()) + (tmp_path / cw.RESERVA).read_text()
    assert valida not in estado and escritos[0] not in estado


def test_solo_se_ofrece_una_ventana_nueva_de_la_tarea(sesion, monkeypatch):
    c, chrome, ahora = sesion
    actuales = {"antigua": URL}
    monkeypatch.setattr(c, "_hijas", lambda _: actuales)
    c.esperando_ventana = (set(actuales), ahora[0] + 10)
    assert c._detectar_ventana(chrome) is None
    actuales["nueva"] = "about:blank"
    assert c._detectar_ventana(chrome) is None
    actuales["nueva"] = URL
    assert c._detectar_ventana(chrome) == URL
    assert c.oferta == "nueva"
    c.oferta = None
    c.esperando_ventana = (set(), ahora[0] + 10)
    assert c._detectar_ventana(chrome) is None
    c.esperando_ventana = ({"antigua"}, ahora[0] - 1)
    assert c._detectar_ventana(chrome) is None


def test_archivo_necesita_su_propio_campo_y_nunca_acepta_una_ruta(sesion, monkeypatch):
    c, chrome, ahora = sesion
    permiso = c.procesar("nav-a", "control", TOMAR, IOS)[1]["permiso"]
    secuencia = iter(range(1, 25))
    campo = dict(nodo=1, firma="huella", campo=dict(tipo="file", etiqueta="Adjuntar"))
    monkeypatch.setattr(cw.Pestana, "actuar", lambda *_: campo)
    monkeypatch.setattr(c, "_hijas", lambda p: {})
    monkeypatch.setattr(c, "_interaccion", lambda *_: pytest.fail("No debe llegar al navegador"))

    def gesto(tipo, **datos):
        return c.procesar("nav-a", "entrada", dict(tipo=tipo, seq=next(secuencia), permiso=permiso, **datos), IOS)

    def tocar():
        return gesto("toque", x=.5, y=.5)[1]["edicion"]

    for nombre, datos in [("../otro.pdf", b"pdf"), ("a.pdf", ""), ("a.pdf", b""), ("a.pdf", "ruta")]:
        assert gesto("archivo", edicion=tocar(), confirmado=True, nombre=nombre, contenido=datos, mime="")[0] == 409
    assert gesto("aplicar", edicion=tocar(), confirmado=True, valor="ruta")[0] == 409
    campo["campo"]["tipo"] = "text"
    assert gesto("archivo", edicion=tocar(), confirmado=True, nombre="a.pdf", contenido=b"pdf", mime="")[0] == 409


def test_acceso_caducado_y_cambio_de_documento(sesion, monkeypatch):
    c, chrome, ahora = sesion
    chrome.sensible = True
    c.broker.publicar("tarea", dict(id="nav-a", fase_web="acceso"))
    monkeypatch.setattr(cw, "cuenta_web", lambda *_: "guardada")
    monkeypatch.setattr(cw.Pestana, "acceder", lambda *_: pytest.fail("No se debe abrir pw"))
    _, foto = c.procesar("nav-a", "control", TOMAR, IOS)
    assert foto["privada"] and foto["acceso"] and not foto["jpeg"]
    assert "_pagina" not in foto and "_marco" not in foto
    assert foto["acceso"] not in json.dumps(c.broker.tareas())
    permiso = foto["permiso"]
    ahora[0] += 91
    datos = dict(tipo="acceder", permiso=permiso, seq=1, confirmado=True, sitio="example.org", acceso=foto["acceso"])
    assert c.procesar("nav-a", "entrada", datos, IOS)[0] == 409
    ver = dict(tipo="ver", permiso=permiso, seq=2)
    anterior = c.procesar("nav-a", "entrada", ver, IOS)[1]["acceso"]
    chrome.url = "https://example.org/otra"
    assert c.procesar("nav-a", "entrada", dict(ver, seq=3), IOS)[1]["acceso"] != anterior
    assert c.procesar("nav-a", "entrada", dict(datos, seq=4, acceso=anterior), IOS)[0] == 409


def test_sigue_tu_solo_en_pausa_y_mismo_iphone(sesion, tmp_path, monkeypatch):
    c, chrome, ahora = sesion
    avisos = []
    monkeypatch.setattr("lasecre.apns.avisar_naru", lambda *a: avisos.append(a))
    seguir = {"accion": "seguir_tu"}
    assert c.procesar("nav-a", "control", TOMAR, IOS)[0] == 200
    assert c.procesar("nav-a", "control", seguir, IOS)[0] == 409
    ahora[0] += 301
    c.caducar()
    c.caducar()
    assert len(avisos) == 1
    assert c.procesar("nav-a", "control", seguir, SimpleNamespace(id="otro", plataforma="ios"))[0] == 409
    assert c.procesar("nav-a", "control", seguir, IOS)[0] == 200
    assert c.procesar("nav-a", "control", seguir, IOS)[0] == 409
    assert chrome.gestos == 0 and not cw.reserva(tmp_path)
    assert Web(tmp_path).cerrar()["estado"] == "pagina_cambiada"


@pytest.mark.parametrize("reinicio", [False, True])
def test_abandono_para_y_libera_sin_repetir(sesion, tmp_path, reinicio):
    c, chrome, ahora = sesion
    c.procesar("nav-a", "control", TOMAR, IOS)
    c.timer.cancel()
    ahora[0] += 2000
    if reinicio:
        c = cw.ControlWeb(tmp_path, BrokerSSE(), Fotogramas(), reloj=lambda: ahora[0])
    else:
        c.caducar()
    assert not cw.reserva(tmp_path)
    assert c.broker.tareas()[-1]["estado"] == "parada"
    assert chrome.gestos == 0
    assert Web(tmp_path).cerrar()["estado"] == "pagina_cambiada"
    assert cw.esperar_devolucion(tmp_path, {"id": "nav-a"})["action"] == "block"


def test_sin_enlace_la_espera_tambien_tiene_limite(sesion, tmp_path, monkeypatch):
    c, _, ahora = sesion
    c.procesar("nav-a", "control", TOMAR, IOS)
    c.timer.cancel()
    monkeypatch.setattr(cw.time, "time", lambda: ahora[0] + 2500)
    assert cw.esperar_devolucion(tmp_path, {"id": "nav-a"})["action"] == "block"
    assert not cw.reserva(tmp_path)
    assert Web(tmp_path).cerrar()["estado"] == "pagina_cambiada"
