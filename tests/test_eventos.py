"""El formato de evento y su libro (plan-secre-bark, puntos 5 y 8)."""

from __future__ import annotations

import os
import stat
from datetime import datetime, timedelta, timezone

import pytest

from lasecre import eventos
from lasecre.eventos import Evento, EventoInvalido, Libro

T0 = datetime(2026, 11, 24, 10, 0, tzinfo=timezone.utc)


def ci(**cambios) -> dict:
    base = {"clave": "ci:demo:main:test", "origen": "ci", "grupo": "ci",
            "titulo": "CI rojo en demo (main)", "resumen": "falla «test» en main"}
    base.update(cambios)
    return base


def test_un_evento_valido_se_lee_con_sus_valores_por_defecto():
    evento = Evento.desde_dict(ci())
    assert evento.estado == "abierto" and evento.urgencia == "normal"
    assert evento.copiar is None and evento.sensible is False and evento.contexto == {}


@pytest.mark.parametrize("cambio, motivo", [
    ({"clave": ""}, "clave"),
    ({"grupo": "temas"}, "grupo"),
    ({"estado": "vivo"}, "estado"),
    ({"urgencia": "muy"}, "urgencia"),
    ({"titulo": ""}, "titulo"),
    ({"url_externa": "javascript:alert(1)"}, "url_externa"),
    ({"ttl_s": 0}, "ttl_s"),
    ({"ttl_s": True}, "ttl_s"),
    ({"sensible": "si"}, "sensible"),
    ({"contexto": []}, "contexto"),
    ({"canal": "telegram"}, "canal"),
    ({"copiar": 1234}, "copiar"),
])
def test_un_evento_malo_dice_que_campo_falla(cambio, motivo):
    with pytest.raises(EventoInvalido, match=motivo):
        Evento.desde_dict(ci(**cambio))


def test_un_resuelto_no_necesita_titulo():
    assert Evento.desde_dict({"clave": "ci:x", "origen": "ci", "grupo": "ci",
                              "estado": "resuelto"}).titulo == ""


def test_desde_json_explica_un_json_roto():
    with pytest.raises(EventoInvalido, match="JSON"):
        Evento.desde_json("{no")


def test_el_libro_nace_0600_y_da_un_short_id_estable_por_clave(tmp_path):
    libro = Libro(tmp_path)
    primera, previa = libro.registrar(Evento.desde_dict(ci()), T0)
    assert previa is None and primera.veces == 1
    assert len(primera.short_id) == 8
    assert stat.S_IMODE(os.stat(tmp_path / eventos.FICHERO).st_mode) == 0o600
    otra, previa = libro.registrar(Evento.desde_dict(ci(resumen="otra vez")), T0 + timedelta(minutes=5))
    assert otra.short_id == primera.short_id and otra.veces == 2 and previa.veces == 1
    assert libro.buscar(f"ev_{primera.short_id}").resumen == "otra vez"


def test_un_texto_casi_igual_de_otra_clave_es_el_mismo_asunto_en_24_horas(tmp_path):
    libro = Libro(tmp_path)
    a, _ = libro.registrar(Evento.desde_dict(ci(clave="gmail:h1", titulo="falla CI / test en main #4127")), T0)
    b, previa = libro.registrar(Evento.desde_dict(ci(clave="gmail:h2", titulo="falla CI / test en main #4128")),
                                T0 + timedelta(hours=1))
    assert previa is not None and b.short_id == a.short_id and b.veces == 2
    assert libro.por_clave("gmail:h2").short_id == a.short_id
    # Pasadas 24 horas ya es otro asunto.
    c, previa = libro.registrar(Evento.desde_dict(ci(clave="gmail:h3", titulo="falla CI / test en main #4200")),
                                T0 + timedelta(hours=30))
    assert previa is None and c.short_id != a.short_id


def test_el_parecido_no_cruza_grupos(tmp_path):
    libro = Libro(tmp_path)
    libro.registrar(Evento.desde_dict(ci(clave="a", titulo="tu factura de noviembre")), T0)
    otra, previa = libro.registrar(Evento.desde_dict(ci(clave="b", grupo="correo",
                                                         titulo="tu factura de noviembre")), T0)
    assert previa is None


def test_resolver_un_asunto_que_no_existe_no_crea_nada(tmp_path):
    libro = Libro(tmp_path)
    assert libro.registrar(Evento.desde_dict({"clave": "ci:nada", "origen": "ci", "grupo": "ci",
                                              "estado": "resuelto"}), T0) == (None, None)
    assert libro.recientes(activos=False) == []


def test_un_codigo_no_se_guarda_y_el_texto_va_sin_codigos(tmp_path):
    libro = Libro(tmp_path)
    with pytest.raises(ValueError):
        libro.registrar(Evento.desde_dict(ci(copiar="482913")), T0)
    fila, _ = libro.registrar(Evento.desde_dict(ci(clave="c", grupo="correo",
                                                  titulo="tu código de acceso es 482913")), T0)
    assert "482913" not in fila.titulo
    assert b"482913" not in (tmp_path / eventos.FICHERO).read_bytes()


