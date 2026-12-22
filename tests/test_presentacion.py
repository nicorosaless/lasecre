"""Lo que la secre dice por su cuenta (`lasecre.presentacion`), con el lector de verdad."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from lasecre import apns, chat_app, lector, modulo, plazos_app, presentacion
from tests.test_lector import AHORA, Composio, correo

MANANA_8 = datetime(2026, 12, 18, 7, 5, tzinfo=timezone.utc)      # 8:05 en Madrid


class Repartidor:
    def __init__(self):
        self.eventos = []

    def emitir(self, evento):
        self.eventos.append(evento)
        return "enviado"


@pytest.fixture
def caja(tmp_path, monkeypatch):
    monkeypatch.setattr(lector, "de_modulos", lambda raiz, ahora: {})
    avisos = []
    monkeypatch.setattr(apns, "avisar_naru", lambda raiz, destino, titulo, clave, **k: avisos.append(titulo) or True)

    class Caja:
        raiz = tmp_path
        rep = Repartidor()
        al_iphone = avisos

        def leer(self, composio, ahora=AHORA):
            return lector.entera(tmp_path, composio.fuentes() if composio else None, ahora, repartidor=self.rep)

        def chat(self):
            return [e["texto"] for e in chat_app.DiarioChat(tmp_path).desde(0)]

    return Caja()


PIDE = correo("m1", "h1", "Presupuesto de la reforma", "¿Me puedes confirmar el presupuesto?", AHORA - timedelta(days=1))


def _plazo(raiz, titulo, vence):
    plazos_app.guardar_plazo(raiz, {"titulo": titulo, "fecha": vence.isoformat(), "fuente": "el PDF del máster",
                                    "plazo_confirmado": True}, ahora=AHORA)


def test_sin_onboarding_v2_no_dice_nada(caja):
    r = caja.leer(Composio(correos=[PIDE]))
    assert "dicho" not in r and caja.chat() == [] and caja.rep.eventos == []


def test_presenta_y_cuenta_lo_que_ha_encontrado_una_vez(caja):
    presentacion.presentar(caja.raiz, "Marta", ["Gmail", "Calendar"], AHORA)
    _plazo(caja.raiz, "Entregar la memoria", AHORA + timedelta(days=4))
    caja.leer(Composio(correos=[PIDE]))
    hola, hallazgos = caja.chat()
    assert "leer Gmail y Calendar" in hola
    assert "**Entregar la memoria**: el lunes 21 de diciembre a las 10:00. Lo dice " in hallazgos
    assert "**Ana Pérez** espera respuesta: Presupuesto de la reforma." in hallazgos
    assert hallazgos.endswith("¿Te preparo la respuesta a Ana Pérez?")
    assert caja.al_iphone == ["Ya he leído lo tuyo"]
    caja.leer(Composio(correos=[PIDE]), AHORA + timedelta(minutes=20))
    assert len(caja.chat()) == 2


def test_sin_nada_lo_dice_y_no_inventa(caja):
    presentacion.presentar(caja.raiz, "", ["Gmail"], AHORA)
    caja.leer(Composio())
    assert "No veo plazos" in caja.chat()[1] and "¿Te preparo" not in caja.chat()[1]


def test_si_no_ha_podido_leer_no_dice_que_no_hay_nada(caja):
    presentacion.presentar(caja.raiz, "", ["Gmail"], AHORA)
    roto = Composio(falla=["GMAIL_FETCH_EMAILS"])
    caja.leer(roto)
    assert len(caja.chat()) == 1
    for minutos in (70, 90):
        caja.leer(roto, AHORA + timedelta(minutes=minutos))
    assert len(caja.chat()) == 2 and "no consigo leer" in caja.chat()[1]
    caja.leer(Composio(correos=[PIDE]), AHORA + timedelta(hours=2))
    assert "Ana Pérez" in caja.chat()[2]


def test_la_primera_pasada_no_suena_y_despues_un_correo_nuevo_si(caja):
    presentacion.presentar(caja.raiz, "", ["Gmail"], AHORA)
    caja.leer(Composio(correos=[PIDE]))
    assert caja.rep.eventos == []
    nuevo = correo("m2", "h2", "¿Vienes el sábado?", "¿Me confirmas si vienes?", AHORA + timedelta(minutes=10),
                   de="Luis <luis@example.com>")
    caja.leer(Composio(correos=[nuevo]), AHORA + timedelta(minutes=20))
    assert [e.grupo for e in caja.rep.eventos] == ["correo"] and "Luis" in caja.rep.eventos[0].titulo


def test_resumen_de_las_ocho_una_vez_y_solo_si_hay_algo(caja):
    presentacion.presentar(caja.raiz, "", ["Gmail"], AHORA)
    caja.leer(Composio(correos=[PIDE]))
    caja.leer(Composio(), MANANA_8 - timedelta(minutes=10))
    assert len(caja.chat()) == 2
    for minutos in (0, 20):
        caja.leer(Composio(), MANANA_8 + timedelta(minutes=minutos))
    assert len(caja.chat()) == 3 and caja.chat()[2].startswith("Buenos días.") and "Ana Pérez" in caja.chat()[2]
    assert caja.al_iphone[-1] == "Tienes el resumen de hoy"


def test_avisa_24_horas_antes_una_vez_y_otra_si_se_mueve(caja):
    presentacion.presentar(caja.raiz, "", ["Gmail"], AHORA)
    _plazo(caja.raiz, "Pagar la matrícula", AHORA + timedelta(hours=30))
    caja.leer(Composio())
    assert caja.rep.eventos == []
    for horas in (7, 8):
        caja.leer(Composio(), AHORA + timedelta(hours=horas))
    (aviso,) = caja.rep.eventos
    assert "Pagar la matrícula" in aviso.titulo and "mañana a las 16:00" in aviso.titulo and aviso.urgencia == "alta"
    assert aviso.contexto["plazo"]["plazo_confirmado"] is True and aviso.resumen.startswith("Lo dice ")


def test_la_nota_llega_al_turno_siguiente_y_se_gasta(caja):
    presentacion.presentar(caja.raiz, "Marta", ["Gmail"], AHORA)
    assert "Soy tu secre" in presentacion.recoger_nota(caja.raiz, AHORA + timedelta(minutes=1))
    assert presentacion.recoger_nota(caja.raiz, AHORA) == ""
    presentacion.presentar(caja.raiz, "Marta", ["Gmail"], AHORA)
    assert presentacion.recoger_nota(caja.raiz, AHORA + timedelta(days=2)) == ""


def test_un_modulo_que_falla_no_para_el_lector(tmp_path, monkeypatch):
    from types import SimpleNamespace

    def roto(raiz, ahora):
        raise RuntimeError("x")

    monkeypatch.setattr(modulo, "MODULOS", {"a": SimpleNamespace(nombre="a", lector=roto),
                                            "b": SimpleNamespace(nombre="b", lector=lambda r, a: {"leidas": ["b"]}),
                                            "c": SimpleNamespace(nombre="c", lector=None)})
    assert lector.de_modulos(tmp_path, AHORA) == {"a": {"errores": {"a": "RuntimeError"}}, "b": {"leidas": ["b"]}}


@pytest.mark.parametrize("asunto, sale", [
    ("Re: Presupuesto", "Presupuesto."),
    ("RE: FW: ¿Quedamos?", "¿Quedamos?"),
    ("Re: [Pangram Research Collaboration] API access request: ProsaBench-ES Spanish AI detectio",
     "[Pangram Research Collaboration] API access request:…"),
])
def test_el_asunto_va_sin_re_y_nunca_cortado_a_media_palabra(asunto, sale):
    assert presentacion._asunto(asunto) == sale
