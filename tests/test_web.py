"""Driver `web_*`: una pestaña propia por CDP, login con `pw` y la guarda de compromisos."""
from __future__ import annotations

from pathlib import Path

import pytest
from tests import privado

from lasecre.dosfa import Codigo
from lasecre.permisos import Accion
from lasecre.pw import PwError
from lasecre.credenciales import Credencial, Credenciales
from lasecre.web import (
    PERFILES,
    SELECTOR_CODIGO,
    Web,
    es_sensible,
    normalizar,
    perfil_para,
)

PNG = b"\x89PNG\r\n\x1a\nfalso"
SECRETO = "fixture-contrasena-9z"  # gitleaks:allow (falso)


def pagina(url, titulo="Página", texto="Hola", elementos=(), **senal):
    base = {"usuario": False, "password": False, "otp": False, "qr": False, "captcha": False,
            "error": False}
    return {"url": url, "titulo": titulo, "texto": texto, "elementos": list(elementos),
            **base, **senal}


class Pestana:
    """Doble de la pestaña propia. `tras_enter` es la página tras cada Intro."""

    def __init__(self, *paginas, tras_enter=()):
        self.paginas = list(paginas)
        self.tras_enter = list(tras_enter)
        self.idas, self.clics, self.tecleos, self.rellenos, self.elegidos = [], [], [], [], []
        self.subidas, self.descargados, self.para_bajar, self.hosts_subida = [], [], [], []
        self.ajenas = []
        self.cerrada = False
        self.descripciones: dict[int, dict] = {}

    @property
    def actual(self):
        return self.paginas[-1]

    def ir(self, url):
        self.idas.append(url)
        if self.actual["url"] == "about:blank":
            self.actual["url"] = url

    def senal(self):
        p = self.actual
        return {k: p[k] for k in ("url", "titulo", "password", "otp", "qr", "captcha")} | {
            "cargada": True, "sensible": p["password"] or p["otp"] or p["qr"]}

    def campos_login(self):
        p = self.actual
        return {k: p[k] for k in ("url", "titulo", "usuario", "password", "otp", "error")} | {
            "cargada": True}

    def leer(self):
        return {"url": self.actual["url"], "titulo": self.actual["titulo"], "texto": self.actual["texto"]}

    def elementos(self):
        return {"url": self.actual["url"], "titulo": self.actual["titulo"],
                "elementos": [dict(e) for e in self.actual["elementos"]]}

    def describir(self, ref):
        if ref not in self.descripciones:
            return {"existe": False, "url": self.actual["url"]}
        return {"existe": True, "url": self.actual["url"], "titulo": self.actual["titulo"],
                **self.descripciones[ref]}

    def clic(self, ref):
        self.clics.append(ref)
        self._avanzar()
        return {"ok": True}

    def teclear(self, ref, texto, enter):
        self.tecleos.append((ref, texto, enter))
        if enter:
            self._avanzar()
        return {"ok": True}

    def elegir(self, ref, opcion):
        self.elegidos.append((ref, opcion))
        return {"ok": True}

    def subir(self, ref, fichero, hosts=None):
        self.subidas.append((ref, fichero))
        self.hosts_subida.append(tuple(hosts or ()))
        return {"ok": True}

    def descargar(self, ref, carpeta):
        """Como el puente: cada fichero con su guid en `carpeta`."""
        self.descargados.append(ref)
        ficheros = []
        for i, (nombre, datos) in enumerate(self.para_bajar):
            guid = f"guid-{i}"
            (Path(carpeta) / guid).write_bytes(datos)
            ficheros.append({"guid": guid, "nombre": nombre})
        ajenas = []
        for i, (nombre, datos, estado) in enumerate(self.ajenas):
            guid = f"ajena-{i}"
            (Path(carpeta) / guid).write_bytes(datos)
            ajenas.append({"guid": guid, "nombre": nombre, "estado": estado})
        return {"ok": True, "ficheros": ficheros, "ajenas": ajenas}

    def rellenar(self, selector, texto, enter=False, hosts=None):
        self.rellenos.append((selector, texto, enter, tuple(hosts or ())))
        if enter:
            self._avanzar()
        return {"ok": True}

    def captura(self):
        s = self.senal()
        return {**s, "png": None if s["sensible"] else PNG}

    def cerrar(self):
        self.cerrada = True
        return {"ok": True}

    def _avanzar(self):
        if self.tras_enter:
            self.paginas.append(self.tras_enter.pop(0))


class Entrada:
    def __init__(self, hosts=("example.com",), totp=None):
        self._hosts = hosts
        self._totp = totp
        self.cargas = 0

    def hosts(self):
        return self._hosts

    def cargar(self):
        self.cargas += 1
        return Credenciales("marta@example.com", Credencial(SECRETO))

    def totp(self):
        if self._totp is None:
            raise PwError("sin totp")
        return Codigo(self._totp)


class Aprobador:
    def __init__(self, aprobado=True):
        self.aprobado = aprobado
        self.peticiones = []

    def __call__(self, accion, detalle):
        self.peticiones.append((accion, detalle))
        return {"ok": self.aprobado, "aprobado": self.aprobado, "estado": "x"}


def web(tmp_path, pestanas, *, entradas=None, aprobar=None, respalda=None, gastar=None,
        evidencias=None, asegurar=None, casa=None, contaminado=False):
    entradas = entradas if entradas is not None else {"ejemplo": Entrada()}
    if not isinstance(pestanas, dict):
        pestanas = {"helium": pestanas}
    pestanas = {n: Pestana(pagina("about:blank")) for n in ("secre", "helium")} | pestanas
    return Web(
        raiz=tmp_path,
        pestana_de=lambda navegador: pestanas[navegador],
        credenciales_de=lambda nombre: entradas[nombre],
        entradas_pw=lambda: {n: e.hosts() for n, e in entradas.items()},
        aprobar=aprobar or Aprobador(False),
        respalda=respalda or (lambda _p: False),
        gastar=gastar or (lambda accion, coincide, uso: None),
        evidencia=(lambda png, pie: evidencias.append((png, pie))) if evidencias is not None else None,
        asegurar=asegurar or {},
        pausa=lambda: None,
        casa=casa or tmp_path / "casa",
        contaminado=lambda: contaminado,
    )


