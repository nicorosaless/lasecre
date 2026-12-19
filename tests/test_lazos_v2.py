"""lazos v2 (asuntos de semanas): migración, expediente, escalera +0/+7/+14 y
recordatorios de fechas firmes."""
from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from lasecre import lazos
from lasecre.lazos import LazoError, Lazos

AHORA = datetime(2026, 12, 1, 9, 30, tzinfo=timezone.utc)
DIA = timedelta(days=1)
RAIZ = Path(__file__).resolve().parent.parent

_ESQUEMA_V1 = """
CREATE TABLE lazos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tipo TEXT NOT NULL,
    clave TEXT NOT NULL,
    titulo TEXT NOT NULL,
    detalle TEXT NOT NULL DEFAULT '',
    vence_en TEXT,
    estado TEXT NOT NULL DEFAULT 'abierto',
    contexto TEXT NOT NULL DEFAULT '{}',
    creado TEXT NOT NULL,
    ultimo_aviso TEXT,
    cerrado TEXT,
    UNIQUE (tipo, clave)
);
CREATE INDEX lazos_estado ON lazos (estado, vence_en);
"""


def _iso(m):
    return m.astimezone(timezone.utc).isoformat()


def _bd_v1(directorio: Path) -> Path:
    directorio.mkdir(parents=True, exist_ok=True)
    ruta = directorio / lazos.FICHERO
    db = sqlite3.connect(ruta)
    db.executescript(_ESQUEMA_V1)
    filas = [
        ("correo", "google:h1:m1", "Sin respuesta: Beca", "Para ana@x", _iso(AHORA - 12 * DIA), "abierto",
         json.dumps({"cuenta": "google", "hilo": "h1", "plazo_confirmado": False}),
         _iso(AHORA - 15 * DIA), _iso(AHORA - 10 * DIA), None),
        ("pr", "marta/secre#4", "PR secre#4: Arreglo", "CI en rojo", _iso(AHORA - DIA), "abierto",
         json.dumps({"repo": "marta/secre", "numero": 4}), _iso(AHORA - 2 * DIA), None, None),
        ("manual", "marta", "Que conteste Marta", "", None, "resuelto", "{}",
         _iso(AHORA - 20 * DIA), None, _iso(AHORA - 5 * DIA)),
    ]
    db.executemany("INSERT INTO lazos (tipo, clave, titulo, detalle, vence_en, estado, contexto, creado,"
                   " ultimo_aviso, cerrado) VALUES (?,?,?,?,?,?,?,?,?,?)", filas)
    db.commit()
    db.close()
    return ruta


def _columnas(ruta: Path) -> set[str]:
    db = sqlite3.connect(ruta)
    try:
        return {f[1] for f in db.execute("PRAGMA table_info(lazos)")}
    finally:
        db.close()


@pytest.fixture
def reloj():
    class Reloj:
        ahora = AHORA

        def __call__(self):
            return self.ahora

    return Reloj()


@pytest.fixture
def almacen(tmp_path, reloj):
    return Lazos(tmp_path / "estado", reloj=reloj)


# --- migración ----------------------------------------------------------------


