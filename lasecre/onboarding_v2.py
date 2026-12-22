"""El onboarding v2, lado servidor (`docs/lasecre/onboarding-v2.md`).

Cuatro cosas: con qué piensa la secre (`cerebro`), la clave de Composio de la persona,
qué lee (`herramientas`) y el final (`fin`), que la presenta en el chat y enciende la
proactividad. Las herramientas del núcleo (Google, Todoist y GitHub) están aquí; las de
un módulo las trae él (`Modulo.herramientas_onboarding`), y solo salen las que funcionan
en este servidor.

Las claves entran y nunca salen: ni en la respuesta, ni en un error, ni en el log.
Claude va con API key: Anthropic no deja que una app de terceros ofrezca el login de
Claude.ai (code.claude.com/docs/en/legal-and-compliance).
"""

from __future__ import annotations

import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlsplit

from lasecre import onboarding as ob
from lasecre import setup
from lasecre.util.fs import cerrojo

VERSION = 2
COMPOSIO_WEB = setup.COMPOSIO_CLAVES


class Falta(RuntimeError):
    """Antes hay que hacer otra cosa (la clave de Composio): la app enseña su hoja."""

    def __init__(self, que: str, url: str, mensaje: str) -> None:
        super().__init__(mensaje)
        self.que, self.url = que, url


# --- el cerebro --------------------------------------------------------------------------


@dataclass(frozen=True)
class Opcion:
    id: str
    nombre: str
    tipo: str                 # codigo | clave | url
    para: str
    proveedor: str
    donde: str = ""           # dónde se saca la clave
    prefiere: tuple[str, ...] = ()   # qué modelo se elige de los que da el proveedor


OPCIONES: tuple[Opcion, ...] = (
    Opcion("chatgpt", "ChatGPT", "codigo", "Con tu suscripción", setup.CODEX),
    Opcion("claude", "Claude", "clave", "Con tu API key", "anthropic", "https://platform.claude.com/settings/keys",
           (r"^claude-sonnet-", r"^claude-opus-", r"^claude-haiku-")),
    Opcion("gemini", "Gemini", "clave", "Con tu API key", "gemini", "https://aistudio.google.com/apikey",
           (r"^gemini-[\d.]+-flash$", r"^gemini-[\d.]+-pro$", r"^gemini-")),
    Opcion("openrouter", "OpenRouter", "clave", "Muchos modelos con una API key", "openrouter",
           "https://openrouter.ai/settings/keys", (r"^anthropic/claude-sonnet-", r"^openai/gpt-", r"^google/gemini-")),
    Opcion("local", "Modelo local", "url", "Ollama, LM Studio o vLLM en tu servidor", setup.CUSTOM, "", (r".",)),
)
_POR_ID = {o.id: o for o in OPCIONES}
_POR_PROVEEDOR = {o.proveedor: o.id for o in OPCIONES}
# Lo que un proveedor lista y no sirve para conversar, y las variantes que caducan.
_NO_CONVERSA = re.compile(r"embed|rerank|image|vision-only|tts|audio|live|whisper|moderation|guard|preview|:free", re.I)


def _version_de(modelo: str) -> tuple[int, ...]:
    """Los números del nombre, para quedarse con el más nuevo; una fecha no es una versión."""
    return tuple(int(n) if len(n) < 4 else -1 for n in re.findall(r"\d+", modelo))


def recomendar(opcion: Opcion, modelos: list[str]) -> str | None:
    """El modelo con el que se empieza, de los que da el proveedor. Nunca inventa un nombre."""
    sirven = [m for m in modelos if not _NO_CONVERSA.search(m)]
    for patron in opcion.prefiere:
        casan = [m for m in sirven if re.search(patron, m)]
        if casan:
            return casan[0] if opcion.tipo == "url" else max(casan, key=_version_de)
    return sirven[0] if sirven else None


def _cerebro(ent: setup.Entorno) -> dict:
    inst = setup._instancia(ent)
    e = setup._estado_modelo(ent)
    esperando = (e.get("accion_humana") or {}).get("codigo")
    estado = "encendido" if e["estado"] == "hecho" else "conectando" if esperando else "apagado"
    return {"estado": estado, "opcion": _POR_PROVEEDOR.get(inst.modelo_proveedor or "") if inst else None,
            "modelo": inst.modelo if inst else None,
            "detalle": (inst.modelo or "") if estado == "encendido" else "Falta elegir con qué pienso",
            "opciones": [{k: v for k, v in (("id", o.id), ("nombre", o.nombre), ("tipo", o.tipo), ("para", o.para),
                                            ("donde", o.donde)) if v} for o in OPCIONES]}


