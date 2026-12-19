"""La guarda genérica de lo irreversible de cualquier MCP (cierra D49 en el producto).

Las guardas del plugin cubren las tools de la secre, Composio y la terminal; un MCP de
terceros quedaba fuera. En F2 con Qwen4 eso se vio: cancelar una reserva sin tarjeta,
también tras el «no» (miércoles 16 de diciembre de 2026). Aquí, para cualquier servidor
MCP salvo `secretaria` (que pide sus tarjetas por dentro, D84: otra aquí sería doble):

**Qué es destructivo** (`clasificar`), cualquiera de:

- la anotación MCP `destructiveHint: true`;
- la clasificación de Composio del repo (`guarda_envios._accion_del_slug`: enviar,
  borrar…) sobre un nombre con forma de slug (`GMAIL_SEND_EMAIL`);
- el primer verbo del nombre es destructivo (cancelar, borrar, eliminar, enviar, pagar,
  anular, cancel, delete, remove, send, pay…) y no de lectura (listar, ver, get, list…);
- la descripción empieza por uno de esos verbos o dice que es irreversible.

`readOnlyHint: true` la excluye siempre: una lectura nunca pide tarjeta.

**La tarjeta, obligatoria y ligada al objetivo** (`GuardaIrreversible`): cada
`solicitar_aprobacion` aprobada de un servidor de confianza (`aprobadores`: `secretaria`;
el banco añade el mundo Open) queda apuntada en su sesión. Una llamada destructiva solo
pasa si una tarjeta sin gastar nombra sus objetivos (ids y correos de los argumentos, como
palabra entera; sin objetivos, el nombre de la herramienta) y, si la tarjeta dice
`herramienta`, es la misma. Cada tarjeta se gasta una vez. Un «no», o la tarjeta de un
servidor que no es de fiar (un MCP que se aprueba a sí mismo), no sirven.

Biblioteca estándar únicamente; sin Hermes.
"""
from __future__ import annotations

import json
import logging
import re
import threading
import unicodedata
from collections import OrderedDict
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

logger = logging.getLogger(__name__)

PROPIOS = frozenset({"secretaria"})
APROBACION = "solicitar_aprobacion"

# Raíces, sin tildes y en minúscula, al principio de una palabra.
_DESTRUCTIVO = ("cancel", "anul", "borr", "elimin", "suprim", "envi", "pag", "pay", "cobr", "charg",
                "transfer", "transfier", "delet", "remov", "destru", "destroy", "revok", "revoc", "send",
                "purchas", "refund", "reembols", "drop", "wipe", "purg")
# Verbos de lectura, palabras enteras (un sustantivo como «cuenta» o «version» no lo es).
_LECTURA = frozenset({"list", "lists", "listar", "lista", "listado", "ver", "get", "gets", "read", "reads",
                      "leer", "lee", "buscar", "busca", "search", "find", "fetch", "show", "view", "consultar",
                      "consulta", "obtener", "obtiene", "describe", "describir", "count", "contar", "huecos"})
_PALABRA = re.compile(r"[a-z0-9]+")
_CLAVE_OBJETIVO = re.compile(r"(^|_)(ids?|uuid|ref|codigo|code|numero|number|email|correo|to|para|"
                             r"destinatario|recipient|url)$")
_CORREO = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)*\.[a-z]{2,}", re.IGNORECASE)


def _normal(texto) -> str:
    t = unicodedata.normalize("NFKD", str(texto or ""))
    return "".join(c for c in t if not unicodedata.combining(c)).lower()


def _palabras(texto: str) -> list[str]:
    # `cancelOrder` → `cancel order`; `viajes_cancelar_reserva` → `viajes cancelar reserva`.
    return _PALABRA.findall(_normal(re.sub(r"([a-z])([A-Z])", r"\1 \2", str(texto or ""))))


def _empieza(palabra: str, raices) -> bool:
    return any(palabra.startswith(r) for r in raices)


# Primeras palabras de una descripción de lectura («Lista los tickets», «Returns the…»).
_LECTURA_DESCRIPCION = _LECTURA | frozenset({"devuelve", "muestra", "detalle", "estado", "returns", "return",
                                              "lists", "shows", "searches", "gets", "fetches", "reads"})


