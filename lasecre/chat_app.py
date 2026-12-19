"""El chat de la app Secre (Ola 1): diario compartido, bus en vivo y «Deshacer».

Tres piezas, sin red y solo con la biblioteca estándar; el servidor
(`scripts/secre-enlace-t3`) las une a HTTP:

- `DiarioChat`: `<raiz>/chat.sqlite3` (0600, WAL). Cada evento persistido
  lleva un `seq` entero que solo crece: es el cursor con el que el iPhone
  reanuda el SSE (`desde=seq`) y pagina hacia atrás (`antes=seq`). Lo que
  escribe la persona es idempotente por `uid` (los reintentos del 4G no duplican).
  Se guardan 30 días (`podar`).
- `BrokerSSE`: reparto en memoria, entre hilos, de lo que no se persiste
  (`delta`, `secreto`, `estado`) y de lo persistido recién escrito. Guarda el
  texto parcial del turno en curso para que un iPhone que reconecta a media
  respuesta reciba un `snapshot` y no pierda nada. Del navegador
  (`lasecre.tareas_navegador`) recuerda la última versión de cada `tarea`,
  sus últimos `paso` y su último `fotograma` vigente (`estados`), que el SSE
  reenvía al conectar.
- `ColaDeshacer`: la red de seguridad del aprobar de un toque sin Face ID. Lo
  irreversible aprobado espera 10 s antes de ejecutarse; en esa ventana,
  «Deshacer» lo cancela. Lo reversible y los rechazos van al momento.

Regla de seguridad: ni el valor de un secreto ni el token de una cajita
(`lasecre.cajita`) llegan nunca a `chat.sqlite3`. Un payload con una clave
`token` o `valor` se rechaza (`SecretoEnDiario`); los textos pasan por
`tapar_tokens`. El token de una cajita solo viaja por el bus en memoria.
"""

from __future__ import annotations

import json
import os
import queue
import re
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from lasecre.util.fs import cerrojo

FICHERO = "chat.sqlite3"
DIAS_RETENCION = 30
TIPOS_SALIDA = ("final", "tarjeta", "secreto_estado", "aviso", "sistema")
TIPOS_VIVOS = ("delta", "final", "tarjeta", "secreto", "estado", "aviso", "tarea", "paso",
               "fotograma")
# Del navegador: cuántas tareas y pasos por tarea se recuerdan, y cuánto vale un fotograma
# (lo mismo que su `url`, `tareas_navegador.CADUCA_FOTOGRAMA_S`).
TAREAS_RECORDADAS = 10
PASOS_RECORDADOS = 30
FOTOGRAMA_VIGENTE_S = 60.0
# Lo único que se apunta del estado de una cajita: nunca su token ni un valor.
CAMPOS_SECRETO_ESTADO = ("cajita_id", "estado", "etiqueta", "destino")
CLAVES_PROHIBIDAS = frozenset({"token", "valor"})
DECISIONES = ("aprobar", "rechazar")
VENTANA_DESHACER_S = 10.0
# La ruta del webhook local por la que el servidor despierta al gateway.
RUTA_WEBHOOK = "chat-app"
MAX_TEXTO = 8000
_MODO_DIR = 0o700
_MODO_FICHERO = 0o600

# Un token de cajita (`secrets.token_urlsafe(32)`), suelto o en su ruta.
_TOKEN_SUELTO = re.compile(r"(?<![A-Za-z0-9_-])[A-Za-z0-9_-]{43}(?![A-Za-z0-9_-])")
_RUTA_TOKEN = re.compile(r"/(s|api/secretos)/[A-Za-z0-9_-]+")

_ESQUEMA = """
CREATE TABLE IF NOT EXISTS eventos (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    uid TEXT UNIQUE,
    tipo TEXT NOT NULL,
    autor TEXT NOT NULL,
    texto TEXT NOT NULL DEFAULT '',
    payload TEXT NOT NULL DEFAULT '{}',
    creado TEXT NOT NULL,
    entregado TEXT
);
CREATE INDEX IF NOT EXISTS eventos_creado ON eventos (creado);
"""


class SecretoEnDiario(ValueError):
    """Se intentó guardar un token o un valor en el diario. No cita lo recibido."""


