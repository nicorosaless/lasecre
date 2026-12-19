#!/usr/bin/env python3
"""Fotogramas de demo del navegador: maquetas planas del Racó a 960 × 720 (4:3).

No son capturas reales: bloques grises y texto, para que la tarjeta y la pantalla Navegador
tengan algo que enseñar sin red. Uso: python3 movil/scripts/fotogramas-demo.py
"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

SALIDA = Path(__file__).resolve().parent.parent / "assets" / "navegador"
W, H = 960, 720
AZUL = (0, 123, 192)
GRIS = (233, 235, 238)
GRIS2 = (210, 214, 219)
TEXTO = (40, 44, 52)
TEXTO2 = (110, 116, 126)


def fuente(tam: int, negrita: bool = False) -> ImageFont.ImageFont:
    nombre = "DejaVuSans-Bold.ttf" if negrita else "DejaVuSans.ttf"
    for base in ("/usr/share/fonts/truetype/dejavu", "/usr/share/fonts/TTF"):
        p = Path(base) / nombre
        if p.exists():
            return ImageFont.truetype(str(p), tam)
    return ImageFont.load_default()


def pagina(titulo: str, migas: str, filas: list[tuple[str, str]], resalta: int | None = None) -> Image.Image:
    im = Image.new("RGB", (W, H), (255, 255, 255))
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, W, 72], fill=AZUL)
    d.text((32, 20), "Racó · FIB", font=fuente(28, True), fill=(255, 255, 255))
    d.text((W - 220, 26), "La persona · Sortir", font=fuente(20), fill=(255, 255, 255))
    d.rectangle([0, 72, 220, H], fill=GRIS)
    for i, m in enumerate(["Inici", "Assignatures", "Horaris", "Notes", "Correu"]):
        d.text((28, 104 + i * 44), m, font=fuente(20), fill=TEXTO)
    d.text((252, 96), migas, font=fuente(18), fill=TEXTO2)
    d.text((252, 128), titulo, font=fuente(34, True), fill=TEXTO)
    y = 200
    for i, (a, b) in enumerate(filas):
        fondo = (226, 241, 250) if i == resalta else GRIS
        d.rounded_rectangle([252, y, W - 32, y + 76], radius=10, fill=fondo)
        d.text((276, y + 12), a, font=fuente(22, True), fill=TEXTO)
        d.text((276, y + 44), b, font=fuente(18), fill=TEXTO2)
        y += 92
    d.rectangle([252, y + 8, W - 200, y + 22], fill=GRIS2)
    d.rectangle([252, y + 36, W - 320, y + 50], fill=GRIS2)
    return im


def movil(titulo: str, filas: list[tuple[str, str]], boton: str | None, login: bool = False) -> Image.Image:
    """Página en versión móvil (750 × 1000): el ordenador emula un iPhone mientras controlas tú."""
    w, h = 750, 1000
    im = Image.new("RGB", (w, h), (255, 255, 255))
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, w, 96], fill=AZUL)
    d.text((32, 28), "Racó · FIB" if not login else "UPC · Identificació", font=fuente(34, True), fill=(255, 255, 255))
    d.text((32, 128), titulo, font=fuente(42, True), fill=TEXTO)
    y = 210
    if login:
        for etiqueta in ("Usuari", "Contrasenya"):
            d.text((48, y), etiqueta, font=fuente(26), fill=TEXTO2)
            d.rounded_rectangle([48, y + 40, w - 48, y + 120], radius=14, outline=GRIS2, width=4)
            y += 170
    for a, b in filas:
        d.rounded_rectangle([32, y, w - 32, y + 120], radius=16, fill=GRIS)
        d.text((60, y + 20), a, font=fuente(30, True), fill=TEXTO)
        d.text((60, y + 70), b, font=fuente(24), fill=TEXTO2)
        y += 144
    if boton:
        # Objetivo de la demo: x 48–702, y 760–860 (fracciones en datos/navegador.ts).
        d.rounded_rectangle([48, 760, w - 48, 860], radius=20, fill=AZUL)
        tw = d.textlength(boton, font=fuente(36, True))
        d.text(((w - tw) / 2, 786), boton, font=fuente(36, True), fill=(255, 255, 255))
    return im


def main() -> None:
    SALIDA.mkdir(parents=True, exist_ok=True)
    paginas = {
        "raco-inicio": pagina(
            "Inici", "Racó", [("Avisos", "3 avisos nous"), ("Assignatures", "APRNS, CAP-GIA, PAR"), ("Calendari", "Setmana del 7 de desembre")]
        ),
        "raco-asignatura": pagina(
            "APRNS", "Racó › Assignatures", [("Teoria", "Transparències i apunts"), ("Laboratori", "Enunciats i entregues"), ("Avisos", "1 avís nou")], 1
        ),
        "raco-entregas": pagina(
            "Entregues", "Racó › APRNS › Laboratori", [("Lab 8", "Entrega fins dijous 10/12"), ("Lab 9", "Enunciat publicat"), ("Lab 10", "Encara no publicat")], 0
        ),
        "raco-entrega": pagina(
            "Lab 8 · Entrega", "Racó › APRNS › Laboratori › Lab 8", [("lab8-final.pdf", "1,4 MB · Adjuntat"), ("Entregar", "Un cop entregat no es pot desfer")], 1
        ),
        "raco-entrega-movil": movil("Lab 8 · Entrega", [("lab8-final.pdf", "1,4 MB · Adjuntat"), ("Comentari", "Opcional")], "Entregar"),
        "raco-login-movil": movil("Inicia la sessió", [], "Entra", login=True),
    }
    for nombre, im in paginas.items():
        im.convert("P", palette=Image.ADAPTIVE, colors=64).save(SALIDA / f"{nombre}.png", optimize=True)
        print(SALIDA / f"{nombre}.png")


if __name__ == "__main__":
    main()
