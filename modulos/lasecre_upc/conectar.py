"""Conectar el Racó y Atenea desde el iPhone (`docs/lasecre/onboarding-v2.md`).

La contraseña de la UPC se escribe solo en la página de la UPC. Aquí llega lo que da esa página:

- **Racó**: un código OAuth de la app «La secre» de la FIB, que se canjea por los tokens de la
  persona. La FIB vuelve a una página fija (`redirect_uri` de la app), y esa página reenvía a
  `secre://raco?code=…&state=…`. La app de la FIB va en `config/lasecre/raco-app.json`; sin ese
  fichero el Racó no se enseña.
- **Atenea**: el login móvil de Moodle (`admin/tool/mobile/launch.php`), que vuelve a
  `secre://token=<base64>` con `md5(sitio + passport):::token[:::token privado]`.

`state` y `passport` son de un solo uso y caducan: una vuelta que no pidió este servidor no vale.
Los tokens quedan en el estado de la instancia, a 0600. Ningún error los cita.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import os
import secrets
import time
import urllib.parse
from pathlib import Path
from typing import Callable

from lasecre.onboarding import Invalido, NoSePuede
from lasecre.util.fs import escribir_atomico
from lasecre_upc import atenea as at
from lasecre_upc.raco import api as ra

LANZAR_ATENEA = at.BASE + "admin/tool/mobile/launch.php"
AUTORIZAR_RACO = ra.BASE + "o/authorize/"
PENDIENTE = "upc-conectar.json"
VIDA_S = 15 * 60
NO_CONTESTA = "No he podido hablar con {}. Vuelve a intentarlo en un minuto."


def _pendientes(raiz: Path) -> dict:
    try:
        datos = json.loads((Path(raiz) / PENDIENTE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return datos if isinstance(datos, dict) else {}


def _apuntar(raiz: Path, cual: str, reloj: Callable[[], float]) -> str:
    valor = secrets.token_urlsafe(24)
    escribir_atomico(Path(raiz) / PENDIENTE,
                     json.dumps({**_pendientes(raiz), cual: {"valor": valor, "desde": reloj()}}), modo=0o600)
    return valor


def _recoger(raiz: Path, cual: str, reloj: Callable[[], float]) -> str:
    """El valor que se apuntó, y lo gasta."""
    datos = _pendientes(raiz)
    ficha = datos.pop(cual, None)
    escribir_atomico(Path(raiz) / PENDIENTE, json.dumps(datos), modo=0o600)
    if not isinstance(ficha, dict) or reloj() - float(ficha.get("desde", 0)) > VIDA_S:
        raise Invalido("Ha pasado demasiado tiempo. Vuelve a pulsar «Conectar».")
    return str(ficha.get("valor") or "")


# --- Atenea --------------------------------------------------------------------------------


def url_atenea(raiz: Path, reloj: Callable[[], float] = time.time) -> str:
    return LANZAR_ATENEA + "?" + urllib.parse.urlencode({
        "service": "moodle_mobile_app", "passport": _apuntar(raiz, "atenea", reloj), "urlscheme": "secre"})


def guardar_atenea(raiz: Path, token: str, transporte: ra.Transporte = ra.transporte_urllib) -> None:
    """Comprueba la clave con Atenea y la guarda. Una que no vale no se guarda."""
    if not token.isalnum() or not 16 <= len(token) <= 128:
        raise Invalido("Esa clave no es de Atenea. Son letras y números, sin espacios.")
    try:
        at.ApiAtenea(token=lambda: token, transporte=transporte).llamar("core_webservice_get_site_info")
    except at.AteneaError as exc:
        if exc.estado == "reautorizar":
            raise Invalido("Atenea no acepta esa clave. Vuelve a copiarla.") from None
        raise NoSePuede(NO_CONTESTA.format("Atenea")) from None
    except ra.ApiRacoError:
        raise NoSePuede(NO_CONTESTA.format("Atenea")) from None
    escribir_atomico(Path(raiz) / at.NOMBRE_FICHERO, json.dumps({"token": token}), modo=0o600)


def vuelta_atenea(raiz: Path, url: str, transporte: ra.Transporte = ra.transporte_urllib,
                  reloj: Callable[[], float] = time.time) -> None:
    passport = _recoger(raiz, "atenea", reloj)
    crudo = urllib.parse.unquote(url.partition("token=")[2]).split("&")[0]
    try:
        partes = base64.b64decode(crudo + "=" * (-len(crudo) % 4), validate=True).decode("ascii").split(":::")
    except (binascii.Error, UnicodeDecodeError, ValueError):
        partes = []
    if len(partes) < 2:
        raise Invalido("Atenea no me ha dado permiso. Vuelve a intentarlo o pega la clave a mano.")
    sitio = at.BASE.rstrip("/")
    firmas = [hashlib.md5((s + passport).encode()).hexdigest() for s in (sitio, sitio + "/")]  # noqa: S324 — la de Moodle
    if not any(hmac.compare_digest(partes[0], f) for f in firmas):
        raise Invalido("Esa vuelta de Atenea no es de este servidor. Vuelve a pulsar «Conectar».")
    guardar_atenea(raiz, partes[1], transporte)


# --- Racó ----------------------------------------------------------------------------------


def url_raco(raiz: Path, app: dict, reloj: Callable[[], float] = time.time) -> str:
    return AUTORIZAR_RACO + "?" + urllib.parse.urlencode({
        "response_type": "code", "client_id": app["client_id"], "redirect_uri": app["redirect_uri"],
        "scope": "read", "state": _apuntar(raiz, "raco", reloj)})


def vuelta_raco(raiz: Path, url: str, app: dict, transporte: ra.Transporte = ra.transporte_urllib,
                reloj: Callable[[], float] = time.time) -> None:
    estado = _recoger(raiz, "raco", reloj)
    consulta = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
    if not hmac.compare_digest(consulta.get("state", "").encode(), estado.encode()):
        raise Invalido("Esa vuelta del Racó no es de este servidor. Vuelve a pulsar «Conectar».")
    if not consulta.get("code"):
        raise Invalido("El Racó no me ha dado permiso. Vuelve a intentarlo.")
    try:
        ra.ApiRaco(ra.AlmacenToken(Path(raiz) / ra.NOMBRE_FICHERO), transporte=transporte,
                   reloj=reloj).canjear(consulta["code"], app)
    except ra.ApiRacoError as exc:
        if exc.estado == "reautorizar":
            raise Invalido("El Racó no ha aceptado el permiso. Vuelve a intentarlo.") from None
        raise NoSePuede(NO_CONTESTA.format("el Racó")) from None


# --- los logos -----------------------------------------------------------------------------


def _hay(ruta: Path) -> bool:
    return ruta.is_file() and os.stat(ruta).st_size > 2


def herramientas(ent) -> tuple:
    from lasecre import setup
    from lasecre.onboarding_v2 import Herramienta

    raiz = Path(ent.raiz)

    def estado(fichero: str):
        return lambda: ("encendido", "", []) if _hay(raiz / fichero) else ("apagado", "", [])

    def con_modulo(hacer: Callable[[], None]) -> None:
        hacer()
        setup.modulos(ent, activar=["upc"])   # solo cuando ya hay credenciales

    salida = []
    app = ra.app_de_la_fib()
    if app is not None:
        salida.append(Herramienta(
            "raco", "El Racó", "Leo los avisos y las entregas de la FIB.", estado(ra.NOMBRE_FICHERO),
            lambda _volver: {"ok": True, "tipo": "web", "url": url_raco(raiz, app), "vuelta": True}, abre=True,
            vuelta=lambda url: con_modulo(lambda: vuelta_raco(raiz, url, app))))
    salida.append(Herramienta(
        "atenea", "Atenea", "Leo tus asignaturas y tus entregas de la UPC.", estado(at.NOMBRE_FICHERO),
        lambda _volver: {"ok": True, "tipo": "web", "url": url_atenea(raiz), "vuelta": True}, abre=True,
        vuelta=lambda url: con_modulo(lambda: vuelta_atenea(raiz, url)),
        token=lambda valor: con_modulo(lambda: guardar_atenea(raiz, valor))))
    return tuple(salida)
