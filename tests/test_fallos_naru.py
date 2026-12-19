"""«Esto falló» en Naru: la cola `feedback-fallos.jsonl` y sus rutas en el enlace.

El reporte se enlaza con el turno de Hermes (diario → `turn_id` → `session_id`
y el `assistant` de `state.db`) y nunca copia el texto del turno.
"""
from __future__ import annotations

import http.client
import importlib.machinery
import importlib.util
import json
import sqlite3
import stat
import threading
from datetime import datetime, timezone
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from lasecre import apns, chat_app, fallos_naru
from lasecre.util.fs import cerrojo

RAIZ = Path(__file__).resolve().parent.parent
SESION = "20261213_084014_a1b2c3d4"
TURNO = f"{SESION}:7c9e6679-7425-40de-944b-e07fc1f90ae7:0badc0de"
TEXTO = "Respuesta privada de la secre que no debe salir del diario"
UID = "0f8e4b2a-1111-4222-8333-944455556666"
DUENO = "ana@example.com"
MAC = "100.64.0.10"
TAILNET = {"X-Forwarded-For": MAC, "Tailscale-User-Login": DUENO}


def _diario(raiz: Path, turno: str = TURNO, n: int = 1, creado: datetime | None = None) -> dict:
    momento = creado or datetime(2026, 12, 13, 8, 40, 22, tzinfo=timezone.utc)
    diario = chat_app.DiarioChat(raiz)
    diario.registrar_entrada("u-" + str(n) + "-" + turno[-8:], "pregunta de Ana")
    return diario.registrar_salida("final", {"texto": TEXTO, "turno": turno, "n": n},
                                   uid=f"final-{turno}-{n}", ahora=momento)


def _state_db(ruta: Path, creado: datetime) -> Path:
    """Como el de Hermes tras reescribir el historial: cada mensaje dos veces,
    con `id` nuevo y el mismo `timestamp`; solo la copia nueva `active`."""
    db = sqlite3.connect(ruta)
    db.execute("CREATE TABLE messages (id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT,"
               " role TEXT, content TEXT, tool_calls TEXT, timestamp REAL, active INTEGER)")
    t = creado.timestamp()
    filas = [("user", "pregunta", None, t - 8), ("assistant", "", "[{}]", t - 3.4),
             ("tool", "{}", None, t - 2.8), ("assistant", TEXTO, None, t - 0.05)]
    for activa in (0, 1):
        for role, content, tools, ts in filas:
            db.execute("INSERT INTO messages (session_id, role, content, tool_calls, timestamp, active)"
                       " VALUES (?, ?, ?, ?, ?, ?)", (SESION, role, content, tools, ts, activa))
    # otra sesión a la misma hora no confunde
    db.execute("INSERT INTO messages (session_id, role, content, timestamp, active) VALUES"
               " ('otra', 'assistant', 'x', ?, 1)", (t,))
    db.commit()
    db.close()
    return ruta


@pytest.fixture
def raiz(tmp_path, monkeypatch):
    monkeypatch.delenv(fallos_naru.VAR_RUTA, raising=False)
    return tmp_path


def _lineas(raiz: Path) -> list[dict]:
    return [json.loads(x) for x in (raiz / fallos_naru.FICHERO).read_text().splitlines()]


# --- dominio ----------------------------------------------------------------------


def test_sesion_de_un_turn_id_de_hermes():
    assert fallos_naru.sesion_de_turno(TURNO) == SESION
    assert fallos_naru.sesion_de_turno("saludo-2026121") is None
    assert fallos_naru.sesion_de_turno("") is None


def test_apuntar_enlaza_con_el_turno_y_no_copia_el_texto(raiz):
    final = _diario(raiz)
    creado = datetime.fromisoformat(final["creado"])
    db = _state_db(raiz / "state.db", creado)
    codigo, r = fallos_naru.apuntar(raiz, {"uid": UID, "seq": final["seq"], "motivo": " Se inventó\nla fecha ",
                                           "version_app": "0.4.0 (202612140900)"},
                                    state_db=db, dispositivo="d_0a1b2c3d",
                                    ahora=datetime(2026, 12, 14, 9, 0, tzinfo=timezone.utc))
    assert codigo == 201 and r["estado"] == "activo" and r["duplicado"] is False
    assert r["id"].startswith("fb_") and len(r["id"]) == 15
    [linea] = _lineas(raiz)
    assert linea == {
        "v": 1, "id": r["id"], "ts": "2026-12-14T09:00:00.000Z", "evento": "marcado",
        "estado": "activo", "uid": UID,
        "diario": {"seq": final["seq"], "turno": TURNO, "n": 1, "creado": final["creado"]},
        "hermes": {"session_id": SESION, "mensaje_ts": pytest.approx(creado.timestamp() - 0.05),
                   "mensaje_id": 8},
        "motivo": "Se inventó la fecha",
        "app": {"version": "0.4.0 (202612140900)", "dispositivo": "d_0a1b2c3d"},
    }
    texto = (raiz / fallos_naru.FICHERO).read_text()
    assert TEXTO not in texto and "pregunta de Ana" not in texto
    assert stat.S_IMODE((raiz / fallos_naru.FICHERO).stat().st_mode) == 0o600
    # el `timestamp` encuentra el mensaje aunque el `id` ya no sea el activo
    fila = sqlite3.connect(db).execute(
        "SELECT role FROM messages WHERE session_id = ? AND timestamp = ? AND active = 1",
        (SESION, linea["hermes"]["mensaje_ts"])).fetchone()
    assert fila == ("assistant",)


