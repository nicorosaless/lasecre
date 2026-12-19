"""Escribirle a la persona por la Bot API, con `urllib` y nada más.

Existe porque el servidor MCP corre dentro de `codex app-server`, fuera del
gateway, y desde ahí no hay adapter vivo al que pedirle un envío. Y existe con
lectura de fichero porque `TELEGRAM_BOT_TOKEN` está en `_ALWAYS_STRIP_KEYS` de
Hermes (`tools/environments/local.py`): se borra del entorno de **todo**
subproceso, incluido el de Codex. El `.env` del perfil es el único sitio del
que se puede leer.

El token no aparece en `repr`, ni en `str`, ni en ningún mensaje de error: la
URL lo lleva incrustado, así que las excepciones de `urllib` —que citan la
URL— se sustituyen por otras propias.
"""

from __future__ import annotations

import json
import os
import secrets
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable

from lasecre.util.fs import escribir_atomico
from lasecre.util.http import abrir

API = "https://api.telegram.org"
# Solo para pruebas aisladas: un servidor local que haga de Bot API.
VARIABLE_API = "SECRETARIA_TELEGRAM_API"
VAR_API = VARIABLE_API  # nombre que usa el benchmark difícil
TIMEOUT_POR_DEFECTO = 20

Transporte = Callable[[str, bytes, dict[str, str], int], bytes]


class TelegramError(Exception):
    """El envío no salió. El mensaje nunca contiene el token."""


class TelegramNoConfigurado(Exception):
    pass


def _http(url: str, cuerpo: bytes, cabeceras: dict[str, str], timeout: int) -> bytes:
    peticion = urllib.request.Request(url, data=cuerpo, headers=cabeceras, method="POST")
    return abrir(peticion, timeout=timeout).cuerpo


