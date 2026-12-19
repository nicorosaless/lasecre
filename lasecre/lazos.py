"""Lazos abiertos: lo que la persona espera de otros y nadie le va a recordar.

Tres clases de lazo, en `lazos.sqlite3` bajo la raíz de estado:

- `correo`: un correo que la persona envió los últimos `DIAS_CORREO` (30) días
  desde una de sus cuentas que espera contestación —una pregunta (un «?» en el
  asunto o en el texto), una petición o consulta escrita sin «?» («quería
  información sobre…», «os escribo para solicitar…», «quedo a la espera») o
  una estrella— a una persona u organización, y cuyo hilo sigue acabando en
  un mensaje suyo (`SENT`). No cuentan los enviados a direcciones
  automáticas (`noreply`, notificaciones, listas), a sí mismo, las
  respuestas a invitaciones ni los «gracias». Se cierra solo cuando llega al
  hilo un mensaje que no es suyo ni un borrador. Vence a los `ESPERA_CORREO`.
- `pr`: un PR abierto de la persona en GitHub que lleva más de `ESPERA_PR` sin
  ninguna review, o con el CI en rojo, o con cambios pedidos. Se cierra solo al
  mergearse o cerrarse.
- `manual`: «avísame si X no contesta antes del viernes»; lo abre la secre con
  `lazos_abrir` y su `vence_en`.

Las fuentes son de **solo lectura** e inyectables: `FuenteGmail` usa dos
acciones de lectura de Composio (`GMAIL_FETCH_EMAILS` con `in:sent`, sin
payload, y `GMAIL_FETCH_MESSAGE_BY_THREAD_ID`); `FuenteGitHub`, `gh search prs`,
`gh pr list` y `gh pr view`. Si una fuente falla, esa pasada no abre ni cierra
nada de su tipo: un fallo no equivale a «ya contestaron».

Nunca se guarda el cuerpo de un correo: en `detalle` y `contexto` van solo el
asunto, el destinatario, la cuenta, los ids y las fechas. El texto se mira en
memoria para ver si pregunta y se tira.

Un correo con un plazo escrito («¿me lo pasáis antes del jueves 12:00?») vence
en ese plazo, anclado a la hora del envío, con `plazo_confirmado` y
`plazo_fuente` en el contexto; sin plazo escrito vence a los `ESPERA_CORREO`
con `plazo_confirmado: false`. Los frentes (`lasecre/frentes.py`) solo
copian el vencimiento de un lazo cuando está confirmado.

Detectar y cerrar es `planificar_*` (puro, sin escribir) + `Lazos.aplicar`
(una transacción). Avisar de los vencidos es cosa de `scripts/secre-lazos.py`.

v2 (asuntos de semanas, misma base): cada lazo lleva `tipo_asunto`
(`TIPOS_ASUNTO`), un expediente acotado (`historial_json`, los últimos
`MAX_HISTORIAL` hitos), `proxima_revision` y una escalera determinista
+0 / +7 / +14 (`siguiente_escalon`, `avanzar_escalon`) que acaba cerrando en
silencio como `caducado` lo que nadie toca. `programar_recordatorio` avisa
antes de una fecha firme; sin `plazo_confirmado` solo la propone. Toda fecha
lleva `vence_fuente`. Una base v1 se migra sola y de forma idempotente al
abrirla para escribir; en solo lectura se lee sin migrar.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import sqlite3
import subprocess
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Iterator, Protocol
from zoneinfo import ZoneInfo

from lasecre import cuentas
from lasecre.cuentas import etiqueta as _etiqueta_cuenta
from lasecre.instancia import zona_local

FICHERO = "lazos.sqlite3"
TIPOS = ("correo", "pr", "manual")
ESTADOS = ("abierto", "resuelto", "descartado", "caducado")
CUENTAS = cuentas.alias()
CREADORES = ("usuario", "auto", "correo", "modulo")

# v2: cada lazo es un asunto que puede durar semanas. `dias_espera` es cuánto
# se deja pasar hasta la primera revisión cuando no hay `vence_en`;
# `dias_escalado`, el salto entre escalones (+7 / +14); `dias_caducidad`,
# cuánto se espera tras la pregunta de cierre antes de cerrarlo en silencio.
# `antelaciones_h`: cuándo recordar una fecha firme (horas antes de `vence`).
TIPOS_ASUNTO: dict[str, dict] = {
    "espera_correo": {"dias_espera": 3, "dias_escalado": 7, "dias_caducidad": 7, "antelaciones_h": (24,)},
    "tramite": {"dias_espera": 7, "dias_escalado": 7, "dias_caducidad": 14, "antelaciones_h": (24,)},
    "recordatorio": {"dias_espera": 1, "dias_escalado": 7, "dias_caducidad": 7, "antelaciones_h": (24,)},
    "entrega": {"dias_espera": 1, "dias_escalado": 7, "dias_caducidad": 7, "antelaciones_h": (48, 6)},
    "suscripcion": {"dias_espera": 7, "dias_escalado": 7, "dias_caducidad": 7, "antelaciones_h": (24,)},
    "otro": {"dias_espera": 3, "dias_escalado": 7, "dias_caducidad": 7, "antelaciones_h": (24,)},
}
MAX_HISTORIAL = 20       # hitos que se guardan por asunto: los últimos
MAX_HITO = 200
PREFIJO_RECORDATORIO = "rec:"
ZONA = zona_local()

# Cuántos días atrás se miran los enviados. Con 7 se escapaba el correo a DiR
# Campus del 21 de noviembre, que a las dos semanas seguía sin respuesta.
DIAS_CORREO = 30
MAX_ENVIADOS = 50        # por cuenta y pasada
ESPERA_CORREO = timedelta(days=3)
ESPERA_PR = timedelta(hours=24)
# Solo repos activos: un PR sin ninguna actividad en 3 semanas ya no se vigila.
MAX_INACTIVO_PR = timedelta(days=21)
TIMEOUT_S = 30
MAX_PAGINAS_HILO = 5
MAX_TITULO = 160
MAX_DETALLE = 400

_MODO_DIR = 0o700
_MODO_FICHERO = 0o600

_ESQUEMA = """
CREATE TABLE IF NOT EXISTS lazos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tipo TEXT NOT NULL,
    clave TEXT NOT NULL,
    titulo TEXT NOT NULL,
    detalle TEXT NOT NULL DEFAULT '',
    vence_en TEXT,
    estado TEXT NOT NULL DEFAULT 'abierto',
    contexto TEXT NOT NULL DEFAULT '{}',
    creado TEXT NOT NULL,
    ultimo_aviso TEXT,
    cerrado TEXT,
    tipo_asunto TEXT NOT NULL DEFAULT 'espera_correo',
    paso INTEGER NOT NULL DEFAULT 0,
    proxima_revision TEXT,
    vence TEXT,
    vence_fuente TEXT,
    plazo_confirmado INTEGER NOT NULL DEFAULT 0,
    condicion_cierre TEXT NOT NULL DEFAULT '',
    historial_json TEXT NOT NULL DEFAULT '[]',
    creado_por TEXT NOT NULL DEFAULT 'auto',
    ignorados INTEGER NOT NULL DEFAULT 0,
    UNIQUE (tipo, clave)
);
CREATE INDEX IF NOT EXISTS lazos_estado ON lazos (estado, vence_en);
"""
_CAMPOS = "id, tipo, clave, titulo, detalle, vence_en, estado, contexto, creado, ultimo_aviso"
# Columnas de v2, en orden, con la definición para un `ALTER TABLE` sobre una
# base v1. Las filas viejas toman el default y luego `_derivar_v2`.
_COLUMNAS_V2 = (
    ("tipo_asunto", "TEXT NOT NULL DEFAULT 'espera_correo'"),
    ("paso", "INTEGER NOT NULL DEFAULT 0"),
    ("proxima_revision", "TEXT"),
    ("vence", "TEXT"),
    ("vence_fuente", "TEXT"),
    ("plazo_confirmado", "INTEGER NOT NULL DEFAULT 0"),
    ("condicion_cierre", "TEXT NOT NULL DEFAULT ''"),
    ("historial_json", "TEXT NOT NULL DEFAULT '[]'"),
    ("creado_por", "TEXT NOT NULL DEFAULT 'auto'"),
    ("ignorados", "INTEGER NOT NULL DEFAULT 0"),
)


def _columnas(db) -> set[str]:
    return {fila[1] for fila in db.execute("PRAGMA table_info(lazos)")}


def _seleccion(db) -> str:
    """Las columnas de un lazo; en una base v1 abierta en solo lectura, las de
    v2 salen como NULL y `Lazo._de_fila` las deriva como lo haría la migración."""
    hay = _columnas(db)
    return ", ".join([_CAMPOS] + [c if c in hay else f"NULL AS {c}" for c, _ in _COLUMNAS_V2])


def _tipo_asunto_de(tipo: str) -> str:
    return "espera_correo" if tipo == "correo" else "otro"


def _fuente_de_plazo(contexto: dict) -> str:
    fuente = contexto.get("plazo_fuente")
    if isinstance(fuente, dict):
        return ":".join(str(fuente.get(k) or "") for k in ("fuente", "id")).strip(":")
    return str(fuente or "")


def _derivar_v2(tipo: str, vence_en: datetime | None, ultimo_aviso: datetime | None,
                estado: str, contexto: dict) -> dict:
    """Lo que la migración pone a una fila v1. Un lazo que ya avisó entra en
    la escalera en el paso 1 (el «aviso único y silencio eterno» de v1 pasa a
    tener escalado y cierre); el resto espera a su `vence_en`."""
    salida = {"tipo_asunto": _tipo_asunto_de(tipo), "paso": 0, "proxima_revision": None,
              "vence": None, "vence_fuente": "", "plazo_confirmado": False}
    if contexto.get("plazo_confirmado") is True and vence_en is not None:
        salida |= {"vence": vence_en, "vence_fuente": _fuente_de_plazo(contexto), "plazo_confirmado": True}
    if estado != "abierto" or vence_en is None:
        return salida
    if ultimo_aviso is not None and ultimo_aviso >= vence_en:
        escalado = timedelta(days=TIPOS_ASUNTO.get(salida["tipo_asunto"], TIPOS_ASUNTO["otro"])["dias_escalado"])
        return salida | {"paso": 1, "proxima_revision": ultimo_aviso + escalado}
    return salida | {"proxima_revision": vence_en}


def _migrar(db) -> None:
    """v1 → v2, idempotente: añade solo las columnas que faltan, en una
    transacción, y rellena las filas que había."""
    if {c for c, _ in _COLUMNAS_V2} <= _columnas(db):
        db.execute("CREATE INDEX IF NOT EXISTS lazos_revision ON lazos (estado, proxima_revision)")
        return
    db.execute("BEGIN IMMEDIATE")
    try:
        faltan = [(c, d) for c, d in _COLUMNAS_V2 if c not in _columnas(db)]
        for columna, definicion in faltan:
            db.execute(f"ALTER TABLE lazos ADD COLUMN {columna} {definicion}")
        if faltan:
            filas = db.execute("SELECT id, tipo, vence_en, ultimo_aviso, estado, contexto FROM lazos").fetchall()
            for id_, tipo, vence, aviso, estado, contexto in filas:
                try:
                    ctx = json.loads(contexto or "{}")
                except ValueError:
                    ctx = {}
                v2 = _derivar_v2(tipo, _fecha(vence), _fecha(aviso), estado, ctx if isinstance(ctx, dict) else {})
                db.execute("UPDATE lazos SET tipo_asunto = ?, paso = ?, proxima_revision = ?, vence = ?,"
                           " vence_fuente = ?, plazo_confirmado = ? WHERE id = ?",
                           (v2["tipo_asunto"], v2["paso"], _iso(v2["proxima_revision"]), _iso(v2["vence"]),
                            v2["vence_fuente"], int(v2["plazo_confirmado"]), id_))
        db.execute("CREATE INDEX IF NOT EXISTS lazos_revision ON lazos (estado, proxima_revision)")
    except BaseException:
        db.execute("ROLLBACK")
        raise
    db.execute("COMMIT")


class LazoError(ValueError):
    """Un lazo mal formado o que no existe. El mensaje sirve tal cual al modelo."""


class FuenteError(Exception):
    """Una fuente (Gmail, gh) no respondió. Nunca equivale a «no hay nada»."""


def raiz_por_defecto() -> Path:
    return Path(os.environ.get("SECRETARIA_RAIZ_ESTADO")
                or Path.home() / ".local/state/secretaria-upc")


def _iso(momento: datetime | None) -> str | None:
    if momento is None:
        return None
    if momento.tzinfo is None:
        raise LazoError("las fechas de un lazo llevan zona horaria")
    return momento.astimezone(timezone.utc).isoformat()


def _fecha(texto: str | None) -> datetime | None:
    return datetime.fromisoformat(texto) if texto else None


def _corto(texto, limite: int) -> str:
    from lasecre.avisos import sin_codigos

    return sin_codigos(" ".join(str(texto or "").split()))[:limite]


@dataclass(frozen=True)
class Lazo:
    id: int
    tipo: str
    clave: str
    titulo: str
    detalle: str
    vence_en: datetime | None
    estado: str
    contexto: dict
    creado: datetime
    ultimo_aviso: datetime | None
    # v2 (asuntos de semanas). Con defaults: un `Lazo` de v1 se sigue
    # construyendo igual.
    tipo_asunto: str = "espera_correo"
    paso: int = 0
    proxima_revision: datetime | None = None
    vence: datetime | None = None
    vence_fuente: str = ""
    plazo_confirmado: bool = False
    condicion_cierre: str = ""
    historial: tuple = ()
    creado_por: str = "auto"
    ignorados: int = 0

    @classmethod
    def _de_fila(cls, fila: tuple) -> "Lazo":
        (id_, tipo, clave, titulo, detalle, vence_en, estado, contexto, creado, aviso,
         tipo_asunto, paso, proxima, vence, vence_fuente, confirmado, condicion, historial,
         creado_por, ignorados) = fila
        ctx = json.loads(contexto or "{}")
        base = dict(id=id_, tipo=tipo, clave=clave, titulo=titulo, detalle=detalle,
                    vence_en=_fecha(vence_en), estado=estado, contexto=ctx,
                    creado=_fecha(creado), ultimo_aviso=_fecha(aviso))
        if paso is None:     # base v1 en solo lectura: lo que haría la migración
            return cls(**base, **_derivar_v2(tipo, base["vence_en"], base["ultimo_aviso"], estado, ctx))
        try:
            hitos = json.loads(historial or "[]")
        except ValueError:
            hitos = []
        return cls(**base, tipo_asunto=tipo_asunto, paso=int(paso), proxima_revision=_fecha(proxima),
                   vence=_fecha(vence), vence_fuente=vence_fuente or "", plazo_confirmado=bool(confirmado),
                   condicion_cierre=condicion or "",
                   historial=tuple(h for h in hitos if isinstance(h, dict)) if isinstance(hitos, list) else (),
                   creado_por=creado_por or "auto", ignorados=int(ignorados or 0))

    @property
    def es_recordatorio(self) -> bool:
        return isinstance(self.contexto.get("recordatorio"), dict)

    def momento_revision(self) -> datetime | None:
        """Cuándo toca volver a mirarlo: `proxima_revision` o, en un lazo sin
        ella que aún no avisó, su `vence_en`."""
        if self.proxima_revision is not None:
            return self.proxima_revision
        if self.paso == 0 and self.vence_en is not None and not self.es_recordatorio \
                and (self.ultimo_aviso is None or self.ultimo_aviso < self.vence_en):
            return self.vence_en
        return None

    def gmail_hilo(self) -> dict | None:
        cuenta, hilo = self.contexto.get("cuenta"), self.contexto.get("hilo")
        return {"cuenta": str(cuenta), "hilo": str(hilo)} if cuenta and hilo else None

    def claves_aviso(self) -> list[str]:
        """Las claves de los avisos que este lazo pudo dejar abiertos (para
        retirarlos al cerrarse)."""
        claves = [f"lazo:{self.id}"] if self.ultimo_aviso is not None else []
        for h in self.historial:
            if h.get("aviso") and h["aviso"] not in claves:
                claves.append(str(h["aviso"]))
        return claves

    def como_dict(self) -> dict:
        """Para el modelo: fechas en hora de Madrid, sin segundos."""
        salida = {"id": self.id, "tipo": self.tipo, "titulo": self.titulo, "estado": self.estado,
                  "vence_en": _madrid(self.vence_en), "creado": _madrid(self.creado),
                  "tipo_asunto": self.tipo_asunto, "paso": self.paso}
        if self.detalle:
            salida["detalle"] = self.detalle
        if self.ultimo_aviso:
            salida["avisado"] = _madrid(self.ultimo_aviso)
        if self.proxima_revision:
            salida["proxima_revision"] = _madrid(self.proxima_revision)
        if self.vence and self.plazo_confirmado:
            salida["vence"] = _madrid(self.vence)
            salida["vence_fuente"] = self.vence_fuente
        if self.condicion_cierre:
            salida["condicion_cierre"] = self.condicion_cierre
        if self.contexto.get("url"):
            salida["url"] = self.contexto["url"]
        return salida


def _madrid(m: datetime | None, formato: str = "%Y-%m-%dT%H:%M") -> str | None:
    return m.astimezone(ZONA).strftime(formato) if m else None


@dataclass(frozen=True)
class Deteccion:
    tipo: str
    clave: str
    titulo: str
    detalle: str = ""
    vence_en: datetime | None = None
    contexto: dict = field(default_factory=dict)
    # v2, opcionales
    tipo_asunto: str = ""
    proxima_revision: datetime | None = None
    vence: datetime | None = None
    vence_fuente: str = ""
    plazo_confirmado: bool = False
    condicion_cierre: str = ""
    creado_por: str = "auto"


@dataclass(frozen=True)
class Escalon:
    """Lo que toca hacer con un lazo en su revisión. `paso`,
    `proxima_revision` e `ignorados` son los valores que quedan tras darlo."""
    lazo_id: int
    accion: str                      # aviso_inicial | aviso_escalado | pregunta_cierre | recordatorio | caducado
    paso: int
    proxima_revision: datetime | None
    acciones_sugeridas: tuple = ()
    clave_aviso: str = ""
    ignorados: int = 0
    horas_antes: int | None = None

    def como_dict(self) -> dict:
        return {"lazo": self.lazo_id, "accion": self.accion, "paso": self.paso,
                "proxima_revision": _iso(self.proxima_revision),
                "acciones_sugeridas": list(self.acciones_sugeridas), "clave_aviso": self.clave_aviso,
                "horas_antes": self.horas_antes}


ESCALONES = ("aviso_inicial", "aviso_escalado", "pregunta_cierre", "recordatorio", "caducado")


def siguiente_escalon(lazo: Lazo, ahora: datetime) -> Escalon | None:
    """La escalera determinista +0 / +7 / +14 (pura: no escribe).

    - paso 0: aviso inicial → paso 1, revisión a +7 d.
    - paso 1: aviso escalado con tres salidas (`borrador` si hay hilo de
      Gmail, `esperar_7d`, `cerrar`) → paso 2, revisión a +7 d.
    - paso 2: «¿lo cerramos o insistimos?». Si esa pregunta ya se hizo y nadie
      tocó el asunto desde entonces, o si ya se ignoraron dos avisos
      escalados, se cierra en silencio como `caducado`.

    Un recordatorio de fecha firme no escala: avisa en cada antelación y
    caduca al pasar `vence`."""
    if lazo.estado != "abierto":
        return None
    momento = lazo.momento_revision()
    if momento is None or momento > ahora:
        return None
    dia = ahora.astimezone(ZONA).strftime("%Y%m%d")
    if lazo.es_recordatorio:
        return _escalon_recordatorio(lazo, ahora)
    reglas = TIPOS_ASUNTO.get(lazo.tipo_asunto, TIPOS_ASUNTO["otro"])
    escalado = timedelta(days=reglas["dias_escalado"])
    borrador = ("borrador",) if lazo.gmail_hilo() else ()
    if lazo.paso <= 0:
        return Escalon(lazo.id, "aviso_inicial", 1, ahora + escalado, (), f"lazo:{lazo.id}", lazo.ignorados)
    if lazo.paso == 1:
        return Escalon(lazo.id, "aviso_escalado", 2, ahora + escalado, borrador + ("esperar_7d", "cerrar"),
                       f"lazo:{lazo.id}:escalado:{dia}", lazo.ignorados + 1)
    ultimo = lazo.historial[-1] if lazo.historial else {}
    ya_preguntado = ultimo.get("fuente") == "escalera" and ultimo.get("escalon") == "pregunta_cierre"
    if ya_preguntado or lazo.ignorados >= 2:
        return Escalon(lazo.id, "caducado", lazo.paso, None, (), "", lazo.ignorados)
    return Escalon(lazo.id, "pregunta_cierre", 2, ahora + timedelta(days=reglas["dias_caducidad"]),
                   ("cerrar",) + borrador + ("esperar_7d",), f"lazo:{lazo.id}:cierre:{dia}",
                   lazo.ignorados + 1)


def _escalon_recordatorio(lazo: Lazo, ahora: datetime) -> Escalon:
    if lazo.vence is None or ahora >= lazo.vence:
        return Escalon(lazo.id, "caducado", lazo.paso, None, (), "", lazo.ignorados)
    antelaciones = sorted((int(h) for h in lazo.contexto["recordatorio"].get("antelaciones_h") or ()),
                          reverse=True)
    hitos = [(h, lazo.vence - timedelta(hours=h)) for h in antelaciones]
    pasados = [h for h, m in hitos if m <= ahora]
    futuros = [m for _, m in hitos if m > ahora]
    horas = pasados[-1] if pasados else None
    clave = f"lazo:{lazo.id}:rec{horas if horas is not None else 'x'}h:{lazo.vence:%Y%m%d%H%M}"
    return Escalon(lazo.id, "recordatorio", lazo.paso + 1, min(futuros) if futuros else lazo.vence,
                   ("no_recordar",), clave, lazo.ignorados, horas)


def hitos_recordatorio(vence: datetime, antelaciones_h, ahora: datetime) -> list[datetime]:
    """Los momentos de aviso que quedan por delante (los ya pasados se saltan;
    uno que cae justo ahora, cuenta)."""
    return sorted(m for m in (vence - timedelta(hours=int(h)) for h in antelaciones_h) if m >= ahora)


@dataclass(frozen=True)
class Cierre:
    id: int
    estado: str = "resuelto"
    motivo: str = ""


@dataclass
class Plan:
    abrir: list[Deteccion] = field(default_factory=list)
    cerrar: list[Cierre] = field(default_factory=list)
    fallos: list[str] = field(default_factory=list)

    def __add__(self, otro: "Plan") -> "Plan":
        return Plan(self.abrir + otro.abrir, self.cerrar + otro.cerrar, self.fallos + otro.fallos)


@dataclass
class Hechos:
    abiertos: list[Lazo] = field(default_factory=list)
    cerrados: list[Lazo] = field(default_factory=list)


# --- almacén --------------------------------------------------------------------


class Lazos:
    """`lazos.sqlite3`. Con `solo_lectura`, ni crea el fichero ni lo toca (ni
    lo migra: una base v1 se lee con los valores que le daría la migración)."""

    def __init__(self, raiz: Path | str | None = None,
                 reloj: Callable[[], datetime] | None = None,
                 solo_lectura: bool = False) -> None:
        self.ruta = Path(raiz or raiz_por_defecto()) / FICHERO
        self.reloj = reloj or (lambda: datetime.now(timezone.utc))
        self.solo_lectura = solo_lectura

    @contextlib.contextmanager
    def _db(self) -> Iterator[sqlite3.Connection | None]:
        if self.solo_lectura:
            if not self.ruta.exists():
                yield None
                return
            db = sqlite3.connect(f"file:{self.ruta}?mode=ro", uri=True, timeout=10,
                                 isolation_level=None)
            try:
                yield db
            finally:
                db.close()
            return
        directorio = self.ruta.parent
        if not directorio.exists():
            directorio.mkdir(parents=True, mode=_MODO_DIR)
            os.chmod(directorio, _MODO_DIR)
        if not self.ruta.exists():
            os.close(os.open(self.ruta, os.O_CREAT | os.O_RDWR, _MODO_FICHERO))
        db = sqlite3.connect(self.ruta, timeout=10, isolation_level=None)
        try:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(_ESQUEMA)
            _migrar(db)
            for ruta in (self.ruta, self.ruta.with_name(self.ruta.name + "-wal"),
                         self.ruta.with_name(self.ruta.name + "-shm")):
                with contextlib.suppress(OSError):
                    if ruta.exists() and ruta.stat().st_mode & 0o077:
                        ruta.chmod(_MODO_FICHERO)
            yield db
        finally:
            db.close()

    @contextlib.contextmanager
    def _transaccion(self) -> Iterator[sqlite3.Connection]:
        with self._db() as db:
            if db is None:
                raise LazoError("almacén de lazos en solo lectura")
            db.execute("BEGIN IMMEDIATE")
            try:
                yield db
            except BaseException:
                db.execute("ROLLBACK")
                raise
            db.execute("COMMIT")

    def _uno(self, db, id_: int) -> Lazo | None:
        fila = db.execute(f"SELECT {_seleccion(db)} FROM lazos WHERE id = ?", (id_,)).fetchone()
        return Lazo._de_fila(fila) if fila else None

    def _resolver(self, db, ident) -> Lazo:
        """Un lazo por id (`7`, `"7"`, `"lazo:7"`, `"lazo_7"`)."""
        texto = str(ident).strip()
        for prefijo in ("lazo:", "lazo_", "#"):
            if texto.startswith(prefijo):
                texto = texto[len(prefijo):]
        if not texto.isdigit():
            raise LazoError(f"«{ident}» no es un id de lazo")
        lazo = self._uno(db, int(texto))
        if lazo is None:
            raise LazoError(f"no hay ningún lazo {texto}")
        return lazo

    def _hito(self, db, lazo: Lazo, texto: str, fuente: str, ahora: datetime, **extra) -> list[dict]:
        hito = {"cuando": _iso(ahora), "texto": _corto(texto, MAX_HITO), "fuente": _corto(fuente, 60) or "?"}
        hito |= {k: v for k, v in extra.items() if v}
        historial = (list(lazo.historial) + [hito])[-MAX_HISTORIAL:]
        db.execute("UPDATE lazos SET historial_json = ? WHERE id = ?",
                   (json.dumps(historial, ensure_ascii=False, separators=(",", ":")), lazo.id))
        return historial

    def _abrir(self, db, d: Deteccion, reabrir: bool) -> tuple[Lazo, bool]:
        if d.tipo not in TIPOS:
            raise LazoError(f"tipo «{d.tipo}» desconocido (hay: {', '.join(TIPOS)})")
        clave = str(d.clave or "").strip()[:200]
        titulo = _corto(d.titulo, MAX_TITULO)
        if not clave or not titulo:
            raise LazoError("un lazo lleva clave y título")
        tipo_asunto = d.tipo_asunto or _tipo_asunto_de(d.tipo)
        if tipo_asunto not in TIPOS_ASUNTO:
            raise LazoError(f"tipo_asunto «{tipo_asunto}» desconocido (hay: {', '.join(TIPOS_ASUNTO)})")
        if d.creado_por not in CREADORES:
            raise LazoError(f"creado_por «{d.creado_por}» desconocido (hay: {', '.join(CREADORES)})")
        if d.vence is not None and not str(d.vence_fuente or "").strip():
            raise LazoError("una fecha de vencimiento lleva su fuente (vence_fuente): no se inventan fechas")
        if d.plazo_confirmado and d.vence is None:
            raise LazoError("plazo_confirmado sin fecha (vence)")
        detalle = _corto(d.detalle, MAX_DETALLE)
        contexto = json.dumps(d.contexto or {}, ensure_ascii=False, sort_keys=True)
        vence_en = _iso(d.vence_en)
        vence, vence_fuente, confirmado = d.vence, _corto(d.vence_fuente, 200), bool(d.plazo_confirmado)
        if vence is None and (d.contexto or {}).get("plazo_confirmado") is True and d.vence_en is not None:
            # Un correo con el plazo escrito: el plazo firme ya viene con su fuente.
            vence, vence_fuente, confirmado = d.vence_en, _fuente_de_plazo(d.contexto), True
        proxima = _iso(d.proxima_revision or d.vence_en)
        previa = db.execute(f"SELECT {_seleccion(db)} FROM lazos WHERE tipo = ? AND clave = ?",
                            (d.tipo, clave)).fetchone()
        if previa is None:
            cursor = db.execute(
                "INSERT INTO lazos (tipo, clave, titulo, detalle, vence_en, estado, contexto, creado,"
                " tipo_asunto, paso, proxima_revision, vence, vence_fuente, plazo_confirmado,"
                " condicion_cierre, creado_por) VALUES (?, ?, ?, ?, ?, 'abierto', ?, ?, ?, 0, ?, ?, ?, ?, ?, ?)",
                (d.tipo, clave, titulo, detalle, vence_en, contexto, _iso(self.reloj()), tipo_asunto,
                 proxima, _iso(vence), vence_fuente, int(confirmado), _corto(d.condicion_cierre, MAX_DETALLE),
                 d.creado_por))
            return self._uno(db, cursor.lastrowid), True
        lazo = Lazo._de_fila(previa)
        if not reabrir:
            return lazo, False
        abierto = lazo.estado == "abierto"
        aviso = lazo.ultimo_aviso and _iso(lazo.ultimo_aviso) if abierto else None
        # Cerrado o con otra fecha: la escalera vuelve a empezar.
        reinicio = not abierto or _iso(lazo.vence_en) != vence_en \
            or (d.proxima_revision is not None and d.proxima_revision != lazo.proxima_revision)
        db.execute("UPDATE lazos SET titulo = ?, detalle = ?, vence_en = ?, contexto = ?,"
                   " estado = 'abierto', ultimo_aviso = ?, cerrado = NULL WHERE id = ?",
                   (titulo, detalle, vence_en, contexto, aviso, lazo.id))
        if reinicio:
            db.execute("UPDATE lazos SET paso = 0, ignorados = 0, proxima_revision = ? WHERE id = ?",
                       (proxima, lazo.id))
        if d.tipo_asunto:
            db.execute("UPDATE lazos SET tipo_asunto = ? WHERE id = ?", (tipo_asunto, lazo.id))
        if d.condicion_cierre:
            db.execute("UPDATE lazos SET condicion_cierre = ? WHERE id = ?",
                       (_corto(d.condicion_cierre, MAX_DETALLE), lazo.id))
        if vence is not None:
            db.execute("UPDATE lazos SET vence = ?, vence_fuente = ?, plazo_confirmado = ? WHERE id = ?",
                       (_iso(vence), vence_fuente, int(confirmado), lazo.id))
        return self._uno(db, lazo.id), True

    def _cerrar(self, db, id_: int, estado: str) -> Lazo:
        if estado not in ESTADOS[1:]:
            raise LazoError("un lazo se cierra como «resuelto», «descartado» o «caducado»")
        if self._uno(db, int(id_)) is None:
            raise LazoError(f"no hay ningún lazo {id_}")
        db.execute("UPDATE lazos SET estado = ?, cerrado = ?, proxima_revision = NULL WHERE id = ?",
                   (estado, _iso(self.reloj()), int(id_)))
        return self._uno(db, int(id_))

    def abrir(self, tipo: str, clave: str, titulo: str, detalle: str = "",
              vence_en: datetime | None = None, contexto: dict | None = None,
              reabrir: bool = False, *, tipo_asunto: str = "",
              proxima_revision: datetime | None = None, vence: datetime | None = None,
              vence_fuente: str = "", plazo_confirmado: bool = False,
              condicion_cierre: str = "", creado_por: str = "auto") -> tuple[Lazo, bool]:
        """Abre un lazo; si la clave ya existe, devuelve el que hay (`False`).
        Con `reabrir`, lo actualiza y, si estaba cerrado, lo vuelve a abrir.
        Los campos de v2 son opcionales: sin ellos se comporta como en v1."""
        with self._transaccion() as db:
            return self._abrir(db, Deteccion(
                tipo, clave, titulo, detalle, vence_en, contexto or {}, tipo_asunto, proxima_revision,
                vence, vence_fuente, plazo_confirmado, condicion_cierre, creado_por), reabrir)

    def abrir_asunto(self, titulo: str, *, tipo_asunto: str = "otro", detalle: str = "",
                     clave: str = "", condicion_cierre: str = "", vence: datetime | None = None,
                     vence_fuente: str = "", plazo_confirmado: bool = False,
                     proxima_revision: datetime | None = None, creado_por: str = "usuario",
                     contexto: dict | None = None, ahora: datetime | None = None) -> Lazo:
        """Un asunto de semanas (trámite, reclamación, ticket): lazo `manual`
        con expediente. Sin `proxima_revision`, la primera revisión es a los
        `dias_espera` de su tipo. Solo un `vence` confirmado pasa a `vence_en`
        (lo que ven frentes y repaso); uno sin confirmar se guarda, no se usa."""
        ahora = ahora or self.reloj()
        if tipo_asunto not in TIPOS_ASUNTO:
            raise LazoError(f"tipo_asunto «{tipo_asunto}» desconocido (hay: {', '.join(TIPOS_ASUNTO)})")
        if proxima_revision is None:
            proxima_revision = ahora + timedelta(days=TIPOS_ASUNTO[tipo_asunto]["dias_espera"])
        d = Deteccion("manual", clave or clave_manual(titulo), titulo, detalle,
                      vence if plazo_confirmado else None, contexto or {}, tipo_asunto, proxima_revision,
                      vence, vence_fuente, plazo_confirmado, condicion_cierre, creado_por)
        with self._transaccion() as db:
            existia = db.execute("SELECT 1 FROM lazos WHERE tipo = 'manual' AND clave = ?",
                                 (str(d.clave).strip()[:200],)).fetchone() is not None
            lazo, _ = self._abrir(db, d, reabrir=True)
            if not existia:
                texto = f"abierto ({tipo_asunto})" + (f"; se cierra cuando: {condicion_cierre}"
                                                       if condicion_cierre else "")
                self._hito(db, lazo, texto, creado_por, ahora)
            return self._uno(db, lazo.id)

    def cerrar(self, id: int, estado: str = "resuelto") -> Lazo:
        with self._transaccion() as db:
            return self._cerrar(db, id, estado)

    def listar(self, estado: str | None = "abierto", tipo: str = "") -> list[Lazo]:
        if estado is not None and estado not in ESTADOS:
            raise LazoError(f"estado «{estado}» desconocido (hay: {', '.join(ESTADOS)})")
        if tipo and tipo not in TIPOS:
            raise LazoError(f"tipo «{tipo}» desconocido (hay: {', '.join(TIPOS)})")
        condiciones, valores = [], []
        if estado is not None:
            condiciones.append("estado = ?")
            valores.append(estado)
        if tipo:
            condiciones.append("tipo = ?")
            valores.append(tipo)
        donde = f" WHERE {' AND '.join(condiciones)}" if condiciones else ""
        with self._db() as db:
            if db is None:
                return []
            filas = db.execute(f"SELECT {_seleccion(db)} FROM lazos{donde} ORDER BY id", valores).fetchall()
        return [Lazo._de_fila(f) for f in filas]

    def vencidos(self, ahora: datetime) -> list[Lazo]:
        """Abiertos con `vence_en` pasado y sin aviso desde que vencieron (v1).
        Un recordatorio no cuenta: su `vence_en` es la fecha firme de la persona."""
        return [l for l in self.listar() if l.vence_en is not None and l.vence_en <= ahora
                and not l.es_recordatorio
                and (l.ultimo_aviso is None or l.ultimo_aviso < l.vence_en)]

    def marcar_avisado(self, id: int, cuando: datetime | None = None) -> None:
        """v1: marca el aviso. Si estaba en el paso 0, entra en la escalera."""
        cuando = cuando or self.reloj()
        with self._transaccion() as db:
            lazo = self._uno(db, int(id))
            db.execute("UPDATE lazos SET ultimo_aviso = ? WHERE id = ?", (_iso(cuando), int(id)))
            if lazo is not None and lazo.paso == 0 and not lazo.es_recordatorio:
                escalado = TIPOS_ASUNTO.get(lazo.tipo_asunto, TIPOS_ASUNTO["otro"])["dias_escalado"]
                db.execute("UPDATE lazos SET paso = 1, proxima_revision = ? WHERE id = ?",
                           (_iso(cuando + timedelta(days=escalado)), int(id)))

    def aplicar(self, plan: Plan) -> Hechos:
        """Abre y cierra lo del plan en una sola transacción: o todo o nada.
        Lo detectado no revive un lazo que la persona cerró."""
        hechos = Hechos()
        with self._transaccion() as db:
            for d in plan.abrir:
                lazo, nuevo = self._abrir(db, d, reabrir=False)
                if nuevo:
                    hechos.abiertos.append(lazo)
            for c in plan.cerrar:
                actual = self._uno(db, c.id)
                if actual is not None and actual.estado == "abierto":
                    hechos.cerrados.append(self._cerrar(db, c.id, c.estado))
        return hechos

    # --- asuntos de semanas -------------------------------------------------

    def anotar_hito(self, ident, texto: str, fuente: str, ahora: datetime | None = None,
                    proxima_revision: datetime | None = None) -> Lazo:
        """Añade un hito al expediente (se guardan los `MAX_HISTORIAL` últimos).
        Un hito que no es de la escalera cuenta como movimiento: pone
        `ignorados` a 0. Con `proxima_revision`, mueve la revisión."""
        ahora = ahora or self.reloj()
        if not " ".join(str(texto or "").split()):
            raise LazoError("un hito lleva texto")
        with self._transaccion() as db:
            lazo = self._resolver(db, ident)
            self._hito(db, lazo, texto, fuente, ahora)
            if fuente != "escalera":
                db.execute("UPDATE lazos SET ignorados = 0 WHERE id = ?", (lazo.id,))
            if proxima_revision is not None:
                if lazo.estado != "abierto":
                    raise LazoError(f"el lazo {lazo.id} está {lazo.estado}: no tiene revisión")
                db.execute("UPDATE lazos SET proxima_revision = ? WHERE id = ?",
                           (_iso(proxima_revision), lazo.id))
            return self._uno(db, lazo.id)

    def posponer(self, ident, *, hasta: datetime | None = None, dias: float | None = None,
                 motivo: str = "", ahora: datetime | None = None) -> Lazo:
        """Mueve `proxima_revision` (`hasta` o `dias` desde ahora, uno de los
        dos) y lo anota. Es un movimiento de la persona: `ignorados` vuelve a 0."""
        ahora = ahora or self.reloj()
        if (hasta is None) == (dias is None):
            raise LazoError("posponer lleva «hasta» o «dias», uno de los dos")
        if dias is not None:
            if dias <= 0:
                raise LazoError("posponer lleva días positivos")
            hasta = ahora + timedelta(days=dias)
        _iso(hasta)
        if hasta <= ahora:
            raise LazoError("posponer es a una fecha futura")
        with self._transaccion() as db:
            lazo = self._resolver(db, ident)
            if lazo.estado != "abierto":
                raise LazoError(f"el lazo {lazo.id} está {lazo.estado}: no se pospone")
            texto = f"pospuesto hasta {_madrid(hasta, '%d/%m %H:%M')}" + (f" ({motivo})" if motivo else "")
            self._hito(db, lazo, texto, "usuario", ahora)
            db.execute("UPDATE lazos SET proxima_revision = ?, ignorados = 0 WHERE id = ?",
                       (_iso(hasta), lazo.id))
            return self._uno(db, lazo.id)

    def leer_expediente(self, ident) -> dict:
        """Todo el asunto con su cronología, en ISO-8601 UTC."""
        with self._db() as db:
            if db is None:
                raise LazoError(f"no hay ningún lazo {ident}")
            l = self._resolver(db, ident)
        return {"id": l.id, "tipo": l.tipo, "clave": l.clave, "titulo": l.titulo, "detalle": l.detalle,
                "estado": l.estado, "tipo_asunto": l.tipo_asunto, "paso": l.paso,
                "proxima_revision": _iso(l.proxima_revision), "vence_en": _iso(l.vence_en),
                "vence": _iso(l.vence), "vence_fuente": l.vence_fuente,
                "plazo_confirmado": l.plazo_confirmado, "condicion_cierre": l.condicion_cierre,
                "creado_por": l.creado_por, "ignorados": l.ignorados, "creado": _iso(l.creado),
                "ultimo_aviso": _iso(l.ultimo_aviso), "contexto": l.contexto,
                "historial": [dict(h) for h in l.historial]}

    def resumen_asuntos_md(self, ahora: datetime | None = None, limite: int = 25) -> str:
        """Una línea por asunto vivo, lo más urgente primero, para frentes y
        repaso sin inflar el prompt. Solo enseña `vence` si está confirmado."""
        ahora = ahora or self.reloj()
        vivos = self.listar()
        lejos = datetime.max.replace(tzinfo=timezone.utc)
        vivos.sort(key=lambda l: (l.momento_revision() or lejos, l.id))
        lineas = []
        for l in vivos[:max(0, limite)]:
            partes = [f"- #{l.id} [{l.estado}] {l.tipo_asunto} · paso {l.paso}"]
            revision = l.momento_revision()
            if revision is not None:
                partes.append(("revisar ya" if revision <= ahora
                               else f"revisar {_madrid(revision, '%d/%m %H:%M')}"))
            if l.vence is not None and l.plazo_confirmado:
                partes.append(f"vence {_madrid(l.vence, '%d/%m %H:%M')}")
            partes.append(_corto(l.titulo, 100))
            lineas.append(" · ".join(partes))
        if len(vivos) > limite:
            lineas.append(f"- … y {len(vivos) - limite} más")
        return "\n".join(lineas)

    # --- escalera -----------------------------------------------------------

    def pendientes_de_revision(self, ahora: datetime | None = None) -> list[Lazo]:
        """Abiertos cuya revisión ya toca, en orden (lo más atrasado primero)."""
        ahora = ahora or self.reloj()
        pendientes = [l for l in self.listar() if (m := l.momento_revision()) is not None and m <= ahora]
        return sorted(pendientes, key=lambda l: (l.momento_revision(), l.id))

    def siguiente_escalon(self, lazo: Lazo, ahora: datetime | None = None) -> Escalon | None:
        return siguiente_escalon(lazo, ahora or self.reloj())

    def avanzar_escalon(self, ident, ahora: datetime | None = None) -> Escalon | None:
        """Da el escalón que toca y lo anota (una transacción). Devuelve None si
        aún no toca nada: llamarlo dos veces seguidas no avisa dos veces."""
        ahora = ahora or self.reloj()
        with self._transaccion() as db:
            lazo = self._resolver(db, ident)
            escalon = siguiente_escalon(lazo, ahora)
            if escalon is None:
                return None
            if escalon.accion == "caducado":
                texto = "caducado: pasó la fecha" if lazo.es_recordatorio \
                    else "caducado: sin respuesta ni movimiento tras la pregunta de cierre"
                self._hito(db, lazo, texto, "escalera", ahora, escalon="caducado")
                db.execute("UPDATE lazos SET estado = 'caducado', cerrado = ?, proxima_revision = NULL"
                           " WHERE id = ?", (_iso(ahora), lazo.id))
                return escalon
            textos = {"aviso_inicial": "aviso inicial", "aviso_escalado": "aviso escalado (+7 d)",
                      "pregunta_cierre": "pregunta de cierre: ¿lo cerramos o insistimos?",
                      "recordatorio": f"recordatorio {escalon.horas_antes} h antes"}
            self._hito(db, lazo, textos[escalon.accion], "escalera", ahora,
                       escalon=escalon.accion, aviso=escalon.clave_aviso)
            db.execute("UPDATE lazos SET paso = ?, proxima_revision = ?, ultimo_aviso = ?, ignorados = ?"
                       " WHERE id = ?", (escalon.paso, _iso(escalon.proxima_revision), _iso(ahora),
                                         escalon.ignorados, lazo.id))
            return escalon

    # --- recordatorios de fechas firmes ---------------------------------------

    def programar_recordatorio(self, clave: str, titulo: str, vence: datetime, fuente: str, *,
                               plazo_confirmado: bool, tipo_asunto: str = "recordatorio",
                               ahora: datetime | None = None, contexto: dict | None = None,
                               antelaciones_h=None, creado_por: str = "auto") -> dict:
        """Recordar una fecha firme antes de que llegue.

        Sin `plazo_confirmado` no escribe nada: devuelve una propuesta
        («¿te lo recuerdo el X?») para que la persona la acepte. Con él, crea o
        actualiza el recordatorio sin duplicarlo (`clave`); si `vence` cambió,
        recalcula y anota el cambio. Uno cancelado con «No recordar» no
        revive."""
        ahora = ahora or self.reloj()
        if tipo_asunto not in TIPOS_ASUNTO:
            raise LazoError(f"tipo_asunto «{tipo_asunto}» desconocido (hay: {', '.join(TIPOS_ASUNTO)})")
        if not isinstance(vence, datetime):
            raise LazoError("vence es una fecha")
        vence_iso = _iso(vence)
        fuente = _corto(fuente, 200)
        if not fuente:
            raise LazoError("un recordatorio lleva la fuente de su fecha: no se inventan fechas")
        clave = str(clave or "").strip()[:180]
        if not clave:
            raise LazoError("un recordatorio lleva clave")
        antelaciones = tuple(sorted({int(h) for h in (antelaciones_h or TIPOS_ASUNTO[tipo_asunto]["antelaciones_h"])
                                     if int(h) > 0}, reverse=True))
        if not antelaciones:
            raise LazoError("antelaciones_h lleva al menos una antelación positiva")
        hitos = hitos_recordatorio(vence, antelaciones, ahora)
        base = {"clave": clave, "vence": vence_iso, "vence_fuente": fuente}
        if vence <= ahora:
            return base | {"programado": False, "propuesta": False, "motivo": "ya_vencido"}
        if not plazo_confirmado:
            return base | {"programado": False, "propuesta": True,
                           "cuando_sugerido": _iso(hitos[0] if hitos else ahora)}
        proxima = hitos[0] if hitos else ahora
        ctx = dict(contexto or {}) | {"recordatorio": {"antelaciones_h": list(antelaciones)},
                                      "plazo_confirmado": True}
        d = Deteccion("manual", PREFIJO_RECORDATORIO + clave, titulo, "", vence, ctx, tipo_asunto, proxima,
                      vence, fuente, True, "", creado_por)
        with self._transaccion() as db:
            previa = db.execute(f"SELECT {_seleccion(db)} FROM lazos WHERE tipo = 'manual' AND clave = ?",
                                (d.clave,)).fetchone()
            antes = Lazo._de_fila(previa) if previa else None
            if antes is not None and antes.estado == "descartado":
                return base | {"programado": False, "cancelado": True, "id": antes.id}
            if antes is None:
                lazo, _ = self._abrir(db, d, reabrir=False)
                self._hito(db, lazo, f"recordatorio programado para {_madrid(vence, '%d/%m %H:%M')}", fuente, ahora)
                nuevo, cambio = True, False
            else:
                cambio = antes.vence is None or _iso(antes.vence) != vence_iso
                nuevo = False
                if not cambio and antes.estado != "abierto":
                    # Cerrado con la misma fecha (entregado, resuelto): repetir
                    # la llamada no lo revive; solo un plazo nuevo lo hace.
                    return base | {"programado": False, "cerrado": antes.estado, "id": antes.id}
                if cambio:
                    lazo, _ = self._abrir(db, d, reabrir=True)
                    db.execute("UPDATE lazos SET paso = 0, ignorados = 0, proxima_revision = ? WHERE id = ?",
                               (_iso(proxima), lazo.id))
                    if cambio:
                        de = _madrid(antes.vence, "%d/%m %H:%M") if antes.vence else "sin fecha"
                        self._hito(db, lazo, f"plazo movido del {de} al {_madrid(vence, '%d/%m %H:%M')}",
                                   fuente, ahora)
                else:
                    lazo = antes
                    if antes.vence_fuente != fuente or antes.titulo != _corto(titulo, MAX_TITULO):
                        db.execute("UPDATE lazos SET vence_fuente = ?, titulo = ? WHERE id = ?",
                                   (fuente, _corto(titulo, MAX_TITULO), antes.id))
            final = self._uno(db, lazo.id)
        return base | {"programado": True, "id": final.id, "nuevo": nuevo, "cambio": cambio,
                       "hitos": [_iso(m) for m in hitos_recordatorio(vence, antelaciones, ahora)],
                       "proxima_revision": _iso(final.proxima_revision)}

    def cancelar_recordatorio(self, clave_o_id, motivo: str = "no_recordar",
                              ahora: datetime | None = None) -> Lazo:
        """El botón «No recordar»: lo descarta y no vuelve a sonar."""
        ahora = ahora or self.reloj()
        with self._transaccion() as db:
            texto = str(clave_o_id).strip()
            fila = db.execute(f"SELECT {_seleccion(db)} FROM lazos WHERE tipo = 'manual' AND clave = ?",
                              (PREFIJO_RECORDATORIO + texto,)).fetchone()
            lazo = Lazo._de_fila(fila) if fila else self._resolver(db, clave_o_id)
            if lazo.estado == "abierto":
                self._hito(db, lazo, f"cancelado: {motivo or 'no_recordar'}", "usuario", ahora)
                self._cerrar(db, lazo.id, "descartado")
            return self._uno(db, lazo.id)


# --- correos --------------------------------------------------------------------


class FuenteCorreo(Protocol):
    def enviados(self, cuenta: str, dias: int) -> list[dict]: ...
    def hilo(self, cuenta: str, hilo: str) -> list[dict]: ...


class FuenteGmail:
    """Gmail por Composio, solo lectura. Los mensajes llegan como los da
    `GMAIL_FETCH_EMAILS`: `threadId`, `messageId`, `labelIds`,
    `messageTimestamp`, `subject`, `to`, `sender` y `messageText`."""

    def __init__(self, composio=None) -> None:
        if composio is None:
            from lasecre.composio import Composio

            composio = Composio(timeout_s=TIMEOUT_S * 2)
        self.composio = composio

    def _ejecutar(self, slug: str, datos: dict, cuenta: str) -> dict:
        try:
            return self.composio.ejecutar(slug, datos, cuenta)
        except Exception as fallo:  # noqa: BLE001 — ComposioError y lo que se escape
            raise FuenteError(f"{slug} ({cuenta}): {fallo}") from None

    def enviados(self, cuenta: str, dias: int) -> list[dict]:
        datos = {"query": f"in:sent newer_than:{int(dias)}d", "max_results": MAX_ENVIADOS,
                 # Con verbose False, Composio deja `messageText` vacío y la
                 # pregunta del cuerpo no se veía; el texto solo se mira en memoria.
                 "user_id": "me", "include_payload": False, "verbose": True}
        mensajes = self._ejecutar("GMAIL_FETCH_EMAILS", datos, cuenta).get("messages")
        if not isinstance(mensajes, list):
            raise FuenteError(f"Gmail ({cuenta}) devolvió una lista ilegible")
        return [m for m in mensajes if isinstance(m, dict)]

    def buscar(self, cuenta: str, consulta: str, maximo: int = 25) -> list[dict]:
        """Los mensajes de una búsqueda de Gmail (sin cuerpo): para los triggers."""
        datos = {"query": consulta, "max_results": int(maximo), "user_id": "me",
                 "include_payload": False, "verbose": False}
        mensajes = self._ejecutar("GMAIL_FETCH_EMAILS", datos, cuenta).get("messages")
        if not isinstance(mensajes, list):
            raise FuenteError(f"Gmail ({cuenta}) devolvió una lista ilegible")
        return [m for m in mensajes if isinstance(m, dict)]

    def hilo(self, cuenta: str, hilo: str) -> list[dict]:
        mensajes: list[dict] = []
        pagina = ""
        for _ in range(MAX_PAGINAS_HILO):
            datos = {"thread_id": hilo, "user_id": "me"}
            if pagina:
                datos["page_token"] = pagina
            respuesta = self._ejecutar("GMAIL_FETCH_MESSAGE_BY_THREAD_ID", datos, cuenta)
            lote = respuesta.get("messages")
            if not isinstance(lote, list):
                raise FuenteError(f"Gmail ({cuenta}) devolvió un hilo ilegible")
            mensajes += [m for m in lote if isinstance(m, dict)]
            pagina = respuesta.get("nextPageToken") or ""
            if not pagina:
                break
        return mensajes


def _etiquetas(m: dict) -> set[str]:
    return {str(e) for e in (m.get("labelIds") or [])}


def _cuando(m: dict) -> datetime | None:
    crudo = m.get("messageTimestamp") or m.get("internalDate")
    if not crudo:
        return None
    try:
        if str(crudo).isdigit():
            return datetime.fromtimestamp(int(crudo) / 1000, timezone.utc)
        momento = datetime.fromisoformat(str(crudo).replace("Z", "+00:00"))
    except (TypeError, ValueError, OverflowError):
        return None
    return momento if momento.tzinfo else momento.replace(tzinfo=timezone.utc)


_AUTOMATICO_REMITENTE = re.compile(r"mailer-daemon|postmaster|no-?reply", re.I)
_AUTOMATICO_ASUNTO = re.compile(
    r"delivery status notification|undeliver|no se pudo entregar|returned mail|"
    r"mail delivery|respuesta autom[aá]tica|resposta autom[aà]tica|automatic reply|"
    r"auto(matic)?[- ]?reply|out of (the )?office|fuera de (la )?oficina|fora de l'oficina",
    re.I)


def _automatico(m: dict) -> bool:
    """Un rebote o una respuesta automática no es que hayan contestado."""
    return bool(_AUTOMATICO_REMITENTE.search(str(m.get("sender") or ""))
                or _AUTOMATICO_ASUNTO.search(str(m.get("subject") or "")))


def _de_otro(m: dict) -> bool:
    """Un mensaje del hilo que cuenta como respuesta: ni de la persona, ni borrador,
    ni un rebote o una respuesta automática."""
    return not ({"SENT", "DRAFT"} & _etiquetas(m)) and not _automatico(m)


def texto_de(m: dict) -> str:
    """El texto de un mensaje de Gmail, o su extracto (`preview.body`) si falta."""
    preview = m.get("preview")
    return str(m.get("messageText") or (preview.get("body") if isinstance(preview, dict) else "") or "")


_PETICION = re.compile(
    r"\b(?:queria|quisiera|me\s+gustaria|me\s+interesaria)\s+(?:saber|informacion|informarme|"
    r"preguntar|consultar|pedir|solicitar|confirmar|reservar|apuntarme|inscribirme)|"
    r"\b(?:os|le|les|te)\s+escribo\s+para|\bescribo\s+para\s+(?:preguntar|consultar|solicitar|pedir|saber)|"
    r"\b(?:solicito|solicitaria|necesito\s+que|necesitaria\s+que|agradeceria|agradeceriamos|"
    r"(?:me|nos)\s+(?:puede[ns]?|podeis|puedes|podria[ns]?|podrias|podriais)|"
    r"me\s+(?:confirmais|confirma|confirmas|envias|enviais|mandais|mandas|pasais|pasas|decis|"
    r"dices|indicais|indicas))\b|"
    r"\bquedo\s+a\s+la\s+espera|\ba\s+la\s+espera\s+de\s+(?:su|vuestra|tu)\s+respuesta|"
    r"\btengo\s+una\s+(?:consulta|duda|pregunta)|"
    r"\b(?:voldria|m'agradaria)\s+(?:saber|informacio|preguntar|demanar)|\bus\s+escric\s+per|"
    r"\bresto\s+a\s+l'espera")
_DESTINO_AUTOMATICO = re.compile(
    r"no-?reply|do-?not-?reply|notifications?@|notificaciones@|mailer|bounce|newsletter|"
    r"news@|marketing@|calendar-notification|@noreply|support\+|@reply\.|@em\.|@e\.", re.I)
_ASUNTO_SIN_ESPERA = re.compile(
    r"^\s*(?:aceptad[oa]|accepted|rechazad[oa]|declined|tentative|provisional|"
    r"invitaci[oó]n\s+(?:aceptada|rechazada|actualizada)|updated\s+invitation)\s*:", re.I)
_SOLO_CIERRE = re.compile(
    r"^\W*(?:muchas\s+)?(?:gracias|ok|okay|vale|perfecto|genial|de\s+acuerdo|recibido|"
    r"entendido|merci|moltes\s+gracies|d'acord|hecho|listo|thanks|thank\s+you)\W*$")


def _plano(texto: str) -> str:
    sin = unicodedata.normalize("NFKD", texto or "")
    return "".join(c for c in sin if not unicodedata.combining(c)).casefold()


# Donde empieza lo reenviado o el original citado (Gmail, Apple Mail, Outlook).
_REENVIO = re.compile(
    r"^\s*-{3,}\s*(?:forwarded\s+message|mensaje\s+reenviado|missatge\s+reenviat|"
    r"original\s+message|mensaje\s+original|missatge\s+original)\s*-{3,}\s*$|"
    r"^\s*begin\s+forwarded\s+message:", re.I)


def _propio(m: dict) -> str:
    """Lo que escribió la persona (asunto y texto), sin lo citado, lo reenviado ni
    los enlaces."""
    propio = []
    for linea in f"{m.get('subject') or ''}\n{texto_de(m)}".splitlines():
        if linea.lstrip().startswith(">") or re.match(r"^\s*(El|On) .+(escribió|wrote):\s*$", linea) \
                or _REENVIO.match(linea):
            break
        propio.append(linea)
    return re.sub(r"\S+://\S+", " ", "\n".join(propio))


def _direcciones(campo) -> list[str]:
    return [d.lower() for d in re.findall(r"[\w.+'-]+@[\w-]+(?:\.[\w-]+)+", str(campo or ""))]


def _espera_respuesta(m: dict) -> bool:
    """Si un enviado espera contestación de una persona u organización: una
    pregunta, una petición o consulta escrita, o una estrella; nunca a una
    dirección automática, a sí mismo, una respuesta a una invitación ni un
    «gracias» suelto."""
    destinos = _direcciones(m.get("to"))
    propias = set(_direcciones(m.get("sender")))
    if not destinos or all(_DESTINO_AUTOMATICO.search(d) or d in propias for d in destinos):
        return False
    if _ASUNTO_SIN_ESPERA.search(str(m.get("subject") or "")):
        return False
    if "STARRED" in _etiquetas(m):
        return True
    texto = _propio(m)
    cuerpo = _plano(texto)
    lineas = [l for l in cuerpo.splitlines()[1:] if l.strip()]
    if lineas and all(_SOLO_CIERRE.match(l) for l in lineas) and "?" not in cuerpo:
        return False
    return "?" in texto or bool(_PETICION.search(cuerpo))


def _ultimo(mensajes: list[dict]) -> dict | None:
    reales = [m for m in mensajes if "DRAFT" not in _etiquetas(m) and _cuando(m)]
    return max(reales, key=_cuando) if reales else None


def _plazo_escrito(m: dict, cuenta: str, cuando: datetime):
    """El plazo que la persona escribió en el enviado («antes del jueves 12:00»),
    anclado a la hora real del envío. Solo uno confirmado y con fecha: un
    «en breve» no mueve el vencimiento. Del texto se queda solo la cita."""
    from lasecre.frentes import extraer_plazo

    fuente = {"fuente": "correo", "id": f"{cuenta}:{m.get('messageId') or ''}", "fecha": cuando.isoformat()}
    plazo = extraer_plazo(f"{m.get('subject') or ''}\n{texto_de(m)}", cuando, fuente)
    return plazo if plazo and plazo.plazo_confirmado and plazo.vence else None


def planificar_correos(abiertos: list[Lazo], fuente: FuenteCorreo, ahora: datetime,
                       cuentas: tuple[str, ...] = CUENTAS, dias: int = DIAS_CORREO) -> Plan:
    """Qué correos enviados abren lazo y qué lazos de correo ya tienen respuesta."""
    plan = Plan()
    hilos: dict[tuple[str, str], list[dict] | None] = {}

    def hilo(cuenta: str, id_: str) -> list[dict] | None:
        if (cuenta, id_) not in hilos:
            try:
                hilos[(cuenta, id_)] = fuente.hilo(cuenta, id_)
            except FuenteError as fallo:
                plan.fallos.append(str(fallo))
                hilos[(cuenta, id_)] = None
        return hilos[(cuenta, id_)]

    seguidos = {(l.contexto.get("cuenta"), l.contexto.get("hilo")): l
                for l in abiertos if l.tipo == "correo" and l.estado == "abierto"}
    # Cierres: un mensaje de otro, posterior al enviado del lazo.
    for (cuenta, id_), lazo in seguidos.items():
        if not cuenta or not id_:
            continue
        mensajes = hilo(cuenta, id_)
        if mensajes is None:
            continue
        enviado = _fecha(lazo.contexto.get("enviado")) or lazo.creado
        if any(_de_otro(m) and (_cuando(m) or enviado) > enviado for m in mensajes):
            plan.cerrar.append(Cierre(lazo.id, "resuelto", "respondieron"))
    # Aperturas: lo enviado que espera respuesta (pregunta, petición o
    # estrella) a una persona u organización, cuyo hilo sigue en la persona.
    for cuenta in cuentas:
        try:
            enviados = fuente.enviados(cuenta, dias)
        except FuenteError as fallo:
            plan.fallos.append(str(fallo))
            continue
        por_hilo: dict[str, dict] = {}
        for m in enviados:
            id_ = str(m.get("threadId") or "")
            if not id_ or "SENT" not in _etiquetas(m) or not _cuando(m):
                continue
            if id_ not in por_hilo or _cuando(m) > _cuando(por_hilo[id_]):
                por_hilo[id_] = m
        for id_, m in por_hilo.items():
            if (cuenta, id_) in seguidos:
                continue
            if not _espera_respuesta(m):
                continue
            mensajes = hilo(cuenta, id_)
            if not mensajes:
                continue
            ultimo = _ultimo(mensajes)
            if ultimo is None or _de_otro(ultimo):
                continue
            cuando = _cuando(m)
            asunto = _corto(m.get("subject") or "(sin asunto)", 120)
            para = _corto(m.get("to") or "", 120)
            contexto = {"cuenta": cuenta, "hilo": id_, "mensaje": str(m.get("messageId") or ""),
                        "para": para, "asunto": asunto, "enviado": cuando.isoformat()}
            vence = cuando + ESPERA_CORREO
            plazo = _plazo_escrito(m, cuenta, cuando)
            if plazo is not None:
                vence = plazo.vence
                contexto |= {"plazo": plazo.texto, "plazo_fuente": plazo.fuente}
            contexto["plazo_confirmado"] = plazo is not None
            plan.abrir.append(Deteccion(
                "correo", f"{cuenta}:{id_}:{m.get('messageId') or ''}",
                f"Sin respuesta en «{asunto}»",
                f"Lo enviaste a {para} el {_dia_mes(cuando)} desde {_CUENTAS.get(cuenta) or _etiqueta_cuenta(cuenta)}.",
                vence, contexto))
    return plan


# --- PRs ------------------------------------------------------------------------


class FuentePRs(Protocol):
    def abiertos(self) -> list[dict]: ...
    def estado(self, repo: str, numero: int) -> str | None: ...


_ROJO = {"FAILURE", "ERROR", "TIMED_OUT", "CANCELLED", "ACTION_REQUIRED", "STARTUP_FAILURE"}
_VERDE = {"SUCCESS", "NEUTRAL", "SKIPPED"}


def estado_ci(checks: list[dict]) -> str:
    """`statusCheckRollup` de gh → `rojo`, `pendiente`, `verde` o vacío."""
    vistos = []
    for c in checks or []:
        if not isinstance(c, dict):
            continue
        valor = str(c.get("conclusion") or c.get("state") or "").upper()
        vistos.append(valor)
    if not vistos:
        return ""
    if _ROJO & set(vistos):
        return "rojo"
    if all(v in _VERDE for v in vistos):
        return "verde"
    return "pendiente"


class FuenteGitHub:
    """`gh`, solo verbos de lectura y con timeout. Los repos son los que tienen
    PRs abiertos de la persona (`gh search prs --author @me`)."""

    CAMPOS = "number,title,url,createdAt,updatedAt,reviewDecision,isDraft,latestReviews,statusCheckRollup"

    def __init__(self, lanzar=subprocess.run, timeout_s: float = TIMEOUT_S) -> None:
        self._lanzar = lanzar
        self.timeout_s = timeout_s

    def _gh(self, *argv: str):
        try:
            p = self._lanzar(["gh", *argv], capture_output=True, text=True, timeout=self.timeout_s)
        except subprocess.TimeoutExpired:
            raise FuenteError(f"gh {argv[0]} no respondió en {self.timeout_s:.0f} s") from None
        except (OSError, subprocess.SubprocessError) as fallo:
            raise FuenteError(f"gh no se pudo lanzar ({type(fallo).__name__})") from None
        if p.returncode != 0:
            motivo = " ".join((p.stderr or "").split())[:200]
            raise FuenteError(f"gh {argv[0]} {argv[1]} falló: {motivo}")
        try:
            return json.loads(p.stdout or "null")
        except ValueError:
            raise FuenteError(f"gh {argv[0]} {argv[1]}: salida ilegible") from None

    def abiertos(self) -> list[dict]:
        encontrados = self._gh("search", "prs", "--author", "@me", "--state", "open",
                               "--json", "repository,number", "--limit", "100")
        repos = sorted({(p.get("repository") or {}).get("nameWithOwner")
                        for p in encontrados or [] if isinstance(p, dict)} - {None})
        salida = []
        for repo in repos:
            prs = self._gh("pr", "list", "--repo", repo, "--author", "@me", "--state", "open",
                           "--json", self.CAMPOS, "--limit", "50")
            for p in prs or []:
                try:
                    creado = datetime.fromisoformat(str(p["createdAt"]).replace("Z", "+00:00"))
                except (KeyError, ValueError):
                    continue
                try:
                    actualizado = datetime.fromisoformat(str(p["updatedAt"]).replace("Z", "+00:00"))
                except (KeyError, ValueError):
                    actualizado = creado
                salida.append({"repo": repo, "numero": int(p["number"]), "titulo": p.get("title") or "",
                               "url": p.get("url") or "", "creado": creado,
                               "actualizado": actualizado,
                               "revision": p.get("reviewDecision") or "",
                               "ci": estado_ci(p.get("statusCheckRollup") or []),
                               "reviews": len(p.get("latestReviews") or []),
                               "borrador": bool(p.get("isDraft"))})
        return salida

    def estado(self, repo: str, numero: int) -> str | None:
        """`OPEN`, `MERGED`, `CLOSED`, o None si gh no responde."""
        try:
            datos = self._gh("pr", "view", str(int(numero)), "--repo", repo, "--json", "state")
        except FuenteError:
            return None
        return str((datos or {}).get("state") or "").upper() or None


def planificar_prs(abiertos: list[Lazo], fuente: FuentePRs, ahora: datetime,
                   espera: timedelta = ESPERA_PR) -> Plan:
    plan = Plan()
    try:
        prs = fuente.abiertos()
    except FuenteError as fallo:
        plan.fallos.append(str(fallo))
        return plan
    vivos = {f"{p['repo']}#{p['numero']}" for p in prs}
    cerrar_si_sigue: list[Lazo] = []
    for lazo in abiertos:
        if lazo.tipo != "pr" or lazo.estado != "abierto":
            continue
        if lazo.clave in vivos:
            cerrar_si_sigue.append(lazo)
            continue
        estado = fuente.estado(str(lazo.contexto.get("repo") or ""), int(lazo.contexto.get("numero") or 0))
        if estado in ("MERGED", "CLOSED"):
            plan.cerrar.append(Cierre(lazo.id, "resuelto", estado.lower()))
    plan_abrir_antes = len(plan.abrir)
    for p in prs:
        if p.get("borrador") or ahora - p.get("actualizado", p["creado"]) > MAX_INACTIVO_PR:
            continue
        motivos = []
        if p.get("ci") == "rojo":
            motivos.append("CI en rojo")
        if p.get("revision") == "CHANGES_REQUESTED":
            motivos.append("cambios pedidos")
        sin_review = not p.get("reviews") and p.get("revision") != "APPROVED"
        if motivos:
            vence = ahora
        elif sin_review and ahora - p["creado"] > espera:
            motivos.append(f"lleva {_hace(ahora - p['creado'])} sin revisión")
            vence = p["creado"] + espera
        else:
            continue
        plan.abrir.append(Deteccion(
            "pr", f"{p['repo']}#{p['numero']}", f"PR {p['repo'].split('/')[-1]}#{p['numero']} «{p['titulo']}»",
            ", ".join(motivos) + ".", vence,
            {"repo": p["repo"], "numero": p["numero"], "url": p.get("url") or ""}))
    # Sigue abierto pero ya no está parado (review, CI en verde): su lazo se cierra.
    parados = {d.clave for d in plan.abrir[plan_abrir_antes:]}
    for lazo in cerrar_si_sigue:
        if lazo.clave not in parados:
            plan.cerrar.append(Cierre(lazo.id, "resuelto", "ya no está parado"))
    return plan


# --- manuales -------------------------------------------------------------------


def clave_manual(titulo: str) -> str:
    plano = unicodedata.normalize("NFKD", titulo or "")
    plano = "".join(c for c in plano if not unicodedata.combining(c)).casefold()
    return "-".join(re.findall(r"[a-z0-9]+", plano))[:120]


def vence_de_texto(texto: str) -> datetime | None:
    """`YYYY-MM-DD` (desde las 00:00 de ese día) o `YYYY-MM-DDTHH:MM` de Madrid."""
    texto = (texto or "").strip()
    if not texto:
        return None
    try:
        momento = datetime.fromisoformat(texto)
    except ValueError:
        raise LazoError("vence_en es YYYY-MM-DD o YYYY-MM-DDTHH:MM de Madrid") from None
    return momento.replace(tzinfo=ZONA) if momento.tzinfo is None else momento


_MES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre",
        "octubre", "noviembre", "diciembre")
# Las cuentas como las dice la persona.
_CUENTAS = {"gmail": "Gmail"}


def _dia_mes(cuando: datetime) -> str:
    """«2 de diciembre a las 00:28», en hora de Madrid."""
    local = cuando.astimezone(ZONA)
    return f"{local.day} de {_MES[local.month - 1]} a las {local:%H:%M}"


def _hace(delta) -> str:
    """«74 h» o, pasadas 48 h, «3 días»."""
    horas = int(delta.total_seconds() // 3600)
    return f"{horas} h" if horas < 48 else f"{horas // 24} días"