def test_una_bd_v1_migra_sin_perder_filas_y_las_columnas_nuevas_funcionan(tmp_path, reloj):
    ruta = _bd_v1(tmp_path / "estado")
    almacen = Lazos(tmp_path / "estado", reloj=reloj)
    todos = {l.clave: l for l in almacen.listar(None)}
    assert set(todos) == {"google:h1:m1", "marta/secre#4", "marta"}
    correo = todos["google:h1:m1"]
    assert correo.titulo == "Sin respuesta: Beca" and correo.detalle == "Para ana@x"
    assert correo.contexto == {"cuenta": "google", "hilo": "h1", "plazo_confirmado": False}
    assert correo.vence_en == AHORA - 12 * DIA and correo.ultimo_aviso == AHORA - 10 * DIA
    assert todos["marta"].estado == "resuelto"
    assert {"tipo_asunto", "paso", "proxima_revision", "vence", "vence_fuente", "plazo_confirmado",
            "condicion_cierre", "historial_json", "creado_por", "ignorados"} <= _columnas(ruta)
    # Defaults seguros, y el «aviso único y silencio eterno» entra en la escalera.
    assert correo.tipo_asunto == "espera_correo" and correo.historial == ()
    assert correo.paso == 1 and correo.proxima_revision == AHORA - 3 * DIA
    assert todos["marta/secre#4"].tipo_asunto == "otro" and todos["marta/secre#4"].paso == 0
    assert correo.creado_por == "auto" and correo.ignorados == 0 and correo.plazo_confirmado is False
    # Operativas: se puede anotar y posponer una fila vieja.
    almacen.anotar_hito(correo.id, "Llamé a secretaría", "usuario")
    assert [h["texto"] for h in almacen.leer_expediente(correo.id)["historial"]] == ["Llamé a secretaría"]


def test_la_migracion_es_idempotente(tmp_path, reloj):
    ruta = _bd_v1(tmp_path / "estado")
    Lazos(tmp_path / "estado", reloj=reloj).listar()
    antes = _columnas(ruta)
    primera = [l for l in Lazos(tmp_path / "estado", reloj=reloj).listar(None)]
    reloj.ahora = AHORA + 30 * DIA
    segunda = [l for l in Lazos(tmp_path / "estado", reloj=reloj).listar(None)]
    assert _columnas(ruta) == antes and primera == segunda


def test_solo_lectura_lee_una_bd_v1_sin_migrarla(tmp_path):
    ruta = _bd_v1(tmp_path / "estado")
    leidos = {l.clave: l for l in Lazos(tmp_path / "estado", solo_lectura=True).listar(None)}
    assert len(leidos) == 3 and all(l.historial == () for l in leidos.values())
    # Lo mismo que daría la migración, sin escribir.
    assert leidos["google:h1:m1"].paso == 1 and leidos["google:h1:m1"].proxima_revision == AHORA - 3 * DIA
    assert leidos["marta/secre#4"].paso == 0 and leidos["marta/secre#4"].tipo_asunto == "otro"
    assert "paso" not in _columnas(ruta)
    assert Lazos(tmp_path / "estado", solo_lectura=True).resumen_asuntos_md(AHORA)


def test_una_bd_nueva_nace_con_el_esquema_v2(almacen):
    almacen.abrir("manual", "x", "X")
    assert "historial_json" in _columnas(almacen.ruta)


# --- asuntos largos -------------------------------------------------------------


def test_abrir_asunto_con_campos_nuevos(almacen):
    vence = AHORA + 20 * DIA
    lazo = almacen.abrir_asunto("Reclamación de la matrícula", tipo_asunto="tramite",
                                condicion_cierre="que devuelvan los 120 €", vence=vence,
                                vence_fuente="correo:upc:m9", plazo_confirmado=True)
    assert lazo.tipo == "manual" and lazo.tipo_asunto == "tramite" and lazo.creado_por == "usuario"
    assert lazo.vence == vence and lazo.vence_fuente == "correo:upc:m9" and lazo.plazo_confirmado
    assert lazo.proxima_revision == AHORA + timedelta(days=lazos.TIPOS_ASUNTO["tramite"]["dias_espera"])
    assert lazo.condicion_cierre == "que devuelvan los 120 €"
    assert [h["texto"] for h in lazo.historial][0].startswith("abierto")


def test_toda_fecha_lleva_fuente_y_nunca_se_inventa(almacen):
    with pytest.raises(LazoError):
        almacen.abrir_asunto("Algo", vence=AHORA + DIA)              # sin fuente
    with pytest.raises(LazoError):
        almacen.abrir_asunto("Algo", plazo_confirmado=True)          # confirmado sin fecha
    with pytest.raises(LazoError):
        almacen.abrir_asunto("Algo", tipo_asunto="inventado")


