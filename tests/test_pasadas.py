"""Lo que la secre hace sola sin avisar (fase E, 2026-12-07): cada pasada de
un cron queda apuntada y el buenos días la resume en una cita plegada."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from lasecre import pasadas

UTC = timezone.utc
NOCHE = datetime(2026, 12, 7, 2, 10, tzinfo=UTC)


def _apuntar(raiz, cuando, cron="correo-importante", aviso=False, resultado="callado",
             pasos=("miro tu correo",)):
    pasadas.apuntar(raiz, cron=cron, inicio=cuando, fin=cuando + timedelta(seconds=40),
                    pasos=list(pasos), fallos=0, resultado=resultado, aviso=aviso)


def test_cada_pasada_queda_en_una_linea_sin_codigos(tmp_path):
    _apuntar(tmp_path, NOCHE, pasos=["leo el correo: tu código de verificación es 482913"])
    lineas = (tmp_path / pasadas.FICHERO).read_text(encoding="utf-8").splitlines()
    assert len(lineas) == 1
    fila = json.loads(lineas[0])
    assert fila["cron"] == "correo-importante" and fila["resultado"] == "callado"
    assert "482913" not in lineas[0]
    assert (tmp_path / pasadas.FICHERO).stat().st_mode & 0o777 == 0o600


def test_se_rota_y_no_crece_sin_fin(tmp_path, monkeypatch):
    monkeypatch.setattr(pasadas, "MAX_LINEAS", 5)
    for i in range(12):
        _apuntar(tmp_path, NOCHE + timedelta(minutes=i), cron=f"c{i}")
    filas = pasadas.leer(tmp_path)
    assert [f["cron"] for f in filas] == [f"c{i}" for i in range(7, 12)]


def test_lo_viejo_se_olvida(tmp_path):
    _apuntar(tmp_path, NOCHE - timedelta(days=30), cron="viejo")
    _apuntar(tmp_path, NOCHE, cron="nuevo")
    assert [f["cron"] for f in pasadas.leer(tmp_path)] == ["nuevo"]


def test_sin_avisar_solo_cuenta_lo_que_no_le_llego_a_marta(tmp_path):
    _apuntar(tmp_path, NOCHE - timedelta(days=2), cron="anteayer")
    _apuntar(tmp_path, NOCHE, cron="correo-importante")
    _apuntar(tmp_path, NOCHE + timedelta(hours=1), cron="whatsapp-importante", aviso=True,
             resultado="avisado")
    filas = pasadas.sin_avisar(tmp_path, desde=NOCHE - timedelta(hours=10))
    assert [f["cron"] for f in filas] == ["correo-importante"]


def test_la_cita_dice_cuantas_y_se_despliega_con_la_lista(tmp_path):
    _apuntar(tmp_path, NOCHE, pasos=["miro tu correo", "busco en tu memoria"])
    _apuntar(tmp_path, NOCHE + timedelta(hours=1), cron="repaso-cruzado", resultado="fallado")
    html, plano = pasadas.cita(pasadas.leer(tmp_path))
    assert html == ("<blockquote expandable>Esta noche he hecho 2 cosas sin avisarte\n"
                    "03:10 Correo importante, 2 pasos, nada que contarte\n"
                    "04:10 Repaso cruzado, 1 paso, ha fallado</blockquote>")
    assert plano.startswith("Esta noche he hecho 2 cosas sin avisarte\n03:10")


def test_una_sola_cosa_va_en_singular(tmp_path):
    _apuntar(tmp_path, NOCHE)
    assert pasadas.cita(pasadas.leer(tmp_path))[1].startswith(
        "Esta noche he hecho 1 cosa sin avisarte")


def test_un_fichero_roto_no_rompe_nada(tmp_path):
    (tmp_path / pasadas.FICHERO).write_text("{roto\n", encoding="utf-8")
    assert pasadas.leer(tmp_path) == []
    _apuntar(tmp_path, NOCHE)
    assert len(pasadas.leer(tmp_path)) == 1
