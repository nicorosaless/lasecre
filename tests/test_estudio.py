"""El coach de estudio: plan, horas de la semana, huecos y empujones.

Las reglas salen de `Plan.md` del la app de estudio de la persona: 14 h por semana de media,
nunca dos días seguidos a cero, días largos de 3-4 h y cortos de 30-60 min.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from lasecre_upc import estudio
from lasecre_upc.estudio import Bloque, Diario

MAD = ZoneInfo("Europe/Madrid")

PLAN = """# Plan

## Calendario

| Tramo | Fechas | Gate de cierre |
|---|---|---|
| Repaso de base | 6 → 12 oct | Los problemas de [[Repaso de base]] resueltos sin mirar |
| B1 · Probabilidad y álgebra lineal | 13 → 26 oct | Gaussiana condicional en frío + ridge por SVD en numpy |
| B2 · Estadística e información | 27 oct → 16 nov | MLE como minimización de KL |

## Bloques

### B1 · Probabilidad y álgebra lineal · 13 → 26 oct

**Semana del 13 al 19 de octubre**
- Teoría: MML 6.1-6.5.
- Proyecto: Karpathy, *Let's build GPT*, primera mitad.

**Semana del 20 al 26 de octubre**
- Teoría: MML 4.1-4.5.
- Examen de bloque el domingo 26.

### B2 · Estadística e información · 27 oct → 16 nov

