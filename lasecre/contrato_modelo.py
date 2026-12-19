"""El contrato del modelo: lo que la secre manda al modelo y las reglas que el
código impone encima (F6a del plan de modelos, M7, M24, M26 y M31).

M26 pide que producción y el arnés de rollouts manden lo mismo: el mismo
prefijo, las mismas tools y las mismas guardas. Por eso viven aquí, en
`lasecre/`, sin Hermes:

- **Los esquemas nuevos** (`TOOLS_CONTRATO`): `consultar_experto`,
  `memoria_proponer`, `buscar_herramienta` y `ver_esquema`. `mcp_server` los
  publica con el resto.
- **El detector de «dos fallos»** (`DetectorDosFallos`, M7): la regla dura que
  dispara el código, no el modelo. Ver «Qué cuenta como fallo» abajo.
- **El descubrimiento bajo demanda** (`CatalogoDiferido`, M24): buscar entre
  las tools de las conexiones y ver su esquema sin cargarlas en el prefijo.
- **El prefijo y su tope** (`piezas_prefijo_nucleo`, M24 y M30): 8 000 tokens
  con el estimador de `presupuesto_prompt` (3,5 caracteres por token). Las tools
  de Hermes cuentan con los textos cortos de `lasecre.tools_hermes`.
- **La petición de producción** (`peticion_produccion`): el arranque que ve el
  modelo, para el test de paridad de ids de token (`rl/paridad_tokens.py`).

**Qué cuenta como fallo de tool** (`es_fallo_de_tool`). Hermes pasa a los hooks
`post_tool_call` y `transform_tool_result` el `status` (`ok`, `error`,
`blocked`…) y el resultado tal cual (texto, casi siempre JSON). Las tools del
MCP de la secre devuelven `{"ok": false, "error": …}` sin `isError` para lo
previsto (`mcp_server._call`). Es fallo:

- `status` distinto de `ok` (salvo `blocked`);
- `ok: false`, `error`, `isError`, `success: false` o un `exit_code` distinto
  de 0, también dentro de `result` o `structuredContent`
  (`papeleo.es_fallo`);
- un texto que empieza por `Error` o `Traceback`.

No es fallo lo que es una respuesta prevista del flujo: `blocked` (lo paró una
guarda; escalar no lo arregla), `estado` `conflicto` o `esperando_aprobacion`
(se resuelve releyendo o esperando) y `aprobado: false` (el usuario dijo que
no; no se escala por encima de él).

**«Dos fallos seguidos»** (M7): dos fallos de la misma tool sobre el mismo
objetivo sin un éxito de esa tool y ese objetivo en medio, dentro del mismo
turno de una sesión. Una lectura de otra tool en medio no corta la racha. El
objetivo son los argumentos que identifican sobre qué actúa
(`CLAVES_OBJETIVO`: ids, url, ruta, tema y clave…) o, si no lleva ninguno, los
argumentos enteros. También dos `FAIL` seguidos de verificación de efecto
(`verificacion`). El turno nuevo empieza de cero (`reiniciar`).
"""
from __future__ import annotations

import copy
import json
import threading
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path

from lasecre import modulo, similitud

TOPE_PREFIJO_TOKENS = 8_000
# Tokens de Qwen4 (plantilla de llama-server b13171) por token estimado (3,5 c/token) en el
# prefijo del núcleo sin M30 (con el puente y lo de `modulo.A_LA_VISTA`): 6 002 / 5 534, medido el miércoles 16 de diciembre de 2026
# (`/apply-template` y `/tokenize` sobre `peticion_produccion`). El estimador cuenta de menos.
RAZON_QWEN4 = 1.0846
# Lo que se guarda dentro de los 8K para el índice de lecciones y skills de M32 (hoy 0).
MARGEN_M32_TOKENS = 500
TOPE_MEMORIA_TOKENS = 800   # M30
TOPE_PERFIL_TOKENS = 500    # M30
LARGO_DESCRIPCION_CORTA = 120
HERMES_TOOLS_NUCLEO = Path(__file__).resolve().parent.parent / "config" / "contrato-modelo" / \
    "hermes-tools-nucleo.json"
