"""Capturas de un encargo de computer use (cua o `web_*`), sin depender del modelo.

La regla de la persona (2026-12-05): «las capturas del computer use se envían al
usuario cuando la tarea lo pida, haya algún bloqueo o se necesite la
evidencia». Nada de fotos rutinarias en cada clic. El plugin pasa cada
herramienta de `cua` y de `web_*` a este módulo y él decide:

- **Lo pide la tarea**: no pasa por aquí. Lo manda la herramienta
  (`web_captura` y las capturas de los módulos).
- **Bloqueo**: tras `atasco_tras` fallos seguidos, o con un CAPTCHA en la
  página, sale un mensaje nuevo que suena con la captura de dónde está
  atascada, una sola vez por atasco.
- **Evidencia**: antes de la tarjeta de una aprobación irreversible (pagar,
  enviar, borrar, entregar), una captura callada para que la persona vea qué
  confirma; y, si se aprobó algo irreversible por cua, otra al acabar como
  prueba. Con `web_*` las dos las manda `lasecre.web`, que sabe qué gesto
  compromete.

Lo que nunca se enseña: un login, un código o un QR. Si hay un dato pedido a
La persona en marcha (`bloqueo`) o la pantalla parece un paso de verificación
(título, árbol AT-SPI o DOM con una contraseña, un código, un teléfono o un
QR), no se captura y el pie dice «paso de verificación, sin captura». Las
capturas viven en memoria: del navegador o de `cua` a Telegram sin tocar el
disco.

Sin Hermes: `mensajero` y los capturadores son adaptadores que pone el plugin.
"""

from __future__ import annotations

import json
import logging
import re
import struct
import zlib
from dataclasses import dataclass, field
from typing import Callable, Protocol
from urllib.parse import urlsplit

logger = logging.getLogger(__name__)

ATASCO_TRAS = 3
SIN_CAPTURA = "Paso de verificación, sin captura."

# Herramientas de cua que solo miran: no son un paso, pero dicen qué ventana se mira.
_LECTURAS = frozenset({
    "list_apps", "list_windows", "get_window_state", "get_desktop_state", "zoom",
    "clipboard_read", "get_accessibility_tree", "get_screen_size", "verify_state",
    "get_cursor_position", "get_config", "list_sessions", "get_session_state",
})
_FRASES = {
    "click": "hago clic", "double_click": "hago doble clic", "right_click": "hago clic derecho",
    "drag": "arrastro", "scroll": "desplazo", "type_text": "escribo", "press_key": "pulso una tecla",
    "hotkey": "uso un atajo de teclado", "set_value": "relleno un campo", "launch_app": "abro una app",
    "kill_app": "cierro una app", "set_window_frame": "coloco la ventana",
    "clipboard_write": "copio al portapapeles", "bring_to_front": "traigo la ventana",
}

