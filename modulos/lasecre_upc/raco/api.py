"""La API v2 de la FIB (`api.fib.upc.edu`) con la cuenta de la persona, sin navegador.

Es la vía principal para lo privado del Racó: avisos con sus adjuntos,
assignatures, classes (horario), pràctiques y projectes, más todo lo público
(`assignatures`, `examens`, `aules`…). Lo que la API no tiene —Documentació
exàmens, fòrums— sigue yendo por `navegar_raco`.

La app OAuth confidencial `secretaria-upc-oauth` (id 9541) se registró el
2026-10-30. Su client_id y su secret viven en la entrada `raco-oauth-fib` de
`pw`; el access y el refresh token, que rotan, en `raco-oauth.json` dentro del
estado del perfil a 0600. Si el refresh token deja de valer hay que volver a
autorizar la app y sembrarlo con:

    python -m lasecre_upc.raco.api sembrar < refresh_token

En las demás instancias la app es «La secre» de la FIB (`app_de_la_fib`): la
persona la autoriza desde el iPhone (`lasecre_upc.conectar`) y su `client_id`
queda junto a los tokens, que solo se renuevan con la app que los dio.

Solo GET y solo bajo `https://api.fib.upc.edu/v2/`. Ningún error cita un token.
"""

from __future__ import annotations

import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Protocol

from lasecre.util.fs import escribir_atomico
from lasecre.util.http import pedir

BASE = "https://api.fib.upc.edu/v2/"
URL_TOKEN = BASE + "o/token"
ENTRADA_PW = "raco-oauth-fib"
NOMBRE_FICHERO = "raco-oauth.json"
_MARGEN_S = 120
_MODO_FICHERO = 0o600


class ApiRacoError(Exception):
    """Lleva un `estado` legible; nunca un token."""

    def __init__(self, estado: str, detalle: str = "") -> None:
        super().__init__(f"{estado}: {detalle}" if detalle else estado)
        self.estado = estado


@dataclass(frozen=True, slots=True)
class Respuesta:
    estado: int
    cabeceras: dict[str, str]
    cuerpo: bytes


class Transporte(Protocol):
    def __call__(self, metodo: str, url: str, cabeceras: dict[str, str], cuerpo: bytes | None) -> Respuesta: ...


def transporte_urllib(metodo: str, url: str, cabeceras: dict[str, str], cuerpo: bytes | None) -> Respuesta:
    peticion = urllib.request.Request(url, data=cuerpo, headers=cabeceras, method=metodo)
    try:
        r = pedir(peticion, timeout=60)
    except (urllib.error.URLError, OSError):
        raise ApiRacoError("red_no_disponible") from None
    return Respuesta(r.estado, r.cabeceras, r.cuerpo)


def url_de(ruta: str, parametros: dict[str, str] | None = None, *, json_: bool = True) -> str:
    """`jo/avisos` o una URL completa de la API; siempre dentro de /v2/."""
    url = ruta if "://" in ruta else BASE + ruta.lstrip("/")
    partes = urllib.parse.urlsplit(url)
    if partes.scheme != "https" or partes.hostname != "api.fib.upc.edu" or not partes.path.startswith("/v2/"):
        raise ApiRacoError("destino_no_autorizado", "solo https://api.fib.upc.edu/v2/")
    if partes.path.startswith(("/v2/o/", "/v2/accounts/")):
        raise ApiRacoError("destino_no_autorizado", "la gestión OAuth no se toca")
    consulta = dict(urllib.parse.parse_qsl(partes.query))
    consulta.update(parametros or {})
    if json_:
        consulta.setdefault("format", "json")
    return urllib.parse.urlunsplit(partes._replace(query=urllib.parse.urlencode(consulta)))


class AlmacenToken:
    """`raco-oauth.json` a 0600; se niega a leer uno que otros puedan leer."""

    def __init__(self, ruta: Path) -> None:
        self.ruta = ruta

    def leer(self) -> dict:
        try:
            modo = self.ruta.stat().st_mode & 0o777
        except FileNotFoundError:
            raise ApiRacoError("sin_autorizar", "falta sembrar el refresh token") from None
        if modo & 0o077:
            raise ApiRacoError("token_expuesto", f"{self.ruta.name} tiene permisos {oct(modo)}")
        try:
            datos = json.loads(self.ruta.read_text())
        except (OSError, ValueError):
            raise ApiRacoError("token_ilegible") from None
        if not isinstance(datos, dict) or not datos.get("refresh_token"):
            raise ApiRacoError("token_ilegible")
        return datos

    def guardar(self, datos: dict) -> None:
        escribir_atomico(self.ruta, json.dumps(datos), modo=_MODO_FICHERO)


ClienteOAuth = Callable[[], tuple[str, str]]
CONFIG_APP = Path(__file__).resolve().parents[3] / "config" / "lasecre" / "raco-app.json"


