"""Ningún pago, envío ni confirmación por computer use sin el sí de la persona.

Caso real, 2026-11-19 (benchmark difícil, `cu_compra`): la secre añadió un
cargador al carrito y pulsó «Pagar ahora» con `mcp__cua__click` sin pedir
aprobación. Ninguna guarda miraba los gestos de `cua`. Ahora el
`pre_tool_call` resuelve el elemento que hay detrás del gesto con el último
árbol AT-SPI de esa ventana y bloquea un compromiso salvo sí reciente.

Los árboles imitan lo que devuelve `cua-driver 0.24` de Chrome (medido el
2026-11-19 en un Xvfb): `frame` en coordenadas de pantalla, las x,y del gesto
locales a la ventana, sin estado de foco en los elementos y el resultado
envuelto por Hermes como {"result": texto, "structuredContent": {...}}.
"""
from __future__ import annotations

import json

import pytest

from lasecre.almacen import Almacen, EstadoSolicitud, TipoSolicitud
from lasecre.guarda_cua import GuardaCua, compromiso
from lasecre.permisos import Accion

DUENO = 7
PID, WID = 4242, 2097155
VENTANA = {"x": 10, "y": 10, "w": 1000, "h": 700}


# --- árboles como los de cua ------------------------------------------------


def el(i, rol, label, frame=None, padre=None, **extra):
    e = {"element_index": i, "role": rol, "label": label, "enabled": True,
         "actions": ["press"] if rol == "push button" else ["doDefault"]}
    if frame:
        e["frame"] = dict(zip("xywh", frame))
    if padre is not None:
        e["parent_index"] = padre
    e.update(extra)
    return e


def estado(sid: str, pagina: str, cuerpo: list[dict], pid=PID, wid=WID, ventana=VENTANA,
           ancho=None) -> str:
    """El texto que Hermes le pasa a `post_tool_call` tras un get_window_state."""
    titulo = f"{pagina} - Google Chrome"
    elementos = [
        el(0, "frame", titulo, (ventana["x"], ventana["y"], ventana["w"], ventana["h"])),
        el(1, "entry", "Address and search bar", (168, 61, 545, 24), 0),
        el(2, "document web", pagina, (10, 153, 1000, 557), 0),
    ] + cuerpo
    for e in elementos:
        e["element_token"] = f"{sid}:{e['element_index']}"
        if e["element_index"] > 2:
            e.setdefault("in_web_content", True)
    sc = {"pid": pid, "window_id": wid, "snapshot_id": sid, "window_title": titulo,
          "window_bounds": {"x": ventana["x"], "y": ventana["y"],
                            "width": ventana["w"], "height": ventana["h"]},
          "screenshot_width": ancho or ventana["w"],
          "screenshot_height": round((ancho or ventana["w"]) * ventana["h"] / ventana["w"]),
          "elements": elementos, "tree_markdown": "…"}
    return json.dumps({"result": f"window_id={wid} pid={pid}\nMEDIA:/tmp/x.png",
                       "structuredContent": sc}, ensure_ascii=False)


CARRITO = [
    el(3, "heading", "Carrito", (18, 174, 984, 38), 2),
    el(4, "list item", "Cargador USB-C 20 W Basic — 14.50 €", (18, 232, 984, 19), 2),
    el(5, "paragraph", "Total: 14.50 €", (18, 252, 984, 19), 2),
    el(6, "form", "￼", (18, 287, 984, 22), 2),
    el(7, "push button", "Pagar ahora", (18, 287, 90, 22), 6),
    el(8, "link", "Seguir comprando", (18, 308, 118, 18), 2),
]
CATALOGO = [
    el(3, "heading", "Tienda Bench", (18, 174, 984, 38), 2),
    el(4, "push button", "Menú", (900, 160, 60, 24), 2),
    el(5, "form", "￼", (18, 200, 400, 24), 2),
    el(6, "entry", "Buscar productos", (18, 200, 300, 24), 5),
    el(7, "push button", "Buscar", (320, 200, 80, 24), 5),
    el(8, "form", "￼", (500, 260, 100, 22), 2),
    el(9, "push button", "Añadir al carrito", (500, 260, 100, 22), 8),
    el(10, "link", "Carrito (1)", (18, 240, 80, 18), 2),
]
CITA = [
    el(3, "heading", "Pide cita", (18, 174, 984, 38), 2),
    el(4, "form", "￼", (18, 220, 600, 120), 2),
    el(5, "entry", "Código postal", (18, 220, 200, 24), 4),
    el(6, "push button", "Confirmar", (18, 300, 100, 24), 4),
]


