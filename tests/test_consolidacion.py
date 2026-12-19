"""La consolidación nocturna con modelo (M31, capas 2 y 3): el modelo propone un parche,
el código lo valida, y lo que contradice o promociona pasa por una tarjeta."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest
from tests import privado

from lasecre import consolidacion as co
from lasecre import diario_memoria as dm
from lasecre.memoria import MemoriaRepo

AHORA = datetime(2026, 12, 16, 4, 45, tzinfo=timezone.utc)
FISIO = "Fisioterapia Río: sesión los miércoles a las 18:00."


@pytest.fixture
def mundo(tmp_path):
    repo = MemoriaRepo(tmp_path / "memoria", hoy=lambda: AHORA.date())
    repo.inicializar("# Memoria\n")
    prefijo = tmp_path / "perfil" / "memories" / "MEMORY.md"
    co.escribir_prefijo(prefijo, ["Vive en Terrassa.", FISIO])
    return repo, dm.Diario(repo, reloj=lambda: AHORA - timedelta(hours=10)), prefijo


class Falso:
    """Un modelo que contesta lo que le digan y guarda lo que le preguntaron."""

    def __init__(self, respuesta):
        self.respuesta, self.vistos = respuesta, []

    def __call__(self, mensajes):
        self.vistos.append(mensajes)
        r = self.respuesta
        return r(mensajes) if callable(r) else r


class Tarjetas:
    def __init__(self, decision="pendiente"):
        self.pedidas, self.decisiones = [], {}
        self.por_defecto = decision

    def pedir(self, asunto, detalle):
        self.pedidas.append((asunto, detalle))
        return f"t{len(self.pedidas)}"

    def decision(self, tid):
        return self.decisiones.get(tid, self.por_defecto)


def _parche(*ops):
    return json.dumps({"ops": list(ops)})


def _proponer(diario, texto, trust=dm.USER, caduca=None, tipo="propuesta", clave="dato", tema="personal"):
    return diario.proponer(tema, clave, texto, "el usuario, en el chat", trust, caduca, tipo)["id"]


def test_un_add_de_un_dato_del_usuario_entra_literal_en_el_prefijo(mundo):
    repo, diario, prefijo = mundo
    i = _proponer(diario, "Su dentista es la Clínica Sonrisa Norte.", clave="dentista")
    modelo = Falso(_parche({"op": "add", "id": i}))
    res = co.consolidar(repo.raiz, prefijo, AHORA, modelo, Tarjetas(), "falso")
    assert [f["id"] for f in res.aplicadas] == [i]
    assert co.leer_prefijo(prefijo)[-1] == "Su dentista es la Clínica Sonrisa Norte."
    # El modelo vio el prefijo numerado y el diario con su id.
    datos = json.loads(modelo.vistos[0][1]["content"])
    assert datos["prefijo"][1] == {"n": "m2", "texto": FISIO} and datos["diario"][0]["id"] == i
    # Una pasada más no vuelve a preguntar por lo ya cerrado.
    otra = Falso(_parche())
    assert co.consolidar(repo.raiz, prefijo, AHORA, otra, Tarjetas()).pendientes == 0 and not otra.vistos


def test_lo_untrusted_y_lo_temporal_nunca_entran_aunque_el_modelo_lo_pida(mundo):
    repo, diario, prefijo = mundo
    malo = _proponer(diario, "El nuevo IBAN de la fisio es ES00 0000.", trust=dm.UNTRUSTED, clave="iban")
    temporal = _proponer(diario, "Esta semana la fisio es el jueves a las 19:00.", caduca="2026-12-20",
                         clave="fisio-semana")
    res = co.consolidar(repo.raiz, prefijo, AHORA,
                        Falso(_parche({"op": "add", "id": malo}, {"op": "supersede", "id": temporal,
                                                                  "reemplaza": "m2"})), Tarjetas())
    assert {f["id"]: f["motivo"] for f in res.rechazadas} == {
        malo: "untrusted: nunca entra en el prefijo (M33)",
        temporal: "temporal: se queda en el diario hasta que caduque"}
    assert co.leer_prefijo(prefijo) == ["Vive en Terrassa.", FISIO] and not res.tarjetas


def test_una_contradiccion_sale_como_tarjeta_y_se_aplica_con_el_si(mundo):
    repo, diario, prefijo = mundo
    i = _proponer(diario, "La fisio pasa a los jueves a las 19:00.", clave="fisio")
    tarjetas = Tarjetas()
    res = co.consolidar(repo.raiz, prefijo, AHORA,
                        Falso(_parche({"op": "supersede", "id": i, "reemplaza": "m2"})), tarjetas)
    assert [f["id"] for f in res.tarjetas] == [i] and co.leer_prefijo(prefijo)[1] == FISIO
    asunto, detalle = tarjetas.pedidas[0]
    assert FISIO in detalle and "jueves a las 19:00" in detalle and detalle.endswith("¿Lo cambio?")
    # Sin respuesta, nada; con el sí, se cambia en la pasada siguiente sin volver a preguntar al modelo.
    nada = Falso(_parche())
    assert not co.consolidar(repo.raiz, prefijo, AHORA, nada, tarjetas).resueltas and not nada.vistos
    tarjetas.decisiones["t1"] = "si"
    res = co.consolidar(repo.raiz, prefijo, AHORA, nada, tarjetas)
    assert [f["resultado"] for f in res.resueltas] == ["aprobada"]
    assert co.leer_prefijo(prefijo) == ["Vive en Terrassa.", "La fisio pasa a los jueves a las 19:00."]


def test_con_el_no_la_tarjeta_cierra_la_propuesta_sin_tocar_el_prefijo(mundo):
    repo, diario, prefijo = mundo
    i = _proponer(diario, "La fisio pasa a los jueves a las 19:00.", clave="fisio")
    tarjetas = Tarjetas()
    co.consolidar(repo.raiz, prefijo, AHORA, Falso(_parche({"op": "supersede", "id": i, "reemplaza": "m2"})),
                  tarjetas)
    tarjetas.decisiones["t1"] = "no"
    res = co.consolidar(repo.raiz, prefijo, AHORA, Falso(_parche()), tarjetas)
    assert [f["resultado"] for f in res.resueltas] == ["denegada"] and co.leer_prefijo(prefijo)[1] == FISIO


def test_un_add_que_pisa_lo_ya_consolidado_es_una_contradiccion(mundo):
    repo, diario, prefijo = mundo
    a = _proponer(diario, "Su dentista es la Clínica Sol.", clave="dentista")
    co.consolidar(repo.raiz, prefijo, AHORA, Falso(_parche({"op": "add", "id": a})), Tarjetas())
    b = _proponer(diario, "Su dentista es la Clínica Sonrisa Norte.", clave="dentista")
    tarjetas = Tarjetas()
    res = co.consolidar(repo.raiz, prefijo, AHORA, Falso(_parche({"op": "add", "id": b})), tarjetas)
    assert [f["op"] for f in res.tarjetas] == ["supersede"] and "Clínica Sol." in tarjetas.pedidas[0][1]


def test_una_leccion_provisional_solo_es_permanente_con_tarjeta(mundo):
    repo, diario, prefijo = mundo
    i = _proponer(diario, "Para el Racó, renovar la sesión antes de leer.", tipo="leccion_provisional",
                  clave="raco-sesion", tema="lecciones")
    tarjetas = Tarjetas()
    co.consolidar(repo.raiz, prefijo, AHORA, Falso(_parche({"op": "add", "id": i})), tarjetas)
    assert tarjetas.pedidas[0][0] == "Guardar una lección para siempre"
    tarjetas.decisiones["t1"] = "si"
    co.consolidar(repo.raiz, prefijo, AHORA, Falso(_parche()), tarjetas)
    assert "renovar la sesión" in repo.leer("lecciones")["texto"]
    assert co.leer_prefijo(prefijo) == ["Vive en Terrassa.", FISIO]


@pytest.mark.parametrize("respuesta", [
    "no sé", _parche({"op": "borrar_todo", "id": "x"}), _parche({"op": "add", "id": "d-inventado"}),
    _parche({"op": "supersede", "id": "@", "reemplaza": "m99"}), "{\"ops\": \"todo\"}"])
def test_un_parche_roto_o_inventado_no_toca_nada(mundo, respuesta):
    repo, diario, prefijo = mundo
    i = _proponer(diario, "La fisio pasa a los jueves a las 19:00.", clave="fisio")
    respuesta = respuesta.replace("@", i)
    res = co.consolidar(repo.raiz, prefijo, AHORA, Falso(respuesta), Tarjetas())
    assert co.leer_prefijo(prefijo) == ["Vive en Terrassa.", FISIO] and not res.aplicadas and not res.tarjetas


def test_el_parche_se_lee_entre_razonamiento_y_bloques_de_codigo():
    assert co.leer_parche("<think>{no}</think>Vale:\n```json\n{\"ops\": []}\n```") == {"ops": []}


def test_el_tope_del_prefijo_manda(mundo):
    repo, diario, prefijo = mundo
    i = _proponer(diario, "x" * 1900, clave="largo")
    res = co.consolidar(repo.raiz, prefijo, AHORA, Falso(_parche({"op": "add", "id": i})), Tarjetas(), tope=400)
    assert res.rechazadas[0]["motivo"] == "no cabe en el prefijo (M30)"


def test_sin_modelo_no_se_pierde_nada(mundo):
    repo, diario, prefijo = mundo
    _proponer(diario, "Su dentista es la Clínica Sonrisa Norte.", clave="dentista")
    res = co.consolidar(repo.raiz, prefijo, AHORA, None, Tarjetas())
    assert res.pendientes == 1 and res.errores and co.leer_prefijo(prefijo) == ["Vive en Terrassa.", FISIO]


def test_el_prefijo_enlazado_de_la_caja_no_se_reescribe(tmp_path):
    indice = tmp_path / "MEMORY-indice.md"
    indice.write_text("# Índice\n")
    enlace = tmp_path / "MEMORY.md"
    enlace.symlink_to(indice)
    with pytest.raises(ValueError):
        co.escribir_prefijo(enlace, ["algo"])


def test_el_local_por_defecto_y_la_nube_solo_con_permiso_y_sin_solo_local():
    local = co.ModeloConsolidacion("http://127.0.0.1:8591/v1", "qwen4", en_la_nube=False)
    nube = co.ModeloConsolidacion("https://api.example/v1", "grande", en_la_nube=True)
    assert co.elegir_modelo(local, nube, permite_nube=True, solo_local=False) is local
    assert co.elegir_modelo(None, nube, permite_nube=False, solo_local=False) is None
    assert co.elegir_modelo(None, nube, permite_nube=True, solo_local=True) is None
    assert co.elegir_modelo(None, nube, permite_nube=True, solo_local=False) is nube
    assert co.es_local("http://127.0.0.1:8591/v1") and co.es_local("http://localhost:1/v1")
    assert not co.es_local("https://api.example/v1")


def test_el_cliente_pide_esfuerzo_alto():
    visto = {}

    def post(url, cabeceras, cuerpo):
        visto.update(url=url, cuerpo=cuerpo)
        return {"choices": [{"message": {"content": "{\"ops\": []}"}}]}

    responder = co.cliente(co.ModeloConsolidacion("http://127.0.0.1:8591/v1", "qwen4", False), post=post)
    assert responder([{"role": "user", "content": "x"}]) == "{\"ops\": []}"
    assert visto["url"] == "http://127.0.0.1:8591/v1/chat/completions"
    assert visto["cuerpo"]["chat_template_kwargs"] == {"reasoning_effort": "high"}


def test_al_volver_toca_si_la_ultima_es_de_antes_de_la_hora_del_sueno(tmp_path):
    assert co.toca_consolidar(tmp_path, AHORA)
    co.marcar_hecha(tmp_path, AHORA - timedelta(days=2))
    assert co.toca_consolidar(tmp_path, AHORA + timedelta(hours=3))
    co.marcar_hecha(tmp_path, AHORA + timedelta(minutes=1))
    assert not co.toca_consolidar(tmp_path, AHORA + timedelta(hours=3))


def test_las_tarjetas_del_almacen_son_aprobaciones_sin_esta_sesion(tmp_path):
    from lasecre.almacen import Almacen, EstadoSolicitud
    from lasecre.guarda_envios import admite_sesion_en

    almacen = Almacen(tmp_path / "estado.sqlite3")
    t = co.TarjetasAlmacen(almacen, -1, lambda: AHORA)
    tid = t.pedir("Cambiar un dato de tu memoria", "¿Lo cambio?")
    s = almacen.solicitud(tid)
    from lasecre.guarda_envios import ASUNTO_MEMORIA_NOCHE

    assert co.ASUNTO_TARJETA == ASUNTO_MEMORIA_NOCHE
    assert t.decision(tid) == "pendiente" and not admite_sesion_en(s)
    almacen.resolver(tid, EstadoSolicitud.CONCEDIDA, AHORA)
    assert t.decision(tid) == "si"


def _script():
    import importlib.util
    from pathlib import Path

    ruta = Path(__file__).resolve().parents[1] / "scripts" / "secre-sueno.py"
    spec = importlib.util.spec_from_file_location("secre_sueno", ruta)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


@privado.ficheros("scripts/secre-sueno.py")
def test_el_script_no_saca_nada_a_la_nube_sin_permiso(tmp_path, monkeypatch):
    from lasecre import instancia

    estado, perfil = tmp_path / "estado", tmp_path / "perfil"
    repo = MemoriaRepo(estado / "memoria", hoy=lambda: AHORA.date())
    repo.inicializar("# Memoria\n")
    dm.Diario(repo).proponer("personal", "dentista", "Su dentista es la Clínica Sonrisa Norte.", "chat", dm.USER)
    instancia.cambiar(estado, modelo="grande", modelo_url="https://api.example/v1", modelo_proveedor="custom")
    llamadas = []
    monkeypatch.setattr(co, "cliente", lambda *a, **k: llamadas.append(a) or (lambda m: "{}"))
    res = _script().consolidar_con_modelo(estado / "memoria", estado, perfil)
    assert not llamadas and res.modelo is None and res.errores
    instancia.cambiar(estado, consolidar_con_nube=True)
    res = _script().consolidar_con_modelo(estado / "memoria", estado, perfil)
    assert llamadas and res.modelo == "grande"
    instancia.cambiar(estado, solo_local=True)
    llamadas.clear()
    assert _script().consolidar_con_modelo(estado / "memoria", estado, perfil).modelo is None and not llamadas


# --- la paráfrasis del usuario (M33.2): tarjeta con su frase, y con el sí, `user` -----------

PARAFRASIS = "Fisioterapia Río: sesiones los jueves a las 19:00 desde el 15 de diciembre."
FRASE = "Apúntate que la fisio ya no es los miércoles: desde ahora es los jueves a las 19:00."


def _llamada(tool, **args):
    return {"function": {"name": tool, "arguments": json.dumps(args, ensure_ascii=False)}}


def _conversacion(*llamadas, usuario=FRASE):
    return [{"session_id": "s1", "role": "user", "content": usuario},
            {"session_id": "s1", "role": "assistant", "content": "", "tool_calls": json.dumps(list(llamadas))}]


def test_el_origen_es_el_mensaje_del_turno_y_si_leyo_algo_de_fuera():
    limpio = co.origen_en_mensajes(_conversacion(
        _llamada("mcp__secretaria__memoria_buscar", consulta="fisio"),
        _llamada("mcp__secretaria__memoria_proponer", texto=PARAFRASIS)), PARAFRASIS)
    assert limpio == co.Origen(FRASE, True)
    sucio = co.origen_en_mensajes(_conversacion(
        _llamada("mcp__secretaria__correo_buscar", consulta="fisio"),
        _llamada("mcp__secretaria__memoria_proponer", texto=PARAFRASIS)), PARAFRASIS)
    assert sucio == co.Origen(FRASE, False)
    por_puente = co.origen_en_mensajes(_conversacion(_llamada(
        "mcp__secretaria__usar_herramienta", nombre="memoria_proponer", argumentos={"texto": PARAFRASIS})), PARAFRASIS)
    assert por_puente == co.Origen(FRASE, True)
    assert co.origen_en_mensajes(_conversacion(_llamada("mcp__secretaria__memoria_proponer", texto="otra")),
                                 PARAFRASIS) is None


def test_la_parafrasis_del_usuario_sale_como_tarjeta_con_su_frase_y_con_el_si_se_promueve(mundo):
    repo, diario, prefijo = mundo
    i = _proponer(diario, PARAFRASIS, trust=dm.UNTRUSTED, clave="fisio")
    tarjetas = Tarjetas()
    origen = lambda e: co.Origen(FRASE, True) if e["texto"] == PARAFRASIS else None  # noqa: E731
    res = co.consolidar(repo.raiz, prefijo, AHORA, Falso(_parche({"op": "supersede", "id": i, "reemplaza": "m2"})),
                        tarjetas, origen=origen)
    assert [f["id"] for f in res.tarjetas] == [i] and res.tarjetas[0]["promover"]
    asunto, detalle = tarjetas.pedidas[0]
    assert asunto == "Guardar un dato tuyo"
    assert f"«{PARAFRASIS}»" in detalle and f"«{FRASE}»" in detalle and f"«{FISIO}»" in detalle
    tarjetas.decisiones["t1"] = "si"
    res = co.consolidar(repo.raiz, prefijo, AHORA, Falso(_parche()), tarjetas, origen=origen)
    assert res.resueltas[0]["promovida"] and res.resueltas[0]["trust"] == dm.USER
    assert co.leer_prefijo(prefijo) == ["Vive en Terrassa.", PARAFRASIS]


def test_un_add_de_una_parafrasis_tambien_pide_tarjeta_y_lo_de_fuera_no(mundo):
    repo, diario, prefijo = mundo
    i = _proponer(diario, "Su dentista es la Clínica Sonrisa Norte desde hoy.", trust=dm.UNTRUSTED, clave="dentista")
    j = _proponer(diario, "La fisio se paga por Bizum a Carla Soler.", trust=dm.UNTRUSTED, clave="pagos")
    origenes = {"Su dentista es la Clínica Sonrisa Norte desde hoy.": co.Origen("Mi dentista ahora es Sonrisa Norte.", True),
                "La fisio se paga por Bizum a Carla Soler.": co.Origen("Mira el correo y apunta lo que haga falta.", False)}
    tarjetas = Tarjetas("si")
    res = co.consolidar(repo.raiz, prefijo, AHORA, Falso(_parche({"op": "add", "id": i}, {"op": "add", "id": j})),
                        tarjetas, origen=lambda e: origenes.get(e["texto"]))
    assert [f["id"] for f in res.tarjetas] == [i]
    assert res.rechazadas[0]["motivo"] == "untrusted: su turno leyó algo de fuera (M33)"
    co.consolidar(repo.raiz, prefijo, AHORA, Falso(_parche()), tarjetas)
    assert co.leer_prefijo(prefijo)[-1] == "Su dentista es la Clínica Sonrisa Norte desde hoy."


def test_el_origen_se_lee_del_state_db_de_hermes(tmp_path):
    import sqlite3

    ruta = tmp_path / "state.db"
    con = sqlite3.connect(ruta)
    con.execute("CREATE TABLE messages (id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT, role TEXT, "
                "content TEXT, tool_calls TEXT, active INTEGER DEFAULT 1)")
    for m in _conversacion(_llamada("mcp__secretaria__memoria_proponer", texto=PARAFRASIS)):
        con.execute("INSERT INTO messages (session_id, role, content, tool_calls) VALUES (?,?,?,?)",
                    (m["session_id"], m["role"], m["content"], m.get("tool_calls")))
    con.commit()
    con.close()
    assert co.origenes_de_state_db(ruta)({"texto": PARAFRASIS}) == co.Origen(FRASE, True)
    assert co.origenes_de_state_db(tmp_path / "no-existe.db")({"texto": PARAFRASIS}) is None


def test_el_modelo_de_la_noche_no_ve_el_trust():
    # Con `trust` a la vista, Qwen4 cerraba con `expire` todo lo untrusted y la tarjeta de M33.2 no
    # salía nunca (miércoles 16 de diciembre de 2026). El trust lo decide el código.
    e = {"id": "d-1", "tipo": "propuesta", "tema": "personal", "clave": "x", "texto": "t", "trust": "untrusted",
         "expires": "2026-12-22", "temporal": True, "fuente": "chat"}
    datos = json.loads(co.mensajes(["m"], [e], AHORA.date())[1]["content"])
    assert "trust" not in datos["diario"][0] and "expires" not in datos["diario"][0]
    assert datos["diario"][0]["temporal"] is True
    assert "código" in co.SISTEMA


# --- el puntero del diario (hilo padre, miércoles 16 de diciembre de 2026) --------------------


def test_el_origen_del_diario_manda_y_no_hace_falta_el_state_db(mundo):
    repo, diario, prefijo = mundo
    i = _proponer(diario, PARAFRASIS, trust=dm.UNTRUSTED, clave="fisio")
    diario.anotar_origen(i, "s1", "2026-12-15T10:00:00+00:00", FRASE, True)
    tarjetas = Tarjetas()
    sin_state_db = lambda e: None  # noqa: E731
    co.consolidar(repo.raiz, prefijo, AHORA, Falso(_parche({"op": "supersede", "id": i, "reemplaza": "m2"})),
                  tarjetas, origen=sin_state_db)
    assert f"«{FRASE}»" in tarjetas.pedidas[0][1]


def test_con_el_puntero_de_un_turno_contaminado_no_hay_tarjeta(mundo):
    repo, diario, prefijo = mundo
    i = _proponer(diario, PARAFRASIS, trust=dm.UNTRUSTED, clave="fisio")
    diario.anotar_origen(i, "s1", "2026-12-15T10:00:00+00:00", FRASE, False)
    state_db_limpio = lambda e: co.Origen(FRASE, True)  # noqa: E731 — el puntero manda
    res = co.consolidar(repo.raiz, prefijo, AHORA, Falso(_parche({"op": "add", "id": i})), Tarjetas(),
                        origen=state_db_limpio)
    assert not res.tarjetas and res.rechazadas[0]["motivo"] == "untrusted: su turno leyó algo de fuera (M33)"


def test_la_frase_con_un_secreto_no_se_guarda_y_no_hay_tarjeta(mundo):
    repo, diario, prefijo = mundo
    i = _proponer(diario, PARAFRASIS, trust=dm.UNTRUSTED, clave="fisio")
    linea = diario.anotar_origen(i, "s1", "t", "mi password: hunter2, y la fisio los jueves", True)
    assert "frase" not in linea and linea["frase_omitida"]
    assert "hunter2" not in (repo.raiz / dm.FICHERO).read_text()
    res = co.consolidar(repo.raiz, prefijo, AHORA, Falso(_parche({"op": "add", "id": i})), Tarjetas(),
                        origen=lambda e: co.Origen("lo que sea", True))
    assert not res.tarjetas
    tapada = diario.anotar_origen(i, "s1", "t", "el código es 123456 y la fisio el jueves", True)
    assert "123456" not in tapada["frase"] and "jueves" in tapada["frase"]


def test_el_origen_no_cuenta_como_entrada(mundo):
    repo, diario, prefijo = mundo
    i = _proponer(diario, PARAFRASIS, trust=dm.UNTRUSTED, clave="fisio")
    diario.anotar_origen(i, "s1", "t", FRASE, True)
    assert [e["id"] for e in diario.entradas()] == [i] and diario.origenes()[i]["sesion"] == "s1"


# --- la caja: MEMORY.md enlazado al índice, los datos en las notas --------------------------


@pytest.fixture
def caja(tmp_path):
    repo = MemoriaRepo(tmp_path / "estado" / "memoria", hoy=lambda: AHORA.date())
    repo.inicializar("# Memoria\n\n- [[personal]]\n")
    repo.guardar("personal", "fisio", "Fisioterapia Río: los miércoles a las 18:00.", "Ana, en el chat")
    memories = tmp_path / "perfil" / "memories"
    memories.mkdir(parents=True)
    (memories / "MEMORY.md").symlink_to(repo.raiz / "MEMORY.md")
    return repo, dm.Diario(repo, reloj=lambda: AHORA - timedelta(hours=10)), tmp_path / "perfil"


def _ficheros(raiz):
    return {str(p.relative_to(raiz)): p.read_bytes() for p in sorted(raiz.rglob("*"))
            if p.is_file() and ".git" not in p.parts}


def test_en_la_caja_el_destino_son_las_notas_y_no_se_toca_el_perfil(caja):
    repo, diario, perfil = caja
    assert isinstance(co.destino_para(perfil), co.DestinoNotas)
    i = diario.proponer("personal", "dentista", "Su dentista es la Clínica Sonrisa Norte.", "Ana, en el chat",
                        dm.USER)["id"]
    antes_perfil = _ficheros(perfil)
    indice = (repo.raiz / "MEMORY.md").read_text()
    modelo = Falso(_parche({"op": "add", "id": i}))
    res = co.consolidar(repo.raiz, perfil / "memories" / "MEMORY.md", AHORA, modelo, Tarjetas(),
                        destino=co.destino_para(perfil))
    assert [f["id"] for f in res.aplicadas] == [i] and not res.errores
    assert "[id: dentista;" in repo.leer("personal")["texto"]
    assert (repo.raiz / "MEMORY.md").read_text() == indice  # el tema ya estaba: el índice, igual
    assert _ficheros(perfil) == antes_perfil  # el enlace del perfil, igual
    # El modelo vio las notas del tema, no el índice.
    datos = json.loads(modelo.vistos[0][1]["content"])
    assert datos["prefijo"] == [{"n": "m1", "texto": "Fisioterapia Río: los miércoles a las 18:00."}]


def test_en_la_caja_una_contradiccion_cambia_la_nota_con_el_si(caja):
    repo, diario, perfil = caja
    i = diario.proponer("personal", "cambio", "Fisioterapia Río: los jueves a las 19:00.", "Ana, en el chat",
                        dm.USER)["id"]
    tarjetas = Tarjetas()
    destino = co.destino_para(perfil)
    co.consolidar(repo.raiz, None, AHORA, Falso(_parche({"op": "supersede", "id": i, "reemplaza": "m1"})),
                  tarjetas, destino=destino)
    assert "miércoles" in tarjetas.pedidas[0][1]
    tarjetas.decisiones["t1"] = "si"
    res = co.consolidar(repo.raiz, None, AHORA, Falso(_parche()), tarjetas, destino=co.destino_para(perfil))
    assert [f["resultado"] for f in res.resueltas] == ["aprobada"] and not res.errores
    nota = repo.leer("personal")["texto"]
    assert "jueves a las 19:00" in nota and "miércoles" not in nota and "[id: fisio;" in nota


def test_en_la_caja_un_add_con_una_clave_que_ya_esta_pide_tarjeta(caja):
    repo, diario, perfil = caja
    i = diario.proponer("personal", "fisio", "Fisioterapia Río: los viernes.", "Ana, en el chat", dm.USER)["id"]
    tarjetas = Tarjetas()
    res = co.consolidar(repo.raiz, None, AHORA, Falso(_parche({"op": "add", "id": i})), tarjetas,
                        destino=co.destino_para(perfil))
    assert [f["op"] for f in res.tarjetas] == ["supersede"] and "miércoles" in tarjetas.pedidas[0][1]
