"""Issues automáticos: cuando algo falla, la secre redacta el issue y su dueño decide.

`docs/lasecre/plan-instalar.md` §5, con lo que decidió el padre el martes 15 de diciembre de 2026:
sin OAuth App propia. Si el usuario tiene `gh` con sesión, se publica con `gh` y con su cuenta,
después de su aprobación (la de siempre, desde el iPhone). Si no, el borrador se queda en la app
con «Abrir en GitHub»: la URL `issues/new` con el título y el cuerpo ya limpios.

El cuerpo se arma con **lista blanca**, no limpiando texto libre: versión, canal, fase, ids de
los chequeos que fallan, tipo de excepción y los frames que están dentro de `lasecre/` o del
plugin. Lo poco que es texto (el motivo, lo que cuenta el usuario) pasa por `anonimizar()`, que es
determinista: correos, teléfonos, IBAN, tokens, IPs, nombres `*.ts.net`, la carpeta personal,
las consultas de las URL y los nombres que la instancia conoce.

Cada borrador lleva una **firma** (hash del tipo y de dónde falló). Con la misma firma y versión
no se repite, como mucho hay 3 al día, y antes de abrir uno se busca uno abierto con esa firma:
si existe, se propone un comentario en vez de un issue nuevo.

Los borradores viven en `<raiz>/issues/<id>.json` (0600).
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import secrets
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

from lasecre.util.fs import cerrojo, escribir_atomico

CARPETA = "issues"
MAX_AL_DIA = 3
MAX_URL = 7000          # GitHub corta las URL largas de issues/new
MAX_TEXTO = 1500
ESTADOS = ("borrador", "esperando", "publicado", "descartado")
TIPOS = {"actualizacion": "Una actualización falló y volvió atrás",
         "doctor": "Un chequeo de secre doctor ha empezado a fallar",
         "excepcion": "Un error sin capturar que se repite",
         "usuario": "Algo que falla, según quien la usa"}
_DEFECTO = Path(__file__).resolve().parent.parent / "config" / "lasecre" / "issues.json"

_CORREO = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_TELEFONO = re.compile(r"(?<![\w])(?:\+\d{1,3}[\s.-]?)?(?:\d[\s.-]?){8,12}\d(?![\w])")
_IBAN = re.compile(r"\b[A-Z]{2}\d{2}(?:\s?[A-Z0-9]{4}){3,7}(?:\s?[A-Z0-9]{1,4})?\b")
_TOKEN = re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|sk-[A-Za-z0-9_-]{16,}|xox[abpr]-[A-Za-z0-9-]{10,}"
                    r"|AKIA[0-9A-Z]{16}|eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"
                    r"|[A-Za-z0-9_\-]{32,}|[a-f0-9]{24,})\b")
_IPV4 = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
_IPV6 = re.compile(r"\b(?:[0-9a-fA-F]{1,4}:){3,7}[0-9a-fA-F]{1,4}\b")
_TSNET = re.compile(r"\b[\w-]+(?:\.[\w-]+)*\.ts\.net\b")
_CASA = re.compile(r"/(?:home|Users)/[^/\s]+")
_QUERY = re.compile(r"(https?://[^\s?#]+)\?[^\s#]*")


class ErrorIssue(RuntimeError):
    """No se puede; el mensaje se enseña tal cual."""


def _ahora() -> datetime:
    return datetime.now(timezone.utc)


def repo_defecto(ruta: Path = _DEFECTO) -> str:
    """`repo` si está; si no, `<cuenta>/lasecre` (el repo público en la cuenta del autor); si no, vacío."""
    try:
        datos = json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    if not isinstance(datos, dict):
        return ""
    repo = str(datos.get("repo") or "").strip()
    cuenta = str(datos.get("cuenta") or "").strip()
    return repo or (f"{cuenta}/lasecre" if cuenta else "")


# --- limpiar -------------------------------------------------------------------------------


def anonimizar(texto: str, nombres: Iterable[str] = ()) -> str:
    """Quita lo personal de un texto. El orden importa: primero lo más específico."""
    t = str(texto or "")
    t = _QUERY.sub(r"\1?…", t)
    t = _CORREO.sub("[correo]", t)
    t = _TSNET.sub("[máquina]", t)
    t = _CASA.sub("~", t)
    t = _IBAN.sub("[iban]", t)
    t = _TOKEN.sub("[token]", t)
    t = _IPV6.sub("[ip]", t)
    t = _IPV4.sub("[ip]", t)
    t = _TELEFONO.sub("[teléfono]", t)
    for nombre in sorted({n.strip() for n in nombres if n and len(n.strip()) >= 3}, key=len, reverse=True):
        t = re.sub(rf"(?<!\w){re.escape(nombre)}(?!\w)", "[nombre]", t, flags=re.IGNORECASE)
    return t[:MAX_TEXTO]


def _frames(frames) -> list[str]:
    """Solo los frames de lasecre (o del plugin), con la ruta relativa al repo."""
    salida = []
    for f in frames or []:
        if not isinstance(f, dict):
            continue
        fichero = str(f.get("fichero") or "")
        m = re.search(r"((?:lasecre|plugin/lasecre|modulos/lasecre_\w+)/[\w/.-]+\.py)$", fichero)
        if not m:
            continue
        linea = f.get("linea")
        funcion = re.sub(r"[^\w.<>]", "", str(f.get("funcion") or ""))[:60]
        salida.append(f"{m.group(1)}:{int(linea) if str(linea).isdigit() else '?'} en {funcion or '?'}")
    return salida[-12:]


def _id_chequeo(x) -> str | None:
    x = str(x)
    return x if re.fullmatch(r"[a-z0-9_.-]{1,40}", x) else None


# --- borradores ------------------------------------------------------------------------------


@dataclass
class Borrador:
    id: str
    firma: str
    tipo: str
    titulo: str
    cuerpo: str
    version: str
    creado: str
    estado: str = "borrador"
    repo: str = ""
    url: str = ""
    comentar_en: int | None = None

    def para_app(self) -> dict:
        d = asdict(self)
        d["abrir_en_github"] = url_nuevo(self.repo, self) if self.repo else None
        return d


class Borradores:
    def __init__(self, raiz: Path) -> None:
        self.dir = Path(raiz) / CARPETA

    def _ruta(self, id_: str) -> Path:
        if not re.fullmatch(r"[a-z0-9]{8,16}", id_):
            raise ErrorIssue("ese borrador no existe")
        return self.dir / f"{id_}.json"

    def leer(self, id_: str) -> Borrador:
        try:
            return Borrador(**json.loads(self._ruta(id_).read_text(encoding="utf-8")))
        except (OSError, ValueError, TypeError):
            raise ErrorIssue("ese borrador no existe") from None

    def guardar(self, b: Borrador) -> None:
        self.dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        escribir_atomico(self._ruta(b.id), json.dumps(asdict(b), ensure_ascii=False, indent=2) + "\n", modo=0o600)

    def listar(self) -> list[Borrador]:
        salida = []
        for ruta in sorted(self.dir.glob("*.json")) if self.dir.exists() else []:
            try:
                salida.append(Borrador(**json.loads(ruta.read_text(encoding="utf-8"))))
            except (OSError, ValueError, TypeError):
                continue
        return sorted(salida, key=lambda b: b.creado, reverse=True)

    def cerrojo(self):
        self.dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        return cerrojo(self.dir / ".lock")


def firma(tipo: str, contexto: dict) -> str:
    exc = contexto.get("excepcion") if isinstance(contexto.get("excepcion"), dict) else {}
    partes = [tipo, str(contexto.get("fase") or ""), str(exc.get("tipo") or ""),
              *_frames(exc.get("frames")), *sorted(filter(None, map(_id_chequeo, contexto.get("chequeos") or [])))]
    if tipo == "actualizacion":
        partes.append(re.sub(r"\d+", "N", str(contexto.get("motivo") or "")))
    if tipo == "usuario":  # «Esto falló» con otro motivo es otro fallo
        partes.append(re.sub(r"\s+", " ", str(contexto.get("descripcion") or "")).strip().lower()[:200])
    return hashlib.sha256("\n".join(partes).encode()).hexdigest()[:12]


def redactar(raiz: Path, tipo: str, contexto: dict, *, nombres: Iterable[str] = (), repo: str | None = None,
             ahora: datetime | None = None) -> Borrador | None:
    """Un borrador nuevo, o None si ya hay uno igual para esta versión o se pasó del tope del día."""
    if tipo not in TIPOS:
        raise ErrorIssue(f"tipo de issue desconocido: {tipo}")
    ahora = ahora or _ahora()
    nombres = list(nombres)
    version = re.sub(r"[^\w.+-]", "", str(contexto.get("version") or "?"))[:60]
    f = firma(tipo, contexto)
    almacen = Borradores(raiz)
    with almacen.cerrojo():
        previos = almacen.listar()
        if any(b.firma == f and b.version == version and b.estado != "descartado" for b in previos):
            return None
        hoy = [b for b in previos if ahora - datetime.fromisoformat(b.creado) < timedelta(days=1)]
        if len(hoy) >= MAX_AL_DIA:
            return None
        motivo = anonimizar(contexto.get("motivo") or "", nombres)
        resumen = (motivo or TIPOS[tipo]).split("\n")[0][:80]
        titulo = f"[auto] {TIPOS[tipo]}: {resumen}"[:120]
        b = Borrador(id=secrets.token_hex(6), firma=f, tipo=tipo, titulo=titulo,
                     cuerpo=_cuerpo(tipo, contexto, motivo, nombres, version, f), version=version,
                     creado=ahora.isoformat(timespec="seconds"), repo=repo if repo is not None else repo_defecto())
        almacen.guardar(b)
        return b


def _cuerpo(tipo: str, contexto: dict, motivo: str, nombres: list[str], version: str, f: str) -> str:
    canal = contexto.get("canal") if contexto.get("canal") in ("nightly", "estable") else None
    lineas = [f"**Qué ha pasado:** {TIPOS[tipo]}." + (f" {motivo}" if motivo else ""), "",
              f"- Versión: `{version}`" + (f" (canal {canal})" if canal else ""),
              f"- Sistema: {platform.system()} {_version_kernel()}, "
              f"Python {platform.python_version()}"]
    desde = re.sub(r"[^\w.+-]", "", str(contexto.get("desde") or ""))[:60]
    if desde:
        lineas.append(f"- Venía de: `{desde}`")
    fase = re.sub(r"[^\w]", "", str(contexto.get("fase") or ""))[:30]
    if fase:
        lineas.append(f"- Fase: `{fase}`")
    chequeos = sorted(filter(None, map(_id_chequeo, contexto.get("chequeos") or [])))
    if chequeos:
        lineas.append("- Chequeos de `secre doctor` que fallan: " + ", ".join(f"`{c}`" for c in chequeos))
    exc = contexto.get("excepcion") if isinstance(contexto.get("excepcion"), dict) else {}
    tipo_exc = re.sub(r"[^\w.]", "", str(exc.get("tipo") or ""))[:80]
    if tipo_exc:
        lineas.append(f"- Excepción: `{tipo_exc}`")
        frames = _frames(exc.get("frames"))
        if frames:
            lineas += ["", "```", *frames, "```"]
    descripcion = anonimizar(contexto.get("descripcion") or "", nombres)
    if descripcion:
        lineas += ["", "**Lo que cuenta quien la usa:**", "", "> " + descripcion.replace("\n", "\n> ")]
    lineas += ["", "---", f"Firma: `{f}`. Lo ha redactado la secre de quien lo abre, sin datos personales, "
               "y su dueño lo ha leído y aprobado antes de publicarlo."]
    return "\n".join(lineas)


def _version_kernel() -> str:
    m = re.match(r"\d+(?:\.\d+){0,2}", platform.release())
    return m.group(0) if m else "?"


def url_nuevo(repo: str, b: Borrador, maximo: int = MAX_URL) -> str:
    """`https://github.com/<repo>/issues/new?title=…&body=…`, recortando el cuerpo si no cabe en `maximo`."""
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", repo or ""):
        return ""
    base = f"https://github.com/{repo}/issues/new?title={quote(b.titulo)}&body="
    cuerpo = b.cuerpo
    while len(base) + len(quote(cuerpo)) > maximo and len(cuerpo) > 200:
        cuerpo = cuerpo[: int(len(cuerpo) * 0.8)].rstrip() + "\n\n(recortado)"
    return base + quote(cuerpo)


# --- gh ----------------------------------------------------------------------------------------


Ejecutar = Callable[[list[str], str | None], tuple[int, str]]


def ejecutar_gh(args: list[str], entrada: str | None = None) -> tuple[int, str]:
    import shutil
    import subprocess

    gh = os.environ.get("LASECRE_GH") or shutil.which("gh")
    if not gh:
        return 127, "sin gh"
    try:
        r = subprocess.run([gh, *args], input=entrada, capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 127, type(exc).__name__
    return r.returncode, (r.stdout + r.stderr)


def gh_con_sesion(gh: Ejecutar = ejecutar_gh) -> bool:
    codigo, _ = gh(["auth", "status", "--hostname", "github.com"], None)
    return codigo == 0


def buscar_igual(repo: str, f: str, gh: Ejecutar = ejecutar_gh) -> int | None:
    codigo, salida = gh(["issue", "list", "--repo", repo, "--state", "open", "--search", f"{f} in:body",
                         "--json", "number", "--limit", "1"], None)
    if codigo != 0:
        return None
    try:
        datos = json.loads(salida)
        return int(datos[0]["number"]) if datos else None
    except (ValueError, KeyError, IndexError, TypeError):
        return None


def texto_aprobacion(b: Borrador) -> str:
    """Lo que ve el dueño en la aprobación: exactamente lo que se va a publicar, y dónde."""
    # La tarjeta dice «Voy a enviar <esto>. Míralo antes: … ¿Lo envío?» (aprobaciones.texto_app).
    if b.comentar_en:
        return (f"un comentario en el issue {b.repo}#{b.comentar_en}, que ya tiene la misma firma, con tu "
                f"cuenta de GitHub. Esto es lo que se publica:\n\n{_comentario(b)}")[:2900]
    return (f"un informe del fallo a GitHub ({b.repo}), con tu cuenta. Esto es exactamente lo que se "
            f"publica:\n\n{b.titulo}\n\n{b.cuerpo}")[:2900]


def _comentario(b: Borrador) -> str:
    return f"A mí también me pasa, con la versión `{b.version}`. Firma: `{b.firma}`."


def publicar(raiz: Path, id_: str, *, aprobar: Callable[[str], bool], gh: Ejecutar = ejecutar_gh) -> dict:
    """Pide la aprobación con el texto exacto y, solo con un sí, lo publica con `gh`."""
    almacen = Borradores(raiz)
    b = almacen.leer(id_)
    if b.estado == "publicado":
        return {"ok": True, "estado": "publicado", "url": b.url}
    if b.estado == "descartado":
        raise ErrorIssue("ese borrador está descartado")
    if not b.repo:
        raise ErrorIssue("no hay repo de destino para los issues (config/lasecre/issues.json)")
    if not gh_con_sesion(gh):
        raise ErrorIssue("gh no tiene sesión en este ordenador: usa «Abrir en GitHub»")
    b.comentar_en = buscar_igual(b.repo, b.firma, gh)
    b.estado = "esperando"
    almacen.guardar(b)
    if not aprobar(texto_aprobacion(b)):
        b.estado = "borrador"
        almacen.guardar(b)
        return {"ok": False, "estado": "borrador", "detalle": "No se ha aprobado: sigue como borrador"}
    if b.comentar_en:
        codigo, salida = gh(["issue", "comment", str(b.comentar_en), "--repo", b.repo, "--body-file", "-"],
                            _comentario(b))
    else:
        codigo, salida = gh(["issue", "create", "--repo", b.repo, "--title", b.titulo, "--body-file", "-"], b.cuerpo)
    if codigo != 0:
        b.estado = "borrador"
        almacen.guardar(b)
        raise ErrorIssue("gh no ha podido publicarlo; sigue como borrador")
    m = re.search(r"https://github\.com/\S+", salida)
    b.url, b.estado = (m.group(0) if m else ""), "publicado"
    almacen.guardar(b)
    return {"ok": True, "estado": "publicado", "url": b.url}


def descartar(raiz: Path, id_: str) -> dict:
    almacen = Borradores(raiz)
    b = almacen.leer(id_)
    if b.estado == "publicado":
        raise ErrorIssue("ya está publicado")
    b.estado = "descartado"
    almacen.guardar(b)
    return {"ok": True, "estado": "descartado"}


def nombres_conocidos(raiz: Path) -> list[str]:
    """Los nombres que la instancia sabe de su dueño, para quitarlos del texto."""
    nombres: list[str] = []
    try:
        from lasecre import instancia

        inst = instancia.leer(raiz)
        if inst:
            nombres += [inst.dueno_nombre or "", (inst.dueno_login or "").split("@")[0]]
    except Exception:  # noqa: BLE001
        pass
    try:
        perfil = json.loads((Path(raiz) / "onboarding.json").read_text(encoding="utf-8")).get("perfil") or {}
        nombres.append(perfil.get("nombre") or "")
    except (OSError, ValueError, AttributeError):
        pass
    for parte in list(nombres):
        nombres += parte.split()
    return [n for n in nombres if n]
