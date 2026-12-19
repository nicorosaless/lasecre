"""La cajita segura: una página privada de un solo uso donde la persona escribe un secreto.

Inspirada en `request_secret` de T3 Code. Un código por chat pasa por Telegram,
por el intercept y por el borrado del mensaje; una contraseña o una clave de API
no deberían pasar por ahí nunca. La cajita es la otra vía: la secre manda un
botón «Abrir cajita segura» que lleva a `https://<caja>:8469/s/<token>` (solo
tailnet, `secre-enlace-t3`; la base sale de la configuración de la instancia,
`url_base`), la persona escribe el valor en el iPhone y el valor va
directo a su destino sin volver al modelo ni al chat:

- `chrome` (y `dato`): a la espera de `pedir_dato`, por el buzón, como si la persona lo
  hubiera mandado por Telegram. El servidor MCP lo teclea comprobando el host.
- `pw`: cifrado en la bóveda `pw` (sops + age), por stdin (`lasecre.boveda`).
- `archivo`: un fichero 0600 efímero por campo (como `delivery: "file"`); al
  agente solo le llega la ruta.

Qué se guarda en disco (`<raiz_estado>/cajitas`, 0700): la ficha de cada cajita
sin ningún valor, con el nombre `p-<sha256(token)>.json`. El token en claro solo
existe en el botón de Telegram y en la memoria de quien la crea. Abrir y entregar
se buscan por el hash, y consumir es un `rename` atómico a `u-<hash>.json`: dos
envíos a la vez, uno gana y el otro ve 410. El resultado para el que espera
(`r-<id>.json`) lleva solo metadatos: rutas, entrada, hosts, estado.

Este módulo no registra nada: ni valores, ni cuerpos, ni el token. Lo que lanza
nunca cita lo recibido.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import html
import json
import os
import re
import secrets
import subprocess
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Mapping
from urllib.parse import urlsplit

from lasecre.datos import DESCRIPCION, Formato, extraer
from lasecre.util.fs import escribir_atomico
from lasecre.instancia import zona_local

TTL_POR_DEFECTO_S = 15 * 60
TTL_MAXIMO_S = 60 * 60
TTL_MINIMO_S = 60
# Cuánto se queda la lápida de una cajita gastada (para contestar 410 y no 404).
RETENCION = timedelta(hours=24)
MAX_CAMPOS = 8
MAX_VALOR = 4096
TOPE_CUERPO = 64 * 1024
DESTINOS = ("chrome", "pw", "archivo", "dato")
DESTINOS_PUBLICOS = ("chrome", "pw", "archivo")
VAR_URL = "SECRETARIA_CAJITA_URL"
VAR_DIR_SECRETOS = "SECRETARIA_SECRETOS_DIR"
NOMBRE_DIR_SECRETOS = "secretaria-upc-secretos"
LOCALES = {"127.0.0.1", "::1"}

_MODO_DIR = 0o700
_MODO_FICHERO = 0o600
_TOKEN = re.compile(r"\A[A-Za-z0-9_-]{43}\Z")
_ID = re.compile(r"\A[0-9a-f]{16}\Z")
_NOMBRE_CAMPO = re.compile(r"\A[a-z][a-z0-9_]{0,31}\Z")
_HOST = re.compile(r"\(([a-z0-9-]+(?:\.[a-z0-9-]+)+)\)\s*\Z")
RUTA = re.compile(r"\A/s/([^/?#]*)/?\Z")
# Para tapar el token en cualquier línea de log del servidor.
_RUTA_EN_TEXTO = re.compile(r"/s/[A-Za-z0-9_-]+")


class CajitaError(Exception):
    """Un fallo de la cajita. Su mensaje nunca lleva un valor ni el token."""


class Inexistente(CajitaError):
    codigo = 404


class Gastada(CajitaError):
    """Usada, cancelada o caducada: 410."""

    codigo = 410


# --- campos y ficha ----------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Campo:
    nombre: str
    etiqueta: str
    placeholder: str = ""
    secreto: bool = True
    otp: bool = False
    numerico: bool = False
    # Solo `chrome`/`dato`: el formato de `lasecre.datos` que espera el buzón.
    formato: str | None = None

    @classmethod
    def desde(cls, crudo: Mapping | str, por_defecto: str = "") -> "Campo":
        if isinstance(crudo, str):
            crudo = {"nombre": crudo}
        if not isinstance(crudo, Mapping):
            raise CajitaError("cada campo es un objeto con nombre y etiqueta")
        nombre = str(crudo.get("nombre") or "").strip().lower()
        if not _NOMBRE_CAMPO.match(nombre):
            raise CajitaError(f"nombre de campo no válido: {nombre[:40]!r} (minúsculas, cifras y _)")
        etiqueta = _linea(crudo.get("etiqueta") or por_defecto or nombre, 80)
        formato = crudo.get("formato")
        if formato is not None:
            formato = Formato.desde(str(formato)).value
        otp = bool(crudo.get("otp"))
        return cls(nombre=nombre, etiqueta=etiqueta,
                   placeholder=_linea(crudo.get("placeholder") or "", 80),
                   secreto=bool(crudo.get("secreto", not otp)), otp=otp,
                   numerico=bool(crudo.get("numerico")), formato=formato)


@dataclass(frozen=True, slots=True)
class Cajita:
    """La ficha de una cajita. Ningún campo de aquí es un secreto."""

    id: str
    huella: str
    csrf: str
    etiqueta: str
    motivo: str
    destino: str
    campos: tuple[Campo, ...]
    creada_en: datetime
    caduca_en: datetime
    url: str = ""
    host: str = ""
    entrada_pw: str = ""
    hosts_pw: tuple[str, ...] = ()
    url_pw: str = ""
    ofrecer_pw: bool = False
    solicitud_id: str = ""
    dir_archivos: str = ""
    ttl_archivos_s: int = TTL_POR_DEFECTO_S
    estado: str = "pendiente"
    cerrada_en: datetime | None = None

    def caducada(self, ahora: datetime) -> bool:
        return ahora > self.caduca_en

    def como_dict(self) -> dict:
        datos = asdict(self)
        datos["campos"] = [asdict(c) for c in self.campos]
        datos["hosts_pw"] = list(self.hosts_pw)
        datos["creada_en"] = self.creada_en.isoformat()
        datos["caduca_en"] = self.caduca_en.isoformat()
        datos["cerrada_en"] = self.cerrada_en.isoformat() if self.cerrada_en else None
        return datos

    @classmethod
    def desde_dict(cls, datos: dict) -> "Cajita":
        datos = dict(datos)
        datos["campos"] = tuple(Campo(**c) for c in datos.get("campos") or [])
        datos["hosts_pw"] = tuple(datos.get("hosts_pw") or ())
        datos["creada_en"] = datetime.fromisoformat(datos["creada_en"])
        datos["caduca_en"] = datetime.fromisoformat(datos["caduca_en"])
        cerrada = datos.get("cerrada_en")
        datos["cerrada_en"] = datetime.fromisoformat(cerrada) if cerrada else None
        return cls(**datos)


def token_naru(clave: bytes, identificador: str) -> str:
    """Recupera el enlace efímero de una petición de Naru sin guardar su token."""
    firma = hmac.digest(clave, b"naru-cajita-v1/" + identificador.encode(), "sha256")
    return base64.urlsafe_b64encode(firma).decode().rstrip("=")


def huella(token: str) -> str:
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def token_valido(token: str) -> bool:
    return isinstance(token, str) and bool(_TOKEN.match(token))


def acotar_ttl(ttl_s: int | float | None) -> int:
    if ttl_s is None:
        return TTL_POR_DEFECTO_S
    try:
        ttl = int(ttl_s)
    except (TypeError, ValueError):
        raise CajitaError("ttl_s tiene que ser un número de segundos") from None
    return max(TTL_MINIMO_S, min(TTL_MAXIMO_S, ttl))


def url_base(raiz_estado: Path | str | None = None) -> str:
    """Dónde publica `tailscale serve` la cajita de esta instancia. Vacío: apagada.

    Por orden: `SECRETARIA_CAJITA_URL` (el `.env` del perfil y el `env` del MCP;
    `off` la apaga, vacía es como no ponerla) y `[secre].url` de `instancia.toml` (lo escribe `secre
    setup`). No hay valor por defecto: hasta el martes 15 de diciembre de 2026
    caía en la URL de la caja del autor, y en cualquier otra máquina mandaba el
    enlace allí y esperaba el TTL entero (bench de modelos).
    """
    valor = (os.environ.get(VAR_URL) or "").strip()
    if not valor:  # vacía cuenta como sin poner; `off` es la que apaga
        valor = _url_de_instancia(raiz_estado)
    valor = (valor or "").strip().rstrip("/")
    return "" if valor.lower() in ("", "off", "no", "0") else valor


def _url_de_instancia(raiz_estado: Path | str | None) -> str:
    """`[secre].url` de `instancia.toml` (`instancia.url_publica`), leída del fichero:
    las unidades de systemd no cargan el `.env` del perfil."""
    from lasecre.instancia import url_publica
    from lasecre.rutas import raiz_del_entorno

    return url_publica(Path(raiz_estado) if raiz_estado else raiz_del_entorno())


def enlace(token: str, base: str | None = None) -> str:
    return f"{(base if base is not None else url_base()).rstrip('/')}/s/{token}"


def dir_secretos(respaldo: Path | None = None) -> Path:
    """`$XDG_RUNTIME_DIR/secretaria-upc-secretos` (tmpfs), o el configurado."""
    fijo = os.environ.get(VAR_DIR_SECRETOS, "").strip()
    if fijo:
        return Path(fijo)
    runtime = os.environ.get("XDG_RUNTIME_DIR", "").strip()
    if runtime and Path(runtime).is_dir():
        return Path(runtime) / NOMBRE_DIR_SECRETOS
    if respaldo is not None:
        return respaldo / "secretos"
    return Path(f"/run/user/{os.getuid()}") / NOMBRE_DIR_SECRETOS


def tapar_ruta(texto: str) -> str:
    """Una línea de log sin el token de ninguna cajita."""
    return _RUTA_EN_TEXTO.sub("/s/<oculto>", texto or "")


# --- el almacén -----------------------------------------------------------------------


class Cajitas:
    """Un directorio 0700 con las fichas, las lápidas y los resultados."""

    def __init__(self, raiz: Path | str) -> None:
        self.raiz = Path(raiz)

    # crear ---------------------------------------------------------------

    def crear(self, *, etiqueta: str, motivo: str, destino: str, campos, ahora: datetime,
              ttl_s: int | None = None, url: str = "", host: str = "", entrada_pw: str = "",
              hosts_pw=(), url_pw: str = "", ofrecer_pw: bool = False,
              solicitud_id: str = "", dir_archivos: Path | str | None = None,
              ttl_archivos_s: int | None = None, clave_naru: bytes | None = None) -> tuple[Cajita, str]:
        """La ficha y el token en claro. El token no se guarda en ningún sitio."""
        destino = (destino or "").strip().lower()
        if destino not in DESTINOS:
            raise CajitaError(f"destino desconocido {destino[:20]!r}: chrome, pw o archivo")
        lista = list(campos or [])
        if not 1 <= len(lista) <= MAX_CAMPOS:
            raise CajitaError(f"la cajita lleva de 1 a {MAX_CAMPOS} campos")
        normalizados = tuple(c if isinstance(c, Campo) else Campo.desde(c, etiqueta) for c in lista)
        if len({c.nombre for c in normalizados}) != len(normalizados):
            raise CajitaError("dos campos con el mismo nombre")
        if destino in ("chrome", "dato") and (len(normalizados) != 1 or not solicitud_id):
            raise CajitaError("chrome lleva un solo campo y la solicitud de pedir_dato")
        if destino == "archivo" and not dir_archivos:
            raise CajitaError("archivo: falta el directorio de los ficheros")
        if destino == "pw" or ofrecer_pw:
            from lasecre.boveda import BovedaError, validar_entrada

            try:
                validar_entrada(entrada_pw)
            except BovedaError as error:
                raise CajitaError(str(error)) from None
        url = _url_https(url)
        ttl = acotar_ttl(ttl_s)
        identificador = secrets.token_hex(8)
        token = token_naru(clave_naru, identificador) if clave_naru else secrets.token_urlsafe(32)
        cajita = Cajita(
            id=identificador, huella=huella(token), csrf=secrets.token_urlsafe(24),
            etiqueta=_linea(etiqueta, 80) or "Dato", motivo=_linea(motivo, 300),
            destino=destino, campos=normalizados, creada_en=ahora,
            caduca_en=ahora + timedelta(seconds=ttl), url=url,
            host=(host or "").strip().lower()[:253], entrada_pw=(entrada_pw or "").strip(),
            hosts_pw=tuple(h for h in (hosts_pw or ()) if h), url_pw=(url_pw or "").strip()[:300],
            ofrecer_pw=bool(ofrecer_pw), solicitud_id=solicitud_id or "",
            dir_archivos=str(dir_archivos or ""),
            ttl_archivos_s=acotar_ttl(ttl_archivos_s if ttl_archivos_s is not None else ttl),
        )
        self._escribir(self._pendiente(cajita.huella), cajita.como_dict())
        return cajita, token

    # leer ----------------------------------------------------------------

    def abrir(self, token: str, ahora: datetime) -> Cajita:
        """La ficha viva de `token`, o `Inexistente` (404) / `Gastada` (410)."""
        if not token_valido(token):
            raise Inexistente("enlace no válido")
        h = huella(token)
        datos = _leer_json(self._pendiente(h))
        if datos is None:
            if self._lapida(h).is_file():
                raise Gastada("esta cajita ya se usó, se canceló o caducó")
            raise Inexistente("enlace no válido")
        cajita = Cajita.desde_dict(datos)
        if not hmac.compare_digest(cajita.huella, h):
            raise Inexistente("enlace no válido")
        if cajita.caducada(ahora):
            self._cerrar(h, "caducada", ahora)
            raise Gastada("esta cajita caducó")
        return cajita

    def por_id(self, cajita_id: str) -> Cajita | None:
        """La ficha (viva o gastada) por su id, sin token. Para quien espera."""
        if not _ID.match(cajita_id or ""):
            return None
        for ruta in self._fichas():
            datos = _leer_json(ruta)
            if datos and datos.get("id") == cajita_id:
                return Cajita.desde_dict(datos)
        return None

    def resultado(self, cajita_id: str) -> dict | None:
        if not _ID.match(cajita_id or ""):
            return None
        return _leer_json(self._resultado(cajita_id))

    # cerrar --------------------------------------------------------------

    def consumir(self, cajita: Cajita, estado: str, ahora: datetime) -> Cajita:
        """Gasta la cajita de una vez: el `rename` solo lo gana uno. 410 al otro."""
        try:
            return self._cerrar(cajita.huella, estado, ahora, exigir=True)
        except FileNotFoundError:
            raise Gastada("esta cajita ya se usó") from None

    def cerrar_por_id(self, cajita_id: str, estado: str, ahora: datetime) -> bool:
        """La cierra quien la creó (timeout, cancelación, fallo al avisar)."""
        cajita = self.por_id(cajita_id)
        if cajita is None or cajita.estado != "pendiente":
            return False
        try:
            self._cerrar(cajita.huella, estado, ahora, exigir=True)
        except FileNotFoundError:
            return False
        if self.resultado(cajita_id) is None:
            self.anotar_resultado(cajita_id, {"ok": False, "estado": estado, "id": cajita_id})
        return True

    def anotar_resultado(self, cajita_id: str, datos: dict) -> None:
        self._escribir(self._resultado(cajita_id), datos)

    def barrer(self, ahora: datetime) -> int:
        """Caduca lo vencido, borra ficheros de `archivo` caducados y lápidas viejas."""
        borrados = 0
        if not self.raiz.is_dir():
            return 0
        for ruta in sorted(self.raiz.iterdir()):
            nombre = ruta.name
            datos = _leer_json(ruta) if nombre.endswith(".json") else None
            if nombre.startswith("p-") and datos:
                if ahora > datetime.fromisoformat(datos["caduca_en"]):
                    try:
                        self._cerrar(datos["huella"], "caducada", ahora, exigir=True)
                        self.anotar_resultado(datos["id"], {"ok": False, "estado": "caducada",
                                                            "id": datos["id"]})
                    except FileNotFoundError:
                        pass
            elif nombre.startswith("r-") and datos:
                caducan = datos.get("archivos_caducan")
                if caducan and ahora > datetime.fromisoformat(caducan) and datos.get("archivos"):
                    borrados += borrar_archivos(datos["archivos"].values())
                    datos["archivos_borrados"] = True
                    datos.pop("archivos")
                    datos.pop("archivo", None)
                    self._escribir(ruta, datos)
            if nombre[:2] in ("u-", "r-") and ruta.is_file():
                if ahora.timestamp() - ruta.stat().st_mtime > RETENCION.total_seconds():
                    ruta.unlink(missing_ok=True)
        return borrados

    def limpiar(self, cajita_id: str) -> int:
        """Borra ya los ficheros de `archivo` de esta cajita. Devuelve cuántos."""
        datos = self.resultado(cajita_id)
        if not datos or not datos.get("archivos"):
            return 0
        n = borrar_archivos(datos["archivos"].values())
        datos.pop("archivos")
        datos.pop("archivo", None)
        datos["archivos_borrados"] = True
        self.anotar_resultado(cajita_id, datos)
        return n

    # interno -------------------------------------------------------------

    def _pendiente(self, h: str) -> Path:
        return self.raiz / f"p-{h}.json"

    def _lapida(self, h: str) -> Path:
        return self.raiz / f"u-{h}.json"

    def _resultado(self, cajita_id: str) -> Path:
        return self.raiz / f"r-{cajita_id}.json"

    def _fichas(self):
        if not self.raiz.is_dir():
            return []
        return [r for r in sorted(self.raiz.iterdir()) if r.name[:2] in ("p-", "u-")]

    def _cerrar(self, h: str, estado: str, ahora: datetime, exigir: bool = False) -> Cajita | None:
        pendiente, lapida = self._pendiente(h), self._lapida(h)
        try:
            os.rename(pendiente, lapida)  # atómico: lo gana uno solo
        except FileNotFoundError:
            if exigir:
                raise
            return None
        datos = _leer_json(lapida) or {}
        datos.update(estado=estado, cerrada_en=ahora.isoformat())
        self._escribir(lapida, datos)
        return Cajita.desde_dict(datos)

    def _escribir(self, ruta: Path, datos: dict) -> None:
        self.raiz.mkdir(parents=True, exist_ok=True)
        os.chmod(self.raiz, _MODO_DIR)
        escribir_atomico(ruta, json.dumps(datos, ensure_ascii=False), modo=_MODO_FICHERO)


# --- quién puede abrirla -----------------------------------------------------------------


def permitido(cabeceras: Mapping[str, str], cliente: str | None, dueno: str | None,
              ips: frozenset[str]) -> bool:
    """La regla de `voz/app/acceso.py`, más estricta: por `tailscale serve` hace
    falta el login del dueño **y** una IP de la lista (Mac, iPhone). Sin lista,
    nadie de fuera: mientras los servidores del tailnet sean nodos del mismo
    usuario, llegan con su login.

    Sin `X-Forwarded-For`, solo una petición local directa. `cabeceras` con los
    nombres en minúsculas.
    """
    if "x-forwarded-for" not in cabeceras:
        return cliente in LOCALES
    if dueno is None or cabeceras.get("tailscale-user-login") != dueno:
        return False
    return bool(ips) and cabeceras["x-forwarded-for"].split(",")[0].strip() in ips


_ENV_VOZ = Path.home() / ".config" / "secretaria-upc" / "voz.env"


def _de_voz(clave: str, env_voz: Path | None) -> str:
    """Las de la voz: mismo dueño y mismas IPs (Mac, iPhone)."""
    valor = os.environ.get(clave, "").strip()
    if valor:
        return valor
    from lasecre.telegram import leer_env

    ruta = env_voz if env_voz is not None else _ENV_VOZ
    try:
        return (leer_env(ruta).get(clave) or "").strip() if ruta.is_file() else ""
    except OSError:
        return ""


def dueno_tailnet(env_voz: Path | None = None) -> str | None:
    """`SECRE_CAJITA_LOGIN`, la de la voz o `tailscale status`. None: no se sabe."""
    fijo = os.environ.get("SECRE_CAJITA_LOGIN", "").strip() or _de_voz("SECRE_VOZ_LOGIN", env_voz)
    if fijo:
        return fijo
    try:
        salida = subprocess.run(["tailscale", "status", "--json"], capture_output=True,
                                text=True, timeout=5).stdout
        datos = json.loads(salida)
        return datos["User"][str(datos["Self"]["UserID"])]["LoginName"] or None
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
        return None


def ips_permitidas(env_voz: Path | None = None) -> frozenset[str]:
    crudo = os.environ.get("SECRE_CAJITA_IPS", "").strip() or _de_voz("SECRE_VOZ_IPS", env_voz)
    return frozenset(i for i in crudo.replace(",", " ").split() if i)


def origen_aceptable(cabeceras: Mapping[str, str], base: str = "") -> bool:
    """Un POST que viene de otra web no entra (además del `csrf` del formulario)."""
    if (cabeceras.get("sec-fetch-site") or "").lower() == "cross-site":
        return False
    origen = (cabeceras.get("origin") or "").strip()
    if not origen:
        return True
    if origen == "null":
        return False
    host = (cabeceras.get("host") or "").strip()
    validos = {f"http://{host}", f"https://{host}"} if host else set()
    if base:
        partes = urlsplit(base)
        validos.add(f"{partes.scheme}://{partes.netloc}")
    return origen.rstrip("/") in validos


# --- cabeceras y páginas ---------------------------------------------------------------


def cabeceras_seguras(nonce: str) -> dict[str, str]:
    return {
        "Cache-Control": "no-store, max-age=0",
        "Pragma": "no-cache",
        "Expires": "0",
        "Referrer-Policy": "no-referrer",
        "X-Frame-Options": "DENY",
        "X-Content-Type-Options": "nosniff",
        "Cross-Origin-Opener-Policy": "same-origin",
        "Content-Security-Policy": (
            "default-src 'none'; "
            f"style-src 'nonce-{nonce}'; script-src 'nonce-{nonce}'; "
            "form-action 'self'; base-uri 'none'; frame-ancestors 'none'"),
    }


_ESTILO = """
:root{color-scheme:dark;--fondo:#0e1014;--caja:#171a21;--borde:#2a2f3a;--texto:#e8eaf0;
--suave:#9aa3b2;--acento:#6ea8ff;--ok:#5fd39a;--mal:#ff7a7a}
*{box-sizing:border-box}
body{margin:0;background:var(--fondo);color:var(--texto);
font:17px/1.45 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;
padding:max(16px,env(safe-area-inset-top)) 16px 32px}
main{max-width:440px;margin:0 auto}
h1{font-size:1.35rem;margin:.4rem 0 .3rem}
p{margin:.3rem 0 .8rem;color:var(--suave)}
.chapa{display:inline-block;font-size:.85rem;padding:.2rem .55rem;border-radius:999px;
background:#13281e;color:var(--ok);border:1px solid #1f4a35;margin:.2rem 0 .6rem}
.caja{background:var(--caja);border:1px solid var(--borde);border-radius:14px;padding:16px}
label{display:block;font-weight:600;margin:.6rem 0 .3rem}
.fila{display:flex;gap:8px}
input[type=text],input[type=password],input[type=tel]{flex:1;width:100%;min-height:48px;
font-size:18px;padding:10px 12px;border-radius:10px;border:1px solid var(--borde);
background:#0b0d11;color:var(--texto)}
input:focus{outline:2px solid var(--acento);outline-offset:1px}
.ver{min-width:72px;border-radius:10px;border:1px solid var(--borde);background:#222734;
color:var(--texto);font-size:15px}
.pw{margin:1rem 0 .2rem;display:flex;gap:10px;align-items:flex-start}
.pw input{width:22px;height:22px;margin-top:2px}
.nota{font-size:.85rem;color:var(--suave)}
.botones{display:flex;gap:10px;margin-top:1.2rem}
button.enviar,button.cancelar{flex:1;min-height:52px;border-radius:12px;font-size:17px;
font-weight:600;border:0}
button.enviar{background:var(--acento);color:#06101f}
button.cancelar{background:transparent;color:var(--suave);border:1px solid var(--borde)}
.error{color:var(--mal);font-weight:600}
a{color:var(--acento)}
"""

_GUION = """
document.querySelectorAll('button.ver').forEach(function(b){b.addEventListener('click',
function(){var i=document.getElementById(b.dataset.para);var o=i.type==='password';
i.type=o?'text':'password';b.textContent=o?'Ocultar':'Mostrar';});});
document.querySelectorAll('form').forEach(function(f){f.addEventListener('submit',
function(){f.querySelectorAll('button').forEach(function(x){setTimeout(function(){
x.disabled=true;},0);});});});
"""


def _documento(titulo: str, cuerpo: str, nonce: str) -> str:
    return (
        "<!doctype html><html lang=es><head><meta charset=utf-8>"
        '<meta name=viewport content="width=device-width,initial-scale=1,viewport-fit=cover">'
        '<meta name=referrer content=no-referrer><meta name=robots content="noindex,nofollow">'
        f"<title>{html.escape(titulo)}</title><style nonce=\"{nonce}\">{_ESTILO}</style>"
        f"</head><body><main>{cuerpo}</main><script nonce=\"{nonce}\">{_GUION}</script>"
        "</body></html>")


def _hora(instante: datetime) -> str:
    try:
        from zoneinfo import ZoneInfo

        return instante.astimezone(zona_local()).strftime("%H:%M")
    except Exception:  # noqa: BLE001 — sin tzdata, UTC
        return instante.astimezone(timezone.utc).strftime("%H:%M UTC")


def _atributos(campo: Campo) -> str:
    if campo.otp:
        modo = "numeric" if campo.numerico or campo.formato in (None, "codigo") else "text"
        return (f'type=text inputmode={modo} autocomplete=one-time-code '
                'autocapitalize=off spellcheck=false')
    if campo.formato == "telefono":
        return "type=tel inputmode=tel autocomplete=tel"
    modo = " inputmode=numeric" if campo.numerico else ""
    if campo.secreto:
        return (f"type=password{modo} autocomplete=new-password autocapitalize=off "
                "autocorrect=off spellcheck=false")
    return f"type=text{modo} autocomplete=off autocapitalize=off autocorrect=off spellcheck=false"


def pagina(cajita: Cajita, nonce: str, error: str = "") -> str:
    """La cajita. Nunca lleva un valor: tras un error, los campos van vacíos."""
    e = html.escape
    partes = [f"<h1>🔐 {e(cajita.etiqueta)}</h1>"]
    if cajita.motivo:
        partes.append(f"<p>{e(cajita.motivo)}</p>")
    host = cajita.host
    if cajita.destino in ("chrome", "dato"):
        if host:
            partes.append(f'<span class=chapa>🔒 Solo se teclea en {e(host)}</span>')
        explica = ("Lo tecleo yo en la página sin que el modelo lo vea."
                   if cajita.destino == "chrome" else "Se lo paso a la secre sin que el modelo lo vea.")
    elif cajita.destino == "pw":
        explica = f"Se guarda cifrado en pw (bóveda) como «{e(cajita.entrada_pw)}»."
        if cajita.url_pw or cajita.hosts_pw:
            partes.append(f'<span class=chapa>🔒 {e(cajita.url_pw or cajita.hosts_pw[0])}</span>')
    else:
        explica = "Queda en un fichero privado de la caja que se borra solo."
    partes.append(f"<p>{explica} Caduca a las {_hora(cajita.caduca_en)}.</p>")
    if cajita.url:
        partes.append(f'<p><a href="{e(cajita.url)}" target=_blank rel="noreferrer noopener">'
                      "Abrir la página de ayuda</a></p>")
    if error:
        partes.append(f'<p class=error role=alert>{e(error)}</p>')
    formulario = [f'<form class=caja method=post action="" autocomplete=off>'
                  f'<input type=hidden name=csrf value="{e(cajita.csrf)}">']
    for i, campo in enumerate(cajita.campos):
        ident = f"c{i}"
        formulario.append(f'<label for={ident}>{e(campo.etiqueta)}</label><div class=fila>'
                          f'<input id={ident} name="c_{e(campo.nombre)}" {_atributos(campo)}'
                          f' placeholder="{e(campo.placeholder)}" maxlength={MAX_VALOR}'
                          f'{" autofocus" if i == 0 else ""}>')
        if campo.secreto and not campo.otp:
            formulario.append(f'<button type=button class=ver data-para={ident}>Mostrar</button>')
        formulario.append("</div>")
    if cajita.ofrecer_pw and cajita.destino != "pw":
        donde = cajita.url_pw or (cajita.hosts_pw[0] if cajita.hosts_pw else "")
        formulario.append(
            '<label class=pw><input type=checkbox name=guardar_pw value=1>'
            f'<span>Guardar también en pw (bóveda cifrada) como «{e(cajita.entrada_pw)}»'
            f'{f" para {e(donde)}" if donde else ""}</span></label>')
    formulario.append('<div class=botones><button class=cancelar name=accion value=cancelar '
                      'formnovalidate>Cancelar</button><button class=enviar name=accion '
                      'value=enviar>Enviar</button></div></form>')
    partes.append("".join(formulario))
    partes.append('<p class=nota>Un solo uso. No pasa por el chat ni lo ve el modelo.</p>')
    return _documento(cajita.etiqueta, "".join(partes), nonce)


def pagina_estado(titulo: str, texto: str, nonce: str) -> str:
    return _documento(titulo, f"<h1>{html.escape(titulo)}</h1><p>{html.escape(texto)}</p>", nonce)


# --- atender una petición ---------------------------------------------------------------


@dataclass
class Respuesta:
    codigo: int
    cuerpo: str
    nonce: str = field(default_factory=lambda: secrets.token_urlsafe(16))


@dataclass
class Entorno:
    """Lo que la cajita necesita del mundo; inyectable para los tests."""

    cajitas: Cajitas
    # (solicitud_id) -> ¿sigue viva la espera de pedir_dato?
    solicitud_viva: Callable[[str], bool] = lambda _id: False
    # (solicitud_id, valor, formato) -> None; lanza si no se pudo depositar.
    depositar: Callable[[str, str, Formato], None] | None = None
    # (solicitud_id, cancelada: bool) -> None: resuelve la solicitud.
    resolver: Callable[[str, bool], None] | None = None
    # (entrada, url, hosts, valores) -> dict con estado, entrada, hosts.
    guardar_pw: Callable[..., dict] | None = None
    reloj: Callable[[], datetime] = lambda: datetime.now(timezone.utc)
    base: str = ""


def atender_get(entorno: Entorno, token: str) -> Respuesta:
    ahora = entorno.reloj()
    try:
        cajita = entorno.cajitas.abrir(token, ahora)
        _exigir_solicitud(entorno, cajita, ahora)
    except CajitaError as error:
        return _respuesta_error(error)
    r = Respuesta(200, "")
    r.cuerpo = pagina(cajita, r.nonce)
    return r


def atender_post(entorno: Entorno, token: str, formulario: Mapping[str, str],
                 cabeceras: Mapping[str, str]) -> Respuesta:
    """Valida, gasta la cajita de una vez y entrega. Nada de aquí registra valores."""
    ahora = entorno.reloj()
    try:
        cajita = entorno.cajitas.abrir(token, ahora)
        _exigir_solicitud(entorno, cajita, ahora)
    except CajitaError as error:
        return _respuesta_error(error)
    if not origen_aceptable(cabeceras, entorno.base) or not hmac.compare_digest(
            str(formulario.get("csrf") or ""), cajita.csrf):
        r = Respuesta(403, "")
        r.cuerpo = pagina_estado("No permitido", "El envío no viene de esta cajita.", r.nonce)
        return r
    accion = formulario.get("accion") or "enviar"
    if accion == "cancelar":
        return _cancelar(entorno, cajita, ahora)
    if accion != "enviar":
        r = Respuesta(400, "")
        r.cuerpo = pagina(cajita, r.nonce, "Acción no válida.")
        return r
    try:
        valores = _valores(cajita, formulario)
    except CajitaError as error:
        r = Respuesta(400, "")
        r.cuerpo = pagina(cajita, r.nonce, str(error))
        return r
    guardar_pw = cajita.destino == "pw" or (cajita.ofrecer_pw and formulario.get("guardar_pw") == "1")
    try:
        entorno.cajitas.consumir(cajita, "usada", ahora)
    except CajitaError as error:
        return _respuesta_error(error)
    try:
        resultado = _entregar(entorno, cajita, valores, guardar_pw, ahora)
    except Exception as fallo:  # noqa: BLE001 — el mensaje podría llevar un valor
        motivo = str(fallo) if isinstance(fallo, CajitaError) else type(fallo).__name__
        resultado = {"ok": False, "estado": "error", "id": cajita.id, "destino": cajita.destino,
                     "motivo": f"no se pudo entregar: {motivo}"[:200]}
    entorno.cajitas.anotar_resultado(cajita.id, resultado)
    r = Respuesta(200 if resultado.get("ok") else 500, "")
    if resultado.get("ok"):
        r.cuerpo = pagina_estado("✅ Recibido", "Ya está. Puedes cerrar esta pestaña.", r.nonce)
    else:
        r.cuerpo = pagina_estado("No ha podido ser", resultado.get("motivo") or "", r.nonce)
    return r


def _exigir_solicitud(entorno: Entorno, cajita: Cajita, ahora: datetime) -> None:
    """Una cajita de `pedir_dato` muere con su espera (La persona contestó por chat)."""
    if cajita.destino in ("chrome", "dato") and not entorno.solicitud_viva(cajita.solicitud_id):
        entorno.cajitas.cerrar_por_id(cajita.id, "cerrada", ahora)
        raise Gastada("esta petición ya no está esperando")


def _cancelar(entorno: Entorno, cajita: Cajita, ahora: datetime) -> Respuesta:
    try:
        entorno.cajitas.consumir(cajita, "cancelada", ahora)
    except CajitaError as error:
        return _respuesta_error(error)
    if cajita.destino in ("chrome", "dato") and entorno.resolver is not None:
        entorno.resolver(cajita.solicitud_id, True)
    entorno.cajitas.anotar_resultado(cajita.id, {"ok": False, "estado": "cancelada",
                                                 "id": cajita.id, "destino": cajita.destino})
    r = Respuesta(200, "")
    r.cuerpo = pagina_estado("Cancelado", "No se ha enviado nada.", r.nonce)
    return r


def _valores(cajita: Cajita, formulario: Mapping[str, str]) -> dict[str, str]:
    valores: dict[str, str] = {}
    for campo in cajita.campos:
        valor = str(formulario.get(f"c_{campo.nombre}") or "")
        if campo.otp or campo.formato or not campo.secreto:
            valor = valor.strip()
        if not valor:
            raise CajitaError(f"Falta «{campo.etiqueta}».")
        if len(valor) > MAX_VALOR or "\x00" in valor:
            raise CajitaError(f"«{campo.etiqueta}» no es válido.")
        if cajita.destino in ("chrome", "dato"):
            formato = Formato.desde(campo.formato)
            extraido = extraer(formato, valor)
            if extraido.valor is None:
                raise CajitaError(f"No parece {DESCRIPCION[formato]}.")
            valor = extraido.valor
        valores[campo.nombre] = valor
    return valores


def _entregar(entorno: Entorno, cajita: Cajita, valores: dict[str, str], guardar_pw: bool,
              ahora: datetime) -> dict:
    base = {"ok": True, "id": cajita.id, "destino": cajita.destino}
    if cajita.destino in ("chrome", "dato"):
        if entorno.depositar is None or entorno.resolver is None:
            raise CajitaError("sin buzón")
        campo = cajita.campos[0]
        entorno.depositar(cajita.solicitud_id, valores[campo.nombre], Formato.desde(campo.formato))
        entorno.resolver(cajita.solicitud_id, False)
        return {**base, "estado": "entregado"}
    salida: dict = {**base}
    if cajita.destino == "archivo":
        caducan = ahora + timedelta(seconds=cajita.ttl_archivos_s)
        rutas = escribir_archivos(Path(cajita.dir_archivos), cajita.id, valores)
        salida.update(estado="recibido", archivos={k: str(v) for k, v in rutas.items()},
                      archivo=str(next(iter(rutas.values()))),
                      archivos_caducan=caducan.isoformat())
    if guardar_pw:
        if entorno.guardar_pw is None:
            raise CajitaError("sin pw")
        pw = entorno.guardar_pw(cajita.entrada_pw, cajita.url_pw, cajita.hosts_pw, valores)
        if cajita.destino == "pw":
            salida.update(estado="guardado", entrada=pw["entrada"], hosts=list(pw["hosts"]),
                          accion=pw.get("accion", ""))
        else:
            salida["pw"] = {"estado": "guardado", "entrada": pw["entrada"],
                            "hosts": list(pw["hosts"])}
    return salida


def _respuesta_error(error: CajitaError) -> Respuesta:
    codigo = getattr(error, "codigo", 400)
    r = Respuesta(codigo, "")
    titulo = "Cajita cerrada" if codigo == 410 else "Enlace no válido"
    r.cuerpo = pagina_estado(titulo, str(error), r.nonce)
    return r


def raiz_de(raiz_estado: Path | str) -> Path:
    """Dónde viven las fichas: junto al estado del perfil (mismo en los tres procesos)."""
    return Path(raiz_estado) / "cajitas"


def entorno_real(raiz_estado: Path | str, db: Path | str, buzon: Path | str,
                 reloj: Callable[[], datetime] | None = None,
                 guardar_pw: Callable[..., dict] | None = None) -> Entorno:
    """El de `secre-enlace-t3`: la SQLite y el buzón del perfil, y `pw` de verdad.

    Cada llamada abre y cierra su propia conexión: el servidor atiende cada
    petición en un hilo y una cajita se usa una vez.
    """
    from lasecre.almacen import Almacen, EstadoSolicitud
    from lasecre.boveda import GuardarPw
    from lasecre.buzon import Buzon

    reloj = reloj or (lambda: datetime.now(timezone.utc))

    def viva(solicitud_id: str) -> bool:
        with Almacen(db) as almacen:
            solicitud = almacen.solicitud(solicitud_id)
            return solicitud is not None and solicitud.pendiente(reloj())

    def depositar(solicitud_id: str, valor: str, formato: Formato) -> None:
        Buzon(buzon).depositar(solicitud_id, valor, formato)

    def resolver(solicitud_id: str, cancelada: bool) -> None:
        estado = EstadoSolicitud.RECHAZADA if cancelada else EstadoSolicitud.CONCEDIDA
        with Almacen(db) as almacen:
            almacen.resolver_si_viva(solicitud_id, estado, reloj())

    def guardar_real(entrada: str, url: str, hosts, valores) -> dict:
        return GuardarPw().guardar(entrada, url, hosts, valores)

    return Entorno(cajitas=Cajitas(raiz_de(raiz_estado)), solicitud_viva=viva,
                   depositar=depositar, resolver=resolver,
                   guardar_pw=guardar_pw or guardar_real, reloj=reloj, base=url_base(raiz_estado))


# --- archivo -------------------------------------------------------------------------------


def escribir_archivos(directorio: Path, cajita_id: str, valores: Mapping[str, str]) -> dict[str, Path]:
    """Un fichero 0600 por campo en un directorio 0700. Nunca sobrescribe."""
    directorio.mkdir(parents=True, exist_ok=True)
    os.chmod(directorio, _MODO_DIR)
    rutas: dict[str, Path] = {}
    try:
        for nombre, valor in valores.items():
            ruta = directorio / f"{cajita_id}-{nombre}"
            fd = os.open(ruta, os.O_WRONLY | os.O_CREAT | os.O_EXCL, _MODO_FICHERO)
            rutas[nombre] = ruta
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(valor)
    except OSError:
        borrar_archivos(rutas.values())
        raise CajitaError("no pude escribir el fichero") from None
    return rutas


def borrar_archivos(rutas) -> int:
    n = 0
    for ruta in rutas:
        try:
            Path(ruta).unlink()
            n += 1
        except FileNotFoundError:
            pass
    return n


# --- para pedir_dato ---------------------------------------------------------------------


_TIPO_DE_FORMATO = {
    Formato.CODIGO: {"otp": True, "numerico": True, "secreto": False},
    Formato.ALFANUMERICO: {"otp": True, "secreto": False},
    Formato.TELEFONO: {"secreto": False, "placeholder": "+34…"},
    Formato.TEXTO: {"secreto": False},
}


def campo_para(formato: Formato, etiqueta: str) -> Campo:
    extra = dict(_TIPO_DE_FORMATO[formato])
    return Campo(nombre="valor", etiqueta=_linea(etiqueta, 80) or "Dato",
                 placeholder=extra.pop("placeholder", ""), formato=formato.value, **extra)


def campos_publicos(ficha) -> list[dict]:
    """Lo que la app necesita para pintar la cajita inline y mandar `valores`:
    nombre, etiqueta y tipo de cada campo. Nunca un valor."""
    return [{"nombre": c.nombre, "etiqueta": c.etiqueta, "secreto": c.secreto,
             "otp": c.otp, "numerico": c.numerico} for c in ficha.campos]


def para_solicitud(cajitas: Cajitas, solicitud, ahora: datetime, *, clave_naru=None) -> tuple[Cajita, str]:
    """La cajita de una espera de `pedir_dato`: un campo, el formato pedido y
    el mismo plazo que la espera (con el tope de la cajita)."""
    restante = (solicitud.expira_en - ahora).total_seconds()
    destino = "chrome" if (solicitud.detalle or "") == "chrome" else "dato"
    formato = solicitud.formato
    etiqueta = DESCRIPCION[formato].capitalize()
    return cajitas.crear(
        etiqueta=solicitud.asunto or "Dato", motivo=f"Escribe {DESCRIPCION[formato]}.",
        destino=destino, campos=[campo_para(formato, etiqueta)], ahora=ahora,
        ttl_s=max(TTL_MINIMO_S, int(restante)), solicitud_id=solicitud.id, clave_naru=clave_naru,
        host=_host_del_motivo(solicitud.asunto) if destino == "chrome" else "")


# --- util --------------------------------------------------------------------------------


def _linea(texto, maximo: int) -> str:
    return " ".join(str(texto or "").split())[:maximo]


def _url_https(url: str) -> str:
    url = (url or "").strip()
    if not url:
        return ""
    partes = urlsplit(url)
    if partes.scheme != "https" or not partes.hostname or re.search(r"\s", url):
        raise CajitaError("url de ayuda: solo https://…")
    return url[:500]


def _host_del_motivo(texto: str) -> str:
    """`pedir_dato` deja el host de la pestaña web al final: «… (host)»."""
    m = _HOST.search(texto or "")
    return m.group(1) if m else ""


def _leer_json(ruta: Path) -> dict | None:
    try:
        return json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
