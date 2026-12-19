"""Canales de avisos: por dónde llega al móvil lo que la secre avisa por su cuenta.

Un `CanalAvisos` recibe un aviso ya montado y lo hace llegar. El aviso es el
mismo diccionario que hoy se manda a Bark (`lasecre.pushes.push`), así que
el repartidor (`lasecre.avisos.Repartidor`) no cambia: llama a `disponible`,
`enviar(aviso)` y `borrar(id)`, y captura `bark.BarkError`. Todos los errores
de este módulo heredan de ahí.

Claves que entienden los canales (las de Bark; las demás se ignoran):

    title, subtitle, body o markdown, group, level, url, id, copy

Cuatro canales, sin dependencias fuera de la biblioteca estándar:

- **`telegram`** (por defecto). El bot de la secre por la Bot API directa
  (`avisos.CanalBot`), sin nada más que configurar. Es también el respaldo de
  siempre de los códigos, porque no deja nada en la sesión de Hermes.
- **`bark`**. `lasecre.bark.Bark` tal cual: AES-256-CBC con la clave de
  `bark.env`, borrado y reemplazo por `id`.
- **`ntfy`**. Un tema de ntfy, propio o público, con el JSON de publicación
  (https://docs.ntfy.sh/publish/#publish-as-json) y token opcional.
- **`webhook`**. Un `POST` con un JSON genérico a la URL que se quiera
  (Home Assistant, n8n, un script propio), con token opcional.

ntfy y el webhook no van cifrados de punta a punta: el servidor ve el texto.
Por eso **nunca llevan un código** (`copy`): lo rechazan con `CanalError` y el
repartidor lo manda por Telegram, como ya hace cuando Bark falla. Lo demás sale
tal cual. Quien no quiera eso, que use Bark o Telegram.

La factoría `construir_canal_avisos` elige el canal por
`SECRETARIA_CANAL_AVISOS` y cae a Telegram si el elegido no está configurado:

    SECRETARIA_CANAL_AVISOS=ntfy              # telegram | bark | ntfy | webhook
    SECRETARIA_NTFY_URL=https://ntfy.example.test/mi-tema
    SECRETARIA_NTFY_TOKEN=tk_…                # opcional
    SECRETARIA_WEBHOOK_URL=https://hooks.example.test/secre
    SECRETARIA_WEBHOOK_TOKEN=…                # opcional

Bark sigue leyendo `bark.env` (`lasecre.bark.ruta_env`). Sin
`SECRETARIA_CANAL_AVISOS`, el repartidor usa Bark como hasta ahora o, si
`avisos.toml` lo pide, el **enrutador por grupo** (`CanalEnrutado`) entre Bark
y la **app** propia por APNs (`CanalApns`, `lasecre.apns`), cifrada de punta
a punta como Bark, así que sí lleva códigos:

    canal = "bark"     # bark | ambos | app  (global)
    agrupar = "todo"   # todo | grupo  (thread-id de la app)
    [canales]          # por grupo; gana al global
    caja = "app"

Con `app`, si APNs falla o no hay dispositivos, sale por Bark. Con `ambos`,
basta con que llegue por uno. Sin dispositivos emparejados, todo es `bark`.

Ningún error lleva el token, la URL completa ni el texto del aviso.
"""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping
from typing import Protocol, runtime_checkable

from lasecre import bark as barks

TIPOS = ("telegram", "bark", "ntfy", "webhook")
POR_DEFECTO = "telegram"
VAR_TIPO = "SECRETARIA_CANAL_AVISOS"

# `level` de Bark → `priority` de ntfy (1 min … 5 max).
PRIORIDAD_NTFY = {"passive": 2, "active": 3, "timeSensitive": 4, "critical": 5}
_TEMA_NTFY = re.compile(r"\A[-_A-Za-z0-9]{1,64}\Z")

# `post(url, cuerpo, cabeceras) -> código HTTP`; para las pruebas.
PostHttp = Callable[[str, bytes, Mapping[str, str]], int]