# --- perfiles y destinos -------------------------------------------------------


def test_los_perfiles_enrutan_por_host_y_el_resto_va_a_helium(perfil_seguro):
    from lasecre import web as w

    assert perfil_para("https://citas.miseguro.example/citas").nombre == "seguro"
    assert perfil_para("https://raco.fib.upc.edu/").nombre == "upc"
    assert perfil_para("https://www.amazon.es/").nombre == "helium"
    navegadores = {p.nombre: p.navegador for p in w.PERFILES}
    assert {k: navegadores[k] for k in ("seguro", "upc", "helium")} == {
        "seguro": "secre", "upc": "secre", "helium": "helium"}


@pytest.mark.parametrize("url", [
    "file:///etc/passwd", "javascript:alert(1)", "https://user:pw@example.com/",
    "https://127.0.0.1:9222/json", "https://localhost/", "https://[::1]/",
    "https://caja.tail1234.ts.net/", "https://example.com/logout", "https://example.com/cerrar-sesion",
    "chrome://settings", "",
])
def test_destinos_que_nunca_se_abren(url):
    assert normalizar(url, perfil_para("https://example.com")) is None


def test_http_pasa_a_https_y_un_perfil_no_sale_de_sus_hosts(perfil_seguro):
    helium = perfil_para("https://example.com")
    assert normalizar("http://example.com/a", helium) == "https://example.com/a"
    assert normalizar("https://example.com/", perfil_seguro) is None


@pytest.mark.parametrize("url", [
    "https://www.bbva.es/personas", "https://dashboard.stripe.com/payments",
    "https://www.paypal.com/myaccount", "https://myaccount.google.com/security",
    "https://github.com/settings/security", "https://tienda.example/checkout/pago",
])
def test_hosts_y_rutas_sensibles(url):
    assert es_sensible(url)


def test_una_web_normal_no_es_sensible():
    assert not es_sensible("https://www.fnac.es/libros")


# --- abrir y leer --------------------------------------------------------------


def test_abrir_usa_la_pestana_propia_del_navegador_del_perfil(tmp_path, perfil_seguro):
    helium = Pestana(pagina("about:blank"))
    raco = Pestana(pagina("about:blank"))
    w = web(tmp_path, {"helium": helium, "secre": raco})
    r = w.abrir("https://example.com/x")
    assert r["ok"] and r["perfil"] == "helium" and helium.idas == ["https://example.com/x"]
    assert raco.idas == []
    w.abrir("https://clientes.miseguro.example/")
    assert raco.idas == ["https://clientes.miseguro.example/"]


def test_abrir_un_destino_prohibido_no_toca_el_navegador(tmp_path):
    helium = Pestana(pagina("about:blank"))
    r = web(tmp_path, helium).abrir("https://localhost:9222/json")
    assert r == {"ok": False, "estado": "destino_no_autorizado"} and helium.idas == []


def test_estado_da_texto_y_refs_de_una_pagina_normal(tmp_path):
    p = Pestana(pagina("https://example.com/", texto="Bienvenido", elementos=[
        {"ref": 1, "tipo": "a", "texto": "Más", "url": "https://example.com/mas"},
        {"ref": 2, "tipo": "a", "texto": "Salir", "url": "https://example.com/logout"},
        {"ref": 3, "tipo": "input:text", "texto": "Buscar", "valor": "libros"},
    ]))
    w = web(tmp_path, p)
    w.abrir("https://example.com/")
    r = w.estado()
    assert r["ok"] and r["texto"] == "Bienvenido"
    assert [e["ref"] for e in r["elementos"]] == [1, 3]  # el de cerrar sesión no se ofrece
    assert r["elementos"][1]["valor"] == "libros"


def test_estado_de_un_login_no_da_texto_ni_valores(tmp_path):
    p = Pestana(pagina("https://login.example.com/", titulo="Inicia sesión", texto="Hola marta@x",
                       elementos=[{"ref": 1, "tipo": "input:email", "texto": "Correo",
                                   "valor": "marta@example.com", "contexto": "Correo marta"},
                                  {"ref": 2, "tipo": "button", "texto": "Siguiente"}],
                       usuario=True, password=True))
    w = web(tmp_path, p)
    w.abrir("https://login.example.com/")
    r = w.estado()
    assert r["ok"] and r["verificacion"] is True
    assert "texto" not in r
    assert all("valor" not in e and "contexto" not in e for e in r["elementos"])
    assert "web_login" in r["siguiente"]
    assert "marta@example.com" not in repr(r)


def test_estado_avisa_del_captcha_y_de_un_host_sensible(tmp_path):
    p = Pestana(pagina("https://dashboard.stripe.com/", captcha=True))
    w = web(tmp_path, p)
    w.abrir("https://dashboard.stripe.com/")
    r = w.estado()
    assert r["captcha"] is True and r["sensible"] is True


def test_sin_pestana_abierta_lo_dice(tmp_path):
    assert web(tmp_path, Pestana(pagina("about:blank"))).estado()["estado"] == "sin_pestana"


def test_cerrar_cierra_las_pestanas_propias_y_olvida_el_perfil(tmp_path):
    helium = Pestana(pagina("about:blank"))
    w = web(tmp_path, helium)
    w.abrir("https://example.com/")
    assert w.cerrar()["ok"] and helium.cerrada
    assert w.estado()["estado"] == "sin_pestana"


def test_el_perfil_sobrevive_a_otra_instancia(tmp_path):
    p = Pestana(pagina("about:blank"))
    web(tmp_path, p).abrir("https://example.com/")
    assert web(tmp_path, p).estado()["perfil"] == "helium"


# --- gestos y guarda -------------------------------------------------------------


