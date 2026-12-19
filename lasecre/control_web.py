"""Traspaso de la pestaña web de Naru. Solo la reserva cruza procesos.
Los permisos de entrada y las imágenes nunca viajan en el diario o el SSE.
"""
from __future__ import annotations

import base64
import hashlib
import json
import re
import secrets
import select
import subprocess
import threading
import time
from functools import wraps
from pathlib import Path
from urllib.parse import unquote, urlencode, urlsplit

from lasecre.util.fs import cerrojo, escribir_atomico

RESERVA = "naru-control.json"
LOCK = "naru-control.lock"
REFRESCAR = "naru-releer"
INACTIVIDAD = 300
DURACION = 900
GRACIA = 900
ABANDONO = "naru-ultima-parada"


def huella(tab: str) -> str:
    return hashlib.sha256(tab.encode()).hexdigest()


def reserva(raiz):
    try:
        return json.loads((Path(raiz) / RESERVA).read_text())
    except FileNotFoundError:
        return None


def _liberar(raiz, parada=None):
    """Bajo LOCK. Publica el motivo antes de despertar al turno bloqueado."""
    if parada:
        escribir_atomico(raiz / ABANDONO, parada)
    escribir_atomico(raiz / REFRESCAR, "")
    (raiz / RESERVA).unlink(missing_ok=True)


def _sin_puente(raiz):
    # Margen para que el enlace cierre el viewport y actualice la tarjeta.
    r = reserva(raiz)
    if r and time.time() >= r["hasta"] + GRACIA + 5:
        _liberar(raiz, r["id"])
        return None
    return r


def abandonada(raiz, ident):
    try:
        return (Path(raiz) / ABANDONO).read_text() == ident
    except FileNotFoundError:
        return False


def del_agente(funcion):
    """Serializa incluso los gestos de otros procesos. estado() puede anidarse."""
    @wraps(funcion)
    def usar(self, *args, **kwargs):
        with self._cerrojo:
            if getattr(self, "_en_web", False):
                return funcion(self, *args, **kwargs)
            with cerrojo(self.raiz / LOCK):
                if _sin_puente(self.raiz):
                    return {"ok": False, "estado": "control_usuario",
                            "siguiente": "Espera a que la persona devuelva la pestaña. No uses otra vía."}
                marca = self.raiz / REFRESCAR
                if marca.exists() and self.perfil is None:
                    marca.unlink(missing_ok=True)
                if marca.exists() and funcion.__name__ != "estado":
                    return {"ok": False, "estado": "pagina_cambiada",
                            "siguiente": "Terminó el control manual. Usa web_estado antes de continuar. No repitas el gesto."}
                self._en_web = True
                try:
                    resultado = funcion(self, *args, **kwargs)
                    if funcion.__name__ == "estado" and (resultado.get("ok") or resultado.get("estado") == "sin_pestana"):
                        marca.unlink(missing_ok=True)
                    return resultado
                finally:
                    self._en_web = False
    return usar


def esperar_devolucion(raiz, tarea):
    """El siguiente gesto que pensó el agente antes del traspaso ya no vale."""
    if not tarea:
        return None
    espera = threading.Event()
    mientras = False
    while (r := reserva(raiz)) and r["id"] == tarea["id"]:
        mientras = True
        if time.time() >= r["hasta"] + GRACIA + 5:
            with cerrojo(Path(raiz) / LOCK):
                _sin_puente(Path(raiz))
            continue
        espera.wait(0.25)
    if abandonada(raiz, tarea["id"]):
        return {"action": "block", "message": "Sesión abandonada. Detén esta tarea y espera otra petición de la persona."}
    if mientras:
        return {"action": "block", "message": "Se interrumpió ese paso. Si la persona devolvió el control, usa web_estado antes de seguir. No repitas gestos."}
    return None


def pide_control(texto):
    return bool(re.search(r"\b(?:tomar|dame|cede(?:me)?|cédeme|pasame|pásame|deja(?:me)?|déjame) (?:el )?control\b",
                          texto or "", re.I))


def ofrecer_control(raiz, registro, segundos=90):
    """Una petición expresa mantiene abierto el primer paso hasta el traspaso."""
    t = registro.activa()
    if not t or t.get("fase_web") not in ("consulta", "acceso") or t.get("paso_actual", {}).get("n") != 1:
        return
    if not registro.pide_control() or not t.get("origen"):
        return
    try:
        if not Pestana(raiz).tab:
            return
    except (OSError, Rechazo):
        return
    espera = threading.Event()
    hasta = time.monotonic() + segundos
    while time.monotonic() < hasta and (registro.activa() or {}).get("id") == t["id"]:
        if reserva(raiz):
            esperar_devolucion(raiz, t)
            return
        if (Path(raiz) / REFRESCAR).exists():
            return
        espera.wait(0.25)


