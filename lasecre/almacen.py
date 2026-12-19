"""Lo único que comparten el plugin del gateway y el servidor MCP: una SQLite.

Son dos procesos distintos —el plugin vive dentro de `hermes-gateway`, el
servidor MCP dentro de `codex app-server`— así que el estado no puede vivir en
memoria. Aquí están las tareas con su historial, las solicitudes pendientes de
2FA o de aprobación, y la última sesión de Telegram del propietario, que es lo
que el vigilante necesita para saber a quién preguntar.

Lo que **no** está aquí es el código de seis dígitos: ese pasa por
`lasecre.buzon`, que sabe borrar de verdad. Ninguna columna de este esquema
puede contenerlo, y hay un test que lo comprueba sobre el `PRAGMA table_info`.
"""

from __future__ import annotations

import contextlib
import functools
import hashlib
import json
import os
import secrets
import sqlite3
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import Enum
from pathlib import Path

from lasecre.datos import Formato
from lasecre.dosfa import TTL_POR_DEFECTO as TTL_DOSFA
from lasecre.dosfa import SesionDosFA
from lasecre.estados import Estado, Razon, Tarea, Transicion
from lasecre.permisos import Accion, Aprobacion, es_irreversible
from lasecre.vigilancias import (
    EstadoVigilancia,
    TipoVigilancia,
    Vigilancia,
    UMBRAL_INACTIVIDAD_POR_DEFECTO,
)

TIMEOUT_POR_DEFECTO = int(TTL_DOSFA.total_seconds())
_MODO_FICHERO = 0o600
_ESPERA_BLOQUEO_MS = 5000


class TipoSolicitud(str, Enum):
    DOSFA = "dosfa"
    APROBACION = "aprobacion"


class EstadoSolicitud(str, Enum):
    PENDIENTE = "pendiente"
    AVISADA = "avisada"
    CONCEDIDA = "concedida"
    RECHAZADA = "rechazada"
    CADUCADA = "caducada"


_VIVAS: frozenset[EstadoSolicitud] = frozenset(
    {EstadoSolicitud.PENDIENTE, EstadoSolicitud.AVISADA}
)


def _sincronizado(metodo):
    """Toma el `RLock` del almacén durante toda la llamada.

    Método entero y no sentencia suelta: `caducar` y `marcar_avisada` leen y
    luego escriben, y entre las dos cosas no puede colarse otro hilo.
    """

    @functools.wraps(metodo)
    def envoltura(self, *args, **kwargs):
        with self._lock:
            return metodo(self, *args, **kwargs)

    return envoltura


class TareaDesconocida(Exception):
    pass


class SolicitudDesconocida(Exception):
    pass


class SinAccion(Exception):
    """Una espera de aprobación sin acción no se puede llevar al dominio."""


class SesionNoAdmitida(Exception):
    """«Esta sesión» para algo irreversible: envíos, entregas, borrados y pagos
    van de uno en uno (`permisos.IRREVERSIBLES`)."""


# El asunto de una aprobación que nunca abre «Esta sesión» aunque su acción la
# admita: la de un hilo de T3 que la secre lanza por su cuenta y escribe
# (Nivel 2). Ese sí es para ese hilo, no media hora de `comando`. Va en la
# huella, y el modelo no lo elige: `solicitar_aprobacion` usa la acción.
ASUNTO_SIN_SESION = "hilo proactivo que escribe"


def huella_accion(solicitud_id: str, tipo: "TipoSolicitud", asunto: str, propietario: int,
                  creada_en: datetime, detalle: str, accion: Accion | None) -> str:
    """El sha256 de lo que se aprueba: id, tipo, acción, asunto, detalle,
    propietario e instante. La ficha de un botón de aprobar lleva esta huella
    (fase 5): si la fila cambia después de enseñarla, el botón no aprueba."""
    crudo = json.dumps([solicitud_id, tipo.value, None if accion is None else accion.value,
                        asunto, detalle, int(propietario), creada_en.isoformat()],
                       ensure_ascii=False)
    return hashlib.sha256(crudo.encode()).hexdigest()


@dataclass(frozen=True, slots=True)
class Solicitud:
    """Una espera abierta: o el código 2FA, o el sí de la persona."""

    id: str
    tipo: TipoSolicitud
    asunto: str
    propietario: int
    estado: EstadoSolicitud
    creada_en: datetime
    expira_en: datetime
    tarea_id: str | None = None
    detalle: str = ""
    accion: Accion | None = None
    clarify_id: str | None = None
    resuelta_en: datetime | None = None
    # Qué se espera en una ventana DOSFA (`lasecre.datos`); las de antes, código.
    formato: Formato = Formato.CODIGO
    # La huella guardada al crearla (`huella_accion`); vacía en las de antes.
    huella: str = ""

    @property
    def huella_calculada(self) -> str:
        """La huella de la fila tal y como está ahora."""
        return huella_accion(self.id, self.tipo, self.asunto, self.propietario, self.creada_en,
                             self.detalle, self.accion)

    @property
    def viva(self) -> bool:
        return self.estado in _VIVAS

    def pendiente(self, ahora: datetime) -> bool:
        return self.viva and ahora <= self.expira_en

    def como_aprobacion(self) -> Aprobacion:
        """Lleva la fila al dominio de permisos, que es quien decide.

        `Aprobacion.solicitar` vuelve a comprobar que la acción esté en la
        lista cerrada que exige un sí; si alguien mete `leer` en una espera de
        aprobación, salta aquí y no en producción.
        """
        if self.accion is None:
            raise SinAccion(f"la solicitud {self.id} no lleva acción")
        return Aprobacion.solicitar(
            self.accion,
            self.propietario,
            self.creada_en,
            ttl=self.expira_en - self.creada_en,
        )

    def como_sesion_dosfa(self) -> SesionDosFA:
        """Rehidrata la ventana del dominio que valida remitente y formato."""
        return SesionDosFA(
            propietario=self.propietario,
            abierta_en=self.creada_en,
            ttl=self.expira_en - self.creada_en,
            formato=self.formato,
        )


