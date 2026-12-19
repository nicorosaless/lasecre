"""Las siete acciones que la secretaria expone a Codex, sin transporte.

`mcp_server` es el JSON-RPC que las publica; aquí está lo que hacen. La
separación existe para poder probarlas sin levantar un proceso, y porque el
transporte es lo único de este par que puede cambiar de forma.

Regla que gobierna el módulo entero: **ningún resultado, log o
excepción puede contener los seis dígitos de un 2FA.** El código entra por el
buzón, se teclea en el navegador y muere ahí. Lo que vuelve a Codex es
`{"ok": true, "estado": "trabajando"}` y nada más.
"""

from __future__ import annotations

from lasecre.memoria import MemoriaRepo, MemoriaError
from lasecre.calendario import Calendarios, CalendarioError
from lasecre.agenda import Agenda
from lasecre.bandeja import Bandeja
from lasecre.composio import AppError, Composio
import hashlib
import json
import logging

import os
import re
import threading
import time
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Callable, Iterator
from urllib.parse import urlsplit

from lasecre.almacen import Almacen, EstadoSolicitud, TipoSolicitud
from lasecre.buzon import Buzon, publicar_en_tuberia
from lasecre import cajita, instancia
from lasecre.pw import host_de
from lasecre.datos import Formato
from lasecre.dosfa import RedactorDosFA
from lasecre.estados import (
    Estado,
    Razon,
    Tarea,
    razones_legales,
)
from lasecre.evidencia import AlmacenEvidencia
from lasecre.peticiones import Peticiones
from lasecre.permisos import Accion, requiere_aprobacion
from lasecre.rutas import Rutas
from lasecre.telegram import Telegram, leer_env
# `vigilancias` es de la caja (plan §2.1) pero solo usa la biblioteca estándar y
# `Sonda` se construye con el servicio: se queda aquí hasta que salga su módulo.
from lasecre.vigilancias import (
    EstadoVigilancia,
    ObjetivoInvalido,
    Sonda,
    parsear_objetivo,
)

# El código de los módulos (navegador, escritorio, tareas, caja, casos) se
# importa dentro del método que lo usa: importar el MCP en una máquina sin nada
# de la persona no lo carga (contrato v1, §2; `tests/test_arquitectura.py`).
if TYPE_CHECKING:
    from lasecre.casos import BibliotecaCasos
    from lasecre.cua import CuaDriver
    from lasecre.web import Web

logger = logging.getLogger(__name__)

INTERVALO_SONDEO = 0.25
TIMEOUT_2FA = 300
# Lo que `pedir_dato` no pide nunca: secretos que no son un código de un solo uso.
PIDE_SECRETO = re.compile(
    r"(?i)api[\s_-]?key|clave\s+(de\s+)?(la\s+)?api|\btoken\b|contrase[ñn]a|password|passwd|secret|credencial|"
    r"clave\s+privada|\.env\b")
TIMEOUT_APROBACION = 120
# Un `lanzar_hilo` diferido espera el botón de la persona quince minutos. No bloquea
# la llamada MCP ni `cerrojo_dueno` (2026-12-07): la tarjeta sale y la llamada
# vuelve al momento; el hilo lo lanza el plugin al pulsar «Sí, lanzar».
# `pedir_dato` con destino fichero: lo que espera la tubería a su lector.
TTL_FICHERO_DATO_S = 120
DESTINOS_DATO = ("ventana", "chrome", "fichero")
SIGUIENTE_DATO = {
    "ventana": "La persona ya contestó y el dato está escrito en el campo. Mira la pantalla y sigue con "
               "el encargo; si pide otro código, otro pedir_dato.",
    "chrome": "La persona ya contestó y el dato está escrito en el campo. Lee la página y sigue.",
    "fichero": "La persona ya contestó. Pasa la ruta a la herramienta que la consume y sigue.",
}
# Pestañas del Chrome de la secre a las que se puede llevar un dato. «web» es
# la pestaña propia de `web_*` (la del último perfil abierto, en su navegador).
PESTANAS_DATO = {"secre": "chrome-secre-tab", "web": None}

VAR_RAIZ = "SECRETARIA_RAIZ_ESTADO"
VAR_PROPIETARIO = "SECRETARIA_PROPIETARIO"
VAR_ALLOWED_USERS = "TELEGRAM_ALLOWED_USERS"
VAR_ENV_PERFIL = "SECRETARIA_ENV_PERFIL"
VAR_INTERVALO = "SECRETARIA_INTERVALO_SONDEO"
VAR_DUENO_ESCRITORIO = "SECRETARIA_DUENO_ESCRITORIO"

Reloj = Callable[[], datetime]


def ahora_utc() -> datetime:
    """El reloj por defecto: ahora, o el día fijo del banco (`calculo.ahora_fija`)."""
    from lasecre.calculo import ahora_fija

    return ahora_fija() or datetime.now(timezone.utc)


def _sin_query(url: str) -> str:
    return url.split("?", 1)[0]


class SecretariaError(Exception):
    """Fallo esperable de una tool. El mensaje ya viene redactado."""


# --- concurrencia -----------------------------------------------------------
#
# El servidor MCP corre cada `tools/call` en su hilo (2026-11-19: en serie, un
# `pedir_dato` de cinco minutos dejaba sin contestar el ping de Hermes y Hermes
# reconectaba). Cada hilo lleva su `corte`: lo pone el servidor si Hermes
# cancela la llamada o cierra stdin, y las esperas de aquí lo miran en cada
# vuelta para cerrar su solicitud y salir en vez de quedarse colgadas.

_HILO = threading.local()


@contextmanager
def cancelable(corte: threading.Event) -> Iterator[None]:
    """Las esperas de este hilo acaban en cuanto se ponga `corte`."""
    previo = getattr(_HILO, "corte", None)
    _HILO.corte = corte
    try:
        yield
    finally:
        _HILO.corte = previo


def cancelada() -> bool:
    corte = getattr(_HILO, "corte", None)
    return corte is not None and corte.is_set()


def _dormir(segundos: float) -> None:
    corte = getattr(_HILO, "corte", None)
    if corte is None:
        time.sleep(segundos)
    else:
        corte.wait(segundos)


@contextmanager
def turno(cerrojo: threading.RLock, que: str) -> Iterator[None]:
    """Toma `cerrojo` lo que haga falta esperar, salvo que corten la llamada."""
    while not cerrojo.acquire(timeout=0.05):
        if cancelada():
            raise SecretariaError(f"cancelada mientras esperaba {que}")
    try:
        yield
    finally:
        cerrojo.release()


class PropietarioSinDefinir(Exception):
    """Sin propietario no hay traspaso posible, y el silencio sería peor.

    Una solicitud creada con `propietario=0` no la reconoce nadie:
    `Interceptor.procesar` compara contra el id del remitente, no encuentra
    coincidencia, devuelve `allow`, y los seis dígitos siguen su camino hasta
    el LLM, `state.db` y `gateway.log`. Es exactamente el fallo que todo este
    módulo existe para evitar, y ocurriría sin un solo error en los logs. Así
    que el servidor MCP no arranca.
    """


@dataclass(frozen=True, slots=True)
class Espera:
    """Resultado de una espera bloqueante: qué la cerró."""

    resuelta: bool
    motivo: str


