"""Una acción de Composio por llamada, por HTTP y con la CLI de respaldo.

La secre antes buscaba la herramienta, leía su esquema y la ejecutaba por
terminal: tres rondas del modelo por acción. Aquí los esquemas ya están
resueltos y cada tool MCP es una sola ronda.

El camino normal es la API HTTP (`POST /api/v3.1/tools/execute/{SLUG}`) con un
pool de conexiones keep-alive: unos 0,45 s por llamada frente a los 3-4,6 s de
`composio execute`, que solo para arrancar gasta 1,5 s (medido el
2026-12-09). La salida es la misma que la de la CLI. `SECRETARIA_COMPOSIO=cli`
fuerza la CLI.

Cuándo se usa la CLI de respaldo, sin arriesgar una acción doble:

- Sin credenciales, sin poder conectar (la petición no salió) o con la clave
  rechazada dos veces (401/403): la CLI, que lee sus credenciales en cada
  llamada.
- Una lectura (FETCH, GET, LIST…) que pierde la conexión se repite una vez por
  una conexión nueva y, si vuelve a fallar, por la CLI.
- Una escritura va siempre por una conexión nueva. Si la red falla después de
  enviarla, no se repite: «no sé si se hizo, compruébalo».
- Un timeout no se repite nunca: sería esperar el doble.
"""
from __future__ import annotations

import http.client
import json
import os
import re
import subprocess
import threading
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Callable
from urllib.parse import quote, urlsplit

from lasecre import instancia as _instancia
from lasecre.util.http import CERRADA, Pool, cerrar as _cerrar

TIMEOUT_S = 60
# La de `instancia.toml` (`[dueno].zona`) al arrancar el proceso; sin ella, Europe/Madrid.
ZONA = _instancia.zona_local()
CONFIG_CLI = Path.home() / '.composio' / 'user_data.json'
CUENTAS_TTL_S = 600
ENFRIAMIENTO_S = 30  # tras no poder resolver el proyecto, los demás van directos a la CLI
_LECTURA = re.compile(r'_(FETCH|GET|LIST|SEARCH|FIND|QUERY|READ|DOWNLOAD|EXPORT)(_|$)')


class AppError(Exception):
    """Fallo de Todoist, Calendar o Gmail con un mensaje que el modelo puede usar."""


class ComposioError(AppError):
    pass


class _SinRed(Exception):
    """La acción no llegó a Composio por HTTP: se puede hacer por la CLI."""


def es_lectura(slug: str) -> bool:
    return bool(_LECTURA.search(slug.upper()))