- Teoría: Wasserman caps. 6, 8 y 9.
"""


def h(dia: str, hora: str) -> datetime:
    return datetime.fromisoformat(f"{dia}T{hora}").replace(tzinfo=MAD)


def test_lee_los_tramos_y_encuentra_el_actual():
    tramos = estudio.tramos(PLAN, 2026)
    assert [t.nombre for t in tramos][:2] == ["Repaso de base", "B1 · Probabilidad y álgebra lineal"]
    assert tramos[2].inicio == date(2026, 10, 27) and tramos[2].fin == date(2026, 11, 16)
    actual = estudio.tramo_actual(tramos, date(2026, 10, 15))
    assert actual.nombre.startswith("B1") and "SVD" in actual.gate
    assert estudio.tramo_actual(tramos, date(2026, 12, 30)) is None


def test_la_lista_de_la_semana_es_la_que_toca_hoy():
    lista = estudio.tareas_semana(PLAN, date(2026, 10, 21))
    assert "MML 4.1-4.5" in lista and "Examen de bloque" in lista
    assert "MML 6.1" not in lista
    # Sin lista semanal escrita, vale la del bloque entero.
    assert "Wasserman" in estudio.tareas_semana(PLAN, date(2026, 11, 2))


def test_diario_cuenta_horas_de_la_semana_y_dias_a_cero(tmp_path):
    d = Diario(tmp_path / "sesiones.jsonl")
    d.registrar(h("2026-10-12", "18:00"), 90, "repaso")      # lunes
    d.registrar(h("2026-10-13", "19:00"), 60, "MML 6.1")     # martes
    d.registrar(h("2026-10-11", "10:00"), 300, "otra semana")  # domingo anterior
    assert d.minutos_semana(date(2026, 10, 15)) == 150
    assert d.minutos_dia(date(2026, 10, 13)) == 60
    # Miércoles 14 a cero; el jueves 15 sería el segundo.
    assert d.dias_a_cero_antes(date(2026, 10, 15)) == 1
    assert d.dias_a_cero_antes(date(2026, 10, 14)) == 0


def test_huecos_respetan_clases_margen_y_minimo():
    eventos = [
        {"inicio": "2026-10-13T08:00:00+02:00", "fin": "2026-10-13T10:00:00+02:00", "ocupa_tiempo": True},
        {"inicio": "2026-10-13T10:00:00+02:00", "fin": "2026-10-13T12:00:00+02:00", "ocupa_tiempo": True},
        {"inicio": "2026-10-13T12:00:00+02:00", "fin": "2026-10-13T14:00:00+02:00", "ocupa_tiempo": True},
        {"inicio": "2026-10-13T16:30:00+02:00", "fin": "2026-10-13T17:00:00+02:00", "ocupa_tiempo": True},
        {"inicio": "2026-10-13T18:00:00+02:00", "fin": "2026-10-13T18:30:00+02:00", "ocupa_tiempo": False},
        {"inicio": "2026-10-13", "fin": "2026-10-14", "dia_completo": True, "ocupa_tiempo": True},
    ]
    libres = estudio.huecos(eventos, date(2026, 10, 13), desde_hora=8, hasta_hora=22)
    assert libres == [(h("2026-10-13", "15:00"), h("2026-10-13", "16:15")),
                      (h("2026-10-13", "17:15"), h("2026-10-13", "22:00"))]
    # Hoy, a partir de ahora (redondeado al siguiente cuarto).
    tarde = estudio.huecos(eventos, date(2026, 10, 13), ahora=h("2026-10-13", "19:07"))
    assert tarde == [(h("2026-10-13", "19:15"), h("2026-10-13", "22:00"))]


def test_objetivo_del_dia_reparte_lo_que_falta_de_las_14_horas():
    # Lunes sin nada hecho: 14 h / 7 días = 2 h.
    assert estudio.objetivo_hoy(0, date(2026, 10, 12)) == 120
    # Domingo con 13 h hechas: falta 1 h.
    assert estudio.objetivo_hoy(13 * 60, date(2026, 10, 18)) == 60
    # Semana cumplida: el mínimo para no dejar el día a cero.
    assert estudio.objetivo_hoy(15 * 60, date(2026, 10, 18)) == 20
    # Nunca más de un día largo.
    assert estudio.objetivo_hoy(0, date(2026, 10, 18)) == 240


def test_bloques_llenan_huecos_hasta_el_objetivo():
    libres = [(h("2026-10-13", "15:00"), h("2026-10-13", "16:15")),
              (h("2026-10-13", "17:15"), h("2026-10-13", "22:00"))]
    bloques = estudio.proponer_bloques(libres, 180)
    assert bloques == [Bloque(h("2026-10-13", "15:00"), h("2026-10-13", "16:15")),
                       Bloque(h("2026-10-13", "17:15"), h("2026-10-13", "19:00"))]
    # Un hueco de 30 min no sirve para un bloque salvo si es lo único que falta.
    corto = [(h("2026-10-13", "15:00"), h("2026-10-13", "15:30"))]
    assert estudio.proponer_bloques(corto, 120) == []
    assert estudio.proponer_bloques(corto, 20) == [Bloque(h("2026-10-13", "15:00"),
                                                          h("2026-10-13", "15:20"))]


BLOQUE = {"id": "ev1", "titulo": "📚 Estudio · B1", "inicio": "2026-10-13T17:00:00+02:00",
          "fin": "2026-10-13T19:00:00+02:00", "ocupa_tiempo": True}


def test_empujon_al_empezar_insistir_y_al_acabar(tmp_path):
    d = Diario(tmp_path / "s.jsonl")
    estado: dict = {}
    hoy = date(2026, 10, 13)
    ctx = dict(tema="B1 · Probabilidad", diario=d, estado=estado)

    msg = estudio.empujon(h("2026-10-13", "16:58"), [BLOQUE], **ctx)
    assert msg and "17:00" in msg and "19:00" in msg
    # No se repite.
    assert estudio.empujon(h("2026-10-13", "17:05"), [BLOQUE], **ctx) is None
    # A los 20 min sin que diga que empieza, insiste una vez.
    msg = estudio.empujon(h("2026-10-13", "17:21"), [BLOQUE], **ctx)
    assert msg and "empezado" in msg
    assert estudio.empujon(h("2026-10-13", "17:40"), [BLOQUE], **ctx) is None
    # Al acabar pide cuenta.
    msg = estudio.empujon(h("2026-10-13", "19:01"), [BLOQUE], **ctx)
    assert msg and "Qué has hecho" in msg
    assert estudio.empujon(h("2026-10-13", "19:20"), [BLOQUE], **ctx) is None
    assert hoy.isoformat() in "".join(estado)


def test_si_dice_que_empieza_no_se_insiste(tmp_path):
    d = Diario(tmp_path / "s.jsonl")
    estado: dict = {}
    ctx = dict(tema="B1", diario=d, estado=estado)
    estudio.empujon(h("2026-10-13", "16:58"), [BLOQUE], **ctx)
    estudio.marcar_empezado(estado, BLOQUE["id"])
    assert estudio.empujon(h("2026-10-13", "17:25"), [BLOQUE], **ctx) is None


def test_segundo_dia_a_cero_salta_por_la_tarde(tmp_path):
    d = Diario(tmp_path / "s.jsonl")
    d.registrar(h("2026-10-12", "18:00"), 60, "x")   # lunes sí, martes 13 no
    estado: dict = {}
    ctx = dict(tema="B1", diario=d, estado=estado)
    assert estudio.empujon(h("2026-10-14", "12:00"), [], **ctx) is None
    msg = estudio.empujon(h("2026-10-14", "19:00"), [], **ctx)
    assert msg and "20 min" in msg
    assert estudio.empujon(h("2026-10-14", "20:00"), [], **ctx) is None
    # Si hoy ya hay algo apuntado, no.
    d2 = Diario(tmp_path / "s2.jsonl")
    d2.registrar(h("2026-10-12", "18:00"), 60, "x")
    d2.registrar(h("2026-10-14", "09:00"), 30, "x")
    assert estudio.empujon(h("2026-10-14", "19:00"), [], tema="B1", diario=d2, estado={}) is None


def test_bloques_de_estudio_se_reconocen_por_el_titulo():
    eventos = [BLOQUE, {**BLOQUE, "id": "ev2", "titulo": "VO-GIA 10 T"}]
    assert [e["id"] for e in estudio.bloques_de_estudio(eventos)] == ["ev1"]


def test_semana_empieza_el_lunes():
    assert estudio.lunes(date(2026, 10, 18)) == date(2026, 10, 12)
    assert estudio.lunes(date(2026, 10, 12)) == date(2026, 10, 12)
    assert estudio.lunes(date(2026, 10, 12)) + timedelta(days=6) == date(2026, 10, 18)


def test_el_fin_de_semana_no_hay_bloques_antes_de_las_10():
    sabado = estudio.huecos([], date(2026, 10, 17))
    assert sabado[0][0] == h("2026-10-17", "10:00")
    assert estudio.huecos([], date(2026, 10, 16))[0][0] == h("2026-10-16", "08:00")