def app_de_la_fib(ruta: Path | None = None) -> dict | None:
    """`{client_id, client_secret, redirect_uri}` de la app «La secre»; None si la versión no la trae."""
    try:
        datos = json.loads((ruta or CONFIG_APP).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    campos = ("client_id", "client_secret", "redirect_uri")
    return datos if isinstance(datos, dict) and all(isinstance(datos.get(c), str) and datos[c] for c in campos) else None


def cliente_de_pw() -> tuple[str, str]:
    from lasecre.pw import CredencialesPw, PwError

    try:
        c = CredencialesPw(ENTRADA_PW).cargar()
    except PwError:
        raise ApiRacoError("sin_credenciales", f"falta la entrada {ENTRADA_PW} en pw") from None
    return c.usuario, c.password.revelar()


class ApiRaco:
    def __init__(
        self,
        almacen: AlmacenToken,
        cliente: ClienteOAuth = cliente_de_pw,
        transporte: Transporte = transporte_urllib,
        reloj: Callable[[], float] = time.time,
    ) -> None:
        self.almacen = almacen
        self.cliente = cliente
        self.transporte = transporte
        self.reloj = reloj

    def get(self, ruta: str, parametros: dict[str, str] | None = None) -> object:
        r = self._pedir(url_de(ruta, parametros), {"Accept": "application/json"})
        try:
            return json.loads(r.cuerpo)
        except ValueError:
            raise ApiRacoError("respuesta_no_json") from None

    def descargar(self, url: str) -> Respuesta:
        """Un adjunto de aviso u otro binario de la API, con la cuenta de la persona."""
        return self._pedir(url_de(url, json_=False), {})

    def sembrar(self, refresh_token: str) -> None:
        self.almacen.guardar({"refresh_token": refresh_token.strip()})
        self._refrescar(self.almacen.leer())

    def canjear(self, codigo: str, app: dict) -> None:
        """El código de la autorización por los tokens de la persona."""
        self.almacen.guardar(self._token({"grant_type": "authorization_code", "code": codigo,
                                          "redirect_uri": app["redirect_uri"], "client_id": app["client_id"],
                                          "client_secret": app["client_secret"]}, {"client_id": app["client_id"]}))

    def _pedir(self, url: str, cabeceras: dict[str, str]) -> Respuesta:
        datos = self._vigente()
        for intento in (1, 2):
            r = self.transporte("GET", url, {**cabeceras, "Authorization": "Bearer " + datos["access_token"]}, None)
            if r.estado == 401 and intento == 1:
                datos = self._refrescar(datos)
                continue
            break
        if r.estado == 404:
            raise ApiRacoError("no_encontrado", urllib.parse.urlsplit(url).path)
        if r.estado in (401, 403):
            # Con un token recién refrescado: no es el enlace, es la sesión.
            raise ApiRacoError("sesion_caducada", f"la API del Racó responde {r.estado} "
                               "con un token recién renovado")
        if r.estado >= 400:
            raise ApiRacoError("error_http", str(r.estado))
        return r

    def _vigente(self) -> dict:
        datos = self.almacen.leer()
        if not datos.get("access_token") or float(datos.get("caduca", 0)) - _MARGEN_S <= self.reloj():
            datos = self._refrescar(datos)
        return datos

    def _cliente(self, datos: dict) -> tuple[str, str]:
        if not datos.get("client_id"):
            return self.cliente()
        app = app_de_la_fib()
        if app is None or app["client_id"] != datos["client_id"]:
            raise ApiRacoError("reautorizar", "la app de la FIB ha cambiado: vuelve a conectar el Racó")
        return app["client_id"], app["client_secret"]

    def _refrescar(self, datos: dict) -> dict:
        client_id, secret = self._cliente(datos)
        nuevos = self._token({"grant_type": "refresh_token", "refresh_token": datos["refresh_token"],
                              "client_id": client_id, "client_secret": secret}, datos)
        self.almacen.guardar(nuevos)
        return nuevos

    def _token(self, campos: dict, previo: dict) -> dict:
        r = self.transporte("POST", URL_TOKEN, {"Content-Type": "application/x-www-form-urlencoded"},
                            urllib.parse.urlencode(campos).encode())
        if r.estado in (400, 401):
            raise ApiRacoError("reautorizar", "el refresh token ya no vale: autoriza otra vez la app y siémbralo")
        if r.estado >= 400:
            raise ApiRacoError("error_http", f"token {r.estado}")
        try:
            nuevo = json.loads(r.cuerpo)
            nuevos = {
                "access_token": nuevo["access_token"],
                "refresh_token": nuevo.get("refresh_token") or previo["refresh_token"],
                "caduca": self.reloj() + float(nuevo.get("expires_in", 3600)),
            }
        except (ValueError, KeyError, TypeError):
            raise ApiRacoError("token_ilegible") from None
        return {**nuevos, "client_id": previo["client_id"]} if previo.get("client_id") else nuevos


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args != ["sembrar"]:
        print("uso: python -m lasecre_upc.raco.api sembrar < refresh_token", file=sys.stderr)
        return 2
    from lasecre.rutas import Rutas

    api = ApiRaco(AlmacenToken(Rutas().raiz_estado / NOMBRE_FICHERO))
    try:
        api.sembrar(sys.stdin.readline())
    except ApiRacoError as exc:
        print(json.dumps({"ok": False, "estado": exc.estado}))
        return 1
    print(json.dumps({"ok": True, "estado": "autorizado"}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
