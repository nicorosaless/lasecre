"""`GET /api/plazos` con plazos generales: frentes (Todoist, Calendar, plazos escritos),
avisos con plazo confirmado, Racó/Atenea y lazos; deduplicados y clasificados. Sin red."""

from __future__ import annotations

import importlib.machinery
import importlib.util
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from lasecre import eventos, lazos
from lasecre_upc import vigilante_raco

RAIZ = Path(__file__).resolve().parent.parent
AHORA = datetime(2026, 12, 10, 9, 0, tzinfo=timezone.utc)


def _modulo():
    ruta = RAIZ / "scripts" / "secre-enlace-t3"
    cargador = importlib.machinery.SourceFileLoader("secre_enlace_t3_plazos", str(ruta))
    spec = importlib.util.spec_from_loader("secre_enlace_t3_plazos", cargador)
    modulo = importlib.util.module_from_spec(spec)
    cargador.exec_module(modulo)
    return modulo


def _iso(dias: float) -> str:
    return (AHORA + timedelta(days=dias)).isoformat()


def _frente(clave, fuente, titulo, vence=None, confirmado=True, dueno="dueno", texto="", estado="abierto"):
    d = {"clave": clave, "fuente": fuente, "titulo": titulo, "dueno": dueno, "estado": estado,
         "desde": _iso(-2), "ultimo_movimiento": _iso(-1), "url": f"https://ejemplo.test/{clave}"}
    if vence is not None:
        d["plazo"] = {"texto": texto, "fuente": {"fuente": fuente, "id": clave},
                      "plazo_confirmado": confirmado, "ancla": "mensaje", "vence": vence}
    return d


def _escenario(raiz: Path):
    estado = vigilante_raco.estado_vacio()
    estado["entregas"] = {
        "atenea:1": {"id": "1", "fuente": "atenea", "asignatura": "IA", "titulo": "Práctica 2",
                     "plazo_iso": _iso(3), "entregada": False, "url": "", "modificada_iso": None},
        "raco:XC:e": {"id": "XC:e", "fuente": "raco", "asignatura": "XC", "titulo": "Examen parcial",
                      "plazo_iso": _iso(6), "entregada": False, "url": "", "modificada_iso": None},
    }
    vigilante_raco.guardar_estado(raiz, estado)
    base = lazos.Lazos(raiz)
    base.abrir("correo", "hilo-ab12", "Respuesta del tribunal", vence_en=AHORA + timedelta(days=4),
               vence=AHORA + timedelta(days=4), vence_fuente="correo del 2026-12-01",
               plazo_confirmado=True, contexto={"cuenta": "upc", "hilo": "ab12cd34ef56ab78"})
    frentes = {
        "generado": AHORA.isoformat(),
        "tu_con_fecha": [
            _frente("todoist:77", "todoist", "Pagar la matrícula", _iso(2)),
            _frente("calendar:ev1", "calendar", "Reunión del grupo de investigación", _iso(1)),
            _frente("correo:upc:9f9f9f9f9f9f9f9f", "correo", "Formulario de la beca", _iso(5),
                    texto="antes del 15 de diciembre"),
            _frente("todoist:viejo", "todoist", "Ya pasó", _iso(-1)),
            _frente("todoist:cerrado", "todoist", "Cerrado", _iso(2), estado="cerrado"),
        ],
        "tu_sin_fecha": [_frente("todoist:sin", "todoist", "Sin fecha")],
        "otros": [
            _frente("correo:upc:ab12cd34ef56ab78", "correo", "Respuesta del tribunal (frente)",
                    _iso(4), dueno="otro", texto="contestaremos antes del lunes"),
            _frente("correo:gmail:1111", "correo", "Supuesto", _iso(3), confirmado=False),
        ],
    }
    (raiz / "frentes.json").write_text(json.dumps(frentes), encoding="utf-8")
    libro = eventos.Libro(raiz)
    plazo = {"texto": "tienes hasta el viernes", "vence": _iso(1.5), "plazo_confirmado": True,
             "fuente": {"fuente": "evento", "id": "ev_x"}}
    libro.registrar(eventos.Evento(clave="gmail:2222333344445555", origen="correo", grupo="correo",
                                   titulo="Firma el convenio de prácticas",
                                   contexto={"plazo": plazo, "gmail_hilo": "2222333344445555"}), AHORA)
    libro.registrar(eventos.Evento(clave="gmail:9f9f9f9f9f9f9f9f", origen="correo", grupo="correo",
                                   titulo="Formulario de la beca (aviso)",
                                   contexto={"plazo": {**plazo, "vence": _iso(5)},
                                             "gmail_hilo": "9f9f9f9f9f9f9f9f"}), AHORA)
    libro.registrar(eventos.Evento(clave="gmail:sinconfirmar", origen="correo", grupo="correo",
                                   titulo="Sin confirmar",
                                   contexto={"plazo": {**plazo, "plazo_confirmado": False}}), AHORA)


