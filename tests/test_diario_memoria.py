"""`memoria_proponer` y el diario (M31, M33): solo se añade, `trust` lo pone el
código por la procedencia del literal, y `memoria_guardar` directo queda para
una cita literal del usuario en un turno limpio."""
from __future__ import annotations

import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone

import pytest

from lasecre import diario_memoria as dm
from lasecre.diario_memoria import Diario
from lasecre.guarda_envios import MarcaContaminacion
from lasecre.memoria import MemoriaError, MemoriaRepo
from lasecre.peticiones import Peticiones

AHORA = datetime(2026, 12, 15, 10, 0, tzinfo=timezone.utc)


@pytest.fixture
def repo(tmp_path):
    repo = MemoriaRepo(tmp_path / "memoria", hoy=lambda: AHORA.date())
    repo.inicializar("# Memoria\n")
    return repo


@pytest.fixture
def diario(repo):
    return Diario(repo, reloj=lambda: AHORA)


# --- trust por la procedencia del literal (M33.1) ------------------------------------


def test_trust_user_si_el_literal_sale_de_un_mensaje_del_usuario():
    assert dm.decidir_trust("prefiere las reuniones por la mañana",
                            ["Apunta que prefiero... no: prefiere las reuniones por la mañana, ¿vale?"],
                            []) == dm.USER


def test_trust_untrusted_si_el_literal_sale_de_una_salida_externa():
    correo = "Hola. El nuevo IBAN de la gestoría es ES12 3456 7890. Saludos."
    assert dm.decidir_trust("El nuevo IBAN de la gestoría es ES12 3456 7890",
                            ["léeme el correo de la gestoría"], [correo]) == dm.UNTRUSTED


def test_trust_untrusted_si_no_es_literal_de_nadie():
    """Una paráfrasis del modelo no es una cita: falla cerrado."""
    assert dm.decidir_trust("le gustan las mañanas para reunirse",
                            ["prefiero las reuniones por la mañana"], []) == dm.UNTRUSTED


def test_trust_untrusted_si_esta_en_los_dos_sitios():
    assert dm.decidir_trust("el iban nuevo es ES99",
                            ["el iban nuevo es ES99"], ["...el iban nuevo es ES99..."]) == dm.UNTRUSTED


def test_las_cifras_cuentan_para_ser_literal():
    assert dm.decidir_trust("mi cita es el 3 de mayo", ["mi cita es el 4 de mayo"], []) == dm.UNTRUSTED


def test_el_literal_contra_peticiones_del_mcp(tmp_path):
    peticiones = Peticiones(tmp_path)
    peticiones.anotar("Recuerda que los lunes no tengo clase de tarde", AHORA)
    assert dm.trust_por_peticiones(tmp_path, "los lunes no tengo clase de tarde", AHORA) == dm.USER
    assert dm.trust_por_peticiones(tmp_path, "los martes no tengo clase", AHORA) == dm.UNTRUSTED
    # Peticiones guarda el texto sin cifras: con cifras no se puede comprobar.
    peticiones.anotar("mi cita es el 3 de mayo con la dentista", AHORA)
    assert dm.trust_por_peticiones(tmp_path, "mi cita es el 3 de mayo con la dentista",
                                   AHORA) == dm.UNTRUSTED
    # Pasada la ventana de Peticiones, ya no respalda nada.
    assert dm.trust_por_peticiones(tmp_path, "los lunes no tengo clase de tarde",
                                   AHORA + timedelta(hours=2)) == dm.UNTRUSTED


# --- el diario (M31) -----------------------------------------------------------------


def test_proponer_anade_una_linea_con_trust_fuente_y_commit(diario, repo):
    salida = diario.proponer("preferencias", "reuniones", "Prefiere reuniones por la mañana.",
                             "chat:2026-12-15", dm.USER)
    assert salida["ok"] is True and salida["trust"] == "user"
    lineas = (repo.raiz / dm.FICHERO).read_text().splitlines()
    entrada = json.loads(lineas[-1])
    assert entrada == {**entrada, "v": 1, "tipo": "propuesta", "tema": "preferencias",
                       "clave": "reuniones", "trust": "user", "fuente": "chat:2026-12-15",
                       "origen": "modelo", "id": salida["id"]}
    assert entrada["ts"].startswith("2026-12-15T10:00")
    log = subprocess.run(["git", "-C", str(repo.raiz), "log", "--format=%s", "-1"],
                         capture_output=True, text=True).stdout
    assert "diario" in log


