"""Cómo cuenta la secre los pasos de la UPC, en Telegram y en la app."""
from __future__ import annotations

_LARGO_DATO = 40

# (trozo del host, frase). Gana la primera que aparece; si no, el Racó.
_WEBS = (
    ("atenea.", "entro en Atenea"),
    ("google.com", "miro la web de la asignatura"),
    ("apren.", "busco en la biblioteca de la UPC"),
    ("upcommons.", "busco en la biblioteca de la UPC"),
    ("examens.", "busco en la biblioteca de la UPC"),
    ("hdl.handle.net", "busco en la biblioteca de la UPC"),
)


def _frase_de_web(url) -> str:
    texto = url.lower() if isinstance(url, str) else ""
    host = texto.split("://", 1)[-1].split("/", 1)[0]
    for trozo, frase in _WEBS:
        if trozo in host:
            return frase
    return "miro el Racó"


def frase(nombre: str, args: dict) -> str | None:
    if nombre == "leer_raco":
        return "miro el Racó"
    if nombre == "asegurar_sesion_raco":
        return "entro en el Racó"
    if nombre == "estudio_estado":
        return "miro tu plan de estudio"
    if nombre == "atenea_api":
        return "consulto Atenea"
    if nombre == "raco_api":
        ruta = args.get("ruta")
        return f"consulto el Racó ({ruta.strip()[:_LARGO_DATO]})" if isinstance(ruta, str) and ruta.strip() \
            else "consulto el Racó"
    if nombre == "navegar_raco":
        return _frase_de_web(args.get("url"))
    return None


def narracion() -> dict:
    return {
        "herramienta": frase,
        "app": {"leer_raco": "Mirando el Racó", "raco_api": "Mirando el Racó",
                "navegar_raco": "Mirando el Racó", "asegurar_sesion_raco": "Mirando el Racó",
                "atenea_api": "Consultando Atenea"},
        "terminal": (("atenea", "entro en Atenea"), ("raco.fib", "miro el Racó")),
        "rutas": (("/src/upc", "busco en tus apuntes"),),
    }
