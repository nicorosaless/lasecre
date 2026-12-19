"""`lasecre.chat_app`: el diario del chat de la app, el bus SSE en memoria
y la cola de «Deshacer» de las aprobaciones de un toque."""
from __future__ import annotations

import sqlite3
import stat
import threading
from datetime import datetime, timedelta, timezone

import pytest

from lasecre import chat_app
from lasecre.chat_app import BrokerSSE, ColaDeshacer, DiarioChat, SecretoEnDiario

T0 = datetime(2026, 12, 8, 10, 0, tzinfo=timezone.utc)
TOKEN = "Zq9xW2vT7pL4mN8rZq9xW2vT7pL4mN8rZq9xW2vT7pL"  # 43, con forma de cajita  # gitleaks:allow (falso)


def _en_disco(raiz) -> bytes:
    """Todo lo que SQLite dejó en disco: la base, el WAL y el SHM."""
    return b"".join(f.read_bytes() for f in sorted(raiz.glob("chat.sqlite3*")))


# --- DiarioChat --------------------------------------------------------------------


def test_el_diario_es_0600_y_en_wal(tmp_path):
    diario = DiarioChat(tmp_path)
    diario.registrar_entrada("u-1", "hola", ahora=T0)
    ruta = tmp_path / "chat.sqlite3"
    assert stat.S_IMODE(ruta.stat().st_mode) == 0o600
    with sqlite3.connect(ruta) as db:
        assert db.execute("PRAGMA journal_mode").fetchone()[0] == "wal"


def test_seq_crece_con_cada_evento(tmp_path):
    diario = DiarioChat(tmp_path)
    a, _ = diario.registrar_entrada("u-1", "uno", ahora=T0)
    b = diario.registrar_salida("final", {"texto": "dos"}, ahora=T0)
    c, _ = diario.registrar_entrada("u-2", "tres", ahora=T0)
    assert a["seq"] < b["seq"] < c["seq"]
    assert diario.ultimo_seq() == c["seq"]


def test_la_entrada_es_idempotente_por_uid(tmp_path):
    diario = DiarioChat(tmp_path)
    primero, nuevo = diario.registrar_entrada("u-1", "hola", adjuntos=[{"nombre": "a.pdf"}],
                                              ahora=T0)
    otra, repetido = diario.registrar_entrada("u-1", "hola otra vez", ahora=T0)
    assert nuevo is True and repetido is False
    assert otra["seq"] == primero["seq"] and otra["texto"] == "hola"
    assert primero["adjuntos"] == [{"nombre": "a.pdf"}]
    assert primero["autor"] == "dueno" and primero["tipo"] == "entrada"
    assert len(diario.desde(0)) == 1


def test_la_entrada_no_guarda_codigos(tmp_path):
    diario = DiarioChat(tmp_path)
    registro, _ = diario.registrar_entrada("u-1", "el código de verificación es 884189", ahora=T0)
    assert "884189" not in registro["texto"]
    assert b"884189" not in _en_disco(tmp_path)


def test_la_salida_solo_admite_los_tipos_conocidos(tmp_path):
    diario = DiarioChat(tmp_path)
    for tipo in ("final", "tarjeta", "secreto_estado", "aviso", "sistema"):
        diario.registrar_salida(tipo, {"texto": "x"} if tipo != "secreto_estado"
                                else {"cajita_id": "0123456789abcdef", "estado": "pedida"}, ahora=T0)
    for tipo in ("delta", "secreto", "entrada", "otro"):
        with pytest.raises(ValueError):
            diario.registrar_salida(tipo, {"texto": "x"}, ahora=T0)


def test_la_salida_con_uid_es_idempotente(tmp_path):
    diario = DiarioChat(tmp_path)
    a = diario.registrar_salida("final", {"texto": "hola"}, uid="turno-1", ahora=T0)
    b = diario.registrar_salida("final", {"texto": "hola"}, uid="turno-1", ahora=T0)
    assert a["seq"] == b["seq"] and len(diario.desde(0)) == 1