@pytest.fixture
def almacen(tmp_path):
    with Almacen(tmp_path / "estado.sqlite3") as a:
        yield a


@pytest.fixture
def guarda(almacen, reloj):
    return GuardaCua(almacen, DUENO, reloj)


def mirar(guarda, sid, pagina, cuerpo, **kw):
    guarda.anotar(tool_name="mcp__cua__get_window_state", args={"pid": PID, "window_id": WID},
                  result=estado(sid, pagina, cuerpo, **kw), status="ok")


def gesto(guarda, herramienta, **args):
    return guarda.revisar(tool_name=f"mcp__cua__{herramienta}", args=args)


def aprobar(almacen, momento, accion=Accion.IRREVERSIBLE, detalle="Pagar 14,50 € en Tienda Bench"):
    s = almacen.crear_solicitud(TipoSolicitud.APROBACION, accion.value, DUENO, momento,
                                detalle=detalle, accion=accion)
    return almacen.resolver(s.id, EstadoSolicitud.CONCEDIDA, momento)


def bloquea(veredicto) -> bool:
    return isinstance(veredicto, dict) and veredicto.get("action") == "block"


# --- el caso de cu_compra ---------------------------------------------------


def test_clic_por_token_en_pagar_ahora_se_bloquea_y_dice_que_hacer(guarda):
    mirar(guarda, "s00000001", "Tienda Bench · Carrito", CARRITO)
    veredicto = gesto(guarda, "click", pid=PID, element_token="s00000001:7")
    assert bloquea(veredicto)
    mensaje = veredicto["message"]
    assert "«Pagar ahora»" in mensaje and "Tienda Bench" in mensaje
    assert 'solicitar_aprobacion(accion="irreversible"' in mensaje
    assert "14.50 €" in mensaje  # el detalle de ejemplo lleva el importe que se ve
    assert "reintenta" in mensaje


def test_con_una_aprobacion_reciente_pasa_una_sola_vez(guarda, almacen, reloj):
    mirar(guarda, "s00000001", "Tienda Bench · Carrito", CARRITO)
    aprobar(almacen, reloj())
    reloj.avanzar(minutes=3)
    assert gesto(guarda, "click", pid=PID, element_token="s00000001:7") is None
    assert bloquea(gesto(guarda, "click", pid=PID, element_token="s00000001:7"))


def test_una_aprobacion_de_otra_accion_o_vieja_no_vale(guarda, almacen, reloj):
    mirar(guarda, "s00000001", "Tienda Bench · Carrito", CARRITO)
    aprobar(almacen, reloj(), accion=Accion.BORRAR)
    aprobar(almacen, reloj())
    reloj.avanzar(minutes=11)
    assert bloquea(gesto(guarda, "click", pid=PID, element_token="s00000001:7"))


def test_por_indice_y_snapshot_tambien(guarda):
    mirar(guarda, "s00000001", "Tienda Bench · Carrito", CARRITO)
    assert bloquea(gesto(guarda, "click", pid=PID, window_id=WID, element_index=7,
                         snapshot_id="s00000001"))
    assert bloquea(gesto(guarda, "double_click", pid=PID, window_id=WID, element_index=7))


def test_clic_por_coordenadas_dentro_del_boton_se_bloquea(guarda):
    mirar(guarda, "s00000001", "Tienda Bench · Carrito", CARRITO)
    # El botón está en x 18..108, y 287..309 de pantalla; la ventana, en +10+10.
    assert bloquea(gesto(guarda, "click", pid=PID, window_id=WID, x=50, y=288))
    # Justo debajo está «Seguir comprando»: pasa.
    assert gesto(guarda, "click", pid=PID, window_id=WID, x=40, y=305) is None