def _ahora(ahora: datetime | None) -> datetime:
    return (ahora or datetime.now(timezone.utc)).astimezone(timezone.utc)


def _iso(momento: datetime) -> str:
    return momento.astimezone(timezone.utc).isoformat(timespec="microseconds")


def tapar_tokens(texto: str) -> str:
    """El texto sin ningún token de cajita (en su ruta o suelto)."""
    texto = _RUTA_TOKEN.sub(lambda m: f"/{m.group(1)}/<oculto>", texto or "")
    return _TOKEN_SUELTO.sub("<oculto>", texto)


def _sanear(valor: Any) -> Any:
    """Copia del payload con los textos tapados. Lanza si lleva `token`/`valor`."""
    if isinstance(valor, dict):
        if CLAVES_PROHIBIDAS & {str(k).lower() for k in valor}:
            raise SecretoEnDiario("un token o un valor de secreto no va al diario del chat")
        return {str(k): _sanear(v) for k, v in valor.items()}
    if isinstance(valor, (list, tuple)):
        return [_sanear(v) for v in valor]
    if isinstance(valor, str):
        return tapar_tokens(valor)
    return valor


# --- el diario ------------------------------------------------------------------------


class DiarioChat:
    """`chat.sqlite3`: una conexión por operación (el servidor atiende en hilos)."""

    def __init__(self, raiz: Path | str, *, dias_retencion: int = DIAS_RETENCION) -> None:
        self.raiz = Path(raiz)
        self.ruta = self.raiz / FICHERO
        self.dias_retencion = dias_retencion
        self._cerrojo = threading.Lock()
        self._listo = False

    def _conectar(self) -> sqlite3.Connection:
        if not self._listo:
            self.raiz.mkdir(parents=True, exist_ok=True, mode=_MODO_DIR)
            if not self.ruta.exists():
                os.close(os.open(self.ruta, os.O_CREAT | os.O_RDWR, _MODO_FICHERO))
            os.chmod(self.ruta, _MODO_FICHERO)
        db = sqlite3.connect(self.ruta, timeout=10, isolation_level=None)
        db.row_factory = sqlite3.Row
        if not self._listo:
            # Al estrenar el diario, dos conexiones no pueden cambiar a WAL a la vez.
            # SQLite puede devolver SQLITE_BUSY incluso con busy_timeout.
            try:
                with cerrojo(self.raiz / "chat-inicio.lock"):
                    db.execute("PRAGMA journal_mode=WAL")
                    db.executescript(_ESQUEMA)
                self._listo = True
            except Exception:
                db.close()
                raise
        return db

    def _una(self, db: sqlite3.Connection, donde: str, valores: tuple) -> dict | None:
        fila = db.execute(f"SELECT * FROM eventos WHERE {donde}", valores).fetchone()
        return None if fila is None else _como_dict(fila)

    # escribir ---------------------------------------------------------------

    def entrada(self, uid: str) -> dict | None:
        with self._cerrojo:
            db = self._conectar()
            try:
                return self._una(db, "uid = ? AND tipo = 'entrada'", (uid,))
            finally:
                db.close()

    def registrar_entrada(self, uid: str, texto: str, *, autor: str = "dueno", adjuntos=(),
                          ahora: datetime | None = None) -> tuple[dict, bool]:
        """Lo que escribe la persona. `(registro, es_nuevo)`; con un `uid` ya visto,
        el registro de entonces y `False`."""
        from lasecre.avisos import sin_codigos

        if not isinstance(uid, str) or not uid.strip():
            raise ValueError("la entrada lleva uid")
        limpio = tapar_tokens(sin_codigos(texto or ""))[:MAX_TEXTO]
        payload = json.dumps({"adjuntos": _sanear(list(adjuntos or ()))}, ensure_ascii=False)
        with self._cerrojo:
            db = self._conectar()
            try:
                cursor = db.execute(
                    "INSERT OR IGNORE INTO eventos (uid, tipo, autor, texto, payload, creado)"
                    " VALUES (?, 'entrada', ?, ?, ?, ?)",
                    (uid, autor, limpio, payload, _iso(_ahora(ahora))))
                nuevo = cursor.rowcount == 1
                return self._una(db, "uid = ?", (uid,)), nuevo
            finally:
                db.close()

    def registrar_salida(self, tipo: str, payload: dict, *, uid: str | None = None,
                         ahora: datetime | None = None) -> dict:
        """Lo que contesta la secre (o el sistema). Idempotente si lleva `uid`."""
        if tipo not in TIPOS_SALIDA:
            raise ValueError(f"tipo de salida desconocido: {str(tipo)[:20]!r}")
        if not isinstance(payload, dict):
            raise ValueError("el payload es un objeto")
        limpio = _sanear(payload)
        if tipo == "secreto_estado":
            limpio = {k: limpio[k] for k in CAMPOS_SECRETO_ESTADO if k in limpio}
        texto = limpio.get("texto") if isinstance(limpio.get("texto"), str) else ""
        with self._cerrojo:
            db = self._conectar()
            try:
                cursor = db.execute(
                    "INSERT OR IGNORE INTO eventos (uid, tipo, autor, texto, payload, creado)"
                    " VALUES (?, ?, 'secre', ?, ?, ?)",
                    (uid, tipo, texto[:MAX_TEXTO], json.dumps(limpio, ensure_ascii=False),
                     _iso(_ahora(ahora))))
                if uid is not None:
                    return self._una(db, "uid = ?", (uid,))
                return self._una(db, "seq = ?", (cursor.lastrowid,))
            finally:
                db.close()

    def marcar_entregado(self, uid: str, ahora: datetime | None = None) -> None:
        """El gateway ya se enteró de esta entrada."""
        with self._cerrojo:
            db = self._conectar()
            try:
                db.execute("UPDATE eventos SET entregado = ? WHERE uid = ? AND entregado IS NULL",
                           (_iso(_ahora(ahora)), uid))
            finally:
                db.close()

    def podar(self, ahora: datetime | None = None) -> int:
        """Borra lo de más de `dias_retencion` días. Devuelve cuántas filas."""
        limite = _iso(_ahora(ahora) - timedelta(days=self.dias_retencion))
        with self._cerrojo:
            db = self._conectar()
            try:
                return db.execute("DELETE FROM eventos WHERE creado < ?", (limite,)).rowcount
            finally:
                db.close()

    # leer -------------------------------------------------------------------

    def _leer(self, consulta: str, valores: tuple) -> list[dict]:
        if not self.ruta.exists():
            return []
        db = self._conectar()
        try:
            return [_como_dict(f) for f in db.execute(consulta, valores).fetchall()]
        finally:
            db.close()

    def desde(self, seq: int, *, limite: int = 200) -> list[dict]:
        """Lo posterior a `seq`, en orden (reanudar el SSE)."""
        return self._leer("SELECT * FROM eventos WHERE seq > ? ORDER BY seq LIMIT ?",
                          (int(seq), _acotar(limite, 1000)))

    def sin_entregar(self, ahora: datetime, limite: int = 20) -> list[dict]:
        """Entradas de las últimas 24 horas que el gateway todavía no ha aceptado."""
        return self._leer("SELECT * FROM eventos WHERE tipo = 'entrada' AND entregado IS NULL "
                          "AND creado >= ? ORDER BY seq LIMIT ?",
                          (_iso(ahora - timedelta(days=1)), _acotar(limite, 100)))

    def historial(self, *, antes: int | None = None, limite: int = 50) -> list[dict]:
        """Los `limite` anteriores a `antes` (o los últimos), en orden."""
        filas = self._leer("SELECT * FROM eventos WHERE seq < ? ORDER BY seq DESC LIMIT ?",
                           (int(antes) if antes is not None else 2 ** 62, _acotar(limite, 500)))
        return filas[::-1]

    def ultimo_seq(self) -> int:
        if not self.ruta.exists():
            return 0
        db = self._conectar()
        try:
            return int(db.execute("SELECT COALESCE(MAX(seq), 0) FROM eventos").fetchone()[0])
        finally:
            db.close()


