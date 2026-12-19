"""Añadir y volver a conectar cuentas desde la app (Conexiones, Naru v2 §4 y P4).

El catálogo (`GET /api/conexiones/disponibles`) junta todo lo que Composio sabe
conectar (cacheado en disco un día, `catalogo_composio`) con lo propio de la
secre (las de los módulos, WhatsApp, Telegram, T3 Code y «Tu ordenador»).
Si está conectada lo dice Composio en vivo (`estado_cuentas`), no el inventario:
el inventario mide si Naru lee bien, no si la cuenta existe. Las sugeridas
salen de los remitentes frecuentes del correo que ya indexa la secre
(`sugeridas`). La palabra «MCP» no llega nunca a la app: todo son apps.

Tras volver del permiso, `esperar_activa` sondea Composio de forma acotada
hasta que la cuenta pasa de INITIATED a ACTIVE.

Dos caminos para el enlace de consentimiento (`redirect_url`):

- Instancia nueva (`instancia.toml`): la clave del perfil (`COMPOSIO_API_KEY`)
  y `setup._enlace_conexion`.
- La caja de antes (legado): la configuración de la CLI de Composio
  (`ClienteHTTP.desde_config()`, clave de usuario + org + proyecto). Volver a
  conectar una cuenta con alias (`lasecre.cuentas`) usa
  `POST /api/v3.1/connected_accounts/{id}/refresh`: la cuenta conserva id y
  alias, que es lo que buscan `frentes` y las herramientas. Una cuenta nueva
  usa `POST /api/v3.1/connected_accounts/link` con el `auth_config` que ya
  usan sus cuentas de ese toolkit (o el gestionado por Composio que exista);
  en legado nunca se crea un auth config.

La URL y los cuerpos no van nunca al log. Solo biblioteca estándar.
"""

from __future__ import annotations

import json
import re
import time
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping
from urllib.parse import quote, urlsplit

from lasecre import cuentas
from lasecre.composio import ComposioError


class NoSePuede(Exception):
    """No se puede desde la app: el texto es para la persona (409)."""


# toolkit → (nombre, servicio del logo, para qué la usa Naru, se puede tener más de una, ids del inventario)
APPS: dict[str, tuple[str, str, str, bool, tuple[str, ...]]] = {
    "gmail": ("Gmail", "gmail", "Lee tu correo para avisarte de lo que te piden y de los plazos.", True,
              (*(f"gmail_{a}" for a in cuentas.alias()), "gmail")),
    "googlecalendar": ("Google Calendar", "google_calendar", "Mira tu agenda para avisarte de citas y choques.",
                       False, ("calendar", "google calendar")),
    "todoist": ("Todoist", "todoist", "Lee y apunta tus tareas para recordarte lo pendiente.", False,
                ("todoist",)),
}

# Lo que se configura en el ordenador: (id, nombre, servicio, para qué, cómo).
EN_EL_ORDENADOR: tuple[tuple[str, str, str, str, str], ...] = (
    ("whatsapp", "WhatsApp", "whatsapp", "Lee tus chats para no perder lo que te piden.",
     "Se vincula con un código QR desde tu ordenador."),
    ("telegram", "Telegram", "telegram", "Es por donde la secre te escribe y te pide permiso.",
     "Se configura en tu ordenador con un bot propio."),
    ("mcp", "Herramientas (MCP)", "mcp", "Le dan a la secre acceso a otros programas, como T3 Code.",
     "Se instalan en tu ordenador."),
)

# Adónde vuelve el navegador tras dar permiso: solo el esquema de la app (o Expo Go).
VOLVER = re.compile(r"^(secre|exp)://[A-Za-z0-9._:/-]{0,120}$")


def disponibles(filas: list[Mapping], desde_la_app: bool) -> list[dict]:
    """`GET /api/conexiones/disponibles`: el catálogo con `conectada` según el inventario."""
    buenas = {str(f.get("nombre") or "").lower() for f in filas if f.get("ok")}
    lista = []
    for app, (nombre, servicio, para, varias, ids) in APPS.items():
        conectada = any(i in buenas for i in ids)
        lista.append({"id": app, "nombre": nombre, "servicio": servicio, "para": para, "conectada": conectada,
                      "desde_la_app": desde_la_app and (varias or not conectada), "varias": varias,
                      "como": "" if desde_la_app else "Se conecta desde tu ordenador."})
    de_modulos = tuple((i, n, sv, pa, co) for i, n, sv, _cat, pa, co, _ids in propias()[len(PROPIAS):])
    for id_, nombre, servicio, para, como in EN_EL_ORDENADOR + de_modulos:
        lista.append({"id": id_, "nombre": nombre, "servicio": servicio, "para": para,
                      "conectada": any(n.startswith(id_) for n in buenas) or (id_ == "mcp" and "t3_mcp" in buenas),
                      "desde_la_app": False, "varias": False, "como": como})
    return lista


