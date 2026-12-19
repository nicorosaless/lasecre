"""`instancia.toml`: la configuración de una instancia que una persona puede leer.

Vive en la raíz de estado (`Rutas().raiz_estado / "instancia.toml"`), 0600. No
lleva secretos: las claves van al `.env` del perfil de Hermes.

Sin fichero, la instancia es la caja de la persona de antes del onboarding y todos
los módulos siguen activos (`modulos_activos` devuelve None). Con fichero,
solo el núcleo y los módulos de `[modulos].activos`. Lo escribe `secre setup`.

    [dueno]
    login = "marta@example.com"   # su login de Tailscale (`tailscale whois`)
    nombre = "Marta"
    zona = "Europe/Madrid"

    [secre]
    nombre = "La secre"
    url = "https://caja.tail1234.ts.net:8469"

    [modelo]
    proveedor = "openai-codex"
    nombre = "gpt-6.2-sol"
    razonamiento = "low"
    url = "http://127.0.0.1:8599/v1"   # solo con proveedor = "custom"

    [modulos]
    activos = ["tareas", "pendientes"]

    [privacidad]
    solo_local = false   # «No sacar nada de mi equipo» (M10 del plan de modelos)
    consolidar_con_nube = false   # la memoria de la noche, con el modelo de la nube (M31)

    [busqueda]           # buscar en internet sin la nube (M10b; lasecre/busqueda_local.py)
    searxng_url = "http://127.0.0.1:8888"   # opcional: sin ella, DuckDuckGo por `ddgs`
    presupuesto_tokens = 3000               # evidencia web por petición
"""

from __future__ import annotations

import hashlib
import tomllib
from dataclasses import asdict, dataclass, fields, replace
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from lasecre.util.fs import escribir_atomico

FICHERO = "instancia.toml"
# El propietario de las solicitudes (aprobaciones, datos) de una instancia sin
# Telegram: la app. Negativo para no coincidir nunca con un id de usuario de
# Telegram, que siempre es positivo. Lo usan el MCP (`Servicio`), el plugin
# (vigilante y sesión del chat fijo `app`) y el enlace (`AprobadorAlmacen`).
PROPIETARIO_APP = -1


class InstanciaRota(ValueError):
    """`instancia.toml` existe y no se puede leer."""


@dataclass(frozen=True)
class Instancia:
    nombre: str = "La secre"
    dueno_login: str | None = None
    dueno_nombre: str | None = None
    zona: str = "Europe/Madrid"
    url: str | None = None
    modelo_proveedor: str | None = None
    modelo: str | None = None
    razonamiento: str | None = None
    modelo_url: str | None = None
    # El modelo de respaldo (`fallback_model` de Hermes); lo decide el hilo de modelos.
    modelo_respaldo: str | None = None
    modelo_respaldo_proveedor: str | None = None
    modulos: tuple[str, ...] = ()
    # La clave APNs (lasecre.clave_apns): solo lo que no es secreto; el .p8 vive en ~/.config/lasecre/apns.
    apns_kid: str | None = None
    apns_equipo: str | None = None
    apns_topic: str | None = None
    solo_local: bool = False
    consolidar_con_nube: bool = False
    busqueda_searxng_url: str | None = None
    busqueda_presupuesto_tokens: int | None = None


# (sección, clave) en el TOML de cada campo.
_DONDE = {
    "dueno_login": ("dueno", "login"),
    "dueno_nombre": ("dueno", "nombre"),
    "zona": ("dueno", "zona"),
    "nombre": ("secre", "nombre"),
    "url": ("secre", "url"),
    "modelo_proveedor": ("modelo", "proveedor"),
    "modelo": ("modelo", "nombre"),
    "razonamiento": ("modelo", "razonamiento"),
    "modelo_url": ("modelo", "url"),
    "modelo_respaldo": ("modelo", "respaldo"),
    "modelo_respaldo_proveedor": ("modelo", "respaldo_proveedor"),
    "modulos": ("modulos", "activos"),
    "apns_kid": ("apns", "kid"),
    "apns_equipo": ("apns", "equipo"),
    "apns_topic": ("apns", "topic"),
    "solo_local": ("privacidad", "solo_local"),
    "consolidar_con_nube": ("privacidad", "consolidar_con_nube"),
    "busqueda_searxng_url": ("busqueda", "searxng_url"),
    "busqueda_presupuesto_tokens": ("busqueda", "presupuesto_tokens"),
}
_SECCIONES = ("dueno", "secre", "modelo", "modulos", "apns", "privacidad", "busqueda")
_BOOLEANOS = {"solo_local", "consolidar_con_nube"}
_ENTEROS = {"busqueda_presupuesto_tokens"}


def ruta(raiz: Path) -> Path:
    return Path(raiz) / FICHERO


def url_publica(raiz: Path) -> str:
    """La URL de la instancia por el tailnet, sin barra final: `[secre].url` de
    `instancia.toml` (la escribe `secre setup servicios`). Se lee del fichero y no
    de una variable: las unidades de systemd no cargan el `.env` del perfil.
    Vacía si no hay: entonces no se generan enlaces a la instancia."""
    try:
        inst = leer(raiz)
    except InstanciaRota:
        return ""
    return (inst.url or "").strip().rstrip("/") if inst else ""