def test_abrir_retrocompatible_acepta_los_campos_nuevos(almacen):
    lazo, nuevo = almacen.abrir("manual", "k", "K", tipo_asunto="suscripcion", condicion_cierre="baja hecha",
                                creado_por="modulo")
    assert nuevo and lazo.tipo_asunto == "suscripcion" and lazo.creado_por == "modulo"
    correo, _ = almacen.abrir("correo", "c", "C")
    assert correo.tipo_asunto == "espera_correo"
    with pytest.raises(LazoError):
        almacen.abrir("manual", "z", "Z", creado_por="marciano")


def test_anotar_hito_acota_el_historial_y_mueve_la_revision(almacen, reloj):
    lazo = almacen.abrir_asunto("Ticket de la VPN", tipo_asunto="tramite")
    for i in range(30):
        reloj.ahora = AHORA + timedelta(minutes=i)
        almacen.anotar_hito(lazo.id, f"hito {i}", "correo")
    exp = almacen.leer_expediente(lazo.id)
    assert len(exp["historial"]) == lazos.MAX_HISTORIAL == 20
    assert exp["historial"][-1]["texto"] == "hito 29" and exp["historial"][0]["texto"] == "hito 10"
    revisar = AHORA + 3 * DIA
    otra = almacen.anotar_hito(f"lazo:{lazo.id}", "Me dicen que lo miran", "correo", proxima_revision=revisar)
    assert otra.proxima_revision == revisar
    with pytest.raises(LazoError):
        almacen.anotar_hito(999, "x", "usuario")


def test_anotar_hito_no_guarda_codigos(almacen):
    lazo = almacen.abrir_asunto("Alta en la web")
    almacen.anotar_hito(lazo.id, "Me llegó el código 482913 por SMS", "usuario")
    assert "482913" not in json.dumps(almacen.leer_expediente(lazo.id))


def test_posponer_por_dias_o_hasta_y_anota_el_motivo(almacen):
    lazo = almacen.abrir_asunto("Fianza del piso")
    pospuesto = almacen.posponer(lazo.id, dias=7, motivo="esperar_7d")
    assert pospuesto.proxima_revision == AHORA + 7 * DIA
    assert "esperar_7d" in pospuesto.historial[-1]["texto"]
    hasta = AHORA + 10 * DIA
    assert almacen.posponer(lazo.id, hasta=hasta).proxima_revision == hasta
    with pytest.raises(LazoError):
        almacen.posponer(lazo.id)
    with pytest.raises(LazoError):
        almacen.posponer(lazo.id, dias=1, hasta=hasta)
    with pytest.raises(LazoError):
        almacen.posponer(lazo.id, dias=0)


def test_leer_expediente_trae_todo(almacen):
    lazo, _ = almacen.abrir("correo", "google:h7:m7", "Sin respuesta: Fianza", detalle="Para casero@x",
                            contexto={"cuenta": "google", "hilo": "h7"})
    almacen.anotar_hito(lazo.id, "Reenviado con el contrato", "usuario")
    exp = almacen.leer_expediente(lazo.id)
    assert exp["id"] == lazo.id and exp["tipo_asunto"] == "espera_correo" and exp["paso"] == 0
    assert exp["contexto"]["hilo"] == "h7" and exp["historial"][0]["fuente"] == "usuario"
    for campo in ("proxima_revision", "vence", "vence_fuente", "plazo_confirmado", "condicion_cierre",
                  "creado_por", "ignorados", "estado", "creado"):
        assert campo in exp
    with pytest.raises(LazoError):
        almacen.leer_expediente(404)