def test_sin_state_db_o_sin_turno_de_hermes_apunta_igual(raiz):
    final = _diario(raiz, turno="saludo-2026121")
    codigo, r = fallos_naru.apuntar(raiz, {"uid": UID, "seq": final["seq"]}, state_db=raiz / "no.db")
    assert codigo == 201
    [linea] = _lineas(raiz)
    assert linea["hermes"] == {"session_id": None, "mensaje_ts": None, "mensaje_id": None}
    assert linea["motivo"] is None and linea["app"] == {"version": None, "dispositivo": None}


def test_no_se_marca_dos_veces_y_un_reintento_no_duplica(raiz):
    final = _diario(raiz)
    _, r = fallos_naru.apuntar(raiz, {"uid": UID, "seq": final["seq"]})
    otra = {"uid": "a" * 12, "seq": final["seq"], "motivo": "otra vez"}
    assert fallos_naru.apuntar(raiz, otra) == (200, {"ok": True, "id": r["id"], "estado": "activo",
                                                      "duplicado": True})
    assert fallos_naru.apuntar(raiz, {"uid": UID, "seq": final["seq"]})[1]["id"] == r["id"]
    assert len(_lineas(raiz)) == 1


def test_deshacer_es_append_only_idempotente_y_se_puede_volver_a_marcar(raiz):
    final = _diario(raiz)
    _, r = fallos_naru.apuntar(raiz, {"uid": UID, "seq": final["seq"]})
    assert fallos_naru.deshacer(raiz, r["id"], {"uid": "b" * 12})[1]["estado"] == "deshecho"
    assert fallos_naru.deshacer(raiz, r["id"])[1]["duplicado"] is True
    lineas = _lineas(raiz)
    assert [x["evento"] for x in lineas] == ["marcado", "deshecho"]
    assert set(lineas[1]) == {"v", "id", "ts", "evento", "estado", "uid", "app"}
    assert fallos_naru.activos(raiz / fallos_naru.FICHERO) == []
    codigo, nuevo = fallos_naru.apuntar(raiz, {"uid": "c" * 12, "seq": final["seq"]})
    assert codigo == 201 and nuevo["id"] != r["id"]
    assert fallos_naru.activos(raiz / fallos_naru.FICHERO) == [{"id": nuevo["id"], "seq": final["seq"]}]


@pytest.mark.parametrize("datos", [
    None, [], {"seq": 1}, {"uid": "corto", "seq": 1}, {"uid": UID}, {"uid": UID, "seq": "1"},
    {"uid": UID, "seq": True}, {"uid": UID, "seq": 0}, {"uid": UID, "seq": 1, "motivo": 3},
    {"uid": UID, "seq": 1, "motivo": "x" * 281}, {"uid": UID, "seq": 1, "version_app": "<script>"},
])
def test_lo_que_no_vale_es_fallo_invalido(raiz, datos):
    _diario(raiz)
    with pytest.raises(fallos_naru.FalloInvalido):
        fallos_naru.apuntar(raiz, datos)
    assert not (raiz / fallos_naru.FICHERO).exists()


def test_un_seq_que_no_es_una_respuesta_es_sin_turno(raiz):
    final = _diario(raiz)
    with pytest.raises(fallos_naru.SinTurno):
        fallos_naru.apuntar(raiz, {"uid": UID, "seq": final["seq"] - 1})  # la entrada del usuario
    with pytest.raises(fallos_naru.SinTurno):
        fallos_naru.deshacer(raiz, "fb_000000000000")


def test_la_ruta_sale_del_entorno(raiz, monkeypatch):
    monkeypatch.setenv(fallos_naru.VAR_RUTA, str(raiz / "otra" / "cola.jsonl"))
    final = _diario(raiz)
    fallos_naru.apuntar(raiz, {"uid": UID, "seq": final["seq"]})
    assert (raiz / "otra" / "cola.jsonl").exists() and not (raiz / fallos_naru.FICHERO).exists()


