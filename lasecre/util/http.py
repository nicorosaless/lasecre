"""HTTP con conexiones keep-alive: el pool de Composio y un `urlopen` que lo usa.

`abrir` se comporta como `urllib.request.urlopen` en lo que miran los
llamadores: las mismas cabeceras por defecto (`User-Agent: Python-urllib/x.y`
y el `Content-Type` de formulario si hay cuerpo sin tipo), `HTTPError` si el
estado no es 2xx (con cuerpo y cabeceras legibles), `URLError` si falla antes
de mandar la petición y el error tal cual si falla al leer la respuesta. Lee
el cuerpo entero y devuelve una `Respuesta`. `pedir` es igual, pero devuelve
también los errores HTTP como `Respuesta`.

Diferencias con `urlopen`: no sigue redirecciones (un 3xx es `HTTPError`) y
no usa proxies del entorno. Por eso solo sirve para APIs de destino fijo.

Pool: una lista de conexiones libres por esquema, host y puerto. Un GET o HEAD
toma una libre y, si el servidor la había cerrado, se repite una vez por una
nueva. El resto de métodos van siempre por una nueva (no se sabe si el
servidor llegó a hacerlos), que luego queda libre para otras.
"""

from __future__ import annotations

import http.client
import io
import json
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlsplit

POOL_MAX = 8
POOL_OCIOSA_S = 30  # una conexión parada más tiempo se cierra en vez de reutilizarse
CERRADA = (http.client.RemoteDisconnected, http.client.BadStatusLine, ConnectionResetError,
           ConnectionAbortedError, BrokenPipeError)
_REPETIBLES = frozenset({"GET", "HEAD"})
_AGENTE = f"Python-urllib/{urllib.request.__version__}"


def con_timeout(conexion, timeout: float) -> None:
    conexion.timeout = timeout
    sock = getattr(conexion, 'sock', None)
    if sock is not None:
        sock.settimeout(timeout)


def cerrar(conexion) -> None:
    try:
        conexion.close()
    except Exception:  # noqa: BLE001 - cerrar es best effort
        pass


class Pool:
    """Conexiones libres de un mismo destino; ninguna la usan dos hilos a la vez."""

    def __init__(self, reloj: Callable[[], float] = time.monotonic, maximo: int = POOL_MAX,
                 ociosa_s: float = POOL_OCIOSA_S) -> None:
        self._reloj = reloj
        self._maximo = maximo
        self._ociosa_s = ociosa_s
        self._libres: list[tuple[object, float]] = []
        self._cerrojo = threading.Lock()

    def tomar(self, timeout: float):
        """Una conexión libre con `timeout`, o None. Cierra las que llevan demasiado paradas."""
        ahora = self._reloj()
        with self._cerrojo:
            while self._libres:
                conexion, usada = self._libres.pop()
                if ahora - usada <= self._ociosa_s:
                    con_timeout(conexion, timeout)
                    return conexion
                cerrar(conexion)
        return None

    def devolver(self, conexion) -> None:
        with self._cerrojo:
            if len(self._libres) < self._maximo:
                self._libres.append((conexion, self._reloj()))
                return
        cerrar(conexion)

    def vaciar(self) -> None:
        with self._cerrojo:
            libres, self._libres = self._libres, []
        for conexion, _ in libres:
            cerrar(conexion)


@dataclass(frozen=True, slots=True)
class Respuesta:
    estado: int
    cabeceras: dict[str, str]  # en minúsculas
    cuerpo: bytes
    motivo: str = field(default="", compare=False)
    mensaje: http.client.HTTPMessage | None = field(default=None, compare=False, repr=False)

    def json(self):
        return json.loads(self.cuerpo)


_POOLS: dict[tuple[str, str, int], Pool] = {}
_CERROJO_POOLS = threading.Lock()


def _pool(clave: tuple[str, str, int]) -> Pool:
    with _CERROJO_POOLS:
        return _POOLS.setdefault(clave, Pool())


def vaciar() -> None:
    """Cierra todas las conexiones libres (pruebas, o tras un cambio de red)."""
    with _CERROJO_POOLS:
        pools = list(_POOLS.values())
    for pool in pools:
        pool.vaciar()


