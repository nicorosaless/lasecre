"""Capturas de computer use con la regla de la persona (2026-12-05): «cuando la tarea lo
pida, haya algún bloqueo o se necesite la evidencia». Nada rutinario."""
from __future__ import annotations

import pytest

from lasecre.progreso import (
    Captura,
    Destino,
    Progreso,
    es_paso_de_verificacion,
    imagen_sin_captura,
)

PNG = b"\x89PNG\r\n\x1a\nfalso"
DESTINO = Destino(chat="42", tema="11")


class Mensajero:
    def __init__(self):
        self.nuevas: list[tuple] = []
        self.siguiente = 100

    def nueva_foto(self, destino, png, pie, sonar):
        self.siguiente += 1
        self.nuevas.append((destino, png, pie, sonar, self.siguiente))
        return self.siguiente


class Capturador:
    def __init__(self):
        self.pistas: list = []
        self.respuesta = Captura(png=PNG, titulo="Chrome")

    def __call__(self, pista):
        self.pistas.append(pista)
        return self.respuesta


@pytest.fixture
def piezas():
    return Mensajero(), Capturador()


@pytest.fixture
def progreso(piezas):
    mensajero, capturador = piezas
    return Progreso(mensajero, capturador, bloqueo=lambda: None)


# --- nada rutinario ------------------------------------------------------------


def test_empezar_no_manda_nada(progreso, piezas):
    mensajero, capturador = piezas
    progreso.empezar("s1", DESTINO, "activar el modo temas")
    assert progreso.activo("s1")
    assert mensajero.nuevas == [] and capturador.pistas == []


def test_los_pasos_normales_no_mandan_capturas(progreso, piezas):
    """Antes salía una foto cada 25 s en cada clic: ya no."""
    mensajero, capturador = piezas
    progreso.empezar("s1", DESTINO, "tarea")
    for herramienta in ("mcp__cua__click", "mcp__cua__type_text", "mcp__cua__press_key"):
        progreso.paso("s1", herramienta, {"pid": 1, "window_id": 2})
    progreso.tick()
    assert mensajero.nuevas == [] and capturador.pistas == []


def test_acabar_sin_nada_que_probar_no_manda_nada(progreso, piezas):
    mensajero, _c = piezas
    progreso.empezar("s1", DESTINO, "tarea")
    progreso.paso("s1", "mcp__cua__click", {})
    progreso.acabar("s1")
    assert mensajero.nuevas == [] and not progreso.activo("s1")


# --- bloqueo ---------------------------------------------------------------------------


def test_atascarse_manda_una_captura_que_suena_una_vez(progreso, piezas):
    mensajero, _c = piezas
    progreso.empezar("s1", DESTINO, "tarea")
    for _ in range(4):
        progreso.paso("s1", "mcp__cua__click", {}, fallo=True)
    sonoras = [n for n in mensajero.nuevas if n[3]]
    assert len(sonoras) == 1 and sonoras[0][1] == PNG
    assert "atascado" in sonoras[0][2].lower()
    progreso.paso("s1", "mcp__cua__click", {})  # un acierto rearma el aviso
    for _ in range(3):
        progreso.paso("s1", "mcp__cua__click", {}, fallo=True)
    assert len([n for n in mensajero.nuevas if n[3]]) == 2


def test_un_captcha_es_un_bloqueo_con_captura_una_vez(progreso, piezas):
    mensajero, _c = piezas
    progreso.empezar("s1", DESTINO, "web", tipo="web")
    progreso.bloqueado("s1", "la web pide un CAPTCHA")
    progreso.bloqueado("s1", "la web pide un CAPTCHA")
    assert len(mensajero.nuevas) == 1 and mensajero.nuevas[0][3] is True


def test_la_ventana_del_ultimo_gesto_es_la_que_se_captura(progreso, piezas):
    _m, capturador = piezas
    progreso.empezar("s1", DESTINO, "tarea")
    progreso.paso("s1", "mcp__cua__get_window_state", {"pid": 7, "window_id": 8})
    for _ in range(3):
        progreso.paso("s1", "mcp__cua__press_key", {"key": "Return"}, fallo=True)
    assert capturador.pistas[-1] == {"pid": 7, "window_id": 8}


