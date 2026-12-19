"""La secre lee y descarga todo lo académico que la persona ve con su cuenta.

Racó entero, Atenea, las webs de la UPC (Aprèn, UPCommons) y las Google
Sites/Drive de asignaturas con la cuenta de la UPC. Siguen fuera: lo que no es
https, URLs con usuario o contraseña, dominios ajenos y los GET que cambian
estado (logout, entregar, acciones de Moodle con sesskey).
"""

import base64
import hashlib
import json

import pytest

from lasecre.dosfa import Codigo
from lasecre_upc.raco.acceso import AccesoRaco, HeliumMac
from lasecre.credenciales import Credencial, Credenciales
from lasecre_upc.raco import destinos
from lasecre_upc.raco.descargas import DescargaError, guardar, nombre_de, url_de_descarga


# --- lista blanca -----------------------------------------------------------

PERMITIDAS = [
    "https://raco.fib.upc.edu/documentacio-examens/llista.jsp?espai=270420",
    "https://raco.fib.upc.edu/documentacio-examens/llista.jsp?espai=270420&curs=2026&quad=1&assig=APRNS-GIA",
    "https://raco.fib.upc.edu/forum/viewCategory/listByEspaiID/270420.page",
    "https://raco.fib.upc.edu/home/assignatura?espai=270420",
    "https://atenea.upc.edu/course/view.php?id=106740",
    "https://atenea.upc.edu/mod/resource/view.php?id=5498635",
    "https://apren.upc.edu/ca/assignatures/270420",
    "https://upcommons.upc.edu/handle/2117/462983",
    "https://hdl.handle.net/2117/462983",
    "https://sites.google.com/upc.edu/aprns",
    "https://drive.google.com/file/d/abc123/view",
    "https://docs.google.com/document/d/abc123/edit",
    "https://drive.usercontent.google.com/download?id=abc123",
    "https://accounts.google.com/v3/signin/identifier",
    "https://login.upc.edu/realms/upc/protocol/openid-connect/auth",
]

RECHAZADAS = [
    "http://raco.fib.upc.edu.evil.test/home/portada",
    "https://raco.fib.upc.edu.evil.test/home/portada",
    "https://evilupc.edu/",
    "https://upc.edu.evil.com/",
    "https://marta:clave@raco.fib.upc.edu/home/portada",
    "javascript:alert(1)",
    "file:///etc/passwd",
    "https://example.com/",
    "https://myaccount.google.com/security",
    "https://mail.google.com/mail/u/0/",
    "https://raco.fib.upc.edu/logout",
    "https://accounts.google.com/Logout",
    "https://raco.fib.upc.edu/practiques/entregar.jsp?espai=270424",
    "https://raco.fib.upc.edu/servlet/Idioma.CambioIdioma?idioma=es",
    "https://atenea.upc.edu/local/accessibility/resetall.php?returnurl=x&sesskey=abc",
    "https://atenea.upc.edu/login/logout.php?sesskey=abc",
    # Un Google Form se envía con un GET a formResponse.
    "https://docs.google.com/forms/d/e/1FAIpQLSf/formResponse?entry.1=x&submit=Submit",
]


@pytest.mark.parametrize("url", PERMITIDAS)
def test_destinos_academicos_permitidos(url):
    assert destinos.normalizar(url) == url


@pytest.mark.parametrize("url", RECHAZADAS)
def test_destinos_fuera_de_la_lista_o_que_cambian_estado(url):
    assert destinos.normalizar(url) is None


def test_un_enlace_http_de_la_upc_se_abre_por_https():
    assert destinos.normalizar("http://examens.upc.edu/curs/270420/1433") == "https://examens.upc.edu/curs/270420/1433"


def test_un_enlace_http_ajeno_sigue_fuera():
    assert destinos.normalizar("http://example.com/") is None


def test_redacta_tokens_de_la_query_y_conserva_el_resto():
    url = "https://upcommons.upc.edu/server/api/core/bitstreams/x/content?authentication-token=eyJ.secreto&lang=ca"
    redactada = destinos.redactar(url)
    assert "eyJ.secreto" not in redactada
    assert "lang=ca" in redactada
    assert destinos.redactar("https://atenea.upc.edu/x.php?id=3&sesskey=abc") == "https://atenea.upc.edu/x.php?id=3"
    assert destinos.redactar("https://upcommons.upc.edu/entities/publication/x?__goaway_challenge=meta-refresh&__goaway_id=1") == "https://upcommons.upc.edu/entities/publication/x"


# --- navegar ------------------------------------------------------------------