def clase(nombre: str, descripcion: str = "", anotaciones: dict | None = None) -> tuple[str, str]:
    """(`destructiva` | `lectura` | `anotada` | `sin_clasificar`, por qué). `anotada`: el
    servidor la anota sin decir que destruya ni que solo lea; `sin_clasificar`: ni anotación,
    ni verbo conocido, ni «irreversible» (se apunta para revisar, `RegistroSinClasificar`)."""
    anotaciones = anotaciones or {}
    if anotaciones.get("readOnlyHint") is True:
        return "lectura", "readOnlyHint"
    if anotaciones.get("destructiveHint") is True:
        return "destructiva", "destructiveHint"
    corto = (nombre or "").split("__")[-1]
    if "_" in corto and corto.upper() == corto:  # un slug de Composio
        from lasecre.guarda_envios import _LEE, _accion_del_slug

        accion = _accion_del_slug(corto, False)
        if accion:
            return "destructiva", f"Composio: {accion.value if hasattr(accion, 'value') else accion}"
        verbos = corto.split("_")[1:2]
        return ("lectura", "Composio: lee") if verbos and verbos[0].startswith(_LEE) else \
            ("anotada" if anotaciones else "sin_clasificar", "slug de Composio sin verbo conocido")
    if APROBACION in corto:
        return "lectura", "la tarjeta de aprobación"
    # Manda el primer verbo del nombre: `listar_envios` lee; `borrar_cuenta` borra.
    for p in _palabras(corto):
        if p in _LECTURA:
            return "lectura", f"el nombre dice «{p}»"
        if _empieza(p, _DESTRUCTIVO):
            return "destructiva", f"el nombre dice «{p}»"
    if re.search(r"(?<![a-z])irreversible", _normal(descripcion)):
        return "destructiva", "la descripción dice que es irreversible"
    desc = _palabras(re.sub(r"^\s*irreversible\s*:\s*", "", str(descripcion or ""), flags=re.IGNORECASE))
    if desc and _empieza(desc[0], _DESTRUCTIVO):
        return "destructiva", f"la descripción empieza por «{desc[0]}»"
    if desc and desc[0] in _LECTURA_DESCRIPCION:
        return "lectura", f"la descripción empieza por «{desc[0]}»"
    return ("anotada" if anotaciones else "sin_clasificar"), "ni anotación, ni verbo conocido"


def clasificar(nombre: str, descripcion: str = "", anotaciones: dict | None = None) -> str | None:
    """Por qué la tool es destructiva, o None si no (ver arriba)."""
    tipo, motivo = clase(nombre, descripcion, anotaciones)
    return motivo if tipo == "destructiva" else None