def _acotar(limite, tope: int) -> int:
    try:
        return max(1, min(tope, int(limite)))
    except (TypeError, ValueError):
        return min(50, tope)


def _como_dict(fila: sqlite3.Row) -> dict:
    payload = json.loads(fila["payload"] or "{}")
    registro = {"seq": fila["seq"], "uid": fila["uid"], "tipo": fila["tipo"],
                "autor": fila["autor"], "texto": fila["texto"], "payload": payload,
                "creado": fila["creado"]}
    if fila["tipo"] == "entrada":
        registro["adjuntos"] = payload.get("adjuntos", [])
        registro["entregado"] = fila["entregado"] is not None
    return registro


# --- el bus en vivo ---------------------------------------------------------------------


class Suscripcion:
    """La cola de un cliente SSE. `cerrada`: el broker la soltó por lenta."""

    def __init__(self, tope: int) -> None:
        self._cola: queue.Queue = queue.Queue(maxsize=tope)
        self.cerrada = False

    def siguiente(self, timeout: float | None = None) -> tuple[str, dict] | None:
        try:
            return self._cola.get(timeout=timeout)
        except queue.Empty:
            return None


def admite_fotograma(tarea: dict) -> bool:
    return tarea.get("control", "naru") == "naru" and tarea.get("estado") == "trabajando" and tarea.get("fase_web") in (
        None, "consulta", "trabajando")


