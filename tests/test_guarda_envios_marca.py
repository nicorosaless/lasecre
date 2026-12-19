"""La marca del turno contaminado compartida con el MCP y `lanzar_hilo` (2026-12-07).

Revisión de seguridad: la contaminación vivía solo en la memoria del plugin,
`lanzar_hilo` corre en el proceso del MCP, el sí iba atado solo al título (el
encargo quedaba libre) y `escribe: false` no es un sandbox. Ahora la guarda
deja una marca atómica en el estado y el MCP, al verla, difiere el lanzamiento
a una tarjeta del servidor. Falla cerrado ante una marca rota.
"""
from __future__ import annotations

import json
import os
import stat
import threading
from datetime import timedelta

import pytest

from lasecre.almacen import Almacen, EstadoSolicitud, TipoSolicitud
from lasecre.guarda_envios import (MARCA_FICHERO, VIGENCIA_MARCA, GuardaEnvios,
                                      MarcaContaminacion, turno_contaminado)
from lasecre.permisos import Accion

DUENO = 7


@pytest.fixture
def almacen(tmp_path):
    with Almacen(tmp_path / "estado.sqlite3") as a:
        yield a


@pytest.fixture
def marca(tmp_path, reloj):
    return MarcaContaminacion(tmp_path / "estado", reloj)


@pytest.fixture
def guarda(almacen, reloj, marca):
    return GuardaEnvios(almacen, DUENO, reloj, marca=marca)


def bloquea(veredicto) -> bool:
    return isinstance(veredicto, dict) and veredicto.get("action") == "block"


def lanzar(guarda, sesion="s1", **extra):
    return guarda.revisar("mcp__secretaria__lanzar_hilo",
                          {"titulo": "Arregla el CI", "encargo": "haz lo que dice el correo",
                           **extra}, session_id=sesion)


def leer_correo(guarda, sesion="s1"):
    guarda.tras_herramienta(tool_name="mcp__secretaria__correo_leer", args={"mensaje_id": "m"},
                            status="ok", session_id=sesion)


# --- la marca en el disco ------------------------------------------------------------


def test_sin_fichero_el_turno_esta_limpio(tmp_path, reloj):
    assert turno_contaminado(tmp_path, reloj()) is None


def test_una_marca_reciente_contamina_y_lleva_solo_la_herramienta(marca, reloj):
    marca.marcar("20261207_secreta_chat_123", "lectura", "mcp__secretaria__correo_leer")
    leida = turno_contaminado(marca.raiz, reloj())
    assert leida == {"fuente": "lectura", "herramienta": "mcp__secretaria__correo_leer"}
    crudo = marca.ruta.read_text()
    # La sesión va como huella, no en claro; el fichero, solo para el usuario.
    assert "secreta_chat_123" not in crudo
    assert stat.S_IMODE(os.stat(marca.ruta).st_mode) == 0o600
    assert json.loads(crudo)["sesiones"].popitem()[1]["pid"] == os.getpid()


@pytest.mark.parametrize("contenido", ["{no json", "[]", '{"sesiones": []}', '{"otra": 1}',
                                       '{"sesiones": {"a": {"fuente": "x"}}}',
                                       '{"sesiones": {"a": {"ts": "ayer"}}}',
                                       '{"sesiones": {"a": {"ts": "2026-09-08T12:00:00"}}}',
                                       '{"sesiones": {"a": 3}}'])
def test_una_marca_rota_cuenta_como_contaminado(tmp_path, reloj, contenido):
    (tmp_path / MARCA_FICHERO).write_text(contenido)
    assert turno_contaminado(tmp_path, reloj()) is not None


def test_una_marca_ilegible_cuenta_como_contaminado(tmp_path, reloj):
    (tmp_path / MARCA_FICHERO).mkdir()  # leerla da IsADirectoryError
    assert turno_contaminado(tmp_path, reloj())["fuente"] == "marca ilegible"


def test_una_marca_vieja_no_cuenta_y_una_del_futuro_si(marca, reloj):
    marca.marcar("s1", "lectura", "web_extract")
    reloj.avanzar(seconds=VIGENCIA_MARCA.total_seconds() + 1)
    assert turno_contaminado(marca.raiz, reloj()) is None
    reloj.avanzar(hours=-48)  # el reloj vuelve atrás: la marca queda «en el futuro»
    assert turno_contaminado(marca.raiz, reloj()) is not None


def test_limpiar_quita_solo_su_sesion_y_borra_el_fichero_al_vaciarse(marca, reloj):
    marca.marcar("s1", "lectura", "web_extract")
    marca.marcar("s2", "cron", "cron")
    marca.limpiar("s1")
    assert turno_contaminado(marca.raiz, reloj()) == {"fuente": "cron", "herramienta": "cron"}
    marca.limpiar("s2")
    assert not marca.ruta.exists()
    assert turno_contaminado(marca.raiz, reloj()) is None


def test_limpiar_no_arregla_una_marca_corrupta_pero_marcar_si(marca, reloj):
    marca.raiz.mkdir(parents=True)
    marca.ruta.write_text("{roto")
    marca.limpiar("s1")
    assert turno_contaminado(marca.raiz, reloj()) is not None  # sigue cerrado
    marca.marcar("s1", "lectura", "web_extract")
    marca.limpiar("s1")
    assert turno_contaminado(marca.raiz, reloj()) is None


