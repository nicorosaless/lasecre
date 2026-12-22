"""Los exámenes de la persona en la FIB: `jo/examens`, que la API no tiene.

La API da los exámenes de toda la facultad (`examens`, más de un MB) o los de una asignatura
(`examens?assig=…`). Aquí se cruzan con `jo/assignatures` y quedan los que aún no han pasado.

- `mis_examenes(api, ahora)`: la lista, por fecha. Es la ruta `jo/examens` de `raco_api`.
- `refrescar(raiz, api, ahora)`: la guarda en `<estado>/raco-examenes.json`, como mucho cada 6 h.
- `leer(raiz)`: lo guardado, para Plazos.

Las reevaluaciones (`tipus` R) salen en la lista, pero no son un plazo: solo tocan si se suspende.
Solo fechas que da la FIB; un examen sin fecha no sale.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path

from lasecre.util.fs import escribir_atomico
from lasecre_upc.vigilante_raco import ZONA      # la API da la hora de Barcelona sin zona

FICHERO = "raco-examenes.json"
CADA = timedelta(hours=6)
TIPOS = {"P": "parcial", "F": "final", "R": "reevaluación"}


def _hora(valor) -> datetime | None:
    try:
        momento = datetime.fromisoformat(str(valor))
    except ValueError:
        return None
    return momento if momento.tzinfo else momento.replace(tzinfo=ZONA)


def _resultados(payload) -> list[dict]:
    filas = payload.get("results") if isinstance(payload, dict) else payload
    return [f for f in filas if isinstance(f, dict)] if isinstance(filas, list) else []


def mis_examenes(api, ahora: datetime) -> list[dict]:
    salida = {}
    for asignatura in _resultados(api.get("jo/assignatures")):
        codigo = str(asignatura.get("id") or "")
        if not codigo:
            continue
        for e in _resultados(api.get("examens", {"assig": codigo})):
            inicio, fin = _hora(e.get("inici")), _hora(e.get("fi"))
            if e.get("assig") != codigo or inicio is None or (fin or inicio) <= ahora:
                continue
            tipo = str(e.get("tipus") or "")
            salida[f"{codigo}:{e.get('id')}"] = {
                "id": f"{codigo}:{e.get('id')}", "asignatura": codigo, "nombre": str(asignatura.get("nom") or ""),
                "tipo": TIPOS.get(tipo, tipo or "examen"), "inicio": inicio.isoformat(),
                "fin": fin.isoformat() if fin else None, "aulas": str(e.get("aules") or ""),
                "solo_si_suspende": tipo == "R", "fuente": "El Racó", "plazo_confirmado": True}
    return sorted(salida.values(), key=lambda e: datetime.fromisoformat(e["inicio"]))


def leer(raiz: Path) -> list[dict]:
    return _guardado(raiz)[1]


def _guardado(raiz: Path) -> tuple[datetime | None, list[dict]]:
    try:
        datos = json.loads((Path(raiz) / FICHERO).read_text(encoding="utf-8"))
        return datetime.fromisoformat(datos["leido"]), [e for e in datos["examenes"] if isinstance(e, dict)]
    except (OSError, ValueError, KeyError, TypeError):
        return None, []


def refrescar(raiz: Path, api, ahora: datetime) -> list[dict]:
    leido, antes = _guardado(raiz)
    if leido is not None and timedelta(0) <= ahora - leido < CADA:
        return antes
    ahora_hay = mis_examenes(api, ahora)
    escribir_atomico(Path(raiz) / FICHERO, json.dumps({"leido": ahora.isoformat(), "examenes": ahora_hay},
                                                      ensure_ascii=False, indent=1), modo=0o600)
    return ahora_hay