# «code» suelto no: «T3 Code», «Visual Studio Code». Sí «código» y «codi».
_TITULO_LOGIN = re.compile(
    r"(?<!\w)(log ?in|sign ?in|sign-in|iniciar sesi[oó]n|inicia sesi[oó]n|inicio de sesi[oó]n|"
    r"inicia la sessi[oó]|iniciar la sessi[oó]|identificaci[oó]n?|acceder|accedir|"
    r"contrase[ñn]a|contrasenya|password|passcode|verificaci[oó]n?|verification|verify|"
    r"two-factor|2fa|dos pasos|otp|authenticat\w*|autenticaci[oó]n?|c[oó]digo|codi|"
    r"security code|cl@ve|sms)(?!\w)",
    re.IGNORECASE,
)
_CAMPO_SENSIBLE = re.compile(
    r"(?<!\w)(code|c[oó]digo|codi|otp|one-time|verification|verificaci[oó]n?|pin|password|"
    r"contrase[ñn]a|contrasenya|phone|tel[eéè]fono?|m[oóò][bv]il|passcode|2fa|sms)(?!\w)",
    re.IGNORECASE,
)
_NAVEGADORES = re.compile(r"chrom|firefox|brave|helium|edge|opera|vivaldi", re.IGNORECASE)
_DOCUMENTO = ("document web", "document frame", "document")
_QR = re.compile(r"\b(qr|c[oó]digo qr|scan (?:the|this) code|escanea)\b", re.IGNORECASE)
_ROLES_CAMPO = ("entry", "text", "password text", "spin button", "combo box", "textbox")
# Una URL de login, SSO o verificación: el host (`login.`, `accounts.`…) o un
# trozo de la ruta (`/signin`, `/auth/realms/…`, `/cas/login`, `/2fa`). En
# castellano y catalán, también `/entrar` y `/iniciar-sesion`: la pantalla de
# «elige cuenta» de un login no tiene campos y enseña el correo (visto en vivo el
# 2026-12-05 en un `/entrar`).
_URL_LOGIN = re.compile(
    r"(^|[/.?&=_-])(log-?in|log-?on|sign-?in|signin|auth|oauth2?|authorize|sso|saml2?|cas|"
    r"otp|2fa|mfa|totp|verify|verification|challenge|identifier|password|passwd|"
    r"acceso|acceder|accedir|entrar|iniciar-?sesion|inicia-?sesion|iniciar-?sessio|"
    r"identificacion|identificacio|autenticacion|cl@ve)([/.?&=_-]|$)",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True, repr=False)
class Captura:
    """Lo que dio el capturador. `png` None si no se pudo o no se debía."""

    png: bytes | None
    titulo: str = ""
    verificacion: bool = False

    def __repr__(self) -> str:
        return (f"Captura(png={len(self.png) if self.png else 0} bytes, "
                f"verificacion={self.verificacion})")


@dataclass(frozen=True, slots=True)
class Destino:
    """El chat y el tema de la conversación en la que la persona pidió el encargo."""

    chat: str
    tema: str = ""


class Mensajero(Protocol):
    def nueva_foto(self, destino: Destino, png: bytes, pie: str, sonar: bool) -> int: ...


Capturador = Callable[[dict | None], Captura]


@dataclass
class _Encargo:
    destino: Destino
    motivo: str
    tipo: str = "cua"
    pasos: int = 0
    frase: str = "empiezo"
    pista: dict | None = None
    fallos: int = 0
    atasco_avisado: bool = False
    bloqueos: set = field(default_factory=set)
    prueba: bool = False


def es_paso_de_verificacion(titulo: str, elementos, arbol: str, app: str = "") -> bool:
    """¿La ventana enseña un login, un código, un teléfono o un QR?

    El título manda con palabras de login; del árbol solo cuentan los campos
    de texto (un botón «Copy code» no es un login), el rol de contraseña y un
    QR. Un navegador sin su página en el árbol (Chrome sin accesibilidad: solo
    se ve la barra) no se puede mirar, así que tampoco se enseña.
    """
    if _TITULO_LOGIN.search(titulo or ""):
        return True
    if _NAVEGADORES.search(app or "") and not any(
            str(e.get("role") or "").lower() in _DOCUMENTO for e in elementos or ()) \
            and "document web" not in (arbol or ""):
        return True
    for elemento in elementos or ():
        rol = str(elemento.get("role") or "").lower()
        if rol == "password text":
            return True
        if rol in _ROLES_CAMPO:
            texto = " ".join(str(elemento.get(k) or "") for k in ("label", "name", "placeholder",
                                                                  "description"))
            if _CAMPO_SENSIBLE.search(texto):
                return True
    return bool(_QR.search(arbol or ""))


def es_pagina_web_de_verificacion(url: str, titulo: str, senal: dict | None = None) -> bool:
    """¿Una página web es un login, un código, una contraseña o un QR?

    Manda el DOM (`senal` del puente CDP: `password`, `otp`, `qr`); sin él,
    o además, el título y la URL. Falla cerrado: «Código de conducta» no se
    captura, y es mejor así que un código en Telegram.
    """
    senal = senal or {}
    if senal.get("sensible") or any(senal.get(k) for k in ("password", "otp", "qr")):
        return True
    if _TITULO_LOGIN.search(titulo or ""):
        return True
    try:
        partes = urlsplit(url or "")
    except ValueError:
        return True
    return bool(_URL_LOGIN.search(f"{partes.hostname or ''}{partes.path}"))


