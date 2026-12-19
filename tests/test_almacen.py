"""El almacén es lo único que comparten el plugin (gateway) y el servidor MCP."""
from __future__ import annotations

import dataclasses
from datetime import timedelta

import pytest

from lasecre.almacen import (
    Almacen,
    EstadoSolicitud,
    SolicitudDesconocida,
    TareaDesconocida,
    TipoSolicitud,
)
from lasecre.dosfa import RemitenteAjeno
from lasecre.estados import Estado, Razon, Tarea
from lasecre.permisos import Accion


@pytest.fixture
def almacen(tmp_path):
    with Almacen(tmp_path / "estado.sqlite3") as a:
        yield a


# --- tareas ---------------------------------------------------------------


def test_una_tarea_guardada_se_relee_igual(almacen, t0):
    tarea = Tarea.nueva("t1", "matricular PAR", t0)
    almacen.guardar(tarea)
    assert almacen.leer("t1") == tarea


def test_el_historial_sobrevive_al_viaje_por_sqlite(almacen, t0):
    tarea = Tarea.nueva("t1", "matricular PAR", t0)
    tarea = tarea.transicionar(Estado.TRABAJANDO, Razon.INICIO, t0, detalle="arranca")
    tarea = tarea.transicionar(Estado.ESPERANDO_2FA, Razon.REQUIERE_2FA, t0)
    almacen.guardar(tarea)
    releida = almacen.leer("t1")
    assert releida == tarea
    assert [p.razon for p in releida.historial] == [Razon.INICIO, Razon.REQUIERE_2FA]


def test_guardar_dos_veces_no_duplica_el_historial(almacen, t0):
    tarea = Tarea.nueva("t1", "x", t0).transicionar(Estado.TRABAJANDO, Razon.INICIO, t0)
    almacen.guardar(tarea)
    almacen.guardar(tarea)
    assert len(almacen.leer("t1").historial) == 1


def escrituras_fuera_de_transaccion(sentencias: list[str]) -> list[str]:
    """Las que la conexión en autocommit confirmaría (y sincronizaría) sueltas."""
    fuera, dentro = [], False
    for s in sentencias:
        orden = s.split(None, 1)[0].upper()
        if orden == "BEGIN":
            dentro = True
        elif orden in ("COMMIT", "ROLLBACK"):
            dentro = False
        elif orden in ("INSERT", "DELETE", "UPDATE") and not dentro:
            fuera.append(s)
    return fuera


def test_guardar_es_una_sola_transaccion(almacen, t0):
    # La conexión va en autocommit: sin BEGIN, cada sentencia es un commit y
    # un fsync del WAL, y otro proceso podría ver la tarea sin su historial.
    tarea = Tarea.nueva("t1", "x", t0).transicionar(Estado.TRABAJANDO, Razon.INICIO, t0)
    tarea = tarea.transicionar(Estado.ESPERANDO_2FA, Razon.REQUIERE_2FA, t0)
    sentencias: list[str] = []
    almacen.conexion.set_trace_callback(sentencias.append)
    almacen.guardar(tarea)
    almacen.conexion.set_trace_callback(None)
    assert escrituras_fuera_de_transaccion(sentencias) == []
    assert [s.split(None, 1)[0].upper() for s in sentencias].count("COMMIT") == 1
    assert almacen.leer("t1") == tarea


def test_guardar_a_medias_no_deja_nada(almacen, t0):
    previa = Tarea.nueva("t1", "x", t0).transicionar(Estado.TRABAJANDO, Razon.INICIO, t0)
    almacen.guardar(previa)
    nueva = previa.transicionar(Estado.ESPERANDO_2FA, Razon.REQUIERE_2FA, t0)
    # Un paso roto: revienta al montar las filas del historial, tras el UPSERT.
    nueva = dataclasses.replace(nueva, historial=(*nueva.historial, None))
    with pytest.raises(AttributeError):
        almacen.guardar(nueva)
    assert almacen.leer("t1") == previa
    assert not almacen.conexion.in_transaction


def test_leer_lo_que_no_existe_devuelve_none(almacen):
    assert almacen.leer("fantasma") is None


def test_activas_deja_fuera_las_terminales(almacen, t0):
    viva = Tarea.nueva("viva", "a", t0)
    muerta = Tarea.nueva("muerta", "b", t0).cancelar(t0)
    almacen.guardar(viva)
    almacen.guardar(muerta)
    assert [t.id for t in almacen.activas()] == ["viva"]