def test_activos_lee_bajo_el_cerrojo(raiz):
    final = _diario(raiz)
    fallos_naru.apuntar(raiz, {"uid": UID, "seq": final["seq"]})
    ruta = raiz / fallos_naru.FICHERO
    leido = threading.Event()
    with cerrojo(ruta.with_name(ruta.name + ".lock")):
        hilo = threading.Thread(target=lambda: (fallos_naru.activos(ruta), leido.set()), daemon=True)
        hilo.start()
        assert not leido.wait(0.3)  # espera a que el escritor suelte
    assert leido.wait(5)


def test_el_mensaje_de_state_db_no_es_uno_posterior(raiz):
    """Con dos `assistant` en la ventana, el del `final` es el de antes, no el siguiente."""
    final = _diario(raiz)
    creado = datetime.fromisoformat(final["creado"])
    db = _state_db(raiz / "state.db", creado)
    conexion = sqlite3.connect(db)
    conexion.execute("INSERT INTO messages (session_id, role, content, timestamp, active)"
                     " VALUES (?, 'assistant', 'la siguiente', ?, 1)", (SESION, creado.timestamp() + 3))
    conexion.commit()
    conexion.close()
    m = fallos_naru.mensaje_en_state_db(db, SESION, final["creado"])
    assert m == {"mensaje_ts": pytest.approx(creado.timestamp() - 0.05, abs=1e-3), "mensaje_id": 8}
    # si el de Hermes va un poco por detrás del diario, se sigue encontrando
    solo_despues = raiz / "despues.db"
    conexion = sqlite3.connect(solo_despues)
    conexion.execute("CREATE TABLE messages (id INTEGER PRIMARY KEY, session_id TEXT, role TEXT,"
                     " content TEXT, timestamp REAL, active INTEGER)")
    conexion.execute("INSERT INTO messages VALUES (1, ?, 'assistant', 'x', ?, 1)", (SESION, creado.timestamp() + 2))
    conexion.commit()
    conexion.close()
    assert fallos_naru.mensaje_en_state_db(solo_despues, SESION, final["creado"])["mensaje_id"] == 1


def test_una_linea_rota_no_tumba_la_cola(raiz):
    final = _diario(raiz)
    _, r = fallos_naru.apuntar(raiz, {"uid": UID, "seq": final["seq"]})
    with open(raiz / fallos_naru.FICHERO, "a") as f:
        f.write('{"id": "fb_cortad')
    assert fallos_naru.activos(raiz / fallos_naru.FICHERO) == [{"id": r["id"], "seq": final["seq"]}]


# --- HTTP en el enlace --------------------------------------------------------------


def _modulo():
    ruta = RAIZ / "scripts" / "secre-enlace-t3"
    cargador = importlib.machinery.SourceFileLoader("secre_enlace_t3_fallos", str(ruta))
    spec = importlib.util.spec_from_loader("secre_enlace_t3_fallos", cargador)
    modulo = importlib.util.module_from_spec(spec)
    cargador.exec_module(modulo)
    return modulo


@pytest.fixture
def enlace(tmp_path, monkeypatch):
    from lasecre import rutas
    from lasecre.dispositivos import Dispositivos

    monkeypatch.setenv("SECRETARIA_AVISOS_CLAVE", str(tmp_path / "avisos-clave"))
    monkeypatch.delenv(fallos_naru.VAR_RUTA, raising=False)
    token = apns.emparejamiento().token

    class RutasFalsas:
        raiz_estado = tmp_path
        db_estado = tmp_path / "estado.sqlite3"

    monkeypatch.setattr(rutas, "Rutas", RutasFalsas)
    m = _modulo()
    perfil = tmp_path / "perfil"
    perfil.mkdir()
    monkeypatch.setattr(m, "PERFIL", perfil)

    class Puente(m.Puente):
        acceso_cajita = (DUENO, frozenset({MAC}))
        broker = chat_app.BrokerSSE()

    servidor = ThreadingHTTPServer(("127.0.0.1", 0), Puente)
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    sesiones = Dispositivos(tmp_path)
    iphone, _ = sesiones.canjear(sesiones.ofrecer().codigo_largo, "Naru", "ios")

    class E:
        pass

    e = E()
    e.raiz, e.puerto, e.perfil = tmp_path, servidor.server_address[1], perfil
    e.iphone = {**TAILNET, "Authorization": f"Bearer {iphone}"}
    e.de_siempre = {**TAILNET, "Authorization": f"Bearer {token}"}
    yield e
    servidor.shutdown()
    servidor.server_close()