def imagen_sin_captura() -> bytes:
    """Un PNG gris liso: Telegram no deja cambiar una foto por texto."""
    return _PNG_GRIS


class Progreso:
    """Un encargo por sesión: cuenta fallos y manda capturas solo cuando toca."""

    def __init__(
        self,
        mensajero: Mensajero,
        capturar: Capturador,
        bloqueo: Callable[[], str | None] = lambda: None,
        atasco_tras: int = ATASCO_TRAS,
        capturar_web: Capturador | None = None,
    ) -> None:
        self.mensajero = mensajero
        self.capturadores = {"cua": capturar, "web": capturar_web or (lambda _p: Captura(None))}
        self.bloqueo = bloqueo
        self.atasco_tras = atasco_tras
        self._encargos: dict[str, _Encargo] = {}

    # --- entrada ------------------------------------------------------------

    def activo(self, sesion: str) -> bool:
        return sesion in self._encargos

    def tipo(self, sesion: str) -> str | None:
        encargo = self._encargos.get(sesion)
        return None if encargo is None else encargo.tipo

    def empezar(self, sesion: str, destino: Destino, motivo: str, tipo: str = "cua") -> None:
        """Abre el encargo en silencio: empezar no es motivo de captura."""
        if sesion in self._encargos:
            return
        self._encargos[sesion] = _Encargo(destino=destino, tipo=tipo,
                                          motivo=(motivo or "computer use").strip()[:120])

    def paso(self, sesion: str, herramienta: str, args: dict | None, fallo: bool = False) -> None:
        encargo = self._encargos.get(sesion)
        if encargo is None:
            return
        nombre = herramienta.split("__")[-1]
        pista = _pista(args)
        if pista:
            encargo.pista = pista
        if nombre in _LECTURAS:
            return
        encargo.pasos += 1
        encargo.frase = _FRASES.get(nombre, nombre.replace("_", " "))
        if not fallo:
            encargo.fallos = 0
            encargo.atasco_avisado = False
            return
        encargo.fallos += 1
        if encargo.fallos >= self.atasco_tras and not encargo.atasco_avisado:
            encargo.atasco_avisado = True
            self._aparte(encargo, f"Me he atascado en «{encargo.motivo}». El paso «{encargo.frase}» "
                                  f"ha fallado {encargo.fallos} veces seguidas.",
                         sonar=True)

    def bloqueado(self, sesion: str, motivo: str) -> None:
        """Un bloqueo que no es un fallo (un CAPTCHA): aviso con captura, una vez."""
        encargo = self._encargos.get(sesion)
        if encargo is None or motivo in encargo.bloqueos:
            return
        encargo.bloqueos.add(motivo)
        self._aparte(encargo, f"«{encargo.motivo}» está parado: {motivo}.", sonar=True)

    def evidencia(self, sesion: str, pie: str) -> None:
        """Lo que la persona va a aprobar, antes de su tarjeta. Callada: la tarjeta ya suena."""
        encargo = self._encargos.get(sesion)
        if encargo is not None:
            self._aparte(encargo, (pie or "")[:900], sonar=False)

    def aprobado(self, sesion: str) -> None:
        """La persona aprobó algo irreversible en este encargo: al acabar, la prueba."""
        encargo = self._encargos.get(sesion)
        if encargo is not None:
            encargo.prueba = True

    def tick(self) -> None:
        """Ya no hay pasos aplazados que enseñar (2026-12-05): no hace nada."""

    def acabar(self, sesion: str, ok: bool = True) -> None:
        encargo = self._encargos.pop(sesion, None)
        if encargo is None or not encargo.prueba:
            return
        cierre = "Hecho" if ok else "Parado"
        self._aparte(encargo, f"{cierre}: {encargo.motivo}, en {encargo.pasos} pasos.", sonar=False)

    # --- interno ------------------------------------------------------------

    def _foto(self, encargo: _Encargo, pie: str) -> tuple[bytes, str]:
        """La captura si se puede enseñar; si no, el gris y el aviso en el pie."""
        try:
            if self.bloqueo():
                return imagen_sin_captura(), f"{pie}\n{SIN_CAPTURA}"
            captura = self.capturadores[encargo.tipo](encargo.pista)
        except Exception:  # noqa: BLE001 — sin captura el aviso sale igual
            logger.warning("progreso: no pude capturar", exc_info=True)
            return imagen_sin_captura(), f"{pie}\nSin captura."
        if captura.verificacion:
            return imagen_sin_captura(), f"{pie}\n{SIN_CAPTURA}"
        if not captura.png:
            return imagen_sin_captura(), f"{pie}\nSin captura."
        return captura.png, pie

    def _aparte(self, encargo: _Encargo, texto: str, sonar: bool) -> None:
        png, pie = self._foto(encargo, texto)
        try:
            self.mensajero.nueva_foto(encargo.destino, png, pie, sonar)
        except Exception:  # noqa: BLE001 — Telegram caído no para el encargo
            logger.warning("progreso: no pude mandar la captura a la persona", exc_info=True)