def test_resumen_asuntos_md_una_linea_por_asunto_vivo(almacen):
    a = almacen.abrir_asunto("Reclamación matrícula", tipo_asunto="tramite")
    almacen.abrir_asunto("Pago dudoso", vence=AHORA + 5 * DIA, vence_fuente="sms", plazo_confirmado=False)
    almacen.programar_recordatorio("pec2", "Entrega PEC2", AHORA + 5 * DIA, "raco:aviso:77",
                                   plazo_confirmado=True, tipo_asunto="entrega")
    c = almacen.abrir_asunto("Cerrado ya")
    almacen.cerrar(c.id)
    md = almacen.resumen_asuntos_md(AHORA)
    lineas = md.splitlines()
    assert len(lineas) == 3 and all(l.startswith("- #") for l in lineas)
    assert f"#{a.id}" in md and "tramite" in md and "Cerrado ya" not in md
    linea_pago = next(l for l in lineas if "Pago dudoso" in l)
    assert "vence" not in linea_pago                           # sin confirmar no se enseña
    assert "vence" in next(l for l in lineas if "PEC2" in l)
    for i in range(30):
        almacen.abrir_asunto(f"Asunto {i}")
    corto = almacen.resumen_asuntos_md(AHORA, limite=5).splitlines()
    assert len(corto) == 6 and "más" in corto[-1]
    assert all(len(l) <= 240 for l in corto)


# --- escalera +0 / +7 / +14 -----------------------------------------------------


def _correo(almacen, vence=AHORA - timedelta(hours=1)):
    lazo, _ = almacen.abrir("correo", "google:h1:m1", "Sin respuesta: Beca", detalle="Para ana@x",
                            vence_en=vence, contexto={"cuenta": "google", "hilo": "h1"})
    return lazo


def test_escalera_sin_respuesta_avisa_escala_pregunta_y_caduca_en_silencio(almacen):
    lazo = _correo(almacen)
    assert [l.id for l in almacen.pendientes_de_revision(AHORA)] == [lazo.id]
    e0 = almacen.avanzar_escalon(lazo.id, AHORA)
    assert e0.accion == "aviso_inicial" and e0.clave_aviso == f"lazo:{lazo.id}"
    tras = almacen.leer_expediente(lazo.id)
    assert tras["paso"] == 1 and tras["proxima_revision"] == _iso(AHORA + 7 * DIA)
    assert almacen.vencidos(AHORA) == []
    assert almacen.pendientes_de_revision(AHORA + 6 * DIA) == []

    e1 = almacen.avanzar_escalon(lazo.id, AHORA + 7 * DIA)
    assert e1.accion == "aviso_escalado" and e1.paso == 2
    assert e1.acciones_sugeridas == ("borrador", "esperar_7d", "cerrar")
    assert e1.proxima_revision == AHORA + 14 * DIA

    e2 = almacen.avanzar_escalon(lazo.id, AHORA + 14 * DIA)
    assert e2.accion == "pregunta_cierre" and "cerrar" in e2.acciones_sugeridas
    e3 = almacen.avanzar_escalon(lazo.id, AHORA + 21 * DIA)
    assert e3.accion == "caducado"
    final = almacen.leer_expediente(lazo.id)
    assert final["estado"] == "caducado" and final["proxima_revision"] is None
    assert almacen.pendientes_de_revision(AHORA + 60 * DIA) == []
    assert [h["fuente"] for h in final["historial"]] == ["escalera"] * 4


def test_tocar_el_asunto_aplaza_el_cierre(almacen):
    lazo = _correo(almacen)
    for d in (0, 7, 14):
        almacen.avanzar_escalon(lazo.id, AHORA + d * DIA)
    almacen.posponer(lazo.id, dias=7, motivo="esperar_7d")   # el botón tras la pregunta
    assert almacen.avanzar_escalon(lazo.id, AHORA + 21 * DIA).accion == "pregunta_cierre"
    assert almacen.avanzar_escalon(lazo.id, AHORA + 28 * DIA).accion == "caducado"


