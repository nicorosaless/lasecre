"""El coach junta plan, calendario, Todoist y diario sin repetir bloques ni avisos."""

from __future__ import annotations
import json
from tests import privado
import subprocess

from datetime import date, datetime

from lasecre_upc.coach import Coach
from tests.test_estudio import PLAN, h


class FuentesFalsas:
    def __init__(self, eventos: list[dict]) -> None:
        self._eventos = list(eventos)
        self.creados: list[tuple] = []

    def plan_y_app(self) -> dict:
        return {"plan": PLAN, "fuente": "falsa", "repasos": ["Bayes"],
                "foco": {"tema": "Gaussiana multivariante"}}

    def eventos(self, desde: date, hasta: date) -> list[dict]:
        return [e for e in self._eventos if desde.isoformat() <= e["inicio"][:10] < hasta.isoformat()]

    def crear_bloque(self, inicio, fin, titulo, descripcion) -> str:
        id_ = f"b{len(self.creados) + 1}"
        self.creados.append((inicio, fin, titulo, descripcion))
        self._eventos.append({"id": id_, "titulo": titulo, "inicio": inicio.isoformat(),
                              "fin": fin.isoformat(), "ocupa_tiempo": True})
        return id_

    def todoist(self) -> list[dict]:
        return [{"tarea": "Pagar la matrícula", "vence": "2026-10-10"},
                {"tarea": "Llamar a papá", "vence": "2026-10-13"}]

    def tiempo(self) -> str:
        return "☀️ +21°C"


CLASES = [
    {"id": "c1", "titulo": "CAP-GIA 12 L", "inicio": "2026-10-13T08:00:00+02:00",
     "fin": "2026-10-13T10:00:00+02:00", "ocupa_tiempo": True},
    {"id": "c2", "titulo": "TVD-GIA 10 T", "inicio": "2026-10-13T10:00:00+02:00",
     "fin": "2026-10-13T14:00:00+02:00", "ocupa_tiempo": True},
]


def coach(tmp_path, ahora: datetime, eventos=None):
    fuentes = FuentesFalsas(CLASES if eventos is None else eventos)
    reloj = {"t": ahora}
    return Coach(fuentes, tmp_path, reloj=lambda: reloj["t"]), fuentes, reloj


def test_planificar_pone_bloques_en_huecos_y_no_los_repite(tmp_path):
    c, f, _ = coach(tmp_path, h("2026-10-13", "07:30"))
    c.diario.registrar(h("2026-10-08", "18:00"), 60, "semana anterior")
    r = c.planificar()
    # Martes sin nada hecho: 14 h / 6 días = 140 → 135 min, después de clase y comida.
    assert r["objetivo_min"] == 135
    # El resto de 15 min no se convierte en un bloque suelto.
    assert r["creados"] == ["15:00–17:00"]
    assert all(t.startswith("📚 Estudio · B1") for _, _, t, _ in f.creados)
    assert "MML 6.1-6.5" in f.creados[0][3]
    antes = len(f.creados)
    assert c.planificar()["creados"] == [] and len(f.creados) == antes


def test_buenos_dias_trae_agenda_todoist_estudio_y_bloques(tmp_path):
    c, f, _ = coach(tmp_path, h("2026-10-13", "08:00"))
    texto = c.buenos_dias()
    assert "martes 13 de octubre" in texto
    assert "CAP-GIA" in texto and "Pagar la matrícula (vencía 2026-10-10)" in texto
    assert "Llamar a papá" in texto and "(vencía 2026-10-13)" not in texto
    assert "B1 · Probabilidad" in texto and "Bayes" in texto and "Gaussiana multivariante" in texto
    assert "## Frentes abiertos (precalculado)" not in texto
    assert f.creados  # dejó los bloques puestos


def test_buenos_dias_incluye_frentes_md_si_existe(tmp_path):
    (tmp_path / "frentes.md").write_text("# Frentes\n## Tú, con fecha\n- Bits La Marató · hoy 17:00\n",
                                         encoding="utf-8")
    c, _, _ = coach(tmp_path, h("2026-10-13", "08:00"))
    texto = c.buenos_dias()
    assert "## Frentes abiertos (precalculado)" in texto
    assert "Bits La Marató · hoy 17:00" in texto


def test_el_buenos_dias_del_domingo_trae_el_repaso_de_la_semana(tmp_path):
    """plan-secre-bark, punto 1: el repaso de estudio va dentro del buenos días
    del domingo; el cron separado del repaso se quita."""
    c, _, _ = coach(tmp_path, h("2026-10-18", "09:30"))  # domingo
    texto = c.buenos_dias()
    assert "## Repaso de la semana" in texto and "Semana del 12/10" in texto
    c, _, _ = coach(tmp_path / "otro", h("2026-10-13", "08:00"))  # martes
    assert "## Repaso de la semana" not in c.buenos_dias()


