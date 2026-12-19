"""El registro de módulos (`lasecre/modulo.py`, contrato v1 §2).

Sin `instancia.toml` todo sigue como hoy (None = legado = todo); con él, el MCP
publica el núcleo y los módulos activos.
"""

from __future__ import annotations

import pytest
from tests import privado

from lasecre import instancia, modulo
from lasecre.mcp_server import TOOLS, TOOLS_GLOBALES
from lasecre.modulo import MODULOS, NUCLEO

NOMBRES = {t["name"] for t in TOOLS}


# --- el reparto -------------------------------------------------------------


def test_cada_herramienta_del_mcp_tiene_un_solo_dueno():
    """Una herramienta nueva sin dueño, o con dos, rompe aquí: hay que decidir
    si es del núcleo o de qué módulo antes de publicarla."""
    duenos: dict[str, list[str]] = {n: [] for n in NOMBRES}
    for nombre in NUCLEO:
        duenos.setdefault(nombre, []).append("núcleo")
    for m in MODULOS.values():
        for nombre in m.herramientas:
            duenos.setdefault(nombre, []).append(m.nombre)
    sin_dueno = sorted(n for n, d in duenos.items() if not d)
    repetidas = {n: d for n, d in duenos.items() if len(d) > 1}
    fantasma = sorted(set(duenos) - NOMBRES)
    assert sin_dueno == [], f"herramientas sin núcleo ni módulo: {sin_dueno}"
    assert repetidas == {}, f"herramientas con más de un dueño: {repetidas}"
    assert fantasma == [], f"el registro nombra herramientas que el MCP no tiene: {fantasma}"


@privado.modulo("lasecre_t3")
def test_los_modulos_del_contrato_existen_y_se_llaman_como_su_clave():
    contrato = {"upc", "t3", "escritorio", "navegador", "cuotas", "caja",
                "tareas", "whatsapp", "voz"}
    assert contrato <= set(MODULOS)
    for clave, m in MODULOS.items():
        assert m.nombre == clave
        assert m.descripcion
        assert set(m.requiere) <= set(MODULOS) - {clave}, clave


def test_el_nucleo_lleva_lo_basico_del_contrato():
    assert {"correo_buscar", "correo_leer", "memoria_buscar", "memoria_leer",
            "memoria_guardar", "memoria_olvidar", "solicitar_aprobacion", "pedir_dato",
            "pedir_secreto", "secreto_estado", "eventos_recientes",
            "calendario_buscar"} <= NUCLEO
    for nombre in ("raco_api", "lanzar_hilo", "todoist_crear", "web_abrir",
                   "escritorio_tomar", "revisar_box"):
        assert nombre not in NUCLEO


@privado.modulo("lasecre_t3")
def test_modulo_de_dice_el_dueno_de_cada_herramienta():
    assert modulo.modulo_de("raco_api") == "upc"
    assert modulo.modulo_de("lanzar_hilo") == "t3"
    assert modulo.modulo_de("todoist_borrar") == "tareas"
    assert modulo.modulo_de("web_pulsar") == "navegador"
    assert modulo.modulo_de("correo_leer") is None
    assert modulo.modulo_de("no_existe") is None


# --- qué está activo ----------------------------------------------------------


def test_sin_instancia_es_legado_y_se_publica_todo(tmp_path):
    assert modulo.activos(tmp_path) is None
    assert modulo.herramientas_publicadas(tmp_path) is None


def test_con_instancia_sin_modulos_solo_el_nucleo(tmp_path):
    instancia.guardar(tmp_path, instancia.Instancia())
    assert modulo.activos(tmp_path) == frozenset()
    assert modulo.herramientas_publicadas(tmp_path) == NUCLEO


def test_un_modulo_activo_suma_sus_herramientas(tmp_path):
    instancia.cambiar(tmp_path, modulos=["tareas"])
    publicadas = modulo.herramientas_publicadas(tmp_path)
    assert publicadas == NUCLEO | MODULOS["tareas"].herramientas
    assert "todoist_crear" in publicadas and "raco_api" not in publicadas