def test_navegar_abre_documentacio_examens_del_raco(tmp_path, monkeypatch):
    monkeypatch.setattr("lasecre_upc.raco.acceso.time.sleep", lambda _: None)

    class Pagina(HeliumMac):
        def js(self, script):
            return {"ok": True}

        def leer(self):
            return {"ok": True, "titulo": "Exàmens - Racó de la FIB"}

    resultado = Pagina(tmp_path).navegar("https://raco.fib.upc.edu/documentacio-examens/llista.jsp?espai=270420")
    assert resultado["ok"] is True


class Login:
    def __init__(self):
        self.cargas = 0

    def cargar(self):
        self.cargas += 1
        return Credenciales("marta", Credencial("fixture-password"))


class Totp:
    def codigo(self):
        return Codigo("314159")


class Navegador:
    """Una pestaña falsa que recorre una lista de estados."""

    def __init__(self, *estados, pagina=None):
        self.estados = list(estados)
        self.visitas = []
        self.acciones = []
        self.pagina = pagina or {"ok": True, "titulo": "Página", "texto": "contenido"}
        self.tab = "fake"

    def abrir(self):
        pass

    def ir(self, url):
        self.visitas.append(url)

    def estado(self):
        return self.estados.pop(0) if len(self.estados) > 1 else self.estados[0]

    def leer(self):
        return dict(self.pagina, url=self.estados[0]["url"])

    def introducir_login(self, datos):
        assert datos.password.revelar() == "fixture-password"
        self.acciones.append("login")

    def introducir_otp(self, codigo):
        self.acciones.append("otp")

    def introducir_cuenta_google(self, correo):
        self.acciones.append(("google", correo))

    def confirmar_cuenta_google(self):
        self.acciones.append("confirmar")


def acceso(navegador, login=None):
    return AccesoRaco(navegador, login or Login(), Totp(), pausa=lambda: None, cuenta_google="marta@uni.example")


def test_navegar_a_atenea_sin_sesion_pasa_por_el_cas_de_la_upc():
    navegador = Navegador(
        {"url": "https://atenea.upc.edu/login/index.php"},
        {"url": "https://login.upc.edu/realms/upc/protocol/openid-connect/auth", "password": True},
        {"url": "https://login.upc.edu/realms/upc/login-actions/authenticate", "otp": True},
        {"url": "https://atenea.upc.edu/course/view.php"},
    )
    resultado = acceso(navegador).navegar("https://atenea.upc.edu/course/view.php?id=106740")
    assert resultado["ok"] is True
    assert navegador.visitas[0] == "https://atenea.upc.edu/course/view.php?id=106740"
    assert "https://atenea.upc.edu/login/index.php?authCAS=CAS" in navegador.visitas
    assert navegador.acciones == ["login", "otp"]
    assert "314159" not in json.dumps(resultado)


def test_navegar_a_google_sites_inicia_sesion_con_la_cuenta_upc():
    navegador = Navegador(
        {"url": "https://accounts.google.com/v3/signin/identifier", "google_cuenta": True},
        {"url": "https://accounts.google.com/speedbump/samlconfirmaccount", "google_confirmar": True},
        {"url": "https://login.upc.edu/realms/upc/protocol/saml", "password": True},
        {"url": "https://sites.google.com/upc.edu/aprns"},
    )
    resultado = acceso(navegador).navegar("https://sites.google.com/upc.edu/aprns")
    assert resultado["ok"] is True
    assert navegador.acciones == [("google", "marta@uni.example"), "confirmar", "login"]


def test_google_pide_algo_que_solo_puede_hacer_marta():
    navegador = Navegador(
        {"url": "https://accounts.google.com/v3/signin/identifier", "google_cuenta": True},
        {"url": "https://accounts.google.com/v3/signin/challenge/dp", "titulo": "Verify it's you"},
    )
    resultado = acceso(navegador).navegar("https://sites.google.com/upc.edu/aprns")
    assert resultado["ok"] is False
    assert resultado["estado"] == "google_requiere_intervencion"
    assert resultado["paso"] == "/v3/signin/challenge/dp"
    assert navegador.acciones == [("google", "marta@uni.example")]


def test_una_pagina_sin_login_no_carga_credenciales():
    login = Login()
    navegador = Navegador({"url": "https://raco.fib.upc.edu/documentacio-examens/llista.jsp"})
    resultado = acceso(navegador, login).navegar("https://raco.fib.upc.edu/documentacio-examens/llista.jsp?espai=270420")
    assert resultado["ok"] is True
    assert login.cargas == 0