# --- evidencia ----------------------------------------------------------------------------


def test_la_evidencia_sale_callada(progreso, piezas):
    mensajero, _c = piezas
    progreso.empezar("s1", DESTINO, "comprar el cargador")
    progreso.evidencia("s1", "Antes de aprobar: pagar 14,50 €")
    _d, png, pie, sonar, _i = mensajero.nuevas[0]
    assert png == PNG and sonar is False and "14,50 €" in pie


def test_tras_aprobar_algo_irreversible_al_acabar_sale_la_prueba(progreso, piezas):
    mensajero, _c = piezas
    progreso.empezar("s1", DESTINO, "comprar el cargador")
    progreso.aprobado("s1")
    progreso.acabar("s1")
    assert len(mensajero.nuevas) == 1 and mensajero.nuevas[0][2].startswith("Hecho:")


def test_web_y_cua_usan_cada_uno_su_capturador(piezas):
    mensajero, capturador = piezas
    web = Capturador()
    web.respuesta = Captura(png=b"web", titulo="Tienda")
    progreso = Progreso(mensajero, capturador, capturar_web=web)
    progreso.empezar("w", DESTINO, "web", tipo="web")
    progreso.empezar("c", DESTINO, "cua")
    progreso.evidencia("w", "x")
    progreso.evidencia("c", "y")
    assert [n[1] for n in mensajero.nuevas] == [b"web", PNG]


# --- lo que nunca se enseña -------------------------------------------------------------


def test_con_un_dato_pedido_no_se_captura_nada(piezas):
    mensajero, capturador = piezas
    progreso = Progreso(mensajero, capturador, bloqueo=lambda: "dato pendiente")
    progreso.empezar("s1", DESTINO, "tarea")
    progreso.evidencia("s1", "x")
    assert capturador.pistas == []
    _d, png, pie, _s, _i = mensajero.nuevas[0]
    assert png == imagen_sin_captura()
    assert "Paso de verificación, sin captura." in pie


def test_una_pantalla_de_login_no_se_envia(piezas):
    mensajero, capturador = piezas
    capturador.respuesta = Captura(png=None, titulo="Iniciar sesión", verificacion=True)
    progreso = Progreso(mensajero, capturador, bloqueo=lambda: None)
    progreso.empezar("s1", DESTINO, "tarea")
    for _ in range(3):
        progreso.paso("s1", "mcp__cua__click", {}, fallo=True)
    _d, png, pie, _s, _i = mensajero.nuevas[0]
    assert png == imagen_sin_captura()
    assert "Paso de verificación, sin captura." in pie


def test_sesiones_distintas_no_se_mezclan(progreso, piezas):
    mensajero, _c = piezas
    progreso.empezar("s1", DESTINO, "una")
    progreso.empezar("s2", Destino("42", "12"), "otra")
    progreso.evidencia("s2", "x")
    assert mensajero.nuevas[0][0] == Destino("42", "12")
    assert not progreso.activo("s3")


def test_un_fallo_de_telegram_no_rompe_nada(piezas):
    _m, capturador = piezas

    class Roto(Mensajero):
        def nueva_foto(self, *a):
            raise RuntimeError("sin red")

    progreso = Progreso(Roto(), capturador, bloqueo=lambda: None)
    progreso.empezar("s1", DESTINO, "tarea")
    for _ in range(3):
        progreso.paso("s1", "mcp__cua__click", {}, fallo=True)
    progreso.aprobado("s1")
    progreso.acabar("s1")


# --- el capturador de la pestaña web -----------------------------------------------------


def test_el_capturador_cdp_da_la_captura_de_una_pagina_normal():
    from lasecre.progreso import capturador_cdp

    r = {"url": "https://tienda.example/carrito", "titulo": "Carrito", "png": PNG,
         "password": False, "otp": False, "qr": False}
    assert capturador_cdp(lambda: r)(None).png == PNG


