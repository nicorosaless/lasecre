"""La auditoría: el runtime T3 sondeado y las vigilancias pendientes."""
from __future__ import annotations

from dataclasses import fields
from datetime import timedelta

from lasecre.auditoria import Auditoria, auditar, resumen_texto
from lasecre.vigilancias import EstadoVigilancia, TipoVigilancia, Vigilancia


def test_t3_sonda_el_binario_pineado(tmp_path, t0):
    t3 = tmp_path / ".t3"
    runner = t3 / "ssh-launch" / "x" / "run-t3.sh"
    runner.parent.mkdir(parents=True)
    runner.write_text("#!/bin/sh\nT3_ARCHIVE_VERSION='9.9.9'\n")
    binario = t3 / "runtime" / "versions" / "9.9.9" / "t3"
    binario.parent.mkdir(parents=True)
    binario.write_text("fake")

    def corre(argv):
        return 0, "t3 v9.9.9"

    informe = auditar(t0, t3_home=t3, corre=corre)
    assert informe.t3["estado"] == "ok"
    assert informe.t3["version"] == "9.9.9"


def test_t3_sin_runner_lo_dice(tmp_path, t0):
    t3 = tmp_path / ".t3"
    t3.mkdir()
    assert auditar(t0, t3_home=t3).t3["estado"] == "sin runner"


def test_el_resumen_cabe_en_un_telegram(tmp_path, t0):
    vigilancia = Vigilancia(
        id="v1",
        tipo=TipoVigilancia.PID,
        objetivo="4321",
        descripcion="build",
        estado=EstadoVigilancia.VIVA,
        creada_en=t0,
        expira_en=t0 + timedelta(days=1),
    )
    texto = resumen_texto(
        auditar(t0, t3_home=tmp_path / "nada", vigilancias=(vigilancia,)), t0
    )
    assert "T3" in texto
    assert "• build (proceso 4321)" in texto


def test_devin_ya_no_sale_en_la_auditoria(tmp_path, t0):
    # Devin salió de la caja: ni campos en el informe ni sección en /sesiones.
    informe = auditar(t0, t3_home=tmp_path / "nada")
    assert [f.name for f in fields(Auditoria)] == ["t3", "vigilancias"]
    assert "devin" not in resumen_texto(informe, t0).lower()