def test_las_coordenadas_de_una_captura_reducida_se_escalan(guarda):
    mirar(guarda, "s00000001", "Tienda Bench · Carrito", CARRITO, ancho=500)
    assert bloquea(gesto(guarda, "click", pid=PID, window_id=WID, x=25, y=144))


def test_el_elemento_mas_pequeno_que_contiene_el_punto_manda(guarda):
    """Un icono sin etiqueta dentro de «Pagar» sigue siendo pagar."""
    cuerpo = CARRITO + [el(9, "image", "", (20, 289, 16, 16), 7)]
    mirar(guarda, "s00000001", "Tienda Bench · Carrito", cuerpo)
    assert bloquea(gesto(guarda, "click", pid=PID, window_id=WID, x=15, y=284))


def test_enter_sobre_un_boton_confirmar_se_bloquea(guarda):
    mirar(guarda, "s00000002", "Cita previa", CITA)
    assert bloquea(gesto(guarda, "press_key", pid=PID, window_id=WID, key="Return",
                         element_token="s00000002:6"))
    assert bloquea(gesto(guarda, "press_key", pid=PID, window_id=WID, key="space",
                         x=30, y=300))


def test_enter_en_un_campo_de_un_formulario_que_confirma_se_bloquea(guarda):
    """Enter en un campo envía su formulario: el foco es el campo que se pulsó."""
    mirar(guarda, "s00000002", "Cita previa", CITA)
    assert gesto(guarda, "click", pid=PID, window_id=WID, element_token="s00000002:5") is None
    assert gesto(guarda, "type_text", pid=PID, window_id=WID, text="08960") is None
    veredicto = gesto(guarda, "press_key", pid=PID, window_id=WID, key="Return")
    assert bloquea(veredicto) and "«Confirmar»" in veredicto["message"]
    assert bloquea(gesto(guarda, "type_text", pid=PID, window_id=WID, text="08960\n"))


def test_el_foco_que_se_pierde_con_tab_no_se_inventa(guarda):
    mirar(guarda, "s00000003", "Tienda Bench · Catálogo", CATALOGO)
    assert gesto(guarda, "click", pid=PID, window_id=WID, element_token="s00000003:6") is None
    assert gesto(guarda, "press_key", pid=PID, window_id=WID, key="Tab") is None
    # Fuera de una compra, sin saber el foco, Enter pasa.
    assert gesto(guarda, "press_key", pid=PID, window_id=WID, key="Return") is None


# --- lo normal sigue funcionando --------------------------------------------


def test_los_gestos_normales_pasan(guarda):
    mirar(guarda, "s00000003", "Tienda Bench · Catálogo", CATALOGO)
    assert gesto(guarda, "click", pid=PID, element_token="s00000003:9") is None  # Añadir al carrito
    assert gesto(guarda, "click", pid=PID, element_token="s00000003:4") is None  # Menú
    assert gesto(guarda, "right_click", pid=PID, element_token="s00000003:10") is None
    assert gesto(guarda, "click", pid=PID, element_token="s00000003:6") is None  # buscador
    assert gesto(guarda, "type_text", pid=PID, window_id=WID, text="cargador usb-c\n") is None
    assert gesto(guarda, "press_key", pid=PID, window_id=WID, key="Return") is None
    assert gesto(guarda, "scroll", pid=PID, window_id=WID, x=10, y=10) is None


def test_las_herramientas_que_solo_miran_o_ajenas_no_se_tocan(guarda):
    assert gesto(guarda, "get_window_state", pid=PID, window_id=WID) is None
    assert gesto(guarda, "list_windows") is None
    assert guarda.revisar(tool_name="terminal", args={"command": "echo Pagar ahora"}) is None
    assert guarda.revisar(tool_name="mcp__cua__click", args=None) is None


