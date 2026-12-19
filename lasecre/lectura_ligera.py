"""Lectura acotada en un escritorio aislado reservado al llamante."""

import re

from lasecre import cua_ocr
from lasecre.cua_paso import _imagen, _primera_linea, sensible
from lasecre.motor_ligero import run
from lasecre.progreso import es_paso_de_verificacion
from lasecre.recorridos import documentos_lote


def _capturar(svc, archivos, visor):
    with svc.escritorio.usar() as ocupado:
        if ocupado or svc.escritorio_estado()["estado"] != "tuyo":
            return {}
        with svc.driver.sesion() as sesion:

            def ventanas():
                return sorted(
                    (v["app_name"].casefold(), v["pid"], v["window_id"], v["title"])
                    for v in sesion.llamar("list_windows", {})["windows"]
                    if v.get("is_on_screen") and v["app_name"].casefold() in apps
                )

            apps = ({"gnome-text-editor"} if archivos else set()) | (
                {"eog"} if visor else set()
            )
            inicio = ventanas()
            if sorted(apps) != [v[0] for v in inicio]:
                return {}
            fuentes = {}
            for app, pid, wid, titulo in inicio:
                imagen = app == "eog"
                if not pid or not wid or not titulo or (imagen and titulo != visor):
                    return {}
                datos = sesion.llamar(
                    "get_window_state",
                    {
                        "pid": pid,
                        "window_id": wid,
                        "include_screenshot": False,
                        "max_elements": 400,
                    },
                )
                arbol = datos.get("tree_markdown") or ""
                if datos.get("window_title") != titulo or es_paso_de_verificacion(
                    titulo, datos.get("elements"), arbol, app
                ):
                    return {}
                if imagen:
                    if (
                        inicio != ventanas()
                        or svc.escritorio_estado()["estado"] != "tuyo"
                    ):
                        return {}
                    datos = sesion.llamar(
                        "get_window_state",
                        {
                            "pid": pid,
                            "window_id": wid,
                            "include_screenshot": True,
                            "max_elements": 400,
                        },
                    )
                    if datos.get("window_title") != titulo or es_paso_de_verificacion(
                        titulo, datos.get("elements"), datos.get("tree_markdown"), app
                    ):
                        return {}
                    img = _imagen(datos["screenshot_png_b64"])
                    texto = " ".join(
                        t for t, _ in cua_ocr.leer(img, (0, 0, img.ancho, img.alto))
                    )
                    if sensible(texto):
                        return {}
                    fuentes[visor] = texto
                else:
                    paneles = re.findall(
                        r'^ *- tab panel = "([^"\n]+)" *$', arbol, re.MULTILINE
                    )
                    if sorted(documentos_lote(paneles, archivos)) != sorted(archivos):
                        return {}
                    activo = titulo.rsplit(" (", 1)[0]
                    if activo in archivos:
                        fuentes[activo] = _primera_linea(datos, titulo)
                    editor = wid
            if inicio != ventanas():
                return {}
    # GTK puede repetir el texto activo en los paneles inactivos.
    for nombre in archivos:
        if nombre not in fuentes:
            r = svc.cua_actuar(
                window_id=editor,
                app="gnome-text-editor",
                objetivo=nombre,
                leer_linea=True,
            )
            if not r.get("primera_linea"):
                return {}
            fuentes[nombre] = r["primera_linea"]
    return fuentes if svc.escritorio_estado()["estado"] == "tuyo" else {}


def consultar(svc, archivos, visor="", pregunta="", decidir=None):
    if (
        not isinstance(archivos, list)
        or not all(isinstance(n, str) and not sensible(n) for n in archivos)
        or documentos_lote(archivos, archivos) != archivos
        or not isinstance(visor, str)
        or (
            visor
            and (
                not re.fullmatch(r"[\w .()-]+\.(?:png|jpe?g)", visor) or sensible(visor)
            )
        )
        or not isinstance(pregunta, str)
        or sensible(pregunta)
    ):
        return {"status": "handoff", "reason": "invalid_request", "calls": 0}
    fuentes = None

    def leer(nombre):
        nonlocal fuentes
        if fuentes is None:
            fuentes = _capturar(svc, archivos, visor)
        return fuentes.get(nombre)

    return run(
        archivos + ([visor] if visor else []), leer, question=pregunta, decide=decidir
    )