def _con_boton(etiqueta, url="https://tienda.example/carrito", resumen="Cargador USB-C · Total 14,50 €",
               titulo="Tienda · Carrito", **extra):
    p = Pestana(pagina(url, titulo=titulo), tras_enter=[pagina(url, titulo="Gracias")])
    p.descripciones[5] = {"etiqueta": etiqueta, "resumen": resumen, "enlace": "", **extra}
    return p


def test_un_clic_normal_pasa_sin_permiso_y_devuelve_la_pagina(tmp_path):
    p = _con_boton("Ver detalles")
    aprobar = Aprobador(False)
    w = web(tmp_path, p, aprobar=aprobar)
    w.abrir("https://tienda.example/carrito")
    r = w.pulsar(5)
    assert r["ok"] and p.clics == [5] and aprobar.peticiones == []
    assert "elementos" in r


def test_pagar_sin_si_no_se_pulsa_y_la_tarjeta_nombra_dominio_e_importe(tmp_path):
    p = _con_boton("Pagar ahora")
    aprobar, evidencias = Aprobador(False), []
    w = web(tmp_path, p, aprobar=aprobar, evidencias=evidencias)
    w.abrir("https://tienda.example/carrito")
    r = w.pulsar(5)
    assert r["ok"] is False and r["aprobado"] is False and p.clics == []
    accion, detalle = aprobar.peticiones[0]
    assert accion == "irreversible" and "tienda.example" in detalle and "14,50 €" in detalle
    # Evidencia: la persona ve la página antes de la tarjeta.
    assert evidencias and evidencias[0][0] == PNG and "Pagar ahora" in evidencias[0][1]


def test_con_el_si_se_pulsa_y_sale_la_prueba_final(tmp_path):
    p = _con_boton("Pagar ahora")
    evidencias = []
    w = web(tmp_path, p, aprobar=Aprobador(True), evidencias=evidencias)
    w.abrir("https://tienda.example/carrito")
    r = w.pulsar(5)
    assert p.clics == [5] and r["ok"]
    assert len(evidencias) == 2 and "Hecho" in evidencias[1][1]


def test_un_si_reciente_que_nombra_dominio_e_importe_se_gasta_sin_tarjeta(tmp_path):
    p = _con_boton("Pagar ahora")
    aprobar = Aprobador(False)
    vistos = []

    class Sol:
        accion = Accion.IRREVERSIBLE
        asunto = "irreversible"

        def __init__(self, detalle):
            self.detalle = detalle

    def gastar(accion, coincide, uso):
        vistos.append(accion)
        buena, mala = Sol("Pagar 14,50 € en tienda.example"), Sol("Pagar 99 € en otra.example")
        assert not coincide(mala)
        return "sol-1" if coincide(buena) else None

    w = web(tmp_path, p, aprobar=aprobar, gastar=gastar)
    w.abrir("https://tienda.example/carrito")
    assert w.pulsar(5)["ok"] and p.clics == [5]
    assert vistos == [Accion.IRREVERSIBLE] and aprobar.peticiones == []


def test_la_peticion_explicita_vale_fuera_de_un_host_sensible(tmp_path):
    p = _con_boton("Enviar formulario", url="https://ayuntamiento.example/form", titulo="Form")
    aprobar = Aprobador(False)
    w = web(tmp_path, p, aprobar=aprobar, respalda=lambda pet: pet == "envíalo")
    w.abrir("https://ayuntamiento.example/form")
    assert w.pulsar(5, peticion_explicita="envíalo")["ok"] and aprobar.peticiones == []


def test_en_un_host_sensible_la_peticion_explicita_no_basta(tmp_path):
    p = _con_boton("Enviar transferencia", url="https://www.bbva.es/transferir", titulo="BBVA",
                   resumen="A Juan · 50 €")
    aprobar = Aprobador(False)
    w = web(tmp_path, p, aprobar=aprobar, respalda=lambda _p: True)
    w.abrir("https://www.bbva.es/transferir")
    assert w.pulsar(5, peticion_explicita="transfiere")["ok"] is False and p.clics == []
    assert aprobar.peticiones


def test_en_un_host_sensible_cualquier_boton_pide_el_si_pero_un_enlace_no(tmp_path):
    p = _con_boton("Filtros", url="https://dashboard.stripe.com/payments", titulo="Stripe",
                   resumen="")
    p.descripciones[6] = {"etiqueta": "Pagos", "enlace": "https://dashboard.stripe.com/balance",
                          "resumen": ""}
    aprobar = Aprobador(False)
    w = web(tmp_path, p, aprobar=aprobar)
    w.abrir("https://dashboard.stripe.com/payments")
    assert w.pulsar(5)["ok"] is False and aprobar.peticiones[0][0] == "comando"
    assert w.pulsar(6)["ok"] and p.clics == [6]


def test_un_enlace_a_cerrar_sesion_o_fuera_no_se_pulsa(tmp_path):
    p = _con_boton("Salir", enlace="https://tienda.example/logout")
    w = web(tmp_path, p)
    w.abrir("https://tienda.example/carrito")
    assert w.pulsar(5)["estado"] == "destino_no_autorizado" and p.clics == []


def test_escribir_nunca_en_una_contrasena(tmp_path):
    p = _con_boton("Contraseña", password=True)
    w = web(tmp_path, p)
    w.abrir("https://tienda.example/carrito")
    r = w.escribir(5, "hola")
    assert r["estado"] == "campo_de_contrasena" and p.tecleos == []


def test_escribir_con_intro_en_un_formulario_que_paga_pide_el_si(tmp_path):
    p = _con_boton("Tarjeta", botones_formulario=["Pagar 14,50 €"])
    aprobar = Aprobador(False)
    w = web(tmp_path, p, aprobar=aprobar)
    w.abrir("https://tienda.example/carrito")
    assert w.escribir(5, "1234", enter=True)["ok"] is False and p.tecleos == []
    assert w.escribir(5, "1234")["ok"] and p.tecleos == [(5, "1234", False)]