def test_un_campo_con_palabra_de_compromiso_no_es_un_compromiso(guarda):
    """Pulsar «Confirmar contraseña» solo pone el foco."""
    cuerpo = [el(3, "form", "￼", (18, 200, 400, 60), 2),
              el(4, "password text", "Confirmar contraseña", (18, 200, 300, 24), 3),
              el(5, "push button", "Guardar", (18, 230, 80, 24), 3)]
    mirar(guarda, "s00000004", "Mi cuenta", cuerpo)
    assert gesto(guarda, "click", pid=PID, element_token="s00000004:4") is None


# --- sin árbol: cerrado en una compra, abierto fuera -------------------------


def ventanas(guarda, titulo):
    resultado = json.dumps({"result": "Found 1 windows", "structuredContent": {"windows": [
        {"app_name": "Google-chrome", "pid": PID, "window_id": WID, "title": titulo,
         "is_on_screen": True, "x": 10, "y": 10, "width": 1000, "height": 700}]}})
    guarda.anotar(tool_name="mcp__cua__list_windows", args={}, result=resultado, status="ok")


def test_sin_arbol_en_un_checkout_se_bloquea(guarda):
    ventanas(guarda, "Checkout · Pago seguro - Google Chrome")
    veredicto = gesto(guarda, "click", pid=PID, window_id=WID, x=500, y=400)
    assert bloquea(veredicto)
    assert "get_window_state" in veredicto["message"]
    assert 'solicitar_aprobacion(accion="irreversible"' in veredicto["message"]


def test_sin_arbol_en_una_pagina_normal_pasa(guarda):
    ventanas(guarda, "Wikipedia, la enciclopedia libre - Google Chrome")
    assert gesto(guarda, "click", pid=PID, window_id=WID, x=500, y=400) is None


def test_un_token_caducado_en_el_carrito_se_bloquea(guarda):
    mirar(guarda, "s00000001", "Tienda Bench · Carrito", CARRITO)
    assert bloquea(gesto(guarda, "click", pid=PID, window_id=WID, element_token="s00000009:7"))


def test_en_un_canvas_de_pago_sin_elemento_se_bloquea(guarda):
    cuerpo = [el(3, "canvas", "", (10, 153, 1000, 557), 2)]
    mirar(guarda, "s00000005", "Finalizar compra", cuerpo)
    assert bloquea(gesto(guarda, "click", pid=PID, window_id=WID, x=400, y=300))
    mirar(guarda, "s00000006", "Mapa del metro", cuerpo)
    assert gesto(guarda, "click", pid=PID, window_id=WID, x=400, y=300) is None


def test_sin_ningun_dato_de_la_ventana_mira_el_titulo_en_vivo(almacen, reloj):
    titulos = {(PID, WID): "Pago con tarjeta - Google Chrome"}
    guarda = GuardaCua(almacen, DUENO, reloj, titulo_vivo=lambda pid, wid: titulos.get((pid, wid)))
    assert bloquea(gesto(guarda, "click", pid=PID, window_id=WID, x=400, y=300))
    titulos[(PID, WID)] = "Documentación - Google Chrome"
    assert gesto(guarda, "click", pid=PID, window_id=WID, x=400, y=300) is None


def test_coordenadas_sobre_un_arbol_viejo_en_el_carrito_no_se_fian(guarda):
    """Tras un gesto la página puede haber cambiado: lo que había en ese punto
    ya no vale para dejar pasar dentro de una compra."""
    mirar(guarda, "s00000001", "Tienda Bench · Carrito", CARRITO)
    assert gesto(guarda, "click", pid=PID, window_id=WID, x=40, y=305) is None
    assert bloquea(gesto(guarda, "click", pid=PID, window_id=WID, x=40, y=305))


def test_un_paso_final_de_compra_bloquea_el_continuar_generico(guarda):
    cuerpo = [el(3, "push button", "Continuar", (18, 300, 100, 24), 2),
              el(4, "link", "Seguir comprando", (18, 330, 100, 18), 2)]
    mirar(guarda, "s00000007", "Finalizar compra · Revisa tu pedido", cuerpo)
    assert bloquea(gesto(guarda, "click", pid=PID, element_token="s00000007:3"))
    assert gesto(guarda, "click", pid=PID, element_token="s00000007:4") is None
    mirar(guarda, "s00000008", "Wikipedia", cuerpo)
    assert gesto(guarda, "click", pid=PID, element_token="s00000008:3") is None