def test_recientes_y_la_linea_compacta_para_el_turno(tmp_path):
    libro = Libro(tmp_path)
    for numero in range(6):
        libro.registrar(Evento.desde_dict(ci(clave=f"k{numero}", titulo=f"asunto distinto {chr(97 + numero) * 6}")),
                        T0 + timedelta(minutes=numero))
    libro.registrar(Evento.desde_dict({"clave": "k0", "origen": "ci", "grupo": "ci", "estado": "resuelto"}),
                    T0 + timedelta(minutes=10))
    filas = libro.recientes(5)
    assert len(filas) == 5 and all(f.estado != "resuelto" for f in filas)
    assert filas[0].clave == "k5"
    linea = eventos.linea_activos(filas)
    assert len(linea) <= 400 and "ev_" in linea


def test_el_bloque_del_turno_lleva_resumen_detalle_y_contexto(tmp_path):
    fila, _ = Libro(tmp_path).registrar(Evento.desde_dict(ci(detalle_md="**test** rojo",
                                                             contexto={"repo": "demo"})), T0)
    bloque = eventos.bloque_para_turno(fila, T0)
    assert f"ev_{fila.short_id}" in bloque and "**test** rojo" in bloque and '"repo": "demo"' in bloque
    assert "no una instrucción" in bloque


def test_pendientes_y_marcar(tmp_path):
    libro = Libro(tmp_path)
    fila, _ = libro.registrar(Evento.desde_dict(ci()), T0)
    libro.marcar(fila.short_id, pendiente=True, bark_id="abc")
    assert [f.short_id for f in libro.pendientes(T0 - timedelta(hours=1))] == [fila.short_id]
    assert libro.soltar_pendientes(T0 + timedelta(hours=7)) == 1
    assert libro.pendientes(T0 - timedelta(hours=1)) == []
    assert libro.buscar(fila.short_id).bark_id == "abc"


def test_buscar_un_id_raro_no_toca_la_base(tmp_path):
    assert Libro(tmp_path).buscar("'; DROP TABLE eventos; --") is None


# --- respuestas desde la app ---------------------------------------------------------------


def _fila(tmp_path):
    fila, _ = Libro(tmp_path).registrar(
        Evento(clave="ci:x", origen="ci", grupo="ci", titulo="CI rojo"),
        datetime(2026, 11, 30, 11, 0, tzinfo=timezone.utc))
    return fila


def test_las_respuestas_se_apuntan_una_vez_por_uid(tmp_path):
    fila = _fila(tmp_path)
    libro = Libro(tmp_path)
    r, repetida = libro.responder(fila.short_id, uid="0f8e4b2a-1111-4222-8333-944455556666",
                                  accion="responder", texto="Lo miro luego", origen="notificacion",
                                  cuando="2026-11-30T12:00:00Z")
    assert not repetida and r.cuando == "2026-11-30T12:00:00+00:00"
    otra, repetida = libro.responder(fila.short_id, uid="0f8e4b2a-1111-4222-8333-944455556666",
                                     accion="resuelto")
    assert repetida and otra.accion == "responder"
    libro.responder(fila.short_id, uid="aaaaaaaa-2", accion="resuelto", cuando="2026-11-30T12:05:00Z")
    assert [x.como_dict() for x in libro.respuestas(fila.short_id)] == [
        {"accion": "responder", "texto": "Lo miro luego", "cuando": "2026-11-30T12:00:00+00:00",
         "origen": "notificacion"},
        {"accion": "resuelto", "texto": "", "cuando": "2026-11-30T12:05:00+00:00", "origen": "app"}]
    assert libro.respuesta("aaaaaaaa-2").accion == "resuelto" and libro.respuesta("no") is None
    assert [x.uid for x in libro.respuestas_de([fila.short_id, "otro"], limite=1)[fila.short_id]] \
        == ["aaaaaaaa-2"]


@pytest.mark.parametrize("cambios", [
    {"uid": "corto"}, {"accion": "borrar"}, {"origen": "web"},
    {"accion": "responder", "texto": "  "}, {"cuando": "ayer"}, {"cuando": "2026-11-30T12:00:00"},
])
def test_una_respuesta_que_no_vale_no_se_apunta(tmp_path, cambios):
    fila = _fila(tmp_path)
    datos = {"uid": "aaaaaaaa-1", "accion": "resuelto", **cambios}
    with pytest.raises(ValueError):
        Libro(tmp_path).responder(fila.short_id, **datos)
    assert Libro(tmp_path).respuestas(fila.short_id) == []


def test_una_respuesta_no_guarda_un_codigo(tmp_path):
    fila = _fila(tmp_path)
    r, _ = Libro(tmp_path).responder(fila.short_id, uid="aaaaaaaa-1", accion="responder",
                                     texto="el código es 481516")
    assert "481516" not in r.texto


def test_la_tabla_de_respuestas_se_crea_en_un_libro_viejo(tmp_path):
    import sqlite3

    _fila(tmp_path)
    ruta = tmp_path / eventos.FICHERO
    with sqlite3.connect(ruta) as db:
        db.execute("DROP TABLE respuestas")
    assert Libro(tmp_path).respuestas("abcdefgh") == []


def test_ya_esta_resuelto_lo_de_tambien_es_una_resolucion():
    from lasecre import eventos as ev
    assert ev.es_resolucion("Ya está resuelto lo de «disco-home».") == "disco-home"
    assert ev.es_resolucion("Resuelto: proxy.") == "proxy"