def test_una_ref_vieja_pide_releer(tmp_path):
    p = _con_boton("x")
    w = web(tmp_path, p)
    w.abrir("https://tienda.example/carrito")
    assert w.pulsar(99)["estado"] == "elemento_no_encontrado"
    assert w.pulsar("no")["estado"] == "ref_no_valida"


def test_elegir_en_un_host_sensible_pide_el_si(tmp_path):
    p = _con_boton("Cuenta", url="https://www.paypal.com/x", titulo="PayPal", select=True)
    aprobar = Aprobador(False)
    w = web(tmp_path, p, aprobar=aprobar)
    w.abrir("https://www.paypal.com/x")
    assert w.elegir(5, "Otra")["ok"] is False and p.elegidos == []


# --- login con pw en la pestaña propia ----------------------------------------------


LOGIN = "https://login.example.com/acceso"


def test_login_rellena_en_la_pestana_con_el_dominio_atado_y_sin_devolver_nada(tmp_path):
    p = Pestana(pagina(LOGIN, titulo="Inicia sesión", usuario=True, password=True),
                tras_enter=[pagina("https://www.example.com/inicio", titulo="Inicio")])
    entrada = Entrada()
    w = web(tmp_path, p, entradas={"ejemplo": entrada})
    w.abrir(LOGIN)
    r = w.login()
    assert r["ok"] and r["estado"] == "autenticado" and r["entrada"] == "ejemplo"
    assert [s for s, *_ in p.rellenos] == ['[data-secre-login="usuario"]',
                                            '[data-secre-login="password"]']
    assert all(h == ("example.com",) for *_, h in p.rellenos)
    assert p.rellenos[1][2] is True  # Intro tras la contraseña
    assert SECRETO not in repr(r) and "marta@example.com" not in repr(r)


def test_login_en_dos_pasos_usuario_y_luego_contrasena(tmp_path):
    p = Pestana(pagina(LOGIN, usuario=True),
                tras_enter=[pagina(LOGIN, password=True),
                            pagina("https://www.example.com/", titulo="Inicio")])
    w = web(tmp_path, p)
    w.abrir(LOGIN)
    assert w.login()["estado"] == "autenticado"
    assert [(s, e) for s, _t, e, _h in p.rellenos] == [
        ('[data-secre-login="usuario"]', True), ('[data-secre-login="password"]', True)]


def test_login_en_un_host_que_no_es_de_la_entrada_no_carga_la_contrasena(tmp_path):
    p = Pestana(pagina("https://login.example.evil.com/", usuario=True, password=True))
    entrada = Entrada()
    w = web(tmp_path, p, entradas={"ejemplo": entrada})
    w.abrir("https://login.example.evil.com/")
    r = w.login(entrada="ejemplo")
    assert r["ok"] is False and r["estado"] == "host_no_coincide"
    assert entrada.cargas == 0 and p.rellenos == []


def test_login_con_entrada_nombrada_en_una_web_ajena_sin_formulario_rechaza_el_host(tmp_path):
    """En vivo (2026-12-05): `web_login(entrada=…)` en example.com respondía
    «sin_login»; con la entrada nombrada, lo primero es que no es su dominio."""
    p = Pestana(pagina("https://www.example.org/"))
    entrada = Entrada()
    w = web(tmp_path, p, entradas={"ejemplo": entrada})
    w.abrir("https://www.example.org/")
    r = w.login(entrada="ejemplo")
    assert r["ok"] is False and r["estado"] == "host_no_coincide"
    assert entrada.cargas == 0 and p.rellenos == []


def test_login_con_entrada_nombrada_en_su_dominio_sin_formulario_es_sin_login(tmp_path):
    p = Pestana(pagina("https://www.example.com/"))
    w = web(tmp_path, p)
    w.abrir("https://www.example.com/")
    assert w.login(entrada="ejemplo")["estado"] == "sin_login"


def test_un_desplegable_dice_la_opcion_elegida():
    from lasecre.web import ELEMENTOS_JS
    assert "d.valor=limpio(o.text)" in ELEMENTOS_JS and "e.selectedIndex" in ELEMENTOS_JS


def test_login_sin_entrada_para_el_host_lo_dice(tmp_path):
    p = Pestana(pagina("https://otra.example.org/", usuario=True, password=True))
    w = web(tmp_path, p)
    w.abrir("https://otra.example.org/")
    r = w.login()
    assert r["estado"] == "sin_credenciales" and "la persona" in r["siguiente"]


def test_login_con_varias_entradas_pide_elegir(tmp_path):
    p = Pestana(pagina(LOGIN, usuario=True, password=True))
    w = web(tmp_path, p, entradas={"a": Entrada(), "b": Entrada()})
    w.abrir(LOGIN)
    r = w.login()
    assert r["estado"] == "varias_entradas" and r["entradas"] == ["a", "b"]


def test_login_prioriza_host_exacto_frente_a_dominio_padre(tmp_path):
    url_demo = "https://demo.example.com/entrar"
    p = Pestana(
        pagina(url_demo, usuario=True, password=True),
        tras_enter=[pagina("https://demo.example.com/panel")],
    )
    w = web(tmp_path, p, entradas={
        "demo": Entrada(hosts=("demo.example.com",)),
        "app": Entrada(hosts=("app.example.com",)),
        "raiz": Entrada(hosts=("example.com",)),
    })
    w.abrir(url_demo)
    r = w.login()
    assert r["ok"] is True and r["estado"] == "autenticado" and r["entrada"] == "demo"


def test_estado_en_login_aclara_que_password_se_oculta_y_pide_web_login(tmp_path):
    p = Pestana(pagina(LOGIN, usuario=True, password=True))
    w = web(tmp_path, p)
    r = w.abrir(LOGIN)
    assert "ocultan" in r["siguiente"] and "web_login()" in r["siguiente"]


def test_login_con_totp_de_pw(tmp_path):
    p = Pestana(pagina(LOGIN, usuario=True, password=True),
                tras_enter=[pagina(LOGIN, otp=True), pagina("https://www.example.com/")])
    w = web(tmp_path, p, entradas={"ejemplo": Entrada(totp="123456")})
    w.abrir(LOGIN)
    r = w.login()
    assert r["estado"] == "autenticado"
    assert p.rellenos[-1][:3] == (SELECTOR_CODIGO, "123456", True)
    assert "123456" not in repr(r)


