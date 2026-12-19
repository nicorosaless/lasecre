#!/usr/bin/env python3
"""Genera el icono de la app (1024 × 1024, RGB, sin transparencia ni texto).

La cara de Miga (docs/app-secre/prototipos/ilustraciones/naru-cara.png) sobre
un fondo crema liso. La ilustración viene cortada por los lados y por abajo,
así que ocupa todo el ancho y se apoya en el borde inferior.

Uso (desde movil/): python3 scripts/icono.py  →  assets/icono.png
"""

from pathlib import Path

from PIL import Image

AQUI = Path(__file__).resolve().parent.parent
ORIGEN = AQUI.parent / "docs/app-secre/prototipos/ilustraciones/naru-cara.png"
DESTINO = AQUI / "assets/icono.png"
LADO = 1024
FONDO = (244, 239, 229)  # crema suave: contrasta con el verde menta de Miga

cara = Image.open(ORIGEN).convert("RGBA").resize((LADO, LADO), Image.Resampling.LANCZOS)
lienzo = Image.new("RGBA", (LADO, LADO), FONDO + (255,))
lienzo.alpha_composite(cara)
lienzo.convert("RGB").save(DESTINO, optimize=True)
print(DESTINO)