class Servicio:
    """Estado compartido + los adaptadores. Un objeto por proceso."""

    def __init__(
        self,
        rutas: Rutas | None = None,
        driver: CuaDriver | None = None,
        telegram: Telegram | None = None,
        reloj: Reloj = ahora_utc,
        propietario: int | None = None,
        intervalo_s: float | None = None,
        composio: Composio | None = None,
    ) -> None:
        self.rutas = (rutas or _rutas_del_entorno()).preparar()
        self.almacen = Almacen(self.rutas.db_estado)
        self.buzon = Buzon(self.rutas.buzon)
        self.evidencia = AlmacenEvidencia(self.rutas.evidencia)
        if driver is None:
            from lasecre.cua import CuaDriver

            driver = CuaDriver()
        self.driver = driver
        self._telegram = telegram
        self._sonda = Sonda()
        self.reloj = reloj
        self.propietario = (
            propietario if propietario is not None else _propietario_del_entorno()
        )
        # Una instancia nueva (`instancia.toml`) no tiene Telegram: el dueño es
        # la app (`PROPIETARIO_APP`). Las aprobaciones y los datos se piden
        # con él y el plugin los lleva a la app como tarjeta; lanzar un hilo de
        # T3 sigue fallando (`_exigir_propietario`). En la caja de la persona, sin
        # propietario no arranca.
        if not self.propietario:
            if not self._es_instancia():
                raise PropietarioSinDefinir(
                    "no hay propietario: pon SECRETARIA_PROPIETARIO o "
                    "TELEGRAM_ALLOWED_USERS en el .env del perfil"
                )
            self.propietario = instancia.PROPIETARIO_APP
        # Por dónde va la cajita de `pedir_secreto` a la app (instancia nueva).
        from lasecre import chat_app

        self.publicar_en_app = chat_app.publicar
        self.intervalo_s = intervalo_s if intervalo_s is not None else _intervalo_del_entorno()
        self.composio = composio if composio is not None else Composio()
        self._apps: dict[str, object] = {}
        # Una pregunta a la persona cada vez: el intercept da el código a la ventana
        # más reciente y, con dos permisos vivos, un «sí» no elige ninguno.
        self.cerrojo_dueno = threading.RLock()
        # El Chrome de la secre y el display :0 son uno. `Escritorio.usar` ya
        # serializa los gestos del navegador por flock; esto cubre el resto
        # (capturas, el dato tecleado) dentro del proceso. Orden: escritorio y
        # luego la persona, nunca al revés.
        self.cerrojo_escritorio = threading.RLock()
        self._web_driver: Web | None = None
        from lasecre.escritorio import Escritorio

        self.escritorio = Escritorio(
            self.rutas.raiz_estado / "escritorio.json",
            os.environ.get(VAR_DUENO_ESCRITORIO) or "secre",
            self.reloj,
        )

    def cerrar(self) -> None:
        self.almacen.cerrar()

    def __enter__(self) -> "Servicio":
        return self

    def __exit__(self, *_excepcion: object) -> None:
        self.cerrar()

    # --- tareas -----------------------------------------------------------

    def consultar_calendario(self, persona: str, desde: str, hasta: str) -> dict:
        try:
            mapa = json.loads((self.rutas.raiz_estado / 'calendarios.json').read_text())
        except (OSError, ValueError):
            raise SecretariaError('Falta configurar calendarios.json en el estado de la secre') from None
        try:
            return Calendarios(mapa, composio=self.composio).consultar(persona, desde, hasta)
        except CalendarioError as exc:
            raise SecretariaError(str(exc)) from None

    def memoria_buscar(self, consulta: str) -> dict:
        return self._memoria().buscar(consulta)

    def memoria_leer(self, tema: str) -> dict:
        return self._memoria().leer(tema)

    def memoria_guardar(self, tema: str, clave: str, texto: str, fuente: str, caduca: str | None = None,
                        version_leida: str | None = None) -> dict:
        try:
            return self._memoria().guardar(tema, clave, texto, fuente, caduca, version_leida)
        except MemoriaError as exc:
            raise SecretariaError(str(exc)) from None

    # Casos resueltos (plan-secre-una, 5; fase 10): en casos/ del mismo repo.
    def casos_buscar(self, consulta: str, k: int = 3, ambito: str | None = None,
                     proyecto: str | None = None) -> dict:
        from lasecre.casos import CasoError

        try:
            return self._casos().buscar(consulta, k, ambito, proyecto)
        except CasoError as exc:
            raise SecretariaError(str(exc)) from None

    def casos_leer(self, id: str) -> dict:
        from lasecre.casos import CasoError

        try:
            return self._casos().leer(id)
        except CasoError as exc:
            raise SecretariaError(str(exc)) from None

    def casos_guardar(self, titulo: str, problema: str, que_funciono: str, fuente: str,
                      contexto: str = '', que_se_intento: str = '', resultado: str = '',
                      cuando_no_aplica: str = '', ambito: str | None = None,
                      proyecto: str | None = None, etiquetas: list[str] | None = None,
                      herramientas: list[str] | None = None, estado: str = 'borrador') -> dict:
        from lasecre.casos import CasoError

        try:
            return self._casos().guardar(
                titulo, problema, que_funciono, fuente, contexto=contexto,
                que_se_intento=que_se_intento, resultado=resultado,
                cuando_no_aplica=cuando_no_aplica, ambito=ambito, proyecto=proyecto,
                etiquetas=etiquetas, herramientas=herramientas, estado=estado)
        except CasoError as exc:
            raise SecretariaError(str(exc)) from None

    # --- avisos (plan-secre-bark) --------------------------------------------

    def eventos_recientes(self, id: str = '', limite: int = 8, activos: bool = True,
                          grupo: str = '') -> dict:
        """Los avisos recientes (`eventos.sqlite3`) en una línea cada uno o, con
        `id` (`ev_<id>`), uno entero con su detalle y su contexto."""
        from lasecre import eventos

        libro = eventos.Libro(self.rutas.raiz_estado)
        if id:
            fila = libro.buscar(id)
            if fila is None:
                return {'ok': False, 'error': f'no hay ningún aviso {id}'}
            return {'ok': True, 'evento': eventos.bloque_para_turno(fila, ahora_utc())}
        if grupo and grupo not in eventos.GRUPOS:
            raise SecretariaError(f'grupo «{grupo}» desconocido (hay: {", ".join(eventos.GRUPOS)})')
        filas = libro.recientes(max(1, min(int(limite), 30)), activos=bool(activos), grupo=grupo)
        return {'ok': True, 'avisos': [f.linea() for f in filas]}

    def avisos_regla(self, accion: str, nota: str, grupo: str = '', origen: str = '',
                     remitente: str = '', repo: str = '', palabras: list | None = None,
                     hasta: str = '') -> dict:
        """Guarda una regla de avisos que pidió la persona (`avisos-reglas.toml`).
        Se cuenta a la app como un cambio con «Deshacer» (`lasecre.cambios`)."""
        from datetime import date

        from lasecre import reglas_avisos

        try:
            regla = reglas_avisos.Regla(
                accion=(accion or '').strip(), grupo=grupo.strip(), origen=origen.strip(),
                remitente=remitente.strip(), repo=repo.strip(),
                palabras=tuple(str(p).strip() for p in (palabras or []) if str(p).strip()),
                nota=' '.join((nota or '').split())[:200],
                hasta=date.fromisoformat(hasta) if hasta else None)
        except ValueError as exc:
            raise SecretariaError(str(exc)) from None
        if not regla.nota:
            raise SecretariaError('la regla lleva nota: quién la pidió y por qué')
        ruta = reglas_avisos.anadir(regla)
        from lasecre import cambios

        cambio = cambios.contar(self.rutas.raiz_estado, 'avisos', cambios.texto_de_regla(regla),
                                {'op': 'quitar_regla', 'regla': cambios.regla_como_dict(regla)})
        return {'ok': True, 'regla': regla.describir(), 'fichero': str(ruta), 'cambio': cambio}

    def casos_resultado(self, id: str, resultado: str, nota: str = '', fuente: str = '') -> dict:
        """Cierra un uso de un caso (fase 11): cuenta, historial y estado."""
        from lasecre.casos import CasoError

        try:
            return self._casos().resultado(id, resultado, nota=nota, fuente=fuente)
        except CasoError as exc:
            raise SecretariaError(str(exc)) from None

    def memoria_olvidar(self, tema: str, clave: str, peticion_explicita: str | None = None) -> dict:
        """Olvidar es borrar: sin una petición explícita de la persona, espera su sí.

        La aprobación se pide fuera del lock de la memoria, y lo aprobado es la
        versión de la nota que la persona vio: si cambió mientras tanto, no se borra.
        """
        memoria = self._memoria()
        try:
            vista = memoria.entrada(tema, clave)
            if vista is None:
                return {'ok': False, 'estado': 'no_existe'}
            if not self._pide_dueno(peticion_explicita):
                aprobacion = self._aprobar(
                    'borrar', f'olvidar {tema}/{clave}: {vista["linea"][:300]}')
                if not aprobacion['aprobado']:
                    return {**aprobacion, 'ok': False}
            return memoria.olvidar(tema, clave, vista['version'])
        except MemoriaError as exc:
            raise SecretariaError(str(exc)) from None

    # --- Todoist, Calendar y Gmail -------------------------------------------
    # Una tool, una llamada a Composio.

    def todoist_tareas(self, filtro: str | None = None) -> dict:
        return self._leer_app(lambda: self._todoist().tareas(filtro))

    def todoist_crear(self, contenido: str, proyecto: str | None = None, vence: str | None = None,
                      descripcion: str | None = None, prioridad: int | None = None) -> dict:
        return self._escribir_app('todoist_crear', f'{contenido} ({proyecto or "Inbox"}, {vence or "sin fecha"})',
                                  lambda: self._todoist().crear(contenido, proyecto, vence, descripcion, prioridad))

    def todoist_actualizar(self, tarea_id: str, contenido: str | None = None, vence: str | None = None,
                           descripcion: str | None = None, prioridad: int | None = None) -> dict:
        return self._escribir_app('todoist_actualizar', f'{tarea_id}: {contenido or ""} {vence or ""}'.strip(),
                                  lambda: self._todoist().actualizar(tarea_id, contenido, vence, descripcion, prioridad))

    def todoist_cerrar(self, tarea_id: str) -> dict:
        return self._escribir_app('todoist_cerrar', tarea_id, lambda: self._todoist().cerrar(tarea_id))

    def todoist_borrar(self, tarea_id: str, peticion_explicita: str | None = None) -> dict:
        """Borrar: sin una petición explícita de la persona, espera su sí, como memoria_olvidar."""
        todoist = self._todoist()
        if not self._pide_dueno(peticion_explicita):
            que = self._leer_app(lambda: todoist.describir(tarea_id))
            aprobacion = self._aprobar('borrar', f'borrar {que}'[:300])
            if not aprobacion['aprobado']:
                return {**aprobacion, 'ok': False}
        return self._escribir_app('todoist_borrar', tarea_id, lambda: todoist.borrar(tarea_id))

    def calendario_buscar(self, desde: str, hasta: str, consulta: str | None = None,
                          calendario: str | None = None, cuenta: str | None = None) -> dict:
        cuenta = self._cuenta(cuenta)
        return self._leer_app(lambda: self._agenda().buscar(desde, hasta, consulta, calendario, cuenta))

    def calendario_crear(self, titulo: str, inicio: str, fin: str, calendario: str | None = None,
                         descripcion: str | None = None, ubicacion: str | None = None,
                         cuenta: str | None = None) -> dict:
        cuenta = self._cuenta(cuenta)
        return self._escribir_app('calendario_crear', f'{titulo} {inicio}–{fin} ({calendario or "dueno"})',
                                  lambda: self._agenda().crear(titulo, inicio, fin, calendario,
                                                               descripcion, ubicacion, cuenta))

    def calendario_modificar(self, evento_id: str, calendario: str | None = None, titulo: str | None = None,
                             inicio: str | None = None, fin: str | None = None, descripcion: str | None = None,
                             ubicacion: str | None = None, cuenta: str | None = None) -> dict:
        cuenta = self._cuenta(cuenta)
        return self._escribir_app('calendario_modificar', f'{evento_id}: {titulo or ""} {inicio or ""}'.strip(),
                                  lambda: self._agenda().modificar(evento_id, calendario, titulo, inicio, fin,
                                                                   descripcion, ubicacion, cuenta))

    def calendario_borrar(self, evento_id: str, calendario: str | None = None,
                          peticion_explicita: str | None = None, cuenta: str | None = None) -> dict:
        agenda, cuenta = self._agenda(), self._cuenta(cuenta)
        if not self._pide_dueno(peticion_explicita):
            que = self._leer_app(lambda: agenda.describir(evento_id, calendario, cuenta))
            aprobacion = self._aprobar('borrar', f'borrar {que}'[:300])
            if not aprobacion['aprobado']:
                return {**aprobacion, 'ok': False}
        return self._escribir_app('calendario_borrar', evento_id,
                                  lambda: agenda.borrar(evento_id, calendario, cuenta))

    def correo_buscar(self, consulta: str | None = None, maximo: int = 10, cuenta: str | None = None,
                      incluir_cuerpo: int | None = None) -> dict:
        cuenta = self._cuenta(cuenta)
        return self._leer_app(lambda: self._app(Bandeja).buscar(consulta, maximo, cuenta, incluir_cuerpo))

    def correo_borrador(self, para: str, cuerpo: str, asunto: str = "", cuenta: str | None = None,
                        thread_id: str = "", responder_a_message_id: str = "",
                        cc: str = "") -> dict:
        """Crea un borrador en Gmail (nunca envía). Las respuestas exigen `thread_id`
        o `responder_a_message_id` para quedar dentro del hilo."""
        from lasecre import borradores

        cuenta = self._cuenta(cuenta)
        detalle = f"borrador a {para}" + (f" en el hilo {thread_id}" if thread_id else "")
        return self._escribir_app(
            "correo_borrador", detalle,
            lambda: borradores.crear_borrador(
                para, asunto, cuerpo, cuenta=cuenta, thread_id=thread_id, cc=cc,
                responder_a_message_id=responder_a_message_id,
                ejecutar=self.composio.ejecutar,
            ),
        )

    def correo_leer(self, mensaje_id: str | list | None = None, cuenta: str | None = None,
                    mensaje_ids: list | None = None) -> dict:
        """Un id (`mensaje_id`, la respuesta de siempre) o varios (`mensaje_ids`,
        o una lista en `mensaje_id`): `{correos, completo}`."""
        cuenta = self._cuenta(cuenta)
        if mensaje_ids is None and not isinstance(mensaje_id, list):
            return self._leer_app(lambda: self._app(Bandeja).leer(mensaje_id, cuenta))
        ids = list(mensaje_ids or ()) + (mensaje_id if isinstance(mensaje_id, list) else
                                         [mensaje_id] if mensaje_id else [])
        return self._leer_app(lambda: self._app(Bandeja).leer_varios(ids, cuenta))

    def _es_instancia(self) -> bool:
        """¿Instancia nueva (`instancia.toml`, aunque esté roto)? Si no, la caja de la persona."""
        try:
            return instancia.leer(self.rutas.raiz_estado) is not None
        except instancia.InstanciaRota:
            return True

    def _cuenta(self, cuenta: str | None) -> str | None:
        """La cuenta de Composio que se pide. Sin ella: en la caja de la persona,
        `google` (su alias); en una instancia nueva, None, la única activa del
        toolkit (`ClienteHTTP._destino`), que no tiene alias."""
        if cuenta:
            return cuenta
        return None if self._es_instancia() else 'google'

    def _todoist(self):
        from lasecre.todoist import Todoist

        return self._app(Todoist)

    def _app(self, clase):
        """Una instancia por proceso: guarda la caché de proyectos y calendarios."""
        app = self._apps.get(clase.__name__)
        if app is None or app.composio is not self.composio:
            app = self._apps[clase.__name__] = clase(self.composio)
        return app

    def _agenda(self) -> Agenda:
        ruta = self.rutas.raiz_estado / 'calendarios.json'
        try:
            mapa = json.loads(ruta.read_text())
        except FileNotFoundError:
            # Una instancia nueva no lo necesita: su calendario es `primary`.
            if not self._es_instancia():
                raise SecretariaError('Falta configurar calendarios.json en el estado de la secre') from None
            mapa = {}
        except (OSError, ValueError):
            raise SecretariaError('Falta configurar calendarios.json en el estado de la secre') from None
        agenda = self._apps.get('Agenda')
        if agenda is None or agenda.composio is not self.composio or agenda.identidades != mapa:
            agenda = self._apps['Agenda'] = Agenda(self.composio, mapa)
        return agenda

    def _leer_app(self, hacer: Callable[[], dict]):
        try:
            return hacer()
        except AppError as exc:
            raise SecretariaError(str(exc)) from None

    def _escribir_app(self, accion: str, detalle: str, hacer: Callable[[], dict]) -> dict:
        try:
            salida = hacer()
        except AppError as exc:
            raise SecretariaError(str(exc)) from None
        return salida

    def _memoria(self) -> MemoriaRepo:
        return MemoriaRepo(self.rutas.raiz_estado / 'memoria', hoy=lambda: self.reloj().date())

    def _casos(self) -> BibliotecaCasos:
        from lasecre.casos import BibliotecaCasos

        return BibliotecaCasos(self._memoria())

    # --- escritorio compartido ---------------------------------------------

    def escritorio_tomar(self, motivo: str) -> dict:
        """Reserva el Chrome y el display `:0` para una tarea entera."""
        return self.escritorio.tomar(motivo)

    def escritorio_soltar(self) -> dict:
        return self.escritorio.soltar()

    def paso_ejecutar(self, objetivo: str) -> dict:
        from lasecre.paso_router import ejecutar
        return ejecutar(self, objetivo)

    def cua_secuencia(self, nombre: str, pasos: list | None = None) -> dict:
        from lasecre.cua_paso import secuencia
        return self._en_escritorio(secuencia, self, nombre, pasos)

    def cua_actuar(self, window_id: int | None = None, objetivo: str = "", verificar_titulo: str | None = None, paso: str | None = None,
                   x: int | None = None, y: int | None = None, app: str | None = None, leer_linea: bool = False) -> dict:
        from lasecre.cua_paso import actuar
        from lasecre.cua import CuaError
        try:
            return self._en_escritorio(actuar, self, window_id, objetivo if paso is None else paso,
                                       objetivo, verificar_titulo, x, y, app, leer_linea)
        except CuaError:
            return {"ok": False, "estado": "cua_no_disponible", "pista": "Comprueba la ventana antes de repetir."}

    def escritorio_estado(self) -> dict:
        return self.escritorio.estado()

    def _en_escritorio(self, accion, *args, **kwargs) -> dict:
        with self.escritorio.usar() as ocupado:
            if ocupado:
                return ocupado
            return accion(*args, **kwargs)

    # --- sesiones web ------------------------------------------------------

    def _esperar_login(self, *servicios: str) -> None:
        """Abre la espera de login de esos servicios (`lasecre.esperas`):
        el correo de código o de «nuevo inicio de sesión» que provoque la
        secre no le suena a la persona (plan-secre-una, 2.4). Nunca lanza."""
        from lasecre import esperas

        for servicio in servicios:
            esperas.anotar(servicio, origen="secre", raiz=self.rutas.raiz_estado, ahora=self.reloj())

    # --- web_* (pestaña propia por CDP: lasecre.web) -------------------

    def _web(self) -> Web:
        """Uno por proceso: su cerrojo ordena los gestos sobre la pestaña propia."""
        if self._web_driver is None:
            from lasecre.web import Web

            raiz = self.rutas.raiz_estado
            self._web_driver = Web(
                raiz,
                aprobar=self._aprobar,
                respalda=self._pide_dueno,
                gastar=self._gastar_aprobacion,
                evidencia=lambda png, pie: self._enviar_captura_en_memoria(png, pie),
                contaminado=self._turno_contaminado,
            )
        return self._web_driver

    def _gastar_aprobacion(self, accion: Accion, coincide, uso: str) -> str | None:
        """Un sí `concedido` reciente que nombra lo que se ve (`guarda_cua.faltan`)."""
        from lasecre.guarda_envios import VENTANA, gastar_aprobacion_reciente

        return gastar_aprobacion_reciente(self.almacen, accion, self.propietario, self.reloj(),
                                          VENTANA, uso, coincide=coincide)

    def web_abrir(self, url: str, perfil: str | None = None) -> dict:
        return self._web().abrir(url, perfil)

    def web_estado(self, texto: bool = True) -> dict:
        return self._web().estado(texto=bool(texto))

    def web_pulsar(self, ref: int, peticion_explicita: str | None = None) -> dict:
        return self._web().pulsar(ref, peticion_explicita)

    def web_escribir(self, ref: int, texto: str, enter: bool = False,
                     peticion_explicita: str | None = None) -> dict:
        return self._web().escribir(ref, texto, enter, peticion_explicita)

    def web_elegir(self, ref: int, opcion: str) -> dict:
        return self._web().elegir(ref, opcion)

    def web_subir(self, ref: int, ruta: str, peticion_explicita: str | None = None) -> dict:
        return self._web().subir(ref, ruta, peticion_explicita)

    def web_descargar(self, ref: int, enviar: bool = False) -> dict:
        """Baja lo que descargue `ref`; con `enviar`, cada fichero también va a
        la persona por Telegram."""
        resultado = self._web().descargar(ref)
        if enviar:
            for fichero in resultado.get("ficheros") or []:
                fichero["enviado"] = False
                bot = self._bot()
                if bot is None:
                    continue
                try:
                    ruta = Path(fichero["ruta"])
                    fichero["enviado"] = bool(bot.enviar_documento(ruta.read_bytes(), ruta.name,
                                                                   ruta.name))
                except Exception:  # noqa: BLE001 — Telegram caído no deshace la descarga
                    fichero["enviado"] = False
        return resultado

    def _turno_contaminado(self) -> bool:
        """¿Leyó el turno algo de fuera? Si no se puede saber, sí (`guarda_envios`)."""
        from lasecre.guarda_envios import turno_contaminado

        try:
            return turno_contaminado(self.rutas.raiz_estado, self.reloj()) is not None
        except Exception:  # noqa: BLE001 — falla cerrado
            return True

    def web_login(self, entrada: str | None = None) -> dict:
        perfil = self._web().perfil
        self._esperar_login(entrada or (perfil.entrada_pw if perfil else None) or "web")
        return self._web().login(entrada)

    def web_captura(self, caption: str) -> dict:
        """La tarea la pide o hay que enseñar algo: la pestaña, de memoria a Telegram."""
        if self._sesion_2fa_viva(self.reloj()) is not None:
            return {"ok": False, "enviada": False, "estado": "captura_bloqueada_durante_2fa"}
        r = self._web().captura()
        if not r.get("ok"):
            return {"ok": False, "enviada": False, "estado": r.get("estado") or "sin_captura"}
        return self._enviar_captura_en_memoria(r["png"], caption or r.get("titulo") or "web")

    def web_cerrar(self) -> dict:
        return self._web().cerrar()

    def _enviar_captura_en_memoria(self, png: bytes, pie: str) -> dict:
        """De memoria a Telegram, sin fichero."""
        enviada = False
        try:
            bot = self._bot()
            if bot is not None:
                bot.enviar_foto(png, pie)
                enviada = True
        except Exception:  # noqa: BLE001 — Telegram caído no tumba el gesto
            enviada = False
        return {"ok": True, "enviada": enviada, "sha256": hashlib.sha256(png).hexdigest(),
                "bytes": len(png)}

    # --- 2FA --------------------------------------------------------------

    def pedir_dato(
        self,
        tipo: str,
        para_que: str,
        destino: str,
        ventana: str | None = None,
        selector: str | None = None,
        pestana: str = "secre",
        enter: bool = True,
        timeout_s: int = TIMEOUT_2FA,
        campo: str | None = None,
    ) -> dict:
        """Pide a la persona un dato por Telegram, lo espera y lo lleva a `destino`.

        El dato entra por el intercept del plugin (que borra el mensaje de
        la persona), cruza el buzón y se entrega aquí: tecleado en una ventana de
        cua, rellenado por CDP en el Chrome de la secre, o servido una vez por
        una tubería. El resultado nunca lo lleva. Todo el cuerpo va envuelto:
        una excepción con el dato dentro sería el fallo que esto evita.
        """
        # Antes de nada (2026-11-28, Fase 1): Bonsai pedía por aquí la API key
        # de un fichero local y se quedaba 300 s esperando. Un secreto no se
        # pide ni se pasa por chat; esto no espera a nadie.
        if PIDE_SECRETO.search(f"{tipo} {para_que}"):
            raise SecretariaError(
                "pedir_dato no sirve para claves de API, tokens ni contraseñas: no se piden ni se pasan "
                "por chat. Dile a la persona que lo copie él del fichero o de su gestor de contraseñas (pw), "
                "o pídeselo con pedir_secreto (la cajita segura).")
        try:
            formato = Formato.desde(tipo)
        except ValueError as exc:
            raise SecretariaError(str(exc)) from None
        destino = (destino or "").strip().lower()
        if destino not in DESTINOS_DATO:
            raise SecretariaError(f"destino desconocido {destino!r}: ventana, chrome o fichero")
        # El formulario tiene que seguir ahí cuando llegue el código: nadie más
        # de este proceso toca el escritorio mientras tanto.
        escritorio = nullcontext() if destino == "fichero" else turno(
            self.cerrojo_escritorio, "el escritorio")
        with escritorio:
            return self._pedir_dato(formato, para_que, destino, ventana, selector,
                                    pestana, enter, timeout_s, campo)

    def _pedir_dato(self, formato: Formato, para_que: str, destino: str,
                    ventana: str | None, selector: str | None, pestana: str,
                    enter: bool, timeout_s: int, campo: str | None) -> dict:
        if destino == "ventana" and not (ventana or "").strip():
            raise SecretariaError("destino ventana: falta `ventana` (parte del título)")
        if destino == "chrome" and (not (selector or "").strip() or pestana not in PESTANAS_DATO):
            raise SecretariaError("destino chrome: falta `selector` CSS o la pestaña no es secre o web")
        # Antes de molestar a la persona: un destino que no existe quemaría el código.
        if destino == "ventana":
            from lasecre.cua import CuaError

            try:
                etiquetas = self.driver.campos(self.driver.buscar(ventana or ""))
            except CuaError as exc:
                raise SecretariaError(f"destino ventana: {exc}") from None
            aguja = (campo or "").strip().lower()
            validos = [e for e in etiquetas if aguja in e.lower()] if aguja else etiquetas
            if len(validos) != 1:
                raise SecretariaError(
                    f"destino ventana: {len(validos)} campos encajan; los de la ventana son "
                    f"{etiquetas}. Pasa `campo` con la etiqueta del que toca.")
        hosts: tuple[str, ...] = ()
        if destino == "chrome":
            chrome = self._chrome_dato(pestana)
            if chrome is None or not chrome.tiene_campo(selector):
                raise SecretariaError(f"destino chrome: la pestaña {pestana} no tiene {selector!r}")
            if pestana == "web":
                # El dato solo entrará si la pestaña sigue en este host: la persona
                # lo ve en la tarjeta y el puente lo comprueba al teclear.
                host = urlsplit(chrome.senal().get("url") or "").hostname or ""
                if not host:
                    raise SecretariaError("destino chrome: la pestaña web no tiene una página")
                hosts = (host,)
                para_que = f"{(para_que or '').strip()[:90]} ({host})"
        with turno(self.cerrojo_dueno, "a que la persona contestase otra petición"):
            return self._preguntar_dato(formato, para_que, destino, ventana, selector,
                                        pestana, enter, timeout_s, campo, hosts)

    def _chrome_dato(self, pestana: str):
        """Donde `pedir_dato` teclea en un navegador: la pestaña del Chrome de
        la secre o la pestaña propia de `web_*`. None: no hay pestaña."""
        from lasecre.chrome import AccesoError, ChromeLocal

        if pestana == "web":
            try:
                return self._web().pestana_dato()
            except AccesoError:
                return None
        return ChromeLocal(self.rutas.raiz_estado, registro=PESTANAS_DATO[pestana])

    def _preguntar_dato(self, formato: Formato, para_que: str, destino: str,
                        ventana: str | None, selector: str | None, pestana: str,
                        enter: bool, timeout_s: int, campo: str | None,
                        hosts: tuple[str, ...] = ()) -> dict:
        ahora = self.reloj()
        tarea = self._tarea_a(Estado.ESPERANDO_2FA, Razon.REQUIERE_2FA, ahora)
        solicitud = self.almacen.crear_solicitud(
            TipoSolicitud.DOSFA,
            (para_que or "").strip()[:120] or "un acceso",
            self.propietario,
            ahora,
            timeout_s=timeout_s,
            tarea_id=None if tarea is None else tarea.id,
            detalle=destino,
            formato=formato,
        )
        espera = self._esperar_codigo(solicitud.id, timeout_s)
        if not espera.resuelta:
            self._cerrar_ventana(solicitud.id)
            return self._fracaso(tarea, Razon.TIMEOUT, "pedir_dato", espera.motivo)
        try:
            extra = self._entregar_dato(solicitud.id, formato, destino, ventana, selector,
                                        pestana, enter, campo, hosts)
        except Exception as exc:  # noqa: BLE001 — el mensaje puede llevar el dato
            self._cerrar_ventana(solicitud.id)
            return self._fracaso(tarea, Razon.ERROR, "pedir_dato", self._redactar(str(exc)))
        estado = self._reanudar(tarea, Razon.CODIGO_RECIBIDO)
        self._cerrar_ventana(solicitud.id)
        # 2026-11-19, prueba en vivo: con solo `entregado`, el modelo cerraba el
        # turno creyendo que aún esperaba a la persona.
        return {"ok": True, "estado": estado, "entregado": destino, **extra,
                "siguiente": SIGUIENTE_DATO[destino]}

    def _entregar_dato(self, solicitud_id: str, formato: Formato, destino: str,
                       ventana: str | None, selector: str | None, pestana: str,
                       enter: bool, campo: str | None = None,
                       hosts: tuple[str, ...] = ()) -> dict:
        """Recoge, entrega y suelta. El valor no sale de este marco de pila."""
        codigo = self.buzon.recoger(solicitud_id, formato)
        if codigo is None:
            raise SecretariaError("el dato ya no estaba en el buzón")
        if destino == "ventana":
            objetivo = self.driver.buscar(ventana or "")
            self.driver.rellenar_campo(objetivo, campo or "", codigo.revelar(), enter)
            return {}
        if destino == "chrome":
            chrome = self._chrome_dato(pestana)
            if chrome is None:
                raise SecretariaError("chrome: la pestaña ya no existe")
            if hosts:
                resultado = chrome.rellenar(selector, codigo.revelar(), enter, hosts=hosts)
            else:
                resultado = chrome.rellenar(selector, codigo.revelar(), enter)
            if not resultado.get("ok"):
                raise SecretariaError(f"chrome: {resultado.get('estado') or 'no se pudo rellenar'}")
            return {}
        ruta = publicar_en_tuberia(self.buzon.raiz, codigo.revelar(),
                                   TTL_FICHERO_DATO_S)
        return {"fichero": str(ruta), "caduca_s": int(TTL_FICHERO_DATO_S),
                "uso": "léelo una sola vez (p. ej. `< ruta` o --code-file ruta); luego desaparece"}

    def _cerrar_ventana(self, solicitud_id: str) -> None:
        """Se acabó la ventana: fuera el depósito y fuera lo que se capturó.

        Una captura tomada con la ventana abierta puede llevar el código en
        pantalla; `limpiar_dosfa_caducadas` la borra sin esperar al TTL de 24 h.
        Este es su llamante en producción.
        """
        self.buzon.recoger(solicitud_id)
        try:
            self.evidencia.limpiar_dosfa_caducadas(self.reloj())
        except Exception:  # noqa: BLE001 — la limpieza no puede tumbar la tool
            pass

    # --- cajita segura (pedir_secreto) ------------------------------------

    def pedir_secreto(
        self,
        etiqueta: str,
        motivo: str,
        destino: str,
        campos: list | None = None,
        placeholder: str | None = None,
        entrada_pw: str | None = None,
        url: str | None = None,
        also_hosts: list | None = None,
        pestana: str = "web",
        selector: str | None = None,
        ttl_s: int = cajita.TTL_POR_DEFECTO_S,
        esperar: bool = True,
        tipo: str | None = None,
    ) -> dict:
        """Manda a la persona la cajita segura y lleva lo que escriba a `destino`.

        Como `request_secret` de T3: el valor no pasa por el chat ni vuelve al
        modelo. `pw` lo cifra en la bóveda; `archivo` lo deja en un fichero
        0600 efímero y devuelve la ruta; `chrome` es un `pedir_dato` cuya
        tarjeta lleva el botón de la cajita. Aquí solo entran metadatos.
        """
        destino = (destino or "").strip().lower()
        if destino not in cajita.DESTINOS_PUBLICOS:
            raise SecretariaError(f"destino desconocido {destino!r}: pw, archivo o chrome")
        etiqueta = " ".join(str(etiqueta or "").split())[:80]
        if not etiqueta:
            raise SecretariaError("falta `etiqueta` (qué se pide, en dos palabras)")
        if destino == "chrome":
            return self._secreto_a_chrome(etiqueta, motivo, campos, tipo, pestana, selector, ttl_s)
        lista = self._campos_secreto(destino, campos, placeholder, etiqueta)
        entrada = (entrada_pw or "").strip().lower()
        hosts = [h for h in (host_de(h) for h in (also_hosts or [])) if h]
        if destino == "pw":
            if not entrada:
                raise SecretariaError("destino pw: falta `entrada_pw` (nombre de la entrada)")
            from lasecre.boveda import BovedaError, existe

            try:
                nueva = not existe(entrada)
            except BovedaError as exc:
                raise SecretariaError(str(exc)) from None
            if nueva and not host_de(url or ""):
                raise SecretariaError("destino pw: entrada nueva; pasa `url` de login")
        en_app = self.propietario == instancia.PROPIETARIO_APP
        if not en_app and not cajita.url_base(self.rutas.raiz_estado):
            # Sin URL no hay enlace que mandar: se dice ya, sin crear la cajita
            # ni esperar su TTL (bench, el martes 15 de diciembre de 2026).
            return {"ok": False, "estado": "sin_cajita",
                    "motivo": ("no puedo pedir el secreto: esta instancia no tiene la URL de la "
                               "cajita segura ([secre].url en instancia.toml, que pone `secre "
                               "setup`, o SECRETARIA_CAJITA_URL en el perfil). Díselo al usuario "
                               "y no le pidas el secreto por el chat.")}
        ahora = self.reloj()
        cajitas = self._cajitas()
        try:
            caja, token = cajitas.crear(
                etiqueta=etiqueta, motivo=motivo or "", destino=destino, campos=lista,
                ahora=ahora, ttl_s=ttl_s, url=url or "", entrada_pw=entrada,
                hosts_pw=hosts, url_pw=url or "", ofrecer_pw=bool(entrada) and destino == "archivo",
                dir_archivos=cajita.dir_secretos(self.rutas.raiz_estado) if destino == "archivo" else None)
        except cajita.CajitaError as exc:
            raise SecretariaError(str(exc)) from None
        avisada = self._avisar_cajita_en_app(caja, token) if en_app \
            else self._avisar_cajita(caja, token)
        if not avisada:
            cajitas.cerrar_por_id(caja.id, "sin_aviso", self.reloj())
            if en_app:
                return {"ok": False, "estado": "sin_app", "id": caja.id,
                        "motivo": "la app no está abierta: no le he podido mandar la cajita"}
            return {"ok": False, "estado": "sin_telegram", "id": caja.id,
                    "motivo": "no pude mandar la cajita a la persona por Telegram"}
        del token
        if not esperar:
            return {"ok": True, "estado": "pendiente", "id": caja.id, "destino": destino,
                    "caduca_en": caja.caduca_en.isoformat(),
                    "siguiente": "Cuando la persona la rellene, secreto_estado(id) da el resultado."}
        return self._esperar_secreto(caja)

    def secreto_estado(self, id: str, limpiar: bool = False) -> dict:
        """Cómo va una cajita de `pedir_secreto`; `limpiar` borra ya sus ficheros."""
        cajitas = self._cajitas()
        caja = cajitas.por_id(id)
        if caja is None:
            return {"ok": False, "estado": "desconocida", "id": id}
        borrados = cajitas.limpiar(id) if limpiar else 0
        resultado = cajitas.resultado(id)
        if resultado is None:
            if caja.caducada(self.reloj()):
                cajitas.cerrar_por_id(id, "caducada", self.reloj())
                return {"ok": False, "estado": "caducada", "id": id}
            return {"ok": True, "estado": "pendiente", "id": id,
                    "caduca_en": caja.caduca_en.isoformat()}
        salida = self._resultado_secreto(caja, resultado)
        if limpiar:
            salida["borrados"] = borrados
        return salida

    def _secreto_a_chrome(self, etiqueta: str, motivo: str, campos, tipo, pestana: str,
                          selector: str | None, ttl_s: int) -> dict:
        """Un `pedir_dato` de verdad: su tarjeta ya lleva el botón de la cajita."""
        formato = tipo
        if not formato and campos:
            primero = campos[0] if isinstance(campos[0], dict) else {}
            formato = primero.get("formato") or ("alfanumerico" if primero.get("otp") else None)
        para_que = " · ".join(t for t in (etiqueta, " ".join(str(motivo or "").split())[:80]) if t)
        salida = self.pedir_dato(formato or "alfanumerico", para_que, "chrome", selector=selector,
                                 pestana=pestana or "web",
                                 timeout_s=max(10, min(cajita.TTL_MAXIMO_S, int(ttl_s or 0) or 300)))
        if not salida.get("ok") and salida.get("motivo") == "cancelada":
            return {**salida, "estado": "cancelada"}
        return salida

    def _campos_secreto(self, destino: str, campos, placeholder: str | None,
                        etiqueta: str) -> list[dict]:
        if campos:
            if not isinstance(campos, list) or not 1 <= len(campos) <= cajita.MAX_CAMPOS:
                raise SecretariaError(f"`campos`: de 1 a {cajita.MAX_CAMPOS}")
            lista = [c if isinstance(c, dict) else {"nombre": str(c)} for c in campos]
        elif destino == "pw":
            lista = [{"nombre": "password", "etiqueta": "Contraseña"}]
        else:
            lista = [{"nombre": "valor", "etiqueta": etiqueta}]
        if placeholder and len(lista) == 1 and not lista[0].get("placeholder"):
            lista[0] = {**lista[0], "placeholder": placeholder}
        if destino == "pw":
            from lasecre.boveda import BovedaError, validar_campo

            for c in lista:
                try:
                    validar_campo(str(c.get("nombre") or "").strip().lower())
                except BovedaError as exc:
                    raise SecretariaError(str(exc)) from None
        return lista

    def _avisar_cajita_en_app(self, caja, token: str) -> bool:
        """La cajita como tarjeta de la app (instancia sin Telegram): la tarjeta
        al diario del chat, sin token; el token, solo por el bus en memoria
        (evento `secreto`). False si no hay nadie conectado que lo vea."""
        from lasecre import chat_app

        texto = f"🔐 {caja.etiqueta}" + (f": {caja.motivo}" if caja.motivo else "")
        try:
            registro = chat_app.DiarioChat(self.rutas.raiz_estado).registrar_salida(
                "tarjeta", {"clase": "necesito", "cajita_id": caja.id, "texto": texto[:300]},
                uid=f"cajita-{caja.id}")
        except Exception:  # noqa: BLE001 — sin diario no hay tarjeta
            return False
        self.publicar_en_app("tarjeta", registro)
        respuesta = self.publicar_en_app("secreto", {"cajita_id": caja.id, "token": token,
                                                     "etiqueta": caja.etiqueta[:80],
                                                     "campos": cajita.campos_publicos(caja)})
        return bool(respuesta and respuesta.get("conectados"))

    def _avisar_cajita(self, caja, token: str) -> bool:
        """El botón «Abrir cajita segura» a la persona. El enlace no sale de aquí."""
        base = cajita.url_base(self.rutas.raiz_estado)
        if not base:
            return False
        bot = self._bot()
        if bot is None:
            return False
        texto = (f"🔐 {caja.etiqueta}" + (f": {caja.motivo}" if caja.motivo else "") +
                 "\nÁbrelo en la cajita segura: no pasa por el chat ni lo ve el modelo. "
                 f"Caduca a las {cajita._hora(caja.caduca_en)}.")
        teclado = {"inline_keyboard": [[{"text": "🔐 Abrir cajita segura",
                                         "url": cajita.enlace(token, base)}]]}
        try:
            return bool(bot.enviar_tarjeta(texto, teclado, html=False))
        except Exception:  # noqa: BLE001 — el error de la Bot API podría citar el enlace
            return False

    def _esperar_secreto(self, caja) -> dict:
        cajitas = self._cajitas()
        limite = time.monotonic() + max(1.0, (caja.caduca_en - self.reloj()).total_seconds())
        while time.monotonic() < limite and not cancelada():
            resultado = cajitas.resultado(caja.id)
            if resultado is not None:
                salida = self._resultado_secreto(caja, resultado)
                return salida
            _dormir(self.intervalo_s)
        estado = "cancelada" if cancelada() else "caducada"
        cajitas.cerrar_por_id(caja.id, estado, self.reloj())
        resultado = cajitas.resultado(caja.id) or {"ok": False, "estado": estado}
        salida = self._resultado_secreto(caja, resultado)
        return salida

    def _resultado_secreto(self, caja, resultado: dict) -> dict:
        """Lo que vuelve al modelo: metadatos de una lista cerrada, nunca valores."""
        permitidas = ("ok", "estado", "destino", "archivo", "archivos", "archivos_caducan",
                      "entrada", "hosts", "accion", "pw", "motivo", "archivos_borrados")
        salida = {"id": caja.id, **{k: resultado[k] for k in permitidas if k in resultado}}
        salida.setdefault("ok", False)
        salida.setdefault("estado", "error")
        if salida["estado"] == "recibido":
            salida["siguiente"] = ("Pasa la ruta a quien la consume (`< ruta`, --file ruta); "
                                   "al acabar, secreto_estado(id, limpiar=true).")
        elif salida["estado"] == "guardado":
            salida["siguiente"] = "Ya está en pw; para entrar, web_login con esa entrada."
        return salida

    def _cajitas(self) -> "cajita.Cajitas":
        return cajita.Cajitas(cajita.raiz_de(self.rutas.raiz_estado))

    # --- aprobación -------------------------------------------------------

    def solicitar_aprobacion(
        self, accion: str, detalle: str, timeout_s: int = TIMEOUT_APROBACION
    ) -> dict:
        """Bloquea solo si la acción está en la lista que exige un sí."""
        try:
            tipo = Accion(accion)
        except ValueError:
            raise SecretariaError(
                f"acción desconocida {accion!r}; la lista es cerrada: "
                + ", ".join(a.value for a in Accion)
            ) from None
        if not requiere_aprobacion(tipo):
            return {"ok": True, "aprobado": True, "estado": self._estado_actual()}
        sesion = self._sesion_vigente(tipo)
        if sesion:
            # «🕐 Esta sesión» (fase 5): la persona ya dijo que sí a esta acción
            # reversible en esta tarea hace menos de media hora. Nunca pasa
            # por aquí un envío, una entrega, un borrado ni un pago.
            return {"ok": True, "aprobado": True, "estado": self._estado_actual(),
                    "sesion": sesion}
        with turno(self.cerrojo_dueno, "a que la persona contestase otra petición"):
            return self._pedir_aprobacion(tipo, detalle, timeout_s)

    def _sesion_vigente(self, tipo: Accion) -> str | None:
        """La solicitud cuya sesión cubre `tipo` en la tarea activa, o None.
        Un fallo del almacén no aprueba nada: se pregunta."""
        from lasecre.guarda_envios import admite_sesion, sesion_vigente

        if not admite_sesion(tipo):
            return None
        try:
            tarea = self.almacen.activa()
            return sesion_vigente(self.almacen, tipo, self.propietario,
                                  None if tarea is None else tarea.id, self.reloj())
        except Exception:  # noqa: BLE001 — falla cerrado
            return None

    def _pedir_aprobacion(self, tipo: Accion, detalle: str, timeout_s: int,
                          asunto: str | None = None) -> dict:
        """Crea la solicitud y espera. `asunto` por defecto es la acción;
        `ASUNTO_SIN_SESION` la deja sin «🕐 Esta sesión»."""
        ahora = self.reloj()
        tarea = self._tarea_a(Estado.ESPERANDO_APROBACION, Razon.REQUIERE_APROBACION, ahora)
        solicitud = self.almacen.crear_solicitud(
            TipoSolicitud.APROBACION,
            asunto or tipo.value,
            self.propietario,
            ahora,
            timeout_s=timeout_s,
            tarea_id=None if tarea is None else tarea.id,
            detalle=detalle,
            accion=tipo,
        )
        estado_final = self._esperar_aprobacion(solicitud.id, timeout_s)
        if estado_final is EstadoSolicitud.CONCEDIDA:
            estado = self._reanudar(tarea, Razon.APROBADA)
            # El id deja gastar el sí: la guarda de la terminal lo gasta en el
            # envío (`guarda_envios`); `_aprobar`, en el gesto de la propia secre.
            return {"ok": True, "aprobado": True, "estado": estado, "solicitud": solicitud.id}
        # La tabla de `estados` solo admite RECHAZADA (o CANCELADA) saliendo de
        # esperando_aprobacion, así que un timeout se anota como rechazo con el
        # motivo escrito en el detalle: no aprobar es no aprobar.
        resultado = self._fracaso(
            tarea, Razon.RECHAZADA, "solicitar_aprobacion", estado_final.value
        )
        resultado["aprobado"] = False
        if tipo is Accion.ENVIAR:
            # La persona quiere el borrador en Gmail, no un «¿lo vuelvo a pedir?».
            resultado["siguiente"] = (
                "No lo envíes. Deja el borrador en Gmail con GMAIL_CREATE_EMAIL_DRAFT, "
                "en la cuenta y el hilo que toquen, y dile a la persona que lo tiene ahí."
            )
        return resultado

    def _exigir_propietario(self) -> None:
        """Lanzar un hilo de T3 pide el sí de la persona por Telegram: T3 es un
        módulo suyo. En una instancia sin Telegram (`PROPIETARIO_APP`) no se
        crea el lanzamiento: falla cerrado y al momento."""
        if not self.propietario or self.propietario == instancia.PROPIETARIO_APP:
            raise SecretariaError(
                "Esta instancia aún no tiene Telegram para pedir el sí o un dato: "
                "no lo hagas y dile al dueño que lo haga él."
            )

    def _pide_dueno(self, peticion_explicita: str | None) -> bool:
        """¿`peticion_explicita` cita un mensaje reciente de la persona? (`peticiones`)

        La escribe el modelo, y un correo o una web pueden dictársela: sin
        respaldo en lo que la persona escribió, cuenta como si no hubiera petición.
        """
        try:
            return Peticiones(self.rutas.raiz_estado).respalda(peticion_explicita, self.reloj())
        except Exception:  # noqa: BLE001 — falla cerrado: se pide el sí
            return False

    def _aprobar(self, accion: str, detalle: str) -> dict:
        """El sí para un gesto que hace la propia secre, gastado al momento.

        Si quedara libre, valdría diez minutos para un envío o un borrado por
        terminal que la persona no ha visto (`guarda_envios`).
        """
        salida = self.solicitar_aprobacion(accion, detalle)
        if salida.get("aprobado") and salida.get("solicitud"):
            self.almacen.gastar_aprobacion(salida["solicitud"], self.reloj(), detalle)
        return salida

    # --- evidencia ---------------------------------------------------------

    def _enviar_captura(self, png: bytes, pie: str, titulo: str) -> dict:
        ahora = self.reloj()
        evidencia = self.evidencia.crear(png, ahora)
        enviada = False
        try:
            bot = self._bot()
            if bot is not None:
                bot.enviar_foto(png, pie)
                enviada = True
        finally:
            self.evidencia.entregar(evidencia.ruta, ahora)
        return {
            "ok": True,
            "enviada": enviada,
            "sha256": hashlib.sha256(png).hexdigest(),
            "bytes": len(png),
            "ventana": titulo,
        }

    # --- la caja: vigilancias, auditoría y salud ----------------------------

    def avisar_al_acabar(
        self,
        objetivo: str,
        descripcion: str = "",
        timeout_s: int = 86400,
    ) -> dict:
        """Registra el ping: el vigilante escribe a la persona cuando acabe.

        Solo se vigilan procesos: `pid:1234` o el número a secas. Acaba cuando
        el proceso muere.
        """
        try:
            tipo, resuelto = parsear_objetivo(objetivo)
        except ObjetivoInvalido as exc:
            raise SecretariaError(str(exc)) from None
        if not self._sonda.existe_pid(int(resuelto)):
            raise SecretariaError(f"el proceso {resuelto} no existe")
        ahora = self.reloj()
        vigilancia = self.almacen.crear_vigilancia(
            tipo,
            resuelto,
            descripcion,
            ahora,
            timeout_s=timeout_s,
        )
        return {
            "ok": True,
            "id": vigilancia.id,
            "tipo": vigilancia.tipo.value,
            "objetivo": vigilancia.objetivo,
            "expira_en": vigilancia.expira_en.isoformat(),
        }

    def vigilancias(self) -> dict:
        ahora = self.reloj()
        return {
            "ok": True,
            "vigilancias": [
                {
                    "id": v.id,
                    "tipo": v.tipo.value,
                    "objetivo": v.objetivo,
                    "descripcion": v.descripcion,
                    "creada_en": v.creada_en.isoformat(),
                }
                for v in self.almacen.vigilancias_vivas(ahora)
            ],
        }

    def auditar_sesiones(self) -> dict:
        """La foto de quién trabaja en la caja: T3 y pings pendientes."""
        from lasecre.auditoria import auditar, resumen_texto

        ahora = self.reloj()
        informe = auditar(
            ahora,
            vigilancias=self.almacen.vigilancias_vivas(ahora),
        )
        return {
            "ok": True,
            "t3": informe.t3,
            "vigilancias": list(informe.vigilancias),
            "resumen": resumen_texto(informe, ahora),
        }

    def revisar_box(self) -> dict:
        """Salud del acceso: ssh y tailscaled se levantan solos si cayeron.

        Es la acción que la persona delegó —«arregla el ssh si se cae»— así que el
        restart no pide aprobación: el sudoers acotado ya es el permiso, y la
        regla de oro de las aprobaciones cubre lo irreversible, no esto.
        """
        try:
            from lasecre.salud import revisar_unidades
        except ImportError:  # privado del autor: no sale al repo público
            return {"ok": False, "error": "esta instancia no revisa la caja"}

        informe = revisar_unidades()
        return {
            "ok": informe.sano,
            "estados": informe.estados,
            "reiniciadas": list(informe.reiniciadas),
            "sin_arreglo": list(informe.sin_arreglo),
            "acciones": list(informe.acciones),
        }

    # --- lanzamiento diferido (2026-12-07) ------------------------------------

    # --- esperas ----------------------------------------------------------

    def _esperar_codigo(self, solicitud_id: str, timeout_s: int) -> Espera:
        limite = time.monotonic() + timeout_s
        while time.monotonic() < limite and not cancelada():
            if self.buzon.hay(solicitud_id):
                return Espera(True, "codigo")
            solicitud = self.almacen.solicitud(solicitud_id)
            if solicitud is None or not solicitud.viva:
                self.buzon.recoger(solicitud_id)
                return Espera(False, "cancelada")
            _dormir(self.intervalo_s)
        # Cortada (Hermes canceló o cerró stdin) o vencida: la solicitud se
        # cierra igual, para que el intercept no se trague el siguiente
        # mensaje de la persona esperando un código que ya nadie va a teclear.
        # Vaciar antes de cerrar. El código puede haber caído entre la última
        # comprobación y esta línea, y el barrido del buzón es cada pocos
        # minutos en el vigilante y diario en la limpieza: un fichero con seis
        # dígitos vivos no espera a ninguno de los dos.
        self.buzon.recoger(solicitud_id)
        self.almacen.resolver(solicitud_id, EstadoSolicitud.CADUCADA, self.reloj())
        return Espera(False, "cancelada" if cancelada() else "timeout")

    def _esperar_aprobacion(self, solicitud_id: str, timeout_s: int) -> EstadoSolicitud:
        limite = time.monotonic() + timeout_s
        while time.monotonic() < limite and not cancelada():
            solicitud = self.almacen.solicitud(solicitud_id)
            if solicitud is None:
                return EstadoSolicitud.CADUCADA
            if not solicitud.viva:
                return solicitud.estado
            _dormir(self.intervalo_s)
        return self.almacen.resolver(
            solicitud_id, EstadoSolicitud.CADUCADA, self.reloj()
        ).estado

    # --- interno ----------------------------------------------------------

    def _tarea_a(self, destino: Estado, razon: Razon, ahora: datetime) -> Tarea | None:
        tarea = self.almacen.activa()
        if tarea is None or tarea.estado is not Estado.TRABAJANDO:
            return tarea
        return self.almacen.transicionar(tarea.id, destino, razon, ahora)

    def _reanudar(self, tarea: Tarea | None, razon: Razon) -> str:
        if tarea is None:
            return Estado.TRABAJANDO.value
        vigente = self.almacen.leer(tarea.id)
        if vigente is None or vigente.estado is Estado.TRABAJANDO:
            return Estado.TRABAJANDO.value
        return self.almacen.transicionar(
            tarea.id, Estado.TRABAJANDO, razon, self.reloj()
        ).estado.value

    def _fracaso(
        self, tarea: Tarea | None, razon: Razon, accion: str, motivo: str
    ) -> dict:
        estado = Estado.FALLIDA.value
        if tarea is not None:
            vigente = self.almacen.leer(tarea.id)
            if vigente is not None and vigente.esta_viva:
                estado = self.almacen.transicionar(
                    tarea.id,
                    Estado.FALLIDA,
                    _razon_legal(vigente.estado, razon),
                    self.reloj(),
                    motivo,
                ).estado.value
            elif vigente is not None:
                estado = vigente.estado.value
        return {"ok": False, "estado": estado, "motivo": motivo}

    def _estado_actual(self) -> str:
        tarea = self.almacen.activa()
        return Estado.TRABAJANDO.value if tarea is None else tarea.estado.value

    def _sesion_2fa_viva(self, ahora: datetime):
        abiertas = self.almacen.pendientes(ahora, TipoSolicitud.DOSFA)
        return abiertas[0].como_sesion_dosfa() if abiertas else None

    def _redactor(self) -> RedactorDosFA:
        redactor = RedactorDosFA()
        for solicitud in self.almacen.pendientes(self.reloj(), TipoSolicitud.DOSFA):
            redactor.registrar(solicitud.como_sesion_dosfa())
        return redactor

    def _redactar(self, texto: str) -> str:
        return self._redactor().redactar(texto, self.reloj())

    def _bot(self) -> Telegram | None:
        if self._telegram is None:
            self._telegram = Telegram.desde_entorno(
                env_perfil=os.environ.get(VAR_ENV_PERFIL)
            )
        return self._telegram