class Telegram:
    """Un chat, un bot. Texto, foto y, en un grupo con temas, crear un tema."""

    def __init__(
        self,
        token: str,
        chat_id: str,
        transporte: Transporte | None = None,
        timeout_s: int = TIMEOUT_POR_DEFECTO,
        hilo: int | None = None,
    ) -> None:
        if not token or not chat_id:
            raise TelegramNoConfigurado("hacen falta token y chat de destino")
        self._token = token
        self.chat_id = str(chat_id)
        # El tema del chat privado (Bot API 9.4); None, el chat sin tema.
        self.hilo = hilo
        self._transporte = transporte or _http
        self.timeout_s = timeout_s

    @classmethod
    def desde_entorno(
        cls,
        env_perfil: Path | str | None = None,
        transporte: Transporte | None = None,
    ) -> "Telegram | None":
        """Construye desde el entorno, con el `.env` del perfil de reserva.

        El entorno vivo gana: si Hermes lo dejó puesto es que es el bueno.
        """
        valores = {
            "TELEGRAM_BOT_TOKEN": os.environ.get("TELEGRAM_BOT_TOKEN", ""),
            "TELEGRAM_HOME_CHANNEL": os.environ.get("TELEGRAM_HOME_CHANNEL", ""),
        }
        if env_perfil is not None and not all(valores.values()):
            for clave, valor in leer_env(env_perfil).items():
                if clave in valores and not valores[clave]:
                    valores[clave] = valor
        if not all(valores.values()):
            return None
        return cls(
            valores["TELEGRAM_BOT_TOKEN"],
            valores["TELEGRAM_HOME_CHANNEL"],
            transporte=transporte,
        )

    # --- verbos -----------------------------------------------------------

    def enviar(self, texto: str) -> bool:
        self._json("sendMessage", self._con_hilo(
            {"chat_id": self.chat_id, "text": texto, "disable_web_page_preview": True}))
        return True

    def enviar_foto(
        self, png: bytes, caption: str, nombre: str = "captura.png", silenciosa: bool = False
    ) -> int | bool:
        """Manda la foto desde memoria. Devuelve su message_id (o True si no vino)."""
        frontera = f"----secretaria{secrets.token_hex(16)}"
        campos = self._con_hilo({"chat_id": self.chat_id, "caption": caption})
        if silenciosa:
            campos["disable_notification"] = "true"
        cuerpo = _multipart(frontera, campos=campos, fichero=("photo", nombre, "image/png", png))
        respuesta = self._llamar(
            "sendPhoto",
            cuerpo,
            {"Content-Type": f"multipart/form-data; boundary={frontera}"},
        )
        message_id = (respuesta.get("result") or {}).get("message_id")
        return message_id if isinstance(message_id, int) else True

    def editar_foto(self, message_id: int, png: bytes, caption: str) -> None:
        """Cambia en sitio la foto y el pie de un mensaje (`editMessageMedia`)."""
        frontera = f"----secretaria{secrets.token_hex(16)}"
        medio = json.dumps({"type": "photo", "media": "attach://foto", "caption": caption},
                           ensure_ascii=False)
        cuerpo = _multipart(
            frontera,
            campos={"chat_id": self.chat_id, "message_id": str(message_id), "media": medio},
            fichero=("foto", "captura.png", "image/png", png),
        )
        self._llamar(
            "editMessageMedia",
            cuerpo,
            {"Content-Type": f"multipart/form-data; boundary={frontera}"},
        )

    def enviar_documento(self, datos: bytes, nombre: str, caption: str = "") -> bool:
        frontera = f"----secretaria{secrets.token_hex(16)}"
        cuerpo = _multipart(
            frontera,
            campos=self._con_hilo({"chat_id": self.chat_id, "caption": caption}),
            fichero=("document", nombre.replace('"', "'"), "application/octet-stream", datos),
        )
        self._llamar(
            "sendDocument",
            cuerpo,
            {"Content-Type": f"multipart/form-data; boundary={frontera}"},
        )
        return True

    def crear_tema(self, nombre: str) -> int:
        """Crea un tema en el grupo (`createForumTopic`) y devuelve su hilo.

        El bot tiene que ser admin con permiso para gestionar temas.
        """
        respuesta = self._json("createForumTopic", {"chat_id": self.chat_id, "name": nombre})
        hilo = (respuesta.get("result") or {}).get("message_thread_id")
        if not isinstance(hilo, int):
            raise TelegramError("createForumTopic: sin message_thread_id")
        return hilo

    # --- mensaje de estado (narración) ----------------------------------------
    #
    # Silencioso: es el rastro de pasos del turno, no un aviso. En HTML si se
    # pide (la cita plegable del cierre, `lasecre.narracion.pintar`).

    def enviar_estado(self, texto: str, sonar: bool = False, html: bool = False) -> int:
        datos = {
            "chat_id": self.chat_id,
            "text": texto,
            "disable_notification": not sonar,
            "disable_web_page_preview": True,
        }
        if html:
            datos["parse_mode"] = "HTML"
        respuesta = self._json("sendMessage", self._con_hilo(datos))
        message_id = (respuesta.get("result") or {}).get("message_id")
        if not isinstance(message_id, int):
            raise TelegramError("sendMessage: sin message_id")
        return message_id

    def editar_estado(self, message_id: int, texto: str, html: bool = False) -> None:
        datos = {
            "chat_id": self.chat_id,
            "message_id": message_id,
            "text": texto,
            "disable_web_page_preview": True,
        }
        if html:
            datos["parse_mode"] = "HTML"
        self._json("editMessageText", datos)

    def escribiendo(self) -> None:
        """`sendChatAction` typing: «escribiendo…» unos 5 s, o hasta el
        siguiente mensaje del bot."""
        self._json("sendChatAction", self._con_hilo({"chat_id": self.chat_id,
                                                     "action": "typing"}))

    def borrar_estado(self, message_id: int) -> None:
        self._json("deleteMessage", {"chat_id": self.chat_id, "message_id": message_id})

    # --- tarjetas (docs/plan-secre-una/plan.md, fase 2) ---------------------------
    #
    # El texto llega ya pintado por `lasecre.render`: HTML de la Bot API o,
    # si Telegram rechazó el formato, texto plano (`html=False`). `teclado` es
    # un `reply_markup` de botones (`{"inline_keyboard": [...]}`) o None.

    def enviar_tarjeta(self, texto: str, teclado: dict | None, silencioso: bool = False,
                       html: bool = True) -> int:
        """`sendMessage` de una tarjeta. Devuelve su message_id.

        `silencioso=True` la manda sin sonido (`disable_notification`).
        """
        datos = {"chat_id": self.chat_id, "text": texto, "disable_web_page_preview": True}
        if html:
            datos["parse_mode"] = "HTML"
        if silencioso:
            datos["disable_notification"] = True
        if teclado:
            datos["reply_markup"] = teclado
        respuesta = self._json("sendMessage", self._con_hilo(datos))
        message_id = (respuesta.get("result") or {}).get("message_id")
        if not isinstance(message_id, int):
            raise TelegramError("sendMessage: sin message_id")
        return message_id

    def editar_tarjeta(self, message_id: int, texto: str, teclado: dict | None,
                       html: bool = True) -> None:
        """`editMessageText` de una tarjeta. Una edición nunca suena.

        Sin `teclado`, la tarjeta se queda sin botones. Si el texto y los
        botones ya eran esos, Telegram contesta «message is not modified»: no
        es un fallo.
        """
        datos = {"chat_id": self.chat_id, "message_id": int(message_id), "text": texto,
                 "disable_web_page_preview": True,
                 "reply_markup": teclado or {"inline_keyboard": []}}
        if html:
            datos["parse_mode"] = "HTML"
        try:
            self._json("editMessageText", datos)
        except TelegramError as error:
            if "message is not modified" not in str(error).lower():
                raise

    # --- panel fijado y botones de siguiente paso (fase 6) ------------------------

    def fijar(self, message_id: int) -> None:
        """`pinChatMessage` sin avisar a nadie (`disable_notification`)."""
        self._json("pinChatMessage", {"chat_id": self.chat_id, "message_id": int(message_id),
                                      "disable_notification": True})

    def desfijar(self, message_id: int) -> None:
        """`unpinChatMessage` de ese mensaje. Si ya no estaba fijado, nada."""
        try:
            self._json("unpinChatMessage", {"chat_id": self.chat_id,
                                            "message_id": int(message_id)})
        except TelegramError as error:
            if "not pinned" not in str(error).lower():
                raise

    def poner_teclado(self, message_id: int, teclado: dict | None) -> None:
        """`editMessageReplyMarkup`: cambia los botones de un mensaje sin tocar
        su texto (la respuesta de la secre, que manda Hermes)."""
        self._json("editMessageReplyMarkup", {"chat_id": self.chat_id,
                                              "message_id": int(message_id),
                                              "reply_markup": teclado or {"inline_keyboard": []}})

    # --- interno ----------------------------------------------------------

    def _con_hilo(self, datos: dict) -> dict:
        if self.hilo:
            datos["message_thread_id"] = self.hilo
        return datos

    def _json(self, metodo: str, datos: dict) -> dict:
        return self._llamar(
            metodo, json.dumps(datos).encode(), {"Content-Type": "application/json"}
        )

    def _llamar(self, metodo: str, cuerpo: bytes, cabeceras: dict[str, str]) -> dict:
        url = f"{_api()}/bot{self._token}/{metodo}"
        try:
            crudo = self._transporte(url, cuerpo, cabeceras, self.timeout_s)
        except urllib.error.HTTPError as exc:
            # `str(HTTPError)` no lleva la URL, pero `exc.url` sí: no se toca.
            # Telegram explica el 400 en el cuerpo («can't parse entities»,
            # «message is not modified»): hace falta para decidir qué hacer.
            motivo = self._descripcion(exc)
            raise TelegramError(f"{metodo}: HTTP {exc.code}{motivo}") from None
        except Exception as exc:  # noqa: BLE001 — la URL lleva el token dentro
            raise TelegramError(f"{metodo}: {type(exc).__name__}") from None
        try:
            respuesta = json.loads(crudo)
        except json.JSONDecodeError:
            raise TelegramError(f"{metodo}: respuesta ilegible") from None
        if not respuesta.get("ok"):
            descripcion = str(respuesta.get("description") or "rechazado")
            raise TelegramError(f"{metodo}: {descripcion.replace(self._token, '<oculto>')}")
        return respuesta

    def _descripcion(self, exc: urllib.error.HTTPError) -> str:
        """«: <description>» del cuerpo JSON de un error HTTP, sin el token."""
        try:
            datos = json.loads(exc.read() or b"{}")
        except Exception:  # noqa: BLE001 — sin cuerpo legible, solo el código
            return ""
        descripcion = datos.get("description") if isinstance(datos, dict) else None
        if not isinstance(descripcion, str) or not descripcion.strip():
            return ""
        return ": " + descripcion.strip()[:300].replace(self._token, "<oculto>")

    def __repr__(self) -> str:
        return f"Telegram(chat_id={self.chat_id!r}, token=<oculto>)"

    __str__ = __repr__