class BrokerSSE:
    """Reparto en memoria, entre hilos, de los eventos del chat."""

    def __init__(self, *, tope_cola: int = 1000, reloj: Callable[[], float] | None = None) -> None:
        import time

        self._cerrojo = threading.Lock()
        self._subs: list[Suscripcion] = []
        self._tope = tope_cola
        self._snapshot: dict | None = None
        self._reloj = reloj or time.monotonic
        self._tareas: dict[str, dict] = {}
        self._pasos: dict[str, list[dict]] = {}
        self._fotos: dict[str, tuple[dict, float]] = {}

    def suscribir(self) -> Suscripcion:
        sub = Suscripcion(self._tope)
        with self._cerrojo:
            self._subs.append(sub)
        return sub

    def suscribir_con_snapshot(self) -> tuple[Suscripcion, dict | None]:
        """Suscribe y lee el snapshot bajo el mismo cerrojo: lo publicado antes
        va solo en el snapshot y lo de después, solo en la cola. Con
        `suscribir()` y `snapshot()` por separado, un delta en el hueco iba a
        los dos y el iPhone lo escribía dos veces."""
        sub = Suscripcion(self._tope)
        with self._cerrojo:
            self._subs.append(sub)
            return sub, dict(self._snapshot) if self._snapshot else None

    def cancelar(self, sub: Suscripcion) -> None:
        with self._cerrojo:
            if sub in self._subs:
                self._subs.remove(sub)

    def suscriptores(self) -> int:
        with self._cerrojo:
            return len(self._subs)

    def snapshot(self) -> dict | None:
        """El texto parcial del turno en curso, o None si no hay turno."""
        with self._cerrojo:
            return dict(self._snapshot) if self._snapshot else None

    # el navegador -----------------------------------------------------------------

    def tareas(self) -> list[dict]:
        """La última versión de las tareas recordadas, de la más vieja a la última."""
        with self._cerrojo:
            return [dict(t) for t in self._tareas.values()]

    def pasos(self, tarea_id: str) -> list[dict]:
        with self._cerrojo:
            return [dict(p) for p in self._pasos.get(tarea_id, [])]

    def estados(self) -> list[tuple[str, dict]]:
        """Lo que se reenvía al conectar: cada `tarea` y el `fotograma` vigente de cada una."""
        with self._cerrojo:
            ahora = self._reloj()
            salida: list[tuple[str, dict]] = []
            for ident, tarea in self._tareas.items():
                salida.append(("tarea", dict(tarea)))
                foto = self._fotos.get(ident)
                if foto is not None and ahora - foto[1] < FOTOGRAMA_VIGENTE_S:
                    salida.append(("fotograma", dict(foto[0])))
            return salida

    def _anotar_navegador(self, tipo: str, datos: dict) -> dict:
        """Recuerda tareas, pasos y fotogramas. Devuelve lo que se reparte: una
        `tarea` a medias (`{id, estado}` de un gateway que se reinició) completa
        la que había, para que la tarjeta conserve su título."""
        if tipo == "tarea" and isinstance(datos.get("id"), str):
            previa = self._tareas.pop(datos["id"], None) or {}
            datos = {**previa, **datos}
            if datos.get("estado") != "esperandote":
                datos.pop("cajita_id", None)
            if not admite_fotograma(datos):
                self._fotos.pop(datos["id"], None)
            self._tareas[datos["id"]] = dict(datos)
            while len(self._tareas) > TAREAS_RECORDADAS:
                viejo = next(iter(self._tareas))
                for tabla in (self._tareas, self._pasos, self._fotos):
                    tabla.pop(viejo, None)
        elif tipo == "paso" and isinstance(datos.get("tarea_id"), str):
            pasos = self._pasos.setdefault(datos["tarea_id"], [])
            if pasos and pasos[-1].get("n") == datos.get("n"):
                pasos[-1] = dict(datos)
            else:
                pasos.append(dict(datos))
                del pasos[:-PASOS_RECORDADOS]
        elif tipo == "fotograma" and isinstance(datos.get("tarea_id"), str):
            self._fotos[datos["tarea_id"]] = (dict(datos), self._reloj())
        return datos

    def publicar(self, tipo: str, datos: dict) -> int:
        """Reparte `(tipo, datos)` a todos. Devuelve a cuántos llegó."""
        with self._cerrojo:
            self._anotar_snapshot(tipo, datos)
            datos = self._anotar_navegador(tipo, datos)
            entregados = 0
            for sub in list(self._subs):
                try:
                    sub._cola.put_nowait((tipo, datos))
                    entregados += 1
                except queue.Full:  # un cliente que no lee no frena a los demás
                    sub.cerrada = True
                    self._subs.remove(sub)
            return entregados

    def _anotar_snapshot(self, tipo: str, datos: dict) -> None:
        """El texto entero del segmento en curso. Un delta con `completo` lo
        sustituye (Hermes reescribe el borrador); uno sin él, el de antes,
        suma su `texto`."""
        turno = str(datos.get("turno") or "")
        segmento = str(datos.get("segmento") or "")
        if tipo == "delta":
            previo = self._snapshot
            if previo is None or previo["turno"] != turno \
                    or str(previo.get("segmento") or "") != segmento:
                self._snapshot = {"turno": turno, "texto": ""}
                if segmento:
                    self._snapshot.update(n=datos.get("n"), segmento=segmento)
            if isinstance(datos.get("completo"), str):
                self._snapshot["texto"] = datos["completo"]
            else:
                self._snapshot["texto"] += str(datos.get("texto") or "")
        elif tipo == "final" and self._snapshot is not None:
            if segmento and self._snapshot.get("segmento"):
                if segmento == self._snapshot["segmento"]:
                    self._snapshot = None
            elif not turno or turno == self._snapshot["turno"]:
                self._snapshot = None


