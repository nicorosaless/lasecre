"""Adónde puede ir el navegador de la secre y qué se le devuelve al modelo.

Todo lo académico que la persona ve con su cuenta: cualquier web de la UPC (Racó,
Atenea, Aprèn, UPCommons, el SSO de login.upc.edu) y las Google Sites, Drive y
Docs de asignaturas, que se abren con la cuenta de la UPC. Navegar y leer no
son acciones irreversibles; enviar formularios, entregar o borrar sí, y eso
no pasa por aquí.

Siguen fuera: lo que no es https (un enlace http de la UPC se abre por https),
las URLs con usuario o contraseña, los dominios ajenos y los GET que cambian
estado: cerrar sesión, las páginas de entrega, el cambio de idioma o de
versión del Racó y cualquier acción de Moodle, que siempre lleva `sesskey`.
"""

from __future__ import annotations

import re
from urllib.parse import parse_qsl, urlsplit, urlunsplit

HOSTS = frozenset({
    "upc.edu",
    "accounts.google.com",
    "sites.google.com",
    "drive.google.com",
    "docs.google.com",
    "drive.usercontent.google.com",
    # Los «Accés al text complet» de Aprèn pasan por el resolvedor de handles.
    "hdl.handle.net",
})
SUFIJOS = (".upc.edu", ".googleusercontent.com")

# Páginas cuyo texto no se devuelve: son de login y pueden enseñar un código.
_LOGIN = (
    ("login.upc.edu", ""),
    ("accounts.google.com", ""),
    ("atenea.upc.edu", "/login/"),
)

_PROHIBIDO_RUTA = re.compile(r"logout|logoff|signout|entregar|cambioidioma|versiomobil|formresponse", re.IGNORECASE)
_PROHIBIDO_QUERY = frozenset({"sesskey"})

def host_permitido(host: str | None) -> bool:
    if not host:
        return False
    host = host.lower().rstrip(".")
    return host in HOSTS or host.endswith(SUFIJOS)


def permitidos() -> dict:
    """La misma lista, como datos, para el puente CDP de las descargas."""
    return {"exactos": sorted(HOSTS), "sufijos": list(SUFIJOS)}


def permitido(url: str) -> bool:
    """La pestaña puede estar aquí y su contenido puede volver al modelo."""
    try:
        partes = urlsplit(url)
    except ValueError:
        return False
    return (
        partes.scheme == "https"
        and not partes.username
        and not partes.password
        and host_permitido(partes.hostname)
    )


def normalizar(url: str) -> str | None:
    """La URL a la que se puede ir, o None si no se va.

    Un http de un host permitido se sube a https; nunca se baja.
    """
    if not isinstance(url, str):
        return None
    try:
        partes = urlsplit(url.strip())
    except ValueError:
        return None
    if partes.scheme == "http" and host_permitido(partes.hostname) and not partes.username and not partes.password:
        partes = partes._replace(scheme="https")
    destino = urlunsplit(partes)
    if not permitido(destino):
        return None
    if _PROHIBIDO_RUTA.search(partes.path):
        return None
    if any(clave.lower() in _PROHIBIDO_QUERY for clave, _ in parse_qsl(partes.query, keep_blank_values=True)):
        return None
    return destino


def es_login(url: str) -> bool:
    try:
        partes = urlsplit(url)
    except ValueError:
        return False
    host = (partes.hostname or "").lower()
    return any(host == h and partes.path.startswith(p) for h, p in _LOGIN)


def redactar(url: str) -> str:
    """Quita de la query los parámetros que son credenciales de sesión (`lasecre.chrome.redactar`)."""
    from lasecre.chrome import redactar as _redactar

    return _redactar(url)