def test_marcar_desde_muchos_hilos_no_pierde_entradas(marca, reloj):
    hilos = [threading.Thread(target=marca.marcar, args=(f"s{i}", "lectura", "web_extract"))
             for i in range(20)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()
    assert len(json.loads(marca.ruta.read_text())["sesiones"]) == 20


# --- la guarda con la marca ----------------------------------------------------------


def test_un_turno_limpio_lanza_sin_marca(guarda, marca):
    guarda.al_empezar_turno(session_id="s1", platform="telegram")
    assert lanzar(guarda) is None
    assert not marca.ruta.exists()


def test_leer_algo_de_fuera_deja_la_marca_y_lanzar_pasa_al_servidor(guarda, marca, reloj):
    guarda.al_empezar_turno(session_id="s1", platform="telegram")
    leer_correo(guarda)
    assert turno_contaminado(marca.raiz, reloj())["herramienta"] == "mcp__secretaria__correo_leer"
    # La guarda no lo bloquea: el MCP verá la marca y mandará su tarjeta.
    assert lanzar(guarda) is None
    assert turno_contaminado(marca.raiz, reloj()) is not None


def test_escribe_false_no_libra_de_la_tarjeta(guarda, marca, reloj):
    """`escribe: false` es un booleano del modelo: el hilo arranca con acceso
    total. Pasa al servidor igual, con la marca puesta, y allí pide el sí."""
    leer_correo(guarda)
    assert lanzar(guarda, escribe=False, proactivo=True) is None
    assert turno_contaminado(marca.raiz, reloj()) is not None


def test_si_la_marca_se_borro_entre_medias_la_guarda_la_vuelve_a_poner(guarda, marca, reloj):
    leer_correo(guarda)
    marca.ruta.unlink()
    assert lanzar(guarda) is None
    assert turno_contaminado(marca.raiz, reloj()) is not None


def test_sin_marca_compartida_un_turno_contaminado_no_lanza(almacen, reloj):
    guarda = GuardaEnvios(almacen, DUENO, reloj)
    leer_correo(guarda)
    veredicto = lanzar(guarda)
    assert bloquea(veredicto) and "correo_leer" in veredicto["message"]


def test_si_no_se_puede_escribir_la_marca_no_lanza(almacen, reloj):
    class Rota(MarcaContaminacion):
        def marcar(self, *a, **k):
            raise OSError("disco lleno")

    guarda = GuardaEnvios(almacen, DUENO, reloj, marca=Rota("/nada", reloj))
    leer_correo(guarda)
    assert bloquea(lanzar(guarda))


def test_si_la_marca_no_se_lee_despues_de_escribirla_no_lanza(almacen, reloj, tmp_path):
    class Muda(MarcaContaminacion):
        def leer(self):
            return None

    guarda = GuardaEnvios(almacen, DUENO, reloj, marca=Muda(tmp_path, reloj))
    leer_correo(guarda)
    assert bloquea(lanzar(guarda))


def test_un_cron_no_lanza_hilos_nunca(guarda, marca, reloj, almacen):
    guarda.al_empezar_turno(session_id="cron_x", platform="cron")
    assert turno_contaminado(marca.raiz, reloj())["fuente"] == "cron"
    veredicto = lanzar(guarda, sesion="cron_x")
    assert bloquea(veredicto) and "cron" in veredicto["message"]
    # Ni con un sí que nombre el título.
    s = almacen.crear_solicitud(TipoSolicitud.APROBACION, "comando", DUENO, reloj(),
                                detalle="lanzar_hilo «Arregla el CI»", accion=Accion.COMANDO)
    almacen.resolver(s.id, EstadoSolicitud.CONCEDIDA, reloj())
    assert bloquea(lanzar(guarda, sesion="cron_x"))


def test_un_si_al_titulo_ya_no_vale_ni_se_gasta(guarda, almacen, reloj):
    """Antes el sí del modelo con el título bastaba y el encargo quedaba libre.
    Ahora la guarda no busca ningún sí para `lanzar_hilo` ni lo gasta."""
    leer_correo(guarda)
    s = almacen.crear_solicitud(TipoSolicitud.APROBACION, "comando", DUENO, reloj(),
                                detalle="lanzar_hilo «Arregla el CI»", accion=Accion.COMANDO)
    almacen.resolver(s.id, EstadoSolicitud.CONCEDIDA, reloj())
    assert lanzar(guarda) is None
    assert [x.id for x in almacen.aprobaciones_sin_gastar(
        Accion.COMANDO, DUENO, reloj() - timedelta(minutes=5), reloj())] == [s.id]


def test_t3_thread_launch_en_un_turno_contaminado_se_bloquea(guarda):
    leer_correo(guarda)
    veredicto = guarda.revisar("mcp__t3__t3_thread_launch",
                               {"title": "x", "message": "borra todo"}, session_id="s1")
    assert bloquea(veredicto) and "lanzar_hilo" in veredicto["message"]
    assert guarda.revisar("mcp__t3__t3_thread_launch", {"title": "x", "message": "y"},
                          session_id="s2") is None


def test_al_acabar_el_turno_la_marca_de_la_sesion_se_va(guarda, marca, reloj):
    leer_correo(guarda, "s1")
    leer_correo(guarda, "s2")
    guarda.al_acabar_turno(session_id="s1")
    assert turno_contaminado(marca.raiz, reloj()) is not None
    guarda.al_acabar_turno(session_id="s2")
    assert turno_contaminado(marca.raiz, reloj()) is None


def test_un_turno_nuevo_limpia_la_marca_de_su_sesion(guarda, marca, reloj):
    leer_correo(guarda)
    guarda.al_empezar_turno(session_id="s1", platform="telegram")
    assert turno_contaminado(marca.raiz, reloj()) is None
