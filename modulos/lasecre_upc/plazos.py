"""Las entregas del Racó y Atenea en Plazos (`GET /api/plazos`).

Las lee del estado de `vigilante_raco`; el resto de Plazos (lazos, frentes,
avisos) lo junta el núcleo (`lasecre.plazos_app`).
"""

from __future__ import annotations

from pathlib import Path

from lasecre.plazos_app import _EXAMEN, PRIORIDAD_ESTRUCTURADA, _momento
from lasecre_upc import vigilante_raco


def plazos(raiz: Path) -> list[tuple[str, int, dict]]:
    """(clave para quitar duplicados, prioridad, fila) de cada entrega conocida."""
    salida = []
    for entrega in vigilante_raco.leer_estado(raiz)["entregas"].values():
        if not isinstance(entrega, dict):
            continue
        fuente = str(entrega.get("fuente") or "")
        momento = _momento(entrega.get("plazo_iso")) if entrega.get("plazo_iso") else None
        titulo = str(entrega.get("titulo") or "")
        salida.append((f"{fuente}:{entrega.get('id')}", PRIORIDAD_ESTRUCTURADA, {
            "id": f"{fuente}:{entrega.get('id')}", "origen": fuente, "titulo": titulo,
            "asignatura": str(entrega.get("asignatura") or ""),
            "fecha": momento.isoformat() if momento else None,
            "fuente": vigilante_raco.FUENTE_DE.get(fuente, fuente),
            "estado_entrega": _estado_entrega(entrega),
            "plazo_confirmado": momento is not None,
            "url": str(entrega.get("url") or ""), "categoria": "universidad",
            "tipo": "examen" if _EXAMEN.search(titulo) else "entrega", "cita": ""}))
    return salida


def _estado_entrega(entrega: dict) -> str:
    """El Racó (`jo/practiques`) no dice si está entregada salvo que lo traiga:
    sin eso, `desconocido`. Atenea sí lo dice: `pendiente`."""
    if entrega.get("entregada") is True:
        return "entregada"
    if entrega.get("declarada") is True:
        return "declarada"
    return "pendiente" if entrega.get("fuente") == "atenea" else "desconocido"