def test_el_empujon_llega_al_empezar_un_bloque(tmp_path):
    c, f, reloj = coach(tmp_path, h("2026-10-13", "07:30"))
    c.planificar()
    reloj["t"] = h("2026-10-13", "14:58")
    assert "Dime «empiezo»" in c.empujon()


def test_estado_da_huecos_de_varios_dias(tmp_path):
    c, _, _ = coach(tmp_path, h("2026-10-13", "07:30"))
    e = c.estado(3)
    assert set(e["huecos"]) == {"2026-10-13", "2026-10-14", "2026-10-15"}
    assert e["tramo"]["nombre"].startswith("B1") and e["repasos_vencidos"] == ["Bayes"]


def test_planificar_la_semana_dia_a_dia_no_pasa_de_14_horas(tmp_path):
    c, f, _ = coach(tmp_path, h("2026-10-11", "19:00"), eventos=[])   # domingo
    c.diario.registrar(h("2026-10-08", "18:00"), 60, "semana anterior")
    for d in range(12, 19):
        c.planificar(date(2026, 10, d))
    total = sum((b[1] - b[0]).seconds // 60 for b in f.creados)
    assert 13 * 60 <= total <= 14 * 60


def test_con_el_diario_vacio_el_objetivo_es_la_media_del_dia(tmp_path):
    c, f, _ = coach(tmp_path, h("2026-10-11", "01:30"), eventos=[])   # domingo
    assert c.planificar()["objetivo_min"] == 120


def test_lo_que_devuelven_las_tools_se_puede_serializar_como_lo_hace_el_mcp(tmp_path):
    import json
    c, _, _ = coach(tmp_path, h("2026-10-13", "07:30"))
    for salida in (c.estado(2), c.planificar()):
        json.dumps(salida, ensure_ascii=False)


def test_los_bloques_del_calendario_van_por_la_cuenta_google(monkeypatch):
    """Como en calendario.py: sin --account Composio podía usar la cuenta UPC."""
    from lasecre_upc import coach
    ordenes = []
    def run(cmd, **kwargs):
        ordenes.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, json.dumps({'successful': True, 'data': {}}), '')
    monkeypatch.setattr(coach.subprocess, "run", run)
    coach._composio("GOOGLECALENDAR_PATCH_EVENT", {}, cuenta="google")
    coach._composio("TODOIST_FILTER_TASKS", {})
    assert ordenes[0][ordenes[0].index("--account") + 1] == "google"
    assert "--account" not in ordenes[1]


def _estudio(texto: str) -> dict:
    linea = texto.split("## Estudio", 1)[1].split("\n\n", 1)[1].split("\n", 1)[0]
    return json.loads(linea)


def test_el_diario_sin_sesiones_solo_se_estrena_una_vez(tmp_path):
    """Bug del 18-nov al 6-dic: sin sesiones apuntadas, diario_desde era null
    cada mañana y el buenos días decía «el diario se estrena hoy» siempre."""
    c, _, reloj = coach(tmp_path, h("2026-11-18", "08:00"))
    primero = _estudio(c.buenos_dias())
    assert primero["diario_desde"] == "2026-11-18" and primero["diario_sesiones"] == 0
    reloj["t"] = h("2026-12-06", "08:00")
    luego = _estudio(c.buenos_dias())
    assert luego["diario_desde"] == "2026-11-18" and luego["diario_sesiones"] == 0


def test_diario_desde_es_la_primera_sesion_si_es_anterior(tmp_path):
    c, _, _ = coach(tmp_path, h("2026-10-13", "08:00"))
    c.diario.registrar(h("2026-10-08", "18:00"), 60, "semana anterior")
    d = _estudio(c.buenos_dias())
    assert d["diario_desde"] == "2026-10-08" and d["diario_sesiones"] == 1


def _todoist(texto: str) -> list[str]:
    return texto.split("## Todoist: vencido y de hoy", 1)[1].split("##", 1)[0].strip().splitlines()


def test_una_vencida_vieja_se_pregunta_una_vez_y_no_cada_manana(tmp_path):
    """Bending Spoons salió vencida en el buenos días del 18-nov al 6-dic, cada
    día con una propuesta nueva. Ahora se pregunta qué hacer con ella una vez;
    los 7 días siguientes va marcada para no nombrarla, y luego se vuelve a
    preguntar."""
    c, _, reloj = coach(tmp_path, h("2026-10-13", "08:00"))
    [matricula, papa] = _todoist(c.buenos_dias())
    assert "lleva 3 días" in matricula and "pregúntale" in matricula
    assert "pregúntale" not in papa and "lleva" not in papa   # vence hoy
    reloj["t"] = h("2026-10-14", "08:00")
    matricula = _todoist(c.buenos_dias())[0]
    assert "ya le preguntaste el 13 de octubre" in matricula and "pregúntale" not in matricula
    reloj["t"] = h("2026-10-20", "08:00")
    assert "pregúntale" in _todoist(c.buenos_dias())[0]