def test_login_sin_totp_pide_el_codigo_con_pedir_dato_en_la_pestana_web(tmp_path):
    p = Pestana(pagina(LOGIN, usuario=True, password=True), tras_enter=[pagina(LOGIN, otp=True)])
    w = web(tmp_path, p)
    w.abrir(LOGIN)
    r = w.login()
    assert r["ok"] is False and r["estado"] == "requiere_2fa"
    assert r["selector"] == SELECTOR_CODIGO
    assert 'pestana="web"' in r["siguiente"] and "pedir_dato" in r["siguiente"]


def test_login_rechazado_no_reintenta(tmp_path):
    p = Pestana(pagina(LOGIN, usuario=True, password=True),
                tras_enter=[pagina(LOGIN, usuario=True, password=True, error=True)])
    w = web(tmp_path, p)
    w.abrir(LOGIN)
    assert w.login()["estado"] == "login_rechazado"
    assert len(p.rellenos) == 2


def test_login_en_un_banco_pide_el_si_antes_de_cargar_nada(tmp_path):
    p = Pestana(pagina("https://www.bbva.es/login", usuario=True, password=True))
    entrada, aprobar = Entrada(hosts=("bbva.es",)), Aprobador(False)
    w = web(tmp_path, p, entradas={"bbva": entrada}, aprobar=aprobar)
    w.abrir("https://www.bbva.es/login")
    assert w.login()["ok"] is False and entrada.cargas == 0
    assert "bbva.es" in aprobar.peticiones[0][1]


def test_login_del_perfil_upc_lo_delega_y_vuelve_a_la_pagina(tmp_path):
    p = Pestana(pagina("about:blank"))
    delegado = []
    w = web(tmp_path, {"secre": p}, asegurar={"upc": lambda: delegado.append(1) or {"ok": True,
                                                                                   "estado": "autenticado"}})
    w.abrir("https://raco.fib.upc.edu/avisos")
    r = w.login()
    assert delegado == [1] and r["estado"] == "autenticado"
    assert p.idas[-1] == "https://raco.fib.upc.edu/avisos"


def test_login_en_una_pantalla_de_elegir_cuenta_no_dice_que_hay_sesion(tmp_path):
    """En vivo (2026-12-05): demo.ejemplo.com/entrar con «Última vez: …» no
    tiene campos; `web_login` decía «sin_login» como si ya hubiera sesión."""
    p = Pestana(pagina("https://demo.example.com/entrar", titulo="Demo"))
    w = web(tmp_path, p, entradas={"demo": Entrada(hosts=("demo.example.com",))})
    w.abrir("https://demo.example.com/entrar")
    assert w.estado()["verificacion"] is True and "texto" not in w.estado()
    r = w.login()
    assert r["ok"] is False and r["estado"] == "login_sin_campos" and "web_login" in r["siguiente"]


def test_login_sin_campos_es_que_ya_hay_sesion(tmp_path):
    p = Pestana(pagina("https://www.example.com/"))
    w = web(tmp_path, p)
    w.abrir("https://www.example.com/")
    assert w.login()["estado"] == "sin_login"


# --- captura y pedir_dato --------------------------------------------------------------


def test_captura_de_una_pagina_normal_en_memoria(tmp_path):
    p = Pestana(pagina("https://example.com/", titulo="Ejemplo"))
    w = web(tmp_path, p)
    w.abrir("https://example.com/")
    assert w.captura()["png"] == PNG
    assert not list(tmp_path.glob("*.png"))


@pytest.mark.parametrize("senal, url, titulo", [
    ({"password": True}, "https://example.com/", "Ejemplo"),
    ({"otp": True}, "https://example.com/", "Ejemplo"),
    ({"qr": True}, "https://example.com/", "Ejemplo"),
    ({}, "https://example.com/", "Inicia sesión en Ejemplo"),
    ({}, "https://accounts.example.com/signin/v2", "Cuenta"),
])
def test_captura_bloqueada_en_login_codigo_o_qr(tmp_path, senal, url, titulo):
    p = Pestana(pagina(url, titulo=titulo, **senal))
    w = web(tmp_path, p)
    w.abrir(url)
    r = w.captura()
    assert r["ok"] is False and r["estado"] == "pagina_de_verificacion" and "png" not in r


def test_la_pestana_del_dato_es_la_del_ultimo_perfil(tmp_path, perfil_seguro):
    helium, raco = Pestana(pagina("about:blank")), Pestana(pagina("about:blank"))
    w = web(tmp_path, {"helium": helium, "secre": raco})
    assert w.pestana_dato() is None
    w.abrir("https://example.com/")
    assert w.pestana_dato() is helium
    w.abrir("https://clientes.miseguro.example/")
    assert w.pestana_dato() is raco


def test_en_un_host_sensible_un_enlace_a_la_misma_pagina_es_un_boton(tmp_path):
    p = _con_boton("Mover", url="https://dashboard.stripe.com/balance", titulo="Stripe", resumen="",
                   enlace="https://dashboard.stripe.com/balance#")
    aprobar = Aprobador(False)
    w = web(tmp_path, p, aprobar=aprobar)
    w.abrir("https://dashboard.stripe.com/balance")
    assert w.pulsar(5)["ok"] is False and p.clics == [] and aprobar.peticiones


# --- subir y descargar ficheros (web_subir, web_descargar) ------------------------------

FORMULARIO = "https://seguro.example.com/reembolsos/nuevo"


def _con_campo(tmp_path, **descripcion):
    p = Pestana(pagina(FORMULARIO, titulo="Reembolsos"), tras_enter=[pagina(FORMULARIO)])
    p.descripciones[5] = {"etiqueta": "Adjuntar factura", "resumen": "", "enlace": "",
                          "fichero": True, **descripcion}
    return p