@dataclass(frozen=True, slots=True)
class SesionPropietario:
    """Dónde escribirle. La clave de sesión es lo que pide `clarify_gateway`."""

    session_key: str
    chat_id: str
    propietario: int
    vista_en: datetime


class EstadoLanzamiento(str, Enum):
    PENDIENTE = "pendiente"
    LANZANDO = "lanzando"
    LANZADO = "lanzado"
    FALLIDO = "fallido"
    CANCELADO = "cancelado"
    CADUCADO = "caducado"
    INVALIDO = "invalido"


@dataclass(frozen=True, slots=True)
class LanzamientoDiferido:
    """Un `lanzar_hilo` que espera el «Sí, lanzar» de la persona."""

    id: str
    propietario: int
    argumentos: dict
    huella: str
    estado: EstadoLanzamiento
    creada_en: datetime
    expira_en: datetime
    resuelta_en: datetime | None = None
    resultado: str = ""


_ESQUEMA = """
CREATE TABLE IF NOT EXISTS tareas (
    id            TEXT PRIMARY KEY,
    descripcion   TEXT NOT NULL,
    estado        TEXT NOT NULL,
    creada_en     TEXT NOT NULL,
    actualizada_en TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS transiciones (
    tarea_id TEXT NOT NULL REFERENCES tareas(id) ON DELETE CASCADE,
    idx      INTEGER NOT NULL,
    origen   TEXT NOT NULL,
    destino  TEXT NOT NULL,
    razon    TEXT NOT NULL,
    en       TEXT NOT NULL,
    detalle  TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (tarea_id, idx)
);
CREATE TABLE IF NOT EXISTS solicitudes (
    id          TEXT PRIMARY KEY,
    tipo        TEXT NOT NULL,
    asunto      TEXT NOT NULL,
    propietario INTEGER NOT NULL,
    estado      TEXT NOT NULL,
    creada_en   TEXT NOT NULL,
    expira_en   TEXT NOT NULL,
    tarea_id    TEXT,
    detalle     TEXT NOT NULL DEFAULT '',
    accion      TEXT,
    clarify_id  TEXT,
    resuelta_en TEXT,
    formato     TEXT,
    huella      TEXT
);
CREATE INDEX IF NOT EXISTS solicitudes_por_estado ON solicitudes(estado, tipo);
-- Un sí de la persona da para un envío. La tabla aparte deja `solicitudes` como
-- estaba: quien la lee no cambia, y gastar es un INSERT que solo gana uno.
CREATE TABLE IF NOT EXISTS aprobaciones_gastadas (
    solicitud_id TEXT PRIMARY KEY,
    gastada_en   TEXT NOT NULL,
    uso          TEXT NOT NULL DEFAULT ''
);
-- «🕐 Esta sesión» (fase 5): un sí a un comando reversible que vale para los
-- siguientes de la misma acción en la misma tarea durante media hora. Nunca
-- para lo irreversible: `conceder_sesion` lo rechaza y `permiso_sesion` lo
-- ignora aunque alguien meta la fila a mano.
CREATE TABLE IF NOT EXISTS permisos_sesion (
    solicitud_id TEXT PRIMARY KEY,
    accion       TEXT NOT NULL,
    propietario  INTEGER NOT NULL,
    tarea_id     TEXT,
    desde        TEXT NOT NULL,
    hasta        TEXT NOT NULL,
    revocado_en  TEXT
);
CREATE TABLE IF NOT EXISTS sesion (
    fila        INTEGER PRIMARY KEY CHECK (fila = 1),
    session_key TEXT NOT NULL,
    chat_id     TEXT NOT NULL,
    propietario INTEGER NOT NULL,
    vista_en    TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS vigilancias (
    id          TEXT PRIMARY KEY,
    tipo        TEXT NOT NULL,
    objetivo    TEXT NOT NULL,
    descripcion TEXT NOT NULL DEFAULT '',
    estado      TEXT NOT NULL,
    creada_en   TEXT NOT NULL,
    expira_en   TEXT NOT NULL,
    umbral_inactividad_s INTEGER NOT NULL,
    avisada     INTEGER NOT NULL DEFAULT 0,
    resuelta_en TEXT,
    resultado   TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS vigilancias_por_estado ON vigilancias(estado);
-- Lanzamientos de hilos de T3 que esperan el botón de la persona (2026-12-07): los
-- argumentos exactos y su sha256. Solo se lanzan una vez: `tomar_lanzamiento`
-- pasa de `pendiente` a `lanzando` con un UPDATE que solo gana uno.
CREATE TABLE IF NOT EXISTS lanzamientos_diferidos (
    id          TEXT PRIMARY KEY,
    propietario INTEGER NOT NULL,
    argumentos  TEXT NOT NULL,
    huella      TEXT NOT NULL,
    estado      TEXT NOT NULL,
    creada_en   TEXT NOT NULL,
    expira_en   TEXT NOT NULL,
    resuelta_en TEXT,
    resultado   TEXT NOT NULL DEFAULT ''
);
"""