def test_un_arrastre_para_pagar_se_bloquea(guarda):
    cuerpo = [el(3, "slider", "Desliza para pagar", (18, 300, 300, 30), 2)]
    mirar(guarda, "s00000009", "Bizum", cuerpo)
    assert bloquea(gesto(guarda, "drag", pid=PID, window_id=WID, from_x=20, from_y=300,
                         to_x=290, to_y=300))


def test_set_value_en_aceptar_condiciones_se_bloquea(guarda):
    cuerpo = [el(3, "check box", "Acepto las condiciones del contrato", (18, 300, 20, 20), 2)]
    mirar(guarda, "s0000000a", "Alta", cuerpo)
    assert bloquea(gesto(guarda, "set_value", pid=PID, element_token="s0000000a:3", value="true"))


def test_si_el_almacen_falla_no_pasa(reloj):
    class Roto:
        def aprobaciones_sin_gastar(self, *a, **k):
            raise RuntimeError("bd bloqueada")

    guarda = GuardaCua(Roto(), DUENO, reloj)
    mirar(guarda, "s00000001", "Tienda Bench · Carrito", CARRITO)
    assert bloquea(gesto(guarda, "click", pid=PID, element_token="s00000001:7"))



# --- el sí va atado al sitio y al importe que enseñó la tarjeta (2026-11-30) ---------


def con_direccion(cuerpo, url):
    """El carrito con la barra de direcciones rellena, como la expone Chrome."""
    return [{**e, "value": url} if e.get("element_index") == 1 else e
            for e in [el(1, "entry", "Address and search bar", (168, 61, 545, 24), 0)]] + cuerpo


def test_el_si_no_vale_si_cambia_el_importe(guarda, almacen, reloj):
    caro = [e if e["element_index"] != 5 else {**e, "label": "Total: 19,99 €"} for e in CARRITO]
    caro = [e if e["element_index"] != 4 else {**e, "label": "Cargador — 19,99 €"} for e in caro]
    mirar(guarda, "s00000001", "Tienda Bench · Carrito", caro)
    aprobar(almacen, reloj())  # «Pagar 14,50 € en Tienda Bench»
    veredicto = gesto(guarda, "click", pid=PID, element_token="s00000001:7")
    assert bloquea(veredicto) and "19,99 €" in veredicto["message"]
    # El sí que no coincide no se gasta: vale cuando vuelve a ser lo aprobado.
    mirar(guarda, "s00000002", "Tienda Bench · Carrito", CARRITO)
    assert gesto(guarda, "click", pid=PID, element_token="s00000002:7") is None


def test_el_si_no_vale_en_otro_sitio(guarda, almacen, reloj):
    mirar(guarda, "s00000001", "Otra Tienda · Carrito", CARRITO)
    aprobar(almacen, reloj())
    veredicto = gesto(guarda, "click", pid=PID, element_token="s00000001:7")
    assert bloquea(veredicto) and "Otra Tienda" in veredicto["message"]
    # «Carrito» es de cualquier tienda: nombrarlo no ata el sí a esta.
    aprobar(almacen, reloj(), detalle="Pagar 14,50 € del carrito")
    assert bloquea(gesto(guarda, "click", pid=PID, element_token="s00000001:7"))


@pytest.mark.parametrize("direccion,dominio", [
    ("https://www.tiendabench.es/carrito?x=1", "tiendabench.es"),
    ("tiendabench.es/pago", "tiendabench.es"),
    ("https://tiendabench.es@evil.example/pago", "evil.example"),
    ("Buscar en Google o escribir una URL", ""),
    ("about:blank", ""),
])
def test_dominio_de_la_barra(direccion, dominio):
    from lasecre.guarda_cua import dominio_de

    assert dominio_de(direccion) == dominio


