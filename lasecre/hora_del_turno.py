"""La fecha y la hora de Madrid para el contexto de cada turno.

En 30 días hubo 35 llamadas a `date` por la terminal, una ronda del modelo
(3,5–5 s) cada una: Telegram no trae la hora y el prompt de Hermes solo dice
el día en que empezó la sesión. Con los días de las dos próximas semanas, el
modelo tampoco necesita `date -d … +%u` para saber en qué día cae una cita
(docs/reduccion/plan.md §4.3, punto 5).
"""

from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from lasecre.instancia import zona_local

MADRID = zona_local()
DIAS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")
MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
         "septiembre", "octubre", "noviembre", "diciembre")
PROXIMOS = 14


def linea_ahora(instante: datetime) -> str:
    ahora = instante.astimezone(MADRID)
    hoy = ahora.date()
    dias = []
    for n in range(1, PROXIMOS + 1):
        dia = hoy + timedelta(days=n)
        texto = f"{DIAS[dia.weekday()]} {dia.day}"
        manana = dia + timedelta(days=1)
        if n == PROXIMOS or manana.month != dia.month:
            texto += f" de {MESES[dia.month - 1]}"
            if dia.year != hoy.year:
                texto += f" de {dia.year}"
        dias.append(texto)
    return (f"Ahora: {DIAS[hoy.weekday()]} {hoy.day} de {MESES[hoy.month - 1]} de {hoy.year}, "
            f"{ahora:%H:%M} (Madrid). Próximos días: {', '.join(dias)}.")
