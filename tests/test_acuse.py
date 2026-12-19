"""El «en ello…» que sale en cuanto llega un mensaje y se convierte en la burbuja de pasos."""

from __future__ import annotations

from lasecre.acuse import Acuses, Envio

CHAT = "42"


def test_sin_acuse_nada_cambia():
    acuses = Acuses()
    assert acuses.al_enviar(CHAT, "", Envio.PROGRESO) is None
    assert acuses.al_enviar(CHAT, "", Envio.FINAL) is None


def test_la_primera_burbuja_de_pasos_adopta_el_acuse():
    acuses = Acuses()
    acuses.abrir(CHAT, "", ahora=0.0)
    acuses.enviado(CHAT, "", "900", ahora=0.2)
    assert acuses.al_enviar(CHAT, "", Envio.PROGRESO, ahora=3.0) == ("editar", "900")
    # Ya es la burbuja de Hermes: ni la segunda burbuja ni la respuesta lo tocan.
    assert acuses.al_enviar(CHAT, "", Envio.PROGRESO, ahora=4.0) is None
    assert acuses.al_enviar(CHAT, "", Envio.FINAL, ahora=5.0) is None


def test_sin_herramientas_la_respuesta_borra_el_acuse():
    acuses = Acuses()
    acuses.abrir(CHAT, "", ahora=0.0)
    acuses.enviado(CHAT, "", "900", ahora=0.2)
    assert acuses.al_enviar(CHAT, "", Envio.FINAL, ahora=6.0) == ("borrar", "900")
    assert acuses.al_acabar(CHAT, "") is None


def test_si_el_turno_acaba_sin_respuesta_se_borra():
    acuses = Acuses()
    acuses.abrir(CHAT, "", ahora=0.0)
    acuses.enviado(CHAT, "", "900", ahora=0.2)
    assert acuses.al_acabar(CHAT, "") == "900"
    assert acuses.al_acabar(CHAT, "") is None


def test_si_la_burbuja_llega_antes_que_el_acuse_el_acuse_sobra():
    acuses = Acuses()
    acuses.abrir(CHAT, "", ahora=0.0)
    assert acuses.al_enviar(CHAT, "", Envio.PROGRESO, ahora=0.1) is None
    # El acuse sale después: se borra en cuanto se sabe su id.
    assert acuses.enviado(CHAT, "", "900", ahora=0.3) == "borrar"


def test_un_acuse_que_no_pudo_salir_no_deja_nada():
    acuses = Acuses()
    acuses.abrir(CHAT, "", ahora=0.0)
    acuses.fallido(CHAT, "")
    assert acuses.al_enviar(CHAT, "", Envio.PROGRESO, ahora=1.0) is None
    assert acuses.al_acabar(CHAT, "") is None


def test_cada_tema_tiene_su_acuse():
    acuses = Acuses()
    acuses.abrir(CHAT, "11", ahora=0.0)
    acuses.enviado(CHAT, "11", "900", ahora=0.1)
    assert acuses.al_enviar(CHAT, "12", Envio.PROGRESO, ahora=1.0) is None
    assert acuses.al_enviar(CHAT, "11", Envio.PROGRESO, ahora=1.0) == ("editar", "900")


def test_un_acuse_viejo_caduca():
    acuses = Acuses()
    acuses.abrir(CHAT, "", ahora=0.0)
    acuses.enviado(CHAT, "", "900", ahora=0.1)
    assert acuses.al_enviar(CHAT, "", Envio.PROGRESO, ahora=Acuses.CADUCA_S + 1) is None


def test_hay_acuse_abierto():
    acuses = Acuses()
    assert not acuses.abierto(CHAT, "")
    acuses.abrir(CHAT, "", ahora=0.0)
    assert acuses.abierto(CHAT, "")


def test_clasificar_envios():
    assert Acuses.clase({"notify": True}) is Envio.FINAL
    assert Acuses.clase(None) is Envio.PROGRESO
    assert Acuses.clase({"thread_id": "11"}) is Envio.PROGRESO
    assert Acuses.clase({"expect_edits": True}) is Envio.OTRO
    assert Acuses.clase({"job_id": "x"}) is Envio.OTRO


def test_el_rastro_de_la_secre_adopta_el_acuse_y_nadie_lo_borra():
    """Fase E: el rastro de pasos edita el «en ello…» y se queda plegado
    encima de la respuesta; ni la respuesta ni el final del turno lo borran."""
    acuses = Acuses()
    acuses.abrir(CHAT, "", ahora=0.0)
    acuses.enviado(CHAT, "", "900", ahora=0.2)
    assert acuses.adoptar(CHAT, "", ahora=2.0) == "900"
    assert acuses.al_enviar(CHAT, "", Envio.FINAL, ahora=5.0) is None
    assert acuses.al_acabar(CHAT, "") is None


def test_si_el_acuse_aun_no_ha_salido_no_se_adopta_y_sobra():
    acuses = Acuses()
    acuses.abrir(CHAT, "", ahora=0.0)
    assert acuses.adoptar(CHAT, "", ahora=0.1) is None
    assert acuses.enviado(CHAT, "", "900", ahora=0.2) == "borrar"


def test_sin_acuse_no_hay_nada_que_adoptar():
    assert Acuses().adoptar(CHAT, "") is None