def test_avanzar_es_idempotente_en_el_mismo_momento(almacen):
    lazo = _correo(almacen)
    assert almacen.avanzar_escalon(lazo.id, AHORA).accion == "aviso_inicial"
    assert almacen.avanzar_escalon(lazo.id, AHORA) is None
    assert almacen.leer_expediente(lazo.id)["paso"] == 1


def test_un_pr_escalado_no_sugiere_borrador(almacen):
    lazo, _ = almacen.abrir("pr", "o/r#1", "PR r#1", vence_en=AHORA - DIA)
    almacen.avanzar_escalon(lazo.id, AHORA)
    assert "borrador" not in almacen.avanzar_escalon(lazo.id, AHORA + 7 * DIA).acciones_sugeridas


def test_un_asunto_sin_vence_entra_por_su_revision(almacen):
    lazo = almacen.abrir_asunto("Devolución Amazon", proxima_revision=AHORA + 2 * DIA)
    assert almacen.pendientes_de_revision(AHORA + DIA) == []
    assert almacen.siguiente_escalon(lazo, AHORA + DIA) is None
    assert almacen.avanzar_escalon(lazo.id, AHORA + 2 * DIA).accion == "aviso_inicial"


def test_reabrir_con_otra_fecha_reinicia_la_escalera(almacen):
    lazo = _correo(almacen)
    almacen.avanzar_escalon(lazo.id, AHORA)
    almacen.abrir("correo", "google:h1:m1", "Sin respuesta: Beca", vence_en=AHORA + DIA, reabrir=True)
    exp = almacen.leer_expediente(lazo.id)
    assert exp["paso"] == 0 and exp["ignorados"] == 0
    assert almacen.avanzar_escalon(lazo.id, AHORA + 2 * DIA).accion == "aviso_inicial"


def test_cerrar_como_caducado_es_valido(almacen):
    lazo = almacen.abrir_asunto("X")
    assert almacen.cerrar(lazo.id, "caducado").estado == "caducado"
    with pytest.raises(LazoError):
        almacen.cerrar(lazo.id, "abierto")


# --- recordatorios de fechas firmes ---------------------------------------------


def test_sin_plazo_confirmado_solo_propone_y_no_escribe(tmp_path):
    almacen = Lazos(tmp_path / "estado", reloj=lambda: AHORA)
    r = almacen.programar_recordatorio("pec2", "Entrega PEC2", AHORA + 5 * DIA, "correo:upc:m1",
                                       plazo_confirmado=False, tipo_asunto="entrega")
    assert r["programado"] is False and r["propuesta"] is True
    assert r["cuando_sugerido"] == _iso(AHORA + 5 * DIA - timedelta(hours=48))
    assert not (tmp_path / "estado").exists()


def test_una_entrega_recuerda_48_y_6_horas_antes_sin_duplicar(almacen):
    vence = AHORA + 5 * DIA
    r = almacen.programar_recordatorio("pec2", "Entrega PEC2", vence, "raco:aviso:77",
                                       plazo_confirmado=True, tipo_asunto="entrega")
    assert r["programado"] is True and r["nuevo"] is True
    assert r["hitos"] == [_iso(vence - timedelta(hours=48)), _iso(vence - timedelta(hours=6))]
    otra = almacen.programar_recordatorio("pec2", "Entrega PEC2", vence, "raco:aviso:77",
                                          plazo_confirmado=True, tipo_asunto="entrega")
    assert otra["id"] == r["id"] and otra["nuevo"] is False
    assert len(almacen.listar()) == 1
    assert len(almacen.leer_expediente(r["id"])["historial"]) == 1
    assert almacen.vencidos(vence + DIA) == []           # la escalera vieja no lo toca

    antes = vence - timedelta(hours=48)
    assert almacen.pendientes_de_revision(antes - timedelta(minutes=1)) == []
    e = almacen.avanzar_escalon(r["id"], antes)
    assert e.accion == "recordatorio" and e.horas_antes == 48 and e.acciones_sugeridas == ("no_recordar",)
    assert e.proxima_revision == vence - timedelta(hours=6)
    e = almacen.avanzar_escalon(r["id"], vence - timedelta(hours=5))
    assert e.accion == "recordatorio" and e.horas_antes == 6 and e.proxima_revision == vence   # luego caduca
    assert almacen.pendientes_de_revision(vence - timedelta(hours=1)) == []
    assert almacen.avanzar_escalon(r["id"], vence + timedelta(hours=1)).accion == "caducado"
    assert almacen.listar() == []