def volver_valido(volver: Any) -> str | None:
    if volver is None or volver == "":
        return None
    if not isinstance(volver, str) or not VOLVER.match(volver):
        raise ValueError("«volver» no es una dirección de la app")
    return volver


# --- legado: la CLI de Composio --------------------------------------------------------


def _toolkit(c: Mapping) -> str:
    return str((c.get("toolkit") or {}).get("slug") or "")


def enlace_legado(cliente, app: str, alias: str | None = None, volver: str | None = None) -> str:
    """El enlace de consentimiento con la configuración de la CLI (solo la URL)."""
    return enlace_legado_cuenta(cliente, app, alias, volver)[0]


def enlace_legado_cuenta(cliente, app: str, alias: str | None = None, volver: str | None = None, *,
                         crear_gestionado: bool = False) -> tuple[str, str | None]:
    """(enlace de consentimiento, id de la cuenta que queda INITIATED) con la configuración
    de la CLI. Lanza `NoSePuede` o `ComposioError`.

    Solo crea un auth config con `crear_gestionado` (una app del catálogo cuyo OAuth
    gestiona Composio) y si el proyecto no tiene ninguno de ese toolkit: es el de
    Composio, sin claves nuestras, el mismo que crea `composio link`."""
    from lasecre import composio as cmp

    if app not in APPS and not crear_gestionado:
        raise NoSePuede("Esa aplicación no se conecta desde aquí")
    nombre = APPS[app][0] if app in APPS else app
    timeout = cliente.timeout_s
    try:
        cuentas = [c for c in cliente._leer_cuentas(timeout) if _toolkit(c) == app]
    except cmp._NoAutorizado:
        raise NoSePuede("La sesión de Composio de tu ordenador ya no vale; hay que renovarla allí") from None
    except cmp._SinRed:
        raise ComposioError("Composio no responde") from None
    if alias:
        mias = [c for c in cuentas if cliente._es(c, alias)]
        if mias:
            cuerpo = {"redirect_url": volver} if volver else {}
            estado, datos, _ = cliente._peticion(
                "POST", f"/api/v3.1/connected_accounts/{quote(str(mias[0]['id']), safe='')}/refresh",
                cuerpo, repetible=False, timeout=timeout)
            url = datos.get("redirect_url") if isinstance(datos, dict) else None
            if estado in (200, 201) and url:
                return url, str(datos.get("id") or mias[0]["id"])
            raise ComposioError(f"Composio no dio el enlace para volver a conectar (HTTP {estado})")
    activas = sorted(cuentas, key=lambda c: c.get("status") != "ACTIVE")
    configs = [str((c.get("auth_config") or {}).get("id") or "") for c in activas]
    id_config = next((i for i in configs if i), None)
    usuario = next((c.get("user_id") for c in activas if c.get("user_id")), None)
    if not id_config:
        estado, datos, _ = cliente._peticion(
            "GET", f"/api/v3.1/auth_configs?toolkit_slug={quote(app)}&is_composio_managed=true", timeout=timeout)
        if estado == 200 and isinstance(datos, dict):
            id_config = next((c["id"] for c in datos.get("items") or [] if isinstance(c, dict) and c.get("id")
                              and c.get("status", "ENABLED") == "ENABLED"), None)
    if not id_config and crear_gestionado:
        estado, datos, _ = cliente._peticion(
            "POST", "/api/v3/auth_configs",
            {"toolkit": {"slug": app}, "auth_config": {"type": "use_composio_managed_auth"}},
            repetible=False, timeout=timeout)
        if estado in (200, 201) and isinstance(datos, dict):
            id_config = (datos.get("auth_config") or {}).get("id") or datos.get("id")
    if not id_config:
        raise NoSePuede(f"{nombre} aún no está preparada en Composio; se prepara desde tu ordenador")
    cuerpo = {"auth_config_id": id_config, "user_id": usuario or cliente._usuario(timeout)}
    if alias:
        cuerpo["alias"] = alias
    if volver:
        cuerpo["callback_url"] = volver
    estado, datos, _ = cliente._peticion("POST", "/api/v3.1/connected_accounts/link", cuerpo,
                                         repetible=False, timeout=timeout)
    url = datos.get("redirect_url") if isinstance(datos, dict) else None
    if estado in (200, 201) and url:
        cuenta = datos.get("connected_account_id") or datos.get("id")
        return url, str(cuenta) if cuenta else None
    raise ComposioError(f"Composio no dio el enlace (HTTP {estado})")