def test_un_modulo_activo_trae_lo_que_requiere(tmp_path, monkeypatch):
    monkeypatch.setitem(MODULOS, "a", modulo.Modulo("a", "A", frozenset({"x"}), ("b",)))
    monkeypatch.setitem(MODULOS, "b", modulo.Modulo("b", "B", frozenset({"y"}), ("c",)))
    monkeypatch.setitem(MODULOS, "c", modulo.Modulo("c", "C", frozenset({"z"})))
    instancia.cambiar(tmp_path, modulos=["a"])
    assert modulo.activos(tmp_path) == {"a"}
    assert modulo.herramientas_publicadas(tmp_path) == NUCLEO | {"x", "y", "z"}


def test_un_pack_se_activa_por_slug_y_no_trae_herramientas(tmp_path):
    instancia.cambiar(tmp_path, modulos=["upc-raco-atenea"])
    assert modulo.activos(tmp_path) == {"upc-raco-atenea"}
    assert modulo.herramientas_publicadas(tmp_path) == NUCLEO
    assert modulo.chequeos(tmp_path) == []


def test_las_globales_de_los_agentes_tienen_dueno():
    assert TOOLS_GLOBALES <= NOMBRES


# --- chequeos para `secre doctor` --------------------------------------------


def _chequeo(id_: str, ok: bool = True) -> dict:
    return {"id": id_, "ok": ok, "nivel": "error", "detalle": "", "arreglo": ""}


def test_chequeos_solo_de_los_modulos_activos(tmp_path, monkeypatch):
    vistos = []

    def de(nombre):
        def chequear(raiz):
            vistos.append(raiz)
            return [_chequeo(nombre)]
        return chequear

    monkeypatch.setitem(MODULOS, "a", modulo.Modulo("a", "A", frozenset(), chequeos=de("a")))
    monkeypatch.setitem(MODULOS, "b", modulo.Modulo("b", "B", frozenset(), chequeos=de("b")))
    instancia.cambiar(tmp_path, modulos=["a"])
    assert [c["id"] for c in modulo.chequeos(tmp_path)] == ["a"]
    assert vistos == [tmp_path]


def test_sin_instancia_corren_los_chequeos_de_todos(tmp_path, monkeypatch):
    monkeypatch.setitem(MODULOS, "a", modulo.Modulo(
        "a", "A", frozenset(), chequeos=lambda raiz: [_chequeo("a")]))
    assert "a" in [c["id"] for c in modulo.chequeos(tmp_path)]


def test_un_chequeo_que_revienta_es_un_error_y_no_tumba_el_doctor(tmp_path, monkeypatch):
    def roto(raiz):
        raise RuntimeError("se rompió")

    monkeypatch.setitem(MODULOS, "a", modulo.Modulo("a", "A", frozenset(), chequeos=roto))
    instancia.cambiar(tmp_path, modulos=["a"])
    [c] = modulo.chequeos(tmp_path)
    assert c["id"] == "modulo.a" and c["ok"] is False and c["nivel"] == "error"
    assert "RuntimeError" in c["detalle"]


def test_un_nombre_activo_que_no_es_modulo_ni_pack_es_un_aviso(tmp_path):
    instancia.cambiar(tmp_path, modulos=["no-existe"])
    [c] = modulo.chequeos(tmp_path)
    assert c["id"] == "modulo.no-existe" and c["ok"] is False and c["nivel"] == "aviso"
    assert "secre setup modulos --desactivar no-existe" in c["arreglo"]
    assert modulo.herramientas_publicadas(tmp_path) == NUCLEO


def test_instancia_rota_es_un_error_de_doctor(tmp_path):
    (tmp_path / instancia.FICHERO).write_text("[modulos\n")
    [c] = modulo.chequeos(tmp_path)
    assert c["id"] == "instancia" and c["ok"] is False and c["nivel"] == "error"
    with pytest.raises(instancia.InstanciaRota):
        modulo.herramientas_publicadas(tmp_path)


def test_cada_chequeo_tiene_la_forma_del_contrato(tmp_path):
    instancia.cambiar(tmp_path, modulos=["no-existe"])
    for c in modulo.chequeos(tmp_path):
        assert set(c) == {"id", "ok", "nivel", "detalle", "arreglo"}
        assert c["nivel"] in ("error", "aviso")
