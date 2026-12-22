"""`secre doctor`: ¿está la instancia sana? (contrato v1 §4).

Devuelve `{ok, chequeos: [{id, ok, nivel, detalle, arreglo}]}`; `ok` es que
ningún chequeo de nivel `error` falla. Mira Tailscale, los servicios (systemd
de usuario o launchd, `lasecre/unidades.py`), ficheros, el
`/salud` local, si puede buscar en internet, y pregunta a Composio por la clave y por Gmail y Calendar (dos
llamadas, ~0,5 s cada una: sin ellas `doctor` daría verde con Gmail sin
conectar). Con `a_fondo` además pide `/salud` por la URL de la instancia (lo
que ve el iPhone). La llamada de prueba al modelo
no se hace: necesitaría Hermes, y `lasecre/` no lo importa.

Después de los del núcleo van los de cada módulo activo
(`lasecre.modulo.chequeos(raiz)`), si ese módulo existe.
"""

from __future__ import annotations

import importlib
import os
import stat

from lasecre import instancia as inst_mod
from lasecre import setup
from lasecre.setup import Entorno


def _c(id_: str, ok: bool, detalle: str, arreglo: str = "", nivel: str = "error") -> dict:
    return {"id": id_, "ok": ok, "nivel": nivel, "detalle": detalle, "arreglo": "" if ok else arreglo}


def _tailscale(ent: Entorno, inst) -> dict:
    datos, pendiente = setup._tailscale_listo(ent)
    if pendiente:
        accion = pendiente.get("accion_humana") or {}
        arreglo = accion.get("url") or accion.get("orden") or "sudo tailscale up"
        if accion.get("url"):
            arreglo = (f"abre la app de Tailscale (o {accion['url']})" if ent.es_mac
                       else f"sudo tailscale up (o abre {accion['url']})")
        return _c("tailscale", False, pendiente["detalle"], arreglo)
    login, _ = setup._tailscale_usuario(datos)
    if not inst or not inst.dueno_login:
        return _c("tailscale", False, f"En marcha como {login}, pero la instancia no tiene dueño",
                  "secre setup dueno")
    return _c("tailscale", True, f"En marcha como {login}; dueño {inst.dueno_login}")


def _serve(ent: Entorno, inst, a_fondo: bool) -> dict:
    if not inst or not inst.url:
        return _c("serve", False, "La instancia no tiene URL", "secre setup servicios")
    r = ent.ejecutar([ent.tailscale, "serve", "status", "--json"])
    destino = f"127.0.0.1:{setup.puerto_instalado(ent)}"
    if r.codigo != 0 or f":{setup.PUERTO_SERVE}" not in r.salida or destino not in r.salida:
        return _c("serve", False, f"tailscale serve no publica {destino} en :{setup.PUERTO_SERVE}",
                  "secre setup servicios")
    if a_fondo:
        estado, datos = ent.http("GET", inst.url + "/salud", {}, None, setup.TIMEOUT_HTTP_S)
        if _de_quien(ent, estado, datos) != "mia":
            return _c("serve", False, f"{inst.url}/salud no responde (HTTP {estado})",
                      f"{ent.gestor().orden_reiniciar([setup.ENLACE])}; tailscale serve status")
    return _c("serve", True, inst.url)


def _modelo(ent: Entorno) -> dict:
    paso = setup._estado_modelo(ent)
    if paso["estado"] == "hecho":
        return _c("modelo", True, paso["detalle"])
    accion = paso.get("accion_humana") or {}
    arreglo = "secre setup modelo --proveedor openai-codex"
    if accion.get("tipo") == "codigo":
        arreglo = f"abre {accion['url']} y escribe {accion['codigo']}"
    return _c("modelo", False, paso["detalle"], arreglo)


def _composio_y_apps(ent: Entorno, a_fondo: bool) -> list[dict]:
    clave = setup.leer_env(ent.env).get("COMPOSIO_API_KEY")
    if not clave:
        falta = [_c("composio", False, "Falta la clave de Composio", "secre setup composio --clave-stdin")]
        return falta + [_c(app, False, "Sin Composio no se puede conectar", f"secre setup apps --conectar {app}")
                        for app in setup.APPS]
    valida, detalle = setup.comprobar_composio(ent, clave)
    if not valida:
        return [_c("composio", False, detalle, "secre setup composio --clave-stdin")] + [
            _c(app, False, "Sin comprobar: Composio no responde", "secre doctor", nivel="aviso")
            for app in setup.APPS]
    conectadas = setup._conectadas(ent, clave) or set()
    return [_c("composio", True, detalle)] + [
        _c(app, app in conectadas, f"{nombre}: " + ("conectado" if app in conectadas else "sin conectar"),
           f"secre setup apps --conectar {app}") for app, nombre in setup.APPS.items()]