def test_el_buenos_dias_trae_las_conexiones_rotas_una_vez(tmp_path):
    """C3 del inventario: una conexión con el permiso caducado (o con el
    breaker abierto) sale en el contexto del buenos días una vez."""
    from lasecre import conexiones

    ruta = tmp_path / "conexiones.json"
    for _ in range(3):
        conexiones.anotar("gmail_upc", False, "invalid_grant: Token has been expired or revoked",
                          tipo="oauth", ahora=h("2026-10-12", "20:00"), ruta=ruta)
    conexiones.anotar("todoist", True, tipo="api", ahora=h("2026-10-12", "20:00"), ruta=ruta)
    c, _, reloj = coach(tmp_path, h("2026-10-13", "08:00"))
    texto = c.buenos_dias()
    rotas = texto.split("## Conexiones rotas", 1)[1].split("##", 1)[0]
    assert "gmail_upc" in rotas and "vuelva a conectar" in rotas and "todoist" not in rotas
    reloj["t"] = h("2026-10-14", "08:00")
    assert "## Conexiones rotas" not in c.buenos_dias()


def test_buenos_dias_trae_los_avisos_abiertos_aunque_llegaran_de_noche(tmp_path):
    """2026-12-05: el buenos días solo nombró Bending Spoons e ignoró que
    BitsxLaMarató vencía ese día a las 17:15 (llegó el viernes por la tarde)."""
    from datetime import timezone

    from lasecre import eventos, productores

    libro = eventos.Libro(tmp_path)
    hilos = {"bits-1": {"fecha": "2026-12-04T16:15:00Z", "cuenta": "upc",
                        "cuenta_email": "marta@uni.example"}}
    llega_bits = datetime(2026, 12, 4, 16, 17, tzinfo=timezone.utc)
    for evento in productores.eventos_de_respuesta(
            "YA: tienes 24 h para confirmar tu participación en bitsxlamarató (11-13 dic) [hilo:bits-1]",
            hilos=hilos, ahora=llega_bits):
        libro.registrar(evento, llega_bits)
    de_noche = datetime(2026, 12, 5, 2, 10, tzinfo=timezone.utc)
    for evento in productores.eventos_de_respuesta(
            "YA: bending spoons te invita a la segunda entrevista: elige hueco [hilo:bs-1]",
            ahora=de_noche):
        libro.registrar(evento, de_noche)
    c, _, _ = coach(tmp_path, h("2026-12-05", "08:00"))
    texto = c.buenos_dias()
    assert "## Avisos abiertos" in texto
    seccion = texto[texto.index("## Avisos abiertos"):]
    assert "bitsxlamarató" in seccion and "vence hoy 17:15" in seccion
    assert "bending spoons" in seccion
    # Lo que vence va primero.
    assert seccion.index("bitsxlamarató") < seccion.index("bending spoons")


def test_buenos_dias_sin_libro_de_avisos_no_crea_nada(tmp_path):
    c, _, _ = coach(tmp_path, h("2026-10-13", "08:00"))
    assert "## Avisos abiertos" not in c.buenos_dias()
    assert not (tmp_path / "eventos.sqlite3").exists()


@privado.ficheros("config/cron/buenos-dias.md")
def test_el_prompt_del_buenos_dias_ya_no_calla_lo_de_la_noche():
    from pathlib import Path

    prompt = (Path(__file__).resolve().parent.parent / "config/cron/buenos-dias.md").read_text(
        encoding="utf-8")
    llano = " ".join(prompt.split())
    assert "ni de lo que llegó por la noche" not in llano
    assert "Tampoco hables de lo que llegó por la noche" not in llano
    assert "## Avisos abiertos" in llano and "Lo que llegó por la noche cuenta igual" in llano


@privado.ficheros("config/cron/buenos-dias.md")
def test_el_buenos_dias_no_carga_fichas():
    """Plan de reducción §4.3, punto 3 (2026-12-09): el buenos días cargaba la
    ficha `calendario` cada mañana (21 de 21 días) y otras 8 veces
    `automatizaciones`, `universidad` o `estudio`, por el índice de skills de
    Hermes, sin usarlas: una ronda de modelo tirada al día."""
    from pathlib import Path

    prompt = (Path(__file__).resolve().parent.parent / "config/cron/buenos-dias.md").read_text(
        encoding="utf-8")
    llano = " ".join(prompt.split())
    assert "No cargues fichas (`skill_view`)" in llano