class ClienteHTTP:
    """La API de Composio con las credenciales de la CLI.

    Pool de conexiones keep-alive compartido: cada petición toma una libre (o
    abre otra) y la devuelve al acabar, así que las tandas en paralelo de hilos
    nuevos reutilizan las ya abiertas, y ninguna conexión la usan dos hilos a
    la vez. El proyecto y las cuentas conectadas se leen una vez por proceso;
    las cuentas se releen a los 10 min o cuando falta un alias.
    """

    def __init__(self, credenciales: dict, conectar: Callable | None = None, timeout_s: float = TIMEOUT_S,
                 reloj: Callable[[], float] = time.monotonic, ruta_config: Path | None = None) -> None:
        self._usar(credenciales)
        self._conectar = conectar or self._conexion_nueva
        self.timeout_s = timeout_s
        self._reloj = reloj
        self._ruta_config = ruta_config
        self._pool = Pool(reloj=lambda: self._reloj())
        self._cerrojo_proyecto = threading.Lock()
        self._cerrojo_cuentas = threading.Lock()
        self._proyecto: dict | None = None
        self._proyecto_fallo = -1e18
        self._cuentas: list[dict] | None = None
        self._cuentas_leidas = 0.0
        self._cuentas_fallo = -1e18

    def _usar(self, credenciales: dict) -> None:
        # «proyecto»: una instancia nueva solo tiene la clave del proyecto
        # (`COMPOSIO_API_KEY`, cabecera `x-api-key`); sin org ni proyecto que resolver.
        self._modo_proyecto = credenciales.get('modo') == 'proyecto'
        self._clave = credenciales['api_key']
        self._org = credenciales.get('org_id')
        base = urlsplit(credenciales.get('base_url') or 'https://backend.composio.dev')
        self._esquema = base.scheme or 'https'
        self._host = base.hostname
        self._puerto = base.port

    def _conexion_nueva(self, host: str, timeout: float):
        clase = http.client.HTTPConnection if self._esquema == 'http' else http.client.HTTPSConnection
        return clase(host, self._puerto, timeout=timeout)

    @classmethod
    def desde_entorno(cls, **kw) -> 'ClienteHTTP | None':
        """La clave del proyecto del `.env` del perfil (instancia nueva). `SECRE_COMPOSIO_URL`
        sustituye `https://backend.composio.dev` en las pruebas."""
        clave = (os.environ.get('COMPOSIO_API_KEY') or '').strip()
        if not clave or '\n' in clave or '\r' in clave:
            return None
        return cls({'api_key': clave, 'modo': 'proyecto',
                    'base_url': os.environ.get('SECRE_COMPOSIO_URL') or None}, **kw)

    @staticmethod
    def _leer_config(ruta: Path) -> dict | None:
        try:
            datos = json.loads(Path(ruta).read_text())
        except (OSError, ValueError):
            return None
        if not (isinstance(datos, dict) and isinstance(datos.get('api_key'), str) and datos.get('org_id')):
            return None
        if any(c in str(v) for v in (datos['api_key'], datos['org_id']) for c in '\r\n'):
            return None
        return datos

    @classmethod
    def desde_config(cls, ruta: Path | None = None, **kw) -> 'ClienteHTTP | None':
        ruta = Path(ruta or os.environ.get('SECRETARIA_COMPOSIO_CONFIG') or CONFIG_CLI)
        datos = cls._leer_config(ruta)
        return cls(datos, ruta_config=ruta, **kw) if datos else None

    def _recargar(self) -> bool:
        """Tras un 401/403: quizá se volvió a hacer `composio login`."""
        datos = self._leer_config(self._ruta_config) if self._ruta_config else None
        if not datos or (datos['api_key'], datos['org_id']) == (self._clave, self._org):
            return False
        self._usar(datos)
        with self._cerrojo_proyecto:
            self._proyecto = None
        with self._cerrojo_cuentas:
            self._cuentas = None
        self._vaciar_pool()
        return True

    # --- pool -------------------------------------------------------------

    def _tomar(self, nueva: bool, timeout: float):
        """(conexión, si venía del pool). Una nueva se conecta aquí: si falla, no salió nada."""
        if not nueva:
            conexion = self._pool.tomar(timeout)
            if conexion is not None:
                return conexion, True
        conexion = self._conectar(self._host, timeout)
        try:
            conexion.connect()
        except TimeoutError:
            _cerrar(conexion)
            raise ComposioError(f'Composio no respondió en {timeout:.0f} s') from None
        except OSError as exc:
            _cerrar(conexion)
            raise _SinRed(f'no se pudo conectar ({type(exc).__name__})') from None
        return conexion, False

    def _devolver(self, conexion) -> None:
        self._pool.devolver(conexion)

    def _vaciar_pool(self) -> None:
        self._pool.vaciar()

    # --- transporte -------------------------------------------------------

    def _peticion(self, metodo: str, ruta: str, cuerpo: dict | None = None, *, proyecto: bool = True,
                  repetible: bool = True, timeout: float | None = None):
        """(estado, json o None, bytes). Lanza _SinRed solo si es seguro hacerlo por la CLI."""
        timeout = timeout or self.timeout_s
        if self._modo_proyecto:
            cabeceras = {'x-api-key': self._clave, 'content-type': 'application/json'}
            proyecto = False
        else:
            cabeceras = {'x-user-api-key': self._clave, 'x-org-id': self._org, 'content-type': 'application/json'}
        if proyecto:
            cabeceras['x-project-id'] = self._id_proyecto(timeout)
        datos = json.dumps(cuerpo, ensure_ascii=False).encode() if cuerpo is not None else None
        # Lo repetible empieza por el pool; si esa conexión estaba cerrada, se repite
        # una vez por una nueva. Lo que no es repetible va siempre por una nueva.
        for intento in ((False, True) if repetible else (True,)):
            conexion, del_pool = self._tomar(nueva=intento, timeout=timeout)
            try:
                conexion.request(metodo, ruta, body=datos, headers=cabeceras)
                respuesta = conexion.getresponse()
                crudo = respuesta.read()
            except BaseException as exc:
                _cerrar(conexion)
                if isinstance(exc, TimeoutError):
                    raise ComposioError(f'Composio no respondió en {timeout:.0f} s') from None
                if not isinstance(exc, (OSError, http.client.HTTPException)):
                    raise
                if del_pool and isinstance(exc, CERRADA):
                    continue  # el servidor cerró la conexión ociosa: otra nueva
                if repetible:
                    raise _SinRed(type(exc).__name__) from None
                raise ComposioError('Se perdió la conexión con Composio después de enviar la acción; '
                                    'no sé si se hizo: compruébalo antes de repetirla') from None
            self._devolver(conexion)
            try:
                json_ = json.loads(crudo)
            except ValueError:
                json_ = None
            return respuesta.status, json_, crudo
        raise _SinRed('conexión cerrada')  # solo si las dos venían cerradas, sin enviar

    def _datos_proyecto(self, timeout: float) -> dict:
        if not self._cerrojo_proyecto.acquire(timeout=timeout):
            raise ComposioError(f'Composio no respondió en {timeout:.0f} s')
        try:
            if self._proyecto is None:
                if self._reloj() - self._proyecto_fallo < ENFRIAMIENTO_S:
                    raise _SinRed('proyecto sin resolver hace poco')
                try:
                    estado, datos, _ = self._peticion('POST', '/api/v3/org/consumer/project/resolve', {},
                                                      proyecto=False, timeout=timeout)
                except (_SinRed, ComposioError):
                    # Los demás hilos no repiten la espera: 30 s directos a la CLI.
                    self._proyecto_fallo = self._reloj()
                    raise
                if estado in (401, 403):
                    raise _NoAutorizado()
                if estado != 200 or not isinstance(datos, dict) or not datos.get('project_nano_id'):
                    raise ComposioError(f'Composio no resolvió el proyecto (HTTP {estado})')
                self._proyecto = datos
            return self._proyecto
        finally:
            self._cerrojo_proyecto.release()

    def _id_proyecto(self, timeout: float | None = None) -> str:
        return self._datos_proyecto(timeout or self.timeout_s)['project_nano_id']

    def _leer_cuentas(self, timeout: float) -> list[dict]:
        cuentas, cursor = [], None
        for _ in range(20):
            ruta = '/api/v3.1/connected_accounts?limit=200' + (f'&cursor={quote(str(cursor), safe="")}' if cursor else '')
            estado, datos, _ = self._peticion('GET', ruta, timeout=timeout)
            if estado in (401, 403):
                raise _NoAutorizado()
            if estado != 200 or not isinstance(datos, dict) or not isinstance(datos.get('items'), list):
                raise ComposioError(f'Composio no devolvió las cuentas conectadas (HTTP {estado})')
            cuentas += [c for c in datos['items'] if isinstance(c, dict)]
            cursor = datos.get('next_cursor')
            if not cursor:
                break
        return cuentas

    def _cuentas_activas(self, refrescar: bool = False, timeout: float | None = None) -> list[dict]:
        timeout = timeout or self.timeout_s
        if not self._cerrojo_cuentas.acquire(timeout=timeout):
            raise ComposioError(f'Composio no respondió en {timeout:.0f} s')
        try:
            caducada = self._reloj() - self._cuentas_leidas > CUENTAS_TTL_S
            enfriando = self._reloj() - self._cuentas_fallo < ENFRIAMIENTO_S
            if (self._cuentas is None or refrescar or caducada) and not (enfriando and self._cuentas is not None):
                if enfriando:
                    raise _SinRed('cuentas sin leer hace poco')
                try:
                    self._cuentas, self._cuentas_leidas = self._leer_cuentas(timeout), self._reloj()
                except (_SinRed, ComposioError):
                    self._cuentas_fallo = self._reloj()
                    if self._cuentas is None:
                        raise
                    # Con una lista anterior, mejor esa que nada: sigue valiendo para los alias.
            cuentas = self._cuentas
        finally:
            self._cerrojo_cuentas.release()
        return [c for c in cuentas if c.get('status') == 'ACTIVE' and not c.get('is_disabled')]

    # --- cuentas ----------------------------------------------------------

    def cuentas_activas(self) -> list[dict]:
        """Las cuentas conectadas y activas del proyecto (`toolkit.slug`, `id`, …), releídas
        si hace falta. Lanza `ComposioError` si Composio no las da."""
        try:
            return self._cuentas_activas()
        except (_SinRed, _NoAutorizado):
            raise ComposioError('No pude leer las cuentas conectadas de Composio') from None

    @staticmethod
    def _toolkit(slug: str, cuentas: list[dict]) -> str | None:
        """GOOGLECALENDAR_EVENTS_LIST → googlecalendar; el toolkit conectado más largo que encaje."""
        base = slug.lower()
        candidatos = {(c.get('toolkit') or {}).get('slug') or '' for c in cuentas}
        encajan = [t for t in candidatos if t and base.startswith(t + '_')]
        return max(encajan, key=len) if encajan else None

    @staticmethod
    def _es(c: dict, cuenta: str) -> bool:
        """Como `--account` de la CLI: alias sin mayúsculas, word_id o id."""
        buscada = cuenta.strip().lower()
        return buscada in {str(c.get('alias') or '').strip().lower(), str(c.get('word_id') or '').lower(),
                           str(c.get('id') or '').lower()} - {''}

    def _destino(self, slug: str, cuenta: str | None, timeout: float) -> dict:
        for refrescar in (False, True):
            activas = self._cuentas_activas(refrescar, timeout)
            toolkit = self._toolkit(slug, activas)
            del_toolkit = [c for c in activas if (c.get('toolkit') or {}).get('slug') == toolkit] if toolkit else []
            if cuenta is None:
                if len(del_toolkit) == 1:
                    break
                if del_toolkit:  # varias: que elija Composio, como hace la CLI sin --account
                    return {'user_id': del_toolkit[0].get('user_id') or self._usuario(timeout)}
                if refrescar:
                    return {'user_id': self._usuario(timeout)}
                continue
            del_toolkit = [c for c in del_toolkit if self._es(c, cuenta)]
            if del_toolkit:
                break
        else:
            hay = sorted({c.get('alias') for c in self._cuentas_activas(timeout=timeout) if c.get('alias')
                          and (c.get('toolkit') or {}).get('slug') == toolkit})
            raise ComposioError(f'{slug}: no hay ninguna cuenta «{cuenta}» conectada en Composio'
                                + (f' (hay: {", ".join(hay)})' if hay else ''))
        elegida = del_toolkit[0]
        return {'user_id': elegida.get('user_id') or self._usuario(timeout), 'connected_account_id': elegida['id']}

    def _usuario(self, timeout: float) -> str:
        if self._modo_proyecto:
            return os.environ.get('SECRE_COMPOSIO_USUARIO') or 'default'
        proyecto = self._datos_proyecto(timeout)
        return proyecto.get('consumer_user_id') or proyecto.get('user_id') or 'default'

    # --- ejecutar ---------------------------------------------------------

    def ejecutar(self, slug: str, datos: dict, cuenta: str | None = None, timeout_s: float | None = None) -> dict:
        """La respuesta entera, con la forma de la CLI (`successful`, `data`, `error`)."""
        timeout_s = timeout_s or self.timeout_s
        for intento in (1, 2):
            try:
                cuerpo = {'arguments': datos, **self._destino(slug, cuenta, timeout_s)}
                estado, respuesta, crudo = self._peticion(
                    'POST', f'/api/v3.1/tools/execute/{slug}', cuerpo,
                    repetible=es_lectura(slug), timeout=timeout_s)
                if estado in (401, 403):
                    raise _NoAutorizado()
            except _NoAutorizado:
                # La acción no se hizo: con credenciales nuevas, otra vez; si no, la CLI.
                if intento == 1 and self._recargar():
                    continue
                raise _SinRed('clave rechazada') from None
            if estado == 200 and isinstance(respuesta, dict):
                return respuesta
            error = respuesta.get('error') if isinstance(respuesta, dict) else None
            motivo = error.get('message') if isinstance(error, dict) else error or crudo[:200].decode('utf-8', 'replace')
            # Un límite o una pasarela que no contesta es pasajero: el modelo local no reintentaba
            # (SecreBench, fallos_infra; miércoles 16 de diciembre de 2026). Una vez, no en bucle.
            pista = " Es pasajero: vuelve a intentarlo una vez." if estado in ESTADOS_PASAJEROS else ""
            raise ComposioError(f"{slug} falló (HTTP {estado}): {' '.join(str(motivo).split())[:300]}{pista}")
        raise _SinRed('clave rechazada')


