"""lasecre/digest.py: la cola de lo agrupable y su prosa (0 tokens)."""

from __future__ import annotations

import json
import threading
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from lasecre import digest as dg
from lasecre import linter_estilo

ZONA = ZoneInfo("Europe/Madrid")
T0 = datetime(2026, 12, 8, 10, 0, tzinfo=ZONA)


def _min(n: float) -> datetime:
    return T0 + timedelta(minutes=n)


def _item(clave="raco:APRNS-GIA:lab-9", grupo="raco:APRNS-GIA", titulo="Laboratori 9",
          plazo="2026-12-15T23:59:00+01:00", **extra):
    return dg.ItemDigest(clave=clave, grupo=grupo, titulo=titulo, plazo_iso=plazo, **extra)


def test_ventana_por_defecto():
    assert dg.INACTIVIDAD_MIN == 25 and dg.MAX_ESPERA_MIN == 120


# --- la cola -------------------------------------------------------------------------


def test_cola_vacia_no_da_lotes(tmp_path):
    assert dg.lotes_listos(tmp_path, T0) == []


def test_encolar_es_idempotente_por_clave(tmp_path):
    assert dg.encolar(tmp_path, _item(), T0) is True
    assert dg.encolar(tmp_path, _item(titulo="Laboratori 9 (corregido)"), _min(5)) is False
    [lote] = dg.lotes_listos(tmp_path, _min(40))
    [item] = lote.items
    assert item.titulo == "Laboratori 9 (corregido)"   # la versión nueva sustituye a la vieja


def test_reencolar_lo_mismo_no_alarga_la_espera(tmp_path):
    dg.encolar(tmp_path, _item(), T0)
    dg.encolar(tmp_path, _item(), _min(20))
    assert len(dg.lotes_listos(tmp_path, _min(26))) == 1


def test_sale_tras_25_minutos_sin_novedades(tmp_path):
    dg.encolar(tmp_path, _item(), T0)
    dg.encolar(tmp_path, _item(clave="raco:APRNS-GIA:lab-10", titulo="Laboratori 10"), _min(10))
    assert dg.lotes_listos(tmp_path, _min(34)) == []
    [lote] = dg.lotes_listos(tmp_path, _min(35))
    assert lote.grupo == "raco:APRNS-GIA" and len(lote.items) == 2


def test_tope_duro_de_120_minutos_desde_el_primero(tmp_path):
    for n in range(0, 121, 20):     # una novedad cada 20 min: nunca 25 de calma
        dg.encolar(tmp_path, _item(clave=f"raco:x:{n}", titulo=f"Bústia {n}"), _min(n))
    assert dg.lotes_listos(tmp_path, _min(119)) == []
    [lote] = dg.lotes_listos(tmp_path, _min(120))
    assert len(lote.items) == 7


def test_cada_grupo_tiene_su_ventana(tmp_path):
    dg.encolar(tmp_path, _item(), T0)
    dg.encolar(tmp_path, _item(clave="raco:CAP-GIA:pk", grupo="raco:CAP-GIA", titulo="Pecha Kucha"),
               _min(20))
    assert [l.grupo for l in dg.lotes_listos(tmp_path, _min(30))] == ["raco:APRNS-GIA"]
    assert [l.grupo for l in dg.lotes_listos(tmp_path, _min(50))] == ["raco:APRNS-GIA", "raco:CAP-GIA"]


def test_consumir_quita_solo_lo_enviado(tmp_path):
    dg.encolar(tmp_path, _item(), T0)
    [lote] = dg.lotes_listos(tmp_path, _min(30))
    dg.encolar(tmp_path, _item(clave="raco:APRNS-GIA:lab-10", titulo="Laboratori 10"), _min(31))
    assert dg.consumir(tmp_path, [i.clave for i in lote.items]) == 1
    assert dg.lotes_listos(tmp_path, _min(50)) == []         # el nuevo abre ventana propia
    [lote] = dg.lotes_listos(tmp_path, _min(56))
    assert [i.clave for i in lote.items] == ["raco:APRNS-GIA:lab-10"]
    assert dg.consumir(tmp_path, ["no-existe"]) == 0


def test_lotes_listos_no_consume(tmp_path):
    dg.encolar(tmp_path, _item(), T0)
    assert dg.lotes_listos(tmp_path, _min(30)) == dg.lotes_listos(tmp_path, _min(30))