def test_una_redireccion_fuera_de_la_lista_no_devuelve_contenido():
    navegador = Navegador({"url": "https://evil.example/phish"})
    resultado = acceso(navegador).navegar("https://raco.fib.upc.edu/home/portada")
    assert resultado == {"ok": False, "estado": "redirigido_fuera_de_la_lista", "host": "evil.example"}


def test_un_dominio_parecido_al_sso_no_recibe_credenciales():
    navegador = Navegador({"url": "https://login.upc.edu.evil.test/realms/upc/auth", "password": True})
    resultado = acceso(navegador).navegar("https://atenea.upc.edu/my/")
    assert resultado["ok"] is False
    assert navegador.acciones == []


def test_navegar_rechaza_sin_tocar_el_navegador():
    navegador = Navegador({"url": "about:blank"})
    resultado = acceso(navegador).navegar("https://example.com/")
    assert resultado == {"ok": False, "estado": "destino_no_autorizado"}
    assert navegador.visitas == []


# --- leer ---------------------------------------------------------------------

class PaginaLeida(HeliumMac):
    def __init__(self, raiz, datos):
        super().__init__(raiz)
        self.datos = datos

    def js(self, script):
        return dict(self.datos)


def test_leer_redacta_tokens_en_url_y_enlaces(tmp_path):
    pagina = PaginaLeida(tmp_path, {
        "ok": True,
        "url": "https://atenea.upc.edu/course/view.php?id=1&sesskey=abc",
        "titulo": "Curs",
        "texto": "hola",
        "enlaces": [{"texto": "Reinicia", "url": "https://atenea.upc.edu/r.php?sesskey=abc&x=1"}],
    })
    resultado = pagina.leer()
    assert resultado["ok"] is True
    assert "sesskey" not in json.dumps(resultado)
    assert resultado["url"] == "https://atenea.upc.edu/course/view.php?id=1"


@pytest.mark.parametrize("url", [
    "https://login.upc.edu/realms/upc/login-actions/authenticate",
    "https://accounts.google.com/v3/signin/challenge/totp",
    "https://example.com/",
])
def test_leer_no_devuelve_paginas_de_login_ni_ajenas(tmp_path, url):
    pagina = PaginaLeida(tmp_path, {"ok": True, "url": url, "titulo": "x", "texto": "secreto", "enlaces": []})
    resultado = pagina.leer()
    assert resultado["ok"] is False
    assert "secreto" not in json.dumps(resultado)


# --- descargas ----------------------------------------------------------------

def test_nombre_sale_de_content_disposition_o_de_la_url():
    assert nombre_de('inline;filename="32281.pdf"', "https://x.upc.edu/a", "application/pdf") == "32281.pdf"
    assert nombre_de("attachment; filename*=UTF-8''Examen%20final%202025.pdf", "https://x/a", "application/pdf") == "Examen final 2025.pdf"
    assert nombre_de("", "https://atenea.upc.edu/pluginfile.php/1/mod_resource/content/2/Tema%201.pdf", "application/pdf") == "Tema 1.pdf"
    assert nombre_de("", "https://x.upc.edu/descarga", "application/pdf") == "descarga.pdf"
    assert nombre_de('attachment; filename="../../.bashrc"', "https://x/a", "text/plain") == "bashrc.txt"


def test_url_de_descarga_de_drive_y_docs():
    assert url_de_descarga("https://drive.google.com/file/d/AbC_1-2/view?usp=sharing") == "https://drive.google.com/uc?export=download&id=AbC_1-2"
    assert url_de_descarga("https://docs.google.com/document/d/XyZ/edit") == "https://docs.google.com/document/d/XyZ/export?format=pdf"
    assert url_de_descarga("https://docs.google.com/presentation/d/XyZ/edit#slide=id.p") == "https://docs.google.com/presentation/d/XyZ/export/pdf"
    assert url_de_descarga("https://raco.fib.upc.edu/a.pdf") == "https://raco.fib.upc.edu/a.pdf"


def test_guardar_escribe_dentro_de_upc_sin_pisar(tmp_path):
    primero = guardar(b"%PDF-uno", "examen.pdf", tmp_path, "Q5/APRNS/examens/finals")
    assert primero == tmp_path / "Q5/APRNS/examens/finals/examen.pdf"
    assert guardar(b"%PDF-uno", "examen.pdf", tmp_path, "Q5/APRNS/examens/finals") == primero
    segundo = guardar(b"%PDF-dos", "examen.pdf", tmp_path, "Q5/APRNS/examens/finals")
    assert segundo.name == "examen (2).pdf"
    assert primero.read_bytes() == b"%PDF-uno"


