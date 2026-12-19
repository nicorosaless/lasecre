"""La tarea del navegador que ve la app: tarea, pasos, fotograma y parar.

Contrato en `docs/app-secre/contrato-navegador.md` (§2, §3; fases 2 y 3 del §6).
Dos piezas, sin red y solo con la biblioteca estándar:

- `TareasNavegador` vive en el gateway (lo alimentan los hooks del plugin).
  Cuando un turno usa `web_*`, el Chrome de la secre (las herramientas de
  navegador de un módulo) o computer use, abre **una**
  tarea (un solo navegador a la vez) y emite por `publicar(tipo, datos)` un
  evento `tarea` (último valor por id) y uno `paso` por herramienta, con la
  frase de `narracion.frase_o_nombre`. Tras cada paso web pide un fotograma
  (`capturar(pestana)`, el puente CDP) en un hilo aparte y lo emite como
  `fotograma` con su JPEG en base64; si la página es sensible, sin JPEG.
  `parar()` deja la tarea en `parada`: el cierre interrumpido que llega
  después no la pisa.
- `Fotogramas` vive en el enlace: guarda en memoria el último JPEG de cada
  tarea y lo cambia por una `url` de un solo fotograma que caduca a los
  `CADUCA_FOTOGRAMA_S`. Ningún fotograma toca el disco (decisión de la persona) y
  la imagen nunca viaja por el SSE.

Sensible (§3) = página de verificación (DOM con contraseña, código o QR, o
título y URL de login) ∪ `web.es_sensible(url)` (bancos, pagos, seguridad de
la cuenta) ∪ navegación en curso (el DOM aún no se ha comprobado).
"""

from __future__ import annotations

import base64
import binascii
import json
import logging
import re
from pathlib import Path
import secrets
import threading
import time
from datetime import datetime, timezone
from typing import Callable
from urllib.parse import urlsplit

logger = logging.getLogger(__name__)

CADUCA_FOTOGRAMA_S = 60.0
MAX_JPEG = 400 * 1024
LARGO_TITULO = 80
TIPOS_EVENTO = ("tarea", "paso", "fotograma")
_ID_TAREA = re.compile(r"nav-[0-9A-Za-z-]{1,40}")
_CUA = "mcp__cua__"
_SECRE = "mcp__secretaria__"
# Herramientas de cua que solo miran (como `progreso._LECTURAS`): no son un paso.
_CUA_LECTURAS = frozenset({
    "list_apps", "list_windows", "get_window_state", "get_desktop_state", "zoom",
    "clipboard_read", "get_accessibility_tree", "get_screen_size", "verify_state",
    "get_cursor_position", "get_config", "list_sessions", "get_session_state",
})
_WEB_SIGUE = frozenset({"web_estado", "web_pulsar", "web_escribir", "web_elegir", "web_subir",
                        "web_descargar", "web_login", "web_captura", "web_cerrar"})
MOTIVO_CORTE = "Se cortó antes de acabar."


def _iso(segundos: float) -> str:
    return datetime.fromtimestamp(segundos, timezone.utc).isoformat(timespec="seconds")


def _host(url) -> str:
    try:
        host = (urlsplit(url).hostname or "") if isinstance(url, str) else ""
    except ValueError:
        return ""
    return host[4:] if host.startswith("www.") else host


def _del_chrome_de_modulos() -> frozenset[str]:
    """Las herramientas de los módulos que mueven el Chrome de la secre (`Modulo.navegador`)."""
    from lasecre import modulo

    return frozenset().union(*(m.navegador for m in modulo.MODULOS.values()))


def navegador_de(nombre: str, args: dict | None) -> str | None:
    """`secre` (el Chrome propio, con sus sesiones), `helium` o `escritorio`
    si la herramienta usa un navegador o el escritorio; `""` si sigue en el de
    la tarea en curso; None si no es del navegador."""
    args = args if isinstance(args, dict) else {}
    nombre = str(nombre or "")
    if nombre == "tool_call" and isinstance(args.get("name"), str):
        return navegador_de(args["name"], args.get("arguments"))
    if nombre.startswith(_CUA):
        return None if nombre[len(_CUA):] in _CUA_LECTURAS else "escritorio"
    if not nombre.startswith(_SECRE):
        return None
    base = nombre[len(_SECRE):]
    if base in _del_chrome_de_modulos():
        return "secre"
    if base == "escritorio_tomar":
        return "escritorio"
    if base == "web_abrir":
        from lasecre.web import PERFILES, perfil_para

        nombre_perfil = args.get("perfil")
        perfil = next((p for p in PERFILES if p.nombre == nombre_perfil), None) \
            or perfil_para(str(args.get("url") or ""))
        return "secre" if perfil.navegador == "secre" else "helium"
    if base in _WEB_SIGUE:
        return ""
    return None


