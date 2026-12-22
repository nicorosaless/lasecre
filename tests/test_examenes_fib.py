"""Los exámenes de la persona en la FIB (`lasecre_upc.examenes`): lista, Plazos y aviso de 24 h."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from lasecre import plazos_app, presentacion
from lasecre_upc import acciones, examenes, plazos, vigilante_raco
from lasecre_upc.raco import api as raco_api

AHORA = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)


def _examen(id_, asig, inicio, fin, tipus, aules="A5101-102"):
    return {"id": id_, "assig": asig, "aules": aules, "inici": inicio, "fi": fin, "quatr": 1, "curs": 2026,
            "pla": "GIA", "tipus": tipus, "comentaris": ""}


class Api:
    """La forma real de `api.fib.upc.edu/v2` (comprobada el 2026-12-22)."""

    def __init__(self, *_):
        self.pedidas = []

    def get(self, ruta, parametros=None):
        self.pedidas.append((ruta, parametros))
        if ruta == "jo/assignatures":
            return {"count": 2, "results": [{"id": "TVD-GIA", "nom": "Tractament de la Veu"}, {"id": "VO-GIA", "nom": "Visió"}]}
        if ruta == "examens" and parametros == {"assig": "TVD-GIA"}:
            return {"results": [
                _examen(1, "TVD-GIA", "2026-10-29T13:00:00", "2026-10-29T15:00:00", "P"),
                _examen(3, "TVD-GIA", "2027-02-05T15:00:00", "2027-02-05T18:00:00", "R", ""),
                _examen(2, "TVD-GIA", "2027-01-08T11:30:00", "2027-01-08T14:30:00", "F")]}
        if ruta == "examens" and parametros == {"assig": "VO-GIA"}:
            return {"results": [_examen(4, "VO-GIA", "2027-01-11T08:00:00", "2027-01-11T11:00:00", "F", "A6002"),
                                _examen(5, "VO-GIA", None, None, "F")]}
        if ruta == "jo/practiques":
            return {"count": 0, "results": []}
        raise AssertionError(ruta)


def test_solo_los_de_sus_asignaturas_que_no_han_pasado_y_por_fecha():
    lista = examenes.mis_examenes(Api(), AHORA)
    assert [(e["asignatura"], e["tipo"], e["inicio"], e["aulas"]) for e in lista] == [
        ("TVD-GIA", "final", "2027-01-08T11:30:00+01:00", "A5101-102"),
        ("VO-GIA", "final", "2027-01-11T08:00:00+01:00", "A6002"),
        ("TVD-GIA", "reevaluación", "2027-02-05T15:00:00+01:00", "")]
    assert all(e["fuente"] == "El Racó" and e["plazo_confirmado"] for e in lista)
    assert [e["solo_si_suspende"] for e in lista] == [False, False, True]


def test_la_herramienta_los_da_en_una_sola_llamada(monkeypatch):
    monkeypatch.setattr(acciones, "_api_raco", lambda servicio: Api())
    r = acciones.raco_api(None, "jo/examens")
    assert r["ok"] and {e["asignatura"] for e in r["datos"]} == {"TVD-GIA", "VO-GIA"}


def test_se_guardan_y_no_se_piden_en_cada_pasada(tmp_path):
    api = Api()
    examenes.refrescar(tmp_path, api, AHORA)
    n = len(api.pedidas)
    assert examenes.refrescar(tmp_path, api, AHORA + timedelta(minutes=20)) == examenes.leer(tmp_path)
    assert len(api.pedidas) == n
    examenes.refrescar(tmp_path, api, AHORA + timedelta(hours=7))
    assert len(api.pedidas) > n


def test_en_plazos_van_los_seguros_y_no_la_reevaluacion(tmp_path):
    examenes.refrescar(tmp_path, Api(), AHORA)
    filas = [f for _, _, f in plazos.plazos(tmp_path)]
    assert [(f["titulo"], f["tipo"]) for f in filas] == [("Examen final (A5101-102)", "examen"), ("Examen final (A6002)", "examen")]


def test_la_lectura_de_fondo_los_trae(tmp_path, monkeypatch):
    (tmp_path / raco_api.NOMBRE_FICHERO).write_text('{"client_id": "x"}')
    monkeypatch.setattr(raco_api, "ApiRaco", Api)
    informe = vigilante_raco.leer_de_fondo(tmp_path, AHORA)
    assert informe["errores"] == {} and len(examenes.leer(tmp_path)) == 3


def test_el_examen_sale_en_los_hallazgos_y_se_avisa_24_horas_antes(tmp_path, monkeypatch):
    examenes.refrescar(tmp_path, Api(), AHORA)
    filas = plazos_app.plazos(tmp_path, AHORA)["plazos"]
    assert any(f["id"] == "examen:TVD-GIA:2" for f in filas)
    dicho, emitidos = [], []
    monkeypatch.setattr(presentacion, "_decir", lambda raiz, texto, *a: dicho.append(texto))
    presentacion._cambiar(tmp_path, activa=True)
    presentacion.contar_hallazgos(tmp_path, AHORA)
    assert "**Examen final (A5101-102)** de TVD" in dicho[0] and "8 de enero" in dicho[0] and "Lo dice" in dicho[0]
    vispera = datetime(2027, 1, 7, 12, 0, tzinfo=timezone.utc)
    assert presentacion.avisar_plazos(tmp_path, vispera, emitidos.append) == 1
    assert presentacion.avisar_plazos(tmp_path, vispera, emitidos.append) == 0
    assert emitidos[0].titulo.startswith("Examen final (A5101-102) de TVD") and "vence" not in emitidos[0].titulo


def test_la_instancia_con_su_propio_vigilante_tambien_los_guarda_y_los_avisa(tmp_path, monkeypatch, capsys):
    """`scripts/secre-vigilante-raco.py`: sin la proactividad del onboarding, el examen se avisa igual
    (una vez) y lo demás no, que esa instancia ya lo avisa por su cuenta."""
    import importlib.util
    from pathlib import Path

    from lasecre import avisos

    ruta = Path(__file__).resolve().parents[1] / "scripts" / "secre-vigilante-raco.py"
    spec = importlib.util.spec_from_file_location("vigilante_raco_script", ruta)
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    vispera = datetime(2027, 1, 7, 12, 0, tzinfo=timezone.utc)
    emitidos = []

    class Repartidor:
        def __init__(self, *_a, **_k):
            pass

        def emitir(self, evento):
            emitidos.append(evento)
            return "enviado"

    monkeypatch.setattr(raco_api, "ApiRaco", Api)
    monkeypatch.setattr(avisos, "Repartidor", Repartidor)
    monkeypatch.setattr(vigilante_raco, "ahora_utc", lambda: vispera)
    plazos_app.guardar_plazo(tmp_path, {"titulo": "Pagar", "fecha": (vispera + timedelta(hours=3)).isoformat(),
                                        "fuente": "un correo", "plazo_confirmado": True}, ahora=vispera)
    for _ in range(2):
        assert script.main(["--estado", str(tmp_path), "--fuentes", "raco"]) == 0
    assert [e.titulo.split(":")[0] for e in emitidos] == ["Examen final (A5101-102) de TVD-GIA"]
    assert presentacion.activa(tmp_path) is False