# Lo volcado que el núcleo no lleva: `memory` (M31, miércoles 16 de diciembre de 2026). El modelo
# no edita la memoria del prefijo; escribe por `memoria_proponer` y `memoria_guardar`. El volcado
# la conserva porque el plugin la sigue compactando para la caja.
HERMES_FUERA_DEL_NUCLEO = frozenset({"memory"})
# Una persona sintética: el contrato no lleva datos de nadie (§0 del plan).
DUENO_CONTRATO = "Alex"
ZONA_CONTRATO = "Europe/Madrid"

_TEXTO = {"type": "string"}


def _tool(nombre: str, descripcion: str, propiedades: dict, obligatorios: list[str]) -> dict:
    return {"name": nombre, "description": descripcion,
            "inputSchema": {"type": "object", "properties": propiedades,
                            "required": obligatorios, "additionalProperties": False}}


TOOLS_CONTRATO: tuple[dict, ...] = (
    _tool("consultar_experto",
          "Pregunta a un modelo experto lo que no puedes resolver con seguridad (dos fallos, "
          "algo irreversible y ambiguo, una tarea larga). contexto_minimo: solo lo necesario; "
          "los secretos se tapan. Lo resuelto queda como lección del día.",
          {"pregunta": _TEXTO, "contexto_minimo": _TEXTO}, ["pregunta", "contexto_minimo"]),
    _tool("memoria_proponer",
          "Propone un hecho, una preferencia o una lección para la memoria del usuario: va a "
          "un diario y se consolida de noche. Si es del usuario o de fuera lo decide el "
          "código. Lo temporal lleva caduca YYYY-MM-DD. Nada de credenciales ni códigos.",
          {"tema": _TEXTO, "clave": _TEXTO, "texto": _TEXTO, "fuente": _TEXTO, "caduca": _TEXTO},
          ["tema", "clave", "texto", "fuente"]),
    _tool("buscar_herramienta",
          "Busca entre las herramientas de las conexiones que no están a la vista: nombre y "
          "descripción corta. Después, ver_esquema. k 1-10 (5).",
          {"consulta": _TEXTO, "k": {"type": "integer", "minimum": 1, "maximum": 10}},
          ["consulta"]),
    _tool("ver_esquema", "Esquema completo de una herramienta por su nombre exacto.",
          {"nombre": _TEXTO}, ["nombre"]),
)
NOMBRES_CONTRATO = frozenset(t["name"] for t in TOOLS_CONTRATO)

# Las guardas del plugin que producción pone delante del modelo (los
# `pre_tool_call`, `post_tool_call` y `transform_tool_result` de
# `plugin/lasecre`). La paridad de M26 compara esta lista con la del arnés.
GUARDAS: tuple[str, ...] = (
    "guarda_envios", "turno_contaminado", "guarda_cua", "guarda_fechas",
    "tope_aclaraciones", "guarda_subagentes", "dos_fallos",
)


# --- qué es un fallo ---------------------------------------------------------------

ESTADOS_PREVISTOS = frozenset({"conflicto", "esperando_aprobacion"})


def _como_dict(resultado):
    if isinstance(resultado, str):
        texto = resultado.strip()
        try:
            return json.loads(texto)
        except ValueError:
            return texto
    return resultado


def es_fallo_de_tool(resultado, status: str | None = None) -> bool:
    """¿Falló la tool? Ver «Qué cuenta como fallo de tool» en el módulo."""
    if status == "blocked":
        return False
    if status not in (None, "ok"):
        return True
    datos = _como_dict(resultado)
    if isinstance(datos, dict):
        for dentro in (datos.get("structuredContent"), _como_dict(datos.get("result"))):
            if isinstance(dentro, dict):
                datos = {**datos, **dentro}
        if datos.get("estado") in ESTADOS_PREVISTOS or datos.get("aprobado") is False:
            return False
        if datos.get("ok") is False:
            return True
    from lasecre.papeleo import es_fallo

    return es_fallo(datos if not isinstance(datos, str) else resultado)