def test_activas_devuelve_la_mas_reciente_primero(almacen, t0, reloj):
    almacen.guardar(Tarea.nueva("vieja", "a", t0))
    almacen.guardar(Tarea.nueva("nueva", "b", reloj.avanzar(minutes=5)))
    assert [t.id for t in almacen.activas()] == ["nueva", "vieja"]


def test_transicionar_persiste_y_devuelve_la_tarea_nueva(almacen, t0):
    almacen.guardar(Tarea.nueva("t1", "x", t0))
    tarea = almacen.transicionar("t1", Estado.TRABAJANDO, Razon.INICIO, t0)
    assert tarea.estado is Estado.TRABAJANDO
    assert almacen.leer("t1").estado is Estado.TRABAJANDO


def test_transicionar_una_tarea_que_no_existe_es_un_error(almacen, t0):
    with pytest.raises(TareaDesconocida):
        almacen.transicionar("fantasma", Estado.TRABAJANDO, Razon.INICIO, t0)


# --- solicitudes ----------------------------------------------------------


def test_una_solicitud_2fa_nace_pendiente_y_con_ventana(almacen, t0):
    s = almacen.crear_solicitud(
        TipoSolicitud.DOSFA, "Raco — Google Chrome", propietario=7, ahora=t0, timeout_s=300
    )
    assert s.estado is EstadoSolicitud.PENDIENTE
    assert s.expira_en == t0 + timedelta(seconds=300)
    assert almacen.solicitud(s.id) == s


def test_pendientes_filtra_por_tipo_y_por_caducidad(almacen, t0, reloj):
    dosfa = almacen.crear_solicitud(TipoSolicitud.DOSFA, "v", 7, t0, timeout_s=60)
    almacen.crear_solicitud(TipoSolicitud.APROBACION, "entregar", 7, t0, timeout_s=60)
    assert [s.id for s in almacen.pendientes(t0, TipoSolicitud.DOSFA)] == [dosfa.id]
    assert len(almacen.pendientes(t0)) == 2
    assert almacen.pendientes(reloj.avanzar(seconds=61)) == ()


def test_sin_avisar_deja_de_serlo_al_marcarla(almacen, t0):
    s = almacen.crear_solicitud(TipoSolicitud.DOSFA, "v", 7, t0)
    assert [x.id for x in almacen.sin_avisar(t0)] == [s.id]
    almacen.marcar_avisada(s.id, clarify_id="c-1")
    assert almacen.sin_avisar(t0) == ()
    assert almacen.solicitud(s.id).clarify_id == "c-1"


def test_resolver_una_solicitud_la_saca_de_pendientes(almacen, t0):
    s = almacen.crear_solicitud(TipoSolicitud.APROBACION, "entregar", 7, t0)
    almacen.resolver(s.id, EstadoSolicitud.CONCEDIDA, t0)
    assert almacen.pendientes(t0) == ()
    assert almacen.solicitud(s.id).estado is EstadoSolicitud.CONCEDIDA


def test_resolver_lo_que_no_existe_es_un_error(almacen, t0):
    with pytest.raises(SolicitudDesconocida):
        almacen.resolver("fantasma", EstadoSolicitud.CONCEDIDA, t0)


def test_caducar_marca_las_vencidas_y_devuelve_sus_ids(almacen, t0, reloj):
    s = almacen.crear_solicitud(TipoSolicitud.DOSFA, "v", 7, t0, timeout_s=60)
    assert almacen.caducar(t0) == ()
    assert almacen.caducar(reloj.avanzar(seconds=61)) == (s.id,)
    assert almacen.solicitud(s.id).estado is EstadoSolicitud.CADUCADA


def test_expirar_pendientes_se_lleva_todo_lo_vivo(almacen, t0):
    a = almacen.crear_solicitud(TipoSolicitud.DOSFA, "v", 7, t0)
    b = almacen.crear_solicitud(TipoSolicitud.APROBACION, "entregar", 7, t0)
    assert sorted(almacen.expirar_pendientes(t0)) == sorted([a.id, b.id])
    assert almacen.pendientes(t0) == ()


def test_una_solicitud_2fa_rehidrata_su_ventana_del_dominio(almacen, t0):
    s = almacen.crear_solicitud(TipoSolicitud.DOSFA, "v", propietario=7, ahora=t0)
    sesion = s.como_sesion_dosfa()
    assert sesion.propietario == 7
    assert sesion.pendiente(t0)
    with pytest.raises(RemitenteAjeno):
        sesion.aceptar("314159", remitente_id=99, ahora=t0)
    assert sesion.aceptar("314159", remitente_id=7, ahora=t0).revelar() == "314159"


