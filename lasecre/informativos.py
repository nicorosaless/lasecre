"""Los avisos que no piden nada se cierran solos a las 24 h (plan-avisos-app, fase 0).

Un productor marca `contexto["informativo"] = True` cuando su aviso solo
cuenta algo: un hilo de T3 que terminó bien o que paró la persona
(`aviso_t3.evento_fin`, nunca un fallo), el informe semanal de uso
(`uso_semanal`) y lo informativo de los crons (`eventos-semana`,
`estudio-semana`). `caducar`, en cada pasada del timer de hilos, emite
`resuelto` de los que llevan `CADUCA` sin repetirse, y el repartidor borra su
notificación.

Sin red ni dependencias.
"""

from __future__ import annotations

from datetime import datetime, timedelta

CADUCA = timedelta(hours=24)


def caducar(repartidor, ahora: datetime) -> list[str]:
    """Resuelve los informativos abiertos con más de `CADUCA`. Devuelve sus claves."""
    from lasecre.cierre_correo import resolver

    hechos = []
    for fila in repartidor.libro.recientes(500, activos=True):
        if (fila.contexto or {}).get("informativo") is True and ahora - fila.ultima >= CADUCA:
            resolver(repartidor, fila, "caducado")
            hechos.append(fila.clave)
    return hechos


__all__ = ["CADUCA", "caducar"]
