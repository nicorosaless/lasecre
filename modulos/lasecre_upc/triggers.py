"""La fuente de triggers del Racó y Atenea (`lasecre.triggers.FuenteTrigger`).

«Avísame cuando haya algo nuevo de Redes en Atenea» es un trigger `fuente` con
`{"fuente": "upc.novedad", "asignatura": "Redes", "donde": "atenea"}`.

No pregunta a la red: lee el estado que ya mantiene el vigilante de entregas
(`vigilante_raco`, `raco-entregas-estado.json`) y lo compara con lo que vio la
vez anterior (el `cursor` del trigger). La primera vez solo apunta lo que hay.
Después avisa de cada entrega nueva y de cada plazo que se mueve, con la
fecha tal cual la da la API (`fuente`, `plazo_confirmado`). Sin modelo.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

NOMBRE = {"raco": "el Racó", "atenea": "Atenea"}
VISIBLE = {"raco": "Racó", "atenea": "Atenea"}


def _plano(texto: str) -> str:
    sin = unicodedata.normalize("NFKD", texto or "")
    return " ".join("".join(c for c in sin if not unicodedata.combining(c)).casefold().split())


@dataclass(frozen=True)
class Novedades:
    id: str = "novedad"
    nombre: str = "Novedad en el Racó o Atenea"
    filtros: tuple[str, ...] = ("asignatura", "donde")
    intervalo_s: float = 300.0

    def describir(self, parametros: dict) -> str:
        asignatura = parametros.get("asignatura")
        donde = NOMBRE.get(parametros.get("donde", ""), "el Racó o Atenea")
        de = f" de {asignatura}" if asignatura else ""
        return f"Te aviso cuando haya algo nuevo{de} en {donde}"

    def _casa(self, parametros: dict, entrega: dict) -> bool:
        donde = parametros.get("donde")
        if donde and entrega.get("fuente") != donde:
            return False
        buscada = _plano(parametros.get("asignatura", ""))
        return not buscada or buscada in _plano(str(entrega.get("asignatura") or ""))

    def comprobar(self, raiz: Path, parametros: dict, cursor: dict, ahora: datetime):
        from lasecre.triggers import Disparo, Resultado
        from lasecre_upc import vigilante_raco

        entregas = vigilante_raco.leer_estado(raiz)["entregas"]
        actuales = {clave: e for clave, e in entregas.items()
                    if isinstance(e, dict) and self._casa(parametros, e)}
        vistos = cursor.get("vistos")
        nuevo_cursor = {"vistos": {clave: e.get("plazo_iso") for clave, e in actuales.items()}}
        if not isinstance(vistos, dict):
            return Resultado(cursor=nuevo_cursor)   # la primera vez: la línea base
        disparos = []
        for clave, e in sorted(actuales.items()):
            fuente = str(e.get("fuente") or "")
            asignatura = str(e.get("asignatura") or "")
            titulo = str(e.get("titulo") or "una entrega")
            plazo = e.get("plazo_iso")
            contexto = {"origen_app": fuente, "fuente_nombre": VISIBLE.get(fuente, fuente),
                        "asignatura": asignatura}
            if plazo:
                contexto["plazo"] = {"vence": plazo, "fuente": VISIBLE.get(fuente, fuente),
                                     "plazo_confirmado": True}
            if clave not in vistos:
                titular = f"Novedad en {asignatura}: {titulo}"
            elif vistos[clave] != plazo:
                titular = f"Cambia el plazo de {titulo} ({asignatura})"
            else:
                continue
            resumen = f"Fuente: {VISIBLE.get(fuente, fuente)}." if plazo else \
                f"Fuente: {VISIBLE.get(fuente, fuente)}. Sin fecha todavía."
            disparos.append(Disparo(titular, resumen, urgencia="normal", grupo="agenda",
                                    url=str(e.get("url") or ""), contexto=contexto))
        return Resultado(tuple(disparos[:5]), cursor=nuevo_cursor)


def fuentes() -> list:
    return [Novedades()]