def pestana_de(nombre: str, args: dict | None) -> str | None:
    """Qué pestaña se fotografía tras el paso: `chrome-secre` (la del Chrome
    de la secre que mueven los módulos), `secre` o `helium` (las propias de
    `web_*`); `""` si sigue la de antes; None en el escritorio o fuera del
    navegador."""
    navegador = navegador_de(nombre, args)
    if navegador in (None, "escritorio"):
        return None
    base = str(nombre).split("__")[-1]
    if base in _del_chrome_de_modulos():
        return "chrome-secre"
    return {"secre": "secre", "helium": "helium"}.get(navegador, "")


def capturar_pestana(raiz, pestana: str) -> dict | None:
    """Lo que enseña ahora esa pestaña (`secre-cdp.mjs`, acción `fotograma`),
    o None si no hay pestaña. Solo en memoria."""
    from lasecre.chrome import AccesoError, ChromeLocal
    from lasecre.web import PestanaCdp

    chrome = ChromeLocal(raiz) if pestana == "chrome-secre" else PestanaCdp(raiz, pestana)
    if chrome.tab is None:
        return None
    try:
        from lasecre.control_web import LOCK, reserva
        from lasecre.util.fs import cerrojo
        with cerrojo(Path(raiz) / LOCK, bloqueante=False):
            if not reserva(raiz):
                return chrome._llamar("fotograma", timeout=15)
    except (AccesoError, BlockingIOError):
        return None


def es_sensible(senal: dict | None, url: str) -> bool:
    """¿El fotograma se tapa? Falla cerrado: sin DOM comprobado, sí."""
    from lasecre.progreso import es_pagina_web_de_verificacion
    from lasecre.web import es_sensible as host_sensible

    if not isinstance(senal, dict) or senal.get("cargada") is not True:
        return True
    return es_pagina_web_de_verificacion(url, str(senal.get("titulo") or ""), senal) \
        or host_sensible(url)


def _titulo(texto: str) -> str:
    from lasecre.avisos import sin_codigos

    limpio = " ".join(sin_codigos(str(texto or "")).split())
    if len(limpio) > LARGO_TITULO:
        limpio = limpio[: LARGO_TITULO - 1].rstrip() + "…"
    return limpio or "Una tarea en el navegador"


def _frase(nombre: str, args: dict | None) -> str:
    from lasecre.avisos import sin_codigos
    from lasecre.narracion import frase_o_nombre

    frase = " ".join(sin_codigos(frase_o_nombre(nombre, args)).split())
    return (frase[:1].upper() + frase[1:])[:160]


