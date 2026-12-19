"""El catálogo de la secre (descripciones y config) se mantiene pequeño."""

from tests import privado


def test_las_descripciones_de_la_secre_no_repiten_la_ficha():
    """2026-11-18: 13,9k caracteres de descripción bajaron a ~8,6k. Cómo usarlas
    va en la ficha de herramientas del SOUL; aquí, qué hacen y los formatos.
    2026-11-21 (fase 7): +75 de cuotas_foto.
    2026-11-21 (fase 10): +300 de casos_buscar, casos_leer y casos_guardar.
    2026-11-21 (fase 11): +100 de casos_resultado; el tope sube lo justo, a 9480.
    2026-11-28 (cierre Bonsai): +175 de calcular (núcleo de secre-core); a 9600.
    2026-12-01 (Ola 2): +200 de lazos_listar/abrir/cerrar, diferidas tras
    tool_search (no entran en el array fijo); a 9800.
    2026-12-05 (web_*): +750 de las ocho web_*; solo web_abrir va fija, las
    demás tras tool_search; a 10550.
    2026-12-07 (cajita segura): +395 de pedir_secreto y secreto_estado,
    diferidas tras tool_search; a 10950.
    2026-12-07 (correo_borrador): +135 diferida tras tool_search; a 11100.
    2026-12-09 (MCP rápido): +120 de thread_id, incluir_cuerpo y completo en
    correo_buscar, que ahorran una ronda del modelo (3-5 s); a 11220.
    2026-12-15 (lasecre, frente 4): +232 de bandeja_marcar, silencio y
    cambios_deshacer (contrato de la app §1.1, §3 y §4), diferidas tras
    tool_search; a 11380.
    2026-12-15 (lasecre, triggers v1): +159 de vigilar, diferida tras
    tool_search; a 11540.
    2026-12-15 (F6a, contrato del modelo): +640 de consultar_experto,
    memoria_proponer, buscar_herramienta y ver_esquema, y +150 en las de
    memoria («la memoria del usuario», guardado directo solo con cita literal
    y propuestas en memoria_buscar); a 11950 en su rama.
    11300 en el núcleo desde que el nombre del dueño es la plantilla `{dueno}`
    (se rellena con el nombre del dueño al publicarlas).
    2026-12-17 (integración v1): todas las ramas juntas; a 12400.
    2026-12-17 (Paso, módulo escritorio): +364 de paso_ejecutar, cua_secuencia y
    cua_actuar, -183 al acortar las escritorio_*; a 12600."""
    from lasecre.mcp_server import TOOLS
    assert sum(len(t["description"]) for t in TOOLS) < 12600
    for t in TOOLS:
        assert len(t["description"]) <= 500, t["name"]
        assert "una sola llamada" not in t["description"], t["name"]


@privado.modulo("voz")
def test_la_voz_y_el_paquete_no_nombran_lo_que_ya_no_existe():
    """Revisión de Fable 5.2: restos de las herramientas y los recibos quitados."""
    import tomllib
    from pathlib import Path

    from lasecre.mcp_server import TOOLS
    from voz.secre import traduccion

    assert traduccion._SECRE_QUE_ESCRIBE <= {t["name"] for t in TOOLS}
    raiz = Path(__file__).resolve().parent.parent
    proyecto = tomllib.loads((raiz / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    assert "receipts" not in proyecto["description"]
