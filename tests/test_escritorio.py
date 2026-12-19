from datetime import datetime, timedelta, timezone

import pytest

from lasecre.escritorio import Escritorio

T0 = datetime(2026, 10, 26, 12, 0, tzinfo=timezone.utc)


class Reloj:
    def __init__(self):
        self.t = T0

    def __call__(self):
        return self.t


def test_gana_quien_llega_primero(tmp_path):
    reloj = Reloj()
    hilo = Escritorio(tmp_path / "e.json", "hilo:abc", reloj)
    secre = Escritorio(tmp_path / "e.json", "secre", reloj)
    assert hilo.tomar("bajar práctica")["ok"]
    ocupado = secre.tomar("captura")
    assert not ocupado["ok"]
    assert ocupado["estado"] == "ocupado"
    assert ocupado["dueno"] == "hilo:abc"
    assert ocupado["motivo"] == "bajar práctica"


def test_el_mismo_dueno_renueva_y_suelta(tmp_path):
    reloj = Reloj()
    hilo = Escritorio(tmp_path / "e.json", "hilo:abc", reloj)
    secre = Escritorio(tmp_path / "e.json", "secre", reloj)
    assert hilo.tomar("a")["ok"]
    assert hilo.tomar("b")["ok"]
    assert hilo.soltar()["ok"]
    assert secre.tomar("c")["ok"]


def test_soltar_ajeno_no_libera(tmp_path):
    reloj = Reloj()
    hilo = Escritorio(tmp_path / "e.json", "hilo:abc", reloj)
    secre = Escritorio(tmp_path / "e.json", "secre", reloj)
    hilo.tomar("a")
    assert not secre.soltar()["ok"]
    assert hilo.estado()["dueno"] == "hilo:abc"


def test_una_reserva_abandonada_caduca(tmp_path):
    reloj = Reloj()
    hilo = Escritorio(tmp_path / "e.json", "hilo:abc", reloj, ttl=timedelta(minutes=15))
    secre = Escritorio(tmp_path / "e.json", "secre", reloj)
    hilo.tomar("a")
    reloj.t = T0 + timedelta(minutes=16)
    assert secre.tomar("b")["ok"]


def test_estado_libre_sin_fichero(tmp_path):
    e = Escritorio(tmp_path / "e.json", "secre", Reloj())
    assert e.estado() == {"ok": True, "estado": "libre"}


def test_una_accion_suelta_respeta_la_reserva_ajena(tmp_path):
    reloj = Reloj()
    hilo = Escritorio(tmp_path / "e.json", "hilo:abc", reloj)
    secre = Escritorio(tmp_path / "e.json", "secre", reloj)
    with secre.usar() as ocupado:
        assert ocupado is None
    hilo.tomar("a")
    with secre.usar() as ocupado:
        assert ocupado["estado"] == "ocupado"
    with hilo.usar() as ocupado:
        assert ocupado is None
    assert hilo.estado()["dueno"] == "hilo:abc"


# --- el turno que la tomó la suelta (segunda pasada del benchmark difícil) ---

from lasecre.escritorio import ReservaDelTurno  # noqa: E402

TOMADA = '{"result": "{\\"ok\\": true, \\"estado\\": \\"tuyo\\"}"}'


def _turno(tmp_path, reloj):
    secre = Escritorio(tmp_path / "e.json", "secre", reloj)
    return secre, ReservaDelTurno(secre, reloj)


def test_suelta_al_acabar_el_turno_la_reserva_que_tomo_ese_turno(tmp_path):
    reloj = Reloj()
    secre, turno = _turno(tmp_path, reloj)
    turno.empezar("s1")
    reloj.t += timedelta(seconds=5)
    secre.tomar("trámite")                      # lo hace el servidor MCP
    turno.anotar("s1", "mcp__secretaria__escritorio_tomar", TOMADA)
    reloj.t += timedelta(seconds=60)
    assert turno.acabar("s1") == {"ok": True, "estado": "libre"}
    assert secre.estado()["estado"] == "libre"


def test_no_suelta_una_reserva_de_un_turno_anterior(tmp_path):
    reloj = Reloj()
    secre, turno = _turno(tmp_path, reloj)
    secre.tomar("encargo largo")                # turno anterior
    reloj.t += timedelta(minutes=2)
    turno.empezar("s1")
    secre.tomar("renueva")                      # conserva `desde`
    turno.anotar("s1", "mcp__secretaria__escritorio_tomar", TOMADA)
    assert turno.acabar("s1") is None
    assert secre.estado()["estado"] == "tuyo"


def test_no_suelta_si_el_turno_no_la_tomo_ni_si_es_de_otro(tmp_path):
    reloj = Reloj()
    secre, turno = _turno(tmp_path, reloj)
    turno.empezar("s1")
    secre.tomar("otra sesión de la secre")
    assert turno.acabar("s1") is None           # s1 no llamó a escritorio_tomar
    secre.soltar()
    hilo = Escritorio(tmp_path / "e.json", "hilo:t3", reloj)
    turno.empezar("s2")
    turno.anotar("s2", "mcp__secretaria__escritorio_tomar", '{"ok": false, "estado": "ocupado"}')
    hilo.tomar("suyo")
    assert turno.acabar("s2") is None
    assert hilo.estado()["estado"] == "tuyo"


def test_si_ya_la_solto_no_hace_nada_y_olvida_el_turno(tmp_path):
    reloj = Reloj()
    secre, turno = _turno(tmp_path, reloj)
    turno.empezar("s1")
    secre.tomar("x")
    turno.anotar("s1", "mcp__secretaria__escritorio_tomar", TOMADA)
    secre.soltar()
    assert turno.acabar("s1") is None
    assert turno.acabar("s1") is None


