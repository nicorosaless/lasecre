"""El perfil de `web_*` de la UPC: sus hosts, adónde puede ir la pestaña y su
login delegado (`AccesoRaco`, con el TOTP local de la UPC)."""
from __future__ import annotations

from pathlib import Path
from urllib.parse import urlsplit

RACO = "https://raco.fib.upc.edu/"


def _host(url: str) -> str:
    try:
        return (urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""


def asegurar(raiz: Path) -> dict:
    from lasecre_upc.raco.acceso import AccesoRaco
    from lasecre_upc.raco.chrome import ChromeUpc

    return AccesoRaco(ChromeUpc(raiz)).asegurar()


def destino_tras_login(destino: str) -> str | None:
    """Racó comparte el SSO, pero Atenea aún debe completar su salto CAS; del
    proveedor de identidad se vuelve al Racó."""
    from lasecre_upc.raco import destinos
    from lasecre_upc.raco.acceso import ATENEA_CAS

    host = _host(destino)
    if host == "atenea.upc.edu" and destinos.es_login(destino):
        return ATENEA_CAS
    if host == "login.upc.edu":
        return RACO
    return destino


def perfiles() -> tuple:
    from lasecre.web import Perfil
    from lasecre_upc.raco import destinos

    return (Perfil("upc", "secre", hosts=("upc.edu",),
                   permitidos=tuple(sorted(destinos.HOSTS)) + tuple(s.lstrip(".") for s in destinos.SUFIJOS),
                   login="delegado", asegurar=asegurar, es_login=destinos.es_login,
                   destino_tras_login=destino_tras_login),)
