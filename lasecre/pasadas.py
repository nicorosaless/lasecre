"""Lo que la secre hace sola sin avisar: una línea por pasada de cron.

Fase E (2026-12-07). El plugin apunta cada pasada de un cron (qué cron, qué
pasos, cómo acabó y si le llegó algo a la persona) en `pasadas-crons.jsonl`, en la
raíz de estado (`~/.local/state/secretaria-upc/`). El buenos días lee las que
no avisaron desde el anterior y las resume en una cita plegada: «Esta noche
he hecho N cosas sin avisarte», que se despliega con la lista.

El fichero se reescribe entero en cada pasada (temporal 0600 y `os.replace`,
así nunca queda a medias) y se rota solo: como mucho `MAX_LINEAS` líneas y
nada de más de `MAX_DIAS` días. Todo lo que se escribe pasa por
`avisos.sin_codigos`. Sin red y sin Hermes.
"""

from __future__ import annotations

import html as _html
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from lasecre.util.fs import cerrojo, escribir_atomico
from lasecre.instancia import zona_local

FICHERO = "pasadas-crons.jsonl"
MAX_LINEAS = 500
MAX_DIAS = 14
MAX_PASOS = 30
ZONA = zona_local()
LIMITE = 4096

# Cómo acabó la pasada, dicho para la persona.
_RESULTADOS = {
    "callado": "nada que contarte",
    "fallado": "ha fallado",
    "avisado": "te avisé",
    "interrumpido": "se cortó a medias",
}


def apuntar(raiz: Path | str, *, cron: str, inicio: datetime, fin: datetime,
            pasos: list[str], fallos: int, resultado: str, aviso: bool) -> None:
    """Añade la pasada y rota. Lanza si el disco falla: el plugin lo atrapa."""
    from lasecre.avisos import sin_codigos

    raiz = Path(raiz)
    fila = {
        "cron": sin_codigos(str(cron))[:80],
        "inicio": _utc(inicio).isoformat(),
        "fin": _utc(fin).isoformat(),
        "pasos": [sin_codigos(str(p))[:160] for p in pasos[:MAX_PASOS]],
        "n_pasos": len(pasos),
        "fallos": int(fallos),
        "resultado": str(resultado),
        "aviso": bool(aviso),
    }
    raiz.mkdir(parents=True, exist_ok=True)
    with cerrojo(raiz / f".{FICHERO}.lock", modo=0o666):
        filas = _vigentes(leer(raiz), _utc(fin)) + [fila]
        filas = filas[-MAX_LINEAS:]
        escribir_atomico(raiz / FICHERO, "".join(json.dumps(f, ensure_ascii=False) + "\n"
                                                 for f in filas), fsync=True)


def leer(raiz: Path | str) -> list[dict]:
    """Las pasadas de los últimos `MAX_DIAS`, de la más vieja a la más nueva.
    Una línea rota se salta."""
    try:
        texto = (Path(raiz) / FICHERO).read_text(encoding="utf-8")
    except OSError:
        return []
    filas = []
    for linea in texto.splitlines():
        try:
            fila = json.loads(linea)
            _inicio(fila)
        except (ValueError, KeyError, TypeError, AttributeError):
            continue
        filas.append(fila)
    return _vigentes(filas, max((_inicio(f) for f in filas), default=None))


def sin_avisar(raiz: Path | str, desde: datetime) -> list[dict]:
    """Las pasadas desde `desde` que no le mandaron nada a la persona."""
    return [f for f in leer(raiz) if not f.get("aviso") and _inicio(f) >= _utc(desde)]


def cita(filas: list[dict]) -> tuple[str, str]:
    """`(html, plano)`: «Esta noche he hecho N cosas sin avisarte» y la lista,
    en una cita plegable. Vacío si no hay nada."""
    if not filas:
        return "", ""
    n = len(filas)
    cabecera = f"Esta noche he hecho {n} {'cosa' if n == 1 else 'cosas'} sin avisarte"
    lineas = [cabecera] + [_linea(f) for f in filas]
    plano = "\n".join(lineas)
    while len(plano) > LIMITE - 40 and len(lineas) > 2:
        lineas.pop(1)
        plano = "\n".join(lineas)
    return f"<blockquote expandable>{_html.escape(plano, quote=False)}</blockquote>", plano


def _linea(fila: dict) -> str:
    hora = _inicio(fila).astimezone(ZONA).strftime("%H:%M")
    nombre = str(fila.get("cron") or "un cron").replace("-", " ").replace("_", " ").strip()
    nombre = nombre[:1].upper() + nombre[1:]
    n = int(fila.get("n_pasos") or len(fila.get("pasos") or []))
    pasos = "1 paso" if n == 1 else f"{n} pasos"
    resultado = _RESULTADOS.get(str(fila.get("resultado")), str(fila.get("resultado") or ""))
    return ", ".join(t for t in (f"{hora} {nombre}", pasos, resultado) if t)


def _inicio(fila: dict) -> datetime:
    return _utc(datetime.fromisoformat(fila["inicio"]))


def _vigentes(filas: list[dict], ahora: datetime | None) -> list[dict]:
    if ahora is None:
        return filas
    corte = ahora - timedelta(days=MAX_DIAS)
    return [f for f in filas if _inicio(f) >= corte]


def _utc(instante: datetime) -> datetime:
    if instante.tzinfo is None:
        return instante.replace(tzinfo=timezone.utc)
    return instante.astimezone(timezone.utc)