def cerebro(ent: setup.Entorno, crudo: Any) -> dict:
    """`POST /api/onboarding/cerebro`."""
    datos = crudo if isinstance(crudo, dict) else {}
    opcion = _POR_ID.get(str(datos.get("opcion") or ""))
    if opcion is None:
        raise ob.Invalido("Elige uno de la lista")
    for campo in ("clave", "api", "modelo"):
        if datos.get(campo) is not None and not isinstance(datos[campo], str):
            raise ob.Invalido(f"«{campo}» es texto")
    clave, api = (datos.get("clave") or "").strip(), (datos.get("api") or "").strip().rstrip("/")
    modelo = (datos.get("modelo") or "").strip() or None
    if opcion.tipo == "codigo":
        r = setup.modelo(ent, opcion.proveedor, modelo=modelo)
        accion = r.get("accion_humana") or {}
        if r["estado"] == "hecho":
            return {"ok": True, "estado": "encendido"}
        if accion.get("codigo"):
            return {"ok": True, "estado": "conectando", "url": accion["url"], "codigo": accion["codigo"]}
        raise ob.NoSePuede("ChatGPT no me ha dado el código. Vuelve a intentarlo en un minuto.")
    if opcion.tipo == "clave" and not clave:
        raise ob.Invalido("Falta la clave")
    if opcion.tipo == "url" and not re.match(r"^https?://\S+$", api):
        raise ob.Invalido("Falta la dirección, como http://127.0.0.1:11434/v1")
    if not modelo:
        lista = setup.modelos_disponibles(ent, opcion.proveedor, clave=clave or None, api=api or None)
        if lista["clave"] == "rechazada":
            raise ob.Invalido(f"{opcion.nombre} no acepta esa clave. Cópiala entera y vuelve a pegarla.")
        modelo = recomendar(opcion, lista["modelos"])
        if not modelo:
            raise ob.NoSePuede("En esa dirección no contesta ningún modelo. Tiene que ser la dirección vista "
                               "desde tu servidor." if opcion.tipo == "url" else
                               f"{opcion.nombre} no contesta ahora. Vuelve a intentarlo en un minuto.")
    r = setup.modelo(ent, opcion.proveedor, modelo=modelo, clave=clave or None, api=api or None)
    if r["estado"] != "hecho":
        raise ob.NoSePuede("No he podido dejar puesto el modelo. En tu servidor, «secre doctor» dice por qué.")
    return {"ok": True, "estado": "encendido", "modelo": modelo, "detalle": modelo}


# --- Composio ----------------------------------------------------------------------------


def _clave_composio(ent: setup.Entorno) -> str:
    return (setup.leer_env(ent.env).get("COMPOSIO_API_KEY") or "").strip()


def poner_composio(ent: setup.Entorno, crudo: Any) -> dict:
    clave = crudo.get("clave") if isinstance(crudo, dict) else None
    if not isinstance(clave, str) or not clave.strip():
        raise ob.Invalido("Falta la clave de Composio")
    r = setup.composio(ent, clave.strip())
    if r["estado"] == "hecho":
        return {"ok": True}
    if "no acepta" in r["detalle"] or "no es válida" in r["detalle"]:
        raise ob.Invalido("Composio no acepta esa clave. Cópiala entera y vuelve a pegarla.")
    if r["detalle"] == setup.SOLO_LEE:
        raise ob.Invalido(f"{setup.SOLO_LEE}.")
    raise ob.NoSePuede("Composio no contesta ahora. Vuelve a intentarlo en un minuto.")


# --- las herramientas --------------------------------------------------------------------


@dataclass(frozen=True)
class Herramienta:
    """Un logo de «Tus herramientas». `estado()` da `(estado, detalle, partes)`; `conectar(volver)`,
    lo que la app tiene que hacer. `vuelta(url)` acaba lo que empezó `conectar` cuando el
    navegador vuelve a la app; `token(valor)` es la salida a mano."""

    id: str
    nombre: str
    para: str
    estado: Callable[[], tuple[str, str, list[dict]]]
    conectar: Callable[[str | None], dict]
    tipo: str = "web"
    abre: bool = False        # basta con ella para seguir
    vuelta: Callable[[str], None] | None = None
    token: Callable[[str], None] | None = None