@pytest.mark.parametrize("r", [
    {"url": "https://x.example/", "titulo": "X", "png": PNG, "password": True},
    {"url": "https://x.example/", "titulo": "X", "png": PNG, "otp": True},
    {"url": "https://x.example/", "titulo": "X", "png": PNG, "qr": True},
    {"url": "https://x.example/", "titulo": "Inicia sesión", "png": PNG},
    {"url": "https://accounts.x.example/signin", "titulo": "X", "png": PNG},
    {"url": "https://login.x.example/", "titulo": "X", "png": PNG},
    # «Elige cuenta» sin campos: enseña el correo (demo.ejemplo.com, 2026-12-05).
    {"url": "https://demo.x.example/entrar", "titulo": "X", "png": PNG},
    {"url": "https://x.example/iniciar-sesion?next=/", "titulo": "X", "png": PNG},
    {"url": "https://x.example/ca/accedir", "titulo": "X", "png": PNG},
])
def test_el_capturador_cdp_no_suelta_un_login_codigo_o_qr(r):
    from lasecre.progreso import capturador_cdp

    captura = capturador_cdp(lambda: r)(None)
    assert captura.png is None and captura.verificacion


def test_sin_pestana_web_no_hay_captura():
    from lasecre.progreso import capturador_cdp

    assert capturador_cdp(lambda: None)(None).png is None


# --- qué es un paso de verificación ---------------------------------------------


@pytest.mark.parametrize("titulo", [
    "Iniciar sesión - Google Chrome", "Sign in to GitHub", "Log in | Telegram",
    "Verificación en dos pasos", "Enter verification code", "Contraseña",
])
def test_un_titulo_de_login_es_verificacion(titulo):
    assert es_paso_de_verificacion(titulo, (), "")


@pytest.mark.parametrize("titulo", ["T3 Code", "Visual Studio Code", "BotFather", "Racó"])
def test_un_titulo_normal_no_lo_es(titulo):
    assert not es_paso_de_verificacion(titulo, (), "")


def test_un_campo_de_contrasena_en_el_arbol_lo_es():
    assert es_paso_de_verificacion("Web", ({"role": "password text", "label": ""},), "")


@pytest.mark.parametrize("etiqueta", ["Code", "Código", "One-time code", "Phone number",
                                      "Número de teléfono", "OTP"])
def test_un_campo_de_codigo_o_telefono_lo_es(etiqueta):
    elementos = ({"role": "entry", "label": etiqueta},)
    assert es_paso_de_verificacion("Telegram Web", elementos, "")


def test_un_qr_en_la_pagina_lo_es():
    assert es_paso_de_verificacion("Telegram Web", (), '- image "Log in by QR Code"')


def test_un_boton_que_dice_codigo_no_basta():
    # Solo los campos de texto cuentan: un botón «Copy code» en GitHub no es un login.
    assert not es_paso_de_verificacion("GitHub", ({"role": "push button", "label": "Copy code"},), "")


def test_la_imagen_sin_captura_es_un_png_valido():
    png = imagen_sin_captura()
    assert png.startswith(b"\x89PNG\r\n\x1a\n")
    assert len(png) < 4000


# --- el capturador de cua ---------------------------------------------------------


class DriverFalso:
    def __init__(self, ventanas, estado):
        self._ventanas = ventanas
        self._estado = estado
        self.estados_pedidos = []

    def ventanas(self):
        return self._ventanas

    def estado(self, ventana):
        self.estados_pedidos.append(ventana)
        return self._estado


def _ventanas():
    from lasecre.cua import Ventana

    return (
        Ventana(1, 10, "Chrome", "BotFather - Telegram", True, 2),
        Ventana(2, 20, "Terminal", "marta@caja", True, 1),
        Ventana(3, 30, "Chrome", "oculta", False, 5),
    )


def test_sin_pista_se_captura_la_ventana_visible_de_arriba():
    from lasecre.cua import EstadoVentana
    from lasecre.progreso import capturador_cua

    driver = DriverFalso(_ventanas(), EstadoVentana(PNG, (), '- document web "BotFather"'))
    captura = capturador_cua(driver)(None)
    assert captura.png == PNG and captura.titulo == "BotFather - Telegram"


def test_con_pista_se_captura_esa_ventana():
    from lasecre.cua import EstadoVentana
    from lasecre.progreso import capturador_cua

    driver = DriverFalso(_ventanas(), EstadoVentana(PNG, (), ""))
    capturador_cua(driver)({"pid": 20, "window_id": 2})
    assert driver.estados_pedidos[-1].titulo == "marta@caja"


