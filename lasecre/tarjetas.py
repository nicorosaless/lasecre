"""Tarjetas: lo que la secre manda a Telegram que no es una respuesta.

Desde el 2026-11-24 (`docs/plan-secre-bark/plan.md`) Telegram es para hablar,
y solo quedan tres clases de tarjeta: `necesito` (una aprobación de la secre
o la pregunta de un hilo de T3, con botones), `caso` (una propuesta a las
fichas, con Aplicar, Descartar y Ver) e `informe` (el buenos días). Lo demás
es un evento a Bark (`lasecre.eventos`).

Una tarjeta tiene `clase` y `clave`. `comparar` dice qué hacer con ella:

| Situación | Acción |
|---|---|
| Clave nueva | `NUEVO`: mensaje nuevo |
| Misma clave, mismo texto | `IGUAL`: no se reenvía |
| Misma clave, texto distinto | `EDITAR`: se edita el mensaje que ya hay |

El `Libro` (`tarjetas.sqlite3` en la raíz de estado, modo WAL) guarda clave
→ message_id, clase, texto, fechas, estado y contexto. De ahí salen los
recordatorios de las `necesito` sin respuesta (`avisos.Repartidor.recordar`)
y el contexto cuando la persona responde citando una tarjeta. `Libro.cerrojo()`
(flock) rodea mirar-mandar-apuntar. Los botones guardan sus fichas en el
mismo fichero (`lasecre.botones`).

El texto guardado va sin códigos de verificación (`avisos.sin_codigos`,
AGENTS.md). Un texto con código no tiene huella fiable: su huella es
aleatoria, así que nunca es «igual».

Sin red ni Hermes aquí.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import secrets
import sqlite3
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable, Iterator, Sequence
from zoneinfo import ZoneInfo

from lasecre.util import fs
from lasecre.instancia import zona_local

ZONA = zona_local()
FICHERO_LIBRO = "tarjetas.sqlite3"

CLASES = ("necesito", "informe", "caso")

NUEVO, IGUAL, EDITAR = "nuevo", "igual", "editar"


@dataclass(frozen=True)
class Boton:
    """Un botón de URL o, con `datos`, de acción (`callback_data`
    «s:<acción>:<ficha>», `lasecre.botones`; fase 4)."""

    texto: str
    url: str = ""
    datos: str = ""


ESQUEMAS = ("http", "https", "tg")


def url_valida(url: str) -> bool:
    """Una URL que Telegram acepta en un botón: http, https o tg, con sitio."""
    from urllib.parse import urlsplit

    try:
        partes = urlsplit(url or "")
    except ValueError:
        return False
    return partes.scheme in ESQUEMAS and bool(partes.netloc) and len(url) <= 2048


def boton_de(texto: str) -> Boton:
    """`Texto=https://…` → `Boton` (la opción `--boton` de `secre-aviso`)."""
    nombre, igual, url = (texto or "").partition("=")
    if not igual or not nombre.strip() or not url.strip():
        raise ValueError(f"un botón es TEXTO=URL, no «{texto}»")
    if not url_valida(url.strip()):
        raise ValueError(f"la URL de un botón ha de ser http, https o tg, no «{url.strip()}»")
    return Boton(nombre.strip(), url.strip())


Botones = tuple  # tuple[Boton, ...] o tuple[tuple[Boton, ...], ...] (filas)


@dataclass(frozen=True)
class Tarjeta:
    """Una tarjeta. `cabecera` es su primera línea, una frase que dice qué
    pasa y qué tiene que hacer la persona (`render`). `cuerpo` son las
    líneas visibles, `detalle` lo plegado. `botones` es una lista de botones
    o de filas de botones. `origen` dice quién la manda (un agente, un cron).
    `etiqueta` cambia la de la clase cuando la clase tiene varias (el informe:
    «Buenos días» o «Resumen»)."""

    clase: str
    clave: str
    cabecera: str
    cuerpo: tuple[str, ...] = ()
    detalle: str = ""
    botones: Botones = ()
    origen: str = ""
    etiqueta: str = ""
    # Lo que cuenta la tarjeta (pregunta, aprobacion, resuelto…).
    veces: int = 1
    primera: datetime | None = None
    ultima: datetime | None = None
    estado: str = ""
    # Fase 4: lo que la secre necesita saber si la persona responde citando la
    # tarjeta (hilo de T3, petición pendiente…). Se guarda en el libro.
    contexto: dict = field(default_factory=dict, compare=False, hash=False)
    # Fase 5: el texto se enseña tal cual (solo escapado). Una aprobación
    # enseña lo que se aprueba: ni sus URLs pasan a botones, ni sus horas
    # pierden los segundos, ni sus `**` se vuelven negrita.
    literal: bool = False
    # Una línea que va al final, después del plegado (la aprobación de un
    # correo: «También puedes contestarme…» tras el borrador, no antes).
    pie: str = ""

    def __post_init__(self) -> None:
        if self.clase not in CLASES:
            raise ValueError(f"clase de tarjeta desconocida: {self.clase!r}")
        if not (self.clave or "").strip():
            raise ValueError("una tarjeta necesita clave")
        object.__setattr__(self, "cuerpo", tuple(self.cuerpo or ()))
        object.__setattr__(self, "botones", tuple(self.botones or ()))


# --- el libro ----------------------------------------------------------------------


def huella(texto: str, teclado: dict | None = None) -> str:
    """Huella de lo que se ve: el texto pintado y los botones."""
    from lasecre.avisos import sin_codigos

    if sin_codigos(texto or "") != (texto or ""):
        return "codigo:" + secrets.token_hex(16)
    botones = json.dumps(teclado or {}, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(f"{texto or ''}\x00{botones}".encode()).hexdigest()


@dataclass(frozen=True)
class Fila:
    clave: str
    clase: str
    destino: str
    message_id: str | None
    texto: str
    huella: str
    creada: datetime
    actualizada: datetime
    veces: int = 1
    estado: str = ""
    firma: str = ""
    partes: tuple = ()
    etiqueta: str = ""
    contexto: dict = field(default_factory=dict, compare=False, hash=False)


def comparar(fila: Fila | None, destino: str, texto: str, teclado: dict | None = None) -> str:
    """`NUEVO`, `IGUAL` o `EDITAR` para una tarjeta con este texto pintado y
    estos botones (fase 2; con `dedupe = false`, lo único que se decide).

    Una fila de otro chat o sin mensaje (no salió) cuenta como clave nueva.
    Sin red ni disco: solo compara.
    """
    if fila is None or not fila.message_id or fila.destino != destino:
        return NUEVO
    return IGUAL if fila.huella == huella(texto, teclado) else EDITAR


_ESQUEMA = """
CREATE TABLE IF NOT EXISTS tarjetas (
    clave TEXT PRIMARY KEY,
    clase TEXT NOT NULL,
    destino TEXT NOT NULL,
    message_id TEXT,
    texto TEXT NOT NULL,
    huella TEXT NOT NULL,
    creada TEXT NOT NULL,
    actualizada TEXT NOT NULL,
    veces INTEGER NOT NULL DEFAULT 1
)
"""
# Fase 3: columnas nuevas (un libro de la fase 2 las gana al abrirse) y los
# alias de las claves que apuntan a otra tarjeta (los correos fundidos).
_COLUMNAS = (("estado", "TEXT NOT NULL DEFAULT ''"), ("firma", "TEXT NOT NULL DEFAULT ''"),
             ("partes", "TEXT NOT NULL DEFAULT '[]'"), ("etiqueta", "TEXT NOT NULL DEFAULT ''"),
             ("contexto", "TEXT NOT NULL DEFAULT '{}'"))
_ALIAS = "CREATE TABLE IF NOT EXISTS alias (clave TEXT PRIMARY KEY, tarjeta TEXT NOT NULL)"
_CAMPOS = ("clave, clase, destino, message_id, texto, huella, creada, actualizada, veces,"
           " estado, firma, partes, etiqueta, contexto")


def _fila(crudo: Sequence) -> Fila:
    try:
        partes = tuple(tuple(p) for p in json.loads(crudo[11] or "[]"))
    except (ValueError, TypeError):
        partes = ()
    try:
        contexto = json.loads(crudo[13] or "{}")
    except (ValueError, TypeError):
        contexto = {}
    return Fila(*crudo[:6], creada=datetime.fromisoformat(crudo[6]),
                actualizada=datetime.fromisoformat(crudo[7]), veces=int(crudo[8]),
                estado=crudo[9] or "", firma=crudo[10] or "", partes=partes, etiqueta=crudo[12] or "",
                contexto=contexto if isinstance(contexto, dict) else {})


class Libro:
    """Clave → mensaje de Telegram, en `tarjetas.sqlite3` (0600, WAL)."""

    def __init__(self, raiz: Path | str) -> None:
        self.ruta = Path(raiz) / FICHERO_LIBRO

    def conexion(self):
        """La conexión al libro (con su esquema), para quien guarda sus propias
        tablas en el mismo fichero (`lasecre.botones`)."""
        return self._conexion()

    @contextlib.contextmanager
    def _conexion(self) -> Iterator[sqlite3.Connection]:
        self.ruta.parent.mkdir(parents=True, exist_ok=True)
        if not self.ruta.exists():
            # Nace 0600: SQLite da el mismo modo al -wal y al -shm.
            os.close(os.open(self.ruta, os.O_CREAT | os.O_WRONLY, 0o600))
        conexion = sqlite3.connect(self.ruta, timeout=10)
        try:
            conexion.execute("PRAGMA journal_mode=WAL")
            conexion.execute(_ESQUEMA)
            conexion.execute(_ALIAS)
            tiene = {c[1] for c in conexion.execute("PRAGMA table_info(tarjetas)")}
            for nombre, tipo in _COLUMNAS:
                if nombre not in tiene:
                    conexion.execute(f"ALTER TABLE tarjetas ADD COLUMN {nombre} {tipo}")
            with conexion:
                yield conexion
        finally:
            conexion.close()

    def cerrojo(self):
        """Un solo proceso a la vez entre leer el libro, mandar y apuntar.

        `flock` sobre `tarjetas.sqlite3.lock` (0600): vale entre procesos y
        entre hilos (cada uno abre su descriptor).
        """
        return fs.cerrojo(self.ruta.with_name(self.ruta.name + ".lock"))

    def buscar(self, clave: str) -> Fila | None:
        """La tarjeta de esa clave, o la de su alias (un correo fundido)."""
        with self._conexion() as conexion:
            crudo = conexion.execute(f"SELECT {_CAMPOS} FROM tarjetas WHERE clave = ?",
                                     (clave,)).fetchone()
            if crudo is None:
                alias = conexion.execute("SELECT tarjeta FROM alias WHERE clave = ?",
                                         (clave,)).fetchone()
                if alias:
                    crudo = conexion.execute(f"SELECT {_CAMPOS} FROM tarjetas WHERE clave = ?",
                                             (alias[0],)).fetchone()
        return _fila(crudo) if crudo else None

    def recientes(self, destino: str, desde: datetime) -> tuple[Fila, ...]:
        """Las tarjetas de ese chat tocadas desde `desde`."""
        with self._conexion() as conexion:
            crudos = conexion.execute(
                f"SELECT {_CAMPOS} FROM tarjetas WHERE destino = ? ORDER BY actualizada",
                (destino,)).fetchall()
        filas_ = (_fila(c) for c in crudos)
        return tuple(f for f in filas_ if f.actualizada >= desde)

    def pendientes(self, clase: str, desde: datetime) -> tuple[Fila, ...]:
        """Las de esa clase tocadas desde `desde` que no están resueltas."""
        with self._conexion() as conexion:
            crudos = conexion.execute(f"SELECT {_CAMPOS} FROM tarjetas WHERE clase = ?",
                                      (clase,)).fetchall()
        filas_ = (_fila(c) for c in crudos)
        return tuple(f for f in filas_ if f.actualizada >= desde and f.estado != "resuelto")

    def por_mensaje(self, message_id: str, chat: str = "") -> Fila | None:
        """La tarjeta que es ese mensaje de Telegram (La persona responde citándola).
        Con `chat`, solo las de ese chat (o las del chat de casa, `telegram`)."""
        with self._conexion() as conexion:
            crudos = conexion.execute(f"SELECT {_CAMPOS} FROM tarjetas WHERE message_id = ?"
                                      " ORDER BY actualizada DESC", (str(message_id),)).fetchall()
        for crudo in crudos:
            fila = _fila(crudo)
            partes = fila.destino.split(":")
            if not chat or len(partes) < 2 or not partes[1] or partes[1] == str(chat):
                return fila
        return None

    def marcar(self, clave: str, texto: str, estado: str, ahora: datetime,
               contexto: dict | None = None) -> None:
        """La tarjeta ya editada a mano (un botón pulsado): texto sin botones,
        estado nuevo y, si se da, contexto nuevo."""
        from lasecre.avisos import sin_codigos

        with self._conexion() as conexion:
            conexion.execute(
                "UPDATE tarjetas SET texto = ?, huella = ?, estado = ?, actualizada = ?,"
                " contexto = COALESCE(?, contexto) WHERE clave = ?",
                (sin_codigos(texto), huella(texto, None), estado, ahora.isoformat(),
                 None if contexto is None else json.dumps(contexto, ensure_ascii=False), clave))

    def resolver(self, clave: str) -> None:
        """La tarjeta ya no pide nada (una aprobación contestada)."""
        with self._conexion() as conexion:
            conexion.execute("UPDATE tarjetas SET estado = 'resuelto' WHERE clave = ?", (clave,))

    def quitar(self, clave: str) -> None:
        """Olvida la tarjeta de esa clave (el panel, al quitarlo del chat)."""
        with self._conexion() as conexion:
            conexion.execute("DELETE FROM tarjetas WHERE clave = ?", (clave,))
            conexion.execute("DELETE FROM alias WHERE tarjeta = ?", (clave,))

    def alias(self, clave: str, tarjeta: str) -> None:
        """`clave` pasa a ser la tarjeta `tarjeta` (un correo fundido)."""
        if clave == tarjeta:
            return
        with self._conexion() as conexion:
            conexion.execute("INSERT INTO alias (clave, tarjeta) VALUES (?, ?) ON CONFLICT(clave)"
                             " DO UPDATE SET tarjeta = excluded.tarjeta", (clave, tarjeta))

    def anotar(self, clave: str, clase: str, destino: str, message_id: str | None,
               texto: str, ahora: datetime, teclado: dict | None = None) -> None:
        """Apunta lo que ha salido (o lo que se ha editado) con esa clave."""
        from lasecre.avisos import sin_codigos

        cuando = ahora.isoformat()
        with self._conexion() as conexion:
            conexion.execute(
                "INSERT INTO tarjetas (clave, clase, destino, message_id, texto, huella, creada,"
                " actualizada) VALUES (?, ?, ?, ?, ?, ?, ?, ?)"
                " ON CONFLICT(clave) DO UPDATE SET clase = excluded.clase,"
                " destino = excluded.destino, message_id = excluded.message_id,"
                " texto = excluded.texto, huella = excluded.huella,"
                " actualizada = excluded.actualizada, veces = tarjetas.veces + 1",
                (clave, clase, destino, None if message_id in (None, "") else str(message_id),
                 sin_codigos(texto), huella(texto, teclado), cuando, cuando))

    def poner(self, clave: str, clase: str, destino: str, message_id: str | None, texto: str,
              ahora: datetime, teclado: dict | None = None, *, veces: int = 1,
              creada: datetime | None = None, estado: str = "", firma: str = "",
              partes: Sequence = (), etiqueta: str = "",
              contexto: dict | None = None) -> None:
        """Deja la fila tal cual (fase 3): lo decide `decidir`, aquí no se suma."""
        from lasecre.avisos import sin_codigos

        with self._conexion() as conexion:
            conexion.execute(
                f"INSERT OR REPLACE INTO tarjetas ({_CAMPOS})"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (clave, clase, destino, None if message_id in (None, "") else str(message_id),
                 sin_codigos(texto), huella(texto, teclado), (creada or ahora).isoformat(),
                 ahora.isoformat(), int(veces), estado, firma,
                 json.dumps([list(p) for p in partes], ensure_ascii=False), etiqueta,
                 json.dumps(contexto or {}, ensure_ascii=False)))


def filas(botones: Sequence, por_fila: int = 3) -> list[list[Boton]]:
    """Normaliza `botones` a filas: una lista plana se parte de `por_fila` en
    `por_fila`; una lista de filas se respeta."""
    if not botones:
        return []
    if all(isinstance(b, Boton) for b in botones):
        lista = list(botones)
        return [lista[i:i + por_fila] for i in range(0, len(lista), por_fila)]
    resultado: list[list[Boton]] = []
    for fila in botones:
        if isinstance(fila, Boton):
            resultado.append([fila])
        else:
            resultado.append([b for b in fila if isinstance(b, Boton)])
    return [f for f in resultado if f]


__all__ = ["Boton", "CLASES", "EDITAR", "FICHERO_LIBRO", "Fila", "IGUAL", "Libro", "NUEVO",
           "Tarjeta", "boton_de", "comparar", "filas", "huella", "url_valida"]
