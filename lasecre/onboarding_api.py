"""Las rutas del onboarding (`docs/lasecre/contratos-app.md` §2) para el enlace: solo HTTP.

    GET  /api/onboarding                         → estado, perfil y nodos
    PUT  /api/onboarding/perfil                  → guarda el perfil entero
    POST /api/onboarding/nodos/<id>/conectar     → {ok, url?, detalle?}; el nodo pasa a «conectando»
    POST /api/onboarding/fin                     → marca «hecho»
    GET  /api/onboarding/modelo                  → el modelo elegido y los proveedores (sin claves)
    PUT  /api/onboarding/modelo                  → cambia modelo y/o clave (`setup.modelo`)
    POST /api/onboarding/modelo/lista            → los modelos del proveedor con esa clave

Y las del onboarding v2 (`docs/lasecre/onboarding-v2.md`, `lasecre.onboarding_v2`): `GET` trae
además `v`, `cerebro`, `herramientas`…, y `POST fin` exige tener algo conectado.

    POST /api/onboarding/cerebro                      → con qué piensa
    PUT  /api/onboarding/composio                     → la clave de Composio de la persona
    POST /api/onboarding/herramientas/<id>/conectar   → {ok, tipo, url…}
    POST /api/onboarding/herramientas/<id>/vuelta     → la URL con la que vuelve el navegador
    POST /api/onboarding/herramientas/<id>/token      → la clave, a mano

La lógica está en `lasecre.onboarding` y `lasecre.onboarding_v2`.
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
_HERRAMIENTA = re.compile(r"^/api/onboarding/herramientas/([a-z0-9_-]{1,40})/(conectar|vuelta|token)$")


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


def _volver(datos) -> str | None:
    """`volver` validado. La app registra `secre://` (movil/app.config.ts); el contrato de antes
    escribía `lasecre://onboarding` y se traduce para que Google pueda volver a la app."""
    from lasecre import conectar as con

    crudo = datos.get("volver") if isinstance(datos, dict) else None
    if isinstance(crudo, str) and crudo.startswith("lasecre://"):
        crudo = "secre://" + crudo[len("lasecre://"):]
    try:
        return con.volver_valido(crudo)
    except ValueError:
        raise ob.Invalido("«volver» no es un enlace de la app") from None


def _v2(metodo: str, ruta: str, datos, ent, sondas: ob.Sondas) -> tuple[int, dict] | None:
    """Las rutas nuevas; None si no es una de ellas."""
    from lasecre import onboarding_v2 as v2

    h = _HERRAMIENTA.match(ruta)
    if h is None and ruta not in (RAIZ + "/cerebro", RAIZ + "/composio"):
        return None
    if metodo != ("PUT" if ruta == RAIZ + "/composio" else "POST"):
        return 405, {"ok": False, "error": "método no permitido"}
    if ruta == RAIZ + "/cerebro":
        return 200, v2.cerebro(ent, datos)
    if ruta == RAIZ + "/composio":
        return 200, v2.poner_composio(ent, datos)
    id_, accion = h.groups()
    if accion == "conectar":
        try:
            return 200, v2.conectar(ent, sondas, id_, _volver(datos))
        except v2.Falta as exc:
            return 409, {"ok": False, "falta": exc.que, "url": exc.url, "error": str(exc)}
    return 200, (v2.vuelta if accion == "vuelta" else v2.token)(ent, sondas, id_, datos)


def manejar(metodo: str, ruta: str, datos, raiz: Path, sondas_de: Callable[[], ob.Sondas],
            entorno_de: Callable | None = None) -> tuple[int, dict]:
    ruta = ruta.rstrip("/")
    if entorno_de is None:
        from lasecre import setup

        entorno_de = setup.Entorno.desde_os
    try:
        if ruta == MODELO or ruta == MODELO + "/lista":
            return _modelo(metodo, ruta, datos, entorno_de)
        nueva = _v2(metodo, ruta, datos, entorno_de(), sondas_de()) if ruta != RAIZ else None
        if nueva is not None:
            return nueva
        if ruta == RAIZ:
            if metodo != "GET":
                return 405, {"ok": False, "error": "método no permitido"}
            from lasecre import onboarding_v2 as v2

            sondas = sondas_de()
            return 200, {**ob.estado(raiz, sondas), **v2.estado(entorno_de(), sondas)}
        if ruta == RAIZ + "/perfil":
            if metodo != "PUT":
                return 405, {"ok": False, "error": "método no permitido"}
            return 200, ob.guardar_perfil(raiz, datos)
        if ruta == RAIZ + "/fin":
            if metodo != "POST":
                return 405, {"ok": False, "error": "método no permitido"}
            from lasecre import onboarding_v2 as v2

            return 200, v2.fin(entorno_de(), sondas_de())
        m = _CONECTAR.match(ruta)
        if m:
            if metodo != "POST":
                return 405, {"ok": False, "error": "método no permitido"}
            volver = _volver(datos)
            id_ = unquote(m.group(1))
            if not _ID_NODO.match(id_):
                return 400, {"ok": False, "error": "id de nodo no válido"}
            return 200, ob.conectar(raiz, id_, sondas_de(), volver)
        return 404, {"ok": False, "error": "no existe"}
    except ob.Invalido as exc:
        return 400, {"ok": False, "error": str(exc)}
    except ob.NoSePuede as exc:
        return 409, {"ok": False, "error": str(exc)}