def test_una_solicitud_de_aprobacion_rehidrata_su_accion(almacen, t0):
    s = almacen.crear_solicitud(
        TipoSolicitud.APROBACION, "entregar", 7, t0, accion=Accion.ENTREGAR
    )
    assert s.accion is Accion.ENTREGAR
    assert almacen.solicitud(s.id).accion is Accion.ENTREGAR


def test_la_solicitud_nunca_guarda_una_columna_para_el_codigo(almacen, t0):
    almacen.crear_solicitud(TipoSolicitud.DOSFA, "v", 7, t0)
    columnas = {fila[1] for fila in almacen.conexion.execute("PRAGMA table_info(solicitudes)")}
    assert not columnas & {"codigo", "digitos", "respuesta_texto", "secreto"}


# --- vigilancias ---------------------------------------------------------


def test_una_vigilancia_de_un_tipo_retirado_se_ignora_sin_borrarla(almacen, t0):
    # La base viva conserva vigilancias `devin` de antes de quitar Devin de la
    # caja. Leerlas no puede tumbar la lista ni el /sesiones; tampoco se
    # borran, porque son historia.
    from lasecre.vigilancias import TipoVigilancia

    almacen.crear_vigilancia(TipoVigilancia.PID, "9", "build", t0)
    with almacen.conexion:
        for vid, estado in (("vieja-hecha", "hecha"), ("vieja-viva", "viva")):
            almacen.conexion.execute(
                "INSERT INTO vigilancias (id, tipo, objetivo, descripcion, estado,"
                " creada_en, expira_en, umbral_inactividad_s)"
                " VALUES (?, 'devin', 'north-star', '', ?, ?, ?, 300)",
                (vid, estado, t0.isoformat(), (t0 + timedelta(days=1)).isoformat()),
            )

    assert [v.objetivo for v in almacen.vigilancias()] == ["9"]
    assert [v.objetivo for v in almacen.vigilancias_vivas(t0)] == ["9"]
    assert almacen.vigilancia("vieja-viva") is None
    quedan = almacen.conexion.execute(
        "SELECT COUNT(*) FROM vigilancias WHERE tipo = 'devin'"
    ).fetchone()[0]
    assert quedan == 2


# --- sesión del propietario ----------------------------------------------


def test_la_ultima_sesion_del_propietario_se_recuerda(almacen, t0):
    assert almacen.sesion() is None
    almacen.recordar_sesion("agent:main:telegram:dm:42", chat_id="42", propietario=7, ahora=t0)
    sesion = almacen.sesion()
    assert (sesion.session_key, sesion.chat_id, sesion.propietario) == (
        "agent:main:telegram:dm:42",
        "42",
        7,
    )


def test_recordar_una_sesion_nueva_sustituye_a_la_anterior(almacen, t0, reloj):
    almacen.recordar_sesion("k1", "42", 7, t0)
    almacen.recordar_sesion("k2", "43", 7, reloj.avanzar(minutes=1))
    assert almacen.sesion().session_key == "k2"


# --- concurrencia entre procesos -----------------------------------------


def test_dos_conexiones_ven_el_mismo_estado(tmp_path, t0):
    ruta = tmp_path / "estado.sqlite3"
    with Almacen(ruta) as escritor, Almacen(ruta) as lector:
        escritor.guardar(Tarea.nueva("t1", "x", t0))
        assert lector.leer("t1") is not None


def test_el_fichero_de_estado_no_es_legible_por_otros(tmp_path, t0):
    import os
    import stat

    ruta = tmp_path / "estado.sqlite3"
    with Almacen(ruta) as a:
        a.guardar(Tarea.nueva("t1", "x", t0))
    assert stat.S_IMODE(os.stat(ruta).st_mode) == 0o600


def test_el_almacen_se_puede_usar_desde_otro_hilo(almacen, t0):
    # Dentro del gateway el vigilante y el hook de entrada son hilos distintos
    # sobre el mismo objeto. Sin check_same_thread=False esto era un
    # ProgrammingError silencioso dentro del hilo.
    import threading

    almacen.guardar(Tarea.nueva("t1", "x", t0))
    visto: list[str | None] = []

    def leer():
        tarea = almacen.leer("t1")
        visto.append(None if tarea is None else tarea.id)

    hilo = threading.Thread(target=leer)
    hilo.start()
    hilo.join(5)
    assert visto == ["t1"]


# --- aprobaciones gastadas (la guarda de envíos por terminal) -------------