class CanalError(barks.BarkError):
    """El aviso no salió. Hereda de `BarkError` para que el repartidor lo trate igual."""


class SinConfigurar(CanalError):
    """Al canal le falta configuración: no se manda nada."""


@runtime_checkable
class CanalAvisos(Protocol):
    """Lo que el repartidor necesita de un canal."""

    nombre: str

    @property
    def disponible(self) -> bool: ...

    def enviar(self, aviso: Mapping) -> None: ...

    def borrar(self, clave: str) -> None: ...


# --- piezas comunes ------------------------------------------------------------------


def _cuerpo(aviso: Mapping) -> str:
    return str(aviso.get("markdown") or aviso.get("body") or "")


def _sin_codigo(aviso: Mapping, canal: str) -> None:
    if aviso.get("copy"):
        raise CanalError(f"un código no sale por {canal}: no va cifrado de punta a punta")


def _url_valida(url: str) -> bool:
    partes = urllib.parse.urlsplit(url or "")
    return (partes.scheme in ("http", "https") and bool(partes.netloc)
            and not re.search(r"\s", url))


def _post_http(url: str, cuerpo: bytes, cabeceras: Mapping[str, str]) -> int:
    peticion = urllib.request.Request(url, data=cuerpo, method="POST", headers=dict(cabeceras))
    try:
        with urllib.request.urlopen(peticion, timeout=15) as respuesta:
            respuesta.read()
            return respuesta.status
    except urllib.error.HTTPError as error:
        return error.code
    except Exception as error:  # noqa: BLE001 — la URL puede llevar un tema privado
        raise CanalError(f"el servidor de avisos no responde ({type(error).__name__})") from None


def _cabeceras(token: str) -> dict[str, str]:
    cabeceras = {"Content-Type": "application/json; charset=utf-8"}
    if token:
        cabeceras["Authorization"] = f"Bearer {token}"
    return cabeceras


def _mandar(post: PostHttp, url: str, datos: dict, token: str, canal: str) -> None:
    estado = post(url, json.dumps(datos, ensure_ascii=False).encode("utf-8"), _cabeceras(token))
    if not 200 <= int(estado) < 300:
        raise CanalError(f"{canal} contestó HTTP {estado}")


# --- Telegram ------------------------------------------------------------------------


_ENLACE_MD = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")


def texto_llano(aviso: Mapping) -> str:
    """El aviso en texto llano: título, cuerpo, código y enlace, sin Markdown."""
    lineas = [str(aviso.get("title") or "").strip()]
    cuerpo = _ENLACE_MD.sub(r"\1: \2", _cuerpo(aviso)).replace("**", "")
    cuerpo = re.sub(r"\\([\\`*_{}\[\]()#+\-.!|>~])", r"\1", cuerpo).strip()
    if cuerpo:
        lineas.append(cuerpo)
    codigo = str(aviso.get("copy") or "")
    if codigo and codigo not in "\n".join(lineas):
        lineas.append(codigo)
    url = str(aviso.get("url") or "")
    if url and url not in "\n".join(lineas):
        lineas.append(url)
    return "\n".join(l for l in lineas if l)