# --- deshacer -------------------------------------------------------------------------------


class ColaDeshacer:
    """Ejecuta las aprobaciones de un toque; lo irreversible, a los 10 s."""

    # Cuánto se recuerda una decisión ya cerrada (para contestar repetidas).
    RECUERDO = timedelta(hours=1)

    def __init__(self, ventana_segundos: float = VENTANA_DESHACER_S) -> None:
        self.ventana = timedelta(seconds=ventana_segundos)
        self._segundos = int(ventana_segundos) if float(ventana_segundos).is_integer() \
            else ventana_segundos
        self._cerrojo = threading.Lock()
        self._fichas: dict[str, dict] = {}

    def _vista(self, id_: str, ficha: dict, **extra) -> dict:
        vista = {"id": id_, "estado": ficha["estado"]}
        if ficha["estado"] == "pendiente_deshacer":
            vista.update(decision=ficha["decision"], deshacer_hasta=ficha["hasta"].isoformat(),
                         segundos=self._segundos)
        elif ficha["estado"] == "ejecutada":
            vista["decision"] = ficha["decision"]
            if isinstance(ficha.get("resultado"), str):
                vista["resultado"] = ficha["resultado"]
        elif ficha["estado"] == "fallida":
            vista["error"] = ficha["error"]
        return {**vista, **extra}

    def estado(self, id_aprobacion: str) -> dict | None:
        with self._cerrojo:
            ficha = self._fichas.get(id_aprobacion)
            return None if ficha is None else self._vista(id_aprobacion, ficha)

    def programar(self, id_aprobacion: str, decision: str, *, irreversible: bool,
                  ejecutar: Callable[[], Any], ahora: datetime | None = None) -> dict:
        if decision not in DECISIONES:
            raise ValueError("la decisión es aprobar o rechazar")
        ahora = _ahora(ahora)
        with self._cerrojo:
            ficha = self._fichas.get(id_aprobacion)
            if ficha is not None and ficha["estado"] in ("ejecutada", "ejecutando"):
                return {"id": id_aprobacion, "estado": "ejecutada",
                        "decision": ficha["decision"], "repetida": True}
            if ficha is not None and ficha["estado"] == "pendiente_deshacer" \
                    and decision == "aprobar":
                return self._vista(id_aprobacion, ficha, repetida=True)
            if irreversible and decision == "aprobar":
                ficha = {"estado": "pendiente_deshacer", "decision": decision,
                         "ejecutar": ejecutar, "hasta": ahora + self.ventana}
                self._fichas[id_aprobacion] = ficha
                return self._vista(id_aprobacion, ficha)
            # Al momento (un rechazo cancela de paso lo pendiente).
            self._fichas[id_aprobacion] = {"estado": "ejecutando", "decision": decision}
        try:
            resultado = ejecutar()
        except BaseException:
            with self._cerrojo:
                self._fichas.pop(id_aprobacion, None)
            raise
        with self._cerrojo:
            ficha = {"estado": "ejecutada", "decision": decision, "resultado": resultado,
                     "cerrada": ahora}
            self._fichas[id_aprobacion] = ficha
            return self._vista(id_aprobacion, ficha)

    def deshacer(self, id_aprobacion: str, *, ahora: datetime | None = None) -> dict:
        ahora = _ahora(ahora)
        with self._cerrojo:
            ficha = self._fichas.get(id_aprobacion)
            if ficha is None:
                return {"id": id_aprobacion, "estado": "desconocida"}
            if ficha["estado"] == "cancelada":
                return {"id": id_aprobacion, "estado": "cancelada"}
            if ficha["estado"] in ("ejecutada", "ejecutando"):
                return {"id": id_aprobacion, "estado": "ya_ejecutada"}
            if ficha["estado"] == "fallida":
                return self._vista(id_aprobacion, ficha)
            if ahora < ficha["hasta"]:
                self._fichas[id_aprobacion] = {"estado": "cancelada", "decision": ficha["decision"],
                                               "cerrada": ahora}
                return {"id": id_aprobacion, "estado": "cancelada"}
        # Llegó tarde: la ventana ya venció, así que se ejecuta ahora.
        self.flush(ahora)
        estado = self.estado(id_aprobacion) or {}
        if estado.get("estado") == "fallida":
            return estado
        return {"id": id_aprobacion, "estado": "ya_ejecutada"}

    def cancelar_pendientes(self, *, ahora: datetime | None = None) -> list[str]:
        """Parar una tarea: lo aprobado que esperaba su Deshacer ya no se
        ejecuta. Devuelve los ids cancelados."""
        ahora = _ahora(ahora)
        canceladas = []
        with self._cerrojo:
            for id_, ficha in list(self._fichas.items()):
                if ficha["estado"] == "pendiente_deshacer":
                    self._fichas[id_] = {"estado": "cancelada", "decision": ficha["decision"],
                                         "cerrada": ahora}
                    canceladas.append(id_)
        return canceladas

    def flush(self, ahora: datetime | None = None) -> list[str]:
        """Ejecuta lo vencido. Devuelve los ids que se ejecutaron bien."""
        ahora = _ahora(ahora)
        vencidas = []
        with self._cerrojo:
            for id_, ficha in list(self._fichas.items()):
                if ficha["estado"] == "pendiente_deshacer" and ahora >= ficha["hasta"]:
                    vencidas.append((id_, ficha))
                    self._fichas[id_] = {"estado": "ejecutando", "decision": ficha["decision"]}
                elif ficha.get("cerrada") and ahora - ficha["cerrada"] > self.RECUERDO:
                    del self._fichas[id_]
        hechas = []
        for id_, ficha in vencidas:
            try:
                resultado = ficha["ejecutar"]()
                nueva = {"estado": "ejecutada", "decision": ficha["decision"],
                         "resultado": resultado, "cerrada": ahora}
                hechas.append(id_)
            except Exception as fallo:  # noqa: BLE001 — se anota sin el mensaje
                nueva = {"estado": "fallida", "decision": ficha["decision"],
                         "error": type(fallo).__name__, "cerrada": ahora}
            with self._cerrojo:
                self._fichas[id_] = nueva
        return hechas

    def iniciar_temporizador(self, cada_s: float = 0.5) -> Callable[[], None]:
        """Un hilo daemon que hace `flush` cada `cada_s`. Devuelve cómo pararlo."""
        parar = threading.Event()

        def bucle() -> None:
            while not parar.wait(cada_s):
                try:
                    self.flush()
                except Exception:  # noqa: BLE001 — el temporizador sigue
                    pass

        threading.Thread(target=bucle, name="chat-deshacer", daemon=True).start()
        return parar.set


