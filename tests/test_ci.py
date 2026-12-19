"""El aviso de CI se borra solo al volver a verde (plan-secre-bark, punto 11)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from lasecre import avisos, bark, ci, eventos, productores
from tests.bark_falso import CLAVE, BarkFalso

AHORA = datetime(2026, 11, 24, 9, 0, tzinfo=timezone.utc)
ASUNTO = "[org-demo/proyecto-demo] Run failed: CI - main (3f9a2c1)"


@pytest.fixture
def servidor():
    falso = BarkFalso()
    yield falso
    falso.cerrar()


@pytest.fixture
def rep(tmp_path, servidor):
    return avisos.Repartidor(tmp_path, reloj=lambda: AHORA, bot="secre_bot", reglas=[],
                             bark=bark.Bark(bark.Config(servidor.url, CLAVE)), telegram=object())


class Gh:
    def __init__(self, conclusion="success", cuando=AHORA + timedelta(minutes=3), falla=False):
        self.llamadas, self.conclusion, self.cuando, self.falla = [], conclusion, cuando, falla

    def __call__(self, argumentos):
        self.llamadas.append(argumentos)
        if self.falla:
            raise RuntimeError("gh: sin acceso")
        return [{"status": "completed", "conclusion": self.conclusion,
                 "createdAt": self.cuando.isoformat().replace("+00:00", "Z")}]


def abrir(rep):
    evento = productores.evento_de_actions(ASUNTO, "GitHub <notifications@github.com>")
    assert rep.emitir(evento) == "enviado"


def test_al_volver_a_verde_se_borra_la_notificacion(rep, servidor):
    abrir(rep)
    gh = Gh()
    assert ci.sondear(rep, AHORA + timedelta(minutes=5), gh) == ["ci:org-demo/proyecto-demo:main:CI"]
    assert gh.llamadas[0][:8] == ["run", "list", "-R", "org-demo/proyecto-demo", "-b", "main",
                                  "-w", "CI"]
    assert servidor.recibidos[-1] == {"id": bark.id_de("ci:org-demo/proyecto-demo:main:CI"),
                                      "delete": "1"}
    assert eventos.Libro(rep.raiz).por_clave("ci:org-demo/proyecto-demo:main:CI").estado == "resuelto"


@pytest.mark.parametrize("gh", [Gh(conclusion="failure"), Gh(cuando=AHORA - timedelta(hours=1)),
                                Gh(falla=True)])
def test_sigue_rojo_o_un_verde_viejo_o_sin_acceso_no_borra_nada(rep, servidor, gh):
    abrir(rep)
    assert ci.sondear(rep, AHORA + timedelta(minutes=5), gh) == []
    assert len(servidor.recibidos) == 1


def test_solo_sondea_cada_cinco_minutos(rep):
    abrir(rep)
    gh = Gh(conclusion="failure")
    ci.sondear(rep, AHORA, gh)
    ci.sondear(rep, AHORA + timedelta(minutes=2), gh)
    ci.sondear(rep, AHORA + timedelta(minutes=6), gh)
    assert len(gh.llamadas) == 2


def test_un_ci_sin_repo_no_se_sondea(rep):
    rep.emitir(eventos.Evento.desde_dict({"clave": "cron:x", "origen": "cron", "grupo": "ci",
                                          "titulo": "Ha fallado el cron x"}))
    gh = Gh()
    assert ci.sondear(rep, AHORA, gh) == [] and gh.llamadas == []