# --- el detector de dos fallos ------------------------------------------------------

CLAVES_OBJETIVO = ("id", "ids", "mensaje_id", "mensaje_ids", "thread_id", "evento_id", "tarea_id",
                   "url", "ruta", "ref", "tema", "clave", "nombre", "funcion", "objetivo",
                   "threadId", "calendario", "proyecto", "entrada")


def objetivo(args) -> str:
    """Sobre qué actúa la llamada, como texto estable."""
    if not isinstance(args, dict):
        return json.dumps(args, ensure_ascii=False, sort_keys=True, default=str)
    claves = {k: args[k] for k in CLAVES_OBJETIVO if k in args}
    return json.dumps(claves or args, ensure_ascii=False, sort_keys=True, default=str)


@dataclass(frozen=True)
class Escalado:
    motivo: str            # "dos_fallos_tool" | "dos_fallos_verificacion"
    herramienta: str = ""

    def aviso(self) -> str:
        que = (f"`{self.herramienta}` ha fallado dos veces seguidas sobre lo mismo"
               if self.motivo == "dos_fallos_tool"
               else "la verificación del efecto ha fallado dos veces seguidas")
        return (f"[la secre] {que}. No lo intentes otra vez igual: llama a consultar_experto "
                "con la pregunta y el contexto mínimo, o pregúntale al usuario.")


class DetectorDosFallos:
    """Rachas de fallos por sesión. Puro y sin Hermes; el plugin lo alimenta.
    Como mucho `MAXIMO` sesiones a la vez."""

    MAXIMO = 256

    def __init__(self) -> None:
        self._sesiones: OrderedDict[str, dict] = OrderedDict()
        self._cerrojo = threading.Lock()

    def _de(self, sesion: str) -> dict:
        estado = self._sesiones.setdefault(sesion or "", {"rachas": {}, "verif": 0})
        self._sesiones.move_to_end(sesion or "")
        while len(self._sesiones) > self.MAXIMO:
            self._sesiones.popitem(last=False)
        return estado

    def anotar(self, sesion: str, herramienta: str, args, resultado,
               status: str | None = None) -> Escalado | None:
        clave = (herramienta or "", objetivo(args))
        with self._cerrojo:
            rachas = self._de(sesion)["rachas"]
            if not es_fallo_de_tool(resultado, status):
                rachas.pop(clave, None)
                return None
            rachas[clave] = rachas.get(clave, 0) + 1
            if rachas[clave] >= 2:
                rachas[clave] = 0
                return Escalado("dos_fallos_tool", herramienta or "")
        return None

    def verificacion(self, sesion: str, ok: bool) -> Escalado | None:
        with self._cerrojo:
            estado = self._de(sesion)
            estado["verif"] = 0 if ok else estado["verif"] + 1
            if estado["verif"] >= 2:
                estado["verif"] = 0
                return Escalado("dos_fallos_verificacion")
        return None

    def reiniciar(self, sesion: str) -> None:
        with self._cerrojo:
            self._sesiones.pop(sesion or "", None)


# --- descubrimiento bajo demanda -------------------------------------------------------


def _palabras_tool(tool: dict) -> str:
    return f"{tool['name'].replace('_', ' ')} {tool.get('description', '')}"


def _corta(texto: str) -> str:
    texto = " ".join((texto or "").split())
    if len(texto) <= LARGO_DESCRIPCION_CORTA:
        return texto
    corte = texto[:LARGO_DESCRIPCION_CORTA - 1]
    return (corte.rsplit(" ", 1)[0] if " " in corte else corte) + "…"


