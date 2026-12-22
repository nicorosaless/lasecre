"""El gateway que arranca sin el plugin de la secre ya no pasa en silencio.

Incidente del 20-12-2026: la actualización nocturna reinició `lasecre-gateway`,
Hermes arrancó sin el plugin (`Failed to load plugin 'lasecre'`), `/salud` (que
sirve el enlace) contestó y la versión se quedó; la app no recibió respuestas
en todo el día.

La señal es el latido (`<estado>/latido.json`): solo lo escribe el vigilante
del plugin, desde el proceso del gateway, con su `pid`. Un latido fresco con el
`pid` del gateway que corre ahora es el plugin cargado en ese gateway.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from lasecre import actualizar as act
from lasecre import caidas, chat_app, doctor, setup
from tests.test_actualizar import firmantes_de_prueba, maquina, publicar  # noqa: F401 — fixtures
from tests.test_doctor import lista, por_id  # noqa: F401 — fixture
from tests.test_enlace_chat import UID, _modulo, caja, pedir  # noqa: F401 — fixture
from tests.test_setup import ent  # noqa: F401 — fixture

T0 = datetime(2026, 12, 20, 3, 0, tzinfo=timezone.utc)


def _latido(raiz, pid: int, cuando: datetime) -> None:
    (raiz / caidas.LATIDO).write_text(json.dumps({"cuando": cuando.isoformat(), "pid": pid}))


# --- la señal ---------------------------------------------------------------------------------

def test_plugin_en_gateway_por_el_latido(tmp_path):
    assert caidas.plugin_en_gateway(tmp_path, 10, T0) is None          # nunca latió
    _latido(tmp_path, 10, T0 - timedelta(seconds=20))
    assert caidas.plugin_en_gateway(tmp_path, 10, T0) is True
    assert caidas.plugin_en_gateway(tmp_path, None, T0) is True         # sin pid: solo frescura
    assert caidas.plugin_en_gateway(tmp_path, 11, T0) is False          # el de antes del reinicio
    assert caidas.plugin_en_gateway(tmp_path, 10, T0 + caidas.SIN_LATIDO + timedelta(seconds=30)) is False


def test_otro_proceso_con_el_plugin_no_tapa_al_gateway(tmp_path, monkeypatch):
    """21 y 22-12-2026: la voz levanta otro Hermes con el plugin y escribe en el mismo estado. Su
    latido pisaba el del gateway, `secre doctor` decía «sin plugin» y dos versiones sanas se deshicieron."""
    for pid in (100, 200):                               # el gateway y, después, la voz
        monkeypatch.setattr(caidas.os, "getpid", lambda pid=pid: pid)
        caidas.latir(tmp_path, T0)
    assert caidas.plugin_en_gateway(tmp_path, 100, T0) is True
    assert caidas.plugin_en_gateway(tmp_path, 300, T0) is False
    caidas.latir(tmp_path, T0 + timedelta(minutes=5))    # sigue la voz; el gateway ya no late
    assert caidas.plugin_en_gateway(tmp_path, 100, T0 + timedelta(minutes=5)) is False
    caidas.latir(tmp_path, T0 + timedelta(minutes=30))
    assert [f.name for f in (tmp_path / caidas.LATIDOS).iterdir()] == ["200.json"]


# --- 1. la actualización vuelve atrás ---------------------------------------------------------

def test_version_que_arranca_sin_plugin_vuelve_atras(maquina):  # noqa: F811
    a, falso = maquina
    avisos = []
    a.avisar = avisos.append
    publicar(falso, "0.4.0", 4)
    falso.sanas["0.4.0"] = "sin_plugin"
    r = a.actualizar()
    assert not r["ok"] and r["resultado"] == "vuelta_atras", r
    assert "el gateway arrancó sin el plugin de la secre" in r["motivo"]
    assert "tampoco" not in r["motivo"]
    assert a.disp.apunta(a.disp.actual) == "git-111" and falso.corriendo == "git-111"
    assert a.estado().malas == ["0.4.0"]
    assert "sin el plugin" in avisos[-1]


def test_si_la_de_antes_tampoco_tenia_plugin_no_se_exige(maquina):  # noqa: F811
    """Solo cuenta como fallo lo que empeora (como con `secre doctor`)."""
    a, falso = maquina
    falso.sanas["git-111"] = "sin_plugin"
    publicar(falso, "0.4.0", 4)
    falso.sanas["0.4.0"] = "sin_plugin"
    assert a.actualizar()["resultado"] == "hecho"


def test_sistema_real_mira_el_latido_del_pid(tmp_path):
    sis = act.Sistema(env={"HOME": str(tmp_path)})
    assert sis.plugin(tmp_path, 77) is False                            # sin latido
    caidas.latir(tmp_path)
    import os
    assert sis.plugin(tmp_path, os.getpid()) is True
    assert sis.plugin(tmp_path, os.getpid() + 1) is False


# --- 2. secre doctor -------------------------------------------------------------------------

def _gateway(ent_, pid: int, activa: bool = True) -> None:  # noqa: F811
    ent_.ejecutar.respuestas[("systemctl", "--user", "show", setup.GATEWAY)] = setup.Resultado(
        0, f"ActiveState={'active' if activa else 'inactive'}\nNRestarts=0\nMainPID={pid}\n", "")


def test_doctor_en_verde_con_el_plugin_latiendo(lista):  # noqa: F811
    c = por_id(doctor.doctor(lista))["plugin"]
    assert c["ok"] is True and c["nivel"] == "error"


def test_doctor_rojo_si_el_gateway_arranco_sin_el_plugin(lista):  # noqa: F811
    _gateway(lista, 9999)                                    # reiniciado: otro pid, ningún latido suyo
    logs = lista.perfil / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    (logs / "agent.log").write_text(
        "2026-12-20 03:01:02 INFO hermes_cli.plugins: Loading plugins\n"
        "2026-12-20 03:01:02 WARNING hermes_cli.plugins: Failed to load plugin 'lasecre': "
        "No module named 'lasecre'\n")
    r = doctor.doctor(lista)
    c = por_id(r)["plugin"]
    assert r["ok"] is False
    assert (c["ok"], c["nivel"]) == (False, "error")
    assert "el gateway arrancó sin el plugin de la secre" in c["detalle"].lower()
    assert "No module named 'lasecre'" in c["detalle"]
    assert "agent.log" in c["arreglo"] and setup.GATEWAY in c["arreglo"]


def test_doctor_con_el_gateway_parado_no_duplica_el_error(lista):  # noqa: F811
    _gateway(lista, 0, activa=False)
    c = por_id(doctor.doctor(lista))["plugin"]
    assert (c["ok"], c["nivel"]) == (False, "aviso")


# --- 3. el enlace no deja el chat en silencio -------------------------------------------------

def test_mensaje_con_el_gateway_sin_plugin_deja_un_evento_sistema(caja, monkeypatch):  # noqa: F811
    enlace = caja.puente._ola1_post.__globals__      # el módulo del enlace que carga la fixture
    monkeypatch.setitem(enlace, "plugin_listo", lambda raiz: False)
    codigo, datos, _ = pedir(caja, "POST", "/api/chat/mensajes", {"uid": UID, "texto": "hola"})
    assert codigo == 202 and datos["estado"] == "en_cola"
    assert caja.despertados == []                    # no se lo da a un gateway que no lo atiende
    diario = chat_app.DiarioChat(caja.raiz)
    sistema = [e for e in diario.desde(0) if e["tipo"] == "sistema"]
    assert len(sistema) == 1 and "no puedo contestarte" in sistema[0]["texto"].lower()
    # Un reintento del mismo mensaje no repite el aviso.
    pedir(caja, "POST", "/api/chat/mensajes", {"uid": UID, "texto": "hola"})
    assert len([e for e in diario.desde(0) if e["tipo"] == "sistema"]) == 1
    # Cuando vuelve el plugin, el mensaje guardado entra solo.
    monkeypatch.setitem(enlace, "plugin_listo", lambda raiz: True)
    enlace["repartir_chat"](diario)
    assert [d["uid"] for d in caja.despertados] == [UID]


def test_plugin_listo_del_enlace(tmp_path, monkeypatch):
    modulo = _modulo()
    monkeypatch.setattr(modulo, "_pid_gateway", lambda: 4242)
    assert modulo.plugin_listo(tmp_path) is True                        # sin latido nunca: no se sabe
    _latido(tmp_path, 4242, datetime.now(timezone.utc))
    assert modulo.plugin_listo(tmp_path) is True
    _latido(tmp_path, 1111, datetime.now(timezone.utc))
    assert modulo.plugin_listo(tmp_path) is False