class CanalTelegram:
    """Avisos por el bot de la secre. Es el canal por defecto y el respaldo.

    `canal` es lo que ya existe para Telegram: un objeto con la forma de
    `avisos.Canal` (`enviar(destino, texto, teclado, silencioso, html)`, y
    `editar`/`borrar` si los tiene), una función sin argumentos que lo
    devuelve, o un callback `enviar(texto)`. Sin `canal`, `avisos.CanalBot`
    con el token del perfil.

    Un repetido (mismo `id`) edita el mensaje y `borrar(id)` lo quita, mientras
    el proceso recuerde el mensaje. Lo de otro proceso no se puede borrar.
    """

    nombre = "telegram"

    def __init__(self, canal=None, destino: str | Callable[[], str] = "telegram",
                 env_perfil: str | None = None, motivo: str = "") -> None:
        self._canal = canal
        self._destino = destino
        self._env = env_perfil
        self._mensajes: dict[str, str] = {}
        # Por qué la factoría acabó aquí, si se pidió otro canal.
        self.motivo = motivo

    def _obtener(self):
        canal = self._canal
        if canal is None:
            from lasecre.avisos import CanalBot

            canal = self._canal = CanalBot(env_perfil=self._env)
        elif not hasattr(canal, "enviar") and callable(canal):
            try:
                import inspect

                sin_argumentos = not inspect.signature(canal).parameters
            except (TypeError, ValueError):
                sin_argumentos = False
            if sin_argumentos:
                return canal()
        return canal

    def destino(self) -> str:
        return self._destino() if callable(self._destino) else self._destino

    @property
    def disponible(self) -> bool:
        if self._canal is not None:
            return True
        from lasecre.avisos import _env_perfil
        from lasecre.telegram import Telegram

        return Telegram.desde_entorno(env_perfil=self._env or _env_perfil()) is not None

    def enviar(self, aviso: Mapping) -> None:
        texto = texto_llano(aviso)
        id_ = str(aviso.get("id") or "")
        try:
            canal = self._obtener()
            if not hasattr(canal, "enviar"):
                canal(texto)
                return
            previo = self._mensajes.get(id_) if id_ else None
            if previo and hasattr(canal, "editar"):
                canal.editar(self.destino(), previo, texto, None, False)
                return
            mensaje = canal.enviar(self.destino(), texto, None,
                                   aviso.get("level") == "passive", False)
        except CanalError:
            raise
        except Exception as error:  # noqa: BLE001 — el texto puede llevar un código
            raise CanalError(f"Telegram no aceptó el aviso ({type(error).__name__})") from None
        if id_ and mensaje:
            self._mensajes[id_] = str(mensaje)

    def borrar(self, clave: str) -> None:
        mensaje = self._mensajes.pop(str(clave), None)
        if mensaje is None:
            return
        canal = self._obtener()
        if not hasattr(canal, "borrar"):
            return
        try:
            canal.borrar(self.destino(), mensaje)
        except Exception as error:  # noqa: BLE001
            raise CanalError(f"Telegram no borró el aviso ({type(error).__name__})") from None


# --- Bark ----------------------------------------------------------------------------


class CanalBark:
    """`lasecre.bark.Bark` como canal: el mismo cifrado y el mismo JSON."""

    nombre = "bark"

    def __init__(self, bark: barks.Bark | None = None) -> None:
        self.bark = bark if bark is not None else barks.Bark()

    @property
    def disponible(self) -> bool:
        return self.bark.disponible

    def enviar(self, aviso: Mapping) -> None:
        self.bark.enviar(dict(aviso))

    def borrar(self, clave: str) -> None:
        self.bark.borrar(clave)


# --- la app por APNs ------------------------------------------------------------------