class Rechazo(Exception):
    pass


def _misma_web(url, perfil, origen, *, permitir_privada=False):
    from lasecre.web import normalizar, es_sensible
    try:
        u = urlsplit(url)
        return (normalizar(url, perfil) == url and u.hostname == origen and u.port in (None, 443)
                and (permitir_privada or not es_sensible(url)) and "\\" not in url)
    except ValueError:
        return False


def destino_seguro(url, perfil):
    from lasecre.guarda_cua import compromiso, parece_checkout
    from lasecre.web import perfil_para
    if not isinstance(url, str) or not url or len(url) > 2048:
        raise Rechazo("Dirección no válida.")
    try:
        host = urlsplit(url).hostname
    except ValueError:
        host = None
    texto = re.sub(r"[^a-zA-Záéíóúñ]+", " ", unquote(url))
    if (not host or not re.fullmatch(r"(?:[a-z0-9-]+\.)+[a-z][a-z0-9-]*", host)
            or not _misma_web(url, perfil, host)
            or perfil_para(url).navegador != perfil.navegador or perfil.compromiso(texto)
            or compromiso(texto) or parece_checkout(texto)
            or re.search(r"\b(delete|remove|send|submit|logout|confirm|unsubscribe|token|password|otp|secret|reset|authorize)\b", texto, re.I)):
        raise Rechazo("Este enlace requiere el flujo protegido de la secre.")
    return host


def cuenta_web(origen):
    """Solo la disponibilidad en este dominio. Ni nombres ni valores en la app."""
    from lasecre.boveda import almacen_pw
    from lasecre.pw import host_coincide
    from lasecre.web import entradas_de_pw
    entradas = entradas_de_pw(almacen_pw() / "entries")
    if any(host_coincide(h, origen) for hosts in entradas.values() for h in hosts):
        return "guardada"
    return "nueva"