# --- la primera `mcp__cua__*` del turno toma la reserva (plan de reducción, paso 4) ---


@pytest.mark.parametrize("tool", [
    "mcp__cua__get_window_state", "mcp__secretaria__cua_actuar", "mcp__secretaria__paso_ejecutar", "mcp__secretaria__cua_secuencia",
])
def test_la_primera_de_cua_toma_la_reserva_y_el_turno_la_suelta(tmp_path, tool):
    reloj = Reloj()
    secre, turno = _turno(tmp_path, reloj)
    turno.empezar("s1")
    assert turno.antes_de_herramienta("s1", tool) is None
    assert secre.estado()["estado"] == "tuyo"
    reloj.t += timedelta(seconds=30)
    assert turno.antes_de_herramienta("s1", "mcp__cua__click") is None
    assert turno.acabar("s1") == {"ok": True, "estado": "libre"}


def test_otras_herramientas_no_tocan_el_escritorio(tmp_path):
    reloj = Reloj()
    secre, turno = _turno(tmp_path, reloj)
    turno.empezar("s1")
    assert turno.antes_de_herramienta("s1", "terminal") is None
    assert turno.antes_de_herramienta("s1", "mcp__secretaria__escritorio_estado") is None
    assert secre.estado()["estado"] == "libre"
    assert turno.acabar("s1") is None


def test_si_otro_lo_tiene_bloquea_diciendo_quien_y_para_que(tmp_path):
    reloj = Reloj()
    secre, turno = _turno(tmp_path, reloj)
    Escritorio(tmp_path / "e.json", "hilo:abc", reloj).tomar("bajar práctica")
    turno.empezar("s1")
    mensaje = turno.antes_de_herramienta("s1", "mcp__cua__click")
    assert "el escritorio lo tiene hilo:abc para bajar práctica" in mensaje.lower()
    assert turno.acabar("s1") is None
    assert secre.estado()["dueno"] == "hilo:abc"


def test_un_turno_largo_renueva_la_reserva_antes_de_que_caduque(tmp_path):
    reloj = Reloj()
    secre, turno = _turno(tmp_path, reloj)
    turno.empezar("s1")
    turno.antes_de_herramienta("s1", "mcp__cua__click")
    reloj.t += timedelta(minutes=12)
    turno.antes_de_herramienta("s1", "mcp__cua__click")
    reloj.t += timedelta(minutes=12)            # 24 min: sin renovar habría caducado
    assert secre.estado()["estado"] == "tuyo"


def test_cua_no_suelta_una_reserva_de_un_turno_anterior(tmp_path):
    reloj = Reloj()
    secre, turno = _turno(tmp_path, reloj)
    secre.tomar("encargo que espera a la persona")
    reloj.t += timedelta(minutes=2)
    turno.empezar("s1")
    assert turno.antes_de_herramienta("s1", "mcp__cua__click") is None
    assert turno.acabar("s1") is None
    assert secre.estado()["estado"] == "tuyo"


def test_una_reserva_huerfana_de_cua_la_adopta_y_la_suelta_el_turno_siguiente(tmp_path):
    """Revisión del 9-12: un turno que acaba sin `on_session_end` (respuesta
    truncada, stream caído, gateway reiniciado) dejaba la reserva viva, y cada
    turno siguiente con cua la renovaba con el `desde` viejo sin soltarla."""
    reloj = Reloj()
    secre, turno = _turno(tmp_path, reloj)
    turno.empezar("s1")
    turno.antes_de_herramienta("s1", "mcp__cua__click")   # y el turno muere sin acabar
    reloj.t += timedelta(minutes=3)
    turno.empezar("s1")                                    # siguiente turno, misma sesión
    assert turno.antes_de_herramienta("s1", "mcp__cua__click") is None
    assert turno.acabar("s1") == {"ok": True, "estado": "libre"}
    hilo = Escritorio(tmp_path / "e.json", "hilo:t3", reloj)
    assert hilo.tomar("bajar práctica")["ok"]


def test_cua_no_adopta_una_reserva_explicita_de_otro_turno(tmp_path):
    reloj = Reloj()
    secre, turno = _turno(tmp_path, reloj)
    secre.tomar("encargo que espera a la persona")              # escritorio_tomar por el MCP
    reloj.t += timedelta(minutes=2)
    turno.empezar("s1")
    turno.antes_de_herramienta("s1", "mcp__cua__click")
    assert turno.acabar("s1") is None
    assert secre.estado()["motivo"] == "encargo que espera a la persona"


def test_dos_sesiones_del_mismo_dueno_no_se_pisan(tmp_path):
    reloj = Reloj()
    escritorio, a = _turno(tmp_path, reloj)
    _, b = _turno(tmp_path, reloj)
    a.empezar("a")
    b.empezar("b")
    assert a.antes_de_herramienta("a", "mcp__cua__click") is None
    assert b.antes_de_herramienta("b", "mcp__secretaria__cua_secuencia")
    assert b.acabar("b") is None
    assert escritorio.estado()["turno"].startswith("a@")
    assert a.acabar("a")["estado"] == "libre"


def test_revalida_el_dueno_aunque_no_toque_renovar(tmp_path):
    reloj = Reloj()
    escritorio, t = _turno(tmp_path, reloj)
    t.empezar("a")
    assert t.antes_de_herramienta("a", "mcp__cua__click") is None
    escritorio.soltar()
    otro = Escritorio(tmp_path / "e.json", "otro", reloj)
    assert otro.tomar("estudio")["ok"]
    assert t.antes_de_herramienta("a", "mcp__cua__click")
    assert t.acabar("a") is None
    assert otro.estado()["estado"] == "tuyo"
