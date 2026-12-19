"""«Esto falló»: lo que el usuario marca en Naru como respuesta fallida de la secre.

Es la entrada principal de incidentes de SecreBench v2 y la etiqueta negativa
con la que se calibra el juez. Nada pasa por Telegram ni por el modelo: el
enlace (`scripts/secre-enlace-t3`) lo recibe por `POST /api/chat/fallos` y lo
apunta aquí; la secre no contesta en el chat.

La cola es append-only, JSON Lines, una línea por cambio (0600, `flock` en
`<fichero>.lock`). El estado de un reporte es el de su última línea:

- `evento: "marcado"`, `estado: "activo"`: el reporte, con el turno y el motivo.
- `evento: "deshecho"`, `estado: "deshecho"`: El usuario lo deshizo. Solo `id`, `ts`,
  `uid` y el dispositivo: el turno se lee de la línea `marcado` del mismo `id`.

Del turno se guarda dónde encontrarlo, nunca su texto:

- `diario`: `seq`, `turno` y `n` (segmento) del `final` en `chat.sqlite3`, y su
  `creado`. El `seq` lo manda la app (es el de la burbuja); lo demás se lee
  del diario, no de la app.
- `hermes`: `session_id` (el `turno` es el `turn_id` de Hermes,
  `{session_id}:{task_id}:{hex8}`) y, si `state.db` ya lo tiene, el mensaje
  `assistant` que lo cerró: `mensaje_ts` (`messages.timestamp`, estable) y
  `mensaje_id` (`messages.id`, solo pista: Hermes reescribe el historial con
  filas nuevas y el `id` cambia; el `timestamp` se conserva). Un `final` que
  no viene de un turno de Hermes (el saludo, un aviso) va con `session_id`
  nulo.

La ruta sale de `SECRE_FEEDBACK_FALLOS` o, si no, de `<raiz>/feedback-fallos.jsonl`.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path

from lasecre.util.fs import cerrojo

FICHERO = "feedback-fallos.jsonl"
VAR_RUTA = "SECRE_FEEDBACK_FALLOS"
VERSION_FORMATO = 1
MAX_MOTIVO = 280
MAX_VERSION_APP = 40
# El `final` y el mensaje de Hermes se escriben casi a la vez; el diario va
# detrás (el plugin lo apunta al recibir la respuesta).
HOLGURA_ANTES_S = 600.0
HOLGURA_DESPUES_S = 5.0
_UID = re.compile(r"[0-9A-Za-z-]{8,64}")
_ID = re.compile(r"fb_[0-9a-f]{12}")
_VERSION = re.compile(r"[0-9A-Za-z .()+_-]{1,40}")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]+")
# `turn_id` de Hermes (`agent/turn_context.py`): `{session_id}:{task_id}:{hex8}`.
_TURNO_HERMES = re.compile(r"^(?P<sesion>[^:\s]{1,128}):[^:\s]{1,128}:[0-9a-f]{8}$")


class FalloInvalido(ValueError):
    """Lo que manda la app no vale (400)."""


class SinTurno(LookupError):
    """El `seq` no es una respuesta de la secre en el diario (404)."""


def ruta_cola(raiz: Path | str) -> Path:
    return Path(os.environ.get(VAR_RUTA) or Path(raiz) / FICHERO)


def _iso(momento: datetime) -> str:
    return momento.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def sesion_de_turno(turno: str) -> str | None:
    """El `session_id` de Hermes de un `turn_id`, o None si no lo es."""
    coincide = _TURNO_HERMES.match(turno or "")
    return coincide.group("sesion") if coincide else None


def _final_del_diario(raiz: Path, seq: int) -> dict | None:
    ruta = Path(raiz) / "chat.sqlite3"
    if not ruta.exists():
        return None
    db = sqlite3.connect(f"file:{ruta}?mode=ro", uri=True, timeout=5)
    try:
        fila = db.execute("SELECT seq, payload, creado FROM eventos WHERE seq = ? AND tipo = 'final'",
                          (seq,)).fetchone()
    finally:
        db.close()
    if fila is None:
        return None
    try:
        payload = json.loads(fila[1] or "{}")
    except ValueError:
        payload = {}
    payload = payload if isinstance(payload, dict) else {}
    n = payload.get("n")
    return {"seq": fila[0], "turno": str(payload.get("turno") or "") or None,
            "n": n if isinstance(n, int) and n > 0 else None, "creado": fila[2]}


def mensaje_en_state_db(state_db: Path | str | None, sesion: str, creado: str) -> dict | None:
    """El último `assistant` con texto de `sesion` hasta `creado`; si no hay
    ninguno, el primero en la holgura de después (Hermes puede ir por detrás
    del reloj del diario). Solo lectura. None si no está (aún) o no se puede leer."""
    if not state_db or not Path(state_db).exists():
        return None
    try:
        momento = datetime.fromisoformat(creado.replace("Z", "+00:00")).timestamp()
    except (AttributeError, ValueError):
        return None
    try:
        db = sqlite3.connect(f"file:{state_db}?mode=ro", uri=True, timeout=2)
        try:
            fila = db.execute(
                "SELECT id, timestamp FROM messages WHERE session_id = ? AND role = 'assistant'"
                " AND content IS NOT NULL AND length(content) > 0 AND timestamp BETWEEN ? AND ?"
                # el último hasta `creado`; solo si no hay, el más cercano después
                " ORDER BY timestamp > ? ASC, ABS(timestamp - ?) ASC, active DESC, id DESC LIMIT 1",
                (sesion, momento - HOLGURA_ANTES_S, momento + HOLGURA_DESPUES_S, momento, momento)).fetchone()
        finally:
            db.close()
    except sqlite3.Error:
        return None
    return None if fila is None else {"mensaje_id": fila[0], "mensaje_ts": fila[1]}


def _leer(ruta: Path) -> list[dict]:
    if not ruta.exists():
        return []
    lineas = []
    with open(ruta, encoding="utf-8") as fichero:
        for linea in fichero:
            try:
                dato = json.loads(linea)
            except ValueError:
                continue  # una línea cortada por un apagón no tumba la cola
            if isinstance(dato, dict) and isinstance(dato.get("id"), str):
                lineas.append(dato)
    return lineas


def estado_actual(ruta: Path | str) -> dict[str, dict]:
    """`id` → su línea `marcado` con el `estado` de la última línea."""
    reportes: dict[str, dict] = {}
    for linea in _leer(Path(ruta)):
        if linea.get("evento") == "marcado":
            reportes[linea["id"]] = dict(linea)
        elif linea["id"] in reportes:
            reportes[linea["id"]]["estado"] = linea.get("estado")
    return reportes


def activos(ruta: Path | str) -> list[dict]:
    """Los reportes vigentes, para que la app pinte «Apuntado» tras reabrirse.
    Bajo el cerrojo compartido: no lee una línea a medio escribir."""
    ruta = Path(ruta)
    if not ruta.exists():
        return []
    with cerrojo(ruta.with_name(ruta.name + ".lock"), compartido=True):
        reportes = estado_actual(ruta)
    return [{"id": r["id"], "seq": r["diario"]["seq"]} for r in reportes.values()
            if r.get("estado") == "activo" and isinstance(r.get("diario"), dict)]


def _anadir(ruta: Path, linea: dict) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    descriptor = os.open(ruta, os.O_CREAT | os.O_WRONLY | os.O_APPEND, 0o600)
    with os.fdopen(descriptor, "a", encoding="utf-8") as fichero:
        fichero.write(json.dumps(linea, ensure_ascii=False, separators=(",", ":")) + "\n")
        fichero.flush()
        os.fsync(fichero.fileno())


def _motivo(datos: dict) -> str | None:
    crudo = datos.get("motivo")
    if crudo is None:
        return None
    if not isinstance(crudo, str):
        raise FalloInvalido("«motivo» tiene que ser texto")
    limpio = _CONTROL.sub(" ", crudo).strip()
    if len(limpio) > MAX_MOTIVO:
        raise FalloInvalido(f"el motivo no puede pasar de {MAX_MOTIVO} caracteres")
    return limpio or None


def _uid(datos: dict) -> str:
    uid = datos.get("uid")
    if not isinstance(uid, str) or not _UID.fullmatch(uid):
        raise FalloInvalido("«uid» no válido")
    return uid


def apuntar(raiz: Path | str, datos, *, state_db: Path | str | None = None,
            dispositivo: str | None = None, ahora: datetime | None = None) -> tuple[int, dict]:
    """`POST /api/chat/fallos` `{uid, seq, motivo?, version_app?}`.

    201 con el reporte nuevo. Si ese `seq` ya tiene uno activo (o el `uid` ya
    se apuntó: un reintento), 200 con el mismo `id` y `duplicado: true`, sin
    otra línea."""
    if not isinstance(datos, dict):
        raise FalloInvalido("hace falta un objeto JSON")
    uid = _uid(datos)
    seq = datos.get("seq")
    if isinstance(seq, bool) or not isinstance(seq, int) or seq <= 0:
        raise FalloInvalido("«seq» tiene que ser el número de la respuesta")
    motivo = _motivo(datos)
    version = datos.get("version_app")
    if version is not None and (not isinstance(version, str) or not _VERSION.fullmatch(version)):
        raise FalloInvalido("«version_app» no válida")
    final = _final_del_diario(Path(raiz), seq)
    if final is None:
        raise SinTurno("esa respuesta no está en el diario")
    ruta = ruta_cola(raiz)
    with cerrojo(ruta.with_name(ruta.name + ".lock")):
        for reporte in estado_actual(ruta).values():
            if reporte.get("uid") == uid or (reporte.get("estado") == "activo"
                                             and reporte.get("diario", {}).get("seq") == seq):
                return 200, {"ok": True, "id": reporte["id"], "estado": reporte["estado"],
                             "duplicado": True}
        sesion = sesion_de_turno(final["turno"] or "")
        mensaje = mensaje_en_state_db(state_db, sesion, final["creado"]) if sesion else None
        linea = {
            "v": VERSION_FORMATO,
            "id": f"fb_{uuid.uuid4().hex[:12]}",
            "ts": _iso(ahora or datetime.now(timezone.utc)),
            "evento": "marcado",
            "estado": "activo",
            "uid": uid,
            "diario": {"seq": final["seq"], "turno": final["turno"], "n": final["n"],
                       "creado": final["creado"]},
            "hermes": {"session_id": sesion,
                       "mensaje_ts": mensaje["mensaje_ts"] if mensaje else None,
                       "mensaje_id": mensaje["mensaje_id"] if mensaje else None},
            "motivo": motivo,
            "app": {"version": version, "dispositivo": dispositivo},
        }
        _anadir(ruta, linea)
    return 201, {"ok": True, "id": linea["id"], "estado": "activo", "duplicado": False}


def deshacer(raiz: Path | str, id_: str, datos=None, *, dispositivo: str | None = None,
             ahora: datetime | None = None) -> tuple[int, dict]:
    """`POST /api/chat/fallos/<id>/deshacer` `{uid?}`. Idempotente: si ya
    estaba deshecho, 200 sin otra línea. 404 si no existe."""
    if not _ID.fullmatch(id_ or ""):
        raise FalloInvalido("ese reporte no tiene buena pinta")
    uid = None
    if isinstance(datos, dict) and datos.get("uid") is not None:
        uid = _uid(datos)
    ruta = ruta_cola(raiz)
    with cerrojo(ruta.with_name(ruta.name + ".lock")):
        reporte = estado_actual(ruta).get(id_)
        if reporte is None:
            raise SinTurno("ese reporte no existe")
        if reporte.get("estado") == "deshecho":
            return 200, {"ok": True, "id": id_, "estado": "deshecho", "duplicado": True}
        _anadir(ruta, {"v": VERSION_FORMATO, "id": id_,
                       "ts": _iso(ahora or datetime.now(timezone.utc)),
                       "evento": "deshecho", "estado": "deshecho", "uid": uid,
                       "app": {"dispositivo": dispositivo}})
    return 200, {"ok": True, "id": id_, "estado": "deshecho", "duplicado": False}