def test_el_capturador_no_devuelve_la_imagen_de_un_login():
    from lasecre.cua import EstadoVentana
    from lasecre.progreso import capturador_cua

    estado = EstadoVentana(PNG, ({"role": "entry", "label": "Phone number"},), "")
    captura = capturador_cua(DriverFalso(_ventanas(), estado))(None)
    assert captura.png is None and captura.verificacion


# --- qué herramienta empieza, mueve o acaba el progreso ---------------------------


def _tras(progreso, herramienta, args=None, ok=True, escritorio="tuyo", destino=DESTINO,
          resultado=None):
    from lasecre.progreso import tras_herramienta

    tras_herramienta(progreso, "s1", destino, herramienta, args or {}, ok, lambda: escritorio,
                     resultado)


def test_tomar_el_escritorio_empieza_en_silencio(progreso, piezas):
    mensajero, _c = piezas
    _tras(progreso, "mcp__secretaria__escritorio_tomar", {"motivo": "BotFather"})
    assert progreso.activo("s1") and mensajero.nuevas == []


def test_tomarlo_sin_exito_no_empieza(progreso):
    _tras(progreso, "mcp__secretaria__escritorio_tomar", {"motivo": "x"}, ok=False)
    assert not progreso.activo("s1")


def test_un_gesto_de_cua_empieza_aunque_no_se_tomara_el_escritorio(progreso):
    _tras(progreso, "mcp__cua__click", {"pid": 1, "window_id": 2}, escritorio="libre")
    assert progreso.activo("s1")


def test_con_el_escritorio_de_otro_no_se_captura_nada(progreso, piezas):
    mensajero, capturador = piezas
    _tras(progreso, "mcp__cua__click", {}, escritorio="ocupado")
    assert not progreso.activo("s1") and mensajero.nuevas == [] and capturador.pistas == []


def test_mirar_no_empieza_un_encargo(progreso):
    _tras(progreso, "mcp__cua__list_windows", {}, escritorio="libre")
    assert not progreso.activo("s1")


def test_sin_conversacion_de_dueno_no_hay_progreso(progreso):
    # Un cron o un subagente: no se sabe a qué chat mandarlo.
    _tras(progreso, "mcp__cua__click", {}, escritorio="libre", destino=None)
    _tras(progreso, "mcp__secretaria__web_abrir", {}, destino=None)
    assert not progreso.activo("s1")


def test_soltar_el_escritorio_acaba(progreso):
    _tras(progreso, "mcp__secretaria__escritorio_tomar", {"motivo": "x"})
    _tras(progreso, "mcp__secretaria__escritorio_soltar")
    assert not progreso.activo("s1")


def test_otras_herramientas_no_tocan_el_progreso(progreso, piezas):
    mensajero, _c = piezas
    _tras(progreso, "terminal", {"command": "ls"})
    assert mensajero.nuevas == [] and not progreso.activo("s1")


def test_web_empieza_un_encargo_web_y_web_cerrar_lo_acaba(progreso, piezas):
    mensajero, _c = piezas
    _tras(progreso, "mcp__secretaria__web_abrir", {"url": "https://x.example"},
          resultado='{"ok": true}')
    assert progreso.tipo("s1") == "web" and mensajero.nuevas == []
    _tras(progreso, "mcp__secretaria__web_cerrar")
    assert not progreso.activo("s1")


def test_tres_fallos_de_web_son_un_atasco_pero_un_rechazo_de_dueno_no(progreso, piezas):
    mensajero, _c = piezas
    for _ in range(3):
        _tras(progreso, "mcp__secretaria__web_pulsar", {"ref": 5}, ok=False,
              resultado='{"ok": false, "aprobado": false, "estado": "rechazada"}')
    assert mensajero.nuevas == []
    for _ in range(3):
        _tras(progreso, "mcp__secretaria__web_pulsar", {"ref": 5}, ok=False,
              resultado='{"ok": false, "estado": "elemento_no_encontrado"}')
    assert len(mensajero.nuevas) == 1 and mensajero.nuevas[0][3] is True


def test_un_captcha_en_web_avisa_con_captura(progreso, piezas):
    mensajero, _c = piezas
    _tras(progreso, "mcp__secretaria__web_estado", {},
          resultado={"result": '{"ok": true, "captcha": true}'})
    assert len(mensajero.nuevas) == 1 and "CAPTCHA" in mensajero.nuevas[0][2]