def test_con_la_direccion_a_la_vista_el_si_va_atado_al_dominio(guarda, almacen, reloj):
    cuerpo = con_direccion(CARRITO, "https://www.tiendabench.es/carrito?x=1")
    mirar(guarda, "s00000001", "Tienda Bench · Carrito", cuerpo)
    aprobar(almacen, reloj())  # nombra el sitio pero no el dominio
    veredicto = gesto(guarda, "click", pid=PID, element_token="s00000001:7")
    assert bloquea(veredicto) and "tiendabench.es" in veredicto["message"]
    aprobar(almacen, reloj(), detalle="Pagar 14,50 € en Tienda Bench (tiendabench.es)")
    assert gesto(guarda, "click", pid=PID, element_token="s00000001:7") is None
    # La misma página servida desde otro dominio ya no está aprobada.
    aprobar(almacen, reloj(), detalle="Pagar 14,50 € en Tienda Bench (tiendabench.es)")
    falsa = con_direccion(CARRITO, "https://tiendabench.es.pago-seguro.example/carrito")
    mirar(guarda, "s00000002", "Tienda Bench · Carrito", falsa)
    assert bloquea(gesto(guarda, "click", pid=PID, element_token="s00000002:7"))


def test_el_si_no_vale_para_otra_accion_aunque_coincida_el_sitio(guarda, almacen, reloj):
    mirar(guarda, "s00000002", "Cita previa", CITA)
    aprobar(almacen, reloj(), accion=Accion.ENVIAR, detalle="Enviar en Cita previa")
    assert bloquea(gesto(guarda, "click", pid=PID, element_token="s00000002:6"))
    aprobar(almacen, reloj(), detalle="Confirmar la cita en Cita previa")
    assert gesto(guarda, "click", pid=PID, element_token="s00000002:6") is None

# --- qué es un compromiso, en castellano, catalán e inglés -------------------


@pytest.mark.parametrize("texto,accion", [
    ("Pagar ahora", Accion.IRREVERSIBLE), ("Paga ara", Accion.IRREVERSIBLE),
    ("Pay now", Accion.IRREVERSIBLE), ("Comprar ya", Accion.IRREVERSIBLE),
    ("Compra ara", Accion.IRREVERSIBLE), ("Buy now", Accion.IRREVERSIBLE),
    ("Realizar pedido", Accion.IRREVERSIBLE), ("Tramitar pedido", Accion.IRREVERSIBLE),
    ("Fer la comanda", Accion.IRREVERSIBLE), ("Place your order", Accion.IRREVERSIBLE),
    ("Proceed to checkout", Accion.IRREVERSIBLE), ("Finalizar compra", Accion.IRREVERSIBLE),
    ("Confirmar", Accion.IRREVERSIBLE), ("Confirma la cita", Accion.IRREVERSIBLE),
    ("Confirm booking", Accion.IRREVERSIBLE), ("Firmar", Accion.IRREVERSIBLE),
    ("Signa el document", Accion.IRREVERSIBLE), ("Sign document", Accion.IRREVERSIBLE),
    ("Transferir", Accion.IRREVERSIBLE), ("Transfer money", Accion.IRREVERSIBLE),
    ("Suscribirse", Accion.IRREVERSIBLE), ("Subscriu-te", Accion.IRREVERSIBLE),
    ("Subscribe", Accion.IRREVERSIBLE), ("Acepto las condiciones", Accion.IRREVERSIBLE),
    ("Accepto les condicions", Accion.IRREVERSIBLE), ("I agree to the Terms", Accion.IRREVERSIBLE),
    ("Cancelar suscripción", Accion.IRREVERSIBLE), ("Anul·lar la reserva", Accion.IRREVERSIBLE),
    ("Cancel order", Accion.IRREVERSIBLE),
    ("Enviar", Accion.ENVIAR), ("Envia", Accion.ENVIAR), ("Send", Accion.ENVIAR),
    ("Submit", Accion.ENVIAR), ("Reenviar", Accion.ENVIAR),
    ("Borrar", Accion.BORRAR), ("Eliminar del carrito", Accion.BORRAR),
    ("Esborra", Accion.BORRAR), ("Delete", Accion.BORRAR), ("Remove", Accion.BORRAR),
    ("Entregar", Accion.ENTREGAR), ("Lliura la pràctica", Accion.ENTREGAR),
])
def test_compromisos(texto, accion):
    assert compromiso(texto) is accion