class CanalApns:
    """La app La secre por APNs (`lasecre.apns`). Disponible si hay
    emparejamiento y alguna instalación de La secre: la app Avisos ya no recibe
    alertas (19-12-2026). `borrar` es un push de fondo.

    `fuente_de(short_id)` da la `fuente` del aviso (la de `/api/avisos`) para
    meterla en el texto cifrado; sin ella, `fuente` va a null."""

    nombre = "app"

    def __init__(self, raiz=None, *, emisor=None, ruta_clave=None, agrupar: str = "todo",
                 fuente_de: Callable[[str], Mapping | None] | None = None,
                 solo_dispositivo: str | None = None,
                 reloj: Callable[[], object] | None = None) -> None:
        from lasecre import apns

        self._solo_dispositivo = solo_dispositivo

        self._apns = apns
        self._raiz = raiz
        self.dispositivos = apns.Dispositivos(raiz)
        self._ruta_clave = ruta_clave
        self._emisor = emisor
        self.agrupar = agrupar if agrupar in apns.AGRUPAR else "todo"
        self._fuente_de = fuente_de
        self._reloj = reloj

    def __repr__(self) -> str:
        return f"CanalApns(disponible={self.disponible})"

    @property
    def emisor(self):
        if self._emisor is None:
            self._emisor = self._apns.EmisorScript(raiz=self._raiz)
        return self._emisor

    def _emparejamiento(self):
        return self._apns.leer_emparejamiento(self._ruta_clave)

    def _hay_la_secre(self) -> bool:
        return any(d.get("app") == self._apns.NARU for d in self.dispositivos.destinos().values())

    @property
    def disponible(self) -> bool:
        return self._emparejamiento() is not None and self._hay_la_secre()

    def _mandar(self, envio: dict, que: str) -> None:
        emp = self._emparejamiento()
        if emp is None or not self._hay_la_secre():
            raise SinConfigurar("La secre sin emparejar o sin dispositivos")
        try:
            resultados = self._apns.mandar(envio, emisor=self.emisor, emp=emp,
                                           dispositivos=self.dispositivos, solo_dispositivo=self._solo_dispositivo)
        except self._apns.ApnsError as error:
            raise CanalError(str(error)) from None
        except Exception as error:  # noqa: BLE001 — el envío lleva la clave
            raise CanalError(f"APNs no {que} el aviso ({type(error).__name__})") from None
        if not any(isinstance(r, dict) and r.get("estado") == 200 for r in resultados):
            razones = sorted({str(r.get("razon") or r.get("estado")) for r in resultados
                              if isinstance(r, dict)})
            raise CanalError(f"APNs no {que} el aviso ({', '.join(razones)[:120] or 'sin respuesta'})")

    def enviar(self, aviso: Mapping) -> None:
        fuente = None
        if self._fuente_de and aviso.get("aviso"):
            try:
                fuente = self._fuente_de(str(aviso["aviso"]))
            except Exception:  # noqa: BLE001 — sin fuente, la app abre el aviso
                fuente = None
        ahora = self._reloj() if self._reloj else None
        try:
            envio = self._apns.envio_alerta(aviso, agrupar=self.agrupar, fuente=fuente, ahora=ahora)
        except self._apns.ApnsError as error:
            raise CanalError(str(error)) from None
        self._mandar(envio, "aceptó")

    def borrar(self, clave: str) -> None:
        self._mandar(self._apns.envio_borrar([str(clave)]), "borró")


# --- enrutador por grupo ---------------------------------------------------------------


MODOS = ("bark", "ambos", "app")


class CanalEnrutado:
    """Bark, la app o los dos, por grupo (`avisos.toml`: `canal` y `[canales]`).

    - `bark`: solo Bark.
    - `app`: solo la app. Si APNs falla o no hay dispositivos es `CanalError`
      y decide el repartidor (se reintenta; nunca Telegram). No
      cae a Bark: la persona lo quitó del iPhone (2026-12-01) y lo que va a Bark se
      perdería sin que nadie lo supiera.
    - `ambos`: los dos; basta con que llegue por uno.

    `borrar` lo intenta en todos los que pueden haberlo mandado (Bark solo si
    algún grupo lo usa) y solo falla si fallan todos los que lo intentaron."""

    nombre = "enrutado"

    def __init__(self, bark: CanalAvisos, app: CanalAvisos, *, canal: str = "bark",
                 canales: Mapping[str, str] | None = None) -> None:
        self.bark = bark
        self.app = app
        self.canal = canal if canal in MODOS else "bark"
        self.canales = {str(g): m for g, m in (canales or {}).items() if m in MODOS}

    def modo(self, grupo: str) -> str:
        return self.canales.get(str(grupo or ""), self.canal)

    def _app_lista(self) -> bool:
        try:
            return bool(self.app.disponible)
        except Exception:  # noqa: BLE001
            return False

    @property
    def _usa_bark(self) -> bool:
        """¿Algún grupo sale por Bark (`bark` o `ambos`)?"""
        return any(m != "app" for m in (self.canal, *self.canales.values()))

    @property
    def disponible(self) -> bool:
        if self._usa_bark and self.bark.disponible:
            return True
        usa_app = self.canal != "bark" or any(m != "bark" for m in self.canales.values())
        return usa_app and self._app_lista()

    def enviar(self, aviso: Mapping) -> None:
        modo = self.modo(str(aviso.get("group") or ""))
        if modo == "app":
            if not self._app_lista():
                raise CanalError("la app no tiene dispositivos emparejados")
            self.app.enviar(aviso)
            return
        if modo == "bark" or not self._app_lista():
            self.bark.enviar(aviso)
            return
        fallos = []
        for canal in (self.app, self.bark):
            try:
                canal.enviar(aviso)
            except barks.BarkError as error:
                fallos.append(error)
        if len(fallos) == 2:
            raise CanalError("ni la app ni Bark aceptaron el aviso")

    def borrar(self, clave: str) -> None:
        canales = (([self.bark] if self._usa_bark else [])
                   + ([self.app] if self._app_lista() else []))
        if not canales:
            raise CanalError("no hay ningún canal donde borrar el aviso")
        fallos = 0
        for canal in canales:
            try:
                canal.borrar(clave)
            except barks.BarkError:
                fallos += 1
        if fallos == len(canales):
            raise CanalError("no se pudo borrar el aviso en ningún canal")