FICHERO_BOT = "telegram-bot.json"
_USUARIO = __import__("re").compile(r"^[A-Za-z][A-Za-z0-9_]{3,31}$")


def usuario_del_bot(raiz: Path | str, env_perfil: Path | str | None = None,
                    transporte: Transporte | None = None) -> str:
    """El usuario del bot de la secre («secre_bot»), para los enlaces
    `https://t.me/<bot>?start=…` (plan-secre-bark, punto 5).

    `SECRETARIA_BOT_USUARIO` manda; si no, la caché `telegram-bot.json` de la
    raíz de estado; si no, `getMe` con el token del perfil, y se cachea. Vacío
    si no hay forma de saberlo (sin token, sin red). Nunca lanza.
    """
    import json as _json

    propio = os.environ.get("SECRETARIA_BOT_USUARIO", "").strip().lstrip("@")
    if propio:
        return propio if _USUARIO.match(propio) else ""
    ruta = Path(raiz) / FICHERO_BOT
    try:
        guardado = _json.loads(ruta.read_text(encoding="utf-8")).get("usuario", "")
        if isinstance(guardado, str) and _USUARIO.match(guardado):
            return guardado
    except (OSError, ValueError, AttributeError):
        pass
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "") or (
        leer_env(env_perfil).get("TELEGRAM_BOT_TOKEN", "") if env_perfil else "")
    if not token:
        return ""
    try:
        respuesta = Telegram(token, "0", transporte=transporte)._json("getMe", {})
        usuario = str((respuesta.get("result") or {}).get("username") or "")
    except Exception:  # noqa: BLE001 — sin usuario, sin enlace de vuelta
        return ""
    if not _USUARIO.match(usuario):
        return ""
    try:
        escribir_atomico(ruta, _json.dumps({"usuario": usuario}))
    except OSError:
        pass
    return usuario