def test_salta_los_hitos_ya_pasados(almacen):
    vence = AHORA + timedelta(hours=10)
    r = almacen.programar_recordatorio("p", "Práctica", vence, "raco", plazo_confirmado=True,
                                       tipo_asunto="entrega")
    assert r["hitos"] == [_iso(vence - timedelta(hours=6))]
    assert r["proxima_revision"] == _iso(vence - timedelta(hours=6))


@pytest.mark.parametrize("tipo", ["suscripcion", "tramite", "recordatorio"])
def test_el_resto_recuerda_24_horas_antes_o_lo_indicado(almacen, tipo):
    vence = AHORA + 5 * DIA
    r = almacen.programar_recordatorio(f"k-{tipo}", "Renovar", vence, "correo:google:m3",
                                       plazo_confirmado=True, tipo_asunto=tipo)
    assert r["hitos"] == [_iso(vence - timedelta(hours=24))]
    r2 = almacen.programar_recordatorio(f"k2-{tipo}", "Renovar 2", vence, "correo:google:m3",
                                        plazo_confirmado=True, tipo_asunto=tipo, antelaciones_h=(48,))
    assert r2["hitos"] == [_iso(vence - timedelta(hours=48))]


def test_si_se_mueve_el_plazo_recalcula_y_lo_anota(almacen):
    madrid = lazos.ZONA
    tres = datetime(2026, 12, 3, 23, 59, tzinfo=madrid)
    seis = datetime(2026, 12, 6, 23, 59, tzinfo=madrid)
    r = almacen.programar_recordatorio("prac3", "Práctica 3", tres, "raco:aviso:1",
                                       plazo_confirmado=True, tipo_asunto="entrega")
    movido = almacen.programar_recordatorio("prac3", "Práctica 3", seis, "raco:aviso:2",
                                            plazo_confirmado=True, tipo_asunto="entrega")
    assert movido["id"] == r["id"] and movido["cambio"] is True
    exp = almacen.leer_expediente(r["id"])
    assert exp["vence"] == _iso(seis) and exp["vence_fuente"] == "raco:aviso:2"
    assert exp["proxima_revision"] == _iso(seis - timedelta(hours=48))
    assert "03/12" in exp["historial"][-1]["texto"] and "06/12" in exp["historial"][-1]["texto"]
    assert exp["historial"][-1]["fuente"] == "raco:aviso:2"


def test_no_recordar_en_un_toque_y_no_revive(almacen):
    vence = AHORA + 5 * DIA
    r = almacen.programar_recordatorio("cuota", "Cuota gimnasio", vence, "correo:google:m5",
                                       plazo_confirmado=True, tipo_asunto="suscripcion")
    cancelado = almacen.cancelar_recordatorio("cuota")
    assert cancelado.estado == "descartado" and cancelado.proxima_revision is None
    assert "no_recordar" in cancelado.historial[-1]["texto"]
    again = almacen.programar_recordatorio("cuota", "Cuota gimnasio", vence, "correo:google:m5",
                                           plazo_confirmado=True, tipo_asunto="suscripcion")
    assert again["programado"] is False and again["cancelado"] is True
    assert almacen.listar() == []
    with pytest.raises(LazoError):
        almacen.cancelar_recordatorio("no-existe")
    assert almacen.cancelar_recordatorio(r["id"]).estado == "descartado"