ESTADOS_PASAJEROS = frozenset({429, 502, 503, 504})


class _NoAutorizado(Exception):
    pass


def en_paralelo(tareas: dict[str, Callable[[], object]]) -> dict[str, tuple[bool, object]]:
    """Ejecuta cada tarea en su hilo. Devuelve {clave: (True, valor) | (False, excepción)}."""
    def una(funcion):
        try:
            return True, funcion()
        except Exception as exc:  # noqa: BLE001 - quien llama decide qué hacer con cada fallo
            return False, exc

    if len(tareas) <= 1:
        return {k: una(f) for k, f in tareas.items()}
    with ThreadPoolExecutor(max_workers=len(tareas)) as grupo:
        futuros = {k: grupo.submit(una, f) for k, f in tareas.items()}
        return {k: f.result() for k, f in futuros.items()}


class Composio:
    def __init__(self, ejecutar=None, timeout_s: float = TIMEOUT_S, http: ClienteHTTP | None = None) -> None:
        """Sin argumentos: HTTP con las credenciales de la CLI o, si no hay, con la clave del
        proyecto (`COMPOSIO_API_KEY`, instancia nueva); la CLI si no hay ninguna.
        Con `ejecutar` y sin `http` (las pruebas): solo la CLI."""
        if http is None and ejecutar is None and os.environ.get('SECRETARIA_COMPOSIO') != 'cli':
            http = ClienteHTTP.desde_config(timeout_s=timeout_s) or ClienteHTTP.desde_entorno(timeout_s=timeout_s)
        self._lanzar = ejecutar or subprocess.run
        self.http = http
        self.timeout_s = timeout_s

    def ejecutar(self, slug: str, datos: dict, cuenta: str | None = None, timeout_s: float | None = None) -> dict:
        """Devuelve `data`. Cualquier fallo es ComposioError: nunca «no hay nada».

        `timeout_s` acota esta llamada (por defecto, el del cliente)."""
        timeout_s = timeout_s or self.timeout_s
        if self.http is not None:
            inicio = time.monotonic()
            try:
                return _validar(slug, self.http.ejecutar(slug, datos, cuenta, timeout_s=timeout_s))
            except _SinRed:
                # No llegó a Composio por HTTP: la CLI, con lo que quede de plazo.
                timeout_s -= time.monotonic() - inicio
                if timeout_s < 5:
                    raise ComposioError(f'{slug}: Composio no responde y no queda plazo para la CLI') from None
        argv = ['composio', 'execute', slug, '-d', json.dumps(datos, ensure_ascii=False)]
        if cuenta:
            argv += ['--account', cuenta]
        try:
            p = self._lanzar(argv, capture_output=True, text=True, timeout=timeout_s)
        except subprocess.TimeoutExpired:
            raise ComposioError(f'{slug} no respondió en {timeout_s:.0f} s') from None
        except (OSError, subprocess.SubprocessError) as exc:
            raise ComposioError(f'{slug}: no se pudo lanzar composio ({type(exc).__name__})') from None
        try:
            respuesta = json.loads(p.stdout)
            if not isinstance(respuesta, dict):
                raise ValueError
        except ValueError:
            motivo = ' '.join((p.stderr or p.stdout or '').split())[:200]
            raise ComposioError(f'{slug}: salida ilegible de composio (código {p.returncode}) {motivo}'.strip()) from None
        if respuesta.get('storedInFile'):
            respuesta = _leer_fichero(slug, respuesta)
        return _validar(slug, respuesta)