def _nueva(esquema: str, host: str, puerto: int, timeout: float):
    clase = http.client.HTTPSConnection if esquema == "https" else http.client.HTTPConnection
    return clase(host, puerto, timeout=timeout)


_REDIRECCIONES = frozenset({301, 302, 303, 307, 308})
_MAX_REDIRECCIONES = 10  # el mismo tope que urllib


def pedir(peticion: str | urllib.request.Request, *, timeout: float) -> Respuesta:
    """Como `abrir`, pero un estado que no es 2xx también vuelve como `Respuesta`.

    Un GET o HEAD sigue las redirecciones al mismo esquema, host y puerto, como
    `urlopen` (hay APIs que responden 301 a cada ruta sin barra final;
    revisión del 9-12). A otro host no: las cabeceras, con su `Authorization`,
    no salen de donde se pidieron, y vuelve el 3xx tal cual.
    """
    if isinstance(peticion, str):
        peticion = urllib.request.Request(peticion)
    respuesta = _una(peticion, timeout)
    for _ in range(_MAX_REDIRECCIONES):
        destino = respuesta.cabeceras.get("location")
        if (respuesta.estado not in _REDIRECCIONES or not destino
                or peticion.get_method() not in _REPETIBLES):
            return respuesta
        url = urljoin(peticion.full_url, destino)
        antes, despues = urlsplit(peticion.full_url), urlsplit(url)
        if (antes.scheme, antes.hostname, antes.port) != (despues.scheme, despues.hostname, despues.port):
            return respuesta
        peticion = urllib.request.Request(url, headers=dict(peticion.header_items()),
                                          method=peticion.get_method())
        respuesta = _una(peticion, timeout)
    return respuesta


def _una(peticion: urllib.request.Request, timeout: float) -> Respuesta:
    partes = urlsplit(peticion.full_url)
    if partes.scheme not in ("http", "https") or not partes.hostname:
        raise urllib.error.URLError(f"unknown url type: {partes.scheme}")
    puerto = partes.port or (443 if partes.scheme == "https" else 80)
    metodo = peticion.get_method()
    cabeceras = dict(peticion.header_items())
    nombres = {k.lower() for k in cabeceras}
    if peticion.data is not None and "content-type" not in nombres:
        cabeceras["Content-type"] = "application/x-www-form-urlencoded"
    if "user-agent" not in nombres:
        cabeceras["User-agent"] = _AGENTE
    pool = _pool((partes.scheme, partes.hostname, puerto))
    repetible = metodo in _REPETIBLES
    for intento in range(2 if repetible else 1):
        conexion = pool.tomar(timeout) if repetible and intento == 0 else None
        del_pool = conexion is not None
        conexion = conexion or _nueva(partes.scheme, partes.hostname, puerto, timeout)
        try:
            try:
                conexion.request(metodo, peticion.selector, peticion.data, cabeceras)
            except OSError as error:
                if del_pool and isinstance(error, CERRADA):
                    raise
                raise urllib.error.URLError(error) from None
            respuesta = conexion.getresponse()
            cuerpo = respuesta.read()
        except BaseException as error:
            cerrar(conexion)
            if del_pool and isinstance(error, CERRADA):
                continue  # el servidor cerró la conexión ociosa: otra nueva
            raise
        if respuesta.will_close or not repetible:
            # Un POST nunca toma del pool: dejarla ahí solo acumula sockets
            # que nadie reutiliza ni caduca (revisión del 9-12).
            cerrar(conexion)
        else:
            pool.devolver(conexion)
        return Respuesta(respuesta.status, {k.lower(): v for k, v in respuesta.getheaders()},
                         cuerpo, respuesta.reason, respuesta.msg)
    raise AssertionError("inalcanzable")


def abrir(peticion: str | urllib.request.Request, *, timeout: float) -> Respuesta:
    """`urllib.request.urlopen(peticion, timeout=timeout)` por el pool, con el cuerpo leído."""
    respuesta = pedir(peticion, timeout=timeout)
    if not 200 <= respuesta.estado < 300:
        url = peticion if isinstance(peticion, str) else peticion.full_url
        raise urllib.error.HTTPError(url, respuesta.estado, respuesta.motivo, respuesta.mensaje,
                                     io.BytesIO(respuesta.cuerpo))
    return respuesta