def _concedida(almacen, momento, accion=Accion.ENVIAR):
    s = almacen.crear_solicitud(TipoSolicitud.APROBACION, accion.value, 7, momento, accion=accion)
    return almacen.resolver(s.id, EstadoSolicitud.CONCEDIDA, momento)


def test_una_aprobacion_se_gasta_una_sola_vez_aunque_haya_dos_procesos(tmp_path, t0):
    ruta = tmp_path / "estado.sqlite3"
    with Almacen(ruta) as gateway, Almacen(ruta) as mcp:
        s = _concedida(mcp, t0)
        assert gateway.gastar_aprobacion(s.id, t0, "envío") is True
        assert mcp.gastar_aprobacion(s.id, t0, "otro envío") is False


def test_las_concedidas_sin_gastar_se_filtran_por_accion_propietario_y_ventana(almacen, t0):
    vieja = _concedida(almacen, t0 - timedelta(minutes=11))
    buena = _concedida(almacen, t0)
    _concedida(almacen, t0, Accion.BORRAR)
    gastada = _concedida(almacen, t0)
    almacen.gastar_aprobacion(gastada.id, t0)
    ids = [s.id for s in almacen.aprobaciones_sin_gastar(Accion.ENVIAR, 7, t0 - timedelta(minutes=10), t0)]
    assert ids == [buena.id]
    assert vieja.id not in ids
    assert almacen.aprobaciones_sin_gastar(Accion.ENVIAR, 8, t0 - timedelta(minutes=10), t0) == ()


def test_un_almacen_de_antes_gana_la_tabla_de_gastadas(tmp_path, t0):
    import sqlite3
    ruta = tmp_path / "estado.sqlite3"
    with Almacen(ruta) as a:
        s = _concedida(a, t0)
    conexion = sqlite3.connect(ruta)
    conexion.execute("DROP TABLE aprobaciones_gastadas")
    conexion.close()
    with Almacen(ruta) as a:
        assert a.gastar_aprobacion(s.id, t0) is True


# --- formato de lo que se pide (pedir_dato) -----------------------------------


def test_una_solicitud_de_dato_recuerda_su_formato(tmp_path, t0):
    from lasecre.datos import Formato

    with Almacen(tmp_path / "e.sqlite3") as almacen:
        creada = almacen.crear_solicitud(TipoSolicitud.DOSFA, "Telegram Web", 7, t0,
                                         formato=Formato.TELEFONO)
        leida = almacen.solicitud(creada.id)
    assert leida.formato is Formato.TELEFONO
    assert leida.como_sesion_dosfa().formato is Formato.TELEFONO


def test_sin_formato_una_ventana_espera_un_codigo(tmp_path, t0):
    from lasecre.datos import Formato

    with Almacen(tmp_path / "e.sqlite3") as almacen:
        creada = almacen.crear_solicitud(TipoSolicitud.DOSFA, "Racó", 7, t0)
        assert almacen.solicitud(creada.id).formato is Formato.CODIGO


def test_una_base_de_antes_gana_la_columna_formato_sin_perder_filas(tmp_path, t0):
    import sqlite3

    from lasecre.datos import Formato

    ruta = tmp_path / "vieja.sqlite3"
    with Almacen(ruta) as almacen:
        vieja = almacen.crear_solicitud(TipoSolicitud.DOSFA, "Racó", 7, t0)
    conexion = sqlite3.connect(ruta)
    conexion.execute("ALTER TABLE solicitudes DROP COLUMN formato")
    conexion.commit()
    conexion.close()
    with Almacen(ruta) as almacen:
        assert almacen.solicitud(vieja.id).formato is Formato.CODIGO
        nueva = almacen.crear_solicitud(TipoSolicitud.DOSFA, "x", 7, t0, formato=Formato.TEXTO)
        assert almacen.solicitud(nueva.id).formato is Formato.TEXTO


def test_se_sabe_si_una_espera_se_resolvio_hace_poco(tmp_path, t0):
    from datetime import timedelta

    with Almacen(tmp_path / "e.sqlite3") as almacen:
        s = almacen.crear_solicitud(TipoSolicitud.DOSFA, "x", 7, t0)
        assert not almacen.resuelta_desde(TipoSolicitud.DOSFA, t0 - timedelta(seconds=20))
        almacen.resolver(s.id, EstadoSolicitud.CONCEDIDA, t0 + timedelta(seconds=5))
        assert almacen.resuelta_desde(TipoSolicitud.DOSFA, t0)
        assert not almacen.resuelta_desde(TipoSolicitud.DOSFA, t0 + timedelta(seconds=6))