def huella(raiz: Path) -> str:
    """Quién es esta instancia, sin decir dónde vive: 16 hex del sha256 de su raíz de estado.

    La enseña `/salud` del enlace y la compara `secre doctor`, para no dar por
    sana una instancia porque contesta otra en el mismo puerto."""
    return hashlib.sha256(str(Path(raiz).expanduser().resolve()).encode("utf-8")).hexdigest()[:16]


def leer(raiz: Path) -> Instancia | None:
    try:
        crudo = ruta(raiz).read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    try:
        datos = tomllib.loads(crudo)
    except tomllib.TOMLDecodeError as error:
        raise InstanciaRota(f"{FICHERO}: {error}") from None
    valores = {}
    for campo, (seccion, clave) in _DONDE.items():
        valor = (datos.get(seccion) or {}).get(clave)
        if valor is None:
            continue
        if campo == "modulos":
            if not isinstance(valor, list) or not all(isinstance(m, str) for m in valor):
                raise InstanciaRota(f"{FICHERO}: modulos.activos debe ser una lista de nombres")
            valor = tuple(valor)
        elif campo in _BOOLEANOS:
            if not isinstance(valor, bool):
                raise InstanciaRota(f"{FICHERO}: {seccion}.{clave} debe ser true o false")
        elif campo in _ENTEROS:
            if isinstance(valor, bool) or not isinstance(valor, int):
                raise InstanciaRota(f"{FICHERO}: {seccion}.{clave} debe ser un número entero")
        elif not isinstance(valor, str):
            raise InstanciaRota(f"{FICHERO}: {seccion}.{clave} debe ser texto")
        valores[campo] = valor
    return Instancia(**valores)


def _toml_texto(valor: str) -> str:
    escapado = valor.replace("\\", "\\\\").replace('"', '\\"')
    escapado = escapado.replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t")
    return f'"{escapado}"'


def a_toml(inst: Instancia) -> str:
    por_seccion: dict[str, list[str]] = {s: [] for s in _SECCIONES}
    for campo, valor in asdict(inst).items():
        seccion, clave = _DONDE[campo]
        if valor is None:
            continue
        if isinstance(valor, bool):
            texto = "true" if valor else "false"
        elif isinstance(valor, int):
            texto = str(valor)
        elif isinstance(valor, (tuple, list)):
            texto = "[" + ", ".join(_toml_texto(v) for v in valor) + "]"
        else:
            texto = _toml_texto(valor)
        por_seccion[seccion].append(f"{clave} = {texto}")
    bloques = [f"[{s}]\n" + "\n".join(lineas) for s, lineas in por_seccion.items() if lineas]
    return "# Lo escribe `secre setup`. Sin secretos.\n\n" + "\n\n".join(bloques) + "\n"


def guardar(raiz: Path, inst: Instancia) -> None:
    Path(raiz).mkdir(parents=True, exist_ok=True)
    escribir_atomico(ruta(raiz), a_toml(inst), modo=0o600)


def cambiar(raiz: Path, **cambios) -> Instancia:
    """Lee (o parte de los valores por defecto), cambia y guarda."""
    validos = {f.name for f in fields(Instancia)}
    desconocidos = set(cambios) - validos
    if desconocidos:
        raise TypeError(f"campos desconocidos: {sorted(desconocidos)}")
    if "modulos" in cambios:
        cambios["modulos"] = tuple(cambios["modulos"])
    nueva = replace(leer(raiz) or Instancia(), **cambios)
    guardar(raiz, nueva)
    return nueva


def modulos_activos(raiz: Path) -> frozenset[str] | None:
    """None: sin `instancia.toml`, todo activo (la caja de antes). Si no, los de la lista."""
    inst = leer(raiz)
    return None if inst is None else frozenset(inst.modulos)


def solo_local(raiz: Path) -> bool:
    """¿Está puesto «No sacar nada de mi equipo»? Apagado por defecto y sin
    fichero; un `instancia.toml` ilegible cuenta como puesto (falla cerrado)."""
    try:
        inst = leer(raiz)
    except InstanciaRota:
        return True
    return bool(inst and inst.solo_local)


ZONA_POR_DEFECTO = "Europe/Madrid"


def zona_local(raiz: Path | None = None) -> ZoneInfo:
    """La zona de esta instancia: `[dueno].zona` de `instancia.toml` en la raíz de
    estado (la del proceso, sin `raiz`). Sin fichero, ilegible o con una zona que
    no existe, la de siempre (`Europe/Madrid`, la de la caja de antes)."""
    try:
        if raiz is None:
            from lasecre.rutas import raiz_del_entorno

            raiz = raiz_del_entorno()
        inst = leer(raiz)
    except Exception:  # noqa: BLE001 — una zona rara nunca tumba a quien la pide
        inst = None
    if inst and inst.zona:
        try:
            return ZoneInfo(inst.zona)
        except (ZoneInfoNotFoundError, ValueError):
            pass
    return ZoneInfo(ZONA_POR_DEFECTO)