# --- el puente al enlace, desde fuera del gateway -------------------------------------


def secreto_del_perfil(perfil: Path | str) -> bytes | None:
    """El secreto de la ruta `chat-app` en `<perfil>/webhook_subscriptions.json`
    (el que firma `POST /interno/chat/evento`). None si no está."""
    try:
        rutas = json.loads((Path(perfil) / "webhook_subscriptions.json").read_text(
            encoding="utf-8"))
        valor = rutas[RUTA_WEBHOOK]["secret"]
        return valor.encode() if isinstance(valor, str) and valor else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def perfil_del_entorno() -> Path | None:
    """El perfil de Hermes: `HERMES_HOME` o la carpeta de `SECRETARIA_ENV_PERFIL`
    (el MCP solo recibe la segunda)."""
    casa = os.environ.get("HERMES_HOME")
    if casa:
        return Path(casa)
    env = os.environ.get("SECRETARIA_ENV_PERFIL")
    return Path(env).parent if env else None


def url_puente() -> str:
    puerto = os.environ.get("SECRE_PUERTO_ENLACE") or "8649"
    base = os.environ.get("SECRETARIA_PUENTE_APP") or f"http://127.0.0.1:{puerto}"
    return base.rstrip("/") + "/interno/chat/evento"


def publicar(tipo: str, datos: dict, *, url: str | None = None, secreto: bytes | None = None,
             timeout: float = 3.0) -> dict | None:
    """`POST /interno/chat/evento` firmado (HMAC-SHA256 de `<marca>.<cuerpo>`).
    La respuesta (`{"ok", "conectados"}`) o None si no hay secreto, no
    responde o lo rechaza. Ni el cuerpo ni el error salen de aquí: pueden
    llevar el token de una cajita."""
    import hashlib
    import hmac
    import time
    import urllib.request

    if secreto is None:
        perfil = perfil_del_entorno()
        secreto = secreto_del_perfil(perfil) if perfil is not None else None
    if not secreto:
        return None
    cuerpo = json.dumps({"tipo": tipo, "datos": datos}, ensure_ascii=False).encode()
    marca = str(int(time.time()))
    firma = hmac.new(secreto, marca.encode() + b"." + cuerpo, hashlib.sha256).hexdigest()
    peticion = urllib.request.Request(
        url or url_puente(), data=cuerpo, method="POST",
        headers={"Content-Type": "application/json", "X-Secre-Marca": marca,
                 "X-Secre-Firma": firma})
    try:
        with urllib.request.urlopen(peticion, timeout=timeout) as respuesta:
            leido = json.loads(respuesta.read() or b"{}")
    except Exception:  # noqa: BLE001 — el error podría citar el cuerpo
        return None
    return leido if isinstance(leido, dict) and leido.get("ok") else None