# --- el catálogo completo (P4) -----------------------------------------------------------

CACHE_CATALOGO = timedelta(days=1)
POR_PAGINA = 50
MAX_POR_PAGINA = 200
MAX_SUGERIDAS = 6
# Una app se sugiere con al menos 2 correos a la semana en las últimas 4 semanas.
VENTANA_SUGERIDAS = timedelta(days=28)
MIN_CORREOS = 8
ESPERA_ACTIVA_S = 20.0
PASO_ESPERA_S = 1.5
NO_SE_LISTAN = {"composio"}
# Lo que Composio conecta con su propia app de OAuth: se abre el permiso y ya.
_OAUTH = {"OAUTH2", "OAUTH1", "DCR_OAUTH"}
_CLAVE = {"API_KEY", "BEARER_TOKEN", "BASIC", "BASIC_WITH_JWT"}
CATEGORIAS = {
    "email": "Correo", "productivity": "Productividad", "documents": "Documentos",
    "project management": "Proyectos", "team collaboration": "Equipo", "calendar": "Calendario",
    "scheduling": "Calendario", "social media": "Redes sociales", "social": "Redes sociales",
    "communication": "Mensajería", "messaging": "Mensajería", "developer tools": "Programación",
    "model context protocol": "Programación", "ai agents": "Inteligencia artificial",
    "artificial intelligence": "Inteligencia artificial", "ai content generation": "Inteligencia artificial",
    "ai web scraping": "Inteligencia artificial", "analytics": "Analítica",
    "business intelligence": "Analítica", "marketing": "Marketing", "marketing automation": "Marketing",
    "crm": "Ventas", "sales & crm": "Ventas", "contact management": "Contactos", "ecommerce": "Tiendas",
    "accounting": "Finanzas", "finance": "Finanzas", "payments": "Finanzas",
    "images & design": "Diseño", "design": "Diseño", "video & audio": "Vídeo y audio",
    "entertainment": "Ocio", "music": "Ocio", "customer support": "Atención al cliente",
    "forms & surveys": "Formularios", "security & identity tools": "Seguridad",
    "file management & storage": "Archivos", "storage": "Archivos", "education": "Universidad",
    "health": "Salud", "health & fitness": "Salud", "notes": "Documentos", "task management": "Tareas",
}

# Lo propio de la secre: (id, nombre, servicio, categoría, para qué, cómo se configura, ids del inventario).
PROPIAS: tuple[tuple[str, str, str, str, str, str, tuple[str, ...]], ...] = (
    ("whatsapp", "WhatsApp", "whatsapp", "Mensajería", "Lee tus chats para no perder lo que te piden.",
     "Se vincula con un código QR desde tu ordenador.", ("whatsapp",)),
    ("telegram", "Telegram", "telegram", "Mensajería", "Es por donde la secre te escribe y te pide permiso.",
     "Se configura en tu ordenador con un bot propio.", ("telegram",)),
    ("ordenador", "Tu ordenador", "ordenador", "Tu ordenador",
     "Es donde vive la secre: guarda tus sesiones, lee por ti y te manda los avisos.",
     "Se configura en tu ordenador.", ("enlace_t3", "cliproxy", "antigravity", "bark")),
)


