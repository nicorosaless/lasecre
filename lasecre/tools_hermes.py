"""Esquemas compactos de las tools de Hermes del núcleo (M24 del plan de modelos).

Las cinco tools de Hermes que lleva el núcleo (`memory`, `session_search`,
`clarify`, `web_search` y `web_extract`) pesaban unos 3 800 tokens de los
8 000 del prefijo: casi todo, texto de las descripciones (`session_search`
sola, unos 1 800). Aquí están sus descripciones cortas, en el idioma del resto
del prefijo.

Lo que **no** cambia: los parámetros. `compactar_esquema` parte del esquema
vivo de Hermes y solo sustituye textos (`description`): mismos nombres, tipos,
`enum`, `required`, mínimos, máximos y valores por defecto, así que el modelo
puede pedir lo mismo que antes y Hermes lo ejecuta con su handler de siempre.
`diferencias_de_contrato` lo comprueba.

El plugin (`plugin/lasecre`, `_compactar_tools_hermes`) los registra encima de
los de Hermes con `register_tool(override=True)`, que el perfil autoriza con
`plugins.entries.lasecre.allow_tool_override`. `contrato_modelo` los usa para
medir el prefijo y para la paridad de M26.

Biblioteca estándar únicamente; sin Hermes.
"""
from __future__ import annotations

import copy

# Por tool: la descripción y, por parámetro de primer nivel, la suya (None: sin
# descripción; lo dice la de la tool). Los parámetros anidados pierden la suya.
DESCRIPCIONES: dict[str, tuple[str, dict[str, str | None]]] = {
    "clarify": (
        "Pregunta al usuario lo que necesitas que aclare o decida. Las opciones van en "
        "`choices` (hasta 4; la app añade «Otra»), no en `question`; multi_select: varias. "
        "Sin `choices`: respuesta libre. Si es algo menor, decide tú.",
        {"question": "Solo la pregunta.", "choices": None, "multi_select": None}),
    "memory": (
        "Memoria entre sesiones; entra en cada turno: breve y útil. target: user (el "
        "usuario y sus preferencias) o memory (tus notas). Varios cambios, en una llamada "
        "con operations [{action, content?, old_text?}]; uno, con action/content/old_text. "
        "old_text: un trozo único de la entrada. Si está llena, quita lo viejo en el mismo "
        "lote. Nada trivial ni progreso de tareas.",
        {"action": None, "target": None, "content": None, "old_text": None, "operations": None}),
    "session_search": (
        "Busca en las conversaciones anteriores. query: las sesiones que encajan "
        "(limit 1-10; sort newest|oldest). session_id + around_message_id: ±window mensajes. "
        "Solo session_id: la sesión entera (profile, para @session:<perfil>/<id>). Sin "
        "nada: las recientes. role_filter: roles por comas. Consulta FTS5: OR, \"frase\", "
        "NOT, prefijo*. Es historial: si hay una fuente directa, mírala antes. Cita una "
        "sesión con su `link` tal cual.",
        {"query": None, "limit": None, "sort": None, "session_id": None,
         "around_message_id": None, "window": None, "role_filter": None, "profile": None}),
    "web_search": (
        "Busca en la web (limit 5). Admite site:, filetype:, intitle:, "
        "-término y \"frase\".",
        {"query": None, "limit": None}),
    "web_extract": (
        "Lee páginas web o PDF por URL (hasta 5); si pasan de char_limit "
        "(15000), llegan el principio y el final.",
        {"urls": None, "char_limit": None}),
}
NOMBRES = frozenset(DESCRIPCIONES)


def _sin_descripciones(valor):
    if isinstance(valor, dict):
        return {k: _sin_descripciones(v) for k, v in valor.items() if k != "description"}
    if isinstance(valor, list):
        return [_sin_descripciones(v) for v in valor]
    return valor


def compactar_esquema(esquema: dict) -> dict:
    """El esquema de Hermes (`{name, description, parameters}`) con los textos
    cortos. Una tool que no es del núcleo sale tal cual (copia)."""
    nombre = esquema.get("name")
    if nombre not in DESCRIPCIONES:
        return copy.deepcopy(esquema)
    descripcion, por_parametro = DESCRIPCIONES[nombre]
    parametros = copy.deepcopy(esquema.get("parameters") or {"type": "object", "properties": {}})
    propiedades = {}
    for clave, valor in (parametros.get("properties") or {}).items():
        valor = _sin_descripciones(valor)
        if por_parametro.get(clave):
            valor = {**valor, "description": por_parametro[clave]}
        propiedades[clave] = valor
    parametros["properties"] = propiedades
    return {**{k: copy.deepcopy(v) for k, v in esquema.items()
               if k not in ("description", "parameters")},
            "description": descripcion, "parameters": parametros}


def compactar_openai(defs: list[dict]) -> list[dict]:
    """Lo mismo sobre definiciones en forma OpenAI (`{"type": "function", "function": …}`)."""
    return [{**d, "function": compactar_esquema(d["function"])} for d in defs]


def diferencias_de_contrato(original: dict, compacto: dict) -> list[str]:
    """Lo que cambia entre dos esquemas sin contar los textos (`description`).
    Vacía: el modelo puede pedir exactamente lo mismo."""
    a, b = _sin_descripciones(original), _sin_descripciones(compacto)
    if a == b:
        return []
    return [f"{k}: {a.get(k)!r} ≠ {b.get(k)!r}" for k in sorted(set(a) | set(b)) if a.get(k) != b.get(k)]


__all__ = ["DESCRIPCIONES", "NOMBRES", "compactar_esquema", "compactar_openai",
           "diferencias_de_contrato"]
