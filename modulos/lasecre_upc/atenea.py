"""Los servicios web de Atenea (Moodle) con la clave de la persona, sin navegador.

La clave es la del servicio «Moodle mobile web service». La que conecta la
persona desde el iPhone (`lasecre_upc.conectar`) está en `atenea-token.json`, en
el estado de la instancia; sin ese fichero, la entrada `atenea-ws-token` de
`pw`. Reiniciarla en `user/managetoken.php` invalida la guardada.

Solo lectura: se admiten funciones `*_get_*` (más `core_webservice_get_site_info`
y las `*_view_*` no, que marcan cosas como vistas). Nada de `save`, `submit`,
`update`, `delete`, `create`, `send` ni `set`. Ningún error cita la clave.
"""

from __future__ import annotations

import json
import urllib.parse
from pathlib import Path
from typing import Callable

from lasecre.util.lectura import es_funcion_de_lectura
from lasecre_upc.raco.api import ApiRacoError as _Base, Respuesta, Transporte, transporte_urllib

BASE = "https://atenea.upc.edu/"
URL_REST = BASE + "webservice/rest/server.php"
ENTRADA_PW = "atenea-ws-token"
NOMBRE_FICHERO = "atenea-token.json"



class AteneaError(_Base):
    """Lleva un `estado` legible; nunca la clave."""


def token_de_pw() -> str:
    from lasecre.pw import CredencialesPw, PwError

    try:
        return CredencialesPw(ENTRADA_PW).cargar().password.revelar()
    except PwError:
        raise AteneaError("sin_credenciales", f"falta la entrada {ENTRADA_PW} en pw") from None


def token_guardado(raiz: Path | None = None) -> str:
    """La que conectó la persona; si no, la de `pw`."""
    if raiz is None:
        from lasecre.rutas import Rutas

        raiz = Rutas().raiz_estado
    try:
        token = json.loads((Path(raiz) / NOMBRE_FICHERO).read_text(encoding="utf-8")).get("token")
    except (OSError, ValueError, AttributeError):
        token = None
    return token if isinstance(token, str) and token else token_de_pw()


def aplanar(parametros: dict, prefijo: str = "") -> list[tuple[str, str]]:
    """`{"courseids": [1, 2]}` → `courseids[0]=1&courseids[1]=2`, como pide Moodle."""
    pares: list[tuple[str, str]] = []
    for clave, valor in parametros.items():
        nombre = f"{prefijo}[{clave}]" if prefijo else str(clave)
        if isinstance(valor, dict):
            pares += aplanar(valor, nombre)
        elif isinstance(valor, (list, tuple)):
            pares += aplanar(dict(enumerate(valor)), nombre)
        elif isinstance(valor, bool):
            pares.append((nombre, "1" if valor else "0"))
        else:
            pares.append((nombre, str(valor)))
    return pares


def es_lectura(funcion: str) -> bool:
    return es_funcion_de_lectura(funcion)


class ApiAtenea:
    def __init__(self, token: Callable[[], str] = token_guardado, transporte: Transporte = transporte_urllib) -> None:
        self.token = token
        self.transporte = transporte

    def llamar(self, funcion: str, parametros: dict | None = None) -> object:
        if not es_lectura(funcion):
            raise AteneaError("funcion_no_autorizada", f"{funcion}: solo funciones de lectura *_get_*")
        cuerpo = urllib.parse.urlencode([
            ("wstoken", self.token()),
            ("wsfunction", funcion),
            ("moodlewsrestformat", "json"),
            *aplanar(parametros or {}),
        ]).encode()
        r = self.transporte("POST", URL_REST, {"Content-Type": "application/x-www-form-urlencoded"}, cuerpo)
        if r.estado >= 400:
            raise AteneaError("error_http", str(r.estado))
        try:
            datos = json.loads(r.cuerpo)
        except ValueError:
            raise AteneaError("respuesta_no_json") from None
        if isinstance(datos, dict) and datos.get("exception"):
            codigo = str(datos.get("errorcode") or "excepcion")
            estado = "reautorizar" if codigo in ("invalidtoken", "accessexception") else "error_moodle"
            raise AteneaError(estado, f"{codigo}: {str(datos.get('message', ''))[:200]}")
        return datos

    def descargar(self, url: str) -> Respuesta:
        """Un fichero de `pluginfile.php` (recursos, enunciados) con la clave."""
        partes = urllib.parse.urlsplit(url)
        if partes.scheme != "https" or partes.hostname != "atenea.upc.edu" or "pluginfile.php" not in partes.path:
            raise AteneaError("destino_no_autorizado", "solo https://atenea.upc.edu/…/pluginfile.php/…")
        ruta = partes.path
        if not ruta.startswith("/webservice/"):
            ruta = "/webservice" + ruta
        consulta = [(k, v) for k, v in urllib.parse.parse_qsl(partes.query) if k != "token"]
        consulta.append(("token", self.token()))
        final = urllib.parse.urlunsplit(partes._replace(path=ruta, query=urllib.parse.urlencode(consulta)))
        r = self.transporte("GET", final, {}, None)
        if r.estado == 404:
            raise AteneaError("no_encontrado", partes.path)
        if r.estado >= 400:
            raise AteneaError("error_http", str(r.estado))
        if r.cabeceras.get("content-type", "").startswith("application/json"):
            raise AteneaError("error_moodle", "Atenea devolvió un error en vez del fichero")
        return r