def test_plazos_generales_de_todas_las_fuentes(tmp_path):
    _escenario(tmp_path)
    filas = _modulo().plazos(tmp_path, AHORA)["plazos"]
    por = {p["titulo"]: p for p in filas}
    assert set(por) == {"Práctica 2", "Examen parcial", "Respuesta del tribunal", "Pagar la matrícula",
                        "Reunión del grupo de investigación", "Formulario de la beca",
                        "Firma el convenio de prácticas"}
    # nunca sin fecha confirmada ni con fecha inventada
    assert all(p["plazo_confirmado"] and p["fecha"] and p["fuente"] for p in filas)
    assert [p["titulo"] for p in filas][:2] == ["Reunión del grupo de investigación",
                                                "Firma el convenio de prácticas"]


def test_clasificacion_por_categoria_y_tipo(tmp_path):
    _escenario(tmp_path)
    por = {p["titulo"]: p for p in _modulo().plazos(tmp_path, AHORA)["plazos"]}
    esperado = {
        "Práctica 2": ("universidad", "entrega", "Atenea"),
        "Examen parcial": ("universidad", "examen", "El Racó"),
        "Pagar la matrícula": ("tareas", "tarea", "Todoist"),
        "Reunión del grupo de investigación": ("agenda", "invitacion", "Google Calendar"),
        "Formulario de la beca": ("correo", "plazo_escrito", "Gmail"),
        "Respuesta del tribunal": ("correo", "respuesta", "La secre"),
        "Firma el convenio de prácticas": ("correo", "plazo_escrito", "Gmail"),
    }
    assert {t: (p["categoria"], p["tipo"], p["fuente_nombre"]) for t, p in por.items()} == esperado
    assert por["Formulario de la beca"]["cita"] == "antes del 15 de diciembre"
    assert por["Firma el convenio de prácticas"]["cita"] == "tienes hasta el viernes"
    assert por["Pagar la matrícula"]["cita"] == ""


def test_deduplica_con_prioridad_estructurada_lazo_texto(tmp_path):
    """El lazo y el frente del mismo hilo son uno (gana el lazo); el frente de correo
    y el aviso del mismo hilo también (gana el frente, que va antes)."""
    _escenario(tmp_path)
    titulos = [p["titulo"] for p in _modulo().plazos(tmp_path, AHORA)["plazos"]]
    assert "Respuesta del tribunal (frente)" not in titulos
    assert "Formulario de la beca (aviso)" not in titulos
    assert titulos.count("Respuesta del tribunal") == 1


def test_lo_viejo_del_enlace_sigue_igual_y_sin_frentes_ni_libro_no_crea_nada(tmp_path):
    datos = _modulo().plazos(tmp_path, AHORA)
    assert datos == {"ok": True, "plazos": []}
    assert not (tmp_path / eventos.FICHERO).exists()
    (tmp_path / "frentes.json").write_text("{roto", encoding="utf-8")
    assert _modulo().plazos(tmp_path, AHORA)["plazos"] == []


def test_un_aviso_que_anuncia_una_entrega_del_raco_no_la_duplica(tmp_path):
    _escenario(tmp_path)
    libro = eventos.Libro(tmp_path)
    raco = "https://api.fib.upc.edu/v2/jo/practiques"
    estado = vigilante_raco.leer_estado(tmp_path)
    vence = estado["entregas"]["raco:XC:e"]["plazo_iso"]
    for clave, titulo in (("raco:1", "Bústia nueva en XC: Examen parcial"), ("raco:2", "Bústia nueva en XC: Otra cosa")):
        libro.registrar(eventos.Evento(clave=clave, origen="raco", grupo="agenda", titulo=titulo,
                                       url_externa="https://raco.fib.upc.edu/x",
                                       contexto={"plazo": {"texto": "", "vence": vence,
                                                           "plazo_confirmado": True, "fuente": raco}}), AHORA)
    por = {p["titulo"]: p for p in _modulo().plazos(tmp_path, AHORA)["plazos"]}
    assert "Bústia nueva en XC: Examen parcial" not in por
    otra = por["Bústia nueva en XC: Otra cosa"]
    assert (otra["categoria"], otra["fuente_nombre"]) == ("universidad", "El Racó")
