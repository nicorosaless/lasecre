"""Al volver de un aviso, la secre empieza por cómo está el origen ahora (plan-avisos-app, fase 0)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from lasecre import estado_vivo, eventos

AHORA = datetime(2026, 11, 29, 9, 0, tzinfo=timezone.utc)
FALLO = AHORA - timedelta(hours=1)


def fila(tmp_path, **datos) -> eventos.Fila:
    base = {"clave": "ci:demo/app:main:CI", "origen": "ci", "grupo": "ci", "titulo": "CI rojo",
            "contexto": {"repo": "demo/app", "rama": "main", "workflow": "CI"}}
    base.update(datos)
    hecha, _ = eventos.Libro(tmp_path).registrar(eventos.Evento.desde_dict(base), FALLO)
    return hecha


def gh_que_da(status="completed", conclusion="success", hace=timedelta(minutes=12)):
    llamadas = []

    def gh(argumentos):
        llamadas.append(argumentos)
        cuando = (AHORA - hace).isoformat().replace("+00:00", "Z")
        return [{"status": status, "conclusion": conclusion, "createdAt": cuando,
                 "updatedAt": cuando, "url": "https://github.com/demo/app/actions/runs/1"}]

    gh.llamadas = llamadas
    return gh


def nada(*_):
    raise AssertionError("no tocaba")


def test_ci_ya_en_verde_lo_dice_y_se_puede_resolver(tmp_path):
    gh = gh_que_da()
    hecho = estado_vivo.revisar(fila(tmp_path), gh=gh, gmail=nada, ahora=AHORA)
    assert "verde" in hecho.linea and "hace 12 min" in hecho.linea
    assert hecho.resuelto and hecho.motivo == "verde"
    assert gh.llamadas[0][:8] == ["run", "list", "-R", "demo/app", "-b", "main", "-w", "CI"]
    assert estado_vivo.comprobar(fila(tmp_path), gh=gh, gmail=nada, ahora=AHORA) == hecho.linea


@pytest.mark.parametrize("status, conclusion, dice", [
    ("completed", "failure", "sigue en rojo"),
    ("in_progress", "", "en curso"),
    ("queued", "", "en curso"),
    ("completed", "cancelled", "cancelled"),
])
def test_ci_rojo_o_en_curso_no_se_resuelve(tmp_path, status, conclusion, dice):
    hecho = estado_vivo.revisar(fila(tmp_path), gh=gh_que_da(status, conclusion), gmail=nada,
                                ahora=AHORA)
    assert dice in hecho.linea and not hecho.resuelto


def test_un_verde_anterior_al_fallo_no_resuelve(tmp_path):
    hecho = estado_vivo.revisar(fila(tmp_path), gh=gh_que_da(hace=timedelta(hours=3)),
                                gmail=nada, ahora=AHORA)
    assert not hecho.resuelto


@pytest.mark.parametrize("mensajes, dice, resuelto", [
    ([{"labelIds": ["INBOX"], "messageTimestamp": "1"},
      {"labelIds": ["SENT"], "messageTimestamp": "2"}], "has contestado", True),
    ([{"labelIds": ["UNREAD"], "messageTimestamp": "1"}], "está archivado", True),
    ([{"labelIds": ["INBOX", "UNREAD"], "messageTimestamp": "1"}],
     "sigue sin contestar en la bandeja", False),
])
def test_correo_y_cuentas_miran_el_hilo(tmp_path, mensajes, dice, resuelto):
    pedidos = []

    def gmail(hilo):
        pedidos.append(hilo)
        return mensajes

    for grupo in ("correo", "cuentas"):
        f = fila(tmp_path, clave=f"gmail:h-{grupo}", origen="correo", grupo=grupo,
                 titulo=f"aviso de {grupo}", contexto={"gmail_hilo": f"h-{grupo}"})
        hecho = estado_vivo.revisar(f, gh=nada, gmail=gmail, ahora=AHORA)
        assert dice in hecho.linea and hecho.resuelto is resuelto
    assert pedidos == ["h-correo", "h-cuentas"]


def test_un_correo_viejo_sin_contexto_usa_el_hilo_de_la_clave(tmp_path):
    f = fila(tmp_path, clave="gmail:viejo", origen="correo", grupo="correo", contexto={})
    hecho = estado_vivo.revisar(f, gh=nada, gmail=lambda h: [{"labelIds": ["INBOX"]}], ahora=AHORA)
    assert "bandeja" in hecho.linea


def test_sin_saber_o_si_falla_devuelve_vacio(tmp_path):
    def roto(*_):
        raise RuntimeError("sin red")

    assert estado_vivo.comprobar(fila(tmp_path), gh=roto, gmail=roto, ahora=AHORA) == ""
    sin_datos = fila(tmp_path, clave="t3:x", origen="t3", grupo="t3", titulo="hilo ✅",
                     contexto={"threadId": "x"})
    assert estado_vivo.comprobar(sin_datos, gh=nada, gmail=nada, ahora=AHORA) == ""
    assert estado_vivo.comprobar(fila(tmp_path), gh=lambda _a: [], gmail=nada, ahora=AHORA) == ""


def test_el_bloque_del_turno_lleva_el_estado_comprobado(tmp_path):
    bloque = eventos.bloque_para_turno(fila(tmp_path), AHORA, estado="CI: ya está en verde.")
    assert "Estado comprobado ahora: CI: ya está en verde." in bloque
    assert "Estado comprobado" not in eventos.bloque_para_turno(fila(tmp_path), AHORA)
