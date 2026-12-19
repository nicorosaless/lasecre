"""Rutas de gestión de la Bandeja y los Plazos en `secre-enlace-t3`, y las
herramientas `bandeja_*` y `plazos_*` de la secre (P2, 2026-12-11)."""

from __future__ import annotations

import http.client
import json
import sys
import time
from datetime import datetime, timezone

import pytest

from lasecre import bandeja_avisos, eventos
from tests.test_enlace_chat import SIN_AUTH, caja, pedir  # noqa: F401 — fixture

GMAIL = {"gmail_hilo": "1a262a9287012db3", "de": "Ana <ana@upc.edu>"}


@pytest.fixture(autouse=True)
def _reglas(tmp_path, monkeypatch):
    monkeypatch.setenv("SECRETARIA_AVISOS_REGLAS", str(tmp_path / "reglas.toml"))


def _aviso(raiz, clave="gmail:a", origen="correo-importante", grupo="correo", titulo="Responde a Ana"):
    fila, _ = eventos.Libro(raiz).registrar(eventos.Evento(
        clave=clave, origen=origen, grupo=grupo, titulo=titulo, contexto=GMAIL),
        datetime.now(timezone.utc))
    return fila


RUTAS = [("GET", "/api/bandeja/filtros", None), ("PUT", "/api/bandeja/filtros", {}),
         ("POST", "/api/plazos", {}), ("PATCH", "/api/plazos/manual:m_00000000", {}),
         ("DELETE", "/api/plazos/manual:m_00000000", None),
         ("POST", "/api/plazos/raco:x/ocultar", None),
         ("POST", "/api/avisos/abcdefgh/accion", {"accion": "hecho"})]


@pytest.mark.parametrize("metodo, ruta, cuerpo", RUTAS)
@pytest.mark.parametrize("cabeceras", SIN_AUTH)
def test_la_gestion_pide_las_dos_llaves(caja, metodo, ruta, cuerpo, cabeceras):
    assert pedir(caja, metodo, ruta, cuerpo, cabeceras)[0] == 403


def test_actuar_desde_la_app_y_deshacer(caja, monkeypatch):
    fila = _aviso(caja.raiz)
    codigo, datos, _ = pedir(caja, "POST", f"/api/avisos/{fila.short_id}/accion", {"accion": "hecho"})
    assert codigo == 200 and datos["estado"] == "resuelto" and datos["deshacer"] is True
    codigo, datos, _ = pedir(caja, "POST", f"/api/avisos/ev_{fila.short_id}/deshacer", None)
    assert codigo == 200 and datos["estado"] == "abierto"


def test_una_accion_que_no_cabe_es_409_con_lo_que_cabe(caja):
    fila = _aviso(caja.raiz, clave="caja:disco", origen="caja", grupo="caja", titulo="Disco al 91 %")
    codigo, datos, _ = pedir(caja, "POST", f"/api/avisos/{fila.short_id}/accion", {"accion": "hecho"})
    assert codigo == 409 and "archivar" in datos["error"]
    assert pedir(caja, "POST", "/api/avisos/zzzzzzzz/accion", {"accion": "hecho"})[0] == 404


def test_filtros_get_y_put(caja):
    codigo, datos, _ = pedir(caja, "GET", "/api/bandeja/filtros")
    assert codigo == 200 and datos["guardado"] is False
    nuevo = {"orden": ["correo", "para_ti"], "ocultos": [],
             "personalizados": [{"id": "f_0a0b0c", "nombre": "UPC", "remitente": "upc.edu"}]}
    codigo, datos, _ = pedir(caja, "PUT", "/api/bandeja/filtros", nuevo)
    assert codigo == 200 and datos["guardado"] and datos["orden"][:2] == ["correo", "para_ti"]
    assert datos["orden"][-1] == "f_0a0b0c"
    malo = {"personalizados": [{"nombre": "Nada"}]}
    assert pedir(caja, "PUT", "/api/bandeja/filtros", malo)[0] == 400


@pytest.mark.parametrize("cuerpo", [None, {}, [], "x", {"orden": ["correo"]}, {"ocultos": []}])
def test_un_put_de_filtros_vacio_o_a_medias_es_400_y_no_pisa_nada(caja, cuerpo):
    guardado = {"orden": ["correo", "para_ti"], "ocultos": ["agenda"]}
    assert pedir(caja, "PUT", "/api/bandeja/filtros", guardado)[0] == 200
    codigo, datos, _ = pedir(caja, "PUT", "/api/bandeja/filtros", cuerpo)
    assert codigo == 400 and datos["ok"] is False
    leido = pedir(caja, "GET", "/api/bandeja/filtros")[1]
    assert leido["orden"][:2] == ["correo", "para_ti"] and leido["ocultos"] == ["agenda"]