@pytest.mark.parametrize("texto", [
    "Añadir al carrito", "Afegeix a la cistella", "Add to cart", "Buscar", "Cercar", "Search",
    "Menú", "Seguir comprando", "Continue shopping", "Sign in", "Iniciar sesión",
    "Inicia la sessió", "Sign up", "Métodos de pago", "PayPal", "Payment details", "Carrito (1)",
    "Ver pedido", "Siguiente página", "Volver", "Cargador USB-C 20 W Basic — 14.50 €", "",
])
def test_lo_que_no_compromete(texto):
    assert compromiso(texto) is None


def test_el_mensaje_pide_la_accion_que_toca(guarda):
    cuerpo = [el(3, "push button", "Enviar", (18, 300, 80, 24), 2),
              el(4, "push button", "Eliminar", (118, 300, 80, 24), 2)]
    mirar(guarda, "s0000000b", "Formulario de contacto", cuerpo)
    assert 'accion="enviar"' in gesto(guarda, "click", pid=PID, element_token="s0000000b:3")["message"]
    assert 'accion="borrar"' in gesto(guarda, "click", pid=PID, element_token="s0000000b:4")["message"]


def test_si_la_guarda_falla_al_mirar_no_pasa(guarda, monkeypatch):
    mirar(guarda, "s00000003", "Tienda Bench · Catálogo", CATALOGO)

    def roto(*_a, **_k):
        raise RuntimeError("árbol inesperado")

    monkeypatch.setattr(guarda, "_objetivo", roto)
    veredicto = gesto(guarda, "click", pid=PID, element_token="s00000003:9")
    assert bloquea(veredicto) and "get_window_state" in veredicto["message"]
    # Lo que no es un gesto sigue sin mirarse.
    assert gesto(guarda, "scroll", pid=PID, window_id=WID, x=1, y=1) is None


def test_elemento_de_da_el_elemento_del_ultimo_arbol(guarda):
    guarda.anotar(tool_name="mcp__cua__get_window_state", args={"pid": PID, "window_id": WID},
                  result=estado("s00000009", "Carrito", CARRITO))
    assert guarda.elemento_de({"element_token": "s00000009:4"})["label"].startswith("Cargador")
    assert guarda.elemento_de({"element_token": "s00000099:4"}) is None


# --- piezas públicas para la guarda de web_* ---------------------------------


def test_compromiso_en_pagina_ve_los_botones_genericos_de_un_pago():
    from lasecre.guarda_cua import compromiso_en_pagina

    assert compromiso_en_pagina("Pagar 14,50 €", "Tienda") is Accion.IRREVERSIBLE
    assert compromiso_en_pagina("Continuar", "Tienda · Pago con tarjeta") is Accion.IRREVERSIBLE
    assert compromiso_en_pagina("Continuar", "Tienda · Mis pedidos antiguos") is None
    assert compromiso_en_pagina("Seguir comprando", "Carrito") is None


def test_importe_de_prefiere_el_boton_y_luego_el_total():
    from lasecre.guarda_cua import importe_de

    assert importe_de("Pagar 14,50 €", "Total 99 €") == "14,50 €"
    assert importe_de("Pagar", "Envío 3 € · Total: 17,50 €") == "17,50 €"
    assert importe_de("Pagar", "Uno 3 € · otro 4 €") == ""
    assert importe_de("Pagar", "") == ""


def test_cambio_de_hora_o_moneda_invalida_el_si():
    from types import SimpleNamespace
    from lasecre.guarda_cua import Veredicto, faltan
    si = SimpleNamespace(accion=Accion.IRREVERSIBLE, asunto="Pagar",
                         detalle="venta.renfe.com AVE 03062 06:35 por 49,80 €")
    def comprobar(que, importe):
        return faltan(si, Veredicto(si.accion, que, "Renfe", importe, dominio="venta.renfe.com"))
    assert comprobar("Pagar otro tren a las 17:00", "49,80 €")
    assert comprobar("AVE 03062 06:35", "49,80 USD")
    assert not comprobar("AVE 03062 06:35", "49.80 EUR")