class CatalogoDiferido:
    """Las tools que no van en el prefijo (formato MCP), con búsqueda BM25."""

    def __init__(self, tools) -> None:
        self.tools = {t["name"]: t for t in tools}

    def buscar(self, consulta: str, k: int = 5) -> list[dict]:
        tools = list(self.tools.values())
        if not tools:
            return []
        from lasecre.memoria import terminos_busqueda

        bm25 = similitud.BM25([_palabras_tool(t) for t in tools], analizar=terminos_busqueda)
        puntos = bm25.puntuar(consulta or "")
        # Cada término de la consulta que está en el nombre suma 1: el nombre
        # dice mejor que la descripción qué hace (una descripción puede citar
        # otra tool, como `todoist_actualizar` cita `todoist_crear`).
        pedidos = set(terminos_busqueda(consulta or ""))
        puntos = [p + len(pedidos & set(terminos_busqueda(t["name"].replace("_", " "))))
                  if p > 0 else p for p, t in zip(puntos, tools)]
        orden = sorted((i for i, p in enumerate(puntos) if p > 0), key=lambda i: -puntos[i])
        return [{"nombre": tools[i]["name"], "descripcion": _corta(tools[i]["description"])}
                for i in orden[:max(1, min(int(k), 10))]]

    def esquema(self, nombre: str) -> dict | None:
        tool = self.tools.get(nombre or "")
        return copy.deepcopy(tool) if tool else None


# --- prefijo y petición de producción -------------------------------------------------


def como_openai(tool: dict) -> dict:
    """Una tool MCP como la manda un cliente compatible con OpenAI (Hermes)."""
    return {"type": "function", "function": {"name": tool["name"],
                                             "description": tool["description"],
                                             "parameters": tool["inputSchema"]}}


def tools_mcp_nucleo() -> list[dict]:
    """Las tools MCP del núcleo, en el orden y la forma de `tools/list` en una
    instancia nueva sin módulos y con el transporte `diferido` (lo de `modulo.A_LA_VISTA`
    y el puente `usar_herramienta`, en la vista de instancia: nada de la caja del autor)."""
    from lasecre import mcp_server

    from lasecre import puente

    return [mcp_server.vista_instancia(t, frozenset()) for t in mcp_server.TOOLS if t["name"] in modulo.A_LA_VISTA] \
        + [mcp_server.vista_instancia(puente.DEF_PUENTE, frozenset())]


def tools_hermes_nucleo() -> list[dict]:
    """Las tools de Hermes de los toolsets del núcleo (`session_search`, `clarify`,
    `web`) como las ve el modelo: las volcadas de Hermes por
    `scripts/secre-volcar-tools-hermes.py`, con los textos cortos que les pone el
    plugin (`lasecre.tools_hermes`; mismos parámetros)."""
    from lasecre import tools_hermes

    volcadas = json.loads(HERMES_TOOLS_NUCLEO.read_text(encoding="utf-8"))["tools"]
    return tools_hermes.compactar_openai([t for t in volcadas if t["function"]["name"] not in HERMES_FUERA_DEL_NUCLEO])


def soul_nucleo(raiz: Path | None = None) -> str:
    """El SOUL del núcleo con la persona del contrato y sin módulos."""
    raiz = raiz or Path(__file__).resolve().parent.parent
    soul = (raiz / "config" / "nucleo" / "SOUL.md").read_text(encoding="utf-8")
    for marcador, valor in (("@DUENO_NOMBRE@", DUENO_CONTRATO), ("@DUENO@", DUENO_CONTRATO),
                            ("@ZONA@", ZONA_CONTRATO), ("@MODULO_T3@", ""), ("@SOUL_MODULOS@", "")):
        soul = soul.replace(marcador, valor)
    return soul.rstrip() + "\n"


def _compacto(objeto) -> str:
    return json.dumps(objeto, ensure_ascii=False, separators=(",", ":"))


