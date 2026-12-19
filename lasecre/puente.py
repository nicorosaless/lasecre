"""El puente del transporte `diferido` (M24, M27): `usar_herramienta(nombre, argumentos)`.

Con `diferido`, el MCP `secretaria` publica solo las tools a la vista y este puente;
las demás se encuentran con `buscar_herramienta`, se leen con `ver_esquema` y se
llaman por aquí (`mcp_server.Servidor._usar_herramienta`). Para Hermes, la llamada
es a `mcp__secretaria__usar_herramienta`; para las guardas del plugin tiene que ser
la tool de dentro, con sus argumentos: `real` lo desenvuelve y el plugin se lo pasa
así a cada hook de tool (`plugin/lasecre`, `_con_nombre_real`).

Biblioteca estándar únicamente; sin Hermes.
"""
from __future__ import annotations

import json

PUENTE = "usar_herramienta"
SERVIDOR = "secretaria"
PREFIJO_MCP = f"mcp__{SERVIDOR}__"
PUENTE_MCP = PREFIJO_MCP + PUENTE
NOMBRES_PUENTE = frozenset({PUENTE, PUENTE_MCP})

DEF_PUENTE = {
    "name": PUENTE,
    "description": ("Llama a una herramienta que no está en tu lista: el nombre exacto que dio "
                    "buscar_herramienta y sus argumentos según ver_esquema."),
    "inputSchema": {"type": "object", "properties": {
        "nombre": {"type": "string"},
        # Abierto a propósito: sin esto, Hermes le pone `properties: {}` y la gramática de
        # llama-server solo deja mandar `{}` (tests/test_puente.py).
        "argumentos": {"type": "object", "additionalProperties": True}},
        "required": ["nombre"]},
}


def es_puente(nombre) -> bool:
    return isinstance(nombre, str) and nombre in NOMBRES_PUENTE


def corto(nombre: str) -> str:
    """`mcp__secretaria__todoist_crear` → `todoist_crear`; lo demás, igual."""
    nombre = (nombre or "").strip()
    return nombre[len(PREFIJO_MCP):] if nombre.startswith(PREFIJO_MCP) else nombre


def desenvolver(args) -> tuple[str, dict, str | None]:
    """(nombre corto de dentro, sus argumentos, error). Acepta `name`/`arguments` y los
    argumentos como texto JSON, como los manda a veces un modelo local."""
    args = args if isinstance(args, dict) else {}
    nombre = corto(str(args.get("nombre") or args.get("name") or ""))
    argumentos = args.get("argumentos", args.get("arguments", {}))
    if isinstance(argumentos, str):
        try:
            argumentos = json.loads(argumentos or "{}")
        except ValueError:
            return nombre, {}, f"`argumentos` no es un objeto JSON: {argumentos[:200]}"
    if argumentos is None:
        argumentos = {}
    if not isinstance(argumentos, dict):
        return nombre, {}, "`argumentos` no es un objeto"
    if not nombre:
        return nombre, argumentos, "falta `nombre`: el nombre exacto que dio buscar_herramienta"
    if es_puente(nombre):
        return nombre, argumentos, "el puente no se llama a sí mismo"
    return nombre, argumentos, None


def real(tool_name, args) -> tuple[str, dict]:
    """Lo que tienen que ver las guardas: la tool de dentro con el nombre que le da Hermes
    (`mcp__secretaria__…`) y sus argumentos; fuera del puente, o si no se puede
    desenvolver, la llamada tal cual."""
    if not es_puente(tool_name):
        return tool_name, args
    nombre, argumentos, error = desenvolver(args)
    if error:
        return tool_name, args
    return PREFIJO_MCP + nombre, argumentos


__all__ = ["DEF_PUENTE", "NOMBRES_PUENTE", "PREFIJO_MCP", "PUENTE", "PUENTE_MCP", "SERVIDOR", "corto",
           "desenvolver", "es_puente", "real"]
