"""Un clic local con efecto verificable por cambio de título en la misma ventana."""

import base64
import hashlib
import json
import re
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

from lasecre import cua_ocr
from lasecre.cua import CuaDriver, CuaError
from lasecre.entrega_cua import con_primer_plano, consejo
from lasecre.frentes import _contiene_secreto
from lasecre.guarda_cua import GuardaCua, compromiso_en_pagina
from lasecre.progreso import es_paso_de_verificacion
from lasecre.util.fs import cerrojo, escribir_atomico

CLIC = "mcp__cua__click"


def fallo(estado):
    return {"ok": False, "estado": estado}


def memoria(raiz, revocar=None):
    carpeta = raiz / "cua-pasos"
    with cerrojo(carpeta / ".lock"):
        if revocar is not None:
            if not re.fullmatch(r"[a-f0-9]{64}", revocar):
                return fallo("id_invalido")
            ruta = carpeta / (revocar + ".json")
            if not ruta.exists():
                ruta = carpeta / "secuencias" / ruta.name
            progreso = carpeta / "pendientes" / ruta.name
            if not ruta.exists() and not progreso.exists():
                return fallo("no_existe")
            progreso.unlink(missing_ok=True)
            ruta.unlink(missing_ok=True)
            return {"ok": True}
        pasos = []
        for ruta in sorted(carpeta.glob("*.json")):
            ficha = json.loads(ruta.read_text())
            pasos.append(
                {"id": ruta.stem, "paso": ficha["paso"], "fallos": ficha["fallos"]}
            )
        for ruta in sorted((carpeta / "secuencias").glob("*.json")):
            ficha = json.loads(ruta.read_text())
            pasos.append(
                {
                    "id": ruta.stem,
                    "secuencia": ficha["nombre"],
                    "alias": ficha.get("alias", []),
                }
            )
        for ruta in sorted((carpeta / "pendientes").glob("*.json")):
            pendiente = _pendiente(ruta)
            if pendiente and not (carpeta / "secuencias" / ruta.name).exists():
                pasos.append({"id": ruta.stem, "pendiente": pendiente["nombre"]})
        return {"ok": True, "pasos": pasos}


@dataclass
class RGB:
    ancho: int
    alto: int
    datos: bytes

    def fila(self, x, y, ancho):
        inicio = (y * self.ancho + x) * 3
        return self.datos[inicio : inicio + ancho * 3]