class Almacen:
    """Repositorio SQLite. Un objeto por proceso; WAL para que convivan.

    Es seguro entre hilos, y no por elegancia: dentro del gateway el vigilante
    y el hook de entrada corren en hilos distintos sobre el mismo objeto. La
    conexión se abre con `check_same_thread=False` y todo acceso pasa por un
    `RLock`, que es lo que sqlite3 exige para eso.
    """

    def __init__(self, ruta: Path | str) -> None:
        self.ruta = Path(ruta)
        self.ruta.parent.mkdir(parents=True, exist_ok=True)
        nuevo = not self.ruta.exists()
        self._lock = threading.RLock()
        self.conexion = sqlite3.connect(
            self.ruta,
            timeout=_ESPERA_BLOQUEO_MS / 1000,
            isolation_level=None,
            check_same_thread=False,
        )
        if nuevo:
            os.chmod(self.ruta, _MODO_FICHERO)
        self.conexion.row_factory = sqlite3.Row
        self.conexion.execute("PRAGMA journal_mode=WAL")
        self.conexion.execute(f"PRAGMA busy_timeout={_ESPERA_BLOQUEO_MS}")
        self.conexion.execute("PRAGMA foreign_keys=ON")
        self.conexion.executescript(_ESQUEMA)
        self._migrar()

    def __enter__(self) -> "Almacen":
        return self

    def __exit__(self, *_excepcion: object) -> None:
        self.cerrar()

    def cerrar(self) -> None:
        with self._lock:
            self.conexion.close()

    @contextlib.contextmanager
    def _transaccion(self):
        """Un `BEGIN IMMEDIATE … COMMIT` de verdad. La conexión va en
        autocommit (`isolation_level=None`) y ahí `with self.conexion:` no
        abre nada: cada sentencia se confirmaría, y sincronizaría el WAL, por
        separado."""
        self.conexion.execute("BEGIN IMMEDIATE")
        try:
            yield
        except BaseException:
            if self.conexion.in_transaction:
                self.conexion.execute("ROLLBACK")
            raise
        self.conexion.execute("COMMIT")

    # --- tareas -----------------------------------------------------------

    @_sincronizado
    def guardar(self, tarea: Tarea) -> Tarea:
        """Escribe la tarea y reescribe su historial completo, en una sola
        transacción: nadie ve la tarea sin su historial. Idempotente."""
        with self._transaccion():
            self.conexion.execute(
                "INSERT INTO tareas (id, descripcion, estado, creada_en, actualizada_en)"
                " VALUES (?,?,?,?,?)"
                " ON CONFLICT(id) DO UPDATE SET"
                " descripcion=excluded.descripcion, estado=excluded.estado,"
                " actualizada_en=excluded.actualizada_en",
                (
                    tarea.id,
                    tarea.descripcion,
                    tarea.estado.value,
                    tarea.creada_en.isoformat(),
                    tarea.actualizada_en.isoformat(),
                ),
            )
            self.conexion.execute("DELETE FROM transiciones WHERE tarea_id = ?", (tarea.id,))
            self.conexion.executemany(
                "INSERT INTO transiciones (tarea_id, idx, origen, destino, razon, en, detalle)"
                " VALUES (?,?,?,?,?,?,?)",
                [
                    (
                        tarea.id,
                        idx,
                        paso.origen.value,
                        paso.destino.value,
                        paso.razon.value,
                        paso.en.isoformat(),
                        paso.detalle,
                    )
                    for idx, paso in enumerate(tarea.historial)
                ],
            )
        return tarea

    @_sincronizado
    def crear_tarea(self, descripcion: str, ahora: datetime) -> Tarea:
        return self.guardar(Tarea.nueva(nuevo_id(), descripcion, ahora))

    @_sincronizado
    def leer(self, tarea_id: str) -> Tarea | None:
        fila = self.conexion.execute(
            "SELECT * FROM tareas WHERE id = ?", (tarea_id,)
        ).fetchone()
        return None if fila is None else self._hidratar(fila)

    @_sincronizado
    def exigir(self, tarea_id: str) -> Tarea:
        tarea = self.leer(tarea_id)
        if tarea is None:
            raise TareaDesconocida(f"no hay ninguna tarea {tarea_id!r}")
        return tarea

    @_sincronizado
    def todas(self) -> tuple[Tarea, ...]:
        filas = self.conexion.execute(
            "SELECT * FROM tareas ORDER BY creada_en DESC, id DESC"
        ).fetchall()
        return tuple(self._hidratar(f) for f in filas)

    @_sincronizado
    def activas(self) -> tuple[Tarea, ...]:
        return tuple(t for t in self.todas() if t.esta_viva)

    @_sincronizado
    def activa(self) -> Tarea | None:
        """La tarea viva más reciente: a la que se refieren las tools sin id."""
        vivas = self.activas()
        return vivas[0] if vivas else None

    @_sincronizado
    def transicionar(
        self,
        tarea_id: str,
        destino: Estado,
        razon: Razon,
        ahora: datetime,
        detalle: str = "",
    ) -> Tarea:
        return self.guardar(
            self.exigir(tarea_id).transicionar(destino, razon, ahora, detalle)
        )

    @_sincronizado
    def cancelar_todas(self, ahora: datetime, detalle: str = "") -> tuple[str, ...]:
        """El `/parar`: corta toda tarea viva y devuelve los ids cortados."""
        cortadas = [t.id for t in self.activas()]
        for tarea_id in cortadas:
            self.guardar(self.exigir(tarea_id).cancelar(ahora, detalle))
        return tuple(cortadas)

    # --- solicitudes ------------------------------------------------------

    @_sincronizado
    def crear_solicitud(
        self,
        tipo: TipoSolicitud,
        asunto: str,
        propietario: int,
        ahora: datetime,
        timeout_s: int = TIMEOUT_POR_DEFECTO,
        tarea_id: str | None = None,
        detalle: str = "",
        accion: Accion | None = None,
        formato: Formato = Formato.CODIGO,
    ) -> Solicitud:
        nuevo = nuevo_id()
        solicitud = Solicitud(
            id=nuevo,
            tipo=tipo,
            asunto=asunto,
            propietario=propietario,
            estado=EstadoSolicitud.PENDIENTE,
            creada_en=ahora,
            expira_en=ahora + timedelta(seconds=timeout_s),
            tarea_id=tarea_id,
            detalle=detalle,
            accion=accion,
            formato=formato,
            huella=huella_accion(nuevo, tipo, asunto, propietario, ahora, detalle, accion),
        )
        with self.conexion:
            self.conexion.execute(
                "INSERT INTO solicitudes (id, tipo, asunto, propietario, estado,"
                " creada_en, expira_en, tarea_id, detalle, accion, formato, huella)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    solicitud.id,
                    solicitud.tipo.value,
                    solicitud.asunto,
                    solicitud.propietario,
                    solicitud.estado.value,
                    solicitud.creada_en.isoformat(),
                    solicitud.expira_en.isoformat(),
                    solicitud.tarea_id,
                    solicitud.detalle,
                    None if accion is None else accion.value,
                    formato.value,
                    solicitud.huella,
                ),
            )
        return solicitud

    @_sincronizado
    def solicitud(self, solicitud_id: str) -> Solicitud | None:
        fila = self.conexion.execute(
            "SELECT * FROM solicitudes WHERE id = ?", (solicitud_id,)
        ).fetchone()
        return None if fila is None else _solicitud_de(fila)

    @_sincronizado
    def exigir_solicitud(self, solicitud_id: str) -> Solicitud:
        solicitud = self.solicitud(solicitud_id)
        if solicitud is None:
            raise SolicitudDesconocida(f"no hay ninguna solicitud {solicitud_id!r}")
        return solicitud

    @_sincronizado
    def pendientes(
        self, ahora: datetime, tipo: TipoSolicitud | None = None
    ) -> tuple[Solicitud, ...]:
        filas = self.conexion.execute(
            "SELECT * FROM solicitudes WHERE estado IN (?,?) ORDER BY creada_en ASC, id ASC",
            (EstadoSolicitud.PENDIENTE.value, EstadoSolicitud.AVISADA.value),
        ).fetchall()
        return tuple(
            s
            for s in (_solicitud_de(f) for f in filas)
            if s.pendiente(ahora) and (tipo is None or s.tipo is tipo)
        )

    @_sincronizado
    def sin_avisar(self, ahora: datetime) -> tuple[Solicitud, ...]:
        """Lo que el vigilante todavía no ha preguntado por Telegram."""
        return tuple(
            s for s in self.pendientes(ahora) if s.estado is EstadoSolicitud.PENDIENTE
        )

    @_sincronizado
    def marcar_avisada(self, solicitud_id: str, clarify_id: str) -> Solicitud:
        self.exigir_solicitud(solicitud_id)
        with self.conexion:
            self.conexion.execute(
                "UPDATE solicitudes SET estado = ?, clarify_id = ? WHERE id = ?",
                (EstadoSolicitud.AVISADA.value, clarify_id, solicitud_id),
            )
        return self.exigir_solicitud(solicitud_id)

    @_sincronizado
    def resolver(
        self, solicitud_id: str, estado: EstadoSolicitud, ahora: datetime
    ) -> Solicitud:
        self.exigir_solicitud(solicitud_id)
        with self.conexion:
            self.conexion.execute(
                "UPDATE solicitudes SET estado = ?, resuelta_en = ? WHERE id = ?",
                (estado.value, ahora.isoformat(), solicitud_id),
            )
        return self.exigir_solicitud(solicitud_id)

    @_sincronizado
    def resolver_si_viva(
        self, solicitud_id: str, estado: EstadoSolicitud, ahora: datetime
    ) -> bool:
        """Como `resolver`, solo si sigue pendiente o avisada. True si la
        resolvió esta llamada: un botón y un «vale» a la vez no ganan los dos."""
        with self.conexion:
            cursor = self.conexion.execute(
                "UPDATE solicitudes SET estado = ?, resuelta_en = ? WHERE id = ?"
                " AND estado IN (?,?)",
                (estado.value, ahora.isoformat(), solicitud_id,
                 EstadoSolicitud.PENDIENTE.value, EstadoSolicitud.AVISADA.value),
            )
        return cursor.rowcount == 1

    @_sincronizado
    def caducar(self, ahora: datetime) -> tuple[str, ...]:
        """Marca lo que venció por tiempo. Devuelve los ids."""
        filas = self.conexion.execute(
            "SELECT * FROM solicitudes WHERE estado IN (?,?)",
            (EstadoSolicitud.PENDIENTE.value, EstadoSolicitud.AVISADA.value),
        ).fetchall()
        vencidas = [
            s.id for s in (_solicitud_de(f) for f in filas) if not s.pendiente(ahora)
        ]
        for solicitud_id in vencidas:
            self.resolver(solicitud_id, EstadoSolicitud.CADUCADA, ahora)
        return tuple(sorted(vencidas))

    @_sincronizado
    def expirar_pendientes(self, ahora: datetime) -> tuple[str, ...]:
        """El `/parar`: cierra toda espera abierta, haya vencido o no."""
        abiertas = [s.id for s in self.pendientes(ahora)]
        for solicitud_id in abiertas:
            self.resolver(solicitud_id, EstadoSolicitud.CADUCADA, ahora)
        return tuple(sorted(abiertas + list(self.caducar(ahora))))

    @_sincronizado
    def aprobaciones_sin_gastar(
        self, accion: Accion, propietario: int, desde: datetime, hasta: datetime
    ) -> tuple[Solicitud, ...]:
        """Las concedidas de `accion` resueltas en [desde, hasta], aún sin gastar.

        Solo lee. Una fila que no se entiende (fecha rota, acción retirada) se
        salta en vez de tumbar la consulta: quien pregunta es una guarda que,
        si no encuentra nada, bloquea.
        """
        filas = self.conexion.execute(
            "SELECT * FROM solicitudes WHERE tipo = ? AND estado = ? AND accion = ?"
            " AND propietario = ? AND id NOT IN (SELECT solicitud_id FROM aprobaciones_gastadas)",
            (TipoSolicitud.APROBACION.value, EstadoSolicitud.CONCEDIDA.value,
             accion.value, propietario),
        ).fetchall()
        vigentes = []
        for fila in filas:
            try:
                solicitud = _solicitud_de(fila)
                if solicitud.resuelta_en is not None and desde <= solicitud.resuelta_en <= hasta:
                    vigentes.append(solicitud)
            except (TypeError, ValueError):
                continue
        return tuple(sorted(vigentes, key=lambda s: (s.resuelta_en, s.id)))

    @_sincronizado
    def gastar_aprobacion(self, solicitud_id: str, ahora: datetime, uso: str = "") -> bool:
        """Marca el sí como usado. True solo para el primero que lo gasta."""
        with self.conexion:
            cursor = self.conexion.execute(
                "INSERT OR IGNORE INTO aprobaciones_gastadas (solicitud_id, gastada_en, uso)"
                " VALUES (?,?,?)",
                (solicitud_id, ahora.isoformat(), uso[:300]),
            )
        return cursor.rowcount == 1

    # --- «🕐 Esta sesión» ----------------------------------------------------

    @_sincronizado
    def conceder_sesion(self, solicitud_id: str, accion: Accion, propietario: int,
                        tarea_id: str | None, desde: datetime, hasta: datetime) -> None:
        """Apunta el permiso de sesión. Lo irreversible, o una solicitud de
        `ASUNTO_SIN_SESION`, lanza `SesionNoAdmitida`."""
        if es_irreversible(accion):
            raise SesionNoAdmitida(f"«esta sesión» no vale para {getattr(accion, 'value', accion)}")
        fila = self.conexion.execute("SELECT asunto FROM solicitudes WHERE id = ?",
                                     (solicitud_id,)).fetchone()
        if fila is not None and fila["asunto"] == ASUNTO_SIN_SESION:
            raise SesionNoAdmitida("«esta sesión» no vale para un hilo proactivo que escribe")
        with self.conexion:
            self.conexion.execute(
                "INSERT OR REPLACE INTO permisos_sesion (solicitud_id, accion, propietario,"
                " tarea_id, desde, hasta) VALUES (?,?,?,?,?,?)",
                (solicitud_id, Accion(accion).value, int(propietario), tarea_id,
                 desde.isoformat(), hasta.isoformat()),
            )

    @_sincronizado
    def permiso_sesion(self, accion: Accion, propietario: int, tarea_id: str | None,
                       ahora: datetime) -> str | None:
        """El id de la solicitud que abrió una sesión vigente para `accion` en
        esta tarea (o sin tarea), o None. Lo irreversible nunca tiene."""
        if es_irreversible(accion):
            return None
        filas = self.conexion.execute(
            "SELECT * FROM permisos_sesion WHERE accion = ? AND propietario = ?"
            " AND revocado_en IS NULL AND tarea_id IS ? ORDER BY desde ASC",
            (Accion(accion).value, int(propietario), tarea_id),
        ).fetchall()
        for fila in filas:
            try:
                desde = datetime.fromisoformat(fila["desde"])
                hasta = datetime.fromisoformat(fila["hasta"])
            except (TypeError, ValueError):
                continue
            if desde <= ahora < hasta:
                return fila["solicitud_id"]
        return None

    @_sincronizado
    def revocar_sesiones(self, ahora: datetime) -> int:
        """El `/parar` cierra también las sesiones abiertas."""
        with self.conexion:
            cursor = self.conexion.execute(
                "UPDATE permisos_sesion SET revocado_en = ? WHERE revocado_en IS NULL",
                (ahora.isoformat(),),
            )
        return cursor.rowcount

    # --- lanzamientos diferidos (2026-12-07) ----------------------------------

    @_sincronizado
    def crear_lanzamiento(self, propietario: int, argumentos: dict, huella: str,
                          ahora: datetime, ttl_s: int) -> LanzamientoDiferido:
        """Guarda los argumentos exactos de un `lanzar_hilo` con su huella."""
        if not huella or ttl_s <= 0:
            raise ValueError("un lanzamiento diferido lleva huella y caducidad")
        fila = LanzamientoDiferido(
            id=nuevo_id(), propietario=int(propietario), argumentos=dict(argumentos),
            huella=huella, estado=EstadoLanzamiento.PENDIENTE, creada_en=ahora,
            expira_en=ahora + timedelta(seconds=ttl_s))
        with self._transaccion():
            self.conexion.execute(
                "INSERT INTO lanzamientos_diferidos (id, propietario, argumentos, huella, estado,"
                " creada_en, expira_en) VALUES (?,?,?,?,?,?,?)",
                (fila.id, fila.propietario,
                 json.dumps(fila.argumentos, sort_keys=True, ensure_ascii=False), fila.huella,
                 fila.estado.value, fila.creada_en.isoformat(), fila.expira_en.isoformat()))
        return fila

    @_sincronizado
    def lanzamiento(self, ident: str) -> LanzamientoDiferido | None:
        fila = self.conexion.execute(
            "SELECT * FROM lanzamientos_diferidos WHERE id = ?", (ident,)).fetchone()
        return None if fila is None else _lanzamiento_de(fila)

    @_sincronizado
    def lanzamientos_pendientes(self, propietario: int, ahora: datetime) -> tuple[LanzamientoDiferido, ...]:
        """Lanzamientos todavía pendientes y no caducados del dueño."""
        filas = self.conexion.execute(
            "SELECT * FROM lanzamientos_diferidos WHERE propietario = ? AND estado = ? "
            "AND expira_en > ? ORDER BY creada_en DESC",
            (int(propietario), EstadoLanzamiento.PENDIENTE.value, ahora.isoformat()),
        ).fetchall()
        return tuple(_lanzamiento_de(f) for f in filas)

    @_sincronizado
    def tomar_lanzamiento(self, ident: str, propietario: int, huella: str, ahora: datetime,
                          calcular) -> tuple[LanzamientoDiferido | None, str]:
        """Pasa el lanzamiento de `pendiente` a `lanzando`, una sola vez.

        Devuelve `(fila, "")` solo a quien lo gana y si todo cuadra: es de
        `propietario`, no ha caducado, la `huella` de la ficha es la guardada
        y `calcular(argumentos)` (el sha256 de los argumentos tal y como
        están) da esa misma huella. Si no, `(None, motivo)`: `no_existe`,
        `ajeno`, `resuelto:<estado>`, `caducado` o `huella`. Uno caducado o con
        la huella rota se cierra (`caducado`, `invalido`) y no se lanza nunca.
        """
        with self._transaccion():
            crudo = self.conexion.execute(
                "SELECT * FROM lanzamientos_diferidos WHERE id = ?", (ident,)).fetchone()
            if crudo is None:
                return None, "no_existe"
            try:
                fila = _lanzamiento_de(crudo)
            except (TypeError, ValueError):
                self._cerrar_lanzamiento(ident, EstadoLanzamiento.INVALIDO, ahora, "fila rota")
                return None, "huella"
            if fila.propietario != int(propietario):
                return None, "ajeno"
            if fila.estado is not EstadoLanzamiento.PENDIENTE:
                return None, f"resuelto:{fila.estado.value}"
            if ahora > fila.expira_en:
                self._cerrar_lanzamiento(ident, EstadoLanzamiento.CADUCADO, ahora)
                return None, "caducado"
            try:
                recalculada = calcular(fila.argumentos)
            except Exception:  # noqa: BLE001 — sin poder recalcularla, no se lanza
                recalculada = ""
            if not (isinstance(huella, str) and huella
                    and secrets.compare_digest(huella, fila.huella)
                    and secrets.compare_digest(fila.huella, recalculada)):
                self._cerrar_lanzamiento(ident, EstadoLanzamiento.INVALIDO, ahora, "huella")
                return None, "huella"
            cursor = self.conexion.execute(
                "UPDATE lanzamientos_diferidos SET estado = ?, resuelta_en = ? WHERE id = ?"
                " AND estado = ?",
                (EstadoLanzamiento.LANZANDO.value, ahora.isoformat(), ident,
                 EstadoLanzamiento.PENDIENTE.value))
            if cursor.rowcount != 1:
                return None, "resuelto:lanzando"
        return LanzamientoDiferido(**{**_campos(fila), "estado": EstadoLanzamiento.LANZANDO,
                                      "resuelta_en": ahora}), ""

    @_sincronizado
    def cancelar_lanzamiento(self, ident: str, propietario: int, ahora: datetime) -> bool:
        """El «No» de la persona (o una tarjeta que no salió). True si lo canceló esta llamada."""
        with self.conexion:
            cursor = self.conexion.execute(
                "UPDATE lanzamientos_diferidos SET estado = ?, resuelta_en = ? WHERE id = ?"
                " AND propietario = ? AND estado = ?",
                (EstadoLanzamiento.CANCELADO.value, ahora.isoformat(), ident, int(propietario),
                 EstadoLanzamiento.PENDIENTE.value))
        return cursor.rowcount == 1

    @_sincronizado
    def terminar_lanzamiento(self, ident: str, lanzado: bool, resultado: str,
                             ahora: datetime) -> bool:
        """`lanzando` → `lanzado` o `fallido`, con un resumen sin secretos."""
        estado = EstadoLanzamiento.LANZADO if lanzado else EstadoLanzamiento.FALLIDO
        with self.conexion:
            cursor = self.conexion.execute(
                "UPDATE lanzamientos_diferidos SET estado = ?, resultado = ? WHERE id = ?"
                " AND estado = ?",
                (estado.value, resultado[:500], ident, EstadoLanzamiento.LANZANDO.value))
        return cursor.rowcount == 1

    @_sincronizado
    def caducar_lanzamientos(self, ahora: datetime) -> tuple[str, ...]:
        """Los pendientes vencidos pasan a `caducado`. Devuelve los ids."""
        vencidos = [f["id"] for f in self.conexion.execute(
            "SELECT id, expira_en FROM lanzamientos_diferidos WHERE estado = ?",
            (EstadoLanzamiento.PENDIENTE.value,)) if _vencido(f["expira_en"], ahora)]
        for ident in vencidos:
            with self.conexion:
                self.conexion.execute(
                    "UPDATE lanzamientos_diferidos SET estado = ?, resuelta_en = ? WHERE id = ?"
                    " AND estado = ?", (EstadoLanzamiento.CADUCADO.value, ahora.isoformat(),
                                        ident, EstadoLanzamiento.PENDIENTE.value))
        return tuple(sorted(vencidos))

    def _cerrar_lanzamiento(self, ident: str, estado: EstadoLanzamiento, ahora: datetime,
                            resultado: str = "") -> None:
        self.conexion.execute(
            "UPDATE lanzamientos_diferidos SET estado = ?, resuelta_en = ?, resultado = ?"
            " WHERE id = ? AND estado = ?",
            (estado.value, ahora.isoformat(), resultado, ident, EstadoLanzamiento.PENDIENTE.value))

    # --- vigilancias ------------------------------------------------------
    # Lo que queda por avisar cuando acabe. Las crean la propia secre con
    # `avisar_al_acabar` o cualquier agente de la caja con `secre-vigilar`;
    # las cumple el vigilante.

    @_sincronizado
    def crear_vigilancia(
        self,
        tipo: TipoVigilancia,
        objetivo: str,
        descripcion: str,
        ahora: datetime,
        timeout_s: int = 86400,
        umbral_inactividad_s: int = UMBRAL_INACTIVIDAD_POR_DEFECTO,
        *,
        parametros: dict | None = None,
        repetir: bool = False,
        proxima: datetime | None = None,
        origen: str = "agente",
    ) -> Vigilancia:
        vigilancia = Vigilancia(
            id=nuevo_id(),
            tipo=tipo,
            objetivo=objetivo,
            descripcion=descripcion.strip(),
            estado=EstadoVigilancia.VIVA,
            creada_en=ahora,
            expira_en=ahora + timedelta(seconds=timeout_s),
            umbral_inactividad_s=umbral_inactividad_s,
            parametros=dict(parametros or {}),
            repetir=repetir,
            proxima=proxima,
            origen=origen,
        )
        with self.conexion:
            self.conexion.execute(
                "INSERT INTO vigilancias (id, tipo, objetivo, descripcion, estado,"
                " creada_en, expira_en, umbral_inactividad_s, parametros, repetir, proxima,"
                " origen) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    vigilancia.id,
                    vigilancia.tipo.value,
                    vigilancia.objetivo,
                    vigilancia.descripcion,
                    vigilancia.estado.value,
                    vigilancia.creada_en.isoformat(),
                    vigilancia.expira_en.isoformat(),
                    vigilancia.umbral_inactividad_s,
                    json.dumps(vigilancia.parametros, ensure_ascii=False),
                    int(repetir),
                    proxima.isoformat() if proxima else None,
                    origen,
                ),
            )
        return vigilancia

    @_sincronizado
    def actualizar_vigilancia(self, vigilancia_id: str, *, cursor: dict | None = None,
                              proxima: datetime | None = None, aviso: str | None = None) -> None:
        """Guarda lo que el motor de triggers sabe de una vigilancia viva."""
        cambios, valores = [], []
        if cursor is not None:
            cambios.append("cursor = ?")
            valores.append(json.dumps(cursor, ensure_ascii=False))
        if proxima is not None:
            cambios.append("proxima = ?")
            valores.append(proxima.isoformat())
        if aviso is not None:
            cambios.append("aviso = ?")
            valores.append(aviso)
        if not cambios:
            return
        with self.conexion:
            self.conexion.execute(f"UPDATE vigilancias SET {', '.join(cambios)} WHERE id = ?",
                                  (*valores, vigilancia_id))

    @_sincronizado
    def vigilancia(self, vigilancia_id: str) -> Vigilancia | None:
        fila = self.conexion.execute(
            "SELECT * FROM vigilancias WHERE id = ?", (vigilancia_id,)
        ).fetchone()
        return None if fila is None or not _tipo_vigente(fila) else _vigilancia_de(fila)

    @_sincronizado
    def vigilancias(self) -> tuple[Vigilancia, ...]:
        filas = self.conexion.execute(
            "SELECT * FROM vigilancias ORDER BY creada_en ASC, id ASC"
        ).fetchall()
        return tuple(_vigilancia_de(f) for f in filas if _tipo_vigente(f))

    @_sincronizado
    def vigilancias_vivas(self, ahora: datetime) -> tuple[Vigilancia, ...]:
        return tuple(v for v in self.vigilancias() if v.viva(ahora))

    @_sincronizado
    def marcar_vigilancia_avisada(self, vigilancia_id: str) -> None:
        """Marca la vigilancia como vista; desde el 2026-10-13 ya no se confirma a la persona."""
        with self.conexion:
            self.conexion.execute(
                "UPDATE vigilancias SET avisada = 1 WHERE id = ?", (vigilancia_id,)
            )

    @_sincronizado
    def resolver_vigilancia(
        self,
        vigilancia_id: str,
        estado: EstadoVigilancia,
        ahora: datetime,
        resultado: str = "",
    ) -> Vigilancia:
        with self.conexion:
            self.conexion.execute(
                "UPDATE vigilancias SET estado = ?, resuelta_en = ?, resultado = ?"
                " WHERE id = ?",
                (estado.value, ahora.isoformat(), resultado, vigilancia_id),
            )
        resuelta = self.vigilancia(vigilancia_id)
        assert resuelta is not None
        return resuelta

    @_sincronizado
    def caducar_vigilancias(self, ahora: datetime) -> tuple[str, ...]:
        """Una vigilancia vencida no espera al objetivo: se cierra y punto."""
        vencidas = [
            v.id
            for v in self.vigilancias()
            if v.estado is EstadoVigilancia.VIVA and ahora > v.expira_en
        ]
        for vigilancia_id in vencidas:
            self.resolver_vigilancia(
                vigilancia_id, EstadoVigilancia.FALLIDA, ahora, "venció el plazo"
            )
        return tuple(sorted(vencidas))

    @_sincronizado
    def expirar_vigilancias(self, ahora: datetime) -> tuple[str, ...]:
        """El `/parar` también corta los pings pendientes."""
        abiertas = [v.id for v in self.vigilancias_vivas(ahora)]
        for vigilancia_id in abiertas:
            self.resolver_vigilancia(
                vigilancia_id, EstadoVigilancia.FALLIDA, ahora, "cancelada"
            )
        return tuple(sorted(abiertas))

    # --- sesión del propietario ------------------------------------------

    @_sincronizado
    def recordar_sesion(
        self, session_key: str, chat_id: str, propietario: int, ahora: datetime
    ) -> SesionPropietario:
        with self.conexion:
            self.conexion.execute(
                "INSERT INTO sesion (fila, session_key, chat_id, propietario, vista_en)"
                " VALUES (1,?,?,?,?) ON CONFLICT(fila) DO UPDATE SET"
                " session_key=excluded.session_key, chat_id=excluded.chat_id,"
                " propietario=excluded.propietario, vista_en=excluded.vista_en",
                (session_key, chat_id, propietario, ahora.isoformat()),
            )
        return SesionPropietario(session_key, chat_id, propietario, ahora)

    @_sincronizado
    def resuelta_desde(self, tipo: TipoSolicitud, desde: datetime) -> bool:
        """¿Alguna espera de este tipo se resolvió en `desde` o después?"""
        fila = self.conexion.execute(
            "SELECT 1 FROM solicitudes WHERE tipo = ? AND resuelta_en >= ? LIMIT 1",
            (tipo.value, desde.isoformat()),
        ).fetchone()
        return fila is not None

    @_sincronizado
    def sesion(self) -> SesionPropietario | None:
        fila = self.conexion.execute("SELECT * FROM sesion WHERE fila = 1").fetchone()
        if fila is None:
            return None
        return SesionPropietario(
            session_key=fila["session_key"],
            chat_id=fila["chat_id"],
            propietario=int(fila["propietario"]),
            vista_en=datetime.fromisoformat(fila["vista_en"]),
        )

    # --- interno ----------------------------------------------------------

    def _migrar(self) -> None:
        """Columnas nuevas en una base de antes. Idempotente; corre al abrir.

        El gateway y el servidor MCP abren la misma base: el primero que llega
        la añade y el otro ya la ve (o pierde la carrera y la ignora).
        """
        for tabla, nuevas in (("solicitudes", {"formato": "TEXT", "huella": "TEXT"}),
                              ("vigilancias", _COLUMNAS_TRIGGER)):
            columnas = {f["name"] for f in self.conexion.execute(f"PRAGMA table_info({tabla})")}
            for nombre, tipo in nuevas.items():
                if nombre in columnas:
                    continue
                try:
                    self.conexion.execute(f"ALTER TABLE {tabla} ADD COLUMN {nombre} {tipo}")
                except sqlite3.OperationalError as exc:
                    # Solo se ignora que el otro proceso la añadiera entre la
                    # lectura y aquí; un «database is locked» tiene que verse.
                    if "duplicate column" not in str(exc).lower():
                        raise

    def _hidratar(self, fila: sqlite3.Row) -> Tarea:
        pasos = self.conexion.execute(
            "SELECT * FROM transiciones WHERE tarea_id = ? ORDER BY idx ASC",
            (fila["id"],),
        ).fetchall()
        return Tarea(
            id=fila["id"],
            descripcion=fila["descripcion"],
            estado=Estado(fila["estado"]),
            creada_en=datetime.fromisoformat(fila["creada_en"]),
            actualizada_en=datetime.fromisoformat(fila["actualizada_en"]),
            historial=tuple(
                Transicion(
                    origen=Estado(p["origen"]),
                    destino=Estado(p["destino"]),
                    razon=Razon(p["razon"]),
                    en=datetime.fromisoformat(p["en"]),
                    detalle=p["detalle"],
                )
                for p in pasos
            ),
        )