def test_web_captura_no_duplica_la_foto(progreso, piezas):
    mensajero, _c = piezas
    _tras(progreso, "mcp__secretaria__web_captura", {"caption": "x"}, resultado='{"ok": true}')
    assert mensajero.nuevas == [] and not progreso.activo("s1")


def test_evidencia_antes_de_una_aprobacion_irreversible(progreso, piezas):
    from lasecre.progreso import antes_de_herramienta

    mensajero, _c = piezas
    _tras(progreso, "mcp__cua__click", {}, escritorio="libre")
    antes_de_herramienta(progreso, "s1", "mcp__secretaria__solicitar_aprobacion",
                         {"accion": "comando", "detalle": "x"})
    assert mensajero.nuevas == []
    antes_de_herramienta(progreso, "s1", "mcp__secretaria__solicitar_aprobacion",
                         {"accion": "irreversible", "detalle": "Pagar 14,50 € en tienda.example"})
    assert len(mensajero.nuevas) == 1 and "14,50 €" in mensajero.nuevas[0][2]
    assert mensajero.nuevas[0][3] is False


def test_un_si_irreversible_por_cua_deja_la_prueba_para_el_final(progreso, piezas):
    mensajero, _c = piezas
    _tras(progreso, "mcp__cua__click", {}, escritorio="libre")
    _tras(progreso, "mcp__secretaria__solicitar_aprobacion", {"accion": "irreversible"},
          resultado='{"ok": true, "aprobado": true}')
    _tras(progreso, "mcp__secretaria__escritorio_soltar")
    assert len(mensajero.nuevas) == 1 and mensajero.nuevas[0][2].startswith("Hecho:")


def test_en_web_la_prueba_la_manda_el_driver_y_no_se_repite(progreso, piezas):
    mensajero, _c = piezas
    _tras(progreso, "mcp__secretaria__web_abrir", {}, resultado='{"ok": true}')
    _tras(progreso, "mcp__secretaria__solicitar_aprobacion", {"accion": "irreversible"},
          resultado='{"ok": true, "aprobado": true}')
    _tras(progreso, "mcp__secretaria__web_cerrar")
    assert mensajero.nuevas == []


# --- revisión 2026-11-19: que no falle abierto -----------------------------------


@pytest.mark.parametrize("titulo", [
    "Identificació UPC", "Inicia la sessió", "Contrasenya", "Introduce el código",
    "Cl@ve - Identificación", "Codi de verificació",
])
def test_titulos_de_login_en_catalan_y_castellano(titulo):
    assert es_paso_de_verificacion(titulo, (), "")


@pytest.mark.parametrize("etiqueta", ["Codi", "Número de telèfon", "Contrasenya", "Mòbil"])
def test_campos_en_catalan(etiqueta):
    assert es_paso_de_verificacion("Web", ({"role": "entry", "label": etiqueta},), "")


def test_un_navegador_sin_arbol_de_la_pagina_no_se_ensena():
    # Chrome sin accesibilidad: solo se ve su barra; la página puede ser un login.
    barra = ({"role": "entry", "label": "Address and search bar"},)
    assert es_paso_de_verificacion("WhatsApp - Google Chrome", barra, "", app="Google-chrome")


def test_un_navegador_con_su_pagina_en_el_arbol_si():
    elementos = ({"role": "entry", "label": "Address and search bar"},
                 {"role": "document web", "label": "BotFather"})
    assert not es_paso_de_verificacion("BotFather - Google Chrome", elementos,
                                       '- document web "BotFather"', app="Google-chrome")


def test_una_app_que_no_es_navegador_no_necesita_documento():
    assert not es_paso_de_verificacion("marta@caja: ~", (), "", app="Gnome-terminal")


@pytest.mark.parametrize("url", [
    "https://x.example/entrada-de-blog", "https://x.example/entrarte", "https://x.example/carrito",
    "https://x.example/sesiones/2026",
])
def test_una_url_que_solo_se_parece_a_un_login_no_lo_es(url):
    from lasecre.progreso import es_pagina_web_de_verificacion

    assert not es_pagina_web_de_verificacion(url, "X", {})