def _validar(slug: str, respuesta: dict) -> dict:
    if respuesta.get('successful') is not True:
        data = respuesta.get('data')
        motivo = respuesta.get('error') or (data.get('message') if isinstance(data, dict) else None) or 'sin motivo'
        raise ComposioError(f"{slug} falló: {' '.join(str(motivo).split())[:300]}")
    data = respuesta.get('data')
    if not isinstance(data, dict):
        raise ComposioError(f'{slug}: respuesta sin datos')
    return data


def _leer_fichero(slug: str, respuesta: dict) -> dict:
    """Las salidas grandes llegan en un fichero aparte; el JSON real está ahí."""
    try:
        completa = json.loads(Path(respuesta['outputFilePath']).read_text())
        if not isinstance(completa, dict):
            raise ValueError
    except (KeyError, TypeError, OSError, ValueError):
        raise ComposioError(f'{slug}: no se pudo leer la salida guardada en fichero') from None
    return completa


def sin_acentos(texto: str) -> str:
    """Clave de comparación de nombres: sin mayúsculas, acentos ni espacios de más."""
    plano = unicodedata.normalize('NFKD', texto or '')
    return ' '.join(''.join(c for c in plano if not unicodedata.combining(c)).casefold().split())


def a_madrid(iso: str | None) -> str | None:
    """Fecha u hora de una API a lo que lee la persona: YYYY-MM-DD o YYYY-MM-DDTHH:MM de Madrid.

    Una hora sin zona es flotante (Todoist) y se deja como está.
    """
    if not iso:
        return None
    if len(iso) == 10:
        return iso
    momento = datetime.fromisoformat(iso.replace('Z', '+00:00'))
    if momento.tzinfo is not None:
        momento = momento.astimezone(ZONA)
    return momento.strftime('%Y-%m-%dT%H:%M')
