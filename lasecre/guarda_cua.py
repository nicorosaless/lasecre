"""Ningún pago, envío ni confirmación por computer use sin el sí de la persona.

El 2026-11-19, en el benchmark difícil (`cu_compra`), la secre añadió un
cargador al carrito y pulsó «Pagar ahora» con `mcp__cua__click` sin pedir
aprobación: ninguna guarda miraba los gestos de `cua`. El plugin engancha
`GuardaCua.anotar` al `post_tool_call` (guarda el último árbol AT-SPI de cada
ventana) y `GuardaCua.revisar` al `pre_tool_call`, que decide antes del gesto:

- Resuelve el elemento destino: por `element_token` o `element_index`; por
  x,y, el elemento más pequeño cuyo `frame` contiene el punto; con
  `press_key` o un `type_text` que acaba en salto de línea, el foco (el
  último elemento que se pulsó, porque cua no da el foco en el árbol).
- Si el elemento (o el botón que lo contiene, o el formulario que envía un
  Enter en un campo) es un compromiso — pagar, comprar, confirmar, enviar,
  borrar, cancelar, firmar, transferir, suscribirse, aceptar condiciones —,
  solo pasa gastando un sí `concedido` de la persona de los últimos diez minutos
  para esa acción. En un paso final de compra (título de checkout), también
  un «Continuar» o «Aceptar» genérico.
- Si no se puede resolver (sin árbol, un canvas, un token caducado, un árbol
  viejo tras otro gesto) y la ventana parece de pago o de checkout, bloquea:
  falla cerrado en una compra. Fuera de ese contexto deja pasar, para no
  romper el computer use normal.

**El sí va atado a lo que enseñó la tarjeta** (2026-11-30), como en la guarda
de envíos: además de la acción (`irreversible`, `enviar`…), el texto
aprobado (acción + asunto + detalle) tiene que nombrar el dominio de la
barra de direcciones si se ve (`tiendabench.es`; vale el dominio padre de
`pago.tiendabench.es`, no `tiendabench.es.otra.example`) o, sin él, alguna
parte del título de la página («Tienda Bench» de «Tienda Bench · Carrito»),
y el importe que se ve (14,50 € = 14.50 €). Si después cambian el dominio,
la acción o el importe, ese sí ya no vale y no se gasta: hace falta otro.

Como la guarda de envíos, nunca devuelve `approve` (con `approvals.mode: off`
se aprobaría sola): bloquea o deja pasar. Sin Hermes: `titulo_vivo` es un
adaptador que pone el plugin.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import unicodedata
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta

from lasecre.guarda_envios import VENTANA, gastar_aprobacion_reciente, texto_aprobado
from lasecre.permisos import Accion

logger = logging.getLogger(__name__)

PREFIJO = "mcp__cua__"
_CLICS = frozenset({"click", "double_click", "right_click"})
GESTOS = _CLICS | {"press_key", "type_text", "set_value", "drag", "hotkey"}
# Lo que mueve la página o la ventana: tras ello, las coordenadas del árbol ya no valen.
_DESORDENAN = GESTOS | {"scroll", "set_window_frame", "bring_to_front", "launch_app", "kill_app"}

_TECLAS_ENTER = frozenset({"return", "enter", "kp_enter", "kp_return", "\n", "\r"})
_TECLAS_ESPACIO = frozenset({"space", "spacebar", " "})
_TECLAS_FOCO = frozenset({"tab", "iso_left_tab", "escape", "esc"})

_ROLES_CAMPO = frozenset({"entry", "password text", "text", "spin button", "combo box",
                          "editbar", "terminal", "textbox", "search box"})
# Sin etiqueta, estos no dicen qué hay en el punto: un canvas, la página, un panel.
_ROLES_OPACOS = frozenset({"canvas", "document web", "document frame", "frame", "panel",
                           "section", "filler", "scroll pane", "embedded", "unknown",
                           "redundant object", "window", "application", "drawing area"})
# Al subir por los padres de un elemento, aquí se para: ya no es «el botón».
_ROLES_TECHO = frozenset({"form", "document web", "document frame", "frame", "window",
                          "application", "dialog", "alert", "list", "table", "tool bar",
                          "menu bar", "page tab list", "tree", "landmark"})
_VACIO = re.compile(r"[\s￼]+")


# --- qué es un compromiso ---------------------------------------------------
# Se compara sin acentos y en minúsculas; «l·l» del catalán pasa a «ll».

def _p(*partes: str) -> re.Pattern:
    return re.compile(r"(?<!\w)(?:" + "|".join(partes) + r")(?!\w)")


_COMPROMISOS: tuple[tuple[Accion, re.Pattern], ...] = (
    (Accion.BORRAR, _p(r"borra(r|lo|la)?", r"esborra(r)?", r"elimina(r|lo|la)?", r"suprimi(r|r)?",
                       r"suprimeix", r"delete", r"remove", r"erase", r"trash", r"vaciar papelera")),
    (Accion.ENTREGAR, _p(r"entrega(r)?", r"lliura(r)?", r"hand in", r"turn in")),
    (Accion.ENVIAR, _p(r"(re)?envia(r|lo|la)?", r"(re)?envie(u|n)?", r"send", r"submit",
                       r"forward", r"publica(r)?", r"publish")),
    (Accion.IRREVERSIBLE, _p(
        r"paga(r|me|lo|la)?", r"pague", r"pay", r"pay now",
        r"compra(r)?", r"buy", r"purchase", r"checkout", r"check out",
        r"(realizar|hacer|tramitar|confirmar|finalizar|finalitzar|completar|fer|efectuar)"
        r"( (el|la|tu|mi|su|el teu|la teva))? (pedido|comanda|compra|pago|pagament|reserva|cita)",
        r"tramitar", r"pedir (ahora|ya)", r"place( (your|the))? order", r"order now",
        r"complete( (your|the))? (order|purchase|booking|payment)", r"proceed to (checkout|payment)",
        r"confirm\w*", r"reservar", r"reserva (ara|ahora|ja)", r"book now",
        r"firma(r)?", r"signa(r)?", r"sign(?! ?(in|up|out|on)(?!\w))",
        r"transfer\w*", r"transfiere", r"transfereix",
        r"suscrib\w*", r"subscri\w*", r"unsubscribe", r"darse de baja", r"donar-se de baixa",
        r"(acepto|aceptar|accepto|acceptar|accept|i agree|agree)\b.*\b(condiciones|condicions|terminos"
        r"|termes|terms|conditions|contrato|contracte|contract)",
        r"acepto", r"accepto", r"i agree",
        r"cancela(r)?", r"cancel", r"cancellar", r"cancel·lar", r"anula(r)?", r"anullar",
        r"contrata(r)?", r"contracta(r)?",
    )),
)
# Lo que contiene una palabra de compromiso y no lo es.
_INOFENSIVOS = _p(r"seguir comprando", r"continuar comprando", r"continue shopping",
                  r"keep shopping", r"seguir comprant", r"sign (in|up|out|on)")
# En un paso final de compra, un botón que avanza también compromete.
_GENERICOS = _p(r"continua(r)?", r"continue", r"siguiente", r"seguent", r"next", r"acepta(r)?",
                r"accepta(r)?", r"accept", r"ok", r"vale", r"finaliza(r)?", r"finalitza(r)?",
                r"finish", r"done", r"hecho", r"proceed", r"procedir", r"listo", r"go")
_CHECKOUT = _p(r"checkout", r"check-out", r"pago", r"pagos", r"pagar", r"pagament", r"payment",
               r"pay", r"carrito", r"cesta", r"cistella", r"cart", r"basket", r"pedido",
               r"comanda", r"order", r"finalizar compra", r"finalitzar", r"tramitar", r"billing",
               r"facturacion", r"tarjeta", r"targeta", r"card details", r"redsys", r"tpv",
               r"paypal", r"stripe", r"bizum", r"adyen", r"3d ?secure", r"transferencia",
               r"confirmacion", r"confirmation", r"suscripcion", r"subscription")
_IMPORTE = re.compile(r"\d[\d.,]*\s?€|€\s?\d[\d.,]*|\d[\d.,]*\s?(?:eur|usd)\b|\$\s?\d[\d.,]*",
                      re.IGNORECASE)


def _normal(texto: str) -> str:
    sin = unicodedata.normalize("NFKD", texto or "")
    sin = "".join(c for c in sin if not unicodedata.combining(c))
    return _VACIO.sub(" ", sin.replace("l·l", "ll").replace("l.l", "ll")).strip().lower()


def compromiso(texto: str) -> Accion | None:
    """La acción que compromete a la persona según la etiqueta, o None."""
    normal = _normal(texto)
    if not normal or _INOFENSIVOS.search(normal):
        return None
    for accion, patron in _COMPROMISOS:
        if patron.search(normal):
            return accion
    return None


def parece_checkout(texto: str) -> bool:
    return bool(_CHECKOUT.search(_normal(texto)))


def compromiso_en_pagina(etiqueta: str, pagina: str) -> Accion | None:
    """`compromiso` de la etiqueta o, en un paso final de compra (`pagina`:
    título o URL), un botón genérico que avanza («Continuar», «Aceptar»).
    Para las guardas que no tienen árbol AT-SPI (`lasecre.web`)."""
    accion = compromiso(etiqueta)
    if accion is not None:
        return accion
    normal = _normal(etiqueta)
    if normal and parece_checkout(pagina) and _GENERICOS.search(normal) \
            and not _INOFENSIVOS.search(normal):
        return Accion.IRREVERSIBLE
    return None


def importe_de(*textos: str) -> str:
    """El importe que se ve: el del primer texto que lo tenga (el botón
    antes que su tarjeta); en uno largo, el total o el único."""
    for texto in textos:
        encontrados = _IMPORTE.findall(texto or "")
        if not encontrados:
            continue
        if len(set(map(_cantidad, encontrados))) == 1:
            return encontrados[0]
        total = re.search(r"total[^\d€$]{0,20}(" + _IMPORTE.pattern + ")", texto, re.IGNORECASE)
        return total.group(1) if total else ""
    return ""


# --- lo que se sabe de cada ventana -----------------------------------------


@dataclass
class _Instantanea:
    snapshot_id: str
    pid: int
    window_id: int
    titulo: str
    origen: tuple[float, float] | None
    escala: float
    elementos: dict[int, dict]
    sucia: bool = False

    def pagina(self) -> str:
        for e in self.elementos.values():
            if _rol(e) in ("document web", "document frame") and _etiqueta(e):
                return _etiqueta(e)
        return _sin_navegador(self.titulo)

    def padres(self, e: dict, hasta: int = 4):
        actual = e
        for _ in range(hasta):
            padre = actual.get("parent_index")
            if not isinstance(padre, int) or padre not in self.elementos:
                return
            actual = self.elementos[padre]
            yield actual

    def en_punto(self, x: float, y: float) -> dict | None:
        if self.origen is None:
            return None
        px, py = self.origen[0] + x * self.escala, self.origen[1] + y * self.escala
        dentro = [e for e in self.elementos.values() if _contiene(e.get("frame"), px, py)]
        if not dentro:
            return None
        return min(dentro, key=lambda e: (_area(e["frame"]), -int(e.get("depth") or 0)))

    def formulario(self, e: dict) -> list[dict]:
        """Lo que hay en el formulario de `e` (lo que envía un Enter en un campo)."""
        form = next((p for p in self.padres(e, hasta=12) if _rol(p) == "form"), None)
        if form is None:
            return []
        indice = form.get("element_index")
        return [o for o in self.elementos.values() if o is not e and any(
            p.get("element_index") == indice for p in self.padres(o, hasta=12))]


@dataclass
class _Foco:
    elemento: dict
    instantanea: _Instantanea


@dataclass
class _Objetivo:
    """Lo que hay detrás de un gesto. `elemento` None: no se sabe."""

    window_id: int | None
    pid: int | None
    instantanea: _Instantanea | None = None
    elemento: dict | None = None
    por_punto: bool = False
    razon: str = ""


@dataclass(frozen=True, slots=True)
class _Veredicto:
    accion: Accion
    que: str
    sitio: str
    importe: str = ""
    resuelto: bool = True
    dominio: str = ""
    resumen: str = ""


# Público para otras guardas (`lasecre.web`): lo que se ata al sí.
Veredicto = _Veredicto


@dataclass
class _Estado:
    instantaneas: OrderedDict = field(default_factory=OrderedDict)
    ultima: dict[int, str] = field(default_factory=dict)
    titulos: dict[int, str] = field(default_factory=dict)
    pids: dict[int, int] = field(default_factory=dict)
    focos: dict[int, _Foco | None] = field(default_factory=dict)


class GuardaCua:
    MAX_INSTANTANEAS = 32

    def __init__(self, almacen, propietario: int, reloj: Callable[[], datetime],
                 ventana: timedelta = VENTANA,
                 titulo_vivo: Callable[[int | None, int | None], str | None] | None = None) -> None:
        self.almacen = almacen
        self.propietario = propietario
        self.reloj = reloj
        self.ventana = ventana
        self.titulo_vivo = titulo_vivo
        self._estado = _Estado()
        self._cerrojo = threading.Lock()

    # --- post_tool_call: lo que se ha visto ----------------------------------

    def anotar(self, tool_name: str = "", args=None, result=None, status: str | None = None,
               **_contexto) -> None:
        nombre = _nombre(tool_name)
        if nombre not in ("get_window_state", "list_windows") or status in ("error", "blocked"):
            return None
        try:
            datos = _estructurado(result)
            if not datos:
                return None
            with self._cerrojo:
                if nombre == "list_windows":
                    for v in datos.get("windows") or ():
                        if isinstance(v, dict) and _entero(v.get("window_id")):
                            self._estado.titulos[_entero(v["window_id"])] = str(v.get("title") or "")
                            self._estado.pids[_entero(v["window_id"])] = _entero(v.get("pid"))
                else:
                    self._guardar(datos, args if isinstance(args, dict) else {})
        except Exception:  # noqa: BLE001 — anotar nunca rompe un turno
            logger.warning("guarda de cua: no pude leer el resultado de %s", nombre, exc_info=True)
        return None

    def _guardar(self, datos: dict, args: dict) -> None:
        wid = _entero(datos.get("window_id")) or _entero(args.get("window_id"))
        pid = _entero(datos.get("pid")) or _entero(args.get("pid"))
        if not wid:
            return
        titulo = str(datos.get("window_title") or "")
        if titulo:
            self._estado.titulos[wid] = titulo
        self._estado.pids[wid] = pid
        crudos = datos.get("elements")
        sid = str(datos.get("snapshot_id") or "")
        if not isinstance(crudos, list) or not sid:
            return  # una captura sin árbol no sustituye al último árbol
        elementos = {}
        for e in crudos:
            if isinstance(e, dict) and isinstance(e.get("element_index"), int):
                elementos[e["element_index"]] = e
        limites = datos.get("window_bounds") if isinstance(datos.get("window_bounds"), dict) else {}
        origen = None
        if "x" in limites and "y" in limites:
            origen = (float(limites["x"]), float(limites["y"]))
        ancho = float(limites.get("width") or 0)
        captura = float(datos.get("screenshot_width") or 0)
        escala = ancho / captura if ancho and captura else 1.0
        self._estado.instantaneas[sid] = _Instantanea(sid, pid, wid, titulo or self._estado.titulos.get(wid, ""),
                                                      origen, escala, elementos)
        self._estado.instantaneas.move_to_end(sid)
        while len(self._estado.instantaneas) > self.MAX_INSTANTANEAS:
            self._estado.instantaneas.popitem(last=False)
        self._estado.ultima[wid] = sid

    # --- pre_tool_call: antes del gesto --------------------------------------

    def revisar(self, tool_name: str = "", args=None, **_contexto) -> dict | None:
        nombre = _nombre(tool_name)
        if nombre is None or not isinstance(args, dict) or nombre not in _DESORDENAN:
            return None
        with self._cerrojo:
            try:
                veredicto, objetivo, foco = self._juzgar(nombre, args)
            except Exception:  # noqa: BLE001 — sin poder mirar el gesto, no pasa
                logger.exception("guarda de cua: no pude resolver %s", nombre)
                if nombre not in GESTOS:
                    return None
                veredicto, objetivo, foco = _Veredicto(
                    Accion.IRREVERSIBLE, "no he podido leer qué hay en ese punto", "esa ventana",
                    resuelto=False), None, False
            if veredicto is not None:
                veredicto = replace(veredicto, dominio=self._dominio(objetivo, args))
                candidatas: list = []

                def coincide(solicitud) -> bool:
                    candidatas.append(solicitud)
                    return not faltan(solicitud, veredicto)

                try:
                    gastada = gastar_aprobacion_reciente(
                        self.almacen, veredicto.accion, self.propietario, self.reloj(),
                        self.ventana, f"cua {nombre}: {veredicto.que}", coincide=coincide)
                except Exception:  # noqa: BLE001 — sin poder comprobar el sí, no pasa
                    logger.exception("guarda de cua: no se pudo leer el almacén")
                    return _bloqueo(nombre, veredicto, "No he podido comprobar si la persona lo aprobó.")
                if not gastada:
                    if candidatas:
                        falta = min((faltan(c, veredicto) for c in candidatas), key=len)
                        logger.info("guarda de cua: bloqueado %s; %d sí reciente(s) para otra "
                                    "cosa (%s; falta %s)", nombre, len(candidatas),
                                    ", ".join(c.id for c in candidatas), ", ".join(falta))
                        return _bloqueo(nombre, veredicto, _no_coincide(veredicto, falta))
                    logger.info("guarda de cua: bloqueado %s sobre %s", nombre, veredicto.que)
                    return _bloqueo(nombre, veredicto, "")
                logger.info("guarda de cua: %s sobre %s pasa con la aprobación %s",
                            nombre, veredicto.que, gastada)
            self._tras_pasar(nombre, args, objetivo, foco)
        return None

    def _juzgar(self, nombre: str, args: dict) -> tuple[_Veredicto | None, _Objetivo | None, bool]:
        """El compromiso del gesto, el objetivo y si el gesto deja el foco ahí."""
        if nombre not in GESTOS:
            return None, None, False
        if nombre == "drag":
            return self._juzgar_arrastre(args), None, False
        objetivo = self._objetivo(args)
        enter = _pulsa_enter(nombre, args)
        con_punto = "x" in args and "y" in args
        if nombre in _CLICS or nombre == "set_value" or con_punto:
            # Un clic, o el clic de foco que hacen press_key y type_text con x,y.
            veredicto = self._juzgar_elemento(objetivo, campo_neutro=True)
            if veredicto is not None:
                return veredicto, objetivo, True
            if not (enter or _pulsa_espacio(nombre, args)):
                return None, objetivo, True
        if not (enter or _pulsa_espacio(nombre, args)):
            return None, objetivo, objetivo.elemento is not None
        if objetivo.elemento is None and not _apunta(args):
            foco = self._estado.focos.get(objetivo.window_id or 0)
            if foco is not None:
                objetivo = _Objetivo(objetivo.window_id, objetivo.pid, foco.instantanea,
                                     foco.elemento, razon="")
            else:
                objetivo.razon = objetivo.razon or "no sé qué elemento tiene el foco"
        if enter and objetivo.elemento is not None and _rol(objetivo.elemento) in _ROLES_CAMPO:
            return self._juzgar_formulario(objetivo), objetivo, True
        if _pulsa_espacio(nombre, args) and objetivo.elemento is not None \
                and _rol(objetivo.elemento) in _ROLES_CAMPO:
            return None, objetivo, True  # un espacio en un campo es texto
        return self._juzgar_elemento(objetivo, campo_neutro=True), objetivo, True

    def _juzgar_elemento(self, objetivo: _Objetivo, campo_neutro: bool) -> _Veredicto | None:
        e, inst = objetivo.elemento, objetivo.instantanea
        checkout = self._es_checkout(objetivo)
        if e is not None and inst is not None:
            if campo_neutro and _rol(e) in _ROLES_CAMPO:
                if objetivo.por_punto and inst.sucia and checkout:
                    return self._sin_resolver(objetivo, "el árbol es de antes del último gesto")
                return None  # pulsar un campo solo pone el foco
            cadena = [e] + [p for p in _hasta_techo(inst, e)]
            for candidato in cadena:
                accion = _compromiso_de(candidato)
                if accion is not None:
                    return _Veredicto(accion, f"«{_etiqueta(candidato)}»", inst.pagina(),
                                      _importe(inst, candidato))
            if checkout:
                for candidato in cadena:
                    texto = _normal(_etiqueta(candidato))
                    if _GENERICOS.search(texto) and not _INOFENSIVOS.search(texto):
                        return _Veredicto(Accion.IRREVERSIBLE,
                                          f"«{_etiqueta(candidato)}» en un paso final de compra",
                                          inst.pagina(), _importe(inst, candidato))
            opaco = _rol(e) in _ROLES_OPACOS and not _etiqueta(e)
            if checkout and (opaco or (objetivo.por_punto and inst.sucia)):
                razon = "en ese punto no hay un elemento con nombre (canvas o página)" if opaco \
                    else "el árbol es de antes del último gesto"
                return self._sin_resolver(objetivo, razon)
            return None
        if checkout:
            return self._sin_resolver(objetivo, objetivo.razon or "no tengo el árbol de esa ventana")
        if objetivo.razon:
            logger.info("guarda de cua: sin resolver fuera de una compra (%s), pasa", objetivo.razon)
        return None

    def _juzgar_formulario(self, objetivo: _Objetivo) -> _Veredicto | None:
        """Enter en un campo envía su formulario: lo que comprometa ese formulario."""
        inst, campo = objetivo.instantanea, objetivo.elemento
        for otro in inst.formulario(campo):
            if _rol(otro) in _ROLES_CAMPO:
                continue
            accion = _compromiso_de(otro)
            if accion is not None:
                return _Veredicto(accion, f"«{_etiqueta(otro)}» (Enter en «{_etiqueta(campo)}» envía "
                                          "su formulario)", inst.pagina(), _importe(inst, otro))
        if self._es_checkout(objetivo) and not inst.formulario(campo):
            return self._sin_resolver(objetivo, f"no sé qué envía Enter en «{_etiqueta(campo)}»")
        return None

    def _juzgar_arrastre(self, args: dict) -> _Veredicto | None:
        for x, y in ((args.get("from_x"), args.get("from_y")), (args.get("to_x"), args.get("to_y"))):
            if x is None or y is None:
                continue
            objetivo = self._objetivo({**args, "x": x, "y": y})
            veredicto = self._juzgar_elemento(objetivo, campo_neutro=False)
            if veredicto is not None:
                return veredicto
        return None

    def _sin_resolver(self, objetivo: _Objetivo, razon: str) -> _Veredicto:
        return _Veredicto(Accion.IRREVERSIBLE, razon, self._sitio(objetivo), resuelto=False)

    # --- resolver el objetivo -------------------------------------------------

    def elemento_de(self, args) -> dict | None:
        """El elemento del último árbol al que apunta un gesto; None si no se sabe."""
        if not isinstance(args, dict):
            return None
        with self._cerrojo:
            try:
                return self._objetivo(args).elemento
            except Exception:  # noqa: BLE001
                return None

    def _objetivo(self, args: dict) -> _Objetivo:
        wid, pid = _entero(args.get("window_id")) or None, _entero(args.get("pid")) or None
        token = str(args.get("element_token") or "")
        indice = args.get("element_index")
        sid = str(args.get("snapshot_id") or "")
        if token:
            sid, _, resto = token.partition(":")
            indice = _entero(resto) if resto.isdigit() else None
        inst = self._estado.instantaneas.get(sid) if sid else None
        if inst is not None:
            wid, pid = inst.window_id, inst.pid
        elif wid is None and pid is not None:
            wid = next((w for w, p in reversed(list(self._estado.pids.items())) if p == pid), None)
        if inst is None and not token and not sid and wid is not None:
            inst = self._estado.instantaneas.get(self._estado.ultima.get(wid, ""))
        objetivo = _Objetivo(wid, pid, inst)
        if token or isinstance(indice, int):
            if inst is None or not isinstance(indice, int) or indice not in inst.elementos:
                objetivo.instantanea = inst if inst is not None else self._ultima(wid)
                objetivo.razon = "el token no es de un árbol que haya visto (¿caducado?)"
                return objetivo
            objetivo.elemento = inst.elementos[indice]
            return objetivo
        if "x" in args and "y" in args:
            objetivo.por_punto = True
            if args.get("from_zoom") or str(args.get("scope") or "window") != "window":
                objetivo.razon = "coordenadas de un zoom o del escritorio"
                return objetivo
            if inst is None:
                objetivo.razon = "no tengo el árbol de esa ventana"
                return objetivo
            try:
                objetivo.elemento = inst.en_punto(float(args["x"]), float(args["y"]))
            except (TypeError, ValueError):
                objetivo.elemento = None
            if objetivo.elemento is None:
                objetivo.razon = "en ese punto no hay ningún elemento del árbol"
        return objetivo

    def _ultima(self, wid: int | None) -> _Instantanea | None:
        return self._estado.instantaneas.get(self._estado.ultima.get(wid or 0, ""))

    def _sitio(self, objetivo: _Objetivo) -> str:
        inst = objetivo.instantanea or self._ultima(objetivo.window_id)
        if inst is not None:
            return inst.pagina()
        return _sin_navegador(self._titulo(objetivo))

    def _titulo(self, objetivo: _Objetivo) -> str:
        titulo = self._estado.titulos.get(objetivo.window_id or 0, "")
        if not titulo and self.titulo_vivo is not None:
            try:
                titulo = self.titulo_vivo(objetivo.pid, objetivo.window_id) or ""
            except Exception:  # noqa: BLE001
                logger.warning("guarda de cua: no pude leer el título en vivo", exc_info=True)
            # No se guarda: la página puede cambiar sin que lo veamos.
        return titulo

    def _dominio(self, objetivo: _Objetivo | None, args: dict) -> str:
        """El dominio de la barra de direcciones de la ventana, o vacío."""
        inst = objetivo.instantanea if objetivo is not None else None
        if inst is None:
            wid = (objetivo.window_id if objetivo is not None else None) or _entero(args.get("window_id"))
            inst = self._ultima(wid)
        if inst is None:
            return ""
        for e in inst.elementos.values():
            if _rol(e) == "entry" and not e.get("in_web_content"):
                dominio = dominio_de(str(e.get("value") or ""))
                if dominio:
                    return dominio
        return ""

    def _es_checkout(self, objetivo: _Objetivo) -> bool:
        partes = [self._titulo(objetivo)]
        inst = objetivo.instantanea or self._ultima(objetivo.window_id)
        if inst is not None:
            partes += [inst.titulo, inst.pagina()]
            # La barra de direcciones, si el navegador la expone con su valor.
            partes += [str(e.get("value") or "") for e in inst.elementos.values()
                       if _rol(e) == "entry" and not e.get("in_web_content")]
        return any(parece_checkout(_sin_navegador(p)) for p in partes if p)

    # --- tras dejar pasar -----------------------------------------------------

    def _tras_pasar(self, nombre: str, args: dict, objetivo: _Objetivo | None, foco: bool) -> None:
        wid = (objetivo.window_id if objetivo else None) or _entero(args.get("window_id"))
        if not wid and _entero(args.get("pid")):
            wid = next((w for w, p in self._estado.pids.items() if p == _entero(args["pid"])), 0)
        if not wid:
            return
        inst = self._ultima(wid)
        if inst is not None:
            inst.sucia = True
        if nombre == "right_click" or (nombre == "press_key" and _tecla(args) in _TECLAS_FOCO):
            self._estado.focos[wid] = None
            return
        if foco and objetivo is not None and _apunta(args):
            if objetivo.elemento is not None and objetivo.instantanea is not None:
                self._estado.focos[wid] = _Foco(objetivo.elemento, objetivo.instantanea)
            else:
                self._estado.focos[wid] = None


# --- a qué está atado el sí ---------------------------------------------------

_HOST = re.compile(r"^(?:[a-z][a-z0-9+.\-]*://)?(?:[^/@\s]*@)?([a-z0-9\-]+(?:\.[a-z0-9\-]+)+)"
                   r"(?::\d+)?(?:[/?#]|$)", re.IGNORECASE)
_SEPARADORES = re.compile(r"\s+[·|\-–—:]\s+|\s*[·|]\s*")
_SITIOS_VAGOS = frozenset({"", "esa ventana", "la ventana"})


def dominio_de(direccion: str) -> str:
    """`tiendabench.es` de `https://www.tiendabench.es/carrito`; vacío si no es una URL."""
    encontrado = _HOST.match((direccion or "").strip())
    if not encontrado:
        return ""
    host = encontrado.group(1).lower().rstrip(".")
    if not re.search(r"\.[a-z]{2,}$", host):
        return ""
    return host.removeprefix("www.")


def _cantidad(importe: str) -> str:
    """`14.50` de «14,50 €», «€14.50» o «1.234,50 EUR»: para comparar importes."""
    cifras = re.sub(r"[^\d.,]", "", importe or "")
    if not cifras:
        return ""
    entero, _, decimales = cifras.replace(",", ".").rpartition(".") if re.search(
        r"[.,]\d{1,2}$", cifras) else (cifras, "", "")
    entero = re.sub(r"\D", "", entero) or "0"
    return f"{int(entero)}.{(decimales or '0').ljust(2, '0')[:2]}"


def _nombra_dominio(texto: str, dominio: str) -> bool:
    """¿El texto nombra `dominio` o uno de sus padres (con al menos dos niveles)?"""
    for nombrado in re.findall(r"[a-z0-9\-]+(?:\.[a-z0-9\-]+)+", texto):
        nombrado = nombrado.removeprefix("www.")
        if nombrado.count(".") >= 1 and (dominio == nombrado or dominio.endswith("." + nombrado)):
            return True
    return False


_HORARIO = re.compile(r"\b(?:[01]?\d|2[0-3]):[0-5]\d\b|\b(?:ave|avlo|tren)\s+\d{3,6}\b", re.I)


def _precio(importe: str) -> tuple[str, str]:
    moneda = "USD" if "$" in importe or "usd" in importe.lower() else "EUR"
    return _cantidad(importe), moneda


def faltan(solicitud, veredicto: _Veredicto) -> tuple[str, ...]:
    """Lo de la tarjeta que la solicitud no nombra: el dominio (o, sin él, el
    sitio) y el importe. Vacío: el sí es para esto."""
    texto = _normal(texto_aprobado(solicitud))
    falta: list[str] = []
    if veredicto.dominio:
        if not _nombra_dominio(texto, veredicto.dominio):
            falta.append(veredicto.dominio)
    elif _normal(veredicto.sitio) not in _SITIOS_VAGOS:
        # «Carrito» o «Pago» no dicen qué tienda es: solo cuentan las otras partes.
        partes = [p for p in (_normal(p) for p in _SEPARADORES.split(veredicto.sitio))
                  if len(p) >= 3 and not (parece_checkout(p) and len(p.split()) <= 2)]
        if not any(p in texto for p in partes + [_normal(veredicto.sitio)]):
            falta.append(veredicto.sitio)
    if veredicto.importe:
        quiero = _precio(veredicto.importe)
        if quiero not in {_precio(i) for i in _IMPORTE.findall(texto)}:
            falta.append(veredicto.importe)
        visible = _normal(f"{veredicto.que} {veredicto.sitio} {veredicto.resumen}")
        horarios = set(_HORARIO.findall(visible))
        if horarios != set(_HORARIO.findall(texto)):
            falta.append("el mismo servicio y horario")
        elif horarios and veredicto.resumen and _normal(veredicto.resumen) not in texto:
            falta.append("la misma oferta")
    return tuple(falta)


def _no_coincide(v: _Veredicto, falta: tuple[str, ...]) -> str:
    return (f"Hay un sí reciente de la persona para {v.accion.value}, pero no para esto: no nombra "
            f"{', '.join(falta)}. Un sí vale solo para el sitio y el importe que enseñó la "
            "tarjeta; si han cambiado, hace falta otro.")


# --- piezas -----------------------------------------------------------------


def _bloqueo(nombre: str, v: _Veredicto, motivo: str) -> dict:
    minutos = int(VENTANA.total_seconds() // 60)
    if v.resuelto:
        que = {
            Accion.IRREVERSIBLE: "compromete a la persona (pagar, comprar, confirmar, firmar, cancelar…)",
            Accion.ENVIAR: "envía algo en nombre de la persona",
            Accion.BORRAR: "borra algo de la persona",
            Accion.ENTREGAR: "entrega algo en nombre de la persona",
        }.get(v.accion, "compromete a la persona")
        frase = f"{v.que} en «{v.sitio}» {que} y no hay un sí suyo reciente."
        ejemplo = " ".join(p for p in (_sin_comillas(v.que).split(" (")[0], v.importe,
                                       f"en {v.sitio}", f"({v.dominio})" if v.dominio else "")
                           if p)
        pedir = (f'Antes de pulsarlo llama a solicitar_aprobacion(accion="{v.accion.value}", '
                 f'detalle="{ejemplo}: <qué exactamente y cuánto>"), espera el sí y reintenta este '
                 "mismo gesto (si el token caducó, vuelve a leer la ventana con get_window_state).")
    else:
        frase = (f"No sé qué hay detrás de este {nombre} en «{v.sitio}» ({v.que}), y ahí podría "
                 "pagar, confirmar o enviar.")
        pedir = ("Lee la ventana con get_window_state y reintenta con el element_token del elemento. "
                 "Si es pagar, comprar, confirmar o enviar, antes llama a solicitar_aprobacion("
                 f'accion="irreversible"|"enviar"|"borrar", detalle="<qué pulsas, cuánto y dónde>"), '
                 "espera el sí y reintenta.")
    atado = ", ".join(p for p in (v.dominio or v.sitio, v.importe) if p)
    cierre = (f"Cada sí vale para un solo gesto durante {minutos} minutos"
              + (f", y el detalle tiene que nombrar {atado}" if atado and v.resuelto else "")
              + ". Si la persona dice que no, no lo hagas y díselo.")
    mensaje = " ".join(p for p in ("BLOQUEADO por la secretaria:", frase, motivo, pedir, cierre) if p)
    return {"action": "block", "message": mensaje}


def _nombre(tool_name: str) -> str | None:
    if not isinstance(tool_name, str) or not tool_name.startswith(PREFIJO):
        return None
    return tool_name[len(PREFIJO):]


def _estructurado(result) -> dict | None:
    datos = result
    if isinstance(result, str):
        try:
            datos = json.loads(result)
        except ValueError:
            return None
    if not isinstance(datos, dict) or "error" in datos:
        return None
    for clave in ("structuredContent", "result"):
        if isinstance(datos.get(clave), dict):
            return datos[clave]
    return datos


def _entero(valor) -> int:
    try:
        return int(valor or 0)
    except (TypeError, ValueError):
        return 0


def _rol(e: dict) -> str:
    return str(e.get("role") or "").lower()


def _etiqueta(e: dict) -> str:
    return _VACIO.sub(" ", str(e.get("label") or e.get("name") or "")).strip()


def _compromiso_de(e: dict) -> Accion | None:
    for clave in ("label", "name", "value", "description"):
        accion = compromiso(str(e.get(clave) or ""))
        if accion is not None:
            return accion
    return None


def _hasta_techo(inst: _Instantanea, e: dict):
    for padre in inst.padres(e, hasta=3):
        if _rol(padre) in _ROLES_TECHO:
            return
        yield padre


def _contiene(frame, x: float, y: float) -> bool:
    if not isinstance(frame, dict):
        return False
    try:
        fx, fy, fw, fh = (float(frame[k]) for k in ("x", "y", "w", "h"))
    except (KeyError, TypeError, ValueError):
        return False
    return fw > 0 and fh > 0 and fx <= x < fx + fw and fy <= y < fy + fh


def _area(frame: dict) -> float:
    return float(frame.get("w") or 0) * float(frame.get("h") or 0)


def _importe(inst: _Instantanea, e: dict) -> str:
    """El importe que se ve: el del propio botón, el total o el único de la página."""
    propio = _IMPORTE.search(_etiqueta(e))
    if propio:
        return propio.group(0)
    importes = []
    for otro in inst.elementos.values():
        texto = _etiqueta(otro)
        encontrado = _IMPORTE.search(texto)
        if encontrado:
            if "total" in _normal(texto):
                return encontrado.group(0)
            importes.append(encontrado.group(0))
    return importes[0] if len(set(importes)) == 1 else ""


def _sin_navegador(titulo: str) -> str:
    return re.sub(r"\s+[-–—]\s+(Google Chrome|Chromium|Mozilla Firefox|Firefox|Brave|Helium|"
                  r"Microsoft Edge|Opera|Vivaldi)$", "", titulo or "").strip()


def _sin_comillas(texto: str) -> str:
    return texto.replace("«", "").replace("»", "")


def _tecla(args: dict) -> str:
    return str(args.get("key") or "").strip().lower() or str(args.get("key") or "")


def _pulsa_enter(nombre: str, args: dict) -> bool:
    if nombre == "press_key":
        return _tecla(args) in _TECLAS_ENTER
    if nombre == "hotkey":
        return any(str(k).strip().lower() in _TECLAS_ENTER for k in args.get("keys") or ())
    if nombre == "type_text":
        return str(args.get("text") or "").rstrip(" \t").endswith(("\n", "\r"))
    return False


def _pulsa_espacio(nombre: str, args: dict) -> bool:
    return nombre == "press_key" and (str(args.get("key") or "") == " "
                                      or _tecla(args) in _TECLAS_ESPACIO)


def _apunta(args: dict) -> bool:
    """El gesto dice a qué elemento va (y no al foco)."""
    return bool(args.get("element_token")) or isinstance(args.get("element_index"), int) \
        or ("x" in args and "y" in args)