GOOGLE = (("gmail", "Gmail"), ("googlecalendar", "Calendar"))


def _de_composio(ent: setup.Entorno) -> tuple[Herramienta, ...]:
    clave = _clave_composio(ent)
    memoria: dict[str, set[str] | None] = {}

    def conectadas() -> set[str] | None:
        if "x" not in memoria:
            memoria["x"] = setup._conectadas(ent, clave) if clave else set()
        return memoria["x"]

    def enlace(app: str, nombre: str, volver: str | None) -> dict:
        if not clave:
            raise Falta("composio", COMPOSIO_WEB, "Antes necesito tu clave de Composio")
        url = setup._enlace_conexion(ent, clave, app, volver)
        if not url and setup.composio_solo_lee(ent, clave):
            raise Falta("composio", COMPOSIO_WEB, f"{setup.SOLO_LEE}.")
        if not url:
            raise ob.NoSePuede(f"Composio no me ha dado el enlace de {nombre}. Vuelve a intentarlo en un minuto.")
        return {"ok": True, "tipo": "web", "url": url, "vuelta": False}

    def google():
        hay = conectadas()
        if hay is None:
            return "error", "Composio no contesta", [{"id": i, "nombre": n, "ok": False} for i, n in GOOGLE]
        partes = [{"id": i, "nombre": n, "ok": i in hay} for i, n in GOOGLE]
        faltan = [p["nombre"] for p in partes if not p["ok"]]
        if len(faltan) == len(partes):
            return "apagado", "", partes
        return "encendido", f"Falta {faltan[0]}" if faltan else "Gmail y Calendar", partes

    def conectar_google(volver):
        hay = conectadas() or set()
        falta = next(((i, n) for i, n in GOOGLE if i not in hay), None)
        return enlace(*falta, volver) if falta else {"ok": True, "hecho": True}

    def todoist():
        hay = conectadas()
        if hay is None:
            return "error", "Composio no contesta", []
        return ("encendido", "", []) if "todoist" in hay else ("apagado", "", [])

    def conectar_todoist(volver):
        return {"ok": True, "hecho": True} if "todoist" in (conectadas() or set()) else enlace("todoist", "Todoist", volver)

    return (Herramienta("google", "Google", "Leo tu correo y tu calendario.",
                        google, conectar_google, abre=True),
            Herramienta("todoist", "Todoist", "Leo y apunto tus tareas.", todoist, conectar_todoist))


def _github(sondas: ob.Sondas) -> tuple[Herramienta, ...]:
    if not shutil.which("gh"):
        return ()      # sin gh en el servidor no hay forma de entrar: no se enseña

    def conectar(_volver):
        url, detalle = sondas.empezar_github()
        return {"ok": True, "tipo": "codigo", "url": url, "codigo": detalle.removeprefix("Código ").strip()}

    return (Herramienta("github", "GitHub", "Miro tus repositorios y te preparo issues.",
                        lambda: (*sondas.github(), []), conectar, tipo="codigo"),)


def herramientas(ent: setup.Entorno, sondas: ob.Sondas) -> list[Herramienta]:
    from lasecre import modulo as mod

    composio = _de_composio(ent)
    salida = [composio[0]]
    for m in mod.MODULOS.values():
        if m.herramientas_onboarding is None:
            continue
        try:
            salida.extend(m.herramientas_onboarding(ent))
        except Exception:  # noqa: BLE001 — un módulo roto no tumba el onboarding
            continue
    return [*salida, *composio[1:], *_github(sondas)]


def _vista(h: Herramienta, conectando: dict, ahora) -> dict:
    try:
        estado, detalle, partes = h.estado()
    except Exception as exc:  # noqa: BLE001 — una sonda rota apaga su logo, no el onboarding
        estado, detalle, partes = "error", f"No he podido mirarlo ({type(exc).__name__})", []
    if estado == "apagado" and ob._vigente(conectando.get(h.id), ahora):
        estado = "conectando"
    if estado == "encendido":
        detalle = detalle or "Conectado"
    v = {"id": h.id, "nombre": h.nombre, "para": h.para, "tipo": h.tipo, "estado": estado, "detalle": detalle, "abre": h.abre}
    return {**v, "partes": partes} if partes else v


