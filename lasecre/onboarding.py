"""El onboarding, lado ordenador (`docs/lasecre/contratos-app.md` §2).

Después de emparejar, la app enseña un quiz de cinco preguntas y un mapa de conexiones que se
encienden en directo. Aquí vive lo del ordenador:

- `estado()` → `GET /api/onboarding`: `hecho`, `perfil` y los `nodos` calculados en el momento;
- `guardar_perfil()` → `PUT /api/onboarding/perfil`;
- `conectar()` → `POST /api/onboarding/nodos/<id>/conectar`: deja el nodo en `conectando` y da,
  si hace falta, la URL que tiene que abrir el iPhone;
- `fin()` → `POST /api/onboarding/fin`;
- `Vigilante` → el SSE: mientras haya un nodo en `conectando`, mira cada pocos segundos si ya
  está encendido y manda `event: conexion` con el nodo, sin que nadie pulse «Ya está».

Ningún secreto pasa por aquí ni por la app: la clave del modelo y la de Composio se escriben en la
web de bienvenida del ordenador (`asistente_web`), y GitHub entra con `gh auth login` (su propio
flujo de dispositivo, sin OAuth App propia).

Los nodos se calculan con sondas (`Sondas`): los tests ponen las suyas.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

from lasecre.util.fs import cerrojo, escribir_atomico

FICHERO = "onboarding.json"
DEDICACION = ("estudio", "trabajo", "las_dos")
PRIMERO = ("plazos", "correo", "organizar", "otro")
ESTADOS = ("apagado", "conectando", "encendido", "error")
# Los del núcleo. Los de los módulos (una universidad, un banco…) los traen ellos (`NodoModulo`).
NODOS = ("ordenador", "modelo", "correo", "calendario", "github")
TIPOS = {"modelo": "clave", "correo": "oauth", "calendario": "oauth", "github": "oauth"}
CONECTANDO_MAX = timedelta(minutes=15)
DISPOSITIVO_GITHUB = "https://github.com/login/device"
_GH_CODIGO = re.compile(r"\b([A-Z0-9]{4}-[A-Z0-9]{4})\b")


class Invalido(ValueError):
    """Lo que manda la app no vale; el mensaje dice qué."""


class NoSePuede(RuntimeError):
    """El nodo no se puede conectar desde aquí; el mensaje se enseña tal cual."""


def _ahora() -> datetime:
    return datetime.now(timezone.utc)


# --- lo guardado -------------------------------------------------------------------------


def _leer(raiz: Path) -> dict:
    try:
        datos = json.loads((Path(raiz) / FICHERO).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        datos = {}
    if not isinstance(datos, dict):
        datos = {}
    return {"hecho": bool(datos.get("hecho")), "perfil": datos.get("perfil") if isinstance(datos.get("perfil"), dict) else {},
            "conectando": datos.get("conectando") if isinstance(datos.get("conectando"), dict) else {}}


def _guardar(raiz: Path, datos: dict) -> None:
    escribir_atomico(Path(raiz) / FICHERO, json.dumps(datos, ensure_ascii=False, indent=2) + "\n", modo=0o600)


def validar_perfil(crudo) -> dict:
    if not isinstance(crudo, dict):
        raise Invalido("el perfil es un objeto")
    perfil: dict = {}
    nombre = crudo.get("nombre")
    if nombre is not None:
        if not isinstance(nombre, str) or len(nombre.strip()) > 60:
            raise Invalido("«nombre» es texto de hasta 60 caracteres")
        if nombre.strip():
            perfil["nombre"] = " ".join(nombre.split())
    for campo, valores in (("dedicacion", DEDICACION), ("primero", PRIMERO)):
        v = crudo.get(campo)
        if v is None:
            continue
        if v not in valores:
            raise Invalido(f"«{campo}» es uno de: {', '.join(valores)}")
        perfil[campo] = v
    tecnico = crudo.get("tecnico")
    if tecnico is not None:
        if not isinstance(tecnico, bool):
            raise Invalido("«tecnico» es true o false")
        perfil["tecnico"] = tecnico
    # `centro` lo mandaba la app de antes; ya no se pregunta (contratos-app §2.1) y se ignora.
    desconocidos = set(crudo) - {"nombre", "dedicacion", "centro", "primero", "tecnico"}
    if desconocidos:
        raise Invalido(f"campos que no conozco: {', '.join(sorted(desconocidos))}")
    return perfil


# --- las sondas --------------------------------------------------------------------------


@dataclass(frozen=True)
class NodoModulo:
    """Un nodo que trae un módulo (contratos-app §2.1). `sonda` da `(estado, detalle)`;
    `conectar` lo prepara en el ordenador (p. ej. activa el módulo) y da el detalle: la app
    abre la página del ordenador. `para`: con qué dedicaciones del perfil se recomienda."""

    id: str
    nombre: str
    modulo: str
    sonda: Callable[[], tuple[str, str]]
    conectar: Callable[[], str]
    icono: str = "plug"
    espera: str = ""
    ficha: dict = field(default_factory=dict)
    para: tuple[str, ...] = ()
    tipo: str = "web"


@dataclass
class Sondas:
    """Cada una devuelve `(estado, detalle)` de su nodo. Las de verdad salen de `de_verdad()`."""

    ordenador: Callable[[], tuple[str, str]]
    modelo: Callable[[], tuple[str, str]]
    apps: Callable[[], dict[str, bool] | None]          # {"gmail": True, "googlecalendar": False}; None: sin Composio
    github: Callable[[], tuple[str, str]]
    # conectar: lo que hay que abrir (URL) o None
    url_ordenador: Callable[[], str | None] = lambda: None
    enlace_app: Callable[[str, str | None], str | None] = lambda app, volver: None
    modulos: Callable[[], list[NodoModulo]] = lambda: []
    empezar_github: Callable[[], tuple[str, str]] = lambda: (DISPOSITIVO_GITHUB, "")
    extra: dict = field(default_factory=dict)


def de_verdad(raiz: Path) -> Sondas:
    """Las sondas contra lo que hay en este ordenador (setup, Composio, módulos, `gh`)."""
    from lasecre import instancia as inst_mod
    from lasecre import setup

    ent = setup.Entorno.desde_os()

    def ordenador():
        n = len(ent._dispositivos().lista())
        return ("encendido", "Emparejado") if n else ("apagado", "Sin iPhone emparejado")

    def modelo():
        e = setup._estado_modelo(ent)
        if e["estado"] == "hecho":
            inst = inst_mod.leer(ent.raiz)
            return "encendido", _nombre_modelo(inst.modelo_proveedor if inst else "", inst.modelo if inst else "")
        return "apagado", e.get("detalle") or "Sin modelo"

    def apps():
        r = setup.apps(ent, crear_enlace=False)
        return None if r["estado"] in ("pendiente", "error") and "apps" not in r else \
            {app: e == "conectado" for app, e in (r.get("apps") or {}).items()}

    def modulos():
        from lasecre import modulo as mod

        salida: list[NodoModulo] = []
        for m in mod.MODULOS.values():
            if m.onboarding is None:
                continue
            try:
                salida.extend(m.onboarding(ent))
            except Exception:  # noqa: BLE001 — un módulo roto no tumba el onboarding
                continue
        return salida

    def github():
        gh = shutil.which("gh")
        if not gh:
            return "apagado", "Falta gh en tu ordenador"
        r = subprocess.run([gh, "auth", "status", "--hostname", "github.com"], capture_output=True, text=True, timeout=15)
        if r.returncode != 0:
            return "apagado", "Sin cuenta"
        m = re.search(r"account (\S+)", r.stdout + r.stderr)
        return "encendido", f"@{m.group(1)}" if m else "Conectado"

    def url_ordenador():
        inst = inst_mod.leer(ent.raiz)
        return (inst.url.rstrip("/") + "/") if inst and inst.url else None

    def enlace_app(app, volver):
        r = setup.apps(ent, conectar=app, volver=volver)
        accion = r.get("accion_humana") or {}
        if accion.get("url"):
            return accion["url"]
        if r["estado"] == "hecho" or (r.get("apps") or {}).get(app) == "conectado":
            return None
        raise NoSePuede(r.get("detalle") or "Composio no me ha dado el enlace")

    def empezar_github():
        gh = shutil.which("gh")
        if not gh:
            raise NoSePuede("Falta gh (GitHub CLI) en tu ordenador: instálalo y vuelve a intentarlo")
        proc = subprocess.Popen([gh, "auth", "login", "--hostname", "github.com", "--git-protocol", "https", "--web",
                                 "--skip-ssh-key"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, env={**_env_sin_navegador()})
        codigo = ""
        limite = time.monotonic() + 20
        while time.monotonic() < limite and proc.stdout is not None:
            linea = proc.stdout.readline()
            if not linea:
                break
            m = _GH_CODIGO.search(linea)
            if m:
                codigo = m.group(1)
                break
        if not codigo:
            proc.kill()
            raise NoSePuede("gh no me ha dado el código de GitHub")
        try:  # gh espera un Intro antes de «abrir» el navegador; aquí no hay navegador que abrir
            if proc.stdin:
                proc.stdin.write("\n")
                proc.stdin.flush()
        except OSError:
            pass
        return DISPOSITIVO_GITHUB, f"Código {codigo}"

    return Sondas(ordenador=ordenador, modelo=modelo, apps=apps, github=github,
                  url_ordenador=url_ordenador, enlace_app=enlace_app, modulos=modulos,
                  empezar_github=empezar_github)


def _env_sin_navegador() -> dict:
    import os

    return {**os.environ, "BROWSER": "true", "GH_PROMPT_DISABLED": "", "NO_COLOR": "1"}


def _nombre_modelo(proveedor: str, modelo: str) -> str:
    bonitos = {"openai-codex": "ChatGPT", "anthropic": "Claude", "gemini": "Gemini", "openrouter": "OpenRouter",
               "deepseek": "DeepSeek"}
    return bonitos.get(proveedor, modelo or proveedor or "Modelo")


# --- los nodos ---------------------------------------------------------------------------


def _recomendados(perfil: dict) -> list[str]:
    """La secre decide qué nodos enseña según el perfil (contrato §2.1)."""
    nodos = ["ordenador", "modelo", "correo", "calendario"]
    if perfil.get("tecnico"):
        nodos.append("github")
    return nodos


def _nodo(id_: str, estado: str, detalle: str) -> dict:
    nodo = {"id": id_, "estado": estado, "requerido": id_ in ("ordenador", "modelo")}
    if detalle:
        nodo["detalle"] = detalle
    if id_ in TIPOS:
        nodo["conectar"] = {"tipo": TIPOS[id_]}
    return nodo


def nodos(raiz: Path, sondas: Sondas, ahora: datetime | None = None) -> list[dict]:
    ahora = ahora or _ahora()
    datos = _leer(raiz)
    conectando = {k: v for k, v in datos["conectando"].items() if _vigente(v, ahora)}
    apps = None
    salida = []
    for id_ in _recomendados(datos["perfil"]):
        try:
            if id_ == "ordenador":
                estado, detalle = sondas.ordenador()
            elif id_ == "modelo":
                estado, detalle = sondas.modelo()
            elif id_ in ("correo", "calendario"):
                if apps is None:
                    apps = sondas.apps() or {}
                app = "gmail" if id_ == "correo" else "googlecalendar"
                estado = "encendido" if apps.get(app) else "apagado"
                detalle = ("Gmail" if id_ == "correo" else "Google Calendar") if estado == "encendido" else "Va con Google"
            else:
                estado, detalle = sondas.github()
        except Exception as exc:  # noqa: BLE001 — una sonda rota apaga su nodo, no el onboarding
            estado, detalle = "error", f"No he podido mirarlo ({type(exc).__name__})"
        if estado != "encendido" and id_ in conectando:
            estado = "conectando"
            detalle = conectando[id_].get("detalle") or detalle
        salida.append(_nodo(id_, estado, detalle))
    dedicacion = datos["perfil"].get("dedicacion")
    for n in _de_modulos(sondas):
        try:
            estado, detalle = n.sonda()
        except Exception as exc:  # noqa: BLE001
            estado, detalle = "error", f"No he podido mirarlo ({type(exc).__name__})"
        if estado != "encendido" and n.id in conectando:
            estado = "conectando"
            detalle = conectando[n.id].get("detalle") or detalle
        nodo = _nodo(n.id, estado, detalle)
        nodo.update({"conectar": {"tipo": n.tipo}, "nombre": n.nombre, "modulo": n.modulo, "icono": n.icono,
                     "recomendado": bool(dedicacion and dedicacion in n.para)})
        if n.espera:
            nodo["espera"] = n.espera
        if n.ficha:
            nodo["ficha"] = dict(n.ficha)
        salida.append(nodo)
    return salida


def _de_modulos(sondas: Sondas) -> list[NodoModulo]:
    """Los nodos de los módulos, sin repetir un id del núcleo ni de otro módulo."""
    vistos, salida = set(NODOS), []
    try:
        nodos_modulos = sondas.modulos() or []
    except Exception:  # noqa: BLE001
        return []
    for n in nodos_modulos:
        if n.id not in vistos:
            vistos.add(n.id)
            salida.append(n)
    return salida


def _vigente(marca, ahora: datetime) -> bool:
    try:
        return ahora - datetime.fromisoformat(marca["desde"]) < CONECTANDO_MAX
    except (KeyError, TypeError, ValueError):
        return False


# --- la API --------------------------------------------------------------------------------


def estado(raiz: Path, sondas: Sondas) -> dict:
    datos = _leer(raiz)
    return {"ok": True, "hecho": datos["hecho"], "perfil": datos["perfil"], "nodos": nodos(raiz, sondas)}


def guardar_perfil(raiz: Path, crudo) -> dict:
    perfil = validar_perfil(crudo)
    with cerrojo(Path(raiz) / "onboarding.lock"):
        datos = _leer(raiz)
        datos["perfil"] = perfil
        _guardar(raiz, datos)
    return {"ok": True, "perfil": perfil}


def conectar(raiz: Path, id_: str, sondas: Sondas, volver: str | None = None) -> dict:
    del_modulo = {n.id: n for n in _de_modulos(sondas)}.get(id_)
    if id_ not in TIPOS and del_modulo is None:
        raise Invalido(f"no sé conectar «{id_}»")
    url: str | None = None
    detalle = ""
    if id_ == "modelo":
        url = sondas.url_ordenador()
        if not url:
            raise NoSePuede("Tu ordenador aún no tiene dirección: secre setup servicios")
        detalle = "Elígelo en tu ordenador"
    elif id_ in ("correo", "calendario"):
        if sondas.apps() is None:
            url = sondas.url_ordenador()
            detalle = "Primero la clave de Composio, en tu ordenador"
        else:
            url = sondas.enlace_app("gmail" if id_ == "correo" else "googlecalendar", volver)
            detalle = "Esperando a Google"
    elif del_modulo is not None:
        detalle = del_modulo.conectar()
        url = sondas.url_ordenador()
    else:
        url, detalle = sondas.empezar_github()
    with cerrojo(Path(raiz) / "onboarding.lock"):
        datos = _leer(raiz)
        datos["conectando"][id_] = {"desde": _ahora().isoformat(timespec="seconds"), "detalle": detalle}
        _guardar(raiz, datos)
    salida = {"ok": True}
    if url:
        salida["url"] = url
    if detalle:
        salida["detalle"] = detalle
    return salida


def fin(raiz: Path) -> dict:
    with cerrojo(Path(raiz) / "onboarding.lock"):
        datos = _leer(raiz)
        datos["hecho"] = True
        _guardar(raiz, datos)
    return {"ok": True}


def hay_conectando(raiz: Path, ahora: datetime | None = None) -> bool:
    ahora = ahora or _ahora()
    return any(_vigente(v, ahora) for v in _leer(raiz)["conectando"].values())


class Vigilante:
    """Uno por conexión SSE. `mirar()` devuelve los nodos que han cambiado desde la última vez.

    Solo calcula (y pregunta a Composio, a `gh`…) si hay algún nodo en `conectando`, y como mucho
    cada `cada_s` segundos. Un nodo que se enciende deja de estar en `conectando`."""

    def __init__(self, raiz: Path, sondas_de: Callable[[], Sondas], cada_s: float = 3.0,
                 reloj: Callable[[], float] = time.monotonic) -> None:
        self.raiz = Path(raiz)
        self.sondas_de = sondas_de
        self.cada_s = cada_s
        self.reloj = reloj
        self.vistos: dict[str, dict] = {}
        self.ultima = float("-inf")

    def mirar(self) -> list[dict]:
        if not hay_conectando(self.raiz):
            return []
        ahora = self.reloj()
        if ahora - self.ultima < self.cada_s:
            return []
        self.ultima = ahora
        esperados = set(_leer(self.raiz)["conectando"])
        actuales = {n["id"]: n for n in nodos(self.raiz, self.sondas_de())}
        cambiados = [n for id_, n in actuales.items() if self.vistos.get(id_) != n]
        primera = not self.vistos
        self.vistos = actuales
        encendidos = [id_ for id_, n in actuales.items() if n["estado"] == "encendido"]
        if encendidos:
            with cerrojo(self.raiz / "onboarding.lock"):
                datos = _leer(self.raiz)
                if any(datos["conectando"].pop(id_, None) for id_ in encendidos):
                    _guardar(self.raiz, datos)
        # La primera vista solo se apunta, salvo lo que se estaba conectando y ya se ha encendido.
        if primera:
            return [n for n in cambiados if n["id"] in esperados and n["estado"] == "encendido"]
        return cambiados
