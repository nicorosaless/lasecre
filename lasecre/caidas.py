"""Caídas: el estado del ordenador, «Mientras estaba apagada…» y reconectar
(plan-triggers §6, contrato de la app §5).

- **Latido.** El vigilante del gateway escribe `<estado>/latido.json` cada
  pocos segundos. Si lleva más de `SIN_LATIDO` sin escribirlo, la secre está
  `mal` aunque el enlace conteste.
- **Al volver.** Si al arrancar el último latido es de hace más de
  `UMBRAL_DORMIDA`, se apunta el hueco (`dormida.json`). El motor de triggers
  mira entonces todos los triggers en el acto (comparan contra su cursor, así
  ven lo que pasó en el hueco) y sin hacer sonar lo atrasado, y sale **un**
  aviso con plantilla, sin modelo: «Mientras estaba apagada, de 02:10 a
  09:40: …». Lo que sigue siendo crítico sí suena por su cuenta.
- **Modelo.** `anotar_modelo` guarda cómo fue la última llamada al modelo
  (`bien`, `respaldo` o `mal`), la de un turno (el plugin) o la de preguntar
  desde la Bandeja (`modelo_directo`).
- **Servicios.** `servicios(raiz)` es el `maquina.servicios` de
  `GET /api/instancia`; `dormida(raiz)`, su `maquina.dormida`.

Solo biblioteca estándar; sin red.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

from lasecre import instancia as _instancia
from lasecre.util.fs import escribir_atomico

LATIDO = "latido.json"
# Uno por proceso con el plugin. Puede haber varios (la voz de una instancia levanta otro Hermes
# con el mismo plugin y estado): con un solo fichero se pisaban y el gateway parecía sin plugin.
LATIDOS = "latidos"
DORMIDA = "dormida.json"
MODELO = "modelo-estado.json"
SIN_LATIDO = timedelta(minutes=2)
UMBRAL_DORMIDA = timedelta(minutes=10)
MAX_LINEAS = 6
# La de `instancia.toml` (`[dueno].zona`) al arrancar el proceso; sin ella, Europe/Madrid.
ZONA = _instancia.zona_local()


def _ahora(ahora: datetime | None) -> datetime:
    return ahora or datetime.now(timezone.utc)


def _leer(raiz: Path, nombre: str) -> dict:
    try:
        datos = json.loads((Path(raiz) / nombre).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return datos if isinstance(datos, dict) else {}


def _escribir(raiz: Path, nombre: str, datos: dict) -> None:
    Path(raiz).mkdir(parents=True, exist_ok=True)
    escribir_atomico(Path(raiz) / nombre, json.dumps(datos, ensure_ascii=False))


def _fecha(valor) -> datetime | None:
    try:
        fecha = datetime.fromisoformat(str(valor))
    except (TypeError, ValueError):
        return None
    return fecha if fecha.tzinfo else None


def _local(momento: datetime) -> str:
    return momento.astimezone(ZONA).isoformat(timespec="seconds")


# --- latido y hueco --------------------------------------------------------------------

def latir(raiz: Path, ahora: datetime | None = None) -> None:
    momento = _ahora(ahora)
    datos = {"cuando": momento.isoformat(timespec="seconds"), "pid": os.getpid()}
    _escribir(raiz, LATIDO, datos)
    _escribir(Path(raiz) / LATIDOS, f"{os.getpid()}.json", datos)
    for otro in (Path(raiz) / LATIDOS).glob("[0-9]*.json"):
        cuando = _fecha(_leer(otro.parent, otro.name).get("cuando"))
        if cuando is None or momento - cuando > UMBRAL_DORMIDA:
            otro.unlink(missing_ok=True)


def late_este_proceso(raiz: Path) -> bool:
    return (Path(raiz) / LATIDOS / f"{os.getpid()}.json").is_file()


def ultimo_latido(raiz: Path) -> datetime | None:
    return _fecha(_leer(raiz, LATIDO).get("cuando"))


def plugin_en_gateway(raiz: Path, pid: int | None = None, ahora: datetime | None = None) -> bool | None:
    """¿Corre el plugin de la secre dentro del gateway? El latido solo lo escribe
    el vigilante del plugin, desde el proceso del gateway y con su `pid`: un
    gateway de Hermes que arrancó sin el plugin («Failed to load plugin
    'lasecre'», 20-12-2026) contesta, pero no late.

    True: latido fresco (y, si se da `pid`, de ese proceso). False: hay latido,
    pero viejo o de otro proceso (el de antes del reinicio). None: nunca latió.
    """
    datos = _leer(raiz, LATIDO)
    if pid:   # el suyo; sin él (una versión de antes), el común
        datos = _leer(Path(raiz) / LATIDOS, f"{pid}.json") or datos
    cuando = _fecha(datos.get("cuando"))
    if cuando is None:
        return None
    if _ahora(ahora) - cuando > SIN_LATIDO:
        return False
    return not pid or datos.get("pid") == pid


def al_arrancar(raiz: Path, ahora: datetime | None = None,
                umbral: timedelta = UMBRAL_DORMIDA) -> tuple[datetime, datetime] | None:
    """El hueco desde el último latido, si pasa del umbral (y lo apunta). Sin
    latido (la primera vez), None: no hay de qué ponerse al día."""
    ahora = _ahora(ahora)
    ultimo = ultimo_latido(raiz)
    latir(raiz, ahora)
    if ultimo is None or ahora - ultimo < umbral:
        return None
    _escribir(raiz, DORMIDA, {"desde": ultimo.isoformat(timespec="seconds"),
                              "hasta": ahora.isoformat(timespec="seconds")})
    return ultimo, ahora


def dormida(raiz: Path) -> dict | None:
    """`{"desde", "hasta"}` del último hueco, en hora local, o None."""
    datos = _leer(raiz, DORMIDA)
    desde, hasta = _fecha(datos.get("desde")), _fecha(datos.get("hasta"))
    return {"desde": _local(desde), "hasta": _local(hasta)} if desde and hasta else None


def _hora(momento: datetime) -> str:
    return f"{momento.astimezone(ZONA):%H:%M}"


def texto_hueco(desde: datetime, hasta: datetime) -> str:
    from lasecre.triggers import cuando

    if desde.astimezone(ZONA).date() == hasta.astimezone(ZONA).date():
        return f"de {_hora(desde)} a {_hora(hasta)}"
    return f"desde {cuando(desde, hasta)} hasta las {_hora(hasta)}"


def resumir(raiz: Path, desde: datetime, hasta: datetime, disparados: list, *,
            emitir: Callable, plazos: Callable[[Path, datetime], list[dict]] | None = None) -> object | None:
    """Emite el aviso «Mientras estaba apagada…» y lo devuelve (o None si no hubo
    nada que contar). `disparados`: lo que cumplieron los triggers al volver."""
    from lasecre import eventos

    lineas: list[str] = []
    ids: list[str] = []
    for d in disparados:
        lineas.append(d.titulo)
        if d.short_id:
            ids.append(d.short_id)
    libro = eventos.Libro(raiz)
    for fila in libro.recientes(limite=200, activos=False):
        if fila.origen in ("trigger", "vigilancia", "caidas") or fila.short_id in ids:
            continue
        if desde <= fila.primera <= hasta:
            lineas.append(fila.titulo)
            ids.append(fila.short_id)
    try:
        from lasecre import plazos_app

        filas = (plazos or (lambda r, a: plazos_app.plazos(r, a)["plazos"]))(raiz, hasta)
    except Exception:  # noqa: BLE001 — sin plazos legibles, el resumen igual
        filas = []
    for p in filas:
        vence = eventos._fecha(p.get("fecha"))
        if vence is not None and desde <= vence <= hasta:
            lineas.append(f"venció «{p.get('titulo')}» ({p.get('fuente_nombre') or p.get('fuente')})")
    if not lineas:
        return None
    hueco = texto_hueco(desde, hasta)
    resto = len(lineas) - MAX_LINEAS
    detalle = "\n".join(f"- {l}" for l in lineas[:MAX_LINEAS]) + (f"\n- y {resto} cosas más" if resto > 0 else "")
    evento = eventos.Evento(
        clave=f"caidas:{desde.isoformat(timespec='seconds')}", origen="caidas", grupo="caja",
        urgencia="normal", titulo=(f"Mientras estaba apagada ({hueco}) pasó 1 cosa" if len(lineas) == 1
                                   else f"Mientras estaba apagada ({hueco}) pasaron {len(lineas)} cosas"),
        resumen="; ".join(lineas[:3])[:500], detalle_md=detalle,
        contexto={"dormida": {"desde": desde.isoformat(), "hasta": hasta.isoformat()},
                  "ids": ids[:50], "informativo": True, "origen_app": "sistema",
                  "importante": True})
    emitir(evento)
    return evento


# --- el modelo ------------------------------------------------------------------------------

def anotar_modelo(raiz: Path, estado: str, detalle: str = "", ahora: datetime | None = None) -> None:
    """`bien`, `respaldo` o `mal`. Solo reescribe si cambia (y desde cuándo)."""
    if estado not in ("bien", "respaldo", "mal"):
        raise ValueError(estado)
    previo = _leer(raiz, MODELO)
    if previo.get("estado") == estado and previo.get("detalle") == detalle:
        return
    _escribir(raiz, MODELO, {"estado": estado, "detalle": detalle,
                             "desde": _ahora(ahora).isoformat(timespec="seconds")})


_DETALLE_MODELO = {"bien": "Responde bien", "respaldo": "Va con el modelo de respaldo",
                   "mal": "No responde"}


# --- servicios ------------------------------------------------------------------------------

def servicios(raiz: Path, ahora: datetime | None = None, *,
              conexiones: dict[str, dict] | None = None) -> dict:
    """`maquina.servicios` (contrato §5.1)."""
    ahora = _ahora(ahora)
    latido = ultimo_latido(raiz)
    if latido is None:
        secre = {"estado": "desconocido", "detalle": "Aún no ha arrancado", "desde": None}
    elif ahora - latido <= SIN_LATIDO:
        secre = {"estado": "bien", "detalle": "Atenta", "desde": None}
    else:
        secre = {"estado": "mal", "detalle": "No da señales", "desde": _local(latido)}
    modelo = _leer(raiz, MODELO)
    if modelo.get("estado") in _DETALLE_MODELO:
        desde = _fecha(modelo.get("desde"))
        modelo = {"estado": modelo["estado"],
                  "detalle": modelo.get("detalle") or _DETALLE_MODELO[modelo["estado"]],
                  "desde": _local(desde) if desde else None}
    else:
        modelo = {"estado": "desconocido", "detalle": "Sin usar todavía", "desde": None}
    if conexiones is None:
        try:
            from lasecre import conexiones as cx

            conexiones = cx.leer()
        except Exception:  # noqa: BLE001
            conexiones = {}
    caidas = sorted(n for n, e in conexiones.items() if int(e.get("fallos_seguidos") or 0) > 0)
    if not conexiones:
        cxs = {"estado": "desconocido", "detalle": "Sin probar todavía", "caidas": []}
    elif caidas:
        cxs = {"estado": "mal", "detalle": f"No responde: {', '.join(caidas[:3])}", "caidas": caidas}
    else:
        cxs = {"estado": "bien", "detalle": "Todas responden", "caidas": []}
    return {"secre": secre, "modelo": modelo, "conexiones": cxs}


__all__ = ["DORMIDA", "LATIDO", "SIN_LATIDO", "UMBRAL_DORMIDA", "al_arrancar", "anotar_modelo",
           "dormida", "latir", "resumir", "servicios", "texto_hueco", "ultimo_latido"]