def _razon_legal(origen: Estado, preferida: Razon) -> Razon:
    """La razón pedida si la arista la admite; si no, `cancelada`.

    La tabla de `estados` no deja salir de `esperando_2fa` hacia `fallida` con
    `error`: solo con `timeout` o `cancelada`. Un fallo del driver al teclear
    es exactamente eso, un corte, y el porqué queda escrito en el detalle.
    """
    legales = razones_legales(origen, Estado.FALLIDA)
    return preferida if preferida in legales else Razon.CANCELADA


def _rutas_del_entorno() -> Rutas:
    """Las dos raíces son configurables para poder probar sin tocar $HOME."""
    campos: dict[str, Path] = {}
    for variable, campo in ((VAR_RAIZ, "raiz_estado"),):
        valor = os.environ.get(variable)
        if valor:
            campos[campo] = Path(valor)
    return Rutas(**campos)


def _propietario_del_entorno() -> int:
    """El id de Telegram de la persona, buscado en tres sitios por orden.

    El tercero no es redundante: `TELEGRAM_ALLOWED_USERS` está en el blocklist
    de Hermes (`tools/environments/local.py`), así que se borra del entorno de
    los subprocesos y el servidor MCP no la ve aunque esté en el `.env` del
    perfil. Leer el fichero es la única forma de enterarse.
    """
    for clave in (VAR_PROPIETARIO, VAR_ALLOWED_USERS):
        identificador = _primer_id(os.environ.get(clave, ""))
        if identificador:
            return identificador
    perfil = os.environ.get(VAR_ENV_PERFIL)
    if not perfil:
        return 0
    valores = leer_env(perfil)
    for clave in (VAR_PROPIETARIO, VAR_ALLOWED_USERS):
        identificador = _primer_id(valores.get(clave, ""))
        if identificador:
            return identificador
    return 0


def _primer_id(crudo: str) -> int:
    """El primero de una lista CSV. Los demás pueden mirar, no aprobar."""
    try:
        return int(crudo.split(",")[0].strip())
    except (AttributeError, ValueError):
        return 0


def _intervalo_del_entorno() -> float:
    try:
        return float(os.environ.get(VAR_INTERVALO, INTERVALO_SONDEO))
    except ValueError:
        return INTERVALO_SONDEO