def test_los_ocultos_se_piden_aparte_y_se_vuelven_a_mostrar(caja):
    from datetime import datetime, timedelta, timezone

    from lasecre import plazos_app
    from lasecre_upc import vigilante_raco

    estado = vigilante_raco.leer_estado(caja.raiz)
    vence = (datetime.now(timezone.utc) + timedelta(days=3)).isoformat()
    estado["entregas"]["x"] = {"id": "lab12", "fuente": "raco", "titulo": "Lab 12", "asignatura": "CAP",
                               "plazo_iso": vence, "url": "https://raco.fib.upc.edu/x"}
    vigilante_raco.guardar_estado(caja.raiz, estado)
    id_ = pedir(caja, "GET", "/api/plazos")[1]["plazos"][0]["id"]
    assert pedir(caja, "POST", f"/api/plazos/{id_}/ocultar", {})[0] == 200
    assert pedir(caja, "GET", "/api/plazos")[1]["plazos"] == []
    ocultos = pedir(caja, "GET", "/api/plazos?ocultos=1")[1]["plazos"]
    assert [(p["id"], p["oculto"], p["acciones"][-1]) for p in ocultos] == [(id_, True, "mostrar")]
    assert pedir(caja, "POST", f"/api/plazos/{id_}/mostrar", {})[0] == 200
    assert [p["id"] for p in pedir(caja, "GET", "/api/plazos")[1]["plazos"]] == [id_]
    assert plazos_app.leer_ocultos(caja.raiz) == set()


def test_plazos_manuales_por_http(caja):
    codigo, datos, _ = pedir(caja, "POST", "/api/plazos", {
        "titulo": "Pagar la matrícula", "fecha": "2026-12-20", "fuente": "La persona, desde la app",
        "plazo_confirmado": True})
    assert codigo == 201
    id_ = datos["plazo"]["id"]
    codigo, datos, _ = pedir(caja, "PATCH", f"/api/plazos/{id_}", {"fecha": "2026-12-21"})
    assert codigo == 400 and "fuente" in datos["error"]
    codigo, datos, _ = pedir(caja, "PATCH", f"/api/plazos/{id_}", {"fecha": "2026-12-21", "fuente": "La persona, desde la app",
                                                                  "plazo_confirmado": True})
    assert codigo == 200 and datos["plazo"]["fecha"] == "2026-12-21"
    titulos = [p["titulo"] for p in pedir(caja, "GET", "/api/plazos")[1]["plazos"]]
    assert "Pagar la matrícula" in titulos
    codigo, datos, _ = pedir(caja, "DELETE", f"/api/plazos/{id_}")
    assert codigo == 200 and datos["borrado"]["titulo"] == "Pagar la matrícula"
    assert pedir(caja, "DELETE", f"/api/plazos/{id_}")[0] == 404
    assert pedir(caja, "POST", "/api/plazos", {"titulo": "Sin fuente", "plazo_confirmado": False})[0] == 400
    assert pedir(caja, "DELETE", "/api/plazos/raco:x")[0] == 400


def test_ocultar_un_plazo_de_otra_fuente(caja):
    codigo, datos, _ = pedir(caja, "POST", "/api/plazos/raco%3Alab12/ocultar", None)
    assert codigo == 200 and datos["cambiado"] is True
    assert (caja.raiz / "plazos-ocultos.json").read_text().count("raco:lab12") == 1


def test_lo_que_cambia_la_secre_llega_a_la_app_por_el_evento_bandeja(caja):
    caja.puente.sondeo_s = 0.05
    conexion = http.client.HTTPConnection("127.0.0.1", caja.puerto, timeout=5)
    conexion.request("GET", "/api/chat/eventos?desde=0", headers=caja.auth)
    r = conexion.getresponse()
    assert r.status == 200
    r.fp.readline()  # `: ping`
    time.sleep(0.15)  # que el bucle del SSE haya leído la versión de partida
    bandeja_avisos.avisar_cambio(caja.raiz, "plazos")
    fin, visto = time.monotonic() + 4, []
    while time.monotonic() < fin:
        linea = r.fp.readline().decode().strip()
        visto.append(linea)
        if linea == "event: bandeja":
            datos = json.loads(r.fp.readline().decode().removeprefix("data: "))
            assert datos["que"] == "plazos" and datos["version"] >= 1
            break
    else:
        pytest.fail(f"no llegó el evento bandeja: {visto[-5:]}")
    conexion.close()


# --- herramientas de la secre ----------------------------------------------------------------

@pytest.fixture
def servidor(tmp_path, reloj):
    from ayudas import instalar_stub

    from lasecre.cua import CuaDriver
    from lasecre.mcp_server import Servidor
    from lasecre.rutas import Rutas
    from lasecre.servicio import Servicio

    stub, _registro, entorno = instalar_stub(tmp_path)
    driver = CuaDriver(binario=stub, entorno={**entorno, "PATH": "/usr/bin"})
    rutas = Rutas(raiz_estado=tmp_path / "estado")
    with Servicio(rutas, driver=driver, reloj=reloj.ahora, propietario=7, intervalo_s=0.01) as servicio:
        yield Servidor(servicio, entrada=sys.stdin, salida=sys.stdout)


