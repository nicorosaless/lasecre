"""Bandeja v2: `cierre`, título corto con `titulo_completo` y cada ocurrencia de «N veces». Sin red."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone

from lasecre import eventos, pagina_aviso

T0 = datetime(2026, 12, 10, 8, 0, tzinfo=timezone.utc)


def _ev(**k):
    base = dict(clave="caja:disco", origen="salud", grupo="caja", titulo="Disco al 91 %")
    return eventos.Evento(**{**base, **k})


def _api(filas):
    return pagina_aviso.api(filas, bot="")["avisos"]


# --- cierre -------------------------------------------------------------------------


def test_la_operacion_de_la_caja_se_cierra_sola_y_lo_demas_es_tuyo(tmp_path, monkeypatch):
    """Decide el origen, no el grupo (datos reales: la mayoría de lo de «CI» son
    correos que piden algo a la persona). Los servicios propios, del legado de la instancia."""
    legado = tmp_path / "legado.json"
    legado.write_text('{"origenes_solo": ["tienda-bonos", "acme-evals"]}')
    monkeypatch.setenv("SECRETARIA_LEGADO", str(legado))
    libro = eventos.Libro(tmp_path)
    casos = {
        ("caja", "caja"): "solo", ("ci", "ci"): "solo", ("t3", "t3"): "solo",
        ("equnovo", "tienda-bonos"): "solo", ("ci", "acme-evals"): "solo",
        ("ci", "correo-importante"): "tu", ("correo", "correo-importante"): "tu",
        ("agenda", "lazos"): "tu", ("cuentas", "correo-importante"): "tu", ("equnovo", "equnovo"): "tu",
    }
    for i, (grupo, origen) in enumerate(casos):
        libro.registrar(_ev(clave=f"k:{i}", grupo=grupo, origen=origen,
                            titulo=f"Asunto distinto número {i} {grupo} {origen}"), T0)
    por = {(a["grupo"], a["productor"]): a["cierre"] for a in _api(libro.recientes(limite=20))}
    assert por == casos


# --- títulos --------------------------------------------------------------------------


def test_recortar_titulo_en_frontera_de_palabra():
    corto = "CI rojo en main"
    assert pagina_aviso.recortar_titulo(corto) == corto
    largo = ("El servicio de sincronización de calendarios no responde desde esta mañana y "
             "reintenta cada cinco minutos")
    hecho = pagina_aviso.recortar_titulo(largo)
    assert len(hecho) <= 71 and hecho.endswith("…")
    assert largo.startswith(hecho[:-1].rstrip())
    assert not hecho[:-1].endswith(" ")
    assert hecho[:-1].split()[-1] in largo.split()  # no parte una palabra
    sin_espacios = "x" * 120
    assert pagina_aviso.recortar_titulo(sin_espacios) == "x" * 70 + "…"


def test_la_api_manda_el_titulo_entero(tmp_path):
    libro = eventos.Libro(tmp_path)
    largo = ("Gmail: la profesora de la asignatura pide confirmar la asistencia a la revisión "
             "del examen parcial antes del viernes")
    libro.registrar(_ev(clave="gmail:1", grupo="correo", titulo=largo), T0)
    [a] = _api(libro.recientes())
    # el título viaja entero (d9341d0): la app lo corta con sus líneas
    assert a["titulo"] == a["titulo_completo"] == largo
    libro.registrar(_ev(clave="gmail:2", grupo="correo", titulo="Corto"), T0)
    corto = next(x for x in _api(libro.recientes()) if x["titulo"] == "Corto")
    assert corto["titulo_completo"] == "Corto"


# --- ocurrencias ------------------------------------------------------------------------


def test_cada_repeticion_se_apunta_con_su_hora_y_su_texto(tmp_path):
    libro = eventos.Libro(tmp_path)
    for i, pct in enumerate((91, 93, 95)):
        libro.registrar(_ev(titulo=f"Disco al {pct} %", resumen=f"Quedan {9 - i} GB"),
                        T0 + timedelta(minutes=10 * i))
    fila = libro.por_clave("caja:disco")
    assert fila.veces == 3
    ocu = libro.ocurrencias(fila.short_id)
    assert [o["cuando"] for o in ocu] == [(T0 + timedelta(minutes=10 * i)).isoformat() for i in range(3)]
    assert [o["titulo"] for o in ocu] == ["Disco al 91 %", "Disco al 93 %", "Disco al 95 %"]
    assert ocu[2]["resumen"] == "Quedan 7 GB"


def test_un_resuelto_no_es_una_ocurrencia_y_un_codigo_no_se_apunta(tmp_path):
    libro = eventos.Libro(tmp_path)
    libro.registrar(_ev(titulo="Tu código es 482913"), T0)
    libro.registrar(_ev(estado="resuelto", titulo="Disco bien"), T0 + timedelta(minutes=1))
    ocu = libro.ocurrencias(libro.por_clave("caja:disco").short_id)
    assert len(ocu) == 1 and "482913" not in ocu[0]["titulo"]


def test_se_podan_a_las_ultimas_50(tmp_path):
    libro = eventos.Libro(tmp_path)
    for i in range(60):
        libro.registrar(_ev(), T0 + timedelta(seconds=i))
    fila = libro.por_clave("caja:disco")
    ocu = libro.ocurrencias(fila.short_id, limite=500)
    assert len(ocu) == eventos.MAX_OCURRENCIAS == 50
    assert ocu[-1]["cuando"] == (T0 + timedelta(seconds=59)).isoformat()
    assert fila.veces == 60


def test_la_migracion_es_idempotente_sobre_un_libro_viejo(tmp_path):
    ruta = tmp_path / eventos.FICHERO
    viejo = sqlite3.connect(ruta)
    viejo.executescript(eventos._ESQUEMA.split("CREATE TABLE IF NOT EXISTS ocurrencias")[0])
    viejo.execute(
        "INSERT INTO eventos (short_id, clave, origen, grupo, estado, urgencia, titulo, veces, "
        "primera, ultima) VALUES ('abcdefgh', 'caja:x', 'salud', 'caja', 'abierto', 'normal', "
        "'Viejo', 6, ?, ?)", (T0.isoformat(), (T0 + timedelta(hours=3)).isoformat()))
    viejo.commit()
    viejo.close()
    libro = eventos.Libro(tmp_path)
    assert libro.ocurrencias("abcdefgh") == []
    assert eventos.Libro(tmp_path).ocurrencias("abcdefgh") == []  # dos veces, igual


def test_vista_de_ocurrencias_dice_la_verdad_de_lo_viejo(tmp_path):
    libro = eventos.Libro(tmp_path)
    libro.registrar(_ev(), T0)
    fila = libro.por_clave("caja:disco")
    with sqlite3.connect(libro.ruta) as db:  # un aviso de antes: 6 veces y nada apuntado
        db.execute("UPDATE eventos SET veces = 6 WHERE short_id = ?", (fila.short_id,))
        db.execute("DELETE FROM ocurrencias")
    vista = pagina_aviso.ocurrencias_api(libro.buscar(fila.short_id), [])
    assert vista["veces"] == 6 and vista["ocurrencias"] == [] and vista["sin_detalle"] == 6
    assert vista["primera"] == T0.isoformat()
    libro.registrar(_ev(titulo="Disco al 97 %"), T0 + timedelta(hours=1))
    fila = libro.buscar(fila.short_id)
    vista = pagina_aviso.ocurrencias_api(fila, libro.ocurrencias(fila.short_id))
    assert vista["veces"] == 7 and vista["sin_detalle"] == 6
    assert [o["titulo"] for o in vista["ocurrencias"]] == ["Disco al 97 %"]


def test_tras_reabrirse_solo_salen_las_de_esta_vez(tmp_path):
    libro = eventos.Libro(tmp_path)
    for i in range(3):
        libro.registrar(_ev(), T0 + timedelta(minutes=i))
    libro.registrar(_ev(estado="resuelto"), T0 + timedelta(minutes=5))
    libro.registrar(_ev(titulo="Disco al 99 %"), T0 + timedelta(minutes=9))
    fila = libro.por_clave("caja:disco")
    vista = pagina_aviso.ocurrencias_api(fila, libro.ocurrencias(fila.short_id))
    assert fila.veces == 1 and vista["sin_detalle"] == 0
    assert [o["titulo"] for o in vista["ocurrencias"]] == ["Disco al 99 %"]