def _servicios(ent: Entorno) -> dict:
    unidades = setup.unidades_previstas(ent) if ent.plantillas.is_dir() else []
    gestor = ent.gestor()
    faltan = [u for u in unidades if not gestor.instalada(u)]
    if not unidades or faltan:
        return _c("servicios", False, "Sin instalar: " + (", ".join(faltan) or "no hay plantillas"),
                  "secre setup servicios")
    activas, detalle = gestor.activas(unidades)
    if not activas:
        return _c("servicios", False, detalle,
                  f"{gestor.orden_reiniciar(unidades)}; {gestor.orden_logs(unidades[0])}")
    return _c("servicios", True, ", ".join(unidades) + ": en marcha")


def _de_quien(ent: Entorno, estado: int, datos) -> str:
    """«mia», «otra» (contesta un enlace de otra instancia o uno viejo sin huella) o «nadie»."""
    if estado != 200 or not isinstance(datos, dict) or datos.get("ok") is not True:
        return "nadie"
    return "mia" if datos.get("instancia") == inst_mod.huella(ent.raiz) else "otra"


def _salud(ent: Entorno) -> dict:
    url = f"http://127.0.0.1:{setup.puerto_instalado(ent)}/salud"
    estado, datos = ent.http("GET", url, {}, None, 5.0)
    quien = _de_quien(ent, estado, datos)
    if quien == "mia":
        return _c("salud", True, f"{url}: vivo")
    reiniciar = ent.gestor().orden_reiniciar([setup.ENLACE])
    if quien == "otra":
        return _c("salud", False, f"En {url} contesta otra instancia, no esta",
                  f"{reiniciar}; si sigue, cambia SECRE_PUERTO_ENLACE y repite secre setup servicios")
    return _c("salud", False, f"{url} no responde (HTTP {estado})", reiniciar)


SIN_PLUGIN = "el gateway arrancó sin el plugin de la secre"
_FALLO_PLUGIN = "Failed to load plugin 'lasecre'"
_COLA_LOG = 256 * 1024


def _por_que_sin_plugin(ent: Entorno) -> str:
    """El último «Failed to load plugin 'lasecre': …» de `<perfil>/logs/agent.log`."""
    try:
        with open(ent.perfil / "logs" / "agent.log", "rb") as f:
            f.seek(max(0, f.seek(0, os.SEEK_END) - _COLA_LOG))
            cola = f.read().decode("utf-8", "replace")
    except OSError:
        return ""
    lineas = [l for l in cola.splitlines() if _FALLO_PLUGIN in l]
    return lineas[-1].split(_FALLO_PLUGIN, 1)[1].lstrip(": ").strip()[:200] if lineas else ""


def _plugin(ent: Entorno) -> dict:
    """El gateway de Hermes contesta aunque no cargue el plugin, y entonces el
    chat se queda mudo (incidente del 20-12-2026). La señal es el latido que
    escribe el plugin desde el proceso del gateway (`caidas.plugin_en_gateway`)."""
    from lasecre import caidas

    gestor = ent.gestor()
    estado = gestor.estado(setup.GATEWAY)
    if not estado["activa"] or not estado["pid"]:
        return _c("plugin", False, "Sin comprobar: el gateway no está en marcha",
                  gestor.orden_reiniciar([setup.GATEWAY]), nivel="aviso")
    if caidas.plugin_en_gateway(ent.raiz, estado["pid"]) is True:
        return _c("plugin", True, f"El plugin de la secre late dentro del gateway (pid {estado['pid']})")
    motivo = _por_que_sin_plugin(ent)
    return _c("plugin", False, SIN_PLUGIN.capitalize() + (f": {motivo}" if motivo else ""),
              f"mira {ent.perfil / 'logs' / 'agent.log'} y luego {gestor.orden_reiniciar([setup.GATEWAY])}")


def _modo(ruta) -> int | None:
    try:
        return stat.S_IMODE(os.stat(ruta).st_mode)
    except FileNotFoundError:
        return None


def _permisos(ent: Entorno) -> dict:
    malos, arreglos = [], []
    for ruta, esperado in ((ent.env, 0o600), (ent.raiz, 0o700)):
        modo = _modo(ruta)
        if modo is not None and modo & ~esperado:
            malos.append(f"{ruta} en {modo:o}")
            arreglos.append(f"chmod {esperado:o} {ruta}")
    if malos:
        return _c("permisos", False, "; ".join(malos), "; ".join(arreglos))
    return _c("permisos", True, ".env en 600 y estado en 700")


def _dispositivos(ent: Entorno) -> dict:
    paso = setup._estado_emparejar(ent)
    if paso["estado"] == "hecho":
        return _c("dispositivos", True, paso["detalle"], nivel="aviso")
    return _c("dispositivos", False, paso["detalle"], "secre setup emparejar", nivel="aviso")