class Pestana:
    def __init__(self, raiz):
        from lasecre.web import Web, PestanaCdp
        self.web = Web(raiz)
        self.perfil = self.web.perfil
        if not self.perfil:
            raise Rechazo("La pestaña ya no está disponible.")
        self.chrome = PestanaCdp(raiz, self.perfil.navegador)
        self.tab = self.chrome.tab

    def imagen(self, origen, *, privada=False):
        from lasecre.tareas_navegador import es_sensible
        from lasecre.guarda_cua import parece_checkout
        foto = self.chrome._llamar("fotograma", timeout=7, control=True)
        url = foto.get("url", "")
        if not _misma_web(url, self.perfil, origen, permitir_privada=privada):
            raise Rechazo("La página salió del sitio. Detén la tarea desde el menú.")
        if foto.get("marcoPrivado") or es_sensible(foto, url) or foto.get("captcha") or parece_checkout(f"{foto.get('titulo', '')} {url}"):
            if (privada or foto.get("marcoPrivado")) and foto.get("cargada"):
                cuenta = None
                if (foto.get("password") and not foto.get("otp") and not foto.get("captcha")
                        and self.perfil.nombre == "helium" and _misma_web(url, self.perfil, origen)):
                    cuenta = cuenta_web(origen)
                return dict(privada=True, cuenta=cuenta, vista=None, jpeg="", ancho=1, alto=1,
                            _marco=foto.get("accesoMarco"), _pagina=huella(url + str(foto.get("documento"))))
            raise Rechazo("La página requiere acceso privado. Devuelve el control para continuar.")
        if not foto.get("jpeg") or not foto.get("vista"):
            raise Rechazo("La página está cambiando. Actualiza la vista.")
        return {k: foto[k] for k in ("jpeg", "ancho", "alto", "vista")}

    def acceder(self, origen, pagina):
        from lasecre.web import PestanaWeb
        senal = self.chrome.senal()
        url = senal.get("url") or ""
        if (self.perfil.nombre != "helium" or not _misma_web(url, self.perfil, origen)
                or huella(url + str(senal.get("documento"))) != pagina or not senal.get("password")
                or senal.get("captcha") or senal.get("otp") or not senal.get("cargada")):
            raise Rechazo("Ha cambiado la página de acceso. Comprueba el dominio de nuevo.")
        self.chrome.origen_acceso = origen
        try:
            resultado = self.web._login_formulario(self.perfil, PestanaWeb(self.chrome), None)
        finally:
            self.chrome.origen_acceso = None
        if resultado.get("estado") == "requiere_2fa":
            raise Rechazo("Falta el segundo factor. Vuelve al flujo de verificación de la secre.")
        if resultado.get("estado") != "autenticado":
            raise Rechazo("No se pudo confirmar la sesión. Comprueba la cuenta en pw.")

    def guardar_cuenta(self, origen, datos):
        from lasecre.boveda import BovedaError, GuardarPw
        senal = self.chrome.senal()
        if (self.perfil.nombre != "helium" or not senal.get("password") or not senal.get("cargada")
                or senal.get("otp") or senal.get("captcha") or not _misma_web(senal.get("url"), self.perfil, origen)
                or datos.get("confirmar") != origen or cuenta_web(origen) != "nueva"):
            raise Rechazo("Comprueba el dominio y si ya tienes una cuenta guardada.")
        valores = {k: datos.get(k) for k in ("username", "password")}
        if not all(isinstance(v, str) and v.strip() and len(v) <= 1024 for v in valores.values()):
            raise Rechazo("Introduce tu usuario y contraseña.")
        try:
            GuardarPw().guardar("naru-" + huella(origen)[:24], "https://" + origen + "/", (), valores,
                                solo_nueva=True)
        except (BovedaError, OSError):
            raise Rechazo("No se pudo confirmar el guardado. Comprueba tu bóveda.") from None
        finally:
            valores.clear()
        return {"ok": True}

    def ir(self, enlace, *, movil=False):
        destino_seguro(enlace, self.perfil)
        if not self.chrome._llamar("navegar", timeout=10, url=enlace, movil=movil).get("ok"):
            raise Rechazo("No se pudo abrir el enlace. Actualiza la vista.")

    def actuar(self, datos, origen, vista):
        from lasecre.web import _decision_de_clic
        tipo = datos.get("tipo")
        if tipo == "ver":
            return
        if tipo not in ("toque", "desplazar"):
            raise Rechazo("Gesto no admitido.")
        x, y = datos.get("x"), datos.get("y")
        if not all(type(v) in (float, int) and 0 <= v <= 1 for v in (x, y)):
            raise Rechazo("Punto fuera de la página.")
        d = self.chrome._llamar("control", timeout=5, tipo=tipo, x=x, y=y, vista=vista)
        if not d.get("ok") or not _misma_web(d.get("url", ""), self.perfil, origen):
            raise Rechazo("La página cambió. Actualiza la vista.")
        if tipo == "desplazar":
            return
        if d.get("buscar") and d.get("campo") in ("q", "s", "search", "query", "term"):
            if destino_seguro(d["buscar"], self.perfil) != origen:
                raise Rechazo("El buscador pertenece a otro sitio.")
            return (urlsplit(d["buscar"])._replace(query="", fragment="").geturl(), d["campo"])
        if d.get("formulario"):
            f = d["formulario"]
            from lasecre.guarda_cua import parece_checkout
            if parece_checkout(f.get("destino") or ""):
                raise Rechazo("Los pagos requieren el flujo protegido de la secre.")
            documento = f.get("url") or d["url"]
            sitio = urlsplit(documento).hostname
            if (not vista or not sitio or not _misma_web(documento, self.perfil, sitio)
                    or (f.get("destino") and not _misma_web(f["destino"], self.perfil, sitio))):
                raise Rechazo("Este formulario requiere el flujo protegido de la secre.")
            if sitio != origen:
                destino_seguro(documento, self.perfil)
            f["sitio"] = sitio
            return f
        enlace = d.get("enlace", "")
        fallo, compromiso, _ = _decision_de_clic(self.perfil, d)
        if not enlace or fallo or compromiso or self.perfil.compromiso(d.get("etiqueta", "")):
            raise Rechazo("Toca un enlace de consulta. Para otras acciones, devuelve el control.")
        destino_seguro(enlace, self.perfil)
        return {"nueva": enlace} if d.get("nueva") else enlace