@pytest.mark.parametrize("payload", [
    {"cajita_id": "0123456789abcdef", "estado": "entregada", "token": TOKEN},
    {"cajita_id": "0123456789abcdef", "estado": "entregada", "valor": "Hunter2!"},
    {"cajita_id": "0123456789abcdef", "estado": "entregada", "extra": {"token": TOKEN}},
])
def test_secreto_estado_rechaza_token_y_valor(tmp_path, payload):
    diario = DiarioChat(tmp_path)
    with pytest.raises(SecretoEnDiario):
        diario.registrar_salida("secreto_estado", payload, ahora=T0)
    assert diario.desde(0) == []
    assert TOKEN.encode() not in _en_disco(tmp_path) and b"Hunter2" not in _en_disco(tmp_path)


def test_secreto_estado_solo_guarda_metadatos(tmp_path):
    diario = DiarioChat(tmp_path)
    r = diario.registrar_salida("secreto_estado", {"cajita_id": "0123456789abcdef",
                                                   "estado": "entregada", "etiqueta": "Clave",
                                                   "url": "https://x"}, ahora=T0)
    assert r["payload"] == {"cajita_id": "0123456789abcdef", "estado": "entregada",
                            "etiqueta": "Clave"}


def test_ningun_tipo_guarda_un_token_de_cajita(tmp_path):
    diario = DiarioChat(tmp_path)
    with pytest.raises(SecretoEnDiario):
        diario.registrar_salida("tarjeta", {"titulo": "x", "token": TOKEN}, ahora=T0)
    r = diario.registrar_salida("final", {"texto": f"abre https://caja:8469/s/{TOKEN} ya"},
                                ahora=T0)
    assert TOKEN not in r["payload"]["texto"]
    assert TOKEN.encode() not in _en_disco(tmp_path)


def test_desde_devuelve_lo_posterior_en_orden(tmp_path):
    diario = DiarioChat(tmp_path)
    seqs = [diario.registrar_entrada(f"u-{i}", f"m{i}", ahora=T0)[0]["seq"] for i in range(5)]
    assert [e["seq"] for e in diario.desde(seqs[1])] == seqs[2:]
    assert [e["seq"] for e in diario.desde(0, limite=2)] == seqs[:2]
    assert diario.desde(seqs[-1]) == []


def test_historial_pagina_hacia_atras(tmp_path):
    diario = DiarioChat(tmp_path)
    seqs = [diario.registrar_entrada(f"u-{i}", f"m{i}", ahora=T0)[0]["seq"] for i in range(6)]
    assert [e["seq"] for e in diario.historial(limite=2)] == seqs[-2:]
    assert [e["seq"] for e in diario.historial(antes=seqs[4], limite=3)] == seqs[1:4]
    assert diario.historial(antes=seqs[0]) == []


def test_podar_borra_lo_de_mas_de_30_dias(tmp_path):
    diario = DiarioChat(tmp_path)
    diario.registrar_entrada("viejo", "antiguo", ahora=T0 - timedelta(days=31))
    diario.registrar_entrada("nuevo", "reciente", ahora=T0 - timedelta(days=29))
    assert diario.podar(T0) == 1
    assert [e["uid"] for e in diario.desde(0)] == ["nuevo"]


def test_marcar_entregado(tmp_path):
    diario = DiarioChat(tmp_path)
    r, _ = diario.registrar_entrada("u-1", "hola", ahora=T0)
    assert r["entregado"] is False
    diario.marcar_entregado("u-1", T0)
    assert diario.registrar_entrada("u-1", "hola", ahora=T0)[0]["entregado"] is True


# --- BrokerSSE ------------------------------------------------------------------------


def test_el_broker_reparte_a_todos_los_suscriptores():
    broker = BrokerSSE()
    a, b = broker.suscribir(), broker.suscribir()
    broker.publicar("estado", {"fase": "pensando"})
    assert a.siguiente(0.1) == ("estado", {"fase": "pensando"})
    assert b.siguiente(0.1) == ("estado", {"fase": "pensando"})
    broker.cancelar(a)
    broker.publicar("aviso", {"texto": "x"})
    assert a.siguiente(0.01) is None
    assert b.siguiente(0.1)[0] == "aviso"


def test_el_snapshot_acumula_deltas_y_se_limpia_con_final():
    broker = BrokerSSE()
    assert broker.snapshot() is None
    broker.publicar("delta", {"turno": "t1", "texto": "Hola, "})
    broker.publicar("delta", {"turno": "t1", "texto": "la persona"})
    assert broker.snapshot() == {"turno": "t1", "texto": "Hola, la persona"}
    broker.publicar("final", {"turno": "t1", "texto": "Hola, la persona."})
    assert broker.snapshot() is None


