"""Lo que la secre cambia de la app, contado y con «Deshacer» (contrato de la app §3).

Cada vez que la secre cambia algo de la app (una regla de avisos, el silencio,
un vigilante, un filtro, un plazo, el tema de un aviso…), por su cuenta o
porque se lo pidieron hablando, el cambio pasa por `Cambios.registrar`:

- se guarda en `<raiz>/cambios.sqlite3` (0600, WAL) con su **inversa**, que
  son datos y no código (`{"op": "silencio", "hasta": null}`);
- el SSE del chat (`scripts/secre-enlace-t3`) lo manda a la app como evento
  `cambio`, sin `id:`; un cambio que la app no llega a ver no se repite;
- se apunta también en `naru-cambios.json` (`bandeja_avisos.avisar_cambio`),
  para que la app vieja recargue aunque no sepa de `cambio`.

Deshacer (`Cambios.deshacer`) aplica la inversa una sola vez:

- con el botón (`POST /api/cambios/<id>/deshacer`), hasta `caduca`
  (`VENTANA_BOTON`, 10 s por defecto);
- hablando («deshaz lo último», la herramienta de la secre), durante
  `VENTANA_HABLANDO` (24 h). Eso también es un cambio y también se cuenta.

Idempotente por `uid`: el mismo `uid` dos veces, un solo deshacer y la misma
respuesta. Lo que hace la persona desde la app no se cuenta (ya lo ha visto),
y nunca entran entregas, envíos ni borrados de fuera: esos piden aprobación
antes y no se deshacen después (un cambio así va con `deshacer: false`).

Las operaciones de deshacer se registran por nombre (`registrar_operacion`):
el núcleo trae las suyas y un módulo puede añadir las de lo que gestiona.

Solo biblioteca estándar; sin red.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import secrets
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Iterator

FICHERO = "cambios.sqlite3"
VENTANA_BOTON = timedelta(seconds=10)
VENTANA_HABLANDO = timedelta(hours=24)
# Lo que la app recarga al recibir el `cambio` (contrato §3).
QUES = ("avisos", "plazos", "filtros", "pastillas", "silencio", "ajustes")
MAX_TEXTO = 300
_UID = re.compile(r"\A[0-9A-Za-z-]{8,64}\Z")
_ID = re.compile(r"\Ac_[0-9a-f]{8}\Z")

_ESQUEMA = """
CREATE TABLE IF NOT EXISTS cambios (
    n INTEGER PRIMARY KEY AUTOINCREMENT,
    id TEXT NOT NULL UNIQUE,
    que TEXT NOT NULL,
    texto TEXT NOT NULL,
    inversa TEXT,
    origen TEXT NOT NULL,
    creado TEXT NOT NULL,
    caduca TEXT NOT NULL,
    deshecho TEXT
);
CREATE TABLE IF NOT EXISTS deshechos (
    uid TEXT PRIMARY KEY,
    cambio TEXT NOT NULL,
    respuesta TEXT NOT NULL
);
"""


class CambioInvalido(ValueError):
    """El cambio no se puede apuntar (qué, texto o inversa mal)."""


class NoSePuedeDeshacer(Exception):
    """Ya caducó, ya se deshizo o no tiene vuelta atrás (409)."""


@dataclass(frozen=True)
class Cambio:
    n: int
    id: str
    que: str
    texto: str
    inversa: dict | None
    origen: str
    creado: datetime
    caduca: datetime
    deshecho: datetime | None = None

    @property
    def deshacible(self) -> bool:
        return self.inversa is not None and self.deshecho is None

    def como_sse(self) -> dict:
        """Los datos del evento `cambio` del SSE."""
        return {"id": self.id, "que": self.que, "texto": self.texto,
                "deshacer": self.inversa is not None,
                "caduca": self.caduca.replace(microsecond=0).isoformat()}


# --- operaciones de deshacer ---------------------------------------------------------

Operacion = Callable[[Path, dict], None]
_OPERACIONES: dict[str, Operacion] = {}


def registrar_operacion(nombre: str, aplicar: Operacion) -> None:
    """Añade cómo se aplica una inversa `{"op": nombre, …}`. Tiene que ser
    idempotente: aplicarla dos veces deja lo mismo que una."""
    _OPERACIONES[nombre] = aplicar


def operaciones() -> frozenset[str]:
    return frozenset(_OPERACIONES)


def _op_silencio(raiz: Path, datos: dict) -> None:
    from lasecre import silencio

    hasta = datos.get("hasta")
    momento = datetime.fromisoformat(hasta) if isinstance(hasta, str) and hasta else None
    if momento is not None and momento <= datetime.now(timezone.utc):
        momento = None  # lo que había ya habría acabado
    silencio.poner(raiz, momento)


def _regla(datos: dict):
    from lasecre import reglas_avisos

    return reglas_avisos.Regla.desde_dict(datos.get("regla") or {})


def _op_quitar_regla(raiz: Path, datos: dict) -> None:
    from lasecre import bandeja_avisos

    bandeja_avisos._quitar_regla(_regla(datos))


def _op_poner_regla(raiz: Path, datos: dict) -> None:
    from lasecre import reglas_avisos

    regla = _regla(datos)
    if regla not in reglas_avisos.leer():
        reglas_avisos.anadir(regla)


def _op_aviso_deshacer(raiz: Path, datos: dict) -> None:
    from lasecre import bandeja_avisos

    with contextlib.suppress(KeyError):
        bandeja_avisos.actuar(raiz, str(datos["aviso"]), "deshacer", origen="secre")


def _op_anotar(raiz: Path, datos: dict) -> None:
    from lasecre import eventos

    eventos.Libro(raiz).anotar(str(datos["aviso"]), **dict(datos.get("campos") or {}))


def _op_filtros(raiz: Path, datos: dict) -> None:
    from lasecre import bandeja_avisos

    bandeja_avisos.guardar_filtros(raiz, datos["antes"])


def _op_plazo_manual(raiz: Path, datos: dict) -> None:
    from lasecre import plazos_app

    plazos_app.restaurar_manual(raiz, str(datos["id"]), datos.get("antes"))


def _op_ocultar_plazo(raiz: Path, datos: dict) -> None:
    from lasecre import plazos_app

    plazos_app.ocultar_plazo(raiz, str(datos["id"]), bool(datos["ocultar"]))


for _nombre, _aplicar in (("silencio", _op_silencio), ("quitar_regla", _op_quitar_regla),
                          ("poner_regla", _op_poner_regla), ("aviso_deshacer", _op_aviso_deshacer),
                          ("anotar", _op_anotar), ("filtros", _op_filtros),
                          ("plazo_manual", _op_plazo_manual), ("ocultar_plazo", _op_ocultar_plazo)):
    registrar_operacion(_nombre, _aplicar)


# --- el registro ---------------------------------------------------------------------

def _iso(momento: datetime) -> str:
    return momento.astimezone(timezone.utc).isoformat()


def _fecha(texto: str | None) -> datetime | None:
    return datetime.fromisoformat(texto) if texto else None


def _de_fila(fila: tuple) -> Cambio:
    n, id_, que, texto, inversa, origen, creado, caduca, deshecho = fila
    return Cambio(n=n, id=id_, que=que, texto=texto, inversa=json.loads(inversa) if inversa else None,
                  origen=origen, creado=_fecha(creado), caduca=_fecha(caduca),
                  deshecho=_fecha(deshecho))


_COLUMNAS = "n, id, que, texto, inversa, origen, creado, caduca, deshecho"


class Cambios:
    def __init__(self, raiz: Path | str, reloj: Callable[[], datetime] | None = None) -> None:
        self.raiz = Path(raiz)
        self.reloj = reloj or (lambda: datetime.now(timezone.utc))

    @contextlib.contextmanager
    def _db(self) -> Iterator[sqlite3.Connection]:
        self.raiz.mkdir(parents=True, exist_ok=True)
        ruta = self.raiz / FICHERO
        nuevo = not ruta.exists()
        db = sqlite3.connect(ruta, timeout=10, isolation_level=None)
        try:
            if nuevo:
                os.chmod(ruta, 0o600)
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(_ESQUEMA)
            yield db
        finally:
            db.close()

    def registrar(self, que: str, texto: str, inversa: dict | None = None, *,
                  origen: str = "secre", ventana: timedelta = VENTANA_BOTON,
                  ahora: datetime | None = None) -> Cambio:
        """Apunta el cambio y avisa a la app. `inversa` None: no se puede
        deshacer (la app no enseña el botón)."""
        if que not in QUES:
            raise CambioInvalido(f"«que» es {', '.join(QUES)}")
        texto = " ".join(str(texto or "").split())[:MAX_TEXTO]
        if not texto:
            raise CambioInvalido("un cambio se cuenta con una frase")
        if inversa is not None and inversa.get("op") not in _OPERACIONES:
            raise CambioInvalido(f"no sé deshacer «{inversa.get('op')}»")
        ahora = ahora or self.reloj()
        id_ = f"c_{secrets.token_hex(4)}"
        with self._db() as db:
            cursor = db.execute(
                "INSERT INTO cambios (id, que, texto, inversa, origen, creado, caduca, deshecho) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, NULL)",
                (id_, que, texto, json.dumps(inversa, ensure_ascii=False) if inversa else None,
                 origen, _iso(ahora), _iso(ahora + ventana)))
            n = cursor.lastrowid
        from lasecre import bandeja_avisos

        bandeja_avisos.avisar_cambio(self.raiz, que)
        return Cambio(n=n, id=id_, que=que, texto=texto, inversa=inversa, origen=origen,
                      creado=ahora.astimezone(timezone.utc),
                      caduca=(ahora + ventana).astimezone(timezone.utc))

    def buscar(self, id_: str) -> Cambio | None:
        with self._db() as db:
            fila = db.execute(f"SELECT {_COLUMNAS} FROM cambios WHERE id = ?", (id_,)).fetchone()
        return _de_fila(fila) if fila else None

    def ultimo_n(self) -> int:
        if not (self.raiz / FICHERO).exists():
            return 0
        with self._db() as db:
            return int(db.execute("SELECT COALESCE(MAX(n), 0) FROM cambios").fetchone()[0])

    def desde(self, n: int, limite: int = 50) -> list[Cambio]:
        """Los cambios posteriores a `n`, del más viejo al más nuevo."""
        if not (self.raiz / FICHERO).exists():
            return []
        with self._db() as db:
            filas = db.execute(f"SELECT {_COLUMNAS} FROM cambios WHERE n > ? ORDER BY n LIMIT ?",
                               (int(n), int(limite))).fetchall()
        return [_de_fila(f) for f in filas]

    def recientes(self, limite: int = 10) -> list[Cambio]:
        with self._db() as db:
            filas = db.execute(f"SELECT {_COLUMNAS} FROM cambios ORDER BY n DESC LIMIT ?",
                               (int(limite),)).fetchall()
        return [_de_fila(f) for f in filas]

    def ultimo_deshacible(self, ahora: datetime | None = None) -> Cambio | None:
        """El último cambio que aún se puede deshacer hablando."""
        ahora = ahora or self.reloj()
        desde = _iso(ahora - VENTANA_HABLANDO)
        with self._db() as db:
            fila = db.execute(
                f"SELECT {_COLUMNAS} FROM cambios WHERE inversa IS NOT NULL AND deshecho IS NULL "
                "AND creado >= ? ORDER BY n DESC LIMIT 1", (desde,)).fetchone()
        return _de_fila(fila) if fila else None

    def deshacer(self, id_: str, *, uid: str | None = None, hablando: bool = False,
                 ahora: datetime | None = None) -> dict:
        """Aplica la inversa. `KeyError` si no existe; `NoSePuedeDeshacer` si ya
        caducó, ya se deshizo o no tiene vuelta atrás. Con el mismo `uid`, la
        misma respuesta sin volver a hacer nada."""
        if uid is not None and not _UID.match(uid):
            raise CambioInvalido("«uid» no válido")
        if not _ID.match(str(id_ or "")):
            raise KeyError(id_)
        ahora = ahora or self.reloj()
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                if uid is not None:
                    previa = db.execute("SELECT respuesta FROM deshechos WHERE uid = ?",
                                        (uid,)).fetchone()
                    if previa is not None:
                        db.execute("COMMIT")
                        return {**json.loads(previa[0]), "repetida": True}
                fila = db.execute(f"SELECT {_COLUMNAS} FROM cambios WHERE id = ?", (id_,)).fetchone()
                if fila is None:
                    raise KeyError(id_)
                cambio = _de_fila(fila)
                if cambio.inversa is None:
                    raise NoSePuedeDeshacer("Esto no se puede deshacer.")
                if cambio.deshecho is not None:
                    raise NoSePuedeDeshacer("Ya lo había deshecho.")
                limite = cambio.creado + VENTANA_HABLANDO if hablando else cambio.caduca
                if ahora > limite:
                    raise NoSePuedeDeshacer("Ya no se puede deshacer.")
                _OPERACIONES[cambio.inversa["op"]](self.raiz, cambio.inversa)
                respuesta = {"ok": True, "id": cambio.id, "texto": "Lo he dejado como estaba."}
                db.execute("UPDATE cambios SET deshecho = ? WHERE id = ?", (_iso(ahora), cambio.id))
                if uid is not None:
                    db.execute("INSERT INTO deshechos VALUES (?, ?, ?)",
                               (uid, cambio.id, json.dumps(respuesta, ensure_ascii=False)))
                db.execute("COMMIT")
            except BaseException:
                with contextlib.suppress(sqlite3.Error):
                    db.execute("ROLLBACK")
                raise
        from lasecre import bandeja_avisos

        bandeja_avisos.avisar_cambio(self.raiz, cambio.que)
        if hablando:
            # Deshacer hablando también es un cambio: la app lo cuenta, sin botón.
            self.registrar(cambio.que, f"He deshecho esto: {cambio.texto}", None,
                           origen="secre", ahora=ahora)
        return {**respuesta, "repetida": False}


def contar(raiz: Path | str, que: str, texto: str, inversa: dict | None = None) -> dict | None:
    """`Cambios(raiz).registrar` para quien ya ha hecho el cambio: si apuntarlo
    falla, el cambio se queda hecho y esto devuelve None en vez de lanzar."""
    import sys

    try:
        return Cambios(raiz).registrar(que, texto, inversa).como_sse()
    except Exception as fallo:  # noqa: BLE001 — el cambio ya está hecho
        print(f"cambios: no pude apuntarlo: {type(fallo).__name__}", file=sys.stderr)
        return None


def regla_como_dict(regla) -> dict:
    """Una `reglas_avisos.Regla` en datos para la inversa."""
    return {"accion": regla.accion, "grupo": regla.grupo, "origen": regla.origen,
            "remitente": regla.remitente, "repo": regla.repo, "palabras": list(regla.palabras),
            "nota": regla.nota, "hasta": regla.hasta.isoformat() if regla.hasta else None}


def texto_de_regla(regla) -> str:
    """La frase del cambio para una regla de avisos, en primera persona."""
    partes = [v for v in (regla.remitente, regla.repo, regla.grupo, regla.origen) if v]
    if regla.palabras:
        partes.append("lo que diga " + " o ".join(f"«{p}»" for p in regla.palabras))
    que = ", ".join(partes) or "eso"
    hasta = f" hasta el {regla.hasta.day}/{regla.hasta.month}" if regla.hasta else ""
    return {"silenciar": f"Ya no te aviso de {que}{hasta}.",
            "subir": f"Te avisaré siempre de {que}{hasta}, aunque parezca rutina.",
            "bajar": f"Te aviso de {que} sin sonido{hasta}."}[regla.accion]


__all__ = ["Cambio", "CambioInvalido", "Cambios", "FICHERO", "NoSePuedeDeshacer", "QUES",
           "VENTANA_BOTON", "VENTANA_HABLANDO", "contar", "operaciones", "regla_como_dict",
           "registrar_operacion", "texto_de_regla"]
