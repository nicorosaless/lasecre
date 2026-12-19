"""CI en rojo que vuelve a verde: el aviso se borra solo (plan-secre-bark, punto 11).

Un fallo de GitHub Actions es un evento `ci` con `repo`, `rama` y `workflow`
en el contexto (`productores.evento_de_actions`). Suena una vez por repo +
rama + workflow y lo repetido edita «×N». `sondear`, que corre en cada pasada
del timer de hilos y como mucho cada `INTERVALO`, mira con `gh run list` la
última ejecución de cada uno de esos eventos abiertos: si terminó en verde
después del primer fallo, emite el evento `resuelto` y el repartidor borra la
notificación de Bark (`delete`).

`gh` usa la sesión de GitHub de la caja. Un repo al que no llega (`gh` falla)
se salta y se vuelve a mirar en la siguiente vuelta.
"""

from __future__ import annotations

import json
import subprocess
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable

INTERVALO = timedelta(minutes=5)
FICHERO = "ci-sondeo.json"
MAXIMO = 10  # eventos por vuelta: el timer tiene 120 s para toda la pasada

Gh = Callable[[list[str]], list]


def gh(argumentos: list[str]) -> list:
    """`gh <argumentos>` con salida JSON. Lanza si falla."""
    proceso = subprocess.run(["gh", *argumentos], capture_output=True, text=True, timeout=10)
    if proceso.returncode != 0:
        raise RuntimeError(f"gh salió con {proceso.returncode}")
    datos = json.loads(proceso.stdout or "[]")
    return datos if isinstance(datos, list) else []


def _instante(texto: str) -> datetime | None:
    try:
        return datetime.fromisoformat(str(texto).replace("Z", "+00:00"))
    except ValueError:
        return None


def ultima_ejecucion(fila, ejecutar: Gh) -> dict | None:
    """La última ejecución de ese repo, rama y workflow (`status`,
    `conclusion`, `createdAt`, `updatedAt`, `url`), o None si el evento no
    los tiene o no hay ninguna. Lanza si `gh` falla."""
    contexto = fila.contexto or {}
    repo, rama, workflow = contexto.get("repo"), contexto.get("rama"), contexto.get("workflow")
    if not (repo and rama and workflow):
        return None
    ejecuciones = ejecutar(["run", "list", "-R", str(repo), "-b", str(rama), "-w", str(workflow),
                            "-L", "1", "--json", "status,conclusion,createdAt,updatedAt,url"])
    return ejecuciones[0] if ejecuciones and isinstance(ejecuciones[0], dict) else None


def es_verde_nuevo(fila, ejecucion: dict | None) -> bool:
    """¿Esa ejecución terminó en verde después del primer fallo del aviso?"""
    if not ejecucion:
        return False
    cuando = _instante(ejecucion.get("createdAt") or "")
    return (ejecucion.get("status") == "completed" and ejecucion.get("conclusion") == "success"
            and cuando is not None and cuando > fila.primera)


def en_verde(fila, ejecutar: Gh) -> bool:
    """¿La última ejecución de ese repo, rama y workflow es verde y posterior
    al primer fallo?"""
    return es_verde_nuevo(fila, ultima_ejecucion(fila, ejecutar))


def sondear(repartidor, ahora: datetime, ejecutar: Gh | None = None,
            forzar: bool = False) -> list[str]:
    """Resuelve los eventos `ci` abiertos que ya están en verde. Devuelve sus
    claves. Como mucho una vuelta cada `INTERVALO` (salvo `forzar`)."""
    from lasecre import eventos

    marca = Path(repartidor.raiz) / FICHERO
    if not forzar:
        try:
            ultima = datetime.fromisoformat(json.loads(marca.read_text()).get("ultima", ""))
            if timedelta(0) <= ahora - ultima < INTERVALO:
                return []
        except (OSError, ValueError, AttributeError, TypeError):
            pass
    marca.parent.mkdir(parents=True, exist_ok=True)
    marca.write_text(json.dumps({"ultima": ahora.isoformat()}))
    ejecutar = ejecutar or gh
    resueltos = []
    for fila in repartidor.libro.recientes(MAXIMO, activos=True, grupo="ci"):
        try:
            verde = en_verde(fila, ejecutar)
        except Exception:  # noqa: BLE001 — sin acceso a ese repo: la próxima vuelta
            continue
        if verde:
            repartidor.emitir(eventos.Evento.desde_dict({
                "clave": fila.clave, "origen": "ci", "grupo": "ci", "estado": "resuelto"}))
            resueltos.append(fila.clave)
    return resueltos


__all__ = ["INTERVALO", "en_verde", "es_verde_nuevo", "gh", "sondear", "ultima_ejecucion"]
