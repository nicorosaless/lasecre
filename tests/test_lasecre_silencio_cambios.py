"""«Silenciar todo hasta…» y los cambios con «Deshacer» (contrato de la app §3 y §4),
sin HTTP: el silencio en el repartidor, el registro, sus operaciones y las
herramientas de la secre que lo usan."""

from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta, timezone

import pytest

from lasecre import bandeja_avisos, cambios, eventos, plazos_app, reglas_avisos, silencio
from tests.test_avisos import (DIA, canal, espejo, ev, rep, reloj, servidor)  # noqa: F401 — fixtures


@pytest.fixture(autouse=True)
def _reglas(tmp_path, monkeypatch):
    monkeypatch.setenv("SECRETARIA_AVISOS_REGLAS", str(tmp_path / "reglas.toml"))


# --- silencio ---------------------------------------------------------------------------

def test_interpretar_pide_una_hora_futura_con_zona_y_como_mucho_30_dias():
    ahora = datetime(2026, 12, 15, 17, 0, tzinfo=timezone.utc)
    assert silencio.interpretar(None, ahora) is None
    assert silencio.interpretar("2026-12-16T08:00:00+01:00", ahora).hour == 8
    for malo in ("", "mañana", "2026-12-16T08:00:00", "2026-12-15T10:00:00+01:00",
                 "2027-02-01T08:00:00+01:00", 5):
        with pytest.raises(silencio.SilencioInvalido):
            silencio.interpretar(malo, ahora)


def test_el_silencio_se_guarda_y_caduca_solo(tmp_path):
    ahora = datetime.now(timezone.utc)
    assert silencio.como_api(tmp_path) == {"ok": True, "hasta": None}
    hasta = ahora + timedelta(hours=2)
    assert silencio.poner(tmp_path, hasta) is None
    assert silencio.activo(tmp_path)
    assert silencio.como_api(tmp_path)["hasta"].endswith("+01:00")
    assert not silencio.activo(tmp_path, ahora + timedelta(hours=3))
    assert silencio.poner(tmp_path, None) is not None
    assert not silencio.activo(tmp_path)
    assert (tmp_path / silencio.FICHERO).stat().st_mode & 0o077 == 0


def test_la_frase_del_cambio_lleva_la_fecha_entera():
    ahora = datetime(2026, 12, 15, 17, 0, tzinfo=timezone.utc)
    assert silencio.texto(datetime(2026, 12, 16, 7, 0, tzinfo=timezone.utc), ahora) == \
        "He silenciado los avisos hasta mañana a las 08:00."
    assert silencio.texto(datetime(2026, 12, 18, 0, 30, tzinfo=timezone.utc), ahora) == \
        "He silenciado los avisos hasta el viernes 18 de diciembre a la 01:30."
    assert "quitado" in silencio.texto(None, ahora)


@pytest.mark.parametrize("urgencia, suena", [("normal", False), ("alta", False), ("critica", True)])
def test_con_silencio_solo_suena_lo_critico(tmp_path, rep, servidor, urgencia, suena):
    silencio.poner(tmp_path, DIA + timedelta(hours=5))
    assert rep.emitir(ev(clave="correo:x", grupo="correo", urgencia=urgencia)) == "enviado"
    [push] = servidor.descifrados()
    assert (push["level"] != "passive") is suena
    # Todo sigue entrando en la Bandeja.
    assert eventos.Libro(tmp_path).por_clave("correo:x") is not None


def test_el_silencio_manda_sobre_una_regla_subir(tmp_path, rep, servidor):
    from lasecre import avisos

    regla_subir = "subir"
    assert avisos.nivel(ev(urgencia="alta"), DIA, regla=regla_subir, silenciado=True) == "passive"
    assert avisos.nivel(ev(urgencia="alta"), DIA, login_raro=True, silenciado=True) != "passive"
    assert avisos.nivel(ev(urgencia="alta"), DIA, regla=regla_subir) == "timeSensitive"


# --- el registro de cambios -------------------------------------------------------------

def test_registrar_y_deshacer_con_el_boton(tmp_path):
    silencio.poner(tmp_path, datetime.now(timezone.utc) + timedelta(hours=1))
    registro = cambios.Cambios(tmp_path)
    previa = silencio.poner(tmp_path, datetime.now(timezone.utc) + timedelta(hours=9))
    c = registro.registrar("silencio", "He silenciado hasta mañana.",
                           {"op": "silencio", "hasta": previa.isoformat()})
    datos = c.como_sse()
    assert datos["id"].startswith("c_") and datos["deshacer"] is True and datos["que"] == "silencio"
    assert datetime.fromisoformat(datos["caduca"]) - c.creado <= timedelta(seconds=10)
    assert bandeja_avisos.leer_cambio(tmp_path)["que"] == "silencio"
    hecho = registro.deshacer(c.id, uid="u-12345678")
    assert hecho == {"ok": True, "id": c.id, "texto": "Lo he dejado como estaba.", "repetida": False}
    assert abs((silencio.leer(tmp_path) - previa).total_seconds()) < 1
    # El mismo uid: la misma respuesta; otro uid: ya está deshecho (409).
    assert registro.deshacer(c.id, uid="u-12345678")["repetida"] is True
    with pytest.raises(cambios.NoSePuedeDeshacer):
        registro.deshacer(c.id, uid="u-87654321")