def pedir(e, metodo, ruta, cuerpo=None, cabeceras=None):
    conexion = http.client.HTTPConnection("127.0.0.1", e.puerto, timeout=10)
    datos = json.dumps(cuerpo).encode() if cuerpo is not None else None
    cab = dict(e.iphone if cabeceras is None else cabeceras)
    if datos is not None:
        cab["Content-Type"] = "application/json"
    conexion.request(metodo, ruta, body=datos, headers=cab)
    r = conexion.getresponse()
    cuerpo_r = json.loads(r.read().decode() or "null")
    conexion.close()
    return r.status, cuerpo_r


@pytest.mark.parametrize("metodo,ruta,cuerpo", [
    ("POST", "/api/chat/fallos", {"uid": UID, "seq": 2}),
    ("POST", "/api/chat/fallos/fb_000000000000/deshacer", {}),
    ("GET", "/api/chat/fallos", None),
])
def test_sin_llaves_es_403(enlace, metodo, ruta, cuerpo):
    assert pedir(enlace, metodo, ruta, cuerpo, cabeceras=TAILNET)[0] == 403
    assert not (enlace.raiz / fallos_naru.FICHERO).exists()


@pytest.mark.parametrize("metodo,ruta,cuerpo", [
    ("POST", "/api/chat/fallos", {"uid": UID, "seq": 2}),
    ("POST", "/api/chat/fallos/fb_000000000000/deshacer", {}),
    ("GET", "/api/chat/fallos", None),
])
def test_el_bearer_de_avisos_no_vale_solo_dispositivos(enlace, metodo, ruta, cuerpo):
    """Como `GET /api/aprobaciones/<id>`: Naru solo usa el token de su emparejamiento."""
    _diario(enlace.raiz)
    assert pedir(enlace, metodo, ruta, cuerpo, cabeceras=enlace.de_siempre)[0] == 403
    assert not (enlace.raiz / fallos_naru.FICHERO).exists()


def test_listar_con_la_cola_rota_es_500_json(enlace, monkeypatch):
    def romper(_ruta):
        raise OSError("disco")
    monkeypatch.setattr(fallos_naru, "activos", romper)
    assert pedir(enlace, "GET", "/api/chat/fallos") == (500, {"ok": False, "error": "No he podido leerlo"})


def test_marcar_listar_y_deshacer_por_http(enlace, capfd):
    final = _diario(enlace.raiz)
    _state_db(enlace.perfil / "state.db", datetime.fromisoformat(final["creado"]))
    codigo, r = pedir(enlace, "POST", "/api/chat/fallos",
                      {"uid": UID, "seq": final["seq"], "motivo": "motivo secreto", "version_app": "0.4.0"})
    assert codigo == 201 and r["ok"] is True
    [linea] = _lineas(enlace.raiz)
    assert linea["hermes"]["session_id"] == SESION and linea["hermes"]["mensaje_ts"] is not None
    assert linea["app"]["dispositivo"].startswith("d_")
    # el fallo nuevo deja un borrador de issue para «Informar de un fallo» (contratos-app §7)
    from lasecre import issues
    [borrador] = issues.Borradores(enlace.raiz).listar()
    assert borrador.tipo == "usuario" and "motivo secreto" in borrador.cuerpo
    assert pedir(enlace, "POST", "/api/chat/fallos", {"uid": "d" * 12, "seq": final["seq"]})[0] == 200
    assert len(issues.Borradores(enlace.raiz).listar()) == 1  # el repetido no redacta otro
    assert pedir(enlace, "GET", "/api/chat/fallos") == (
        200, {"ok": True, "fallos": [{"id": r["id"], "seq": final["seq"]}]})
    # deshacer sin cuerpo también vale
    conexion = http.client.HTTPConnection("127.0.0.1", enlace.puerto, timeout=10)
    conexion.request("POST", f"/api/chat/fallos/{r['id']}/deshacer", headers=enlace.iphone)
    respuesta = conexion.getresponse()
    assert respuesta.status == 200 and json.loads(respuesta.read())["estado"] == "deshecho"
    conexion.close()
    assert pedir(enlace, "GET", "/api/chat/fallos")[1]["fallos"] == []
    salida = capfd.readouterr()
    assert "motivo secreto" not in salida.out + salida.err


def test_errores_por_http(enlace):
    final = _diario(enlace.raiz)
    assert pedir(enlace, "POST", "/api/chat/fallos", {"uid": UID, "seq": "x"})[0] == 400
    assert pedir(enlace, "POST", "/api/chat/fallos", {"uid": UID, "seq": final["seq"] + 9})[0] == 404
    assert pedir(enlace, "POST", "/api/chat/fallos/fb_000000000000/deshacer", {})[0] == 404
    assert pedir(enlace, "POST", "/api/chat/fallos/fb_nope/deshacer", {})[0] == 404  # no es ruta