def test_un_recordatorio_resuelto_no_revive_con_la_misma_fecha_pero_si_si_se_mueve(almacen):
    vence = AHORA + 5 * DIA
    r = almacen.programar_recordatorio("p1", "Práctica 1", vence, "raco:1", plazo_confirmado=True,
                                       tipo_asunto="entrega")
    almacen.cerrar(r["id"], "resuelto")                       # la entregó antes
    otra = almacen.programar_recordatorio("p1", "Práctica 1", vence, "raco:1", plazo_confirmado=True,
                                          tipo_asunto="entrega")
    assert otra["programado"] is False and otra["cerrado"] == "resuelto"
    assert almacen.listar() == []
    movida = almacen.programar_recordatorio("p1", "Práctica 1", vence + 2 * DIA, "raco:2",
                                            plazo_confirmado=True, tipo_asunto="entrega")
    assert movida["programado"] is True and movida["cambio"] is True
    assert [l.id for l in almacen.listar()] == [r["id"]]


def test_programar_valida_fechas(almacen):
    with pytest.raises(LazoError):
        almacen.programar_recordatorio("x", "X", AHORA + DIA, "", plazo_confirmado=True)
    with pytest.raises(LazoError):
        almacen.programar_recordatorio("x", "X", datetime(2026, 12, 9), "raco", plazo_confirmado=True)
    pasado = almacen.programar_recordatorio("x", "X", AHORA - DIA, "raco", plazo_confirmado=True)
    assert pasado["programado"] is False and pasado["motivo"] == "ya_vencido"


# --- el script ----------------------------------------------------------------


def _script():
    spec = importlib.util.spec_from_loader(
        "secre_lazos_v2", importlib.machinery.SourceFileLoader("secre_lazos_v2", str(RAIZ / "scripts/secre-lazos.py")))
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


# El script es de la instancia del autor (config/lasecre/publico.txt): sin él,
# sus pruebas se saltan.
script = _script() if (RAIZ / "scripts/secre-lazos.py").exists() else None
con_script = pytest.mark.skipif(script is None, reason="scripts/secre-lazos.py no sale al repo público")


class _Vacia:
    def enviados(self, cuenta, dias):
        return []

    def hilo(self, cuenta, hilo):
        return []

    def abiertos(self):
        return []

    def estado(self, repo, numero):
        return None


class _Rep:
    def __init__(self):
        self.eventos = []

    def emitir(self, evento):
        self.eventos.append(evento)
        return "enviado"


def _pasada(raiz, cuando, rep, **kw):
    return script.pasada(raiz, cuando, repartidor=rep, correo=_Vacia(), prs=_Vacia(), **kw)


@con_script
def test_la_pasada_recorre_la_escalera_con_metadatos_y_caduca_retirando(tmp_path):
    almacen = Lazos(tmp_path, reloj=lambda: AHORA)
    lazo = _correo(almacen)
    rep = _Rep()
    _pasada(tmp_path, AHORA, rep)
    [inicial] = rep.eventos
    assert inicial.clave == f"lazo:{lazo.id}" and inicial.contexto["paso"] == 1
    assert inicial.contexto["tipo_asunto"] == "espera_correo"
    _pasada(tmp_path, AHORA + DIA, rep)
    assert len(rep.eventos) == 1
    informe = _pasada(tmp_path, AHORA + 7 * DIA, rep)
    escalado = rep.eventos[-1]
    assert informe["escalados"] == 1
    assert escalado.clave != inicial.clave and escalado.estado == "abierto"
    assert escalado.contexto["acciones_sugeridas"] == ["borrador", "esperar_7d", "cerrar"]
    assert escalado.contexto["gmail_hilo"] == {"cuenta": "google", "hilo": "h1"}
    assert escalado.contexto["paso"] == 2 and escalado.contexto["proxima_revision"] == _iso(AHORA + 14 * DIA)
    _pasada(tmp_path, AHORA + 14 * DIA, rep)
    assert rep.eventos[-1].contexto["acciones_sugeridas"][0] == "cerrar"
    n = len(rep.eventos)
    informe = _pasada(tmp_path, AHORA + 21 * DIA, rep)
    assert informe["caducados"] == 1
    retiradas = rep.eventos[n:]
    assert retiradas and all(e.estado == "resuelto" for e in retiradas)
    assert {e.clave for e in retiradas} >= {inicial.clave, escalado.clave}
    assert lazos.Lazos(tmp_path).listar() == []