def _pista(args) -> dict | None:
    if not isinstance(args, dict):
        return None
    try:
        pid, ventana = int(args.get("pid") or 0), int(args.get("window_id") or 0)
    except (TypeError, ValueError):
        return None
    if pid and ventana:
        return {"pid": pid, "window_id": ventana}
    return None


def _png_liso(ancho: int, alto: int, gris: int) -> bytes:
    fila = b"\x00" + bytes([gris]) * ancho
    datos = zlib.compress(fila * alto, 9)

    def trozo(tipo: bytes, cuerpo: bytes) -> bytes:
        return (struct.pack(">I", len(cuerpo)) + tipo + cuerpo
                + struct.pack(">I", zlib.crc32(tipo + cuerpo) & 0xFFFFFFFF))

    cabecera = struct.pack(">IIBBBBB", ancho, alto, 8, 0, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + trozo(b"IHDR", cabecera) + trozo(b"IDAT", datos)
            + trozo(b"IEND", b""))


_PNG_GRIS = _png_liso(480, 270, 0x5A)


def capturador_cua(driver) -> Capturador:
    """Captura con `CuaDriver` y mira el árbol antes de soltar la imagen.

    La pista es la ventana del último gesto (`pid` y `window_id`); sin ella, o
    si ya no existe, la ventana visible más alta.
    """

    def capturar(pista: dict | None) -> Captura:
        ventanas = [v for v in driver.ventanas() if v.en_pantalla]
        if not ventanas:
            return Captura(None)
        elegida = None
        if pista:
            elegida = next((v for v in ventanas if v.pid == pista.get("pid")
                            and v.window_id == pista.get("window_id")), None)
        elegida = elegida or max(ventanas, key=lambda v: v.z_index)
        estado = driver.estado(elegida)
        if es_paso_de_verificacion(elegida.titulo, estado.elementos, estado.arbol, elegida.app):
            return Captura(None, elegida.titulo, verificacion=True)
        return Captura(estado.png, elegida.titulo)

    return capturar


def capturador_cdp(captura_web: Callable[[], dict | None]) -> Capturador:
    """Captura la pestaña propia de `web_*` y mira antes qué enseña.

    `captura_web()` devuelve lo del puente (`secre-cdp.mjs`, acción
    `captura`): la señal del DOM (`password`, `otp`, `qr`, `sensible`), la URL,
    el título y el PNG en memoria, que el puente ya no saca si el DOM es de un
    login. Aquí además mandan el título y la URL. None: no hay pestaña.
    """

    def capturar(_pista: dict | None) -> Captura:
        r = captura_web()
        if not r:
            return Captura(None)
        titulo = str(r.get("titulo") or "")
        if es_pagina_web_de_verificacion(str(r.get("url") or ""), titulo, r):
            return Captura(None, titulo, verificacion=True)
        png = r.get("png")
        return Captura(png if isinstance(png, bytes) else None, titulo)

    return capturar


