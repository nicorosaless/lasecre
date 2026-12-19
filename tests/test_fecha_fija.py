"""`SECRETARIA_FECHA_FIJA` también en el reloj del `Servicio` (SecreBench v2, D86).

El banco fija «hoy»; la guarda de fechas ya lo leía (`calculo.hoy`). El reloj
del `Servicio` (aprobaciones, cajitas, memoria) tiene que decir el mismo día,
con la hora de Madrid que corre. Sin la variable, nada cambia."""
from __future__ import annotations

from datetime import date, datetime, timezone

from lasecre import calculo, servicio


def test_ahora_con_fecha_cambia_el_dia_y_mantiene_la_hora_de_madrid():
    real = datetime(2026, 12, 15, 10, 30, 5, tzinfo=timezone.utc)  # 11:30:05 en Madrid (CET)
    fijo = calculo.ahora_con_fecha("2026-11-27", real)
    assert fijo.tzinfo is not None and fijo.utcoffset().total_seconds() == 0
    assert fijo == datetime(2026, 11, 27, 10, 30, 5, tzinfo=timezone.utc)
    # En verano Madrid es UTC+2: la hora local se conserva, no la UTC.
    assert calculo.ahora_con_fecha("2026-07-01", real) == datetime(2026, 7, 1, 9, 30, 5, tzinfo=timezone.utc)


def test_ahora_fija_solo_con_la_variable(monkeypatch):
    monkeypatch.delenv(calculo.VAR_FECHA_FIJA, raising=False)
    assert calculo.ahora_fija() is None
    antes = datetime.now(timezone.utc)
    assert antes <= servicio.ahora_utc() <= datetime.now(timezone.utc)
    monkeypatch.setenv(calculo.VAR_FECHA_FIJA, "2026-11-27")
    assert calculo.ahora_fija().date() in (date(2026, 11, 26), date(2026, 11, 27))  # UTC de un día de Madrid
    assert calculo.ahora_fija().astimezone(calculo.MADRID).date() == date(2026, 11, 27)
    assert servicio.ahora_utc().astimezone(calculo.MADRID).date() == date(2026, 11, 27) == calculo.hoy()
