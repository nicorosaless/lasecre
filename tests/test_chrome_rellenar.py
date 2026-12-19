"""Un dato pedido a la persona, rellenado en el Chrome de la secre por CDP."""
from __future__ import annotations

import json
import subprocess

from lasecre import chrome as ubuntu
from lasecre.chrome import ChromeLocal as ChromeUbuntu


def test_rellenar_manda_el_valor_por_stdin_y_nunca_por_argv(tmp_path, monkeypatch):
    (tmp_path / "chrome-seguro-tab").write_text("TAB1")
    llamadas = []

    def run(argv, input=None, **_kw):
        llamadas.append((argv, input))
        return subprocess.CompletedProcess(argv, 0, stdout='{"ok": true}', stderr="")

    monkeypatch.setattr(ubuntu.subprocess, "run", run)
    chrome = ChromeUbuntu(tmp_path, registro="chrome-seguro-tab")
    assert chrome.rellenar("#otp", "54321", True) == {"ok": True}
    argv, entrada = llamadas[0]
    assert "54321" not in " ".join(argv)
    peticion = json.loads(entrada)
    assert peticion == {"action": "rellenar", "tab": "TAB1", "selector": "#otp",
                        "texto": "54321", "enter": True}


def test_el_puente_sabe_rellenar_por_selector():
    puente = ubuntu.PUENTE.read_text()
    assert "'rellenar'" in puente
    # El valor entra por Input.insertText, no dentro del JavaScript evaluado.
    trozo = puente[puente.index("request.action === 'rellenar'"):]
    trozo = trozo[: trozo.index("} else if")]
    assert "Input.insertText" in trozo and "request.texto" not in trozo.split("Input.insertText")[0]


def test_tiene_campo_mira_sin_rellenar(tmp_path, monkeypatch):
    (tmp_path / "chrome-secre-tab").write_text("TAB1")
    vistos = []

    def run(argv, input=None, **_kw):
        vistos.append(json.loads(input))
        return subprocess.CompletedProcess(argv, 0, stdout='{"ok": true}', stderr="")

    monkeypatch.setattr(ubuntu.subprocess, "run", run)
    assert ChromeUbuntu(tmp_path).tiene_campo("#otp") is True
    assert '"#otp"' in vistos[0]["javascript"]
    assert ChromeUbuntu(tmp_path / "sin-pestana").tiene_campo("#otp") is False


def test_el_foco_en_un_shadow_root_se_mira_en_su_raiz():
    puente = ubuntu.PUENTE.read_text()
    trozo = puente[puente.index("request.action === 'rellenar'"):]
    assert "getRootNode().activeElement===e" in trozo[: trozo.index("} else if")]
