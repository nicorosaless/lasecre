"""Las rutas del onboarding (`docs/lasecre/contratos-app.md` §2) para el enlace: solo HTTP.

    GET  /api/onboarding                         → estado, perfil y nodos
    PUT  /api/onboarding/perfil                  → guarda el perfil entero
    POST /api/onboarding/nodos/<id>/conectar     → {ok, url?, detalle?}; el nodo pasa a «conectando»
    POST /api/onboarding/fin                     → marca «hecho»
    GET  /api/onboarding/modelo                  → el modelo elegido y los proveedores (sin claves)
    PUT  /api/onboarding/modelo                  → cambia modelo y/o clave (`setup.modelo`)
    POST /api/onboarding/modelo/lista            → los modelos del proveedor con esa clave

La lógica está en `lasecre.onboarding`.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path
from urllib.parse import unquote

from lasecre import onboarding as ob

RAIZ = "/api/onboarding"
_CONECTAR = re.compile(r"^/api/onboarding/nodos/([^/]{1,120})/conectar$")
# El mismo id de nodo que acepta la app (`movil/src/estado/onboarding.ts`), ya sin escapar.
_ID_NODO = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,40}$")
MODELO = RAIZ + "/modelo"


def es_suya(ruta: str) -> bool:
    ruta = ruta.rstrip("/")
    return ruta == RAIZ or ruta.startswith(RAIZ + "/")


def _texto(datos, clave: str) -> str | None:
    valor = datos.get(clave) if isinstance(datos, dict) else None
    if valor is None or valor == "":
        return None
    if not isinstance(valor, str):
        raise ob.Invalido(f"{clave} debe ser texto")
    return valor


def _modelo(metodo: str, ruta: str, datos, entorno_de: Callable) -> tuple[int, dict]:
    """Ver y cambiar el modelo desde la app (lo mismo que la web de bienvenida). Las
    claves entran, nunca salen."""
    from lasecre import instancia as inst_mod
    from lasecre import setup

    ent = entorno_de()
    if ruta == MODELO + "/lista":
        if metodo != "POST":
            return 405, {"ok": False, "error": "método no permitido"}
        proveedor = _texto(datos, "proveedor")
        if not proveedor:
            raise ob.Invalido("falta proveedor")
        return 200, setup.modelos_disponibles(ent, proveedor, clave=_texto(datos, "clave"), api=_texto(datos, "api"))
    if metodo == "GET":
        inst = inst_mod.leer(ent.raiz)
        e = setup._estado_modelo(ent)
        return 200, {"ok": True, "estado": e["estado"], "detalle": e["detalle"],
                     "proveedor": inst.modelo_proveedor if inst else None, "modelo": inst.modelo if inst else None,
                     "razonamiento": inst.razonamiento if inst else None,
                     "proveedores": [setup.CODEX, *sorted(setup.PROVEEDORES_CLAVE), setup.CUSTOM],
                     "con_lista": sorted(setup.LISTADO_MODELOS)}
    if metodo != "PUT":
        return 405, {"ok": False, "error": "método no permitido"}
    proveedor = _texto(datos, "proveedor")
    if not proveedor:
        raise ob.Invalido("falta proveedor")
    r = setup.modelo(ent, proveedor, modelo=_texto(datos, "modelo"), razonamiento=_texto(datos, "razonamiento"),
                     clave=_texto(datos, "clave"), api=_texto(datos, "api"))
    return (200 if r["ok"] else 400), r


def manejar(metodo: str, ruta: str, datos, raiz: Path, sondas_de: Callable[[], ob.Sondas],
            entorno_de: Callable | None = None) -> tuple[int, dict]:
    ruta = ruta.rstrip("/")
    try:
        if ruta == MODELO or ruta == MODELO + "/lista":
            if entorno_de is None:
                from lasecre import setup

                entorno_de = setup.Entorno.desde_os
            return _modelo(metodo, ruta, datos, entorno_de)
        if ruta == RAIZ:
            if metodo != "GET":
                return 405, {"ok": False, "error": "método no permitido"}
            return 200, ob.estado(raiz, sondas_de())
        if ruta == RAIZ + "/perfil":
            if metodo != "PUT":
                return 405, {"ok": False, "error": "método no permitido"}
            return 200, ob.guardar_perfil(raiz, datos)
        if ruta == RAIZ + "/fin":
            if metodo != "POST":
                return 405, {"ok": False, "error": "método no permitido"}
            return 200, ob.fin(raiz)
        m = _CONECTAR.match(ruta)
        if m:
            if metodo != "POST":
                return 405, {"ok": False, "error": "método no permitido"}
            volver = None
            if isinstance(datos, dict) and datos.get("volver") is not None:
                from lasecre import conectar as con

                crudo = datos.get("volver")
                # La app registra el esquema `secre://` (movil/app.config.ts); el contrato escribe
                # `lasecre://onboarding`. Se traduce para que Google pueda volver a la app.
                if isinstance(crudo, str) and crudo.startswith("lasecre://"):
                    crudo = "secre://" + crudo[len("lasecre://"):]
                try:
                    volver = con.volver_valido(crudo)
                except ValueError:
                    return 400, {"ok": False, "error": "«volver» no es un enlace de la app"}
            id_ = unquote(m.group(1))
            if not _ID_NODO.match(id_):
                return 400, {"ok": False, "error": "id de nodo no válido"}
            return 200, ob.conectar(raiz, id_, sondas_de(), volver)
        return 404, {"ok": False, "error": "no existe"}
    except ob.Invalido as exc:
        return 400, {"ok": False, "error": str(exc)}
    except ob.NoSePuede as exc:
        return 409, {"ok": False, "error": str(exc)}