def sin_acentos(texto: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", texto or "") if unicodedata.category(c) != "Mn").lower()


def dominio_base(host: str) -> str:
    """`mail.notion.so` → `notion.so`; `bbc.co.uk` → `bbc.co.uk`."""
    partes = [p for p in (host or "").lower().strip(".").split(".") if p]
    if len(partes) < 2:
        return ""
    if len(partes) >= 3 and len(partes[-1]) == 2 and partes[-2] in {"co", "com", "org", "net", "gob", "ac", "edu"}:
        return ".".join(partes[-3:])
    return ".".join(partes[-2:])


def _auth(t: Mapping) -> str:
    esquemas = {str(e).upper() for e in t.get("auth_schemes") or []}
    gestionados = {str(e).upper() for e in t.get("composio_managed_auth_schemes") or []}
    if t.get("no_auth") or esquemas == {"NO_AUTH"}:
        return "sin_cuenta"
    if gestionados & _OAUTH:
        return "oauth"
    if esquemas & _CLAVE:
        return "clave"
    return "ordenador"


def compactar_catalogo(toolkits: Iterable[Mapping]) -> list[dict]:
    """De `GET /api/v3/toolkits` a lo que pinta la app, en el orden de uso de Composio."""
    lista = []
    for rango, t in enumerate(toolkits):
        slug = str(t.get("slug") or "")
        if not re.fullmatch(r"[a-z0-9_]{1,40}", slug) or slug in NO_SE_LISTAN or t.get("is_local_toolkit"):
            continue
        meta = t.get("meta") or {}
        cats = [str(c.get("name") or c.get("id") or "").lower() for c in meta.get("categories") or []
                if isinstance(c, dict)]
        categoria = next((CATEGORIAS[c] for c in cats if c in CATEGORIAS), "Otras")
        logo = meta.get("logo")
        lista.append({"id": slug, "nombre": str(t.get("name") or slug),
                      "logo": logo if isinstance(logo, str) and logo.startswith("https://") else None,
                      "categoria": categoria, "auth": _auth(t),
                      "dominio": dominio_base(urlsplit(str(meta.get("app_url") or "")).hostname or ""),
                      "descripcion": str(meta.get("description") or "")[:200], "rango": rango})
    return lista


def bajar_toolkits(peticion: Callable, paginas: int = 10) -> list[dict]:
    """Todos los toolkits de Composio, por páginas de 1000 y por uso."""
    items, cursor = [], None
    for _ in range(paginas):
        ruta = "/api/v3/toolkits?limit=1000&sort_by=usage" + (
            f"&cursor={quote(str(cursor), safe='')}" if cursor else "")
        estado, datos, _ = peticion("GET", ruta, timeout=60)
        if estado != 200 or not isinstance(datos, dict) or not isinstance(datos.get("items"), list):
            raise ComposioError(f"Composio no devolvió el catálogo (HTTP {estado})")
        items += [i for i in datos["items"] if isinstance(i, dict)]
        cursor = datos.get("next_cursor")
        if not cursor:
            break
    return items


def leer_catalogo(ruta: Path, ahora: datetime | None = None,
                  ttl: timedelta = CACHE_CATALOGO) -> tuple[list[dict] | None, bool]:
    """`(catálogo guardado o None, si tiene menos de ttl)`. Sin red."""
    ahora = ahora or datetime.now(timezone.utc)
    try:
        datos = json.loads(Path(ruta).read_text(encoding="utf-8"))
        previo = datos["toolkits"] if isinstance(datos.get("toolkits"), list) else None
        return previo, previo is not None and ahora - datetime.fromisoformat(datos["en"]) < ttl
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None, False


def guardar_catalogo(ruta: Path, lista: list[dict], ahora: datetime | None = None) -> None:
    from lasecre.util.fs import escribir_atomico

    ahora = ahora or datetime.now(timezone.utc)
    Path(ruta).parent.mkdir(parents=True, exist_ok=True)
    escribir_atomico(Path(ruta), json.dumps({"en": ahora.isoformat(), "toolkits": lista}, ensure_ascii=False))


def catalogo_composio(bajar: Callable[[], list], ruta: Path, ahora: datetime | None = None,
                      ttl: timedelta = CACHE_CATALOGO) -> list[dict]:
    """El catálogo compacto, de la caché si tiene menos de `ttl`. Sin red, la caché vieja; sin nada, []."""
    ahora = ahora or datetime.now(timezone.utc)
    previo, fresco = leer_catalogo(ruta, ahora, ttl)
    if fresco:
        return previo
    try:
        lista = compactar_catalogo(bajar())
    except Exception:  # noqa: BLE001 — sin Composio, lo que hubiera
        return previo or []
    guardar_catalogo(ruta, lista, ahora)
    return lista


def estado_cuentas(cuentas: Iterable[Mapping]) -> dict[str, dict]:
    """toolkit → cuántas cuentas ACTIVE y cuántas a medio conectar (INITIATED)."""
    estado: dict[str, dict] = {}
    for c in cuentas:
        tk = _toolkit(c)
        if not tk:
            continue
        e = estado.setdefault(tk, {"activas": 0, "pendientes": 0})
        if c.get("is_disabled"):
            continue
        if c.get("status") == "ACTIVE":
            e["activas"] += 1
        elif c.get("status") in ("INITIATED", "INITIALIZING"):
            e["pendientes"] += 1
    return estado


def esperar_activa(leer: Callable[[], list], toolkit: str, *, cuenta: str | None = None,
                   antes: Iterable[str] = (), plazo_s: float | None = None, paso_s: float | None = None,
                   dormir: Callable[[float], None] | None = None,
                   reloj: Callable[[], float] | None = None) -> str:
    """Sondea Composio hasta que la cuenta queda ACTIVE, como mucho `plazo_s`.

    Con `cuenta` (el id que dio el enlace), mira esa; sin ella, si hay una ACTIVE
    de `toolkit` que no estaba en `antes`. Devuelve `activa`, `pendiente`
    (sigue INITIATED al acabar el plazo), `fallida` (FAILED/EXPIRED) o `ninguna`."""
    plazo_s = ESPERA_ACTIVA_S if plazo_s is None else plazo_s
    paso_s = PASO_ESPERA_S if paso_s is None else paso_s
    dormir = time.sleep if dormir is None else dormir
    reloj = time.monotonic if reloj is None else reloj
    antes = set(antes)
    fin = reloj() + plazo_s
    ultimo = "ninguna"
    while True:
        try:
            del_toolkit = [c for c in leer() if _toolkit(c) == toolkit and not c.get("is_disabled")]
        except Exception:  # noqa: BLE001 — un fallo de red no corta la espera
            del_toolkit = []
        if cuenta:
            esa = [c for c in del_toolkit if str(c.get("id")) == cuenta]
        else:
            esa = [c for c in del_toolkit if str(c.get("id")) not in antes]
        estados = {c.get("status") for c in esa}
        if "ACTIVE" in estados:
            return "activa"
        if estados & {"INITIATED", "INITIALIZING"}:
            ultimo = "pendiente"
        elif estados & {"FAILED", "EXPIRED", "INACTIVE"}:
            ultimo = "fallida"
            if cuenta:
                return ultimo
        if reloj() + paso_s > fin:
            return ultimo
        dormir(paso_s)


def propias() -> tuple[tuple[str, str, str, str, str, str, tuple[str, ...]], ...]:
    """`PROPIAS` más las filas que traen los módulos instalados (`Modulo.conexiones`)."""
    from lasecre import modulo

    return PROPIAS + tuple(f for m in modulo.MODULOS.values() for f in m.conexiones)


def _para(app: str, nombre: str) -> str:
    return APPS[app][2] if app in APPS else f"La secre podrá usar {nombre} por ti cuando se lo pidas."


_COMO = {"clave": "Se conecta con una clave de la app. De momento, la secre te guía desde tu ordenador.",
         "sin_cuenta": "No hace falta cuenta: la secre ya puede usarla.",
         "ordenador": "Necesita una configuración propia en tu ordenador. La secre te guía."}


def catalogo(toolkits: list[Mapping], cuentas: Mapping[str, Mapping], filas: list[Mapping],
             sugeridas_: Mapping[str, str], desde_la_app: bool) -> list[dict]:
    """Lo propio y todo Composio, con `conectada` en vivo, `sugerida` y si se conecta desde la app.

    Lo propio está conectado si su fila del inventario está bien o solo falla por
    nuestra culpa (`nuestro`: la cuenta está bien)."""
    buenas = {str(f.get("nombre") or "").lower() for f in filas
              if f.get("ok") or f.get("clase_error") == "nuestro"}
    lista = []
    for id_, nombre, servicio, categoria, para, como, ids in propias():
        conectada = any(i in buenas for i in ids)
        lista.append({"id": id_, "nombre": nombre, "servicio": servicio, "categoria": categoria, "logo": None,
                      "auth": "ordenador", "para": para, "conectada": conectada, "cuentas": int(conectada),
                      "desde_la_app": False, "varias": False, "propia": True, "como": "" if conectada else como,
                      "sugerida": {"motivo": sugeridas_[id_]} if id_ in sugeridas_ and not conectada else None,
                      "rango": -1})
    for t in toolkits:
        app = str(t["id"])
        nombre = str(t.get("nombre") or app)
        activas = int((cuentas.get(app) or {}).get("activas") or 0)
        auth = str(t.get("auth") or "ordenador")
        conectada = activas > 0
        desde_app = desde_la_app and auth == "oauth"
        if desde_app or conectada:
            como = ""
        else:
            como = _COMO.get(auth, "") if desde_la_app else "Se conecta desde tu ordenador."
        lista.append({"id": app, "nombre": nombre, "servicio": APPS[app][1] if app in APPS else app,
                      "categoria": t.get("categoria") or "Otras", "logo": t.get("logo"), "auth": auth,
                      "para": _para(app, nombre), "conectada": conectada, "cuentas": activas,
                      "desde_la_app": desde_app, "varias": APPS[app][3] if app in APPS else False,
                      "propia": False, "como": como,
                      "sugerida": {"motivo": sugeridas_[app]} if app in sugeridas_ and not conectada else None,
                      "rango": int(t.get("rango") or 0)})
    return lista


def buscar(lista: list[Mapping], q: str = "", pagina: int = 1, por_pagina: int = POR_PAGINA) -> dict:
    """Filtra por nombre, id o categoría (sin acentos) y pagina. Sin búsqueda: conectadas,
    sugeridas, lo propio y el resto por uso; con búsqueda, lo que empieza así primero."""
    q = sin_acentos(q).strip()
    por_pagina = max(1, min(int(por_pagina or POR_PAGINA), MAX_POR_PAGINA))
    pagina = max(1, int(pagina or 1))
    hallados = [d for d in lista
                if not q or any(q in sin_acentos(str(d.get(k) or "")) for k in ("nombre", "id", "categoria"))]
    if q:
        hallados.sort(key=lambda d: (not d.get("conectada"),
                                     not any(p.startswith(q) for p in sin_acentos(str(d["nombre"])).split()),
                                     d.get("rango", 0)))
    else:
        hallados.sort(key=lambda d: (not d.get("conectada"), not d.get("sugerida"), not d.get("propia"),
                                     d.get("rango", 0)))
    inicio = (pagina - 1) * por_pagina
    trozo = hallados[inicio:inicio + por_pagina]
    return {"disponibles": [{k: v for k, v in d.items() if k != "rango"} for d in trozo],
            "total": len(hallados), "pagina": pagina, "por_pagina": por_pagina,
            "siguiente": pagina + 1 if inicio + por_pagina < len(hallados) else None}


# --- sugeridas ----------------------------------------------------------------------------


def remitentes(hilos: Iterable[Mapping]) -> list[tuple[str, datetime]]:
    """(dominio base del remitente, fecha) de los correos indexados; sin fecha o sin dominio, fuera."""
    salida = []
    for h in hilos:
        m = re.search(r"@([\w.-]+)", str(h.get("de") or ""))
        try:
            fecha = datetime.fromisoformat(str(h.get("fecha")))
        except ValueError:
            continue
        if fecha.tzinfo is None:
            fecha = fecha.replace(tzinfo=timezone.utc)
        dominio = dominio_base(m.group(1)) if m else ""
        if dominio:
            salida.append((dominio, fecha))
    return salida


def sugeridas(remitentes_: Iterable[tuple[str, datetime]], catalogo_: Iterable[Mapping], conectadas: set[str],
              ahora: datetime, ventana: timedelta = VENTANA_SUGERIDAS) -> dict[str, str]:
    """id → motivo («Te llegan 5 correos de Notion a la semana.»), las más frecuentes primero.

    Solo cuenta un dominio que es de una sola app del catálogo: `google.com` es de
    Gmail, Calendar, Drive… y no se adivina cuál."""
    por_dominio: dict[str, list[Mapping]] = {}
    for t in catalogo_:
        if t.get("dominio"):
            por_dominio.setdefault(str(t["dominio"]), []).append(t)
    cuenta: dict[str, int] = {}
    for dominio, fecha in remitentes_:
        if ahora - ventana <= fecha <= ahora + timedelta(days=1):
            cuenta[dominio] = cuenta.get(dominio, 0) + 1
    semanas = ventana / timedelta(days=7)
    salida: dict[str, str] = {}
    for dominio, n in sorted(cuenta.items(), key=lambda x: (-x[1], x[0])):
        apps = por_dominio.get(dominio) or []
        if len(apps) > 1:  # linkedin.com es de LinkedIn y de LinkedIn Ads: la que se llama como el dominio
            apps = [a for a in apps if a["id"] == dominio.split(".")[0]]
        if n < MIN_CORREOS or len(apps) != 1 or apps[0]["id"] in conectadas:
            continue
        app = apps[0]
        if app.get("auth") not in (None, "oauth"):  # solo lo que se conecta desde la app
            continue
        salida[str(app["id"])] = f"Te llegan {max(1, round(n / semanas))} correos de {app['nombre']} a la semana."
        if len(salida) >= MAX_SUGERIDAS:
            break
    return salida
