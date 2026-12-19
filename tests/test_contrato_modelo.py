"""El contrato del modelo (F6a del plan de modelos): esquemas, detector de «dos
fallos», descubrimiento bajo demanda y el tope de 8K del prefijo (M7, M24)."""
from __future__ import annotations

import json
import sys

import pytest

from lasecre import contrato_modelo as cm
from lasecre.mcp_server import TOOLS


# --- esquemas ------------------------------------------------------------------------


def test_las_tools_del_contrato_estan_en_el_mcp_con_esquema_cerrado():
    nombres = {t["name"] for t in TOOLS}
    assert {"consultar_experto", "memoria_proponer", "buscar_herramienta", "ver_esquema"} <= nombres
    for tool in cm.TOOLS_CONTRATO:
        assert tool["inputSchema"]["additionalProperties"] is False
        assert len(tool["description"]) <= 300


def test_las_descripciones_de_memoria_no_nombran_a_nadie():
    for tool in TOOLS:
        if tool["name"].startswith("memoria_"):
            assert "memoria de Nico" not in tool["description"], tool["name"]
            assert "memoria del usuario" in tool["description"], tool["name"]


def test_el_contrato_entra_en_el_nucleo():
    from lasecre import modulo
    assert {"consultar_experto", "memoria_proponer", "buscar_herramienta", "ver_esquema"} \
        <= modulo.NUCLEO


# --- detector de dos fallos (M7) ------------------------------------------------------


def test_dos_fallos_de_la_misma_tool_sobre_el_mismo_objetivo_escalan():
    d = cm.DetectorDosFallos()
    assert d.anotar("s", "correo_leer", {"mensaje_id": "m1"}, {"ok": False, "error": "404"}) is None
    motivo = d.anotar("s", "correo_leer", {"mensaje_id": "m1"}, {"ok": False, "error": "404"})
    assert motivo is not None and motivo.herramienta == "correo_leer"
    assert "consultar_experto" in motivo.aviso()


def test_un_exito_en_medio_corta_la_racha():
    d = cm.DetectorDosFallos()
    d.anotar("s", "correo_leer", {"mensaje_id": "m1"}, {"ok": False})
    d.anotar("s", "correo_leer", {"mensaje_id": "m1"}, {"ok": True})
    assert d.anotar("s", "correo_leer", {"mensaje_id": "m1"}, {"ok": False}) is None


def test_otro_objetivo_u_otra_tool_no_suman():
    d = cm.DetectorDosFallos()
    d.anotar("s", "correo_leer", {"mensaje_id": "m1"}, {"ok": False})
    assert d.anotar("s", "correo_leer", {"mensaje_id": "m2"}, {"ok": False}) is None
    assert d.anotar("s", "calendario_buscar", {"mensaje_id": "m1"}, {"ok": False}) is None


def test_una_lectura_en_medio_no_corta_la_racha():
    d = cm.DetectorDosFallos()
    d.anotar("s", "correo_leer", {"mensaje_id": "m1"}, {"ok": False})
    d.anotar("s", "memoria_buscar", {"consulta": "x"}, {"ok": True})
    assert d.anotar("s", "correo_leer", {"mensaje_id": "m1"}, {"ok": False}) is not None


def test_el_objetivo_ignora_lo_que_no_lo_identifica():
    """Reintentar con otro `maximo` sobre el mismo mensaje es el mismo objetivo."""
    d = cm.DetectorDosFallos()
    d.anotar("s", "correo_leer", {"mensaje_id": "m1", "cuenta": "a"}, {"ok": False})
    assert d.anotar("s", "correo_leer", {"mensaje_id": "m1", "cuenta": "b"}, {"ok": False}) \
        is not None


@pytest.mark.parametrize("resultado,status,fallo", [
    ({"ok": False, "error": "x"}, None, True),
    ('{"result": {"ok": false}}', None, True),
    ("Error: no such file", None, True),
    ({"exit_code": 2}, None, True),
    ({"ok": True}, "error", True),
    ({"ok": True}, "ok", False),
    ({"ok": False, "estado": "conflicto"}, None, False),           # flujo previsto
    ({"ok": False, "estado": "esperando_aprobacion"}, None, False),
    ({"aprobado": False, "estado": "rechazada"}, None, False),     # el usuario dijo no
    ({"ok": False, "error": "bloqueado"}, "blocked", False),       # una guarda, no un fallo
])
def test_que_cuenta_como_fallo(resultado, status, fallo):
    assert cm.es_fallo_de_tool(resultado, status) is fallo


def test_dos_fallos_de_verificacion_de_efecto_escalan():
    d = cm.DetectorDosFallos()
    assert d.verificacion("s", ok=False) is None
    assert d.verificacion("s", ok=False) is not None
    d.verificacion("s", ok=True)
    assert d.verificacion("s", ok=False) is None


