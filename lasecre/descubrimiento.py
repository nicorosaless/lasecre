"""Exploración de lectura en un escritorio dedicado a una sola tarea."""

import json
import os
import re
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path

from lasecre import cua_ocr
from lasecre.cua import CuaDriver
from lasecre.cua_paso import (
    CLIC,
    _imagen,
    _primera_linea,
    _pulsar,
    _ventana,
    sensible,
)
from lasecre.entrega_cua import consejo
from lasecre.guarda_cua import GuardaCua
from lasecre.motor_ligero import discover
from lasecre.progreso import es_paso_de_verificacion
from lasecre.recorridos import almacen_rutina, documentos_lote
from lasecre.superficie_paso import evidence, panel_evidence, selection, tabs
from lasecre.util.fs import cerrojo, escribir_atomico

EDITOR = "gnome-text-editor"
VISOR = "eog"


def exigir(condicion):
    if not condicion:
        raise ValueError("contexto no verificable")


class Explorador:
    def __init__(self, svc, universal=False):
        self.universal = universal
        self.vias = []
        self.clics = 0
        self.solo_texto = set()
        self.svc = svc
        self.identidades = None
        self.titulos = {}

    @contextmanager
    def sesion(self):
        with self.svc.escritorio.usar() as ocupado:
            exigir(not ocupado and self.svc.escritorio_estado()["estado"] == "tuyo")
            with self.svc.driver.sesion() as sesion:
                ventanas = {}
                for v in sesion.llamar("list_windows", {})["windows"]:
                    app = v["app_name"].casefold()
                    if not v.get("is_on_screen") or (
                        not self.universal and app not in (EDITOR, VISOR)
                    ):
                        continue
                    exigir(
                        app
                        and not sensible(app)
                        and app not in ventanas
                        and v["pid"]
                        and v["window_id"]
                        and v["title"]
                    )
                    exigir(
                        not sensible(v["title"])
                        and not es_paso_de_verificacion(v["title"], [], "", app)
                    )
                    ventanas[app] = v
                ids = {app: (v["pid"], v["window_id"]) for app, v in ventanas.items()}
                titulos = {app: v["title"] for app, v in ventanas.items()}
                if self.identidades is None:
                    self.identidades = ids
                    self.titulos = titulos
                exigir(ids == self.identidades and titulos == self.titulos)
                yield sesion, ventanas

    def estado(self, sesion, v, imagen=False):
        exigir(not imagen or v["window_id"] not in self.solo_texto)
        datos = sesion.llamar(
            "get_window_state",
            {
                "pid": v["pid"],
                "window_id": v["window_id"],
                "include_screenshot": imagen,
                "max_elements": 400,
            },
        )
        exigir(datos.get("window_title") == v["title"])
        arbol = datos.get("tree_markdown") or ""
        elementos = datos.get("elements") or []
        if es_paso_de_verificacion(v["title"], elementos, arbol, v["app_name"]):
            # Una entrada de menú estática no es contenido de documento.
            # Ante esta distinción solo se permite texto AX, sin gestos ni imagen.
            limpio = re.sub(
                r'^ *- menu item = "[^"\n]+" *$', "", arbol, flags=re.MULTILINE
            )
            exigir(
                self.universal
                and not imagen
                and v["app_name"].casefold() != EDITOR
                and not es_paso_de_verificacion(
                    v["title"], elementos, limpio, v["app_name"]
                )
                and not tabs(elementos)
            )
            self.solo_texto.add(v["window_id"])
        if v["window_id"] in self.solo_texto:
            exigir(not tabs(elementos) and not imagen)
        if self.universal:
            elementos = datos.get("elements") or []
            exigir(
                len(elementos) < 400
                and not datos.get("truncated")
                and not any(
                    e.get("in_web_content")
                    or e.get("role") in ("document web", "password text")
                    for e in elementos
                )
            )
            exigir(not any(sensible(str(e.get("label") or "")) for e in elementos))
            exigir(
                not any(
                    sensible(x)
                    for x in re.findall(
                        r'= "([^"\n]+)"', datos.get("tree_markdown") or ""
                    )
                )
            )
        return datos

    def _pestana(self, sesion, v, datos, nombre):
        elementos = datos["elements"]
        grupo = tabs(elementos)
        exigir(nombre in grupo)
        if selection(elementos) == nombre:
            return datos
        destino = {"pid": v["pid"], "window_id": v["window_id"]}
        args = dict(destino, element_token=grupo[nombre]["element_token"])
        guarda = GuardaCua(self.svc.almacen, self.svc.propietario, self.svc.reloj)
        guarda.anotar("mcp__cua__list_windows", {}, {"windows": [v]})
        guarda.anotar("mcp__cua__get_window_state", destino, datos)
        exigir(
            not consejo(CLIC, args, guarda.elemento_de(args))
            and not guarda.revisar(CLIC, args)
        )
        actual = _ventana(sesion, v["window_id"])
        exigir(
            actual.get("pid") == v["pid"]
            and actual.get("title") == v["title"]
            and actual.get("is_on_screen")
            and self.svc.escritorio_estado()["estado"] == "tuyo"
        )
        CuaDriver._exigir("click", sesion.llamar("click", args))
        self.clics += 1
        fin = time.monotonic() + 1.5
        while time.monotonic() < fin:
            nuevo = self.estado(sesion, v)
            exigir(tabs(nuevo["elements"]).keys() == grupo.keys())
            if selection(nuevo["elements"]) == nombre:
                return nuevo
        raise ValueError("selección no verificada")

    def _leer_generica(self, sesion, v, datos, ruta):
        exigir(v["title"] == ruta[1])
        if len(ruta) == 3:
            datos = self._pestana(sesion, v, datos, ruta[2])
        else:
            exigir(not tabs(datos.get("elements", [])))
        tree = datos.get("tree_markdown") or ""
        texto = (
            panel_evidence(datos["elements"], tree, ruta[2])
            if len(ruta) == 3
            else evidence(datos.get("elements", []), tree)
        )
        via = "ax"
        if v["window_id"] in self.solo_texto:
            helper = (
                Path(__file__).resolve().parents[1] / "scripts" / "paso_documento.py"
            )
            resultado = subprocess.run(
                ["/usr/bin/python3", "-I", str(helper)],
                input=json.dumps([v["pid"], v["title"]]),
                text=True,
                capture_output=True,
                timeout=4,
                check=True,
            )
            texto = json.loads(resultado.stdout)
            exigir(not es_paso_de_verificacion(v["title"], [], texto, v["app_name"]))
            via = "atspi-documento"
        if not texto.strip() or re.search(
            r"\.(?:png|jpe?g|bmp|tiff?|webp|gif)$", v["title"], re.IGNORECASE
        ):
            exigir(v["window_id"] not in self.solo_texto)
            captura = self.estado(sesion, v, True)
            if len(ruta) == 3:
                exigir(selection(captura["elements"]) == ruta[2])
            img = _imagen(captura["screenshot_png_b64"])
            texto = " ".join(
                t for t, _ in cua_ocr.leer(img, (0, 0, img.ancho, img.alto))
            )
            via = "ocr"
        exigir(texto.strip() and not sensible(texto))
        self.vias.append(via)
        return texto

    def observar(self):
        rutas = []
        with self.sesion() as (sesion, ventanas):
            for app, v in ventanas.items():
                datos = self.estado(sesion, v)
                if self.universal and app != EDITOR:
                    grupo = tabs(datos.get("elements", []))
                    base = (app, v["title"])
                    rutas.extend([(*base, n) for n in grupo] or [base])
                elif app == VISOR:
                    exigir(re.fullmatch(r"[\w .()-]+\.(?:png|jpe?g)", v["title"]))
                    rutas.append((app, v["title"]))
                else:
                    exigir(" (" in v["title"] and v["title"].endswith(" - Text Editor"))
                    paneles = re.findall(
                        r'^ *- tab panel = "([^"\n]+)" *$',
                        datos["tree_markdown"],
                        re.MULTILINE,
                    )
                    docs = [n for n in paneles if n.casefold().endswith(".txt")]
                    exigir(
                        docs
                        and documentos_lote(paneles, docs) == docs
                        and not any(map(sensible, docs))
                    )
                    rutas.extend((app, n) for n in docs)
        return rutas

    def leer(self, ruta):
        app, nombre = ruta[:2]
        with self.sesion() as (sesion, ventanas):
            v = ventanas[app]
            datos = self.estado(sesion, v)
            if self.universal and app != EDITOR:
                return self._leer_generica(sesion, v, datos, ruta)
            if app == VISOR:
                exigir(v["title"] == nombre)
                img = _imagen(self.estado(sesion, v, True)["screenshot_png_b64"])
                texto = " ".join(
                    t for t, _ in cua_ocr.leer(img, (0, 0, img.ancho, img.alto))
                )
                exigir(not sensible(texto))
                return texto
            paneles = re.findall(
                r'^ *- tab panel = "([^"\n]+)" *$', datos["tree_markdown"], re.MULTILINE
            )
            exigir(documentos_lote(paneles, [nombre]) == [nombre])
            titulo = v["title"]
            if titulo.rsplit(" (", 1)[0] == nombre:
                self.vias.append("ax")
                return _primera_linea(datos, titulo)
            with cerrojo(self.svc.rutas.raiz_estado / "cua-pasos" / ".lock"):
                r = _pulsar(self.svc, sesion, v, nombre, nombre, None, None, None, True)
            exigir(r.get("ok") and r.get("primera_linea"))
            self.clics += 1
            self.vias.append(r["via"])
            self.titulos[app] = nombre + titulo[titulo.rfind(" (") :]
            return r["primera_linea"]


def explorar(svc, pregunta="", decidir=None, *, universal=False):
    display = os.environ.get("DISPLAY", "")
    if (
        not re.fullmatch(r":[1-9]\d*(?:\.0)?", display)
        or os.environ.get("SECRETARIA_PASO_AISLADO") != display
        or not isinstance(pregunta, str)
        or sensible(pregunta)
    ):
        return {"status": "handoff", "reason": "scope_required", "calls": 0}
    ruta = almacen_rutina(
        svc.rutas.raiz_estado,
        str(svc.propietario),
        ("paso-universal-v1 " if universal else "paso-auto-v1 ") + pregunta,
    )
    try:
        orden = json.loads(ruta.read_text())
    except (OSError, ValueError, RecursionError):
        orden = None
    e = Explorador(svc, universal)
    r = discover(e.observar, e.leer, route=orden, question=pregunta, decide=decidir)
    if universal:
        r.update(vias=e.vias, clics_pestana=e.clics)
    if "route" in r:
        pasos = r.pop("route")
        r["pasos"] = len(pasos)
        try:
            escribir_atomico(ruta, json.dumps(pasos))
        except OSError:
            r["memoria"] = "no guardada"
    return r