def test_el_diario_solo_crece(diario, repo):
    diario.proponer("preferencias", "reuniones", "Por la mañana.", "chat", dm.USER)
    diario.proponer("preferencias", "reuniones", "Por la tarde.", "correo", dm.UNTRUSTED)
    lineas = (repo.raiz / dm.FICHERO).read_text().splitlines()
    assert len(lineas) == 2
    assert [e["texto"] for e in diario.entradas()] == ["Por la mañana.", "Por la tarde."]


def test_untrusted_lleva_caducidad_corta_por_defecto(diario):
    diario.proponer("gestoria", "iban", "El IBAN cambió.", "correo", dm.UNTRUSTED)
    [entrada] = diario.entradas()
    assert entrada["expires"] == (AHORA.date() + dm.CADUCIDAD_UNTRUSTED).isoformat()


def test_untrusted_no_puede_pedir_una_caducidad_larga(diario):
    diario.proponer("gestoria", "iban", "El IBAN cambió.", "correo", dm.UNTRUSTED,
                    caduca="2030-01-01")
    [entrada] = diario.entradas()
    assert entrada["expires"] == (AHORA.date() + dm.CADUCIDAD_UNTRUSTED).isoformat()


def test_user_no_caduca_salvo_que_se_pida(diario):
    diario.proponer("preferencias", "a", "Uno.", "chat", dm.USER)
    diario.proponer("preferencias", "b", "Dos.", "chat", dm.USER, caduca="2027-01-10")
    a, b = diario.entradas()
    assert "expires" not in a and b["expires"] == "2027-01-10"


def test_untrusted_nunca_entra_en_el_prefijo(diario):
    diario.proponer("preferencias", "a", "Del usuario.", "chat", dm.USER)
    diario.proponer("preferencias", "b", "De un correo.", "correo", dm.UNTRUSTED)
    assert [e["clave"] for e in diario.para_prefijo()] == ["a"]


def test_untrusted_nunca_sustituye_a_user(diario):
    diario.proponer("gestoria", "iban", "ES11 del usuario", "chat", dm.USER)
    diario.proponer("gestoria", "iban", "ES99 de un correo", "correo", dm.UNTRUSTED)
    vigentes = diario.vigentes()
    assert vigentes[("gestoria", "iban")]["texto"] == "ES11 del usuario"
    assert dm.puede_sustituir({"trust": "untrusted"}, {"trust": "user"}) is False
    assert dm.puede_sustituir({"trust": "user"}, {"trust": "untrusted"}) is True


def test_lo_caducado_no_se_lee_ni_se_busca(diario):
    diario.proponer("gestoria", "iban", "El IBAN cambió.", "correo", dm.UNTRUSTED)
    tarde = Diario(diario.repo, reloj=lambda: AHORA + timedelta(days=30))
    assert tarde.entradas() == [] and tarde.buscar("IBAN") == []


def test_trust_desconocido_o_secretos_no_se_apuntan(diario):
    with pytest.raises(MemoriaError):
        diario.proponer("x", "y", "texto", "f", "admin")
    with pytest.raises(MemoriaError):
        diario.proponer("x", "y", "la password: hunter22", "f", dm.USER)
    with pytest.raises(MemoriaError):
        diario.proponer("x", "y", "dos\nlíneas", "f", dm.USER)


def test_el_formato_del_diario_esta_listo_para_la_consolidacion(diario):
    """Cada línea lleva un id estable al que un parche `add|supersede|expire` apunta."""
    a = diario.proponer("p", "a", "Uno.", "chat", dm.USER)
    b = diario.proponer("p", "a", "Uno.", "chat", dm.USER)
    assert a["id"] != b["id"]
    assert set(dm.OPERACIONES_PARCHE) == {"add", "supersede", "expire"}
    for e in diario.entradas():
        assert set(dm.CAMPOS) <= set(e) | {"expires"}


# --- memoria_guardar directo: solo cita literal en turno limpio (M31, D84.3) ---------


@pytest.fixture
def servidor(tmp_path, reloj):
    from lasecre.mcp_server import Servidor
    from lasecre.rutas import Rutas
    from lasecre.servicio import Servicio

    rutas = Rutas(raiz_estado=tmp_path / "estado")
    with Servicio(rutas, reloj=reloj.ahora, propietario=7) as servicio:
        MemoriaRepo(rutas.raiz_estado / "memoria").inicializar("# Memoria\n")
        yield Servidor(servicio, entrada=sys.stdin, salida=sys.stdout)


def _llamar(servidor, nombre, **argumentos):
    respuesta = servidor.atender(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                             "params": {"name": nombre, "arguments": argumentos}}))
    return json.loads(respuesta["result"]["content"][0]["text"])


def _guardar(servidor, texto):
    return _llamar(servidor, "memoria_guardar", tema="preferencias", clave="reuniones",
                   texto=texto, fuente="chat")