def test_el_boton_caduca_pero_hablando_vale_24_horas(tmp_path):
    registro = cambios.Cambios(tmp_path)
    antes = datetime.now(timezone.utc) - timedelta(minutes=5)
    c = registro.registrar("silencio", "He silenciado.", {"op": "silencio", "hasta": None}, ahora=antes)
    with pytest.raises(cambios.NoSePuedeDeshacer, match="Ya no se puede"):
        registro.deshacer(c.id)
    assert registro.ultimo_deshacible().id == c.id
    hecho = registro.deshacer(c.id, hablando=True)
    assert hecho["ok"] is True
    # Deshacer hablando también se cuenta, sin botón.
    ultimo = registro.recientes(1)[0]
    assert ultimo.texto.startswith("He deshecho esto:") and ultimo.como_sse()["deshacer"] is False
    viejo = registro.registrar("silencio", "Viejo.", {"op": "silencio", "hasta": None},
                               ahora=datetime.now(timezone.utc) - timedelta(hours=25))
    with pytest.raises(cambios.NoSePuedeDeshacer):
        registro.deshacer(viejo.id, hablando=True)
    assert registro.ultimo_deshacible() is None


def test_sin_inversa_no_se_deshace_y_lo_desconocido_no_existe(tmp_path):
    registro = cambios.Cambios(tmp_path)
    c = registro.registrar("plazos", "He borrado el plazo «X».")
    assert c.como_sse()["deshacer"] is False
    with pytest.raises(cambios.NoSePuedeDeshacer):
        registro.deshacer(c.id)
    with pytest.raises(KeyError):
        registro.deshacer("c_00000000")
    with pytest.raises(cambios.CambioInvalido):
        registro.registrar("otra-cosa", "x")
    with pytest.raises(cambios.CambioInvalido):
        registro.registrar("avisos", "x", {"op": "no-existe"})


def test_si_la_inversa_falla_el_cambio_sigue_deshacible(tmp_path):
    llamadas = []

    def falla(raiz, datos):
        llamadas.append(datos)
        raise RuntimeError("fallo")

    cambios.registrar_operacion("prueba_falla", falla)
    registro = cambios.Cambios(tmp_path)
    c = registro.registrar("ajustes", "Algo.", {"op": "prueba_falla"})
    with pytest.raises(RuntimeError):
        registro.deshacer(c.id, uid="u-aaaaaaaa")
    assert registro.buscar(c.id).deshecho is None and len(llamadas) == 1


def test_el_sse_ve_lo_nuevo_desde_un_cursor(tmp_path):
    registro = cambios.Cambios(tmp_path)
    assert registro.ultimo_n() == 0 and registro.desde(0) == []
    a = registro.registrar("avisos", "Uno.")
    cursor = registro.ultimo_n()
    b = registro.registrar("filtros", "Dos.")
    assert [c.id for c in registro.desde(cursor)] == [b.id]
    assert [c.id for c in registro.desde(0)] == [a.id, b.id]


# --- las herramientas de la secre ----------------------------------------------------------

@pytest.fixture
def mcp(tmp_path, monkeypatch):
    from ayudas import instalar_stub

    from lasecre.cua import CuaDriver
    from lasecre.mcp_server import Servidor
    from lasecre.rutas import Rutas
    from lasecre.servicio import Servicio
    from tests.conftest import RelojFalso

    monkeypatch.setattr("lasecre.mcp_server._quitar_de_los_canales", lambda fila, raiz: None)
    stub, _registro, entorno = instalar_stub(tmp_path)
    driver = CuaDriver(binario=stub, entorno={**entorno, "PATH": "/usr/bin"})
    rutas = Rutas(raiz_estado=tmp_path / "estado")
    with Servicio(rutas, driver=driver, reloj=RelojFalso().ahora, propietario=7,
                  intervalo_s=0.01) as servicio:
        yield Servidor(servicio, entrada=sys.stdin, salida=sys.stdout)


def _llamar(servidor, herramienta, **argumentos):
    r = servidor.atender(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                     "params": {"name": herramienta, "arguments": argumentos}}))
    return r["result"]["structuredContent"]


def _raiz(servidor):
    return servidor.servicio.rutas.raiz_estado