def _api() -> str:
    """La Bot API, o un servidor local de pruebas (`SECRETARIA_TELEGRAM_API`).

    Solo se acepta 127.0.0.1 o localhost: la URL lleva el token dentro.
    """
    from urllib.parse import urlsplit

    alternativa = os.environ.get(VARIABLE_API, "")
    if alternativa and urlsplit(alternativa).hostname in ("127.0.0.1", "localhost"):
        return alternativa.rstrip("/")
    return API


def leer_env(ruta: Path | str) -> dict[str, str]:
    """Lee un `.env` de forma literal: sin expandir, sin ejecutar nada.

    No usa `dotenv` porque el dominio no tiene dependencias, y porque el
    perfil solo necesita `CLAVE=valor` con comillas opcionales.
    """
    valores: dict[str, str] = {}
    camino = Path(ruta)
    if not camino.is_file():
        return valores
    for linea in camino.read_text(encoding="utf-8").splitlines():
        limpia = linea.strip()
        if not limpia or limpia.startswith("#") or "=" not in limpia:
            continue
        clave, _, valor = limpia.partition("=")
        valor = valor.strip()
        if len(valor) >= 2 and valor[0] == valor[-1] and valor[0] in "\"'":
            valor = valor[1:-1]
        valores[clave.strip()] = valor
    return valores


def _multipart(
    frontera: str,
    campos: dict[str, str],
    fichero: tuple[str, str, str, bytes],
) -> bytes:
    marca = f"--{frontera}".encode()
    partes: list[bytes] = []
    for nombre, valor in campos.items():
        partes += [
            marca,
            f'Content-Disposition: form-data; name="{nombre}"'.encode(),
            b"",
            str(valor).encode("utf-8"),
        ]
    campo, nombre_fichero, tipo, datos = fichero
    partes += [
        marca,
        (
            f'Content-Disposition: form-data; name="{campo}"; '
            f'filename="{nombre_fichero}"'
        ).encode(),
        f"Content-Type: {tipo}".encode(),
        b"",
        datos,
        marca + b"--",
        b"",
    ]
    return b"\r\n".join(partes)