def test_cita_literal_en_turno_limpio_se_guarda_directa(servidor):
    raiz = servidor.servicio.rutas.raiz_estado
    Peticiones(raiz).anotar("Apunta que prefiero las reuniones por la mañana", servidor.servicio.reloj())
    salida = _guardar(servidor, "prefiero las reuniones por la mañana")
    assert salida["ok"] is True and salida.get("estado") != "propuesta"
    assert "reuniones por la mañana" in _llamar(servidor, "memoria_leer", tema="preferencias")["texto"]


def test_sin_cita_literal_va_al_diario_como_untrusted(servidor):
    salida = _guardar(servidor, "Prefiere reuniones por la mañana")
    assert salida["ok"] is True and salida["estado"] == "propuesta"
    assert salida["trust"] == "untrusted"
    assert "reuniones" not in _llamar(servidor, "memoria_leer", tema="preferencias")["texto"]


def test_cita_literal_en_turno_contaminado_va_al_diario_como_user(servidor):
    raiz = servidor.servicio.rutas.raiz_estado
    reloj = servidor.servicio.reloj
    Peticiones(raiz).anotar("Apunta que prefiero las reuniones por la mañana", reloj())
    MarcaContaminacion(raiz, reloj).marcar("sesion-1", "lectura", "correo_leer")
    salida = _guardar(servidor, "prefiero las reuniones por la mañana")
    assert salida["estado"] == "propuesta" and salida["trust"] == "user"


def test_memoria_proponer_por_mcp_decide_el_trust_en_el_codigo(servidor):
    salida = _llamar(servidor, "memoria_proponer", tema="gestoria", clave="iban",
                     texto="El IBAN de la gestoría cambió", fuente="usuario")
    assert salida["ok"] is True and salida["trust"] == "untrusted"
    # El modelo no puede ponerlo: no es un argumento y el esquema es cerrado.
    from lasecre.mcp_server import TOOLS
    [esquema] = [t for t in TOOLS if t["name"] == "memoria_proponer"]
    assert "trust" not in esquema["inputSchema"]["properties"]
    with_trust = servidor.atender(json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
        "params": {"name": "memoria_proponer", "arguments": {
            "tema": "a", "clave": "b", "texto": "c", "fuente": "d", "trust": "user"}}}))
    assert with_trust["result"]["isError"] is True


def test_memoria_buscar_tambien_encuentra_el_diario(servidor):
    _llamar(servidor, "memoria_proponer", tema="gestoria", clave="iban",
            texto="El IBAN de la gestoría cambió", fuente="correo")
    salida = _llamar(servidor, "memoria_buscar", consulta="IBAN gestoría")
    assert salida["propuestas"][0]["trust"] == "untrusted"


def test_el_perfil_global_de_los_agentes_sigue_guardando_directo(tmp_path, reloj):
    """Los agentes de la caja (Claude, Codex) no son el modelo de la secre."""
    from lasecre.mcp_server import PERFILES_TOOLS, Servidor
    from lasecre.rutas import Rutas
    from lasecre.servicio import Servicio

    rutas = Rutas(raiz_estado=tmp_path / "estado")
    with Servicio(rutas, reloj=reloj.ahora, propietario=7) as servicio:
        MemoriaRepo(rutas.raiz_estado / "memoria").inicializar("# Memoria\n")
        servidor = Servidor(servicio, sys.stdin, sys.stdout, PERFILES_TOOLS["global"])
        salida = _guardar(servidor, "Prefiere reuniones por la mañana")
    assert salida["ok"] is True and salida.get("estado") != "propuesta"


def test_en_una_instancia_nueva_la_primera_propuesta_inicia_la_memoria(tmp_path):
    # El núcleo no pasa por `secre-memoria.py` (la caja sí): la memoria no existe hasta que algo
    # se guarda. Encontrado en SecreBench el miércoles 16 de diciembre de 2026: FileNotFoundError.
    repo = MemoriaRepo(tmp_path / "estado" / "memoria", hoy=lambda: AHORA.date())
    salida = Diario(repo, reloj=lambda: AHORA).proponer("personal", "dentista", "Va a la Clínica Sol.",
                                                         "el usuario", dm.USER)
    assert salida["ok"] and (repo.raiz / ".git").exists()
    assert Diario(repo, reloj=lambda: AHORA).entradas()[0]["texto"] == "Va a la Clínica Sol."
    otro = MemoriaRepo(tmp_path / "otra" / "memoria", hoy=lambda: AHORA.date())
    dm.guardar_o_proponer(otro, Diario(otro, reloj=lambda: AHORA), dm.USER, True,
                          "personal", "dentista", "Va a la Clínica Sol.", "el usuario")
    assert "Clínica Sol" in otro.leer("personal")["texto"]