def _llamar(servidor, _herramienta, **argumentos):
    r = servidor.atender(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                     "params": {"name": _herramienta, "arguments": argumentos}}))
    return r["result"]["structuredContent"]


def test_la_secre_lista_y_actua_en_la_bandeja(servidor, monkeypatch):
    raiz = servidor.servicio.rutas.raiz_estado
    monkeypatch.setattr("lasecre.mcp_server._quitar_de_los_canales", lambda fila, raiz: None)
    fila = _aviso(raiz)
    lista = _llamar(servidor, "bandeja_listar", categoria="correo")
    assert lista["total"] == 1 and lista["avisos"][0]["acciones"] == ["hecho", "silenciar"]
    no = _llamar(servidor, "bandeja_actuar", id=f"ev_{fila.short_id}", accion="archivar")
    assert no["ok"] is False and "hecho" in no["error"]
    si = _llamar(servidor, "bandeja_actuar", id=f"ev_{fila.short_id}", accion="hecho")
    assert si["estado"] == "resuelto"
    assert eventos.Libro(raiz).respuestas(fila.short_id)[0].origen == "secre"
    assert _llamar(servidor, "bandeja_actuar", id=fila.short_id, accion="deshacer")["estado"] == "abierto"
    assert _llamar(servidor, "bandeja_actuar", id="zzzzzzzz", accion="hecho")["ok"] is False


def test_la_secre_gestiona_los_filtros(servidor):
    creado = _llamar(servidor, "bandeja_filtros", accion="crear", nombre="UPC", remitente="upc.edu")
    id_ = creado["personalizados"][0]["id"]
    assert _llamar(servidor, "bandeja_filtros", accion="ocultar", id=id_)["ocultos"][-1] == id_
    assert _llamar(servidor, "bandeja_filtros", accion="borrar", id=id_)["personalizados"] == []
    assert _llamar(servidor, "bandeja_filtros", accion="crear", nombre="X")["ok"] is False


def test_la_secre_apunta_edita_oculta_y_borra_plazos(servidor, monkeypatch):
    from lasecre.peticiones import Peticiones

    servicio = servidor.servicio
    sin = _llamar(servidor, "plazos_guardar", titulo="Pagar", fecha="2026-12-20", plazo_confirmado=True)
    assert sin["ok"] is False and "fuente" in sin["error"]
    p = _llamar(servidor, "plazos_guardar", titulo="Pagar la matrícula", fecha="2026-12-20",
                plazo_confirmado=True, fuente="el correo de Secretaría del 10 de diciembre")["plazo"]
    assert p["fuente"] == "la secre, según el correo de Secretaría del 10 de diciembre"
    assert p["fuente_nombre"] == "La secre"
    lista = _llamar(servidor, "plazos_listar", texto="matrícula", vencidos=True)
    assert [x["id"] for x in lista["plazos"]] == [p["id"]]
    # mover la fecha pide, en la misma llamada, de dónde sale la nueva y si es exacta
    solo = _llamar(servidor, "plazos_guardar", id=p["id"], fecha="2026-12-22")
    assert solo["ok"] is False and "fuente" in solo["error"]
    e = _llamar(servidor, "plazos_guardar", id=p["id"], fecha="2026-12-22", plazo_confirmado=True,
                fuente="el Racó")["plazo"]
    assert e["fecha"] == "2026-12-22" and e["fuente"] == "la secre, según el Racó"
    assert _llamar(servidor, "plazos_guardar", id=p["id"], titulo="Pagar ya")["ok"] is True
    assert _llamar(servidor, "plazos_borrar", id="raco:lab12")["ok"] is False
    assert _llamar(servidor, "plazos_borrar", id="raco:lab12", ocultar=True)["cambiado"] is True
    # borrar es irreversible: sin petición de la persona, su sí; con ella, se borra y vuelve la fila
    pedidas = []
    monkeypatch.setattr(servicio, "_aprobar",
                        lambda accion, detalle: pedidas.append((accion, detalle)) or {"aprobado": False,
                                                                                      "estado": "rechazada"})
    no = _llamar(servidor, "plazos_borrar", id=p["id"])
    assert no["ok"] is False and pedidas and pedidas[0][0] == "borrar" and "Pagar ya" in pedidas[0][1]
    Peticiones(servicio.rutas.raiz_estado).anotar("borra el plazo de pagar la matrícula", servicio.reloj())
    si = _llamar(servidor, "plazos_borrar", id=p["id"], peticion_explicita="borra el plazo de pagar")
    assert si["ok"] is True and si["borrado"]["titulo"] == "Pagar ya" and si["borrado"]["fecha"] == "2026-12-22"
    assert len(pedidas) == 1
    assert _llamar(servidor, "plazos_borrar", id=p["id"],
                   peticion_explicita="borra el plazo de pagar")["ok"] is False