class TareasNavegador:
    """La tarea del navegador del turno en curso (una a la vez)."""

    def __init__(self, publicar: Callable[[str, dict], object], *,
                 capturar: Callable[[str], dict | None] | None = None,
                 lanzar: Callable[[Callable[[], None]], None] | None = None,
                 reloj: Callable[[], float] = time.time) -> None:
        self._publicar = publicar
        self._capturar = capturar
        self._lanzar = lanzar or (lambda f: threading.Thread(
            target=f, name="secre-fotograma", daemon=True).start())
        self._reloj = reloj
        self._cerrojo = threading.Lock()
        self._control = set()
        self._titulos: dict[str, str] = {}
        self._tarea: dict | None = None
        self._turno = ""

    # el turno ----------------------------------------------------------------------

    def abrir_turno(self, turno: str, mensaje: str = "") -> None:
        cerrada = None
        with self._cerrojo:
            if self._tarea is not None and self._turno != turno:
                cerrada = self._cerrar("hecha")
            from lasecre.control_web import pide_control
            if pide_control(mensaje):
                self._control.add(turno)
            self._titulos[turno] = _titulo(mensaje)
            while len(self._titulos) > 20:
                antiguo = next(iter(self._titulos))
                self._control.discard(antiguo)
                self._titulos.pop(antiguo)
        self._emitir("tarea", cerrada)

    def cerrar_turno(self, turno: str, *, interrumpido: bool) -> None:
        with self._cerrojo:
            self._control.discard(turno)
            self._titulos.pop(turno, None)
            if self._tarea is None or self._turno != turno:
                return
            error = self._tarea.get("_error")
            motivo = MOTIVO_CORTE if interrumpido else error
            tarea = self._cerrar("fallida" if motivo else "hecha", motivo)
        self._emitir("tarea", tarea)

    def pide_control(self):
        with self._cerrojo:
            return self._turno in self._control

    def activa(self) -> dict | None:
        with self._cerrojo:
            return self._vista(self._tarea) if self._tarea is not None else None

    def parar(self, ident: str = "actual") -> str | None:
        """La tarea en curso pasa a `parada`. Su id, o None si no había."""
        with self._cerrojo:
            if self._tarea is None or ident not in ("actual", self._tarea["id"]):
                return None
            tarea = self._cerrar("parada")
        self._emitir("tarea", tarea)
        return tarea["id"]

    # los pasos ----------------------------------------------------------------------

    def empezar_paso(self, turno: str, nombre: str, args: dict | None) -> None:
        if nombre == "tool_call" and isinstance(args, dict):
            nombre, args = args.get("name", ""), args.get("arguments")
        if nombre in (_SECRE + "pedir_dato", _SECRE + "pedir_secreto") and isinstance(args, dict) and (
                args.get("destino") == "chrome" and args.get("pestana") == "web"):
            with self._cerrojo:
                if self._tarea and self._turno == turno:
                    self._tarea["_espera_web"] = True
            return
        navegador = navegador_de(nombre, args)
        if navegador is None:
            return
        ahora = self._reloj()
        url = (args or {}).get("url") if isinstance(args, dict) else None
        with self._cerrojo:
            nueva = None
            if self._tarea is None or self._turno != turno:
                if not navegador and self._tarea is None:
                    navegador = "helium"  # un `web_*` sin `web_abrir` en este turno
                nueva = self._tarea_nueva(turno, navegador or "helium", ahora)
            tarea = self._tarea
            pestana = pestana_de(nombre, args)
            if pestana:
                tarea["_pestana"] = pestana
            elif pestana is None:
                tarea["_pestana"] = None
            if navegador and navegador != tarea["navegador"]:
                tarea["navegador"] = navegador
            if _host(url):
                tarea["sitio"] = _host(url)
            elif navegador == "escritorio" and not tarea["sitio"]:
                tarea["sitio"] = "el escritorio"
            if nombre == _SECRE + "web_abrir":
                tarea["fase_web"] = "abriendo"
            elif nombre == _SECRE + "web_cerrar":
                tarea["fase_web"] = "cerrando"
            elif nombre == _SECRE + "web_login":
                tarea["fase_web"] = "acceso"
            elif navegador == "escritorio":
                tarea.pop("fase_web", None)
            if tarea.get("fase_web") != "cerrando":
                tarea.pop("_error", None)
            tarea["_herramienta"] = nombre
            paso = {"tarea_id": tarea["id"], "n": (tarea["paso_actual"] or {}).get("n", 0) + 1,
                    "frase": _frase(nombre, args), "sitio": tarea["sitio"],
                    "empezado": _iso(ahora), "segundos": 0, "resultado": None,
                    "agente": "naru", "_t": ahora}
            tarea["paso_actual"] = paso
            tarea["actualizada"] = _iso(ahora)
            vista = self._vista(tarea)
        if nueva is not None:
            self._emitir("tarea", nueva)
        self._emitir("tarea", vista)
        self._emitir("paso", vista["paso_actual"])

    def pedir_verificacion(self, cajita_id: str, asunto: str) -> None:
        """Solo la petición que espera la pestaña web. El token va por otro canal."""
        with self._cerrojo:
            t = self._tarea
            if not t or not t.get("_espera_web"):
                return
            host = re.search(r"\(([a-zA-Z0-9.-]+)\)$", asunto)
            if not host or _host("https://" + host[1]) != t["sitio"]:
                return
            t.update(estado="esperandote", fase_web="verificacion", cajita_id=cajita_id,
                     actualizada=_iso(self._reloj()))
            vista = self._vista(t)
        self._emitir("tarea", vista)

    def acabar_paso(self, turno: str, nombre: str, *, ok: bool, resultado=None) -> None:
        if nombre in (_SECRE + "pedir_dato", _SECRE + "pedir_secreto"):
            with self._cerrojo:
                t = self._tarea
                if not t or self._turno != turno or not t.pop("_espera_web", False):
                    return
                t.pop("cajita_id", None)
                t.update(estado="trabajando", fase_web="comprobando", actualizada=_iso(self._reloj()))
                vista = self._vista(t)
            self._emitir("tarea", vista)
            return
        if navegador_de(nombre, None) is None:
            return
        if isinstance(resultado, str):
            try:
                resultado = json.loads(resultado)
            except ValueError:
                resultado = None
        datos = resultado if isinstance(resultado, dict) else {}
        if isinstance(datos.get("structuredContent"), dict):
            datos = datos["structuredContent"]
        ok = ok and datos.get("ok") is not False
        ahora = self._reloj()
        with self._cerrojo:
            tarea = self._tarea
            if tarea is None or self._turno != turno or tarea["paso_actual"] is None:
                return
            if tarea.get("_herramienta") != nombre:
                return
            paso = tarea["paso_actual"]
            cierre = nombre == _SECRE + "web_cerrar"
            if cierre:
                ok = ok and datos.get("estado") == "cerrada"
                tarea["fase_web"] = "cerrada" if ok else "cierre_pendiente"
                if not ok:
                    tarea["_error"] = "No se pudo confirmar el cierre de la pestaña."
            elif nombre.startswith(_SECRE + "web_"):
                if datos.get("estado") in ("requiere_2fa", "login_pendiente", "sin_credenciales", "login_rechazado"):
                    tarea["fase_web"] = "acceso"
                    tarea["_error"] = "Falta completar el acceso."
                elif not ok:
                    tarea["_error"] = "El navegador no pudo completar el paso."
                    tarea["fase_web"] = "error"
                elif datos.get("ok") is True:
                    tarea.pop("_error", None)
                    if _host(datos.get("url")):
                        tarea["sitio"] = _host(datos["url"])
                        tarea["origen"] = urlsplit(datos["url"]).hostname
                    if datos.get("captcha") or datos.get("verificacion"):
                        tarea["fase_web"] = "acceso"
                    elif datos.get("estado") == "autenticado" or datos.get("verificacion") is False:
                        tarea["fase_web"] = "consulta"
                    else:
                        tarea["fase_web"] = "trabajando"
            paso["resultado"] = "ok" if ok else "error"
            paso["segundos"] = max(0, round(ahora - paso["_t"]))
            tarea["actualizada"] = _iso(ahora)
            vista = self._vista(tarea)
            pestana = tarea.get("_pestana") or ("helium" if tarea["navegador"] == "helium"
                                                else None)
            tarea_id = tarea["id"]
        if datos and "fase_web" in vista:
            self._emitir("tarea", vista)
        self._emitir("paso", vista["paso_actual"])
        if pestana and ok and not cierre and vista.get("fase_web") != "acceso" and self._capturar is not None:
            self._lanzar(lambda: self._fotograma(tarea_id, pestana, paso["n"]))

    # el fotograma ------------------------------------------------------------------------

    def _fotograma(self, tarea_id: str, pestana: str, n: int) -> None:
        try:
            r = self._capturar(pestana)
        except Exception:  # noqa: BLE001 — sin foto, la tarjeta sigue sin miniatura
            logger.debug("secretaria: no pude capturar el navegador", exc_info=True)
            return
        if not isinstance(r, dict):
            return
        with self._cerrojo:
            if (self._tarea is None or self._tarea["id"] != tarea_id
                    or self._tarea["paso_actual"]["n"] != n or self._tarea.get("_espera_web")):
                return
        url = str(r.get("url") or "")
        sensible = es_sensible(r, url)
        datos = {"tarea_id": tarea_id, "sensible": sensible, "tomado": _iso(self._reloj()),
                 "ancho": int(r.get("ancho") or 0), "alto": int(r.get("alto") or 0)}
        if not sensible and isinstance(r.get("jpeg"), str) and r["jpeg"]:
            datos["jpeg"] = r["jpeg"]
        elif not sensible:
            return  # sin imagen y sin aviso que dar
        self._emitir("fotograma", datos)

    # interno ------------------------------------------------------------------------------

    def _tarea_nueva(self, turno: str, navegador: str, ahora: float) -> dict | None:
        cerrada = self._cerrar("hecha") if self._tarea is not None else None
        self._turno = turno
        self._tarea = {
            "id": f"nav-{secrets.token_hex(6)}", "titulo": self._titulos.get(turno)
            or "Una tarea en el navegador", "sitio": "", "navegador": navegador,
            "estado": "trabajando", "control": "naru", "paso_actual": None, "necesidad": None,
            "capacidades": {"ver_en_directo": False, "tomar_control": False}, "cola": None,
            "iniciada": _iso(ahora), "actualizada": _iso(ahora), "plazo": None,
        }
        return cerrada

    def _cerrar(self, estado: str, motivo: str | None = None) -> dict:
        """Cierra la tarea en curso (con el cerrojo cogido) y devuelve su vista."""
        tarea = self._tarea
        self._tarea = None
        tarea.pop("cajita_id", None)
        tarea["estado"] = estado
        tarea["actualizada"] = _iso(self._reloj())
        if motivo:
            tarea["motivo"] = motivo
        return self._vista(tarea)

    @staticmethod
    def _vista(tarea: dict) -> dict:
        vista = {k: v for k, v in tarea.items() if not k.startswith("_")}
        if tarea["paso_actual"] is not None:
            vista["paso_actual"] = {k: v for k, v in tarea["paso_actual"].items()
                                    if not k.startswith("_")}
        return vista

    def _emitir(self, tipo: str, datos: dict | None) -> None:
        if datos is None:
            return
        try:
            self._publicar(tipo, datos)
        except Exception:  # noqa: BLE001 — la app no se entera; el turno sigue
            logger.debug("secretaria: no pude mandar %s a la app", tipo, exc_info=True)


