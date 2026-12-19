"""Digest: lo que puede esperar se junta por tema y sale en una sola frase (0 tokens).

El enrutador (`lasecre.enrutador`) manda al digest lo agrupable con su
`clave_grupo_digest` (la que pone quien produce el evento, `correo`, `lazos`…). Aquí
cada grupo espera hasta que pasan `INACTIVIDAD_MIN` minutos sin novedades o
`MAX_ESPERA_MIN` desde su primer ítem, lo que llegue antes. Entonces
`lotes_listos` lo entrega, quien llama lo envía con `formatear_lote` y lo
quita con `consumir`.

    encolar(raiz, ItemDigest(clave=…, grupo="correo", titulo=…, plazo_iso=…), ahora)
    for lote in lotes_listos(raiz, ahora):
        enviar(formatear_lote(lote))
        consumir(raiz, [i.clave for i in lote.items])

La cola vive en `<raiz>/digest-pendientes.json` (0600, `tmp` + `os.replace`,
`fcntl.flock` en `.digest-pendientes.lock`):

    {"version": 1, "grupos": {grupo: {"primero": iso, "ultimo": iso,
                                      "items": {clave: {...}}}}}

Un ítem con `copiar` (un código) no entra nunca: ni en la cola ni en disco.

Solo biblioteca estándar; sin red ni modelo.
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import os
import re
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Iterable, Iterator

from lasecre.util.fechas import meses_enteros
from lasecre.repaso import fecha_para_dueno

FICHERO = "digest-pendientes.json"
CERROJO = ".digest-pendientes.lock"
VERSION = 1
INACTIVIDAD_MIN = 25
MAX_ESPERA_MIN = 120
# Lo que cabe en un aviso sin pasar del tope del linter de estilo.
MAX_ITEMS_TEXTO = 6
MAX_TITULO_TEXTO = 80

_NUMEROS = {1: "una", 2: "dos", 3: "tres", 4: "cuatro", 5: "cinco", 6: "seis", 7: "siete",
            8: "ocho", 9: "nueve", 10: "diez"}
_LUGARES = {"correo": "el correo", "lazos": "los lazos abiertos",
            "todoist": "Todoist"}
_SEPARADORES = re.compile(r"\s*[;·—–]\s*")
_URL = re.compile(r"https?://\S+|www\.\S+")
_EMOJI = re.compile("[\U0001F000-\U0001FAFF☀-➿⭐⭕‼⁉️]")


@dataclass(frozen=True)
class ItemDigest:
    clave: str
    grupo: str
    titulo: str
    plazo_iso: str | None = None
    asignatura: str = ""
    fuente: str = ""
    url: str = ""
    siguiente: str = ""      # la etiqueta del siguiente paso, para el botón

    def __post_init__(self) -> None:
        for nombre in ("clave", "grupo", "titulo"):
            valor = getattr(self, nombre)
            if not isinstance(valor, str) or not valor.strip():
                raise ValueError(f"falta «{nombre}» en el ítem del digest")

    @classmethod
    def desde_dict(cls, datos: dict) -> "ItemDigest":
        if not isinstance(datos, dict):
            raise ValueError("un ítem del digest es un objeto")
        desconocidos = set(datos) - set(cls.__dataclass_fields__)
        if desconocidos:
            # `copiar` incluido: un código no se guarda nunca.
            raise ValueError(f"campos que no van en el digest: {', '.join(sorted(desconocidos))}")
        return cls(**datos)


@dataclass(frozen=True)
class LoteDigest:
    grupo: str
    items: tuple[ItemDigest, ...]
    primero: str
    ultimo: str


# --- disco -------------------------------------------------------------------------


def _vacia() -> dict:
    return {"version": VERSION, "grupos": {}}


@contextlib.contextmanager
def _cerrojo(raiz: Path, modo: int) -> Iterator[None]:
    raiz.mkdir(parents=True, exist_ok=True)
    fd = os.open(raiz / CERROJO, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, modo)
        yield
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def _leer(raiz: Path) -> dict:
    try:
        datos = json.loads((raiz / FICHERO).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return _vacia()
    if not isinstance(datos, dict) or datos.get("version") != VERSION \
            or not isinstance(datos.get("grupos"), dict):
        return _vacia()
    return datos


def _guardar(raiz: Path, datos: dict) -> None:
    ruta = raiz / FICHERO
    temporal = ruta.with_name(ruta.name + ".tmp")
    fd = os.open(temporal, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fichero:
        json.dump(datos, fichero, ensure_ascii=False, indent=1, sort_keys=True)
    os.chmod(temporal, 0o600)
    os.replace(temporal, ruta)


def _momento(iso: str) -> datetime:
    return datetime.fromisoformat(iso)


# --- la cola -----------------------------------------------------------------------


def encolar(raiz: Path, item: ItemDigest | dict, ahora: datetime) -> bool:
    """Mete el ítem en su grupo. True si la clave es nueva; si ya estaba, su
    contenido se actualiza y la ventana del grupo no se alarga."""
    item = item if isinstance(item, ItemDigest) else ItemDigest.desde_dict(item)
    raiz = Path(raiz)
    with _cerrojo(raiz, fcntl.LOCK_EX):
        datos = _leer(raiz)
        grupos = datos["grupos"]
        previo = next((g for g, v in grupos.items() if item.clave in v.get("items", {})), None)
        if previo == item.grupo:
            grupos[previo]["items"][item.clave] = asdict(item)
            _guardar(raiz, datos)
            return False
        if previo is not None:
            del grupos[previo]["items"][item.clave]
            if not grupos[previo]["items"]:
                del grupos[previo]
        grupo = grupos.setdefault(item.grupo, {"primero": ahora.isoformat(), "items": {}})
        grupo["ultimo"] = ahora.isoformat()
        grupo["items"][item.clave] = asdict(item)
        _guardar(raiz, datos)
        return previo is None


def _listo(grupo: dict, ahora: datetime) -> bool:
    return (ahora - _momento(grupo["ultimo"]) >= timedelta(minutes=INACTIVIDAD_MIN)
            or ahora - _momento(grupo["primero"]) >= timedelta(minutes=MAX_ESPERA_MIN))


def lotes_listos(raiz: Path, ahora: datetime) -> list[LoteDigest]:
    """Los grupos que ya pueden salir, por nombre. No consume nada."""
    raiz = Path(raiz)
    if not (raiz / FICHERO).exists():
        return []
    with _cerrojo(raiz, fcntl.LOCK_SH):
        datos = _leer(raiz)
    lotes = []
    for nombre in sorted(datos["grupos"]):
        grupo = datos["grupos"][nombre]
        try:
            if not grupo.get("items") or not _listo(grupo, ahora):
                continue
            items = tuple(_ordenar(ItemDigest.desde_dict(v) for v in grupo["items"].values()))
        except (KeyError, TypeError, ValueError):
            continue
        lotes.append(LoteDigest(grupo=nombre, items=items, primero=grupo["primero"],
                                ultimo=grupo["ultimo"]))
    return lotes


def consumir(raiz: Path, claves: Iterable[str]) -> int:
    """Quita de la cola las claves ya enviadas. Devuelve cuántas había."""
    claves = set(claves)
    raiz = Path(raiz)
    if not claves or not (raiz / FICHERO).exists():
        return 0
    with _cerrojo(raiz, fcntl.LOCK_EX):
        datos = _leer(raiz)
        quitadas = 0
        for nombre in list(datos["grupos"]):
            items = datos["grupos"][nombre].get("items", {})
            for clave in claves & set(items):
                del items[clave]
                quitadas += 1
            if not items:
                del datos["grupos"][nombre]
        if quitadas:
            _guardar(raiz, datos)
        return quitadas


# --- la prosa ----------------------------------------------------------------------


def _ordenar(items: Iterable[ItemDigest]) -> list[ItemDigest]:
    def clave(item: ItemDigest):
        try:
            plazo = datetime.fromisoformat(item.plazo_iso).timestamp() if item.plazo_iso else None
        except ValueError:
            plazo = None
        return (plazo is None, plazo or 0.0, item.titulo, item.clave)

    return sorted(items, key=clave)


def _titulo(texto: str) -> str:
    """El título sin lo que el estilo de la persona no admite: «;», «·», rayas,
    emojis, enlaces ni meses abreviados."""
    limpio = _EMOJI.sub("", _URL.sub("", texto))
    limpio = " ".join(meses_enteros(_SEPARADORES.sub(", ", limpio)).split())
    limpio = re.sub(r"(,\s*)+", ", ", limpio).strip(" ,.:")
    if len(limpio) > MAX_TITULO_TEXTO:
        limpio = limpio[:MAX_TITULO_TEXTO].rsplit(" ", 1)[0].rstrip(" ,.:")
    return limpio or "sin título"


def _cuando(item: ItemDigest) -> str:
    fecha = fecha_para_dueno(item.plazo_iso) if item.plazo_iso else ""
    return f"que vence {fecha}" if fecha else "sin plazo publicado"


def _donde(grupo: str) -> tuple[str, str]:
    """(«En <grupo>», « en <sitio>») para la cabecera del lote; los grupos de
    un módulo los encabeza él (`Modulo.grupo_digest`)."""
    from lasecre import modulo

    for m in modulo.MODULOS.values():
        if m.grupo_digest is not None and (cabecera := m.grupo_digest(grupo)):
            return cabecera
    if grupo in _LUGARES:
        return f"En {_LUGARES[grupo]}", ""
    return f"En {grupo.rsplit(':', 1)[-1] or grupo}", ""


def _cuantas(n: int) -> str:
    if n == 1:
        return "una novedad"
    return f"{_NUMEROS.get(n, n)} novedades"


def formatear_lote(lote: LoteDigest) -> str:
    """El aviso del lote en prosa: una frase si es un ítem, una lista corta si
    son varios. Determinista, sin emojis, «;», «·» ni rayas y con las fechas
    enteras («el martes 15 de diciembre a las 23:59»)."""
    items = _ordenar(lote.items)
    donde, fuente = _donde(lote.grupo)
    cabecera = f"{donde} hay {_cuantas(len(items))}{fuente}"
    if len(items) == 1:
        [item] = items
        return f"{cabecera}: {_titulo(item.titulo)}, {_cuando(item)}."
    lineas = [f"{cabecera}:"]
    lineas += [f"- {_titulo(i.titulo)}, {_cuando(i)}." for i in items[:MAX_ITEMS_TEXTO]]
    if len(items) > MAX_ITEMS_TEXTO:
        lineas.append(f"Y {len(items) - MAX_ITEMS_TEXTO} más.")
    return "\n".join(lineas)