# Los triggers v1 sobre `vigilancias` (`lasecre.triggers`). Las filas `pid` de
# antes las tienen con su valor por defecto.
_COLUMNAS_TRIGGER = {"parametros": "TEXT NOT NULL DEFAULT '{}'",
                     "cursor": "TEXT NOT NULL DEFAULT '{}'",
                     "repetir": "INTEGER NOT NULL DEFAULT 0", "proxima": "TEXT",
                     "origen": "TEXT NOT NULL DEFAULT 'agente'", "aviso": "TEXT NOT NULL DEFAULT ''"}


def _json_o_vacio(texto) -> dict:
    try:
        valor = json.loads(texto or "{}")
    except (TypeError, ValueError):
        return {}
    return valor if isinstance(valor, dict) else {}


def nuevo_id() -> str:
    """Id corto, opaco y seguro como nombre de fichero del buzón."""
    return secrets.token_hex(8)


def _solicitud_de(fila: sqlite3.Row) -> Solicitud:
    return Solicitud(
        id=fila["id"],
        tipo=TipoSolicitud(fila["tipo"]),
        asunto=fila["asunto"],
        propietario=int(fila["propietario"]),
        estado=EstadoSolicitud(fila["estado"]),
        creada_en=datetime.fromisoformat(fila["creada_en"]),
        expira_en=datetime.fromisoformat(fila["expira_en"]),
        tarea_id=fila["tarea_id"],
        detalle=fila["detalle"],
        accion=None if fila["accion"] is None else Accion(fila["accion"]),
        clarify_id=fila["clarify_id"],
        resuelta_en=(
            None
            if fila["resuelta_en"] is None
            else datetime.fromisoformat(fila["resuelta_en"])
        ),
        formato=Formato.desde(fila["formato"] if "formato" in fila.keys() else None),
        huella=(fila["huella"] if "huella" in fila.keys() else None) or "",
    )