@pytest.mark.parametrize("carpeta", ["../fuera", "/etc", "Q5/../../fuera", ".git", "Q5/.ocultos"])
def test_guardar_no_sale_de_upc(tmp_path, carpeta):
    with pytest.raises(DescargaError):
        guardar(b"x", "a.pdf", tmp_path / "upc", carpeta)


class NavegadorDescarga(Navegador):
    def __init__(self, *respuestas, estados=None):
        super().__init__(*(estados or [{"url": "https://raco.fib.upc.edu/home/portada"}]))
        self.respuestas = list(respuestas)
        self.pedidas = []

    def descargar(self, url, permitidos):
        self.pedidas.append(url)
        assert ".upc.edu" in permitidos["sufijos"]
        return self.respuestas.pop(0)


def pdf(datos=b"%PDF-1.6 examen", url="https://upcommons.upc.edu/server/api/core/bitstreams/x/content?authentication-token=eyJ.secreto"):
    return {"ok": True, "url": url, "tipo": "application/pdf",
            "disposicion": 'inline;filename="32281.pdf"', "datos": base64.b64encode(datos).decode()}


def test_descargar_guarda_el_pdf_y_no_devuelve_tokens(tmp_path):
    navegador = NavegadorDescarga(pdf())
    resultado = acceso(navegador).descargar(
        "https://upcommons.upc.edu/bitstreams/x/download", tmp_path, "Q5/APRNS/examens/finals")
    assert resultado["ok"] is True
    assert resultado["ruta"] == "Q5/APRNS/examens/finals/32281.pdf"
    assert resultado["sha256"] == hashlib.sha256(b"%PDF-1.6 examen").hexdigest()
    assert (tmp_path / resultado["ruta"]).read_bytes() == b"%PDF-1.6 examen"
    assert "eyJ.secreto" not in json.dumps(resultado)


def test_descargar_por_defecto_va_a_descargas_por_host(tmp_path):
    navegador = NavegadorDescarga(pdf())
    resultado = acceso(navegador).descargar("https://upcommons.upc.edu/bitstreams/x/download", tmp_path)
    assert resultado["ruta"] == "_descargas/upcommons.upc.edu/32281.pdf"


def test_descargar_inicia_sesion_si_acaba_en_login_y_reintenta(tmp_path):
    navegador = NavegadorDescarga(
        {"ok": False, "estado": "no_es_un_fichero", "url": "https://atenea.upc.edu/login/index.php"},
        pdf(url="https://atenea.upc.edu/pluginfile.php/1/a.pdf"),
        estados=[
            {"url": "https://atenea.upc.edu/login/index.php"},
            {"url": "https://login.upc.edu/realms/upc/auth", "password": True},
            {"url": "https://atenea.upc.edu/mod/resource/view.php"},
        ],
    )
    resultado = acceso(navegador).descargar("https://atenea.upc.edu/mod/resource/view.php?id=1", tmp_path)
    assert resultado["ok"] is True
    assert navegador.acciones == ["login"]
    assert len(navegador.pedidas) == 2


def test_descargar_una_pagina_html_no_inventa_un_fichero(tmp_path):
    navegador = NavegadorDescarga({"ok": False, "estado": "no_es_un_fichero", "url": "https://sites.google.com/upc.edu/aprns"})
    resultado = acceso(navegador).descargar("https://sites.google.com/upc.edu/aprns", tmp_path)
    assert resultado["ok"] is False
    assert resultado["estado"] == "no_es_un_fichero"
    assert list(tmp_path.rglob("*.*")) == []


def test_descargar_fuera_de_la_lista_no_toca_el_navegador(tmp_path):
    navegador = NavegadorDescarga()
    resultado = acceso(navegador).descargar("https://example.com/a.pdf", tmp_path)
    assert resultado == {"ok": False, "estado": "destino_no_autorizado"}
    assert navegador.pedidas == []


def test_un_nombre_largo_con_acentos_cabe_en_el_disco(tmp_path):
    """Revisión del 9-12: el temporal único de escribir_atomico añade hasta 22
    bytes; un nombre de 242 bytes daba «File name too long». Se corta por
    bytes y se conserva la extensión."""
    from lasecre_upc.raco.descargas import guardar

    ruta = guardar(b"%PDF", "à" * 119 + ".pdf", tmp_path, "Q5/SBC")
    assert ruta.read_bytes() == b"%PDF"
    assert ruta.suffix == ".pdf"
    assert len(ruta.name.encode()) <= 180
