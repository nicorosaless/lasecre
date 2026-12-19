"""Las sondas diarias de la UPC para `secre-conexiones sondear`: una llamada
barata por conexión, con un plazo corto."""

from __future__ import annotations

import urllib.error
import urllib.request

RED_S = 8.0


def _transporte_corto(metodo, url, cabeceras, cuerpo):
    """`raco.api.transporte_urllib` con un timeout dentro del plazo de la sonda."""
    from lasecre_upc.raco.api import ApiRacoError, Respuesta

    peticion = urllib.request.Request(url, data=cuerpo, headers=cabeceras, method=metodo)
    try:
        with urllib.request.urlopen(peticion, timeout=RED_S) as r:
            return Respuesta(r.status, {k.lower(): v for k, v in r.headers.items()}, r.read())
    except urllib.error.HTTPError as exc:
        return Respuesta(exc.code, {k.lower(): v for k, v in exc.headers.items()}, exc.read())
    except (urllib.error.URLError, OSError):
        raise ApiRacoError("red_no_disponible") from None


def sonda_raco_api():
    from lasecre.rutas import Rutas
    from lasecre_upc.raco.api import NOMBRE_FICHERO, AlmacenToken, ApiRaco

    ApiRaco(AlmacenToken(Rutas().raiz_estado / NOMBRE_FICHERO), transporte=_transporte_corto).get("jo")


def sonda_atenea():
    from lasecre_upc.atenea import ApiAtenea

    ApiAtenea(transporte=_transporte_corto).llamar("core_webservice_get_site_info")


def sondas() -> dict:
    """Por fila del inventario; None: sin sonda (la sesión web se ve al usarla)."""
    return {"raco_api": sonda_raco_api, "raco_web": None, "atenea": sonda_atenea}
