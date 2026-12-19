"""Inventario vivo de conexiones de la secre (C1 y C2 de
`docs/referencias/2026-12-05-memoria-y-conexiones/README.md`).

Antes, cuando una fuente se rompía, nadie se enteraba: la de Calendar de
`frentes` falló en todas las pasadas con `updatedMinTooLongAgo` y el unit
seguía acabando «con éxito». Aquí cada conexión tiene una fila en
`conexiones.json` (en la raíz de estado, o `$SECRE_CONEXIONES`)
con su último ok, su último error ya limpio de secretos, la clase del error,
desde cuándo falla, cuántas veces seguidas y un *circuit breaker*.

`anotar(nombre, ok, detalle)` es la única entrada. La llaman:

- `scripts/secre-conexiones sondear`, una sonda barata por conexión al día
  (`sonda=True`);
- los adaptadores de `scripts/secre-frentes.py` en cada lectura real.

Reglas:

- El breaker se abre con `UMBRAL_ABIERTO` fallos seguidos de la misma clase.
  Si la clase cambia, la cuenta vuelve a 1 (es otro problema) pero `desde`
  sigue marcando el principio de la racha de fallos.
- Un éxito de uso real cierra el breaker y lo pone todo a cero. Un éxito de
  la sonda también, salvo si el fallo es `nuestro`: la sonda prueba la
  conexión, no nuestra forma de usarla (Calendar contesta a la sonda y
  `frentes` sigue mandando un `updatedMin` viejo).
- El texto del error se guarda corto y sin nada que parezca una clave, un
  bearer, una cookie, un código o un correo (`limpiar`). La clase se calcula
  antes, sobre el texto entero.

Solo biblioteca estándar; no importa Hermes.

TODO: anotar también cada resultado de herramienta del plugin
(`plugin/lasecre`) y del MCP `secretaria` (las de los módulos, Todoist,
Gmail…). De momento solo lo alimentan la
sonda diaria y `secre-frentes`.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable, Iterator, Mapping

from lasecre import cuentas
from lasecre.util.fs import cerrojo, escribir_atomico
from lasecre.instancia import zona_local

TIPOS = ("oauth", "sesion_web", "daemon", "cli", "api")
CLASES = ("auth_caducada", "falta_permiso", "red", "limite", "nuestro", "desconocido")
UMBRAL_ABIERTO = 3
ESPERA_AVISO = timedelta(hours=1)
MAX_ERROR = 200
VERSION = 1
ARREGLO_NUESTRO = "arreglo nuestro"

# Las conexiones que usa la secre de verdad: tipo y cómo se arregla, en corto.
# Una fila de Gmail por alias de cuenta (`lasecre.cuentas`): gmail_<alias>.
CATALOGO: dict[str, tuple[str, str]] = {
    **{f"gmail_{a}": ("oauth", f"Reconecta Gmail (cuenta {a}) en Composio: `composio link gmail` en la caja.")
       for a in cuentas.alias()},
    "calendar": ("oauth", "Reconecta Google Calendar en Composio: `composio link googlecalendar`."),
    "todoist": ("oauth", "Reconecta Todoist en Composio: `composio link todoist`."),
    "whatsapp": ("daemon", "Si pide vincular: `scripts/secre-whatsapp-vincular`; si no contesta: "
                 "`systemctl --user restart secretaria-upc-whatsapp`."),
    "enlace_t3": ("daemon", "`systemctl --user restart secretaria-upc-enlaces`."),
    "cliproxy": ("daemon", "`systemctl --user status cli-proxy-api`; la clave es `CLIPROXY_API_KEY` "
                 "del .env del perfil."),
    "antigravity": ("daemon", "`systemctl --user restart secretaria-upc-antigravity`."),
    "bark": ("api", "Revisa el `bark.env` (BARK_URL y BARK_CIFRADO_CLAVE; `SECRETARIA_BARK_ENV`)."),
    "telegram": ("api", "Revisa `TELEGRAM_BOT_TOKEN` en el .env del perfil (lo da @BotFather)."),
}


def catalogo() -> dict[str, tuple[str, str]]:
    """`CATALOGO` más lo que declaran los módulos (`Modulo.inventario`)."""
    from lasecre import modulo

    return CATALOGO | {f[0]: (f[1], f[2]) for m in modulo.MODULOS.values() for f in m.inventario}


def _de_modulos(indice: int) -> dict:
    """El campo `indice` de las filas del inventario de los módulos que lo traen."""
    from lasecre import modulo

    return {f[0]: f[indice] for m in modulo.MODULOS.values() for f in m.inventario if len(f) > indice}


def tabla_para_persona() -> dict[str, tuple[str, str]]:
    """`PARA_PERSONA` más lo que traen los módulos (cuarto campo de `Modulo.inventario`)."""
    return PARA_PERSONA | _de_modulos(3)


def tabla_para_la_app() -> dict[str, tuple[str, str, str | None, str]]:
    """`PARA_LA_APP` más lo que traen los módulos (quinto campo de `Modulo.inventario`)."""
    return PARA_LA_APP | _de_modulos(4)


def ruta_inventario() -> Path:
    """`SECRE_CONEXIONES` o `conexiones.json` en la raíz de estado de la instancia."""
    from lasecre.rutas import raiz_estado_instancia

    return Path(os.environ.get("SECRE_CONEXIONES") or raiz_estado_instancia() / "conexiones.json")


# --- clasificar ---------------------------------------------------------------------

_I = re.IGNORECASE
# En orden: la primera que casa gana. Lo inequívocamente nuestro va antes que
# los códigos HTTP (el 410 de Calendar es nuestro); lo dudoso de nuestro
# (ilegible, 400) va después de auth y red, que pueden venir envueltos así.
_REGLAS: tuple[tuple[str, re.Pattern], ...] = (
    ("nuestro", re.compile(
        r"updatedMinTooLongAgo|fullSyncRequired|sync ?token|stale cursor|cursor (viejo|caducado)"
        r"|\b(KeyError|TypeError|AttributeError|IndexError|NameError|UnboundLocalError)\b"
        r"|JSONDecodeError|not JSON serializable")),
    ("limite", re.compile(
        r"\b429\b|rate.?limit|usage.?limit|quota|too many requests|RESOURCE_EXHAUSTED", _I)),
    ("auth_caducada", re.compile(
        r"invalid_grant|\b401\b|unauthori[sz]ed|\bexpired\b|\brevoked\b|invalidtoken|invalid token"
        r"|sesi[oó]n.?caducada|login required|reautorizar|sin_autorizar|caducada o revocada"
        r"|no (active )?connected account|not connected", _I)),
    ("falta_permiso", re.compile(
        r"\b403\b|forbidden|insufficient.{0,30}(scope|permission)|permission.?denied"
        r"|access.?denied|does not have permission", _I)),
    ("red", re.compile(
        r"timed? ?out|timeout|no respond|no responde|connection (refused|reset|aborted)"
        r"|ECONNREFUSED|ECONNRESET|name resolution|getaddrinfo|name or service not known|\bDNS\b"
        r"|network is unreachable|\bEOF\b|\b5\d\d\b|bad gateway|service unavailable"
        r"|internal server error|red_no_disponible|URLError|ConnectionError", _I)),
    ("nuestro", re.compile(
        r"ilegible|\bparse|parsing|bad request|\b400\b|invalid (value|argument|parameter)"
        r"|INVALID_ARGUMENT|ValueError|Traceback|respuesta_no_json", _I)),
)


def clasificar(texto: str) -> str:
    """La clase de un error, mirando el texto entero (antes de limpiarlo)."""
    for clase, patron in _REGLAS:
        if patron.search(texto or ""):
            return clase
    return "desconocido"


# --- limpiar ------------------------------------------------------------------------

_CLAVES = (r"access_token|refresh_token|id_token|client_secret|wstoken|api[_-]?key|apikey|token"
           r"|secret|password|passwd|pwd|code|key|sessionid|csrftoken|authorization|sig|signature")
_LIMPIEZA: tuple[tuple[re.Pattern, object], ...] = (
    (re.compile(r"\b(bearer|basic)\s+[\w.~+/=-]+", _I), r"\1 ***"),
    (re.compile(r"\b(set-)?cookie\s*[:=][^\n]*", _I), "cookie: ***"),
    (re.compile(rf"\b({_CLAVES})\b([\"']?\s*[:=]\s*[\"']?)([^\s\"'&;,}}]+)", _I),
     lambda m: m.group(0) if re.fullmatch(r"\d{1,3}", m.group(3)) else f"{m.group(1)}{m.group(2)}***"),
    (re.compile(r"\b(sk|pk|rk)_(live|test)_[\w*]+"), r"\1_\2_***"),
    (re.compile(r"\bya29\.[\w.-]+|\bAIza[\w-]{10,}|\bgh[pousr]_\w+|\bxox[abps]-[\w-]+"
                r"|\beyJ[\w-]+\.[\w-]+(\.[\w-]+)?"), "***"),
    (re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+"), "…@…"),
    (re.compile(r"\b(?=[\w-]*\d)(?=[\w-]*[A-Za-z])[\w-]{32,}"), "***"),
    (re.compile(r"(?<![\w.])\d{6,}(?!\w)"), "***"),
)
_CORREO_LIMPIEZA = _LIMPIEZA[5]


def tapar_secretos(texto: str) -> str:
    """Sin claves, bearers, cookies, tokens ni tiradas de 6+ cifras, con los
    correos y el formato como estaban. Lo usa `experto` para el contexto que
    sale hacia un modelo de la nube."""
    limpio = texto or ""
    for regla in _LIMPIEZA:
        if regla is not _CORREO_LIMPIEZA:
            limpio = regla[0].sub(regla[1], limpio)
    return limpio


def limpiar(texto: str) -> str:
    """Corto y sin secretos ni correos: lo que se puede enseñar en la web."""
    limpio = " ".join((texto or "").split())
    for patron, cambio in _LIMPIEZA:
        limpio = patron.sub(cambio, limpio)
    return limpio if len(limpio) <= MAX_ERROR else limpio[:MAX_ERROR - 1] + "…"


# --- fichero ------------------------------------------------------------------------


def leer(ruta: Path | None = None) -> dict[str, dict]:
    """`nombre -> entrada`. Sin fichero, o roto, vacío: nunca tumba a quien lee."""
    try:
        datos = json.loads((ruta or ruta_inventario()).read_text(encoding="utf-8"))
        filas = datos["conexiones"]
        return {n: e for n, e in filas.items() if isinstance(e, dict)} if isinstance(filas, dict) else {}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def _guardar(ruta: Path, filas: Mapping[str, dict]) -> None:
    escribir_atomico(ruta, json.dumps({"version": VERSION, "conexiones": dict(sorted(filas.items()))},
                                      ensure_ascii=False, indent=2) + "\n", fsync=True)


@contextlib.contextmanager
def _editar(ruta: Path | None) -> Iterator[dict[str, dict]]:
    ruta = ruta or ruta_inventario()
    with cerrojo(ruta.with_suffix(".lock")):
        filas = leer(ruta)
        yield filas
        _guardar(ruta, filas)


def _nueva(nombre: str, tipo: str | None) -> dict:
    tipo_catalogo, como = catalogo().get(nombre, (None, ""))
    return {"nombre": nombre, "tipo": tipo or tipo_catalogo, "ultimo_ok": None, "ultimo_error": None,
            "error": "", "clase_error": None, "desde": None, "fallos_seguidos": 0, "abierto": False,
            "avisado": None, "como_arreglar": como}


def _iso(momento: datetime | None) -> str:
    return (momento or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat(timespec="seconds")


# --- entradas -----------------------------------------------------------------------


def anotar(nombre: str, ok: bool, detalle: str = "", tipo: str | None = None, *,
           sonda: bool = False, ahora: datetime | None = None, ruta: Path | None = None) -> dict:
    """Anota un ok o un error de `nombre` y devuelve su entrada ya guardada."""
    cuando = _iso(ahora)
    with _editar(ruta) as filas:
        e = filas.get(nombre) or _nueva(nombre, tipo)
        if tipo:
            e["tipo"] = tipo
        if not e.get("como_arreglar"):
            e["como_arreglar"] = catalogo().get(nombre, (None, ""))[1]
        if ok:
            e["ultimo_ok"] = cuando
            if not (sonda and e.get("clase_error") == "nuestro"):
                e.update(error="", clase_error=None, desde=None, fallos_seguidos=0, abierto=False,
                         avisado=None)
        else:
            clase = clasificar(detalle)
            if e.get("clase_error") == clase:
                e["fallos_seguidos"] = int(e.get("fallos_seguidos") or 0) + 1
            else:
                e["fallos_seguidos"], e["avisado"] = 1, None
            e.update(ultimo_error=cuando, error=limpiar(detalle), clase_error=clase,
                     desde=e.get("desde") or cuando, abierto=e["fallos_seguidos"] >= UMBRAL_ABIERTO)
        filas[nombre] = e
        return dict(e)


def registrar(nombre: str, tipo: str | None = None, *, ruta: Path | None = None) -> dict:
    """Crea la fila sin estado si no existe (conexiones sin sonda)."""
    with _editar(ruta) as filas:
        e = filas.setdefault(nombre, _nueva(nombre, tipo))
        return dict(e)


def marcar_avisado(nombre: str, *, ahora: datetime | None = None, ruta: Path | None = None) -> None:
    """Se avisó a la persona de esta racha: no se repite hasta que cambie de clase o se arregle."""
    with _editar(ruta) as filas:
        if nombre in filas:
            filas[nombre]["avisado"] = _iso(ahora)


# --- qué hacer ----------------------------------------------------------------------


# Cómo se lo dice la secre a la persona: el nombre que usa y qué tiene que hacer, sin comandos.
PARA_PERSONA: dict[str, tuple[str, str]] = {
    **{f"gmail_{a}": (f"Gmail (cuenta {cuentas.etiqueta(a)})",
                      "Es volver a iniciar sesión con esa cuenta desde la caja.") for a in cuentas.alias()},
    "calendar": ("Google Calendar", "Es volver a iniciar sesión con Google desde la caja."),
    "todoist": ("Todoist", "Es volver a iniciar sesión en Todoist desde la caja."),
    "whatsapp": ("WhatsApp", "Puede que haya que volver a vincularlo con el móvil."),
}


# --- para la app ---------------------------------------------------------------------

# Lo que pinta la app (`GET /api/conexiones`, R8): nombre que ve la persona, servicio
# estable (elige el logo), cuenta para distinguir dos del mismo servicio y clase:
# `app` lleva logo de marca; `servicio` y `mcp` son lo nuestro y van con icono.
CLASES_APP = ("app", "servicio", "mcp")
PARA_LA_APP: dict[str, tuple[str, str, str | None, str]] = {
    **{f"gmail_{a}": ("Gmail", "gmail", cuentas.etiqueta(a), "app") for a in cuentas.alias()},
    "calendar": ("Google Calendar", "google_calendar", None, "app"),
    "todoist": ("Todoist", "todoist", None, "app"),
    "whatsapp": ("WhatsApp", "whatsapp", None, "app"),
    "telegram": ("Telegram", "telegram", None, "app"),
    "enlace_t3": ("Enlace con el móvil", "enlace", None, "servicio"),
    "cliproxy": ("Proxy de modelos", "proxy_modelos", None, "servicio"),
    "antigravity": ("Antigravity", "antigravity", None, "servicio"),
    "bark": ("Avisos push", "bark", None, "servicio"),
}

# El estado en palabras para la persona, y si le toca hacer algo. `accion` es para el modelo.
# Una línea que dice de quién es el problema y qué pasa; `{desde}` es «desde hoy» o
# «desde el martes 8 de diciembre» (o nada si no se sabe).
MENSAJE_APP: dict[str | None, tuple[str, bool]] = {
    "auth_caducada": ("Hay que volver a iniciar sesión", True),
    "falta_permiso": ("Falta un permiso por dar", True),
    "red": ("No responde ahora; se reintenta sola", False),
    "limite": ("No responde ahora; se reintenta sola", False),
    "nuestro": ("Tu cuenta está bien; la secre no lee los cambios {desde}", False),
    "desconocido": ("Falla {desde}; aún no se sabe por qué", False),
}
# La hoja: una o dos frases más y qué se puede hacer. `{nombre}` es el nombre visible.
DETALLE_APP: dict[str, str] = {
    "auth_caducada": "{nombre} dejó de dar acceso a la secre {desde}. Vuelve a conectarla para que siga leyendo.",
    "falta_permiso": "{nombre} no deja a la secre hacer algo que necesita. Vuelve a conectarla y acepta todos los permisos.",
    "red": "Falla {desde} por la red o porque el servicio no contesta. No tienes que hacer nada.",
    "limite": "El servicio pide esperar {desde} por exceso de uso. No tienes que hacer nada.",
    "nuestro": "El fallo es de la secre al leer, no de tu cuenta: no hace falta volver a iniciar sesión. "
               "Se corrige en tu ordenador.",
    "desconocido": "Puede ser de la cuenta o de la secre. Pruébala ahora; si sigue, pídele a la secre que lo mire contigo.",
}
# Las que se vuelven a conectar desde la app (Composio): id del inventario → toolkit y alias.
CONECTAR_APP: dict[str, tuple[str, str | None]] = {
    **{f"gmail_{a}": ("gmail", a) for a in cuentas.alias()},
    "calendar": ("googlecalendar", cuentas.por_defecto()),
    "todoist": ("todoist", None),
}
# Sin un ok en este tiempo, la fila dice «Sin datos desde…» (la sonda pasa una vez al día).
SIN_DATOS = timedelta(hours=48)
MADRID = zona_local().key
DIAS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")
MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre",
         "octubre", "noviembre", "diciembre")


def _madrid(momento: datetime) -> datetime:
    from zoneinfo import ZoneInfo

    if momento.tzinfo is None:
        momento = momento.replace(tzinfo=timezone.utc)
    return momento.astimezone(ZoneInfo(MADRID))


def fecha_entera(momento: datetime) -> str:
    """«el martes 8 de diciembre»: nunca «mar» ni «8 dic»."""
    d = _madrid(momento)
    return f"el {DIAS[d.weekday()]} {d.day} de {MESES[d.month - 1]}"


def desde_cuando(momento: datetime | None, ahora: datetime) -> str:
    """«desde hoy», «desde ayer» o «desde el martes 8 de diciembre»; «» si no se sabe."""
    if momento is None:
        return ""
    dias = (_madrid(ahora).date() - _madrid(momento).date()).days
    if dias <= 0:
        return "desde hoy"
    if dias == 1:
        return "desde ayer"
    return f"desde {fecha_entera(momento)}"


def _rellenar(plantilla: str, **campos: str) -> str:
    texto = plantilla.format(**campos)
    return " ".join(texto.replace(" ;", ";").replace(" .", ".").split())


def para_la_app(entrada: Mapping, ahora: datetime | None = None) -> dict:
    """Los campos que la app pinta de una entrada del inventario. Sin comandos ni ids.

    `detalle` va en la hoja; `conectar` es el toolkit de Composio si se vuelve a
    conectar desde la app (`POST /api/conexiones/<nombre>/conectar`); `vieja`, si
    lleva más de `SIN_DATOS` sin un ok aunque no haya error."""
    ahora = ahora or datetime.now(timezone.utc)
    nombre = str(entrada.get("nombre") or "")
    visible, servicio, cuenta, clase = tabla_para_la_app().get(
        nombre, (nombre.replace("_", " ").strip().capitalize() or "Conexión", nombre, None, "servicio"))
    clase_error = entrada.get("clase_error")
    ultimo_ok = _fecha(entrada.get("ultimo_ok"))
    vieja = False
    if clase_error:
        plantilla, necesita = MENSAJE_APP.get(clase_error, MENSAJE_APP["desconocido"])
        desde = desde_cuando(_fecha(entrada.get("desde")), ahora)
        mensaje = _rellenar(plantilla, desde=desde)
        detalle = _rellenar(DETALLE_APP.get(clase_error, DETALLE_APP["desconocido"]), desde=desde,
                            nombre=visible)
    elif ultimo_ok is None:
        mensaje, necesita, detalle = "Sin datos aún", False, "La secre todavía no la ha usado. Pruébala para comprobarla."
    elif ahora - ultimo_ok > SIN_DATOS:
        vieja, necesita = True, False
        mensaje = f"Sin datos desde {fecha_entera(ultimo_ok)}"
        detalle = "No ha fallado, pero hace días que nadie la comprueba. Pruébala ahora."
    else:
        mensaje, necesita, detalle = "Conectada", False, ""
    conectar = CONECTAR_APP.get(nombre, (None, None))[0]
    return {"nombre_visible": visible, "servicio": servicio, "cuenta": cuenta, "clase": clase,
            "mensaje": mensaje, "necesita_accion": necesita, "detalle": detalle, "conectar": conectar,
            "vieja": vieja}


def accion(entrada: Mapping) -> str:
    """Qué hacer con una entrada, según la clase de su error (C2)."""
    clase, nombre = entrada.get("clase_error"), entrada.get("nombre", "?")
    como = entrada.get("como_arreglar") or ""
    if not clase:
        return "nada"
    # A la persona se le dice en palabras qué hacer. El comando (`como_arreglar`) es
    # para la web y la terminal: el modelo lo recitaba en el buenos días.
    legible, que_hacer = tabla_para_persona().get(nombre, (nombre, ""))
    if clase == "auth_caducada":
        return f"Pedir a la persona que vuelva a conectar {legible}. {que_hacer}".strip()
    if clase == "falta_permiso":
        return f"Pedir a la persona el permiso que falta en {legible}. {que_hacer}".strip()
    if clase in ("red", "limite"):
        return "Reintentar en silencio."
    if clase == "nuestro":
        return ARREGLO_NUESTRO
    return "Mirar el error antes de decir nada a la persona."


def _fecha(texto: str | None) -> datetime | None:
    try:
        return datetime.fromisoformat(texto) if texto else None
    except ValueError:
        return None


def pendientes_de_aviso(inventario: Mapping[str, Mapping] | Iterable[Mapping],
                        ahora: datetime) -> list[dict]:
    """Lo que merece una línea en el buenos días (C3) y aún no se ha avisado:
    breaker abierto, o permiso caducado o que falta desde hace más de una hora."""
    filas = inventario.values() if isinstance(inventario, Mapping) else inventario
    pendientes = []
    for e in filas:
        if e.get("avisado") or not e.get("clase_error"):
            continue
        desde = _fecha(e.get("desde"))
        vieja = (e.get("clase_error") in ("auth_caducada", "falta_permiso")
                 and desde is not None and ahora - desde >= ESPERA_AVISO)
        if e.get("abierto") or vieja:
            pendientes.append(dict(e))
    return sorted(pendientes, key=lambda e: e.get("nombre", ""))


def resumen(ruta: Path | None = None) -> list[dict]:
    """Lista lista para JSON, lo roto primero: la lee la web."""
    filas = [{**e, "accion": accion(e)} for e in leer(ruta).values()]
    return sorted(filas, key=lambda e: (not e.get("abierto"), not e.get("clase_error"), e.get("nombre", "")))