def _lanzamiento_de(fila: sqlite3.Row) -> LanzamientoDiferido:
    argumentos = json.loads(fila["argumentos"])
    if not isinstance(argumentos, dict):
        raise ValueError("argumentos que no son un objeto")
    return LanzamientoDiferido(
        id=fila["id"], propietario=int(fila["propietario"]), argumentos=argumentos,
        huella=str(fila["huella"]), estado=EstadoLanzamiento(fila["estado"]),
        creada_en=datetime.fromisoformat(fila["creada_en"]),
        expira_en=datetime.fromisoformat(fila["expira_en"]),
        resuelta_en=(None if fila["resuelta_en"] is None
                     else datetime.fromisoformat(fila["resuelta_en"])),
        resultado=fila["resultado"] or "")


def _campos(fila: LanzamientoDiferido) -> dict:
    return {nombre: getattr(fila, nombre) for nombre in LanzamientoDiferido.__slots__}


def _vencido(expira_en: str, ahora: datetime) -> bool:
    try:
        return ahora > datetime.fromisoformat(expira_en)
    except (TypeError, ValueError):
        return True


def _tipo_vigente(fila: sqlite3.Row) -> bool:
    """Las filas de un tipo retirado (las `devin` de antes) se quedan como
    historia en la tabla, pero ya no se leen: nadie sabría comprobarlas."""
    return fila["tipo"] in {t.value for t in TipoVigilancia}


def _vigilancia_de(fila: sqlite3.Row) -> Vigilancia:
    return Vigilancia(
        id=fila["id"],
        tipo=TipoVigilancia(fila["tipo"]),
        objetivo=fila["objetivo"],
        descripcion=fila["descripcion"],
        estado=EstadoVigilancia(fila["estado"]),
        creada_en=datetime.fromisoformat(fila["creada_en"]),
        expira_en=datetime.fromisoformat(fila["expira_en"]),
        umbral_inactividad_s=int(fila["umbral_inactividad_s"]),
        avisada=bool(fila["avisada"]),
        resuelta_en=(
            None
            if fila["resuelta_en"] is None
            else datetime.fromisoformat(fila["resuelta_en"])
        ),
        resultado=fila["resultado"],
        parametros=_json_o_vacio(fila["parametros"]),
        cursor=_json_o_vacio(fila["cursor"]),
        repetir=bool(fila["repetir"]),
        proxima=datetime.fromisoformat(fila["proxima"]) if fila["proxima"] else None,
        origen=fila["origen"] or "agente",
        aviso=fila["aviso"] or "",
    )