def _web(ent: Entorno, inst=None) -> dict:
    """¿Puede buscar en internet? Con la clave del proxy de OpenAI y sin «No
    sacar nada de mi equipo», por él (`secre-openai`). Si no, sin la nube
    (`secre-local`, lasecre/busqueda_local.py): el SearXNG de la instancia
    (`[busqueda] searxng_url` o `SEARXNG_URL`) o DuckDuckGo, que necesita `ddgs`
    en el Python de Hermes. Leer páginas no pide nada, pero sin Trafilatura ni
    Readability va el texto entero de la página. Es un aviso: sin búsqueda, lo
    demás funciona."""
    env = setup.leer_env(ent.env)
    solo_local = bool(inst and inst.solo_local)
    if env.get("CLIPROXY_API_KEY") and not solo_local:
        return _c("web", True, "Busca en internet con el proxy de OpenAI", nivel="aviso")
    python = str(ent.hermes_venv / "bin" / "python")
    lectura = ent.ejecutar([python, "-c", "import trafilatura, readability"]).codigo == 0
    nota = "" if lectura else (" Lee las páginas en modo básico: instala trafilatura y readability-lxml "
                               f"(uv pip install --python {python} trafilatura readability-lxml).")
    sin_nube = ", sin sacar nada a la nube" if solo_local else ""
    searxng = (inst.busqueda_searxng_url if inst else None) or env.get("SEARXNG_URL")
    if searxng:
        return _c("web", True, f"Busca en internet con tu SearXNG ({searxng}){sin_nube}.{nota}", nivel="aviso")
    if ent.ejecutar([python, "-c", "import ddgs"]).codigo == 0:
        return _c("web", True, f"Busca en internet con DuckDuckGo, sin clave{sin_nube}.{nota}", nivel="aviso")
    return _c("web", False, "No puede buscar en internet: falta el paquete ddgs en el Python de Hermes "
              "(leer una página sí puede)",
              f"uv pip install --python {python} ddgs trafilatura readability-lxml", nivel="aviso")


def _modulos(ent: Entorno) -> list[dict]:
    try:
        modulo = importlib.import_module("lasecre.modulo")
    except ImportError:
        return []
    funcion = getattr(modulo, "chequeos", None)
    if funcion is None:
        return []
    try:
        return list(funcion(ent.raiz))
    except Exception as exc:  # un módulo roto no tumba al doctor
        return [_c("modulos", False, f"Los chequeos de los módulos fallaron: {type(exc).__name__}",
                   "revisa lasecre/modulo.py", nivel="aviso")]


def _apns(ent: Entorno) -> dict:
    from lasecre import clave_apns
    e = clave_apns.estado(ent.raiz)
    return _c("apns", e["ok"], e["detalle"], e.get("arreglo", ""), nivel="aviso")


def _actualizar(ent: Entorno) -> dict:
    """Nunca un error: sin fuente ni clave de publicación la instancia funciona, solo no se actualiza sola."""
    from lasecre import actualizar as act

    est = act.Estado.leer(ent.raiz)
    if not est.fuente:
        return _c("actualizar", False,
                  "Sin fuente de versiones: esta instalación no se actualiza sola (aún no hay repo público)",
                  "secre actualizar --fuente <url de las versiones>", nivel="aviso")
    if act.firmantes() is None:
        return _c("actualizar", False, "Sin la clave pública de publicación: no acepta versiones de ningún canal",
                  "reinstala con scripts/instalar.sh o pon ~/.config/lasecre/firmantes", nivel="aviso")
    ultimo = est.ultimo or {}
    if ultimo.get("resultado") == "vuelta_atras":
        return _c("actualizar", False, f"La versión {ultimo.get('version')} falló y volvió atrás: "
                  f"{ultimo.get('motivo')}", "secre actualizar", nivel="aviso")
    return _c("actualizar", True, f"Canal {est.canal}, " + ("automático" if est.automatico else "a mano"))


def doctor(ent: Entorno, a_fondo: bool = False) -> dict:
    try:
        inst = inst_mod.leer(ent.raiz)
    except inst_mod.InstanciaRota as exc:
        chequeos = [_c("instancia", False, str(exc), f"corrige o borra {inst_mod.ruta(ent.raiz)}")]
        return {"ok": False, "chequeos": chequeos}
    chequeos = [
        _tailscale(ent, inst),
        _serve(ent, inst, a_fondo),
        _modelo(ent),
        *_composio_y_apps(ent, a_fondo),
        _servicios(ent),
        _salud(ent),
        _plugin(ent),
        _permisos(ent),
        _dispositivos(ent),
        _apns(ent),
        _actualizar(ent),
        _web(ent, inst),
        *_modulos(ent),
    ]
    ok = not any(not c.get("ok") and c.get("nivel", "error") == "error" for c in chequeos)
    return {"ok": ok, "chequeos": chequeos}