# --- ntfy ----------------------------------------------------------------------------


class CanalNtfy:
    """Un tema de ntfy. `url` es la del tema: `https://servidor[/ruta]/tema`.

    Publica en JSON en la raíz del servidor (UTF-8 sin cabeceras raras), con
    `title`, `message`, `markdown`, `priority` (del `level` de Bark), `tags`
    (el grupo) y `click` (el enlace). `borrar` no hace nada: el aviso se queda
    en ntfy hasta que caduque allí.
    """

    nombre = "ntfy"

    def __init__(self, url: str, token: str = "", post: PostHttp | None = None) -> None:
        self._token = token or ""
        self._post = post or _post_http
        self._base, self._tema = "", ""
        url = (url or "").strip()
        if _url_valida(url):
            partes = urllib.parse.urlsplit(url)
            ruta, _, tema = partes.path.rstrip("/").rpartition("/")
            if _TEMA_NTFY.match(tema) and not partes.query and not partes.fragment:
                self._base = urllib.parse.urlunsplit((partes.scheme, partes.netloc, ruta + "/", "", ""))
                self._tema = tema

    def __repr__(self) -> str:
        return f"CanalNtfy(disponible={self.disponible})"

    @property
    def disponible(self) -> bool:
        return bool(self._base and self._tema)

    def datos(self, aviso: Mapping) -> dict:
        """El JSON que se publica (sin el token)."""
        datos: dict = {"topic": self._tema, "title": str(aviso.get("title") or "")}
        cuerpo = _cuerpo(aviso)
        datos["message"] = cuerpo or datos["title"]
        if aviso.get("markdown"):
            datos["markdown"] = True
        datos["priority"] = PRIORIDAD_NTFY.get(str(aviso.get("level") or ""), 3)
        if aviso.get("group"):
            datos["tags"] = [str(aviso["group"])]
        if aviso.get("url"):
            datos["click"] = str(aviso["url"])
        return datos

    def enviar(self, aviso: Mapping) -> None:
        if not self.disponible:
            raise SinConfigurar("ntfy sin una URL de tema válida")
        _sin_codigo(aviso, "ntfy")
        _mandar(self._post, self._base, self.datos(aviso), self._token, "ntfy")

    def borrar(self, clave: str) -> None:
        return None


# --- webhook -------------------------------------------------------------------------