class Fotogramas:
    """El último fotograma de cada tarea, en memoria y con caducidad."""

    def __init__(self, *, reloj: Callable[[], float] = time.monotonic,
                 caduca_s: float = CADUCA_FOTOGRAMA_S) -> None:
        self._reloj = reloj
        self._caduca = caduca_s
        self._cerrojo = threading.Lock()
        self._fotos: dict[str, tuple[str, bytes, float]] = {}

    def poner(self, datos: dict) -> dict:
        """Guarda el JPEG (si no es sensible) y devuelve el evento `fotograma`
        del contrato, sin la imagen. ValueError si viene mal formado."""
        tarea_id = datos.get("tarea_id")
        if not isinstance(tarea_id, str) or not _ID_TAREA.fullmatch(tarea_id):
            raise ValueError("«tarea_id» no válido")
        sensible = datos.get("sensible") is not False
        ident = secrets.token_urlsafe(12)
        evento = {"tarea_id": tarea_id, "id": ident, "url": None,
                  "ancho": _entero(datos.get("ancho")), "alto": _entero(datos.get("alto")),
                  "tomado": str(datos.get("tomado") or ""), "sensible": sensible,
                  "cursor": None}
        if sensible:
            with self._cerrojo:
                self._fotos.pop(tarea_id, None)
            return evento
        try:
            jpeg = base64.b64decode(str(datos.get("jpeg") or ""), validate=True)
        except (binascii.Error, ValueError):
            raise ValueError("el fotograma no es base64") from None
        if not jpeg.startswith(b"\xff\xd8") or len(jpeg) > MAX_JPEG:
            raise ValueError("el fotograma no es un JPEG")
        with self._cerrojo:
            self._podar()
            self._fotos[tarea_id] = (ident, jpeg, self._reloj() + self._caduca)
            while len(self._fotos) > 8:
                self._fotos.pop(next(iter(self._fotos)))
        evento["url"] = f"/api/tareas/{tarea_id}/fotograma?f={ident}"
        return evento

    def retirar(self, tarea_id: str) -> None:
        with self._cerrojo:
            self._fotos.pop(tarea_id, None)

    def leer(self, tarea_id: str, ident: str | None) -> bytes | None:
        with self._cerrojo:
            self._podar()
            guardado = self._fotos.get(tarea_id)
        if guardado is None or not ident \
                or not secrets.compare_digest(guardado[0].encode(), str(ident).encode()):
            return None
        return guardado[1]

    def _podar(self) -> None:
        ahora = self._reloj()
        for clave, (_, _, hasta) in list(self._fotos.items()):
            if ahora >= hasta:
                del self._fotos[clave]


def _entero(valor) -> int:
    try:
        return max(0, int(valor))
    except (TypeError, ValueError):
        return 0
