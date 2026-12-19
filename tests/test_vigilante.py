"""El vigilante avisa una vez por espera, y reintenta si el aviso falló."""
from __future__ import annotations

import time

import pytest

from lasecre.almacen import Almacen, EstadoSolicitud, TipoSolicitud
from lasecre.buzon import Buzon
from lasecre.intercepta import Interceptor
from lasecre.permisos import Accion
from lasecre.vigilante import Vigilante, texto_de_aviso

DUENO = 7


@pytest.fixture
def interceptor(tmp_path):
    with Almacen(tmp_path / "estado.sqlite3") as almacen:
        yield Interceptor(almacen, Buzon(tmp_path / "buzon"), propietario=DUENO)


class Avisos:
    def __init__(self, clarify_id="c-1", fallo=None):
        self.recibidos: list[tuple] = []
        self.clarify_id = clarify_id
        self.fallo = fallo

    def __call__(self, solicitud, sesion):
        self.recibidos.append((solicitud, sesion))
        if self.fallo is not None:
            raise self.fallo
        return self.clarify_id


def dosfa(interceptor, t0):
    return interceptor.almacen.crear_solicitud(
        TipoSolicitud.DOSFA, "Raco", DUENO, t0, timeout_s=300
    )


def test_avisa_de_una_espera_nueva(interceptor, reloj, t0):
    solicitud = dosfa(interceptor, t0)
    avisos = Avisos()
    vigilante = Vigilante(interceptor, avisos, reloj=reloj.ahora)
    assert vigilante.paso() == (solicitud.id,)
    assert avisos.recibidos[0][0].id == solicitud.id


def test_no_avisa_dos_veces_de_lo_mismo(interceptor, reloj, t0):
    dosfa(interceptor, t0)
    avisos = Avisos()
    vigilante = Vigilante(interceptor, avisos, reloj=reloj.ahora)
    vigilante.paso()
    assert vigilante.paso() == ()
    assert len(avisos.recibidos) == 1


def test_el_clarify_queda_guardado_en_la_solicitud(interceptor, reloj, t0):
    solicitud = dosfa(interceptor, t0)
    Vigilante(interceptor, Avisos("c-42"), reloj=reloj.ahora).paso()
    assert interceptor.almacen.solicitud(solicitud.id).clarify_id == "c-42"
    assert interceptor.almacen.solicitud(solicitud.id).estado is EstadoSolicitud.AVISADA


def test_si_el_aviso_falla_se_reintenta_en_la_pasada_siguiente(interceptor, reloj, t0):
    solicitud = dosfa(interceptor, t0)
    avisos = Avisos(fallo=RuntimeError("telegram caído"))
    vigilante = Vigilante(interceptor, avisos, reloj=reloj.ahora)
    assert vigilante.paso() == ()
    avisos.fallo = None
    assert vigilante.paso() == (solicitud.id,)


def test_un_aviso_sin_clarify_no_marca_la_solicitud(interceptor, reloj, t0):
    dosfa(interceptor, t0)
    vigilante = Vigilante(interceptor, Avisos(clarify_id=None), reloj=reloj.ahora)
    assert vigilante.paso() == ()


def test_el_vigilante_le_pasa_la_sesion_del_propietario(interceptor, reloj, t0):
    interceptor.recordar("agent:main:telegram:dm:42", "42", DUENO, t0)
    dosfa(interceptor, t0)
    avisos = Avisos()
    Vigilante(interceptor, avisos, reloj=reloj.ahora).paso()
    assert avisos.recibidos[0][1].session_key == "agent:main:telegram:dm:42"


def test_un_almacen_roto_no_mata_la_pasada(interceptor, reloj, t0):
    dosfa(interceptor, t0)
    interceptor.almacen.cerrar()
    assert Vigilante(interceptor, Avisos(), reloj=reloj.ahora).paso() == ()


def test_una_espera_caducada_ya_no_se_avisa(interceptor, reloj, t0):
    interceptor.almacen.crear_solicitud(
        TipoSolicitud.DOSFA, "Raco", DUENO, t0, timeout_s=60
    )
    reloj.avanzar(seconds=61)
    assert Vigilante(interceptor, Avisos(), reloj=reloj.ahora).paso() == ()


def test_el_hilo_arranca_y_para_limpio(interceptor, reloj, t0):
    dosfa(interceptor, t0)
    avisos = Avisos()
    vigilante = Vigilante(interceptor, avisos, intervalo_s=0.01, reloj=reloj.ahora)
    hilo = vigilante.arrancar()
    limite = time.monotonic() + 5
    while not avisos.recibidos and time.monotonic() < limite:
        time.sleep(0.01)
    vigilante.parar()
    assert avisos.recibidos
    assert not hilo.is_alive()


