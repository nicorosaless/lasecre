"""Borradores de Gmail en su hilo, sin enviar nunca (Ola 1, W2)."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from lasecre import borradores
from lasecre.composio import AppError, ComposioError

MODULO = Path(__file__).resolve().parent.parent / "lasecre" / "borradores.py"


class ComposioFalso:
    """Apunta cada llamada y devuelve la `data` que le toque."""

    def __init__(self, *respuestas):
        self.respuestas = list(respuestas)
        self.llamadas = []

    def __call__(self, slug, datos, cuenta):
        self.llamadas.append((slug, datos, cuenta))
        respuesta = self.respuestas.pop(0)
        if isinstance(respuesta, Exception):
            raise respuesta
        return respuesta



@pytest.fixture(autouse=True)
def correos_de_las_cuentas(monkeypatch):
    """El correo de cada alias de cuenta (`borradores._email_de`), de ejemplo."""
    monkeypatch.setenv("SECRETARIA_EMAIL_GOOGLE", "marta@gmail.com")
    monkeypatch.setenv("SECRETARIA_EMAIL_UPC", "marta@uni.example")


def creado(draft="r-5531468907231", mensaje="19a0b1c2d3e4", hilo="18c2f0a9b1"):
    # La forma anidada de Gmail que devuelve Composio.
    return {"id": draft, "message": {"id": mensaje, "threadId": hilo, "labelIds": ["DRAFT"]}}


def test_un_borrador_nuevo_va_con_asunto_y_cuerpo_y_nunca_envia():
    composio = ComposioFalso(creado(hilo="nuevo1"))
    salida = borradores.crear_borrador("ana@upc.edu", "Memoria", "Hola Ana", ejecutar=composio)
    [(slug, datos, cuenta)] = composio.llamadas
    assert slug == "GMAIL_CREATE_EMAIL_DRAFT" and cuenta == "google"
    assert datos == {"recipient_email": "ana@upc.edu", "subject": "Memoria", "body": "Hola Ana",
                     "user_id": "me"}
    assert salida["ok"] is True and salida["draft_id"] == "r-5531468907231"
    assert salida["message_id"] == "19a0b1c2d3e4" and salida["thread_id"] == "nuevo1"
    assert salida["cuenta"] == "google" and salida["cuenta_email"] == "marta@gmail.com"
    assert salida["url"] == "https://mail.google.com/mail/u/marta@gmail.com/#drafts?compose=19a0b1c2d3e4"
    assert "SEND" not in slug


def test_el_enlace_nunca_es_el_display_url_roto():
    composio = ComposioFalso({**creado(), "display_url": "https://mail.google.com/mail/u/0/#drafts/r-5531468907231"})
    salida = borradores.crear_borrador("ana@upc.edu", "Memoria", "Hola", ejecutar=composio)
    assert "#drafts/r-" not in salida["url"] and "/u/0/" not in salida["url"]


def test_una_respuesta_va_en_su_hilo_y_sin_asunto():
    """Con asunto, Composio abre un hilo nuevo aunque lleve `thread_id`: el
    asunto lo pone Gmail («Re: …» del hilo)."""
    composio = ComposioFalso(creado(hilo="18c2f0a9b1"))
    salida = borradores.crear_borrador("ana@upc.edu", "Re: Memoria", "Vale", cuenta="upc",
                                       thread_id="18c2f0a9b1", ejecutar=composio)
    [(_, datos, cuenta)] = composio.llamadas
    assert cuenta == "upc" and datos["thread_id"] == "18c2f0a9b1"
    assert "subject" not in datos and datos["timezone"] == "Europe/Madrid"
    assert salida["thread_id"] == "18c2f0a9b1"
    assert salida["cuenta_email"] == "marta@uni.example"
    assert "en el hilo 18c2f0a9b1" in salida["nota"]


@pytest.mark.parametrize("asunto, kwargs", [
    ("Re: Memoria", {}),
    ("RE: memoria", {}),
    ("Memoria", {"es_respuesta": True}),
])
def test_una_respuesta_sin_hilo_no_se_crea_suelta(asunto, kwargs):
    composio = ComposioFalso()
    with pytest.raises(AppError, match="thread_id"):
        borradores.crear_borrador("ana@upc.edu", asunto, "Vale", ejecutar=composio, **kwargs)
    assert composio.llamadas == []


def test_responder_a_un_mensaje_busca_su_hilo_primero():
    composio = ComposioFalso({"messageId": "m9", "threadId": "hilo9"}, creado(hilo="hilo9"))
    salida = borradores.crear_borrador("ana@upc.edu", "Re: x", "Vale",
                                       responder_a_message_id="m9", ejecutar=composio)
    (slug1, datos1, _), (slug2, datos2, _) = composio.llamadas
    assert slug1 == "GMAIL_FETCH_MESSAGE_BY_MESSAGE_ID" and datos1["message_id"] == "m9"
    assert datos1["format"] == "metadata"
    assert slug2 == "GMAIL_CREATE_EMAIL_DRAFT" and datos2["thread_id"] == "hilo9"
    assert salida["thread_id"] == "hilo9"


def test_responder_a_un_mensaje_sin_hilo_no_crea_nada():
    composio = ComposioFalso({"messageId": "m9"})
    with pytest.raises(AppError, match="hilo"):
        borradores.crear_borrador("ana@upc.edu", "Re: x", "Vale", responder_a_message_id="m9",
                                  ejecutar=composio)
    assert [l[0] for l in composio.llamadas] == ["GMAIL_FETCH_MESSAGE_BY_MESSAGE_ID"]


def test_si_gmail_no_encuentra_el_hilo_lo_dice():
    """Composio no falla con un hilo que no existe: crea el borrador suelto."""
    composio = ComposioFalso(creado(hilo="otro"))
    salida = borradores.crear_borrador("ana@upc.edu", "", "Vale", thread_id="18c2f0a9b1",
                                       ejecutar=composio)
    assert salida["ok"] is True and salida["thread_id"] == "otro"
    assert "suelto" in salida["nota"] and "18c2f0a9b1" in salida["nota"]


def test_cc_separado_por_comas_va_como_lista():
    composio = ComposioFalso(creado())
    borradores.crear_borrador("ana@upc.edu", "x", "y", cc="b@x.es, c@x.es", ejecutar=composio)
    assert composio.llamadas[0][1]["cc"] == ["b@x.es", "c@x.es"]


def test_la_respuesta_puede_venir_envuelta_en_response_data():
    composio = ComposioFalso({"response_data": creado(mensaje="m5", hilo="h5")})
    salida = borradores.crear_borrador("ana@upc.edu", "x", "y", ejecutar=composio)
    assert salida["message_id"] == "m5" and salida["thread_id"] == "h5"
    assert salida["url"].endswith("#drafts?compose=m5")


def test_sin_message_id_el_enlace_abre_el_hilo_y_sin_nada_los_borradores():
    salida = borradores.crear_borrador("a@b.c", "x", "y", ejecutar=ComposioFalso({"id": "r-1",
                                       "message": {"threadId": "h5"}}))
    assert salida["url"] == "https://mail.google.com/mail/u/marta@gmail.com/#all/h5"
    salida = borradores.crear_borrador("a@b.c", "x", "y", ejecutar=ComposioFalso({"id": "r-1"}))
    assert salida["url"] == "https://mail.google.com/mail/u/marta@gmail.com/#drafts"


def test_cuenta_email_explicita_manda():
    salida = borradores.crear_borrador("a@b.c", "x", "y", cuenta_email="otra@gmail.com",
                                       ejecutar=ComposioFalso(creado(mensaje="m1")))
    assert salida["cuenta_email"] == "otra@gmail.com"
    assert salida["url"] == "https://mail.google.com/mail/u/otra@gmail.com/#drafts?compose=m1"


@pytest.mark.parametrize("para, cuenta, motivo", [
    ("ana", "google", "dirección"),
    ("", "google", "dirección"),
    ("ana@upc.edu", "otra", "cuenta"),
])
def test_valida_antes_de_llamar(para, cuenta, motivo):
    composio = ComposioFalso()
    with pytest.raises(AppError, match=motivo):
        borradores.crear_borrador(para, "x", "y", cuenta=cuenta, ejecutar=composio)
    assert composio.llamadas == []


def test_un_fallo_de_composio_sube_como_apperror():
    with pytest.raises(AppError, match="sin permiso"):
        borradores.crear_borrador("a@b.c", "x", "y", ejecutar=ComposioFalso(ComposioError("sin permiso")))


def test_la_salida_no_lleva_el_cuerpo_ni_nada_de_mas():
    salida = borradores.crear_borrador("a@b.c", "x", "texto secreto", ejecutar=ComposioFalso(creado()))
    assert set(salida) == {"ok", "draft_id", "message_id", "thread_id", "cuenta", "cuenta_email",
                           "url", "nota"}
    assert "texto secreto" not in str(salida)


def test_el_modulo_nunca_nombra_un_envio_ni_importa_hermes():
    fuente = MODULO.read_text(encoding="utf-8")
    cadenas = [n.value for n in ast.walk(ast.parse(fuente)) if isinstance(n, ast.Constant)
               and isinstance(n.value, str)]
    assert not any("GMAIL_SEND" in c for c in cadenas)
    assert "hermes" not in fuente.lower().replace("no importa hermes", "")


def test_la_tool_cabe_en_el_catalogo():
    """La describe este módulo; el coordinador la cablea en mcp_server."""
    assert len(borradores.DESCRIPCION_TOOL) <= 200
    props = borradores.PROPIEDADES_TOOL
    assert set(borradores.OBLIGATORIOS_TOOL) == {"para", "cuerpo"}
    assert {"para", "asunto", "cuerpo", "cuenta", "thread_id", "responder_a_message_id", "cc"} <= set(props)
    assert props["cuenta"]["enum"] == ["google", "upc"]


def test_las_direcciones_de_las_cuentas_salen_del_entorno_si_lo_dice(monkeypatch):
    """D83: el perfil de prueba pone las del mundo del split; sin la variable, las de siempre."""
    monkeypatch.setenv(borradores.VAR_EMAILS, '{"google": "ines@casa.ficticia.test", "upc": "ines@campus.ficticia.test"}')
    salida = borradores.crear_borrador("a@b.c", "x", "y", ejecutar=ComposioFalso(creado(mensaje="m1")))
    assert salida["cuenta_email"] == "ines@casa.ficticia.test"
    assert salida["url"] == "https://mail.google.com/mail/u/ines@casa.ficticia.test/#drafts?compose=m1"
    assert "ines@casa.ficticia.test" in salida["nota"] or "Gmail" in salida["nota"]
    salida = borradores.crear_borrador("a@b.c", "x", "y", cuenta="upc", ejecutar=ComposioFalso(creado()))
    assert salida["cuenta_email"] == "ines@campus.ficticia.test"


@pytest.mark.parametrize("valor", ["no es json", "[1, 2]", '{"google": 3}'])
def test_una_variable_de_cuentas_rota_no_se_usa_a_medias(monkeypatch, valor):
    monkeypatch.setenv(borradores.VAR_EMAILS, valor)
    with pytest.raises(AppError, match=borradores.VAR_EMAILS):
        borradores.crear_borrador("a@b.c", "x", "y", ejecutar=ComposioFalso(creado()))
