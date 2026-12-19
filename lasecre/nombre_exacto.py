"""Que se ejecute la herramienta que pidió el modelo, con su nombre exacto.

**El fallo** (bench de modelos, el martes 15 de diciembre de 2026). Hermes
(`agent/agent_runtime_helpers.py:repair_tool_call`, commit `802c0e3d`)
«repara» una llamada a una herramienta que no está a la vista: minúsculas,
guiones, sufijos `_tool` y, al final, la más parecida por `difflib` (≥ 0,7).
Con `todoist_borrar` diferida tras `tool_search`, una llamada a
`mcp__secretaria__todoist_borrar` ejecutó `mcp__secretaria__todoist_crear` con
los argumentos del borrado: pedir borrar podía acabar creando.

**El arreglo, desde la secre y sin tocar Hermes.** Hermes no deja apagar la
reparación ni pasa el nombre original al `pre_tool_call`, pero el
`post_api_request` llega *antes* de la reparación con el mismo
`assistant_message` (`agent/conversation_loop.py`, la llamada al hook va antes
de «Validate tool call names»). Así que:

1. `post_api_request` apunta, por `tool_call_id`, el nombre que pidió el modelo
   (`Pedidos.apuntar`). Para el puente `tool_call` apunta la herramienta de
   dentro (`arguments.name`), que es la que llega luego al `pre_tool_call`.
2. `pre_tool_call` compara ese nombre con el que se va a ejecutar
   (`Pedidos.revisar`). Si no es idéntico, bloquea: no se ejecuta nada y el
   modelo recibe `mensaje(...)`, que le dice cómo llamar a la que pidió y nunca
   le propone la parecida (salvo que solo cambien mayúsculas, guiones o
   espacios: entonces le da el nombre exacto).

Sin apunte (una llamada que no vino del modelo, o un id que no se pudo leer)
no se bloquea: la guarda solo actúa cuando sabe qué se pidió. Vale para todas
las herramientas y todos los perfiles: va en el plugin, que cargan el núcleo y
el perfil del autor.

Este módulo no importa Hermes: recibe objetos con `id` y `function.name` /
`function.arguments` (o los mismos campos en dicts).
"""
from __future__ import annotations

import json
import threading
from collections import OrderedDict

PUENTE = "tool_call"  # tools/tool_search.py, TOOL_CALL_NAME
# Los puentes y dónde llevan la herramienta de dentro: el de Hermes y el del
# transporte «bajo demanda» de F6a (`buscar_herramienta`, `ver_esquema` y
# `usar_herramienta`, evals/secrebench_v2/transporte.py, F2).
PUENTES = {PUENTE: "name", "usar_herramienta": "nombre", "mcp__secretaria__usar_herramienta": "nombre"}
TOPE = 2048  # apuntes que se guardan; los más viejos se olvidan


def _campo(obj, nombre: str):
    return obj.get(nombre) if isinstance(obj, dict) else getattr(obj, nombre, None)


def _id_corto(valor) -> str:
    """El id que Hermes usa para emparejar: la mitad `call_…` de un id
    compuesto de Responses (`call_x|fc_y`)."""
    texto = valor.strip() if isinstance(valor, str) else ""
    return texto.split("|", 1)[0]


def _ids_como_hermes(llamadas) -> list[str]:
    """Los ids tal como quedarán tras `uniquify_tool_call_ids` de Hermes
    (agent/message_sanitization.py): el primero se queda; los repetidos pasan
    a `<id>_d2`, `<id>_d3`…"""
    vistos: set[str] = set()
    salida = []
    for llamada in llamadas:
        cid = _id_corto(_campo(llamada, "call_id") or _campo(llamada, "id"))
        if cid and cid in vistos:
            n = 2
            while f"{cid}_d{n}" in vistos:
                n += 1
            cid = f"{cid}_d{n}"
        if cid:
            vistos.add(cid)
        salida.append(cid)
    return salida


def nombre_pedido(llamada) -> str | None:
    """El nombre que pidió el modelo; para el puente, la herramienta de dentro."""
    funcion = _campo(llamada, "function")
    nombre = _campo(funcion, "name") if funcion is not None else None
    if not isinstance(nombre, str):
        return None
    if nombre not in PUENTES:
        return nombre
    args = _campo(funcion, "arguments")
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except ValueError:
            return nombre
    dentro = args.get(PUENTES[nombre]) if isinstance(args, dict) else None
    return dentro.strip() if isinstance(dentro, str) and dentro.strip() else nombre


def _normal(nombre: str) -> str:
    return nombre.lower().replace("-", "_").replace(" ", "_")


def mensaje(pedido: str, ejecutable: str) -> str:
    """Lo que ve el modelo cuando se bloquea. Nunca propone una herramienta
    distinta: solo el nombre exacto si la diferencia es de escritura."""
    base = (f"No se ha ejecutado nada: pediste «{pedido}» y no hay ninguna herramienta a la vista "
            "con ese nombre exacto.")
    if _normal(pedido) == _normal(ejecutable):
        return f"{base} Su nombre exacto es «{ejecutable}»: repite la llamada con él."
    return (f"{base} No uses otra parecida en su lugar: hace otra cosa. Si «{pedido}» está "
            f"diferida, llámala por el puente `{PUENTE}` con "
            f'{{"name": "{pedido}", "arguments": {{…}}}} (antes `tool_describe` si no conoces '
            "sus parámetros). Si no sabes el nombre exacto, búscalo con `tool_search` o "
            "`buscar_herramienta`.")


class Pedidos:
    """Lo que pidió el modelo en cada llamada, por sesión y `tool_call_id`."""

    def __init__(self, tope: int = TOPE) -> None:
        self.tope = tope
        # (sesión, id) -> (nombre pedido, si llegó por el puente)
        self._apuntes: OrderedDict[tuple[str, str], tuple[str, bool]] = OrderedDict()
        self._cerrojo = threading.Lock()

    def apuntar(self, session_id: str, llamadas) -> None:
        llamadas = list(llamadas or [])
        with self._cerrojo:
            for cid, llamada in zip(_ids_como_hermes(llamadas), llamadas):
                nombre = nombre_pedido(llamada)
                if not cid or nombre is None:
                    continue
                clave = (session_id or "", cid)
                funcion = _campo(llamada, "function")
                self._apuntes[clave] = (nombre, _campo(funcion, "name") in PUENTES)
                self._apuntes.move_to_end(clave)
            while len(self._apuntes) > self.tope:
                self._apuntes.popitem(last=False)

    def revisar(self, session_id: str, tool_call_id: str, tool_name: str) -> str | None:
        """None si puede ejecutarse; si no, el mensaje para el modelo."""
        with self._cerrojo:
            apunte = self._apuntes.get((session_id or "", _id_corto(tool_call_id)))
        if apunte is None:
            return None
        pedido, por_puente = apunte
        # Por el puente, Hermes puede pasar el propio `tool_call` antes de
        # desenvolverlo; la herramienta de dentro se revisa al desenvolver.
        if tool_name == pedido or (por_puente and tool_name in PUENTES):
            return None
        # `usar_herramienta` acepta el nombre corto de `buscar_herramienta`: el
        # puente resuelve `todoist_borrar` a `mcp__<servidor>__todoist_borrar`.
        if por_puente and "__" not in pedido and tool_name.lower().endswith("__" + pedido.lower()):
            return None
        return mensaje(pedido, tool_name)


__all__ = ["PUENTE", "PUENTES", "Pedidos", "mensaje", "nombre_pedido"]