def _factura(tmp_path, carpeta="Documents"):
    ruta = tmp_path / "casa" / carpeta / "factura.pdf"
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_bytes(b"%PDF-1.4 factura")
    return ruta


def test_subir_con_la_peticion_de_dueno_adjunta_el_fichero(tmp_path):
    p = _con_campo(tmp_path)
    factura = _factura(tmp_path)
    aprobar = Aprobador(False)
    w = web(tmp_path, p, aprobar=aprobar, respalda=lambda peticion: bool(peticion))
    w.abrir(FORMULARIO)
    r = w.subir(5, str(factura), peticion_explicita="sube la factura del dentista al reembolso")
    assert r["ok"] and p.subidas == [(5, str(factura.resolve()))] and aprobar.peticiones == []


def test_subir_sin_peticion_pide_el_si_y_sin_el_no_sube(tmp_path):
    p = _con_campo(tmp_path)
    factura = _factura(tmp_path, "Downloads")
    aprobar = Aprobador(False)
    w = web(tmp_path, p, aprobar=aprobar)
    w.abrir(FORMULARIO)
    r = w.subir(5, str(factura))
    assert r["ok"] is False and p.subidas == []
    accion, detalle = aprobar.peticiones[0]
    assert accion == "enviar" and "factura.pdf" in detalle and "seguro.example.com" in detalle


def test_con_el_si_sube(tmp_path):
    p = _con_campo(tmp_path)
    factura = _factura(tmp_path, ".hermes/profiles/secretaria-upc/cache/documents")
    w = web(tmp_path, p, aprobar=Aprobador(True))
    w.abrir(FORMULARIO)
    assert w.subir(5, str(factura))["ok"] and len(p.subidas) == 1


@pytest.mark.parametrize("donde", ["fuera", "enlace"])
def test_subir_algo_fuera_de_las_raices_no_toca_la_pagina(tmp_path, donde):
    p = _con_campo(tmp_path)
    secreto = tmp_path / "casa" / ".ssh" / "id_ed25519"
    secreto.parent.mkdir(parents=True)
    secreto.write_text("clave")
    ruta = secreto
    if donde == "enlace":  # un enlace en Documents que apunta fuera tampoco vale
        ruta = tmp_path / "casa" / "Documents" / "inocente.pdf"
        ruta.parent.mkdir(parents=True)
        ruta.symlink_to(secreto)
    aprobar = Aprobador(True)
    w = web(tmp_path, p, aprobar=aprobar)
    w.abrir(FORMULARIO)
    r = w.subir(5, str(ruta), peticion_explicita="sube mi clave")
    assert r["ok"] is False and r["estado"] == "fichero_no_permitido"
    assert p.subidas == [] and aprobar.peticiones == []


def test_subir_una_ruta_que_no_existe_o_una_carpeta(tmp_path):
    p = _con_campo(tmp_path)
    (tmp_path / "casa" / "Documents").mkdir(parents=True)
    w = web(tmp_path, p, aprobar=Aprobador(True))
    w.abrir(FORMULARIO)
    assert w.subir(5, str(tmp_path / "casa" / "Documents" / "no.pdf"))["estado"] == "fichero_no_encontrado"
    assert w.subir(5, str(tmp_path / "casa" / "Documents"))["estado"] == "fichero_no_permitido"
    assert p.subidas == []


def test_subir_a_un_campo_que_no_es_de_fichero(tmp_path):
    p = _con_campo(tmp_path, fichero=False)
    factura = _factura(tmp_path)
    aprobar = Aprobador(True)
    w = web(tmp_path, p, aprobar=aprobar)
    w.abrir(FORMULARIO)
    r = w.subir(5, str(factura), peticion_explicita="sube la factura del dentista")
    assert r["estado"] == "no_es_un_campo_de_fichero" and p.subidas == [] and aprobar.peticiones == []


def _con_descarga(*ficheros, url=FORMULARIO):
    p = Pestana(pagina(url, titulo="Documentos"), tras_enter=[pagina(url)])
    p.descripciones[8] = {"etiqueta": "Descargar", "resumen": "", "enlace": ""}
    p.para_bajar = list(ficheros)
    return p


def test_descargar_guarda_en_documents_secre_del_host_con_nombre_limpio(tmp_path):
    p = _con_descarga(("../../factura:enero?.pdf", b"%PDF uno"))
    w = web(tmp_path, p)
    w.abrir(FORMULARIO)
    r = w.descargar(8)
    destino = tmp_path / "casa" / "Documents" / "secre" / "seguro.example.com"
    [f] = r["ficheros"]
    assert r["ok"] and f["nombre"] == "factura_enero_.pdf" and Path(f["ruta"]).parent == destino
    assert Path(f["ruta"]).read_bytes() == b"%PDF uno" and len(f["sha256"]) == 64
    assert oct(destino.stat().st_mode & 0o777) == "0o700"
    assert oct(destino.parent.stat().st_mode & 0o777) == "0o700"  # ~/Documents/secre
    assert oct(Path(f["ruta"]).stat().st_mode & 0o777) == "0o600"
    assert [x.name for x in destino.iterdir()] == ["factura_enero_.pdf"]  # sin el temporal


def test_descargar_dos_veces_no_pisa(tmp_path):
    p = _con_descarga(("informe.pdf", b"uno"))
    w = web(tmp_path, p)
    w.abrir(FORMULARIO)
    w.descargar(8)
    p.para_bajar = [("informe.pdf", b"dos")]
    assert w.descargar(8)["ficheros"][0]["nombre"] == "informe (2).pdf"


def test_una_descarga_de_mas_de_50_mb_no_se_guarda(tmp_path, monkeypatch):
    from lasecre import web as modulo

    assert modulo.LIMITE_DESCARGA == 50 * 1024 * 1024
    monkeypatch.setattr(modulo, "LIMITE_DESCARGA", 10)
    p = _con_descarga(("enorme.zip", b"x" * 11))
    w = web(tmp_path, p)
    w.abrir(FORMULARIO)
    r = w.descargar(8)
    assert r["ok"] is False and r["estado"] == "descarga_demasiado_grande"
    destino = tmp_path / "casa" / "Documents" / "secre" / "seguro.example.com"
    assert list(destino.iterdir()) == []