def piezas_prefijo_nucleo(raiz: Path | None = None) -> list[tuple[str, int]]:
    """El prefijo fijo del núcleo por piezas, en tokens estimados (3,5 c/token).

    La memoria y el perfil de M30 cuentan por su tope. El índice de lecciones de
    M32 todavía no existe: cuenta 0. El system que Hermes añade alrededor del
    SOUL (fecha, guía de memoria…) no se cuenta: no vive en este repo."""
    from lasecre.presupuesto_prompt import estimar_tokens

    return [
        ("SOUL del núcleo", estimar_tokens(soul_nucleo(raiz))),
        ("tools MCP del núcleo", estimar_tokens(_compacto([como_openai(t) for t in tools_mcp_nucleo()]))),
        ("tools de Hermes del núcleo", estimar_tokens(_compacto(tools_hermes_nucleo()))),
        ("memoria congelada (M30)", TOPE_MEMORIA_TOKENS),
        ("perfil congelado (M30)", TOPE_PERFIL_TOKENS),
        ("índice de lecciones (M32)", 0),
    ]


def prefijo_qwen4_estimado(raiz: Path | None = None) -> int:
    """El prefijo en tokens de Qwen4: lo estimado sin M30 por `RAZON_QWEN4`, más M30 a su tope."""
    piezas = dict(piezas_prefijo_nucleo(raiz))
    m30 = piezas["memoria congelada (M30)"] + piezas["perfil congelado (M30)"]
    return round((sum(piezas.values()) - m30) * RAZON_QWEN4) + m30


def informe_prefijo(raiz: Path | None = None, mas_pesadas: int = 8) -> str:
    """Las piezas, el total y las tools que más pesan."""
    from lasecre.presupuesto_prompt import estimar_tokens

    piezas = piezas_prefijo_nucleo(raiz)
    total = sum(t for _, t in piezas)
    lineas = [f"  {n:<28} {t:>6}" for n, t in piezas]
    lineas.append(f"  {'total':<28} {total:>6} de {TOPE_PREFIJO_TOKENS}")
    lineas.append(f"  {'con el tokenizador de Qwen4':<28} {prefijo_qwen4_estimado(raiz):>6} (≈, RAZON_QWEN4)")
    tools = [(t["name"], estimar_tokens(_compacto(como_openai(t)))) for t in tools_mcp_nucleo()]
    tools += [(t["function"]["name"] + " (Hermes)", estimar_tokens(_compacto(t)))
              for t in tools_hermes_nucleo()]
    tools.sort(key=lambda x: -x[1])
    lineas.append("  más pesadas: " + ", ".join(f"{n} {t}" for n, t in tools[:mas_pesadas]))
    return "\n".join(lineas)


def peticion_produccion(usuario: str = "¿Qué tengo mañana?") -> dict:
    """El arranque que ve el modelo en producción (núcleo): system, primer
    mensaje, tools en formato OpenAI y guardas. Lo que Hermes añade al system no
    está (ver `piezas_prefijo_nucleo`)."""
    return {"mensajes": [{"role": "system", "content": soul_nucleo()},
                         {"role": "user", "content": usuario}],
            "tools": [como_openai(t) for t in tools_mcp_nucleo()] + tools_hermes_nucleo(),
            "guardas": list(GUARDAS)}


def main() -> int:
    print("Prefijo del núcleo (estimado a 3,5 caracteres por token):")
    print(informe_prefijo())
    total = max(sum(t for _, t in piezas_prefijo_nucleo()), prefijo_qwen4_estimado())
    return 0 if total <= TOPE_PREFIJO_TOKENS else 1


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = ["CLAVES_OBJETIVO", "CatalogoDiferido", "DetectorDosFallos", "Escalado", "GUARDAS",
           "LARGO_DESCRIPCION_CORTA", "NOMBRES_CONTRATO", "TOOLS_CONTRATO", "TOPE_MEMORIA_TOKENS",
           "TOPE_PERFIL_TOKENS", "TOPE_PREFIJO_TOKENS", "como_openai", "es_fallo_de_tool",
           "MARGEN_M32_TOKENS", "informe_prefijo", "objetivo", "peticion_produccion", "piezas_prefijo_nucleo", "prefijo_qwen4_estimado",
           "soul_nucleo", "tools_hermes_nucleo", "tools_mcp_nucleo"]