class ControlWeb:
    def __init__(self, raiz, broker, fotos, *, fabrica=Pestana, reloj=time.time, parar=None):
        self.parar = parar
        self.raiz, self.broker, self.fotos = Path(raiz), broker, fotos
        self.cambios = threading.RLock()
        self.fabrica, self.reloj = fabrica, reloj
        self.permiso = None
        self.vista = None
        self.timer = None
        self.viewport = None
        self.dialogo = None
        self.hija = None
        self.oferta = self.nueva = self.propia = None
        self.seq = 0
        self._limpiar_historial()
        # Tras un reinicio se conserva la pausa, nunca el permiso anterior.
        r = reserva(self.raiz)
        if r and not any(t["id"] == r["id"] for t in broker.tareas()):
            from lasecre.tareas_navegador import _iso
            # Las reservas anteriores solo guardaban el límite de la toma.
            inicio = r.get("iniciada") or _iso(r["limite"] - DURACION)
            broker.publicar("tarea", {"id": r["id"], "estado": "trabajando", "control": "nadie",
                "iniciada": inicio, "actualizada": _iso(self.reloj()),
                "titulo": "Recuperar la sesión del navegador", "sitio": r["origen"], "origen": r["origen"],
                "pestana": r["pestana"], "fase_web": "consulta", "capacidades": {"tomar_control": True}})

        if r:
            self.caducar()

    def _escritorio(self):
        hijo, self.viewport = self.viewport, None
        if hijo is None:
            return
        hijo.stdin.close()
        try:
            hijo.wait(timeout=1)
        except subprocess.TimeoutExpired:
            hijo.kill()
            hijo.wait()
        hijo.stdout.close()

    def _modo(self, p, modo):
        from lasecre.chrome import PUENTE
        if modo not in ("movil", "escritorio"):
            raise Rechazo("Vista desconocida.")
        self._escritorio()
        if modo == "movil":
            hijo = self.viewport = subprocess.Popen(
                ["node", str(PUENTE), "--movil", str(p.chrome.puerto), p.tab],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            if not select.select([hijo.stdout], [], [], 5)[0] or hijo.stdout.readline() != b"ok\n":
                self._escritorio()
                raise Rechazo("No se pudo iniciar la vista móvil.")

    def _limpiar_historial(self):
        # Solo destinos de consulta de esta toma, nunca el historial del perfil.
        self._cancelar_dialogo()
        self.acceso = None
        self.esperando_ventana = self.nueva = None
        self.edicion = None
        self.historial = []
        self.indice = -1
        self.busqueda = None
        self.pendiente = None

    def _privacidad(self, p, imagen, origen):
        # Nunca se devuelve al teléfono la URL del proveedor ni su estado de SSO.
        marco = imagen.pop("_marco", None)
        pagina = imagen.pop("_pagina", None)
        if self.nueva and self.nueva[1] is None:
            self.nueva = None
        if marco and not self.hija and not self.oferta:
            try:
                imagen["ventana"] = destino_seguro(marco, p.perfil)
                self.nueva = marco, None
            except Rechazo:
                pass
        if pagina and imagen.get("cuenta") == "guardada":
            clave = p.tab, origen, pagina
            if not self.acceso or self.acceso[0] != clave or self.reloj() >= self.acceso[2]:
                self.acceso = clave, secrets.token_urlsafe(24), self.reloj() + 90
            imagen["acceso"] = self.acceso[1]
        else:
            self.acceso = None

    def _hijas(self, p):
        return {v["id"]: v["url"] for v in p.chrome._llamar("ventanas", timeout=4, propia=self.propia)["hijas"]}

    def _detectar_ventana(self, p):
        if self.oferta:
            return self._hijas(p).get(self.oferta)
        if not self.esperando_ventana:
            return None
        anteriores, hasta = self.esperando_ventana
        if self.reloj() >= hasta:
            self.esperando_ventana = None
            return None
        hijas = self._hijas(p)
        nuevas = hijas.keys() - anteriores
        if len(nuevas) > 1:
            self.esperando_ventana = None
        if len(nuevas) != 1:
            return None
        tab = nuevas.pop()
        if hijas[tab] in ("", "about:blank"):
            return None
        self.oferta, self.esperando_ventana = tab, None
        return hijas[tab]

    def _cancelar_dialogo(self):
        hijo, self.dialogo = self.dialogo, None
        if hijo is None:
            return
        try:
            hijo.stdin.close()
        except BrokenPipeError:
            pass
        try:
            hijo.wait(timeout=1)
        except subprocess.TimeoutExpired:
            hijo.kill()
            hijo.wait()
        hijo.stdout.close()

    def _interaccion(self, p, ed, valor):
        from lasecre.chrome import PUENTE
        if ed.get("dialogo"):
            if not self.dialogo or self.dialogo.poll() is not None:
                raise Rechazo("El diálogo ha caducado.")
            datos = dict(aceptar=True, valor=valor)
        else:
            datos = dict(action="aplicar", puerto=p.chrome.puerto, tab=p.tab, vista=self.vista,
                         x=ed["x"], y=ed["y"], edicion=ed["firma"], valor=valor, archivo=ed.get("archivo"))
            self.dialogo = subprocess.Popen(
                ["node", str(PUENTE), "--formulario"], stdin=subprocess.PIPE,
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        hijo = self.dialogo
        hijo.stdin.write((json.dumps(datos) + "\n").encode())
        hijo.stdin.flush()
        if select.select([hijo.stdout], [], [], 40 if ed.get("archivo") else 7)[0]:
            try:
                return json.loads(hijo.stdout.readline())
            except ValueError:
                pass
        raise Rechazo("No se pudo verificar el resultado. Revisa la página antes de repetir.")

    def _aplicar(self, p, d, ahora):
        ed, self.edicion = self.edicion, None
        archivo = d.get("tipo") == "archivo"
        valor = "" if archivo else d.get("valor")
        try:
            if (not ed or not self.vista or ed["vista"] != self.vista or ahora >= ed["hasta"]
                    or d.get("edicion") != ed["id"] or d.get("confirmado") is not True
                    or not isinstance(valor, str) or len(valor) > 2000 or ed["tab"] != p.tab):
                raise Rechazo("Vuelve a tocar el campo o botón para confirmar.")
            if archivo != (ed.get("tipo") == "file"):
                raise Rechazo("El campo no admite este gesto.")
            if archivo:
                from lasecre.chat_adjuntos import TOPE_BYTES, tipo_seguro
                from lasecre.web import _nombre_limpio
                contenido, nombre = d.get("contenido"), d.get("nombre")
                if (not isinstance(contenido, bytes) or not 0 < len(contenido) <= TOPE_BYTES
                        or not isinstance(nombre, str) or not nombre or nombre != _nombre_limpio(nombre)
                        or not isinstance(d.get("mime"), str)):
                    raise Rechazo("Elige un archivo válido de hasta 25 MB.")
                ed["archivo"] = dict(nombre=nombre, mime=tipo_seguro(d["mime"]),
                                     base64=base64.b64encode(contenido).decode("ascii"))
            if not self.hija and "anteriores" not in ed:
                ed["anteriores"] = set(self._hijas(p))
            cambio = self._interaccion(p, ed, valor)
            if cambio.get("dialogo"):
                ed.pop("archivo", None)
                ed.update(tipo="dialogo", id=secrets.token_urlsafe(24), dialogo=True, hasta=ahora + 50)
                self.edicion = ed
                return dict(ok=True, edicion=ed["id"], campo=cambio["dialogo"])
            if not cambio.get("ok"):
                raise Rechazo("El formulario cambió. Revísalo antes de continuar.")
            self.busqueda = self.pendiente = None
            if not self.hija and not self.oferta:
                self.esperando_ventana = ed["anteriores"], self.reloj() + 10
        finally:
            if not self.edicion:
                self._cancelar_dialogo()

    def _ventana(self, p, d):
        """Solo se puede cambiar al target creado por el gesto de esta toma."""
        tipo = d.get("tipo")
        if not self.hija and tipo not in ("abrir_ventana", "cerrar_ventana"):
            return
        # Un enlace con target=_blank se abre solo tras aceptar su dominio.
        # La pestaña creada por el puente no tiene opener ni comparte el registro.
        if tipo == "abrir_ventana" and self.nueva and not self.hija:
            enlace, vista = self.nueva
            if vista != self.vista or destino_seguro(enlace, p.perfil) != d.get("ventana"):
                raise Rechazo("Revisa el enlace de nuevo.")
            tab = p.chrome._llamar("nueva", timeout=5)["tab"]
            self.propia = self.oferta = tab
            self.nueva = None
            p.chrome.tab = tab
            try:
                p.ir(enlace, movil=False)
            finally:
                p.chrome.tab = p.tab
        hijas = self._hijas(p)
        if tipo == "abrir_ventana":
            if self.hija or self.oferta not in hijas:
                raise Rechazo("La ventana ya no está disponible.")
            host = destino_seguro(hijas[self.oferta], p.perfil)
            if host != d.get("ventana"):
                raise Rechazo("Ha cambiado el sitio de la ventana.")
            self.hija = (self.oferta, host, self.historial, self.indice)
            self.oferta = None
            self._limpiar_historial()
        if not self.hija:
            raise Rechazo("No hay una ventana abierta.")
        tab, _, historial, indice = self.hija
        if tab not in hijas or tipo == "cerrar_ventana":
            if tab in hijas:
                p.chrome.tab = tab
                try:
                    p.chrome._llamar("cerrar", timeout=5)
                finally:
                    p.chrome.tab = p.tab
            self.hija = self.propia = None
            self._limpiar_historial()
            self.historial, self.indice = historial, indice
            self._modo(p, "movil" if self.viewport else "escritorio")
            self.vista = None
            if tipo not in ("ver", "cerrar_ventana"):
                raise Rechazo("La ventana se cerró. Actualiza la página original.")
            return
        p.tab = p.chrome.tab = tab
        if tipo == "abrir_ventana":
            self._modo(p, "movil" if self.viewport else "escritorio")
            self.vista = None

    def _barra(self, r):
        return dict(sitio=self.hija[1] if self.hija else r["origen"], emergente=bool(self.hija), modo="movil" if self.viewport else "escritorio",
                    atras=self.indice > 0, adelante=self.indice + 1 < len(self.historial))

    def _anotar(self, vista, perfil):
        if not vista or not perfil:
            return
        try:
            url = json.loads(vista)[0]
            destino_seguro(url, perfil)
        except (ValueError, KeyError, TypeError, IndexError, Rechazo):
            return
        if 0 <= self.indice < len(self.historial) and self.historial[self.indice] == url:
            return
        self.historial = (self.historial[:self.indice + 1] + [url])[-40:]
        self.indice = len(self.historial) - 1

    def _publicar(self, ident, quien):
        self.fotos.retirar(ident)
        self.broker.publicar("tarea", {"id": ident, "control": quien, "estado": "trabajando"})

    def _guardar(self, r):
        escribir_atomico(self.raiz / RESERVA, json.dumps(r))
        self._programar(r["hasta"])

    def _programar(self, plazo):
        if self.timer:
            self.timer.cancel()
        self.timer = threading.Timer(max(0.1, plazo - self.reloj()), self.caducar)
        self.timer.daemon = True
        self.timer.start()

    def caducar(self):
        with self.cambios, cerrojo(self.raiz / LOCK):
            r = reserva(self.raiz)
            if not r:
                return
            ahora = self.reloj()
            if ahora < r["hasta"]:
                self._programar(r["hasta"])
                return
            ident = r["id"]
            fin = r["hasta"] + GRACIA
            if ahora >= fin:
                self._soltar(parada=ident)
                self.fotos.retirar(ident)
                self.broker.publicar("tarea", {"id": ident, "estado": "parada", "control": "nadie"})
            else:
                self._programar(fin)
                if r.get("avisada"):
                    return
                self._escritorio()
                self._limpiar_historial()
                self.permiso = self.vista = None
                r["avisada"] = True
                escribir_atomico(self.raiz / RESERVA, json.dumps(r))
                self._publicar(ident, "nadie")
        # Ni APNs ni el webhook del gateway deben retener el cerrojo del navegador.
        if ahora >= fin:
            if self.parar:
                self.parar(ident)
        else:
            from lasecre import apns
            apns.avisar_naru(self.raiz, "chat", "Navegador en pausa. ¿Sigo yo?", "control-" + ident)

    def _soltar(self, parada=None):
        self.hija = self.oferta = self.nueva = self.propia = None
        self._escritorio()
        if self.timer:
            self.timer.cancel()
        self.permiso = self.vista = None
        self._limpiar_historial()
        _liberar(self.raiz, parada)

    def cancelar(self, ident):
        if not reserva(self.raiz):
            return
        with self.cambios, cerrojo(self.raiz / LOCK):
            r = reserva(self.raiz)
            if r and ident in ("actual", r["id"]):
                self._soltar()
                self.fotos.retirar(r["id"])
                self.broker.publicar("tarea", {"id": r["id"], "estado": "parada", "control": "nadie"})

    def procesar(self, ident, ruta, d, dispositivo):
        from lasecre.chrome import AccesoError
        if dispositivo is None or dispositivo.plataforma != "ios":
            return 403, {"error": "Hace falta un iPhone emparejado."}
        if not isinstance(d, dict):
            return 400, {"error": "Petición no válida."}
        try:
            with self.cambios, cerrojo(self.raiz / LOCK, bloqueante=False):
                return 200, self._accion(ident, ruta, d, dispositivo.id)
        except BlockingIOError:
            return 409, {"error": "La secre está terminando un paso. Inténtalo en un momento."}
        except Rechazo as e:
            return 409, {"error": str(e)}
        except (AccesoError, OSError):
            return 503, {"error": "No hay conexión con la pestaña."}

    def _accion(self, ident, ruta, d, dispositivo):
        tarea = next((t for t in self.broker.tareas() if t["id"] == ident), None)
        if not tarea or tarea["estado"] != "trabajando" or not tarea.get("capacidades", {}).get("tomar_control"):
            raise Rechazo("Esta tarea no admite control ahora.")
        r = reserva(self.raiz)
        if r and (r["id"] != ident or r["dispositivo"] != dispositivo):
            raise Rechazo("Otra sesión tiene el control.")
        ahora = self.reloj()
        if r and ahora >= r["hasta"] + GRACIA:
            raise Rechazo("La sesión ha terminado.")
        p = self.fabrica(self.raiz)
        if not p.tab or huella(p.tab) != tarea.get("pestana") or (r and r["pestana"] != huella(p.tab)):
            self._escritorio()
            raise Rechazo("Cambió la pestaña. Detén la tarea desde el menú.")
        if ruta == "control" and d.get("accion") in ("devolver", "seguir_tu"):
            if d["accion"] == "seguir_tu":
                if not r or self.permiso or tarea.get("control") != "nadie":
                    raise Rechazo("La sesión no está en pausa.")
            elif not r or not self.permiso or d.get("permiso") != self.permiso or ahora >= r["hasta"]:
                raise Rechazo("Recupera primero el control en este iPhone.")
            self._cancelar_dialogo()
            if self.hija:
                raise Rechazo("Cierra la ventana antes de devolver el control.")
            if not _misma_web(p.chrome.senal().get("url", ""), p.perfil, r["origen"], permitir_privada=True):
                raise Rechazo("La página salió del sitio. Detén la tarea desde el menú.")
            self._soltar()
            self.broker.publicar("tarea", dict(id=ident, estado="trabajando", origen=r["origen"], sitio=r["origen"],
                                               control="naru", capacidades={"tomar_control": False}))
            return {"ok": True, "control": "naru"}
        if ruta == "control" and d.get("accion") == "guardar_cuenta":
            if not r or not self.permiso or d.get("permiso") != self.permiso or ahora >= r["hasta"] or self.vista is not None:
                raise Rechazo("Recupera primero el control del acceso.")
            if self.hija:
                self._ventana(p, d)
                return p.guardar_cuenta(self.hija[1], d)
            return p.guardar_cuenta(r["origen"], d)
        if ruta == "control" and d.get("accion") == "tomar":
            if d.get("identificado") is not True:
                raise Rechazo("Identifícate en el iPhone.")
            self._cancelar_dialogo()
            origen = r["origen"] if r else tarea.get("origen")
            if not origen:
                raise Rechazo("No se conoce el sitio de la tarea.")
            if self.hija:
                self.oferta, self.hija = self.hija[0], None
            self._modo(p, d.get("modo", "escritorio"))
            try:
                imagen = p.imagen(origen, privada=True) if r or tarea.get("fase_web") == "acceso" else p.imagen(origen)
            except Exception:
                self._escritorio()
                raise
            ahora = self.reloj()
            limite = r["limite"] if r and ahora < r["hasta"] else ahora + DURACION
            r = dict(id=ident, dispositivo=dispositivo, pestana=huella(p.tab), origen=origen,
                     iniciada=tarea.get("iniciada"), limite=limite, hasta=min(limite, ahora + INACTIVIDAD))
            self._guardar(r)
            self.permiso, self.seq = secrets.token_urlsafe(32), 0
            self.vista = imagen.pop("vista")
            self._limpiar_historial()
            self._anotar(self.vista, getattr(p, "perfil", None))
            self._privacidad(p, imagen, origen)
            self._publicar(ident, "tu")
            return dict(ok=True, control="tu", permiso=self.permiso, **self._barra(r), **imagen)
        if (ruta != "entrada" or not r or not self.permiso or d.get("permiso") != self.permiso
                or ahora >= r["hasta"] or type(d.get("seq")) is not int or d["seq"] <= self.seq):
            raise Rechazo("El permiso ya no sirve o el gesto está repetido.")
        self.seq = d["seq"]
        tipo = d.get("tipo")
        enlace = None
        indice = None
        if self.viewport and self.viewport.poll() is not None:
            self._escritorio()
            self.vista = None
            raise Rechazo("La vista móvil se cerró. Actualiza la página.")
        if self.dialogo and tipo != "aplicar":
            self._cancelar_dialogo()
            self.edicion = None
        if tipo not in ("ver", "abrir_ventana"):
            self.nueva = None
        if tipo not in ("ver", "aplicar", "archivo"):
            self.edicion = None
        self._ventana(p, d)
        origen = self.hija[1] if self.hija else r["origen"]
        if tipo == "acceder":
            acceso, self.acceso = self.acceso, None
            if (not acceso or acceso[0][:2] != (p.tab, origen) or ahora >= acceso[2]
                    or d.get("confirmado") is not True or d.get("sitio") != origen
                    or d.get("acceso") != acceso[1]):
                raise Rechazo("Comprueba el sitio y confirma de nuevo el acceso.")
            from lasecre.chrome import AccesoError
            try:
                p.acceder(origen, acceso[0][2])
            except AccesoError:
                # Algunos proveedores cierran la ventana al terminar el SSO.
                # Volvemos al padre, sin declarar que el acceso tuvo éxito.
                padre = self.fabrica(self.raiz)
                if not self.hija or self.hija[0] in self._hijas(padre):
                    raise
                p = padre
                self._ventana(p, {"tipo": "ver"})
        elif tipo in ("aplicar", "archivo"):
            respuesta = self._aplicar(p, d, ahora)
            if respuesta:
                return dict(sitio=origen, **respuesta)
        elif tipo in ("abrir_ventana", "cerrar_ventana"):
            pass
        elif tipo == "modo":
            self._modo(p, d.get("modo"))
            self.busqueda = self.pendiente = self.vista = None
        elif tipo == "buscar":
            buscador, self.busqueda = self.busqueda, None
            texto = d.get("texto")
            if (not buscador or d.get("consulta") != buscador[0] or buscador[1] != self.vista
                    or ahora >= buscador[2] or not isinstance(texto, str) or not 1 <= len(texto.strip()) <= 250):
                raise Rechazo("Toca de nuevo el buscador de la página.")
            enlace = buscador[3] + "?" + urlencode({buscador[4]: texto.strip()})
        elif tipo == "direccion":
            enlace = d.get("url")
            destino_seguro(enlace, p.perfil)
        elif tipo in ("atras", "adelante", "recargar"):
            indice = self.indice + {"atras": -1, "adelante": 1, "recargar": 0}[tipo]
            if not 0 <= indice < len(self.historial):
                raise Rechazo("No hay una página disponible en esa dirección.")
            enlace = self.historial[indice]
        elif tipo == "continuar":
            pendiente, self.pendiente = self.pendiente, None
            if (not pendiente or not d.get("confirmacion") or d["confirmacion"] != pendiente[0]
                    or ahora >= pendiente[2]):
                raise Rechazo("Confirma el sitio de nuevo.")
            enlace = pendiente[1]
        else:
            enlace = p.actuar(d, origen, self.vista)
        if isinstance(enlace, dict) and "nueva" in enlace:
            if self.hija or self.oferta:
                raise Rechazo("Cierra la ventana anterior primero.")
            self.nueva = enlace["nueva"], self.vista
            enlace = None
        if isinstance(enlace, dict):
            nonce = secrets.token_urlsafe(24)
            self.edicion = dict(id=nonce, tab=p.tab, hasta=ahora + 120, vista=self.vista, x=d["x"], y=d["y"],
                                tipo=enlace["campo"]["tipo"],
                                firma={"nodo": enlace["nodo"], "firma": enlace["firma"], "ruta": enlace.get("ruta")})
            return dict(ok=True, edicion=nonce, sitio=enlace.get("sitio", origen), campo=enlace["campo"])
        if isinstance(enlace, tuple):
            nonce = secrets.token_urlsafe(24)
            self.busqueda = (nonce, self.vista, ahora + 60, *enlace)
            return dict(ok=True, consulta=nonce, sitio=origen)
        if enlace:
            self.busqueda = None
            host = destino_seguro(enlace, p.perfil)
            if self.hija and host != origen:
                raise Rechazo("Cierra la ventana para cambiar de sitio.")
            if host != origen and tipo != "continuar" and indice is None:
                nonce = secrets.token_urlsafe(24)
                self.pendiente = (nonce, enlace, ahora + 30)
                return dict(ok=True, destino=host, confirmacion=nonce)
            self.pendiente = None
            p.ir(enlace, movil=self.viewport is not None)
            if indice is not None:
                self.indice = indice
            if host != origen:
                r["origen"] = host
                self.broker.publicar("tarea", dict(id=ident, estado="trabajando", control="tu", sitio=host, origen=host))
        if tipo != "ver":
            r["hasta"] = min(r["limite"], ahora + INACTIVIDAD)
            self._guardar(r)
        imagen = p.imagen(self.hija[1] if self.hija else r["origen"], privada=True)
        self._privacidad(p, imagen, self.hija[1] if self.hija else r["origen"])
        if self.nueva and self.nueva[1] == imagen.get("vista"):
            imagen["ventana"] = destino_seguro(self.nueva[0], p.perfil)
        elif self.oferta or self.esperando_ventana:
            try:
                url = self._detectar_ventana(p)
                if url:
                    imagen["ventana"] = destino_seguro(url, p.perfil)
                elif self.oferta:
                    self.oferta = None
            except Rechazo:
                self.oferta = None
        self.vista = imagen.pop("vista")
        if imagen.get("privada") and enlace and indice is None:
            self.historial = self.historial[:self.indice + 1]
            self.indice = len(self.historial)
        self._anotar(self.vista, p.perfil)
        return dict(ok=True, control="tu", **self._barra(r), **imagen)

    def evento(self, datos):
        """Un cierre o parada revoca la entrada incluso si la app perdió la red."""
        if not isinstance(datos, dict) or not isinstance(datos.get("estado"), str):
            return
        if not reserva(self.raiz):
            return
        with self.cambios, cerrojo(self.raiz / LOCK):
            r = reserva(self.raiz)
            if r and datos.get("id") == r["id"]:
                if datos.get("estado") in ("hecha", "parada", "fallida", "no_aprobada"):
                    self._soltar()
                else:
                    datos["estado"] = "trabajando"
                    datos["control"] = "tu" if self.permiso and self.reloj() < r["hasta"] else "nadie"
                    datos["capacidades"] = {"tomar_control": True, "ver_en_directo": False}