@con_script
def test_los_escalados_por_pasada_tienen_tope(tmp_path):
    almacen = Lazos(tmp_path, reloj=lambda: AHORA)
    for i in range(5):
        lazo, _ = almacen.abrir("manual", f"m{i}", f"M{i}", vence_en=AHORA - DIA)
        almacen.avanzar_escalon(lazo.id, AHORA)
    rep = _Rep()
    informe = _pasada(tmp_path, AHORA + 7 * DIA, rep)
    assert informe["escalados"] == script.MAX_ESCALADOS_POR_PASADA == 3
    otra = _pasada(tmp_path, AHORA + 7 * DIA + timedelta(hours=1), rep)
    assert otra["escalados"] == 2


@con_script
def test_la_bandera_apaga_el_resumen_pero_avanza_la_escalera(tmp_path, monkeypatch):
    monkeypatch.setenv("SECRE_LAZOS_SIN_AVISO_RESUMEN", "1")
    almacen = Lazos(tmp_path, reloj=lambda: AHORA)
    for i in range(3):
        almacen.abrir("manual", f"m{i}", f"M{i}", vence_en=AHORA - DIA)
    rep = _Rep()
    informe = _pasada(tmp_path, AHORA, rep)
    assert rep.eventos == [] and informe["silenciados"] == 3
    assert almacen.vencidos(AHORA) == [] and all(l.paso == 1 for l in almacen.listar())


@con_script
def test_la_pasada_emite_los_recordatorios_con_urgencia_alta(tmp_path):
    almacen = Lazos(tmp_path, reloj=lambda: AHORA)
    vence = AHORA + 2 * DIA
    r = almacen.programar_recordatorio("pec2", "Entrega PEC2", vence, "raco:aviso:77",
                                       plazo_confirmado=True, tipo_asunto="entrega")
    rep = _Rep()
    informe = _pasada(tmp_path, vence - timedelta(hours=47), rep)
    [ev] = rep.eventos
    assert informe["recordados"] == 1 and ev.urgencia == "alta" and ev.grupo == "agenda"
    assert "PEC2" in ev.titulo and ev.contexto["acciones_sugeridas"] == ["no_recordar"]
    assert ev.contexto["lazo"] == r["id"] and ev.contexto["tipo_asunto"] == "entrega"
    _pasada(tmp_path, vence - timedelta(hours=46), rep)
    assert len(rep.eventos) == 1


@con_script
def test_seco_trabaja_sobre_una_copia_y_no_toca_la_bd(tmp_path, monkeypatch, capsys):
    ruta = _bd_v1(tmp_path / "estado")
    antes = ruta.read_bytes()
    monkeypatch.setattr(script, "fuentes_reales", lambda: (_Vacia(), _Vacia()))
    assert script.main(["--seco", "--estado", str(tmp_path / "estado")]) == 0
    salida = capsys.readouterr().out
    assert salida.startswith("seco:") and "Beca" in salida
    assert ruta.read_bytes() == antes and "paso" not in _columnas(ruta)
    assert sorted(p.name for p in (tmp_path / "estado").iterdir()) == [lazos.FICHERO]


@con_script
def test_seco_sin_bd_no_crea_nada(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(script, "fuentes_reales", lambda: (_Vacia(), _Vacia()))
    assert script.main(["--seco", "--estado", str(tmp_path / "e")]) == 0
    assert not (tmp_path / "e").exists()