ESCRITORIO_TOMAR = "mcp__secretaria__escritorio_tomar"
ESCRITORIO_SOLTAR = "mcp__secretaria__escritorio_soltar"
SOLICITAR_APROBACION = "mcp__secretaria__solicitar_aprobacion"
PREFIJO_WEB = "mcp__secretaria__web_"
_IRREVERSIBLES = frozenset({"entregar", "enviar", "borrar", "irreversible"})


def datos_de(resultado) -> dict:
    """El dict que devolvió una herramienta MCP, venga como venga (texto, `result`,
    `structuredContent`). Vacío si no se entiende."""
    if isinstance(resultado, str):
        try:
            resultado = json.loads(resultado)
        except ValueError:
            return {}
    if not isinstance(resultado, dict):
        return {}
    for clave in ("structuredContent", "result"):
        dentro = resultado.get(clave)
        if isinstance(dentro, str):
            try:
                dentro = json.loads(dentro)
            except ValueError:
                dentro = None
        if isinstance(dentro, dict):
            return dentro
    return resultado


def antes_de_herramienta(progreso: Progreso, sesion: str, herramienta: str, args: dict | None) -> None:
    """Evidencia: la pantalla antes de la tarjeta de una aprobación irreversible."""
    if herramienta != SOLICITAR_APROBACION or not progreso.activo(sesion):
        return
    args = args if isinstance(args, dict) else {}
    if str(args.get("accion") or "") not in _IRREVERSIBLES:
        return
    progreso.evidencia(sesion, f"🔎 Antes de aprobar: {str(args.get('detalle') or '')[:400]}")


def tras_herramienta(
    progreso: Progreso,
    sesion: str,
    destino: Destino | None,
    herramienta: str,
    args: dict | None,
    ok: bool,
    escritorio: Callable[[], str],
    resultado=None,
) -> None:
    """Qué hace el progreso con una herramienta que acaba de correr.

    Un encargo de cua empieza con `escritorio_tomar` o con el primer gesto de
    `cua` (aunque el modelo no tomara el escritorio), salvo que el escritorio
    lo tenga otro: su pantalla no es asunto de la persona. Uno web, con la primera
    `web_*`; acaba con `web_cerrar`. `escritorio_soltar` acaba el de cua; el
    fin del turno, cualquiera. Un rechazo de la persona no es un fallo.
    """
    datos = datos_de(resultado)
    if herramienta == ESCRITORIO_TOMAR:
        if ok and destino is not None:
            progreso.empezar(sesion, destino, str((args or {}).get("motivo") or ""))
        return
    if herramienta == ESCRITORIO_SOLTAR:
        progreso.acabar(sesion)
        return
    if herramienta == SOLICITAR_APROBACION:
        accion = str((args or {}).get("accion") or "")
        if datos.get("aprobado") and accion in _IRREVERSIBLES and progreso.tipo(sesion) == "cua":
            progreso.aprobado(sesion)
        return
    if herramienta.startswith(PREFIJO_WEB):
        nombre = herramienta.removeprefix("mcp__secretaria__")
        if nombre == "web_cerrar":
            progreso.acabar(sesion)
            return
        if nombre == "web_captura":
            return  # la manda la propia herramienta
        if not progreso.activo(sesion):
            if destino is None:
                return
            progreso.empezar(sesion, destino, "web", tipo="web")
        fallo = not ok and "aprobado" not in datos
        progreso.paso(sesion, nombre, args, fallo=fallo)
        if datos.get("captcha"):
            progreso.bloqueado(sesion, "la web pide un CAPTCHA")
        return
    if herramienta not in ("mcp__secretaria__cua_actuar", "mcp__secretaria__paso_ejecutar", "mcp__secretaria__cua_secuencia") and not herramienta.startswith("mcp__cua__"):
        return
    nombre = herramienta.split("__")[-1]
    if not progreso.activo(sesion):
        if destino is None or nombre in _LECTURAS or escritorio() == "ocupado":
            return
        progreso.empezar(sesion, destino, "computer use")
    progreso.paso(sesion, herramienta, args, fallo=not ok)