def test_una_regla_de_avisos_se_cuenta_y_se_deshace(mcp):
    hecho = _llamar(mcp, "avisos_regla", accion="silenciar", nota="me lo pidió hablando",
                    remitente="dependabot")
    assert hecho["cambio"]["texto"] == "Ya no te aviso de dependabot."
    assert len(reglas_avisos.leer()) == 1
    deshecho = _llamar(mcp, "cambios_deshacer")
    assert deshecho["ok"] is True and deshecho["deshecho"] == "Ya no te aviso de dependabot."
    assert reglas_avisos.leer() == []
    assert _llamar(mcp, "cambios_deshacer")["ok"] is False


def test_el_silencio_por_la_secre(mcp):
    raiz = _raiz(mcp)
    assert _llamar(mcp, "silencio") == {"ok": True, "hasta": None}
    hasta = (datetime.now(timezone.utc) + timedelta(hours=3)).isoformat()
    puesto = _llamar(mcp, "silencio", hasta=hasta)
    assert puesto["hasta"] is not None and puesto["cambio"]["que"] == "silencio"
    assert _llamar(mcp, "silencio", hasta="ayer")["ok"] is False
    assert _llamar(mcp, "cambios_deshacer", id=puesto["cambio"]["id"])["ok"] is True
    assert silencio.leer(raiz) is None


def test_tema_e_importante_de_un_aviso_sobreviven_y_se_deshacen(mcp):
    raiz = _raiz(mcp)
    libro = eventos.Libro(raiz)
    evento = eventos.Evento(clave="gmail:lis", origen="correo-importante", grupo="correo",
                            titulo="Billetes a Lisboa", contexto={"de": "Iberia <x@iberia.com>"})
    fila, _ = libro.registrar(evento, datetime.now(timezone.utc))
    hecho = _llamar(mcp, "bandeja_marcar", id=f"ev_{fila.short_id}", tema="Viaje a Lisboa",
                    importante=True)
    assert hecho["cambio"]["texto"] == ("He puesto «Billetes a Lisboa» en Viaje a Lisboa. "
                                        "He subido «Billetes a Lisboa» a Para ti.")
    # El productor lo repite con un contexto nuevo: lo de la secre se queda.
    libro.registrar(evento, datetime.now(timezone.utc))
    assert libro.buscar(fila.short_id).contexto["tema"] == "Viaje a Lisboa"
    assert _llamar(mcp, "cambios_deshacer")["ok"] is True
    ctx = libro.buscar(fila.short_id).contexto
    assert "tema" not in ctx and "importante" not in ctx
    assert _llamar(mcp, "bandeja_marcar", id="zzzzzzzz", tema="X")["ok"] is False
    assert _llamar(mcp, "bandeja_marcar", id=fila.short_id)["ok"] is False


def test_actuar_filtros_y_plazos_de_la_secre_llevan_deshacer(mcp):
    raiz = _raiz(mcp)
    fila, _ = eventos.Libro(raiz).registrar(eventos.Evento(
        clave="gmail:a", origen="correo-importante", grupo="correo", titulo="Responde a Ana",
        contexto={"gmail_hilo": "1a2b", "de": "Ana <ana@x.com>"}), datetime.now(timezone.utc))
    hecho = _llamar(mcp, "bandeja_actuar", id=fila.short_id, accion="hecho")
    assert hecho["cambio"]["texto"] == "He marcado como hecho «Responde a Ana»."
    assert _llamar(mcp, "cambios_deshacer")["ok"] is True
    assert eventos.Libro(raiz).buscar(fila.short_id).estado == "abierto"

    creado = _llamar(mcp, "bandeja_filtros", accion="crear", nombre="Ana", remitente="ana@x.com")
    assert creado["cambio"]["que"] == "filtros"
    assert _llamar(mcp, "cambios_deshacer")["ok"] is True
    assert bandeja_avisos.leer_filtros(raiz)["personalizados"] == []

    plazo = _llamar(mcp, "plazos_guardar", titulo="Pagar la matrícula", fecha="2026-12-20",
                    fuente="la carta de la universidad", plazo_confirmado=True)
    assert plazo["cambio"]["texto"] == "He apuntado el plazo «Pagar la matrícula»."
    movido = _llamar(mcp, "plazos_guardar", id=plazo["plazo"]["id"], fecha="2026-12-21",
                     fuente="un correo nuevo", plazo_confirmado=True)
    assert movido["cambio"]["texto"].startswith("He cambiado el plazo")
    assert _llamar(mcp, "cambios_deshacer")["ok"] is True
    assert plazos_app.manual_crudo(raiz, plazo["plazo"]["id"])["fecha"] == "2026-12-20"
    assert _llamar(mcp, "cambios_deshacer")["ok"] is True
    assert plazos_app.manual_crudo(raiz, plazo["plazo"]["id"]) is None