class CanalWebhook:
    """Un `POST` con un JSON genérico a `url`:

        {"evento": "aviso", "id", "titulo", "subtitulo", "cuerpo", "markdown",
         "grupo", "nivel", "url"}           (las vacías no van)
        {"evento": "borrado", "id"}

    Vale cualquier respuesta 2xx. Token opcional como `Authorization: Bearer`.
    """

    nombre = "webhook"

    def __init__(self, url: str, token: str = "", post: PostHttp | None = None) -> None:
        self._url = (url or "").strip()
        self._token = token or ""
        self._post = post or _post_http

    def __repr__(self) -> str:
        return f"CanalWebhook(disponible={self.disponible})"

    @property
    def disponible(self) -> bool:
        return _url_valida(self._url)

    def datos(self, aviso: Mapping) -> dict:
        datos = {
            "evento": "aviso",
            "id": str(aviso.get("id") or ""),
            "titulo": str(aviso.get("title") or ""),
            "subtitulo": str(aviso.get("subtitle") or ""),
            "cuerpo": _cuerpo(aviso),
            "markdown": bool(aviso.get("markdown")),
            "grupo": str(aviso.get("group") or ""),
            "nivel": str(aviso.get("level") or ""),
            "url": str(aviso.get("url") or ""),
        }
        return {k: v for k, v in datos.items() if v not in ("", False) or k == "evento"}

    def enviar(self, aviso: Mapping) -> None:
        if not self.disponible:
            raise SinConfigurar("webhook sin una URL válida")
        _sin_codigo(aviso, "el webhook")
        _mandar(self._post, self._url, self.datos(aviso), self._token, "el webhook")

    def borrar(self, clave: str) -> None:
        if not self.disponible:
            raise SinConfigurar("webhook sin una URL válida")
        _mandar(self._post, self._url, {"evento": "borrado", "id": str(clave)}, self._token,
                "el webhook")


# --- factoría ------------------------------------------------------------------------


def construir_canal_avisos(tipo: str | None = None, *, entorno: Mapping[str, str] | None = None,
                           telegram=None, destino: str | Callable[[], str] = "telegram",
                           post: PostHttp | None = None,
                           bark_config: barks.Config | None = None) -> CanalAvisos:
    """El canal `tipo` (o el de `SECRETARIA_CANAL_AVISOS`, o Telegram).

    Si el canal pedido no existe o no está configurado, devuelve
    `CanalTelegram` con `motivo` diciendo por qué. Nunca lanza.
    `telegram` y `destino` son los de `CanalTelegram`; `post`, el HTTP de
    ntfy y webhook; `bark_config`, la de Bark (si no, `bark.env`).
    """
    entorno = os.environ if entorno is None else entorno
    elegido = (tipo or entorno.get(VAR_TIPO) or POR_DEFECTO).strip().lower()

    def respaldo(motivo: str) -> CanalTelegram:
        return CanalTelegram(telegram, destino=destino, motivo=motivo)

    if elegido == "telegram":
        return respaldo("")
    if elegido == "bark":
        canal: CanalAvisos = CanalBark(barks.Bark(bark_config))
        falta = "bark sin BARK_URL o sin una clave de cifrado de 32 caracteres en bark.env"
    elif elegido == "ntfy":
        canal = CanalNtfy(entorno.get("SECRETARIA_NTFY_URL", ""),
                          token=entorno.get("SECRETARIA_NTFY_TOKEN", ""), post=post)
        falta = "ntfy sin SECRETARIA_NTFY_URL válida (https://servidor/tema)"
    elif elegido == "webhook":
        canal = CanalWebhook(entorno.get("SECRETARIA_WEBHOOK_URL", ""),
                             token=entorno.get("SECRETARIA_WEBHOOK_TOKEN", ""), post=post)
        falta = "webhook sin SECRETARIA_WEBHOOK_URL válida"
    else:
        return respaldo(f"canal «{elegido}» desconocido (hay: {', '.join(TIPOS)})")
    try:
        disponible = canal.disponible
    except Exception:  # noqa: BLE001 — una config ilegible es una config que falta
        disponible = False
    return canal if disponible else respaldo(falta)


__all__ = ["CanalApns", "CanalAvisos", "CanalBark", "CanalEnrutado", "MODOS", "CanalError", "CanalNtfy", "CanalTelegram",
           "CanalWebhook", "POR_DEFECTO", "PRIORIDAD_NTFY", "SinConfigurar", "TIPOS",
           "VAR_TIPO", "construir_canal_avisos", "texto_llano"]