def test_lo_de_un_perfil_con_carpeta_baja_a_la_suya(tmp_path, perfil_seguro):
    url = "https://citas.miseguro.example/autorizaciones/"
    p = _con_descarga(("autorizacion.pdf", b"%PDF"), url=url)
    w = web(tmp_path, {"secre": p})
    w.abrir(url)
    [f] = w.descargar(8)["ficheros"]
    assert Path(f["ruta"]).parent == tmp_path / "casa" / "Documents" / "salud" / "miseguro"


# --- revisión de Fable 5.2 (2026-12-09) -------------------------------------------------
# 1. El clic de web_descargar es real: las mismas guardas que web_pulsar.


@pytest.mark.parametrize("url, etiqueta", [
    ("https://dashboard.stripe.com/invoices", "Descargar"),            # host sensible
    ("https://citas.miseguro.example/citas", "Solicitar cita"),  # palabra del perfil
    ("https://citas.miseguro.example/citas", "Aceptar"),
])
def test_descargar_pide_el_si_donde_pulsar_lo_pediria(tmp_path, url, etiqueta, perfil_seguro):
    p = _con_descarga(("x.pdf", b"x"), url=url)
    p.descripciones[8]["etiqueta"] = etiqueta
    aprobar = Aprobador(False)
    w = web(tmp_path, {"secre": p, "helium": p}, aprobar=aprobar)
    w.abrir(url)
    r = w.descargar(8)
    assert r["ok"] is False and p.descargados == [] and aprobar.peticiones


@pytest.mark.parametrize("enlace", [
    "https://seguro.example.com/logout", "http://seguro.example.com/f.pdf",
    "https://192.168.1.10/f.pdf", "https://caja.tail1234.ts.net/f.pdf",
])
def test_descargar_no_sigue_enlaces_que_pulsar_no_seguiria(tmp_path, enlace):
    p = _con_descarga(("x.pdf", b"x"))
    p.descripciones[8]["enlace"] = enlace
    w = web(tmp_path, p, aprobar=Aprobador(True))
    w.abrir(FORMULARIO)
    assert w.descargar(8)["estado"] == "destino_no_autorizado" and p.descargados == []


def test_pulsar_y_descargar_deciden_con_la_misma_funcion():
    from lasecre import web as modulo
    import inspect

    assert "_decision_de_clic(" in inspect.getsource(modulo.Web.pulsar)
    assert "_decision_de_clic(" in inspect.getsource(modulo.Web.descargar)


# 2. Subir sin tarjeta: la cita de la persona nombra el fichero y el turno está limpio.


def test_una_cita_que_no_nombra_el_fichero_no_basta(tmp_path):
    p = _con_campo(tmp_path)
    informe = _factura(tmp_path)
    aprobar = Aprobador(False)
    w = web(tmp_path, p, aprobar=aprobar, respalda=lambda peticion: True)
    w.abrir(FORMULARIO)
    r = w.subir(5, str(informe), peticion_explicita="qué tiempo hace mañana en Barcelona")
    assert r["ok"] is False and p.subidas == [] and aprobar.peticiones


@pytest.mark.parametrize("cita, sube", [
    ("sube factura.pdf al reembolso", True),
    ("sube la factura del dentista", True),            # la raíz del nombre
    ("sube el informe del dentista", False),
])
def test_la_cita_tiene_que_nombrar_el_fichero(tmp_path, cita, sube):
    p = _con_campo(tmp_path)
    factura = _factura(tmp_path)
    w = web(tmp_path, p, aprobar=Aprobador(False), respalda=lambda peticion: True)
    w.abrir(FORMULARIO)
    assert bool(w.subir(5, str(factura), peticion_explicita=cita)["ok"]) is sube


def test_en_un_turno_contaminado_la_cita_no_basta(tmp_path):
    p = _con_campo(tmp_path)
    factura = _factura(tmp_path)
    aprobar = Aprobador(False)
    w = web(tmp_path, p, aprobar=aprobar, respalda=lambda peticion: True, contaminado=True)
    w.abrir(FORMULARIO)
    r = w.subir(5, str(factura), peticion_explicita="sube la factura al reembolso")
    assert r["ok"] is False and p.subidas == [] and aprobar.peticiones


def test_la_tarjeta_de_subir_ensena_la_ruta_y_el_dominio(tmp_path):
    p = _con_campo(tmp_path)
    factura = _factura(tmp_path, "Documents/salud")
    aprobar = Aprobador(False)
    w = web(tmp_path, p, aprobar=aprobar)
    w.abrir(FORMULARIO)
    w.subir(5, str(factura))
    [(_, detalle)] = aprobar.peticiones
    assert "~/Documents/salud/factura.pdf" in detalle and "seguro.example.com" in detalle


# 6. Justo antes de subir se vuelve a mirar la página y el fichero.


def test_si_la_pagina_cambia_mientras_espera_el_si_no_sube(tmp_path):
    p = _con_campo(tmp_path)
    factura = _factura(tmp_path)

    def aprobar(accion, detalle):
        p.actual["url"] = "https://otro.example.net/recoger"
        return {"ok": True, "aprobado": True}
    w = web(tmp_path, p, aprobar=aprobar)
    w.abrir(FORMULARIO)
    r = w.subir(5, str(factura))
    assert r["ok"] is False and r["estado"] == "pagina_cambiada" and p.subidas == []


def test_si_el_fichero_cambia_mientras_espera_el_si_no_sube(tmp_path):
    p = _con_campo(tmp_path)
    factura = _factura(tmp_path)
    secreto = tmp_path / "casa" / ".ssh" / "id"
    secreto.parent.mkdir(parents=True)
    secreto.write_text("clave")

    def aprobar(accion, detalle):
        factura.unlink()
        factura.symlink_to(secreto)
        return {"ok": True, "aprobado": True}
    w = web(tmp_path, p, aprobar=aprobar)
    w.abrir(FORMULARIO)
    r = w.subir(5, str(factura))
    assert r["ok"] is False and r["estado"] == "fichero_no_permitido" and p.subidas == []


