"""Las herramientas de la UPC: el Racó (API de la FIB y sesión web) y Atenea.

Antes eran métodos de `lasecre.servicio.Servicio`; aquí son funciones que
reciben el servicio y usan lo que el núcleo ofrece a cualquier módulo: el
cerrojo del escritorio (`_en_escritorio`), las esperas de login, el envío de
capturas y las rutas de estado. `acciones(servicio)` es lo que publica el MCP.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from lasecre.servicio import SecretariaError
from lasecre_upc import carpeta as carpeta_upc

if TYPE_CHECKING:
    from lasecre.servicio import Servicio
    from lasecre_upc.raco.api import ApiRaco


# Los enlaces de adjuntos de aviso cambian: la secre reusaba ids de un
# listado viejo y la API daba 404 (2026-11-16, el 25 % de las descargas).
# Se recuerda de qué aviso y con qué nombre era cada enlace para buscar el
# nuevo al fallar.
_MAX_ADJUNTOS = 500


def _sin_query(url: str) -> str:
    return url.split("?", 1)[0]


def asegurar_sesion_raco(servicio: Servicio) -> dict:
    return servicio._en_escritorio(_asegurar_sesion_raco, servicio)


def leer_raco(servicio: Servicio) -> dict:
    return servicio._en_escritorio(_leer_raco, servicio)


def navegar_raco(servicio: Servicio, url: str) -> dict:
    return servicio._en_escritorio(_navegar_raco, servicio, url)


def descargar_fichero(servicio: Servicio, url: str, carpeta: str | None = None) -> dict:
    """Lo que tiene API (adjuntos del Racó, pluginfile de Atenea) baja sin
    navegador ni reserva; si la API falla, se intenta con la sesión web."""
    host = urlsplit(url).hostname or ""
    if host == "api.fib.upc.edu" or (host == "atenea.upc.edu" and "pluginfile.php" in url):
        resultado = _descargar_por_api(servicio, url, carpeta)
        if resultado.get("ok") or resultado.get("estado") in ("destino_no_autorizado", "no_encontrado"):
            return resultado
    return servicio._en_escritorio(_descargar_fichero, servicio, url, carpeta)


def _api_raco(servicio: Servicio) -> ApiRaco:
    from lasecre_upc.raco.api import NOMBRE_FICHERO as NOMBRE_TOKEN_RACO, AlmacenToken, ApiRaco

    return ApiRaco(AlmacenToken(servicio.rutas.raiz_estado / NOMBRE_TOKEN_RACO))


def raco_api(servicio: Servicio, ruta: str, parametros: dict | None = None) -> dict:
    """GET a la API v2 de la FIB con la cuenta de la persona (OAuth)."""
    from lasecre_upc.raco.api import ApiRacoError

    try:
        if ruta.strip("/") == "jo/examens":      # la API no la tiene: la junta `examenes`
            from datetime import datetime, timezone

            from lasecre_upc import examenes

            return {"ok": True, "ruta": ruta, "datos": examenes.mis_examenes(_api_raco(servicio), datetime.now(timezone.utc))}
        datos = _api_raco(servicio).get(ruta, {str(k): str(v) for k, v in (parametros or {}).items()})
    except ApiRacoError as exc:
        return {"ok": False, "estado": exc.estado, "error": str(exc)}
    if ruta.strip("/").startswith("jo/avisos"):
        _recordar_adjuntos(servicio, datos)
    return {"ok": True, "ruta": ruta, "datos": datos}


def _ruta_adjuntos(servicio: Servicio) -> Path:
    return servicio.rutas.raiz_estado / "raco-adjuntos.json"


def _recordar_adjuntos(servicio: Servicio, datos: object) -> None:
    avisos = datos.get("results") if isinstance(datos, dict) else datos
    if not isinstance(avisos, list):
        return
    try:
        mapa = json.loads(_ruta_adjuntos(servicio).read_text())
    except (OSError, ValueError):
        mapa = {}
    for aviso in avisos:
        for adjunto in (aviso.get("adjunts") or []) if isinstance(aviso, dict) else []:
            if isinstance(adjunto, dict) and adjunto.get("url"):
                mapa.pop(_sin_query(adjunto["url"]), None)
                mapa[_sin_query(adjunto["url"])] = {"aviso": aviso.get("id"),
                                                    "nombre": adjunto.get("nom")}
    mapa = dict(list(mapa.items())[-_MAX_ADJUNTOS:])
    try:
        _ruta_adjuntos(servicio).write_text(json.dumps(mapa, ensure_ascii=False))
    except OSError:
        pass


def _enlace_nuevo_de_adjunto(servicio: Servicio, url: str) -> str | None:
    """Vuelve a listar los avisos y busca el mismo adjunto (aviso y nombre)."""
    from lasecre_upc.raco.api import ApiRacoError

    try:
        antes = json.loads(_ruta_adjuntos(servicio).read_text()).get(_sin_query(url))
    except (OSError, ValueError):
        antes = None
    try:
        datos = _api_raco(servicio).get("jo/avisos")
    except ApiRacoError:
        return None
    _recordar_adjuntos(servicio, datos)
    if not antes:
        return None
    avisos = datos.get("results") if isinstance(datos, dict) else datos
    for aviso in avisos if isinstance(avisos, list) else []:
        if not isinstance(aviso, dict) or aviso.get("id") != antes["aviso"]:
            continue
        for adjunto in aviso.get("adjunts") or []:
            if adjunto.get("nom") == antes["nombre"] and adjunto.get("url"):
                nueva = adjunto["url"]
                return nueva if _sin_query(nueva) != _sin_query(url) else None
    return None


def _api_atenea(servicio: Servicio):
    from lasecre_upc.atenea import ApiAtenea, token_guardado

    return ApiAtenea(token=lambda: token_guardado(servicio.rutas.raiz_estado))


def atenea_api(servicio: Servicio, funcion: str, parametros: dict | None = None) -> dict:
    """Una función de lectura de los servicios web de Atenea."""
    from lasecre_upc.atenea import AteneaError

    try:
        datos = _api_atenea(servicio).llamar(funcion, parametros or {})
    except AteneaError as exc:
        return {"ok": False, "estado": exc.estado, "error": str(exc)}
    return {"ok": True, "funcion": funcion, "datos": datos}


def _descargar_por_api(servicio: Servicio, url: str, carpeta: str | None) -> dict:
    from lasecre_upc.raco.api import ApiRacoError
    from lasecre_upc.raco.descargas import DescargaError, guardar, nombre_de

    host = urlsplit(url).hostname or ""
    renovado = None
    try:
        try:
            r = (_api_raco(servicio) if host == "api.fib.upc.edu" else _api_atenea(servicio)).descargar(url)
        except ApiRacoError as exc:
            if exc.estado != "no_encontrado" or "/avisos/adjunt/" not in url:
                raise
            # Un 404 de adjunto suele ser un enlace viejo: se busca el nuevo.
            renovado = _enlace_nuevo_de_adjunto(servicio, url)
            if not renovado:
                raise ApiRacoError("no_encontrado", (
                    f"{urlsplit(url).path}: ese enlace de adjunto ya no existe y no "
                    "encuentro el mismo adjunto en los avisos actuales. Vuelve a "
                    "listar con raco_api('jo/avisos') y usa el enlace que traiga "
                    "ahora el aviso; si no está, el profesor lo ha quitado")) from None
            r = _api_raco(servicio).descargar(renovado)
        nombre = nombre_de(r.cabeceras.get("content-disposition", ""), url, r.cabeceras.get("content-type", ""))
        ruta = guardar(r.cuerpo, nombre, carpeta_upc.raiz(), carpeta or f"_descargas/{host}")
    except (ApiRacoError, DescargaError) as exc:
        estado = getattr(exc, "estado", "descarga_rechazada")
        return {"ok": False, "estado": estado, "error": str(exc)}
    relativa = str(ruta.relative_to(carpeta_upc.raiz()))
    salida = {"ok": True, "via": "api", "ruta": relativa, "bytes": len(r.cuerpo),
              "sha256": hashlib.sha256(r.cuerpo).hexdigest()}
    if renovado:
        salida["enlace_renovado"] = renovado
    return salida


def capturar_raco(servicio: Servicio, caption: str) -> dict:
    return servicio._en_escritorio(_capturar_raco, servicio, caption)


def _asegurar_sesion_raco(servicio: Servicio) -> dict:
    from lasecre_upc.raco.acceso import AccesoRaco
    from lasecre_upc.raco.chrome import ChromeUpc

    servicio._esperar_login("raco", "upc")
    return AccesoRaco(ChromeUpc(servicio.rutas.raiz_estado)).asegurar()


def _leer_raco(servicio: Servicio) -> dict:
    from lasecre.chrome import AccesoError
    from lasecre_upc.raco.chrome import ChromeUpc

    try:
        return ChromeUpc(servicio.rutas.raiz_estado).leer()
    except AccesoError:
        return {"ok": False, "estado": "acceso_no_disponible"}


def _navegar_raco(servicio: Servicio, url: str) -> dict:
    """Racó, Atenea, webs UPC y Google Sites/Drive/Docs con la cuenta UPC."""
    from lasecre_upc.raco.acceso import AccesoRaco
    from lasecre_upc.raco.chrome import ChromeUpc

    return AccesoRaco(ChromeUpc(servicio.rutas.raiz_estado)).navegar(url)


def _descargar_fichero(servicio: Servicio, url: str, carpeta: str | None = None) -> dict:
    """Baja un fichero con la sesión del navegador a ~/src/upc/<carpeta>."""
    from lasecre_upc.raco.acceso import AccesoRaco
    from lasecre_upc.raco.chrome import ChromeUpc

    return AccesoRaco(ChromeUpc(servicio.rutas.raiz_estado)).descargar(url, carpeta_upc.raiz(), carpeta)


def _capturar_raco(servicio: Servicio, caption: str) -> dict:
    from lasecre.chrome import AccesoError
    from lasecre_upc.raco.chrome import ChromeUpc

    if servicio._sesion_2fa_viva(servicio.reloj()) is not None:
        return {"ok": False, "enviada": False, "estado": "captura_bloqueada_durante_2fa"}
    try:
        png = ChromeUpc(servicio.rutas.raiz_estado).capturar()
    except AccesoError:
        return {"ok": False, "enviada": False, "estado": "pagina_raco_no_disponible"}
    return servicio._enviar_captura(png, caption, "Racó en Ubuntu")


def _coach(servicio: Servicio):
    from lasecre_upc.coach import Coach, FuentesReales

    try:
        mapa = json.loads((servicio.rutas.raiz_estado / 'calendarios.json').read_text())
    except (OSError, ValueError):
        raise SecretariaError('Falta configurar calendarios.json en el estado de la secre') from None
    return Coach(FuentesReales(mapa), servicio.rutas.raiz_estado)


def estudio_estado(servicio: Servicio, dias: int = 1) -> dict:
    return _coach(servicio).estado(int(dias))


def acciones(servicio: "Servicio") -> dict:
    """Nombre de la herramienta del MCP -> la función ya atada al servicio."""
    return {
        "asegurar_sesion_raco": lambda: asegurar_sesion_raco(servicio),
        "capturar_raco": lambda caption: capturar_raco(servicio, caption),
        "leer_raco": lambda: leer_raco(servicio),
        "raco_api": lambda ruta, parametros=None: raco_api(servicio, ruta, parametros),
        "atenea_api": lambda funcion, parametros=None: atenea_api(servicio, funcion, parametros),
        "navegar_raco": lambda url: navegar_raco(servicio, url),
        "descargar_fichero": lambda url, carpeta=None: descargar_fichero(servicio, url, carpeta),
        "estudio_estado": lambda dias=1: estudio_estado(servicio, dias),
    }


def orden(servicio: Servicio, orden: str, resto: list[str]) -> dict | None:
    """Las órdenes de `secre` de la UPC (`ver`, `api`, `atenea`, `get`); None si no es suya."""
    if orden == "ver" and len(resto) == 1:
        return navegar_raco(servicio, resto[0])
    if orden in ("api", "atenea") and len(resto) in (1, 2):
        try:
            parametros = json.loads(resto[1]) if len(resto) == 2 else {}
        except ValueError:
            parametros = None
        if not isinstance(parametros, dict):
            return {"ok": False, "estado": "json_invalido"}
        if orden == "api":
            return raco_api(servicio, resto[0], parametros)
        return atenea_api(servicio, resto[0], parametros)
    if orden == "get" and len(resto) in (1, 2):
        return descargar_fichero(servicio, *resto)
    return None
