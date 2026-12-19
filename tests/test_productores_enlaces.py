"""Un solo sitio construye los enlaces de correo (Ola 1, W2): hilos, borradores
y, si algún día hace falta, Apple Mail."""

from __future__ import annotations

import pytest

from lasecre import productores


def test_gmail_sigue_abriendo_el_hilo_en_inbox():
    """`gmail()` no cambia hasta probar `#all/` en el iPhone de la persona: los avisos
    ya emitidos y sus tests dependen de `#inbox/`."""
    assert productores.gmail("h1") == "https://mail.google.com/mail/u/0/#inbox/h1"
    assert productores.gmail("h1", "a@upc.edu") == "https://mail.google.com/mail/u/a@upc.edu/#inbox/h1"


def test_url_correo_abre_el_hilo_en_todo_el_correo_y_en_su_cuenta():
    # `#all/` abre también un hilo archivado; `#inbox/` no lo encuentra.
    assert productores.url_correo("18c2f0a9") == "https://mail.google.com/mail/u/0/#all/18c2f0a9"
    assert (productores.url_correo("18c2f0a9", cuenta_email="marta@gmail.com")
            == "https://mail.google.com/mail/u/marta@gmail.com/#all/18c2f0a9")


def test_url_correo_sin_arroba_no_es_una_cuenta():
    assert productores.url_correo("h1", cuenta_email="google") == "https://mail.google.com/mail/u/0/#all/h1"


def test_url_correo_escapa_el_hilo():
    assert productores.url_correo("a/b c").endswith("#all/a%2Fb%20c")


def test_url_correo_en_apple_mail_usa_el_message_id_rfc822():
    url = productores.url_correo("h1", cliente="apple_mail", rfc822_message_id="<CAF+x=1@mail.gmail.com>")
    assert url == "message://%3CCAF%2Bx%3D1%40mail.gmail.com%3E"
    # Sin `<>` da lo mismo: se ponen siempre.
    assert productores.url_correo("h1", cliente="apple_mail",
                                  rfc822_message_id="CAF+x=1@mail.gmail.com") == url


def test_url_correo_en_apple_mail_sin_message_id_cae_a_gmail():
    assert (productores.url_correo("h1", cuenta_email="a@b.c", cliente="apple_mail")
            == "https://mail.google.com/mail/u/a@b.c/#all/h1")


def test_url_correo_con_otro_cliente_falla():
    with pytest.raises(ValueError, match="cliente"):
        productores.url_correo("h1", cliente="outlook")


def test_gmail_borrador_abre_el_borrador_por_su_mensaje():
    assert (productores.gmail_borrador(message_id="19a0b1c2d3", thread_id="18c2", cuenta_email="n@gmail.com")
            == "https://mail.google.com/mail/u/n@gmail.com/#drafts?compose=19a0b1c2d3")


def test_gmail_borrador_sin_mensaje_abre_su_hilo():
    assert productores.gmail_borrador(thread_id="18c2") == "https://mail.google.com/mail/u/0/#all/18c2"


def test_gmail_borrador_sin_nada_abre_la_carpeta_de_borradores():
    assert productores.gmail_borrador() == "https://mail.google.com/mail/u/0/#drafts"
    # El id del borrador (`r-…`) no abre nada en Gmail web: nunca va en el enlace.
    assert "r-" not in productores.gmail_borrador(draft_id="r-5531468907231")