def test_un_turno_nuevo_reinicia_el_snapshot():
    broker = BrokerSSE()
    broker.publicar("delta", {"turno": "t1", "texto": "viejo"})
    broker.publicar("delta", {"turno": "t2", "texto": "nuevo"})
    assert broker.snapshot() == {"turno": "t2", "texto": "nuevo"}


def test_el_snapshot_toma_el_texto_entero_del_segmento():
    broker = BrokerSSE()
    broker.publicar("delta", {"turno": "t1", "n": 1, "segmento": "t1:1",
                              "texto": "Hola", "completo": "Hola"})
    broker.publicar("delta", {"turno": "t1", "n": 1, "segmento": "t1:1",
                              "texto": "", "completo": "Hola, la persona"})  # reescrito
    assert broker.snapshot() == {"turno": "t1", "n": 1, "segmento": "t1:1",
                                 "texto": "Hola, la persona"}
    broker.publicar("final", {"turno": "t1", "segmento": "t1:1", "seq": 3})
    assert broker.snapshot() is None


def test_suscribir_con_snapshot_no_repite_lo_que_ya_va_en_el_snapshot():
    broker = BrokerSSE()
    broker.publicar("delta", {"turno": "t1", "texto": "Hola"})
    sub, snap = broker.suscribir_con_snapshot()
    assert snap == {"turno": "t1", "texto": "Hola"}
    assert sub.siguiente(0.01) is None  # lo de antes va solo en el snapshot
    broker.publicar("delta", {"turno": "t1", "texto": ", la persona"})
    assert sub.siguiente(0.1) == ("delta", {"turno": "t1", "texto": ", la persona"})
    assert broker.suscriptores() == 1