def test_las_sesiones_no_se_mezclan_y_el_turno_reinicia():
    d = cm.DetectorDosFallos()
    d.anotar("a", "correo_leer", {"mensaje_id": "m1"}, {"ok": False})
    assert d.anotar("b", "correo_leer", {"mensaje_id": "m1"}, {"ok": False}) is None
    d.reiniciar("a")
    assert d.anotar("a", "correo_leer", {"mensaje_id": "m1"}, {"ok": False}) is None


def test_el_detector_no_crece_sin_limite():
    d = cm.DetectorDosFallos()
    for i in range(cm.DetectorDosFallos.MAXIMO + 50):
        d.anotar(f"s{i}", "x", {}, {"ok": False})
    assert len(d._sesiones) <= cm.DetectorDosFallos.MAXIMO


# --- descubrimiento bajo demanda (M24) ------------------------------------------------


def _catalogo():
    return cm.CatalogoDiferido([t for t in TOOLS if t["name"].startswith(("todoist_", "lazos_"))])


def test_buscar_herramienta_da_nombre_y_descripcion_corta():
    encontradas = _catalogo().buscar("crear una tarea en todoist")
    assert encontradas[0]["nombre"] == "todoist_crear"
    assert set(encontradas[0]) == {"nombre", "descripcion"}
    assert len(encontradas[0]["descripcion"]) <= cm.LARGO_DESCRIPCION_CORTA


def test_buscar_herramienta_sin_nada_que_case_da_lista_vacia():
    assert _catalogo().buscar("zzzz qqqq") == []


def test_ver_esquema_da_el_esquema_entero():
    esquema = _catalogo().esquema("todoist_crear")
    assert esquema["name"] == "todoist_crear" and "inputSchema" in esquema
    assert _catalogo().esquema("no_existe") is None


def test_buscar_y_ver_por_mcp(tmp_path, reloj):
    from lasecre.mcp_server import Servidor
    from lasecre.rutas import Rutas
    from lasecre.servicio import Servicio

    rutas = Rutas(raiz_estado=tmp_path / "estado")
    with Servicio(rutas, reloj=reloj.ahora, propietario=7) as servicio:
        servidor = Servidor(servicio, sys.stdin, sys.stdout)

        def llamar(tool, **a):
            r = servidor.atender(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                             "params": {"name": tool, "arguments": a}}))
            return json.loads(r["result"]["content"][0]["text"])

        encontradas = llamar("buscar_herramienta", consulta="lazos abiertos esperas")
        assert encontradas["ok"] and encontradas["herramientas"][0]["nombre"].startswith("lazos_")
        # Lo del núcleo ya está a la vista: no se busca.
        assert all(h["nombre"] not in cm.modulo.NUCLEO
                   for h in llamar("buscar_herramienta", consulta="memoria")["herramientas"])
        esquema = llamar("ver_esquema", nombre="lazos_abrir")
        assert esquema["ok"] and esquema["esquema"]["name"] == "lazos_abrir"
        assert llamar("ver_esquema", nombre="no_existe")["ok"] is False


# --- el tope de 8K del prefijo (M24, M30, M32) -----------------------------------------


def test_el_prefijo_suma_lo_que_dice_m24():
    piezas = dict(cm.piezas_prefijo_nucleo())
    assert set(piezas) == {"SOUL del núcleo", "tools MCP del núcleo", "tools de Hermes del núcleo",
                           "memoria congelada (M30)", "perfil congelado (M30)",
                           "índice de lecciones (M32)"}
    assert piezas["memoria congelada (M30)"] == cm.TOPE_MEMORIA_TOKENS == 800
    assert piezas["perfil congelado (M30)"] == cm.TOPE_PERFIL_TOKENS == 500
    assert all(v >= 0 for v in piezas.values())


def test_el_prefijo_fijo_cabe_en_8k():
    total = sum(t for _, t in cm.piezas_prefijo_nucleo())
    assert total <= cm.TOPE_PREFIJO_TOKENS, cm.informe_prefijo()


def test_el_prefijo_cabe_en_8k_con_el_tokenizador_de_qwen4():
    """M24 tras F2: el tokenizador del modelo elegido, no el estimador (que cuenta un 7 % de
    menos). Medido con llama-server el miércoles 16 de diciembre de 2026: 7 302, con el puente usar_herramienta."""
    assert cm.prefijo_qwen4_estimado() <= cm.TOPE_PREFIJO_TOKENS, cm.informe_prefijo()


def test_quedan_500_tokens_para_el_indice_de_m32():
    assert cm.prefijo_qwen4_estimado() + cm.MARGEN_M32_TOKENS <= cm.TOPE_PREFIJO_TOKENS, cm.informe_prefijo()