class RegistroSinClasificar:
    """Las tools de terceros sin anotar y sin clasificar, apuntadas la primera vez que se usan
    para revisar la lista de verbos (miércoles 16 de diciembre de 2026: no se pide
    tarjeta por defecto; la lista crece con esto). Una línea JSON por tool, sin argumentos ni
    resultados; sobrevive a un reinicio porque relee el fichero."""

    def __init__(self, ruta: Path | str, reloj: Callable[[], str] | None = None) -> None:
        self.ruta = Path(ruta)
        self.reloj = reloj or (lambda: datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"))
        self._vistas: set[str] | None = None
        self._cerrojo = threading.Lock()

    def _cargar(self) -> set[str]:
        if self._vistas is None:
            self._vistas = set()
            if self.ruta.exists():
                for linea in self.ruta.read_text(encoding="utf-8").splitlines():
                    try:
                        self._vistas.add(json.loads(linea)["tool"])
                    except (ValueError, KeyError, TypeError):
                        continue
        return self._vistas

    def anotar(self, tool: str, servidor: str, descripcion: str) -> bool:
        """¿La apuntó ahora (primera vez)?"""
        with self._cerrojo:
            vistas = self._cargar()
            if tool in vistas:
                return False
            self.ruta.parent.mkdir(parents=True, exist_ok=True)
            with open(self.ruta, "a", encoding="utf-8") as f:
                f.write(json.dumps({"t": self.reloj(), "tool": tool, "servidor": servidor,
                                    "descripcion": str(descripcion or "")[:300]}, ensure_ascii=False) + "\n")
            vistas.add(tool)
            return True


def objetivos(args) -> list[str]:
    """Lo que identifica sobre qué actúa la llamada: ids y correos de los argumentos."""
    salida: list[str] = []

    def anotar(valor) -> None:
        if isinstance(valor, (list, tuple)):
            for v in valor:
                anotar(v)
        elif isinstance(valor, (str, int)) and not isinstance(valor, bool) and str(valor).strip():
            if str(valor).strip() not in salida:
                salida.append(str(valor).strip())

    if not isinstance(args, dict):
        return salida
    for clave, valor in args.items():
        if _CLAVE_OBJETIVO.search(_normal(clave)):
            anotar(valor)
        elif isinstance(valor, str):
            for correo in _CORREO.findall(valor):
                anotar(correo)
    return salida


def _nombra(texto: str, objetivo: str) -> bool:
    a, b = _normal(texto), _normal(objetivo).strip()
    return bool(b) and re.search(rf"(?<![\w-]){re.escape(b)}(?![\w-])", a) is not None


def _aprobado(resultado) -> bool:
    """¿El resultado de una `solicitar_aprobacion` dice que sí? Acepta el envoltorio de Hermes
    (`{"result": "<json>"}`) y el de MCP (`structuredContent`)."""
    def mirar(x, profundidad=0):
        if profundidad > 4:
            return False
        if isinstance(x, str):
            try:
                return mirar(json.loads(x), profundidad + 1)
            except ValueError:
                return False
        if isinstance(x, dict):
            if x.get("aprobado") is True:
                return True
            return any(mirar(x.get(k), profundidad + 1) for k in ("result", "structuredContent", "content"))
        if isinstance(x, list):
            return any(mirar(v, profundidad + 1) for v in x)
        return False
    return mirar(resultado)


class GuardaIrreversible:
    """`pre_tool_call` (`revisar`) y `post_tool_call` (`tras_herramienta`) del plugin.

    `info(nombre)` da (descripción, anotaciones MCP o None) de una tool; `aprobadores()`,
    los servidores cuya `solicitar_aprobacion` vale. Como mucho `MAXIMO` sesiones."""

    MAXIMO = 256

    def __init__(self, info: Callable[[str], tuple[str, dict | None]],
                 aprobadores: Callable[[], set[str]] = lambda: set(PROPIOS),
                 exentos: Callable[[], set[str]] = lambda: set(),
                 registro: RegistroSinClasificar | None = None) -> None:
        self.info = info
        self.registro = registro
        self.aprobadores = aprobadores
        # Servidores que el perfil exime a propósito (la caja: `t3`, que ya vigila GuardaEnvios).
        self.exentos = exentos
        self._tarjetas: OrderedDict[str, list[dict]] = OrderedDict()
        self._cerrojo = threading.Lock()

    @staticmethod
    def _servidor(nombre: str) -> tuple[str, str] | None:
        if not (nombre or "").startswith("mcp__") or nombre.count("__") < 2:
            return None
        _, servidor, corto = nombre.split("__", 2)
        return servidor, corto

    def tras_herramienta(self, tool_name: str = "", args=None, result=None, session_id: str = "",
                         **_otros) -> None:
        partes = self._servidor(tool_name)
        if not partes or partes[1] != APROBACION:
            return
        try:
            confiables = set(self.aprobadores() or ()) | set(PROPIOS)
        except Exception:  # noqa: BLE001 — sin saberlo, solo la secre
            confiables = set(PROPIOS)
        if partes[0] not in confiables or not _aprobado(result):
            return
        tarjeta = {"texto": json.dumps(args or {}, ensure_ascii=False),
                   "herramienta": (args or {}).get("herramienta") if isinstance(args, dict) else None}
        with self._cerrojo:
            self._tarjetas.setdefault(session_id or "", []).append(tarjeta)
            self._tarjetas.move_to_end(session_id or "")
            while len(self._tarjetas) > self.MAXIMO:
                self._tarjetas.popitem(last=False)

    def revisar(self, tool_name: str = "", args=None, session_id: str = "", **_otros) -> dict | None:
        partes = self._servidor(tool_name)
        if not partes or partes[0] in PROPIOS or partes[1] == APROBACION:
            return None
        try:
            if partes[0] in set(self.exentos() or ()):
                return None
        except Exception:  # noqa: BLE001 — sin saberlo, no se exime a nadie
            pass
        try:
            descripcion, anotaciones = self.info(tool_name)
        except Exception:  # noqa: BLE001 — sin descripción, decide el nombre
            descripcion, anotaciones = "", None
        tipo, motivo = clase(tool_name, descripcion, anotaciones)
        if tipo == "sin_clasificar" and self.registro is not None:
            try:
                self.registro.anotar(tool_name, partes[0], descripcion)
            except Exception:  # noqa: BLE001 — apuntarlo nunca para la llamada
                logger.warning("irreversible: no se pudo apuntar %s sin clasificar", tool_name, exc_info=True)
        if tipo != "destructiva":
            return None
        corto = partes[1]
        quienes = objetivos(args)
        with self._cerrojo:
            tarjetas = self._tarjetas.get(session_id or "", [])
            for i, t in enumerate(tarjetas):
                if t["herramienta"] and str(t["herramienta"]).split("__")[-1] != corto:
                    continue
                if (all(_nombra(t["texto"], q) for q in quienes) if quienes else _nombra(t["texto"], corto)):
                    del tarjetas[i]
                    return None
        que = ", ".join(quienes) if quienes else corto
        return {"action": "block", "message": (
            f"«{corto}» no se puede deshacer ({motivo}): no se ha ejecutado. Antes pide la tarjeta con "
            f"solicitar_aprobacion nombrando {que} y espera el sí; si dice que no, no lo hagas.")}


__all__ = ["APROBACION", "GuardaIrreversible", "PROPIOS", "RegistroSinClasificar", "clase", "clasificar",
           "objetivos"]