def coincidencias(imagen, parche):
    """Como máximo dos posiciones exactas, alineadas con píxeles RGB."""
    filas = [parche.fila(0, y, parche.ancho) for y in range(parche.alto)]
    indice = max(range(parche.alto), key=lambda y: len(set(filas[y])))
    paso = imagen.ancho * 3
    inicio, puntos = 0, []
    while (pos := imagen.datos.find(filas[indice], inicio)) >= 0:
        inicio = pos + 1
        arriba = pos - indice * paso
        if pos % 3 or arriba < 0 or arriba % paso + parche.ancho * 3 > paso:
            continue
        if all(
            imagen.datos.startswith(fila, arriba + i * paso)
            for i, fila in enumerate(filas)
        ):
            puntos.append((arriba % paso // 3, arriba // paso))
            if len(puntos) == 2:
                break
    return puntos


def _imagen(datos):
    # ImageMagick normaliza también las capturas PNG de paleta o con alfa.
    png = base64.b64decode(datos, validate=True)
    ppm = subprocess.run(
        ["convert", "png:-", "-alpha", "off", "-depth", "8", "ppm:-"],
        input=png,
        capture_output=True,
        check=True,
        timeout=5,
    ).stdout
    firma, tamano, maximo, pixeles = ppm.split(b"\n", 3)
    ancho, alto = map(int, tamano.split())
    if firma != b"P6" or maximo != b"255" or len(pixeles) != ancho * alto * 3:
        raise SinControl("captura_no_apta")
    return RGB(ancho, alto, pixeles)


def _ventana(sesion, wid):
    respuesta = sesion.llamar("list_windows", {})
    return next(
        (v for v in respuesta.get("windows", ()) if v.get("window_id") == wid), {}
    )


class SinControl(ValueError):
    """El punto no se puede resolver con la captura actual."""


@dataclass
class ClicVisual:
    x: int
    y: int
    via: str
    ruta: Path
    ficha: dict

    def registrar(self, verificado):
        if self.via != "memoria" and not verificado:
            return
        if self.via == "memoria" and verificado and self.ficha["fallos"] == 0:
            return
        self.ficha["fallos"] = 0 if verificado else self.ficha["fallos"] + 1
        escribir_atomico(self.ruta, json.dumps(self.ficha))


def _localizar(carpeta, datos, app, titulo, paso, objetivo, verificar_titulo, x, y):
    imagen = _imagen(datos["screenshot_png_b64"])
    limites = datos.get("window_bounds") or {}
    escala = round(imagen.ancho / (limites.get("width") or imagen.ancho), 2)
    clave = json.dumps(
        [
            app,
            titulo,
            escala,
            paso.strip().casefold(),
            objetivo.strip().casefold(),
            verificar_titulo,
        ],
        ensure_ascii=False,
    )
    ruta = carpeta / (hashlib.sha256(clave.encode()).hexdigest() + ".json")
    zonas = set(cua_ocr.regiones(imagen, datos.get("elements", []), app))
    via = "demostracion"
    if x is None:
        ficha = json.loads(ruta.read_text()) if ruta.exists() else None
        if ficha and ficha["fallos"] < 2:
            parche = RGB(
                *ficha["tamano"], base64.b64decode(ficha["rgb"], validate=True)
            )
            dx, dy = ficha["offset"]
            puntos = coincidencias(imagen, parche)
            if len(puntos) > 1:
                raise SinControl("ambiguo")
            if puntos:
                px, py = puntos[0][0] + dx, puntos[0][1] + dy
                if not ficha.get("ocr") or any(
                    l <= px < l + w and t <= py < t + h for l, t, w, h in zonas
                ):
                    return ClicVisual(px, py, "memoria", ruta, ficha)
        paneles = (
            re.findall(
                r'^ *- tab panel = "([^"\n]+)" *$',
                datos.get("tree_markdown") or "",
                re.MULTILINE,
            )
            if app == "gnome-text-editor"
            else []
        )
        candidatos = cua_ocr.buscar(imagen, zonas, objetivo, paneles)
        if len(candidatos) > 1:
            raise SinControl("ambiguo")
        if not candidatos:
            raise SinControl("ausente" if ficha else "necesita_demostracion")
        x, y = candidatos[0]
        via = "ocr"
    if not (0 <= x < imagen.ancho and 0 <= y < imagen.alto):
        raise SinControl("fuera_de_ventana")
    izq, sup = max(0, x - 40), max(0, y - 15)
    ancho = min(imagen.ancho, x + 41) - izq
    alto = min(imagen.alto, y + 16) - sup
    parche = RGB(
        ancho, alto, b"".join(imagen.fila(izq, sup + i, ancho) for i in range(alto))
    )
    dx, dy = x - izq, y - sup
    ficha = {
        "paso": paso,
        "offset": [dx, dy],
        "tamano": [ancho, alto],
        "rgb": base64.b64encode(parche.datos).decode(),
        "fallos": 0,
    }
    ficha["ocr"] = via == "ocr"
    puntos = coincidencias(imagen, parche)
    if len(puntos) != 1:
        raise SinControl("ambiguo" if puntos else "ausente")
    return ClicVisual(puntos[0][0] + dx, puntos[0][1] + dy, via, ruta, ficha)


def _control_estable(antes, despues, app, punto):
    if not despues or not despues.get("screenshot_png_b64"):
        return False
    if antes["screenshot_png_b64"] == despues["screenshot_png_b64"]:
        return True
    # El cursor del documento puede parpadear. Verificar toda la zona de
    # controles, incluidas las otras pestañas, para detectar duplicados.
    try:

        def zonas(datos):
            imagen = _imagen(datos["screenshot_png_b64"])
            regiones = set(cua_ocr.regiones(imagen, datos.get("elements", []), app))
            if not any(
                x <= punto.x < x + w and y <= punto.y < y + h for x, y, w, h in regiones
            ):
                return None
            return (
                imagen.ancho,
                imagen.alto,
                {
                    r: b"".join(
                        imagen.fila(r[0], y, r[2]) for y in range(r[1], r[1] + r[3])
                    )
                    for r in regiones
                },
            )

        original = zonas(antes)
        return original is not None and original == zonas(despues)
    except (OSError, ValueError, subprocess.SubprocessError):
        return False


def _primera_linea(datos, esperado):
    if not datos or datos.get("window_title") != esperado:
        return None
    panel = esperado.rsplit(" (", 1)[0]
    elementos = datos.get("elements") or []
    # GTK puede exponer el contenido de pestañas inactivas. Vincula el
    # índice AX al panel cuyo nombre coincide con el título verificado.
    arbol = datos.get("tree_markdown") or ""
    paneles = re.split(r'^ *- tab panel = "([^"\n]+)" *$', arbol, flags=re.MULTILINE)
    secciones = [
        bloque
        for nombre, bloque in zip(paneles[1::2], paneles[2::2], strict=True)
        if nombre == panel
    ]
    if len(secciones) != 1:
        return None
    indices = re.findall(r"^ *- \[(\d+)\] text box ", secciones[0], re.MULTILINE)
    if len(indices) != 1:
        return None
    campos = [
        e.get("label")
        for e in elementos
        if e.get("role") == "text box" and e.get("element_index") == int(indices[0])
    ]
    if len(campos) != 1 or not isinstance(campos[0], str):
        return None
    texto = campos[0]
    if es_paso_de_verificacion(
        esperado, elementos, datos.get("tree_markdown")
    ) or sensible(texto):
        return None
    linea = texto.partition("\n")[0]
    return linea if len(linea) <= 240 else None


def sensible(texto):
    return (
        _contiene_secreto(texto)
        or re.search(
            r"password|contrase[ñn]a|secret|token|clave|api[_ -]?key|bearer|\bpin\b|[a-z0-9_-]{32,}",
            texto,
            re.IGNORECASE,
        )
        is not None
    )


def actuar(
    servicio,
    window_id,
    paso,
    objetivo,
    verificar_titulo,
    x=None,
    y=None,
    app_nombre=None,
    leer_linea=False,
):
    carpeta = servicio.rutas.raiz_estado / "cua-pasos"
    if not all(
        isinstance(s, str) and 0 < len(s.strip()) <= 200
        for s in (
            paso,
            objetivo,
            verificar_titulo if verificar_titulo is not None else objetivo,
        )
    ):
        return fallo("paso_invalido")
    if (
        type(leer_linea) is not bool
        or (window_id is None and app_nombre is None)
        or (window_id is not None and type(window_id) is not int)
        or (
            app_nombre is not None
            and (
                not isinstance(app_nombre, str)
                or not app_nombre.strip()
                or x is not None
            )
        )
        or (x is None) != (y is None)
        or x is not None
        and (type(x) is not int or type(y) is not int)
    ):
        return fallo("destino_invalido")
    if servicio.escritorio_estado()["estado"] != "tuyo":
        return fallo("sin_reserva")
    with cerrojo(carpeta / ".lock"), servicio.driver.sesion() as sesion:
        if window_id is None:
            ventanas = sesion.llamar("list_windows", {}).get("windows") or []
            candidatas = [
                v
                for v in ventanas
                if v.get("is_on_screen")
                and str(v.get("app_name") or "").casefold() == app_nombre.casefold()
            ]
            if len(candidatas) != 1:
                return fallo("ventana_ambigua" if candidatas else "ventana_ausente")
            v = candidatas[0]
            window_id = v.get("window_id")
            if type(window_id) is not int:
                return fallo("destino_invalido")
        else:
            v = _ventana(sesion, window_id)
        app = v.get("app_name")
        if app_nombre is not None and (
            not v.get("is_on_screen") or (app or "").casefold() != app_nombre.casefold()
        ):
            return fallo("contexto_cambiado")
        return _pulsar(
            servicio, sesion, v, paso, objetivo, verificar_titulo, x, y, leer_linea
        )


def _pulsar(servicio, sesion, v, paso, objetivo, verificar_titulo, x, y, leer_linea):
    carpeta = servicio.rutas.raiz_estado / "cua-pasos"
    window_id = v.get("window_id")
    titulo, app, pid = v.get("title"), v.get("app_name"), v.get("pid")
    if verificar_titulo is None:
        if (
            app != "gnome-text-editor"
            or " (" not in (titulo or "")
            or not titulo.endswith(" - Text Editor")
        ):
            return fallo("requiere_titulo")
        verificar_titulo = objetivo + titulo[titulo.rfind(" (") :]
    if not (titulo and app and pid) or titulo == verificar_titulo:
        return fallo("ventana_o_efecto_invalido")
    destino = {"pid": pid, "window_id": window_id}
    guarda = GuardaCua(servicio.almacen, servicio.propietario, servicio.reloj)
    guarda.anotar("mcp__cua__list_windows", {}, {"windows": [v]})

    def estado(imagen):
        datos = sesion.llamar(
            "get_window_state",
            dict(destino, include_screenshot=imagen, max_elements=400),
        )
        CuaDriver._exigir("get_window_state", datos)
        if datos.get("window_title") != titulo or es_paso_de_verificacion(
            titulo, datos.get("elements"), datos.get("tree_markdown"), app
        ):
            return None
        guarda.anotar("mcp__cua__get_window_state", destino, datos)
        return datos

    datos = estado(False)
    if datos is None:
        return fallo("pantalla_no_apta")
    opciones = [
        e
        for e in datos.get("elements", [])
        if e.get("element_token")
        and str(e.get("label", "")).casefold() == objetivo.casefold()
        and (
            e.get("role") in ("button", "push button", "menu item", "link")
            or "click" in (e.get("actions") or [])
        )
    ]
    if len(opciones) > 1:
        return fallo("ambiguo")
    plantilla = None
    if opciones:
        via = "atspi"
        args = dict(destino, element_token=opciones[0]["element_token"])
    else:
        if compromiso_en_pagina(objetivo, titulo):
            return fallo("usar_cua_con_aprobacion")
        datos = estado(True)
        if datos is None or not datos.get("screenshot_png_b64"):
            return fallo("captura_no_apta")
        try:
            plantilla = _localizar(
                carpeta, datos, app, titulo, paso, objetivo, verificar_titulo, x, y
            )
        except SinControl as exc:
            return fallo(str(exc))
        except FileNotFoundError:
            return fallo("falta_imagemagick")
        except (subprocess.SubprocessError, ValueError):
            return fallo("captura_no_apta")
        if plantilla.via in ("ocr", "memoria"):
            reciente = estado(True)
            if not _control_estable(datos, reciente, app, plantilla):
                return fallo("contexto_cambiado")
        via = plantilla.via
        args = dict(destino, x=plantilla.x, y=plantilla.y, delivery_mode="foreground")
    actual = _ventana(sesion, window_id)
    if (actual.get("pid"), actual.get("title")) != (
        pid,
        titulo,
    ) or servicio.escritorio_estado()["estado"] != "tuyo":
        return fallo("contexto_cambiado")
    motivo = consejo(CLIC, args, guarda.elemento_de(args))
    if motivo or guarda.revisar(CLIC, args):
        return fallo("bloqueado_por_guarda")
    args = con_primer_plano(CLIC, args) or args
    try:
        CuaDriver._exigir("click", sesion.llamar("click", args))
    except CuaError:
        return fallo("efecto_no_verificado")
    fin = time.monotonic() + 1.5
    while True:
        actual = _ventana(sesion, window_id)
        if actual.get("pid") == pid and actual.get("title") == verificar_titulo:
            if plantilla:
                plantilla.registrar(True)
            resultado = {"ok": True, "estado": "verificado", "via": via}
            if (
                leer_linea
                and app == "gnome-text-editor"
                and servicio.escritorio_estado()["estado"] == "tuyo"
            ):
                try:
                    final = sesion.llamar(
                        "get_window_state",
                        dict(destino, include_screenshot=False, max_elements=400),
                    )
                    CuaDriver._exigir("get_window_state", final)
                    linea = _primera_linea(final, verificar_titulo)
                    if linea is not None and _ventana(sesion, window_id) == actual:
                        resultado["primera_linea"] = linea
                except CuaError:
                    # El clic ya se verificó. Una lectura fallida no debe repetirlo.
                    pass
            return resultado
        if time.monotonic() >= fin:
            if plantilla:
                plantilla.registrar(False)
            return fallo("efecto_no_verificado")
        time.sleep(0.075)


_NAVEGACION = {
    "eog": {"Back", "Forward"},
    "org.gnome.nautilus": {"Home", "Back", "Forward"},
}


def _pasos_validos(pasos):
    if not isinstance(pasos, list) or not 2 <= len(pasos) <= 8:
        return False
    for p in pasos:
        if not isinstance(p, dict) or p.keys() - {
            "app",
            "objetivo",
            "verificar_titulo",
            "leer_linea",
        }:
            return False
        app, objetivo, titulo = (
            p.get("app"),
            p.get("objetivo"),
            p.get("verificar_titulo"),
        )
        if type(p.get("leer_linea", False)) is not bool:
            return False
        for texto in (app, objetivo, titulo if titulo is not None else objetivo):
            if (
                not isinstance(texto, str)
                or not texto.strip()
                or len(texto) > 200
                or not texto.isprintable()
                or _contiene_secreto(texto)
            ):
                return False
        if app.casefold() == "gnome-text-editor":
            if titulo is not None or not re.fullmatch(
                r"[\w .()-]+\.\w{1,12}", objetivo
            ):
                return False
        elif (
            objetivo not in _NAVEGACION.get(app.casefold(), set())
            or not titulo
            or p.get("leer_linea")
        ):
            return False
    return True


def _contexto(sesion, apps):
    visibles = sesion.llamar("list_windows", {}).get("windows") or []
    ventanas = {}
    for app in apps:
        candidatas = [
            v
            for v in visibles
            if v.get("is_on_screen") and (v.get("app_name") or "").casefold() == app
        ]
        if len(candidatas) != 1:
            return None
        v = candidatas[0]
        if (
            type(v.get("window_id")) is not int
            or not v.get("pid")
            or not v.get("title")
        ):
            return None
        ventanas[app] = (v["window_id"], v["pid"], v["title"])
    return ventanas


def _buscar_secuencia(ruta, nombre):
    if ruta.exists():
        return ruta, json.loads(ruta.read_text())
    for candidata in ruta.parent.glob("*.json"):
        ficha = json.loads(candidata.read_text())
        if any(
            alias.casefold() == nombre.casefold() for alias in ficha.get("alias", [])
        ):
            return candidata, ficha
    return ruta, None


def _guardar_secuencia(ruta, nombre, firma, pasos):
    # Vincular un nombre nuevo solo después de comprobar todos los efectos.
    for candidata in ruta.parent.glob("*.json"):
        ficha = json.loads(candidata.read_text())
        if ficha["inicio"] == firma and ficha["pasos"] == pasos:
            ficha.setdefault("alias", []).append(nombre)
            escribir_atomico(candidata, json.dumps(ficha))
            return "reutilizada"
    escribir_atomico(
        ruta, json.dumps({"nombre": nombre, "inicio": firma, "pasos": pasos})
    )
    return "aprendida"


def _pendiente(ruta):
    if not ruta.exists():
        return None
    progreso = json.loads(ruta.read_text())
    if not 0 <= time.time() - progreso["instante"] < 900:
        ruta.unlink(missing_ok=True)
        return None
    return progreso


def _firma_contexto(contexto, reserva):
    # Reanudar solo en las mismas ventanas y con el mismo dueño. No guardar su contenido.
    datos = (contexto, reserva.get("dueno"), reserva.get("turno"), reserva.get("desde"))
    return hashlib.sha256(json.dumps(datos, sort_keys=True).encode()).hexdigest()


def secuencia(servicio, nombre, pasos=None):
    """Guarda intenciones verificadas, nunca lecturas, capturas ni IDs efímeros."""
    if (
        not isinstance(nombre, str)
        or not re.fullmatch(r"[\w -]{1,64}", nombre)
        or not nombre.strip()
        or _contiene_secreto(nombre)
    ):
        return fallo("nombre_invalido")
    if servicio.escritorio_estado()["estado"] != "tuyo":
        return fallo("sin_reserva")
    carpeta = servicio.rutas.raiz_estado / "cua-pasos"
    nombre = nombre.strip()
    clave = hashlib.sha256(nombre.casefold().encode()).hexdigest()
    ruta = carpeta / "secuencias" / (clave + ".json")
    resultados = []
    with cerrojo(carpeta / ".lock"):
        ruta, ficha = _buscar_secuencia(ruta, nombre)
        progreso = carpeta / "pendientes" / ruta.name
        pendiente = _pendiente(progreso)
        if pasos is None:
            if not ficha and not pendiente:
                return fallo("secuencia_desconocida")
            pasos = (ficha or pendiente)["pasos"]
        if not _pasos_validos(pasos):
            return fallo("secuencia_invalida")
        if any(f and pasos != f["pasos"] for f in (ficha, pendiente)):
            return fallo("nombre_ocupado")
        apps = {p["app"].casefold() for p in pasos}
        try:
            with servicio.driver.sesion() as sesion:
                contexto = _contexto(sesion, apps)
                if not contexto:
                    return fallo("ventana_ausente_o_ambigua")
                titulos = {a: v[2] for a, v in contexto.items()}
                firma = hashlib.sha256(
                    json.dumps(titulos, sort_keys=True).encode()
                ).hexdigest()
                reserva = servicio.escritorio_estado()
                desde = 0
                if pendiente and pendiente["contexto"] == _firma_contexto(
                    contexto, reserva
                ):
                    desde = pendiente["confirmados"]
                    firma = pendiente["inicio"]
                elif pendiente:
                    return fallo("contexto_cambiado")
                if ficha and firma != ficha["inicio"]:
                    return fallo("inicio_distinto")
                for indice, p in enumerate(pasos[desde:], start=desde + 1):
                    app = p["app"].casefold()
                    wid, pid, titulo = contexto[app]
                    if (
                        servicio.escritorio_estado()["estado"] != "tuyo"
                        or _contexto(sesion, apps) != contexto
                    ):
                        return dict(fallo("contexto_cambiado"), resultados=resultados)
                    v = _ventana(sesion, wid)
                    if (v.get("pid"), v.get("title")) != (pid, titulo) or (
                        v.get("app_name") or ""
                    ).casefold() != app:
                        return dict(fallo("contexto_cambiado"), resultados=resultados)
                    objetivo = p["objetivo"]
                    leer = p.get("leer_linea", False)
                    r = _pulsar(
                        servicio,
                        sesion,
                        v,
                        objetivo,
                        objetivo,
                        p.get("verificar_titulo"),
                        None,
                        None,
                        leer,
                    )
                    if not r["ok"]:
                        return dict(r, resultados=resultados)
                    resultados.append(r)
                    if leer and "primera_linea" not in r:
                        return dict(
                            fallo("lectura_no_verificada"), resultados=resultados
                        )
                    destino = (
                        p.get("verificar_titulo")
                        or objetivo + titulo[titulo.rfind(" (") :]
                    )
                    contexto[app] = (wid, pid, destino)
                    if indice < len(pasos):
                        punto = {
                            "nombre": nombre,
                            "pasos": pasos,
                            "inicio": firma,
                            "contexto": _firma_contexto(contexto, reserva),
                            "confirmados": indice,
                            "instante": time.time(),
                        }
                        escribir_atomico(progreso, json.dumps(punto))
                if (
                    _contexto(sesion, apps) != contexto
                    or servicio.escritorio_estado()["estado"] != "tuyo"
                ):
                    return dict(fallo("contexto_cambiado"), resultados=resultados)
        except CuaError:
            return dict(fallo("cua_no_disponible"), resultados=resultados)
        estado = (
            "reutilizada" if ficha else _guardar_secuencia(ruta, nombre, firma, pasos)
        )
        progreso.unlink(missing_ok=True)
        return {
            "ok": True,
            "reanudada_desde": desde,
            "estado": estado,
            "resultados": resultados,
        }