def estado(ent: setup.Entorno, sondas: ob.Sondas) -> dict:
    """Lo que añade la v2 a `GET /api/onboarding`."""
    ahora = ob._ahora()
    conectando = ob._leer(ent.raiz)["conectando"]
    cer = _cerebro(ent)
    vistas = [_vista(h, conectando, ahora) for h in herramientas(ent, sondas)]
    lee_algo = any(v["abre"] and v["estado"] == "encendido" for v in vistas)
    pensando = cer["estado"] == "encendido"
    inst = setup._instancia(ent)
    nombre = ((inst.dueno_nombre if inst else None) or "").split(" ")[0]
    return {"v": VERSION, "nombre": nombre, "paso": "cerebro" if not pensando else "listo" if lee_algo else "herramientas",
            "puede_seguir": pensando and lee_algo, "composio": bool(_clave_composio(ent)), "cerebro": cer,
            "herramientas": vistas}


def _una(ent: setup.Entorno, sondas: ob.Sondas, id_: str) -> Herramienta:
    h = next((h for h in herramientas(ent, sondas) if h.id == id_), None)
    if h is None:
        raise ob.Invalido("Eso no se puede conectar en este servidor")
    return h


def _marcar(raiz: Path, id_: str, puesto: bool) -> None:
    with cerrojo(Path(raiz) / "onboarding.lock"):
        datos = ob._leer(raiz)
        if puesto:
            datos["conectando"][id_] = {"desde": ob._ahora().isoformat(timespec="seconds"), "detalle": ""}
        elif datos["conectando"].pop(id_, None) is None:
            return
        ob._guardar(raiz, datos)


def conectar(ent: setup.Entorno, sondas: ob.Sondas, id_: str, volver: str | None) -> dict:
    r = _una(ent, sondas, id_).conectar(volver)
    _marcar(ent.raiz, id_, not r.get("hecho"))
    return r


def vuelta(ent: setup.Entorno, sondas: ob.Sondas, id_: str, crudo: Any) -> dict:
    h = _una(ent, sondas, id_)
    url = crudo.get("url") if isinstance(crudo, dict) else None
    if h.vuelta is None or not isinstance(url, str) or urlsplit(url).scheme != "secre" or len(url) > 4096:
        raise ob.Invalido("Esa vuelta no es de aquí")
    try:
        h.vuelta(url)
    finally:
        _marcar(ent.raiz, id_, False)
    return {"ok": True, "hecho": True}


def token(ent: setup.Entorno, sondas: ob.Sondas, id_: str, crudo: Any) -> dict:
    h = _una(ent, sondas, id_)
    valor = crudo.get("token") if isinstance(crudo, dict) else None
    if h.token is None or not isinstance(valor, str) or not valor.strip():
        raise ob.Invalido("Falta la clave")
    h.token(valor.strip())
    _marcar(ent.raiz, id_, False)
    return {"ok": True, "hecho": True}


# --- el final ----------------------------------------------------------------------------


def fin(ent: setup.Entorno, sondas: ob.Sondas) -> dict:
    """La presentación al momento; después, el gateway se reinicia para ver las claves nuevas
    (las lee al arrancar) y el lector pasa por lo conectado."""
    from lasecre import presentacion, unidades_nucleo

    e = estado(ent, sondas)
    if not e["puede_seguir"]:
        raise ob.NoSePuede("Falta elegir con qué pienso" if e["paso"] == "cerebro" else
                           "Conecta Google o tu universidad: sin eso no tengo nada que leer")
    if any(v["id"] == "todoist" and v["estado"] == "encendido" for v in e["herramientas"]):
        setup.modulos(ent, activar=["tareas"])   # sus herramientas del chat
    ya = ob._leer(ent.raiz)["hecho"]
    ob.fin(ent.raiz)
    if ya:
        return {"ok": True}
    nombres = [p["nombre"] for v in e["herramientas"] if v["estado"] == "encendido"
               for p in (v.get("partes") or [{"nombre": v["nombre"], "ok": True}]) if p["ok"]]
    presentacion.presentar(ent.raiz, e["nombre"], nombres)
    gestor = ent.gestor()
    if gestor.instalada(setup.GATEWAY):
        gestor.reiniciar([setup.GATEWAY])
    if gestor.instalada(unidades_nucleo.LECTOR):
        gestor.arrancar(unidades_nucleo.LECTOR)
    return {"ok": True}