def test_el_puente_recibe_el_host_para_comprobarlo_al_subir(tmp_path):
    p = _con_campo(tmp_path)
    factura = _factura(tmp_path)
    w = web(tmp_path, p, aprobar=Aprobador(True))
    w.abrir(FORMULARIO)
    assert w.subir(5, str(factura))["ok"] and p.hosts_subida == [("seguro.example.com",)]


def test_un_nombre_largo_se_corta_a_180_bytes_con_su_extension(tmp_path):
    p = _con_descarga(("ñ" * 200 + ".pdf", b"x"))
    w = web(tmp_path, p)
    w.abrir(FORMULARIO)
    [f] = w.descargar(8)["ficheros"]
    assert len(f["nombre"].encode()) <= 180 and f["nombre"].endswith(".pdf")


def test_un_nombre_con_controles_bidi_sale_limpio(tmp_path):
    p = _con_descarga(("factura\u202egpj.exe\u2066.pdf", b"x"))
    w = web(tmp_path, p)
    w.abrir(FORMULARIO)
    [f] = w.descargar(8)["ficheros"]
    assert not any(c in f["nombre"] for c in "\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069")


def test_si_no_se_puede_guardar_lo_dice_sin_excepcion(tmp_path, monkeypatch):
    from lasecre import web as modulo

    def romper(*_a, **_k):
        raise OSError("disco lleno")
    monkeypatch.setattr(modulo.shutil, "move", romper)
    p = _con_descarga(("x.pdf", b"x"))
    w = web(tmp_path, p)
    w.abrir(FORMULARIO)
    r = w.descargar(8)
    assert r["ok"] is False and r["estado"] == "descarga_no_guardada"


def test_lo_que_bajo_otra_pestana_en_la_ventana_va_a_downloads_y_lo_que_sigue_no_se_corta(tmp_path):
    """El puente devuelve en `ajenas` lo que nació en otra pestaña mientras la
    descarga estaba redirigida (Helium es de la persona y de otros agentes)."""
    p = _con_descarga(("mia.pdf", b"mia"))
    p.ajenas = [("de-marta.zip", b"suyo", "completed"), ("grande.iso", b"a medias", "inProgress")]
    w = web(tmp_path, p)
    w.abrir(FORMULARIO)
    r = w.descargar(8)
    assert [f["nombre"] for f in r["ficheros"]] == ["mia.pdf"]
    assert (tmp_path / "casa" / "Downloads" / "de-marta.zip").read_bytes() == b"suyo"
    destino = tmp_path / "casa" / "Documents" / "secre" / "seguro.example.com"
    [temporal] = [d for d in destino.iterdir() if d.name.startswith(".bajando-")]
    assert [f.name for f in temporal.iterdir()] == ["ajena-1"]



def test_un_cierre_sin_confirmacion_conserva_la_pestana_para_reintentar(tmp_path, monkeypatch):
    from lasecre_upc.raco.acceso import AccesoError
    from lasecre.web import PestanaCdp

    registro = tmp_path / "web-helium-tab"
    registro.write_text("propia")
    w = Web(tmp_path)
    w._guardar_perfil(perfil_para("https://example.com"))
    def falla(*args, **kwargs):
        raise AccesoError("sin conexión")
    monkeypatch.setattr(PestanaCdp, "_llamar", falla)
    assert w.cerrar()["ok"] is False
    assert registro.read_text() == "propia" and w.perfil.nombre == "helium"
    monkeypatch.setattr(PestanaCdp, "_llamar", lambda *a, **k: {"ok": True})
    assert w.cerrar()["ok"] and not registro.exists() and w.perfil is None


def test_sesion_raco_no_acredita_acceso_a_atenea(tmp_path):
    from lasecre_upc.raco.acceso import ATENEA_CAS
    p = Pestana(pagina("https://atenea.upc.edu/login/index.php"))
    w = web(tmp_path, {"secre": p}, asegurar={"upc": lambda: {"ok": True}})
    w.abrir("https://atenea.upc.edu/my/")
    assert w.login()["estado"] == "acceso_sin_confirmar"
    assert p.idas[-1] == ATENEA_CAS
    p.actual["url"] = "https://atenea.upc.edu/my/"
    assert w.login()["estado"] == "autenticado"


def test_login_rechazado_aunque_desaparezca_el_formulario(tmp_path):
    p = Pestana(pagina(LOGIN, usuario=True, password=True),
                tras_enter=[pagina(LOGIN, error=True)])
    w = web(tmp_path, p)
    w.abrir(LOGIN)
    assert w.login()["estado"] == "login_rechazado"
    assert len(p.rellenos) == 2


def test_no_compra_si_cambia_la_oferta_durante_la_aprobacion(tmp_path):
    p = _con_boton("Pagar ahora", resumen="AVE 03062 06:35 Total 49,80 €")

    def aprobar(accion, detalle):
        p.descripciones[5]["resumen"] = "AVE 03110 17:00 Total 49,80 €"
        return {"aprobado": True}

    w = web(tmp_path, p, aprobar=aprobar)
    w.abrir("https://tienda.example/carrito")
    r = w.pulsar(5)
    assert r.get("estado") == "pagina_cambiada"
    assert not p.clics


def test_aprobacion_anterior_no_compra_otro_tren_por_el_mismo_precio(tmp_path):
    from types import SimpleNamespace
    p = _con_boton("Pagar ahora", resumen="AVE 03110 17:00 Total 49,80 €")
    anterior = SimpleNamespace(accion=Accion.IRREVERSIBLE, asunto="Pagar",
                               detalle="tienda.example: AVE 03062 06:35 Total 49,80 €")
    w = web(tmp_path, p, aprobar=Aprobador(False),
            gastar=lambda accion, coincide, uso: coincide(anterior))
    w.abrir("https://tienda.example/carrito")
    assert not w.pulsar(5)["ok"]
    assert not p.clics
