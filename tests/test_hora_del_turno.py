"""La hora en el contexto de cada turno (docs/reduccion/plan.md §4.3, punto 5)."""
from datetime import datetime, timezone

from lasecre.hora_del_turno import linea_ahora


def test_fecha_y_hora_de_madrid_con_los_dias_de_las_dos_proximas_semanas():
    # 14:32 UTC del miércoles 9 de diciembre = 15:32 en Madrid (CET).
    linea = linea_ahora(datetime(2026, 12, 9, 14, 32, tzinfo=timezone.utc))
    assert linea == (
        "Ahora: miércoles 9 de diciembre de 2026, 15:32 (Madrid). "
        "Próximos días: jueves 10, viernes 11, sábado 12, domingo 13, lunes 14, martes 15, "
        "miércoles 16, jueves 17, viernes 18, sábado 19, domingo 20, lunes 21, martes 22, "
        "miércoles 23 de diciembre.")


def test_el_cambio_de_mes_y_de_año_lleva_su_nombre():
    linea = linea_ahora(datetime(2026, 12, 25, 22, 30, tzinfo=timezone.utc))
    # 23:30 en Madrid, aún viernes 25.
    assert linea.startswith("Ahora: viernes 25 de diciembre de 2026, 23:30 (Madrid). ")
    assert "jueves 31 de diciembre, viernes 1, " in linea
    assert linea.endswith("viernes 8 de enero de 2027.")


def test_el_verano_va_en_hora_de_verano():
    linea = linea_ahora(datetime(2027, 7, 1, 8, 0, tzinfo=timezone.utc))
    assert linea.startswith("Ahora: jueves 1 de julio de 2027, 10:00 (Madrid).")


def test_es_corta():
    linea = linea_ahora(datetime(2026, 9, 23, 10, 0, tzinfo=timezone.utc))  # miércoles: nombres largos
    assert len(linea) < 280
