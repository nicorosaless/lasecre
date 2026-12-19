"""Localización local de etiquetas dentro de controles, en píxeles del PNG."""

import csv
import io
import os
import shutil
import subprocess
from difflib import SequenceMatcher
from pathlib import Path


def regiones(imagen, elementos, app):
    for e in elementos:
        f = e.get("frame") or {}
        w, h = f.get("w", 0), f.get("h", 0)
        if not (w and h) or e.get("enabled") is False:
            continue
        w, h = int(w), int(h)
        if not (0 < w <= imagen.ancho and 0 < h <= imagen.alto):
            continue
        if app == "gnome-text-editor" and e.get("role") == "tab list":
            # GTK4 informa del tamaño pero en X11 el origen AX puede ser (0,0).
            # El marco transparente del PNG no forma parte de la cabecera.
            if not 30 <= h <= 55 or w < imagen.ancho / 2:
                continue
            negro = bytes(imagen.ancho * 3)
            margen = next(
                (
                    y
                    for y in range(imagen.alto)
                    if imagen.fila(0, y, imagen.ancho) != negro
                ),
                None,
            )
            if margen is not None and margen + 47 + h <= imagen.alto:
                lado = (imagen.ancho - w) // 2
                yield (lado, margen + 47, w, h)
        elif e.get("role") in (
            "button",
            "push button",
            "page tab",
            "menu item",
        ) and not e.get("label"):
            x, y = f.get("x", 0), f.get("y", 0)
            if x > 0 and y > 0 and x + w <= imagen.ancho and y + h <= imagen.alto:
                yield tuple(map(int, (x, y, w, h)))


def leer(imagen, region):
    x, y, w, h = region
    pixeles = b"".join(imagen.fila(x, i, w) for i in range(y, y + h))
    ppm = f"P6\n{w} {h}\n255\n".encode() + pixeles
    png = subprocess.run(
        ["convert", "ppm:-", "-filter", "Catrom", "-resize", "200%", "png:-"],
        input=ppm,
        capture_output=True,
        check=True,
        timeout=3,
    ).stdout
    ejecutable = Path(shutil.which("tesseract") or "/usr/bin/tesseract").resolve()
    raiz = ejecutable.parent.parent
    entorno = dict(os.environ, OMP_THREAD_LIMIT="1")
    if (
        raiz != Path("/usr")
        and (raiz / "share/tesseract-ocr/5/tessdata/eng.traineddata").exists()
    ):
        entorno.update(
            LD_LIBRARY_PATH=str(raiz / "lib/x86_64-linux-gnu"),
            TESSDATA_PREFIX=str(raiz / "share/tesseract-ocr/5/tessdata"),
        )
    texto = subprocess.run(
        [ejecutable, "stdin", "stdout", "--psm", "11", "tsv"],
        input=png,
        capture_output=True,
        check=True,
        timeout=4,
        env=entorno,
    ).stdout.decode()
    cajas = []
    for fila in csv.DictReader(
        io.StringIO(texto), delimiter="\t", quoting=csv.QUOTE_NONE
    ):
        if fila["level"] == "5" and fila["text"]:
            izq, sup, ancho, alto = (
                int(fila[k]) for k in ("left", "top", "width", "height")
            )
            cajas.append((fila["text"], izq, sup, ancho, alto))
    for palabra, izq, sup, ancho, alto in palabras(cajas):
        yield palabra, (x + (2 * izq + ancho) // 4, y + (2 * sup + alto) // 4)


def palabras(cajas):
    """Tesseract a veces separa la extensión aunque siga pegada al punto."""
    anterior = None
    for texto, x, y, w, h in cajas:
        if anterior:
            prefijo, izq, sup, ancho, alto = anterior
            if (
                prefijo.endswith(".")
                and texto.isalnum()
                and len(texto) <= 12
                and izq < x <= izq + ancho + 6
                and x + w >= izq + ancho
                and abs(2 * y + h - 2 * sup - alto) <= max(alto, h)
            ):
                anterior = (prefijo + texto, izq, sup, x + w - izq, alto)
                continue
            yield anterior
        anterior = (texto, x, y, w, h)
    if anterior:
        yield anterior


def buscar(imagen, zonas, objetivo, paneles=()):
    if not zonas or len(zonas) > 6 or len(objetivo) < 3:
        return []
    try:
        candidatos = [
            (texto, punto)
            for zona in zonas
            for texto, punto in leer(imagen, zona)
            if SequenceMatcher(None, texto.casefold(), objetivo.casefold()).ratio()
            >= 0.75
        ]
    except (OSError, subprocess.SubprocessError, ValueError, KeyError):
        return []
    if len(candidatos) > 1:
        # Desambiguar solo si AX confirma cada etiqueta distinta que ve OCR.
        nombres = [texto for texto, _ in candidatos]
        if (
            objetivo in nombres
            and len(set(nombres)) == len(nombres)
            and all(paneles.count(n) == 1 for n in nombres)
            and len({n.casefold() for n in paneles}) == len(paneles)
        ):
            return [punto for texto, punto in candidatos if texto == objetivo]
        return [punto for _, punto in candidatos]
    return [punto for texto, punto in candidatos if texto == objetivo]