def test_fichero_0600_atomico_y_tolerante(tmp_path):
    dg.encolar(tmp_path, _item(), T0)
    ruta = tmp_path / dg.FICHERO
    assert ruta.stat().st_mode & 0o777 == 0o600
    assert not list(tmp_path.glob("*.tmp"))
    datos = json.loads(ruta.read_text())
    assert datos["version"] == dg.VERSION
    ruta.write_text("{roto")
    assert dg.lotes_listos(tmp_path, _min(30)) == []
    assert dg.encolar(tmp_path, _item(), _min(31)) is True


def test_encolar_en_paralelo_no_pierde_nada(tmp_path):
    def poner(n):
        dg.encolar(tmp_path, _item(clave=f"k:{n}", titulo=f"T {n}"), T0)

    hilos = [threading.Thread(target=poner, args=(n,)) for n in range(20)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()
    [lote] = dg.lotes_listos(tmp_path, _min(30))
    assert len(lote.items) == 20


def test_un_codigo_nunca_va_a_la_cola(tmp_path):
    with pytest.raises(ValueError):
        dg.encolar(tmp_path, {"clave": "2fa:x", "grupo": "cuentas", "titulo": "Código",
                              "copiar": "483920"}, T0)
    assert not (tmp_path / dg.FICHERO).exists()


def test_encolar_acepta_un_dict(tmp_path):
    dg.encolar(tmp_path, {"clave": "k", "grupo": "upc", "titulo": "Aviso"}, T0)
    [lote] = dg.lotes_listos(tmp_path, _min(30))
    assert lote.items[0].plazo_iso is None


# --- la prosa ------------------------------------------------------------------------


def _lote(*items, grupo="raco:APRNS-GIA"):
    return dg.LoteDigest(grupo=grupo, items=tuple(items), primero=T0.isoformat(),
                         ultimo=T0.isoformat())


def _limpio(texto: str) -> None:
    assert linter_estilo.revisar([texto], aviso=True) == []
    for prohibido in (";", "·", "—"):
        assert prohibido not in texto
    assert not linter_estilo.EMOJI.search(texto)


def test_un_solo_item_en_una_frase():
    texto = dg.formatear_lote(_lote(_item()))
    assert texto == ("En APRNS-GIA hay una novedad en el Racó: Laboratori 9, "
                     "que vence el martes 15 de diciembre a las 23:59.")
    _limpio(texto)


def test_varios_items_ordenados_por_plazo():
    texto = dg.formatear_lote(_lote(
        _item(clave="b", titulo="Laboratori 10", plazo="2026-12-20T23:59:00+01:00"),
        _item(clave="a", titulo="Laboratori 9", plazo="2026-12-15T23:59:00+01:00"),
        _item(clave="c", titulo="Repaso", plazo=None)))
    assert texto.splitlines() == [
        "En APRNS-GIA hay tres novedades en el Racó:",
        "- Laboratori 9, que vence el martes 15 de diciembre a las 23:59.",
        "- Laboratori 10, que vence el domingo 20 de diciembre a las 23:59.",
        "- Repaso, sin plazo publicado.",
    ]
    _limpio(texto)


def test_grupos_conocidos_y_desconocidos():
    upc = dg.formatear_lote(_lote(_item(grupo="upc"), grupo="upc"))
    assert upc.startswith("En la UPC hay una novedad:")
    correo = dg.formatear_lote(_lote(_item(grupo="correo", plazo=None), _item(clave="z", grupo="correo",
                                                                            plazo=None),
                                     grupo="correo"))
    assert correo.startswith("En el correo hay dos novedades:")
    otro = dg.formatear_lote(_lote(_item(grupo="cosas", plazo=None), grupo="cosas"))
    assert otro.startswith("En cosas hay una novedad:")
    for texto in (upc, correo, otro):
        _limpio(texto)


def test_el_texto_limpia_lo_que_trae_el_titulo():
    sucio = _item(titulo="Lab 9; parte 2 · entrega — final", plazo="2026-12-15T23:59:00+01:00")
    texto = dg.formatear_lote(_lote(sucio))
    _limpio(texto)
    assert "Lab 9, parte 2, entrega, final" in texto


def test_un_lote_largo_se_recorta_y_dice_cuantos_faltan():
    items = [_item(clave=f"k{n}", titulo=f"Bústia número {n} con un título bastante largo " * 3,
                   plazo=f"2026-12-{10 + n}T23:59:00+01:00") for n in range(12)]
    texto = dg.formatear_lote(_lote(*items))
    assert texto.startswith("En APRNS-GIA hay 12 novedades en el Racó:")
    assert texto.rstrip().endswith("Y 6 más.")
    _limpio(texto)


def test_formatear_es_determinista():
    lote = _lote(_item(clave="b", titulo="B"), _item(clave="a", titulo="A"))
    assert dg.formatear_lote(lote) == dg.formatear_lote(lote)