def test_el_broker_es_seguro_entre_hilos():
    broker = BrokerSSE()
    sub = broker.suscribir()
    hilos = [threading.Thread(target=lambda: [broker.publicar("delta", {"turno": "t", "texto": "x"})
                                              for _ in range(100)]) for _ in range(4)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()
    assert broker.snapshot()["texto"] == "x" * 400
    recibidos = 0
    while sub.siguiente(0.01) is not None:
        recibidos += 1
    assert recibidos == 400


def test_un_suscriptor_lento_se_descarta_sin_bloquear():
    broker = BrokerSSE(tope_cola=3)
    lento = broker.suscribir()
    for i in range(10):
        broker.publicar("estado", {"i": i})
    assert lento.cerrada
    assert broker.suscriptores() == 0


def test_el_secreto_viaja_por_el_bus_y_no_por_el_diario(tmp_path):
    diario = DiarioChat(tmp_path)
    broker = BrokerSSE()
    sub = broker.suscribir()
    broker.publicar("secreto", {"cajita_id": "0123456789abcdef", "token": TOKEN})
    assert sub.siguiente(0.1)[1]["token"] == TOKEN
    assert diario.desde(0) == []


# --- ColaDeshacer -----------------------------------------------------------------------


class Ejecutor:
    def __init__(self):
        self.llamadas = 0

    def __call__(self):
        self.llamadas += 1
        return "hecho"


def test_lo_reversible_se_ejecuta_ya_e_idempotente():
    cola, ej = ColaDeshacer(), Ejecutor()
    r = cola.programar("a1", "aprobar", irreversible=False, ejecutar=ej, ahora=T0)
    assert r["estado"] == "ejecutada" and ej.llamadas == 1
    assert cola.programar("a1", "aprobar", irreversible=False, ejecutar=ej, ahora=T0)["estado"] \
        == "ejecutada"
    assert ej.llamadas == 1


def test_un_rechazo_se_ejecuta_ya_aunque_sea_irreversible():
    cola, ej = ColaDeshacer(), Ejecutor()
    assert cola.programar("a1", "rechazar", irreversible=True, ejecutar=ej,
                          ahora=T0)["estado"] == "ejecutada"
    assert ej.llamadas == 1


def test_lo_irreversible_espera_10_segundos():
    cola, ej = ColaDeshacer(), Ejecutor()
    r = cola.programar("a1", "aprobar", irreversible=True, ejecutar=ej, ahora=T0)
    assert r["estado"] == "pendiente_deshacer" and r["segundos"] == 10
    assert r["deshacer_hasta"] == (T0 + timedelta(seconds=10)).isoformat()
    assert cola.flush(T0 + timedelta(seconds=9.9)) == [] and ej.llamadas == 0
    repetida = cola.programar("a1", "aprobar", irreversible=True, ejecutar=ej,
                              ahora=T0 + timedelta(seconds=3))
    assert repetida["deshacer_hasta"] == r["deshacer_hasta"]
    assert cola.flush(T0 + timedelta(seconds=10)) == ["a1"] and ej.llamadas == 1
    assert cola.flush(T0 + timedelta(seconds=20)) == [] and ej.llamadas == 1
    assert cola.estado("a1")["estado"] == "ejecutada"


def test_deshacer_dentro_de_la_ventana_cancela():
    cola, ej = ColaDeshacer(), Ejecutor()
    cola.programar("a1", "aprobar", irreversible=True, ejecutar=ej, ahora=T0)
    assert cola.deshacer("a1", ahora=T0 + timedelta(seconds=5)) == {"id": "a1",
                                                                    "estado": "cancelada"}
    assert cola.flush(T0 + timedelta(seconds=11)) == [] and ej.llamadas == 0
    assert cola.deshacer("a1", ahora=T0 + timedelta(seconds=6))["estado"] == "cancelada"


def test_deshacer_tarde_dice_ya_ejecutada():
    cola, ej = ColaDeshacer(), Ejecutor()
    cola.programar("a1", "aprobar", irreversible=True, ejecutar=ej, ahora=T0)
    assert cola.deshacer("a1", ahora=T0 + timedelta(seconds=10))["estado"] == "ya_ejecutada"
    assert ej.llamadas == 1  # el vencimiento se ejecuta, no se pierde
    cola.programar("a2", "aprobar", irreversible=False, ejecutar=ej, ahora=T0)
    assert cola.deshacer("a2", ahora=T0)["estado"] == "ya_ejecutada"


def test_deshacer_algo_que_no_existe():
    assert ColaDeshacer().deshacer("nada", ahora=T0)["estado"] == "desconocida"


def test_tras_deshacer_se_puede_volver_a_aprobar():
    cola, ej = ColaDeshacer(), Ejecutor()
    cola.programar("a1", "aprobar", irreversible=True, ejecutar=ej, ahora=T0)
    cola.deshacer("a1", ahora=T0)
    r = cola.programar("a1", "aprobar", irreversible=True, ejecutar=ej,
                       ahora=T0 + timedelta(seconds=30))
    assert r["estado"] == "pendiente_deshacer"
    cola.flush(T0 + timedelta(seconds=40))
    assert ej.llamadas == 1


def test_rechazar_algo_pendiente_lo_cancela_y_rechaza():
    cola, aprobar, rechazar = ColaDeshacer(), Ejecutor(), Ejecutor()
    cola.programar("a1", "aprobar", irreversible=True, ejecutar=aprobar, ahora=T0)
    assert cola.programar("a1", "rechazar", irreversible=True, ejecutar=rechazar,
                          ahora=T0)["estado"] == "ejecutada"
    cola.flush(T0 + timedelta(seconds=11))
    assert (aprobar.llamadas, rechazar.llamadas) == (0, 1)


def test_un_fallo_al_vencer_queda_anotado():
    cola = ColaDeshacer()

    def roto():
        raise RuntimeError("el almacén está bloqueado")

    cola.programar("a1", "aprobar", irreversible=True, ejecutar=roto, ahora=T0)
    assert cola.flush(T0 + timedelta(seconds=10)) == []
    assert cola.estado("a1") == {"id": "a1", "estado": "fallida", "error": "RuntimeError"}


def test_un_fallo_inmediato_sube_y_no_queda_ejecutada():
    cola = ColaDeshacer()

    def roto():
        raise RuntimeError("x")

    with pytest.raises(RuntimeError):
        cola.programar("a1", "aprobar", irreversible=False, ejecutar=roto, ahora=T0)
    ej = Ejecutor()
    assert cola.programar("a1", "aprobar", irreversible=False, ejecutar=ej,
                          ahora=T0)["estado"] == "ejecutada"


def test_la_decision_tiene_que_ser_aprobar_o_rechazar():
    with pytest.raises(ValueError):
        ColaDeshacer().programar("a1", "sesion", irreversible=False, ejecutar=Ejecutor(), ahora=T0)


def test_el_temporizador_ejecuta_solo(monkeypatch):
    hecho = threading.Event()
    cola = ColaDeshacer(ventana_segundos=0.05)
    cola.programar("a1", "aprobar", irreversible=True, ejecutar=hecho.set)
    parar = cola.iniciar_temporizador(cada_s=0.01)
    try:
        assert hecho.wait(2)
    finally:
        parar()


def test_el_broker_recuerda_la_ultima_tarea_sus_pasos_y_su_fotograma():
    broker = BrokerSSE()
    broker.publicar("tarea", {"id": "nav-1", "estado": "trabajando"})
    broker.publicar("paso", {"tarea_id": "nav-1", "n": 1, "resultado": None})
    broker.publicar("paso", {"tarea_id": "nav-1", "n": 1, "resultado": "ok"})
    broker.publicar("paso", {"tarea_id": "nav-1", "n": 2, "resultado": None})
    broker.publicar("fotograma", {"tarea_id": "nav-1", "id": "f1", "url": "/x"})
    broker.publicar("tarea", {"id": "nav-1", "estado": "hecha"})
    assert broker.tareas() == [{"id": "nav-1", "estado": "hecha"}]
    assert [(p["n"], p["resultado"]) for p in broker.pasos("nav-1")] == [(1, "ok"), (2, None)]
    assert broker.pasos("nav-9") == []
    assert [t for t, _ in broker.estados()] == ["tarea"]  # Al terminar se retira la imagen.


def test_una_tarea_a_medias_completa_la_que_habia_y_asi_llega_a_la_app():
    """El gateway reiniciado solo sabe `{id, estado: parada}`: la tarjeta conserva su título."""
    broker = BrokerSSE()
    sub = broker.suscribir()
    broker.publicar("tarea", {"id": "nav-1", "estado": "trabajando", "titulo": "Entrega la práctica"})
    broker.publicar("tarea", {"id": "nav-1", "estado": "parada"})
    assert broker.tareas() == [{"id": "nav-1", "estado": "parada", "titulo": "Entrega la práctica"}]
    sub._cola.get_nowait()
    assert sub._cola.get_nowait() == ("tarea", {"id": "nav-1", "estado": "parada", "titulo": "Entrega la práctica"})


def test_el_fotograma_viejo_no_se_reenvia_al_conectar():
    reloj = [100.0]
    broker = BrokerSSE(reloj=lambda: reloj[0])
    broker.publicar("tarea", {"id": "nav-1", "estado": "trabajando"})
    broker.publicar("fotograma", {"tarea_id": "nav-1", "id": "f1", "url": "/x"})
    reloj[0] += 61
    assert [t for t, _ in broker.estados()] == ["tarea"]


def test_el_broker_solo_recuerda_las_ultimas_tareas():
    broker = BrokerSSE()
    for i in range(30):
        broker.publicar("tarea", {"id": f"nav-{i}", "estado": "hecha"})
    assert len(broker.tareas()) == chat_app.TAREAS_RECORDADAS
    assert broker.tareas()[-1]["id"] == "nav-29"


def test_cancelar_pendientes_anula_lo_que_esperaba_su_deshacer():
    cola = ColaDeshacer()
    hechas = []
    cola.programar("a1", "aprobar", irreversible=True, ejecutar=lambda: hechas.append("a1"), ahora=T0)
    cola.programar("a2", "aprobar", irreversible=False, ejecutar=lambda: hechas.append("a2"), ahora=T0)
    assert cola.cancelar_pendientes(ahora=T0) == ["a1"]
    cola.flush(T0 + timedelta(seconds=30))
    assert hechas == ["a2"] and cola.estado("a1")["estado"] == "cancelada"


def test_el_modulo_no_importa_hermes():
    import re

    texto = open(chat_app.__file__, encoding="utf-8").read()
    assert not re.search(r"^\s*(import|from)\s+(hermes|gateway|plugin)\b", texto, re.M)


def test_primer_acceso_simultaneo_del_gateway_y_el_enlace(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from lasecre.chat_app import DiarioChat

    inicio = Barrier(8)

    def escribir(i):
        diario = DiarioChat(tmp_path)
        inicio.wait(timeout=5)
        return diario.registrar_salida("final", {"texto": str(i)})["seq"]

    with ThreadPoolExecutor(max_workers=8) as pool:
        assert sorted(pool.map(escribir, range(8))) == list(range(1, 9))