def test_arrancar_dos_veces_no_crea_dos_hilos(interceptor, reloj):
    vigilante = Vigilante(interceptor, Avisos(), intervalo_s=0.01, reloj=reloj.ahora)
    try:
        assert vigilante.arrancar() is vigilante.arrancar()
    finally:
        vigilante.parar()


# --- textos ---------------------------------------------------------------


def test_el_aviso_de_2fa_nombra_para_que_es_y_dice_que_se_borra(interceptor, t0):
    texto = texto_de_aviso(dosfa(interceptor, t0))
    assert texto.startswith("Para Raco, pásame el código (solo las cifras).")
    assert "borro tu mensaje" in texto


def test_el_aviso_de_un_telefono_lo_pide_por_su_nombre(interceptor, t0):
    from lasecre.datos import Formato

    solicitud = interceptor.almacen.crear_solicitud(
        TipoSolicitud.DOSFA, "entrar en Telegram Web", DUENO, t0, formato=Formato.TELEFONO)
    assert "el número de teléfono" in texto_de_aviso(solicitud)


def test_el_aviso_de_aprobacion_pregunta_y_ofrece_si_o_no(interceptor, t0):
    solicitud = interceptor.almacen.crear_solicitud(
        TipoSolicitud.APROBACION,
        "entregar",
        DUENO,
        t0,
        detalle="P1 de PAR",
        accion=Accion.ENTREGAR,
    )
    assert texto_de_aviso(solicitud) == ("Voy a entregar P1 de PAR. Míralo antes:\n\n"
                                         "¿Lo entrego? Contéstame «vale» o «no».")


def test_el_aviso_de_un_correo_sin_tarjeta_lo_dice_como_una_persona(interceptor, t0):
    """Sin tarjeta, el mismo texto que la tarjeta y la pregunta al final, sola."""
    solicitud = interceptor.almacen.crear_solicitud(
        TipoSolicitud.APROBACION, "enviar correo a Laura", DUENO, t0, accion=Accion.ENVIAR,
        detalle="correo a Laura sobre el TFG\nPara: laura@ejemplo.edu\nAsunto: Datos\n"
                "Cuenta: upc\n\nHola Laura, ¿lo miraste?")
    assert texto_de_aviso(solicitud) == (
        "Tengo listo el correo a Laura sobre el TFG. Míralo:\n\n"
        "Va a laura@ejemplo.edu con el asunto «Datos», desde la cuenta UPC.\n\n"
        "Hola Laura, ¿lo miraste?\n\n"
        "¿Lo envío? Contéstame «envíalo» o «no».")


# --- salud de la caja ----------------------------------------------------------


def test_la_salud_dice_si_la_unidad_quedo_reparada(interceptor, reloj):
    """Q24: un restart que funciona va al canal de la caja; uno que no, a la persona."""
    InformeSalud = pytest.importorskip("lasecre.salud").InformeSalud

    informe = InformeSalud(
        estados={"ssh.service": "active", "tailscaled.service": "failed"},
        reiniciadas=("ssh.service",), sin_arreglo=("tailscaled.service",))
    avisos = []
    v = Vigilante(interceptor, lambda *_: None, reloj=reloj, cada_salud_s=0,
                  avisar_salud=lambda texto, reparada: avisos.append((texto, reparada)) or True,
                  revisar_salud=lambda: informe)
    v.paso()
    assert [(t.split()[0], r) for t, r in avisos] == [("ssh.service", True), ("tailscaled.service", False)]


def test_un_aviso_de_salud_rechazado_se_reintenta(interceptor, reloj):
    """De noche el plugin devuelve False: el incidente se cuenta a las 8 si sigue."""
    InformeSalud = pytest.importorskip("lasecre.salud").InformeSalud

    informe = InformeSalud(estados={"ssh.service": "failed"}, sin_arreglo=("ssh.service",))
    respuestas = [False, True]
    llamadas = []
    v = Vigilante(interceptor, lambda *_: None, reloj=reloj, cada_salud_s=0,
                  avisar_salud=lambda texto, reparada: llamadas.append(texto) or respuestas.pop(0),
                  revisar_salud=lambda: informe)
    v.paso()
    v.paso()
    v.paso()
    assert len(llamadas) == 2
