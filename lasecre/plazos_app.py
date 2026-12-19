"""Los plazos de la persona para la app y para la secre (`GET /api/plazos`, `plazos_listar`).

Junta las entregas que traen los módulos, los lazos con fecha confirmada, los
frentes (Todoist, Calendar, plazos escritos en correos), los avisos con plazo
confirmado y los plazos que se apuntan a mano (La persona desde Naru o la secre).
Nada se inventa: toda fecha lleva su `fuente` y `plazo_confirmado`.

Antes vivía en `scripts/secre-enlace-t3`; está aquí para que el servidor de
herramientas de la secre lea lo mismo que la app.
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import re
import secrets
import sys
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo
from lasecre.instancia import zona_local

def _momento(texto) -> datetime | None:
    try:
        momento = datetime.fromisoformat(str(texto).replace("Z", "+00:00"))
    except ValueError:
        return None
    return momento if momento.tzinfo else None


# El nombre que ve la persona de cada fuente de plazos (`fuente_nombre`); `fuente` sigue siendo la URL o el id.
FUENTE_VISIBLE = {"lazo": "La secre", "todoist": "Todoist",
                  "calendar": "Google Calendar", "correo": "Gmail", "whatsapp": "WhatsApp"}

# Cómo se clasifica un plazo (La persona preguntó, 2026-12-10):
# - `categoria` = de dónde sale: lo de un módulo, la suya (`Modulo.categoria_plazos`, p. ej.
#   universidad); Todoist y lazos manuales → tareas;
#   Calendar → agenda; un correo (frente, aviso o lazo de un hilo) → correo; lo demás → otros.
# - `tipo` = qué hay que hacer: entrega o examen (por el título), tarea, invitacion,
#   respuesta (esperas a otro) o plazo_escrito (una fecha que pone un mensaje, con su `cita`).
CATEGORIAS_PLAZO = ("universidad", "tareas", "agenda", "correo", "otros")
TIPOS_PLAZO = ("entrega", "examen", "tarea", "invitacion", "respuesta", "plazo_escrito")
# Si dos fuentes dan el mismo plazo, gana la estructurada, luego el lazo y luego el texto.
PRIORIDAD_ESTRUCTURADA, PRIORIDAD_LAZO, PRIORIDAD_TEXTO = 0, 1, 2
_EXAMEN = re.compile(r"\b(examen|parcial|final|prova|control)\b", re.I)


def _humanizar_plazo(fila: dict, ahora: datetime) -> dict:
    """Campos aditivos para la app: nada de lo que ya había cambia."""
    from lasecre import asignaturas, modulo

    corta, nombre = asignaturas.partir(fila["asignatura"])
    momento = _momento(fila["fecha"]) if fila["fecha"] else None
    return {**fila, "fuente_nombre": fila.get("fuente_nombre") or (FUENTE_VISIBLE | modulo.fuentes()).get(fila["origen"], fila["origen"]),
            "asignatura_corta": corta, "asignatura_nombre": nombre,
            "vencido": bool(momento and momento < ahora)}


def _fuente_texto(fuente, defecto: str) -> str:
    """La `fuente` de un plazo en texto: tal cual si es texto; si es un dict, sus pares."""
    if isinstance(fuente, str) and fuente.strip():
        return fuente.strip()
    if isinstance(fuente, dict):
        pares = [f"{k}={v}" for k, v in fuente.items() if isinstance(v, (str, int, float)) and str(v)]
        if pares:
            return ", ".join(pares)[:200]
    return defecto


def _hilo_de_clave(clave: str) -> str:
    """`correo:<cuenta>:<hilo>` o `gmail:<hilo>` → `<hilo>`; vacío si no es de un hilo."""
    partes = (clave or "").split(":")
    if partes[0] == "correo" and len(partes) >= 3:
        return partes[-1]
    if partes[0] == "gmail" and len(partes) == 2:
        return partes[1]
    return ""


def _fila_general(*, id_, origen, titulo, momento, fuente, url, categoria, tipo, cita="",
                  fuente_nombre="") -> dict:
    fila = {"id": id_, "origen": origen, "titulo": titulo, "asignatura": "",
            "fecha": momento.isoformat(), "fuente": fuente, "estado_entrega": "pendiente",
            "plazo_confirmado": True, "url": url, "categoria": categoria, "tipo": tipo, "cita": cita}
    if fuente_nombre:
        fila["fuente_nombre"] = fuente_nombre
    return fila


def _plazos_de_frentes(raiz: Path, ahora: datetime) -> list[tuple[str, int, dict]]:
    """`(clave, prioridad, fila)` de `frentes.json`: solo abiertos, con plazo confirmado y `vence` futuro."""
    from lasecre import frentes

    try:
        datos = json.loads((raiz / frentes.SNAPSHOT_JSON).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(datos, dict):
        return []
    salida = []
    for cubo in ("tu_con_fecha", "tu_sin_fecha", "otros", "secre"):
        for f in datos.get(cubo) or []:
            if not isinstance(f, dict) or f.get("estado", "abierto") != "abierto":
                continue
            plazo = f.get("plazo") if isinstance(f.get("plazo"), dict) else {}
            momento = _momento(plazo.get("vence")) if plazo.get("vence") else None
            if plazo.get("plazo_confirmado") is not True or momento is None or momento < ahora:
                continue
            clave, fuente = str(f.get("clave") or ""), str(f.get("fuente") or "")
            titulo = str(f.get("titulo") or "").strip()
            if not clave or not titulo:
                continue
            comun = dict(id_=f"frente:{clave}", titulo=titulo, momento=momento,
                         fuente=_fuente_texto(plazo.get("fuente"), clave), url=str(f.get("url") or ""))
            if fuente == "todoist":
                fila, prioridad = _fila_general(origen="todoist", categoria="tareas", tipo="tarea",
                                                **comun), PRIORIDAD_ESTRUCTURADA
            elif fuente == "calendar":
                fila, prioridad = _fila_general(origen="calendar", categoria="agenda", tipo="invitacion",
                                                **comun), PRIORIDAD_ESTRUCTURADA
            elif fuente in ("correo", "whatsapp"):
                tipo = "respuesta" if f.get("dueno") == "otro" else "plazo_escrito"
                fila = _fila_general(origen=fuente, categoria="correo" if fuente == "correo" else "otros",
                                     tipo=tipo, cita=str(plazo.get("texto") or "")[:200], **comun)
                prioridad = PRIORIDAD_TEXTO
            elif clave.startswith("lazo:"):
                manual = clave.startswith("lazo:manual:")
                fila = _fila_general(origen="lazo", categoria="tareas" if manual else "otros",
                                     tipo="tarea" if manual else "plazo_escrito", **comun)
                prioridad = PRIORIDAD_LAZO
            else:
                continue
            hilo = _hilo_de_clave(clave) if fuente == "correo" else ""
            salida.append((f"hilo:{hilo}" if hilo else clave, prioridad, fila))
    return salida


def _plazos_de_avisos(raiz: Path, ahora: datetime) -> list[tuple[str, int, dict]]:
    """Avisos abiertos con `contexto.plazo` confirmado y futuro. Sin libro, nada (y no lo crea)."""
    from lasecre import eventos, modulo, pagina_aviso

    if not (raiz / eventos.FICHERO).exists():
        return []
    salida = []
    for fila in eventos.Libro(raiz).abiertos():
        plazo = (fila.contexto or {}).get("plazo")
        if not isinstance(plazo, dict) or plazo.get("plazo_confirmado") is not True:
            continue
        momento = _momento(plazo.get("vence")) if plazo.get("vence") else None
        if momento is None or momento < ahora:
            continue
        hilo = str((fila.contexto or {}).get("gmail_hilo") or "") or _hilo_de_clave(fila.clave)
        categoria = {"correo": "correo", "agenda": "agenda"}.get(fila.grupo, "otros")
        origen = pagina_aviso.fuente_de(fila)
        nombre = "Gmail" if hilo or fila.grupo == "correo" else (origen or {}).get("nombre") or "La secre"
        de_modulo = modulo.web_de(f"{_fuente_texto(plazo.get('fuente'), '')} {fila.url_externa}")
        if de_modulo:
            categoria = de_modulo[2] or categoria
            nombre = de_modulo[1][:1].upper() + de_modulo[1][1:]
        salida.append((f"hilo:{hilo}" if hilo else f"aviso:{fila.short_id}", PRIORIDAD_TEXTO, _fila_general(
            id_=f"aviso:{fila.short_id}", origen="aviso", titulo=pagina_aviso.titulo_humano(fila.titulo)[0],
            momento=momento, fuente=_fuente_texto(plazo.get("fuente"), f"ev_{fila.short_id}"),
            url=fila.url_externa or "", categoria=categoria, tipo="plazo_escrito",
            cita=str(plazo.get("texto") or "")[:200], fuente_nombre=nombre)))
    return salida


def plazos(raiz: Path, ahora: datetime | None = None, incluir_ocultos: bool = False) -> dict:
    """`GET /api/plazos`: entregas de los módulos, lazos con fecha confirmada,
    frentes con plazo confirmado (Todoist, invitaciones de Calendar, plazos
    escritos en correos) y avisos abiertos con plazo confirmado, por fecha.

    Toda fecha con su `fuente`; nada se inventa: de las fuentes nuevas solo sale
    lo que tiene `plazo_confirmado` y `vence` futuro. Una entrega de un módulo sin
    fecha sigue saliendo al final con `plazo_confirmado: false`. Si dos fuentes
    dan el mismo plazo (un lazo y su frente comparten hilo), gana la estructurada,
    luego el lazo y luego el texto de un correo. Cada fila lleva además
    `fuente_nombre`, `asignatura_corta`, `asignatura_nombre`, `vencido`,
    `categoria`, `tipo` y `cita` (ver `CATEGORIAS_PLAZO`)."""
    from lasecre import lazos, modulo

    ahora = ahora or datetime.now(timezone.utc)
    candidatas: list[tuple[str, int, dict]] = []
    for m in modulo.MODULOS.values():
        if m.plazos is not None:
            candidatas.extend(m.plazos(raiz))
    for lazo in lazos.Lazos(raiz, solo_lectura=True).listar("abierto"):
        if not (lazo.plazo_confirmado and lazo.vence):
            continue
        ctx = lazo.contexto or {}
        if lazo.tipo == "correo":
            clave, categoria, tipo = (f"hilo:{ctx['hilo']}" if ctx.get("hilo") else f"lazo:{lazo.id}",
                                      "correo", "respuesta")
        elif lazo.tipo == "manual":
            clave, categoria, tipo = f"lazo:manual:{lazo.clave}", "tareas", "tarea"
        else:
            clave, categoria, tipo = f"lazo:{lazo.tipo}:{lazo.clave}", "otros", "plazo_escrito"
        candidatas.append((clave, PRIORIDAD_LAZO, {
            "id": f"lazo:{lazo.id}", "origen": "lazo", "titulo": lazo.titulo, "asignatura": "",
            "fecha": lazo.vence.isoformat(), "fuente": lazo.vence_fuente,
            "estado_entrega": "pendiente", "plazo_confirmado": True,
            "url": str(ctx.get("url") or ""), "categoria": categoria, "tipo": tipo, "cita": ""}))
    for origen in (_plazos_de_frentes, _plazos_de_avisos):
        try:
            candidatas.extend(origen(raiz, ahora))
        except Exception as fallo:  # noqa: BLE001 — una fuente rota no tumba las demás
            print(f"plazos: {origen.__name__} falló: {type(fallo).__name__}", file=sys.stderr)
    elegidas: dict[str, tuple[int, int, dict]] = {}
    for orden, (clave, prioridad, fila) in enumerate(candidatas):
        previa = elegidas.get(clave)
        if previa is None or prioridad < previa[0]:
            elegidas[clave] = (prioridad, previa[1] if previa else orden, fila)
    filas = [fila for _, _, fila in sorted(elegidas.values(), key=lambda e: e[1])]
    # Un aviso que anuncia una entrega de un módulo («Bústia nueva en XC: Lab 12») es
    # esa misma entrega: misma fecha y el título de la entrega dentro del suyo.
    entregas = [(f["fecha"], f["titulo"].casefold()) for f in filas
                if f["categoria"] == "universidad" and f["origen"] != "aviso" and f["titulo"]]
    filas = [f for f in filas if f["origen"] != "aviso" or not any(
        fecha and _momento(fecha) == _momento(f["fecha"]) and t in f["titulo"].casefold()
        for fecha, t in entregas)]
    filas.extend(_fila_manual(m) for m in leer_manuales(raiz))
    ocultos = leer_ocultos(raiz)
    if not incluir_ocultos:
        filas = [f for f in filas if f["id"] not in ocultos]
    fin = datetime.max.replace(tzinfo=timezone.utc)
    filas.sort(key=lambda f: (f["fecha"] is None, _orden(f["fecha"]) or fin, f["titulo"]))
    return {"ok": True, "plazos": [_con_acciones(_humanizar_plazo(f, ahora), ahora, ocultos)
                                   for f in filas]}


def _orden(fecha) -> datetime | None:
    """El momento para ordenar: un día sin hora cuenta hasta su final en Madrid."""
    if fecha and _DIA.match(str(fecha)):
        return datetime.fromisoformat(f"{fecha}T23:59:59").replace(tzinfo=ZONA)
    return _momento(fecha) if fecha else None


def _con_acciones(fila: dict, ahora: datetime, ocultos: set[str]) -> dict:
    """`manual`, `oculto` y lo que se puede hacer con cada plazo: los apuntados a mano
    se editan y se borran; los de otras fuentes solo se ocultan."""
    manual = fila["origen"] == ORIGEN_MANUAL
    oculto = fila["id"] in ocultos
    if manual:
        acciones = ["editar", "borrar"]
    else:
        acciones = ["mostrar"] if oculto else ["ocultar"]
    if fila.get("url"):
        acciones.insert(0, "abrir")
    fuera = {**fila, "manual": manual, "oculto": oculto, "acciones": acciones}
    if fila["fecha"] and _DIA.match(str(fila["fecha"])):
        fuera["vencido"] = _orden(fila["fecha"]) < ahora
    return fuera


# --- plazos apuntados a mano (La persona desde Naru o la secre) ------------------------------

ORIGEN_MANUAL = "manual"
FICHERO_MANUALES = "plazos-manuales.json"
FICHERO_OCULTOS = "plazos-ocultos.json"
ZONA = zona_local()
_DIA = re.compile(r"\A\d{4}-\d{2}-\d{2}\Z")
_ID_MANUAL = re.compile(r"\A(?:manual:)?(m_[0-9a-f]{8})\Z")
FUENTE_DUENO = "La persona, desde la app"
MAX_TITULO = 200


class PlazoInvalido(ValueError):
    """Un plazo que no se puede guardar; el texto se le puede decir a la persona."""


def _leer_json(ruta: Path, clave: str) -> list:
    try:
        datos = json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    valor = datos.get(clave) if isinstance(datos, dict) else None
    return valor if isinstance(valor, list) else []


@contextlib.contextmanager
def _cerrojo(raiz: Path):
    """Un escritor a la vez entre el enlace y el servidor de herramientas."""
    Path(raiz).mkdir(parents=True, exist_ok=True)
    with open(Path(raiz) / "plazos-manuales.lock", "a+") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


def leer_manuales(raiz: Path) -> list[dict]:
    return [m for m in _leer_json(Path(raiz) / FICHERO_MANUALES, "plazos")
            if isinstance(m, dict) and _ID_MANUAL.match(str(m.get("id") or ""))]


def leer_ocultos(raiz: Path) -> set[str]:
    return {str(x) for x in _leer_json(Path(raiz) / FICHERO_OCULTOS, "ocultos") if isinstance(x, str)}


def _fila_manual(m: dict) -> dict:
    fuente = str(m.get("fuente") or "")
    return {"id": f"manual:{m['id']}", "origen": ORIGEN_MANUAL, "titulo": str(m.get("titulo") or ""),
            "asignatura": "", "fecha": m.get("fecha"), "fuente": fuente,
            "fuente_nombre": "Tú" if fuente.startswith("La persona") else "La secre",
            "estado_entrega": "pendiente", "plazo_confirmado": bool(m.get("plazo_confirmado")),
            "url": str(m.get("url") or ""), "categoria": m.get("categoria") or "tareas",
            "tipo": m.get("tipo") or "tarea", "cita": "", "nota": str(m.get("nota") or "")}


def _fecha_manual(valor) -> str | None:
    """`AAAA-MM-DD` (un día, sin hora) o una fecha y hora; sin zona, de Madrid."""
    if valor in (None, ""):
        return None
    texto = str(valor).strip()
    try:
        if _DIA.match(texto):
            datetime.fromisoformat(texto)
            return texto
        momento = datetime.fromisoformat(texto.replace("Z", "+00:00"))
    except ValueError:
        raise PlazoInvalido("La fecha no se entiende: usa AAAA-MM-DD o AAAA-MM-DDTHH:MM.") from None
    if momento.tzinfo is None:
        momento = momento.replace(tzinfo=ZONA)
    return momento.replace(second=0, microsecond=0).isoformat()


def id_manual(id_: str) -> str | None:
    """`m_xxxxxxxx` de un id de plazo manual (con o sin `manual:`); None si no lo es."""
    hallado = _ID_MANUAL.match(str(id_ or "").strip())
    return hallado.group(1) if hallado else None


def guardar_plazo(raiz: Path, datos: dict, id_: str | None = None,
                  ahora: datetime | None = None) -> dict:
    """Crea (sin `id_`) o cambia un plazo manual y devuelve su fila. Al crear,
    `titulo`, `fuente` y `plazo_confirmado` son obligatorios; sin fecha no hay
    plazo confirmado. `PlazoInvalido` si algo no vale; `KeyError` si no existe
    o no es manual."""
    if not isinstance(datos, dict):
        raise PlazoInvalido("El plazo es un objeto.")
    ahora = ahora or datetime.now(timezone.utc)
    permitidos = {"titulo", "fecha", "fuente", "plazo_confirmado", "categoria", "tipo", "nota", "url"}
    sobran = set(datos) - permitidos
    if sobran:
        raise PlazoInvalido(f"No sé qué es {', '.join(sorted(sobran))}.")
    with _cerrojo(raiz):
        manuales = leer_manuales(raiz)
        if id_ is None:
            for campo in ("titulo", "fuente", "plazo_confirmado"):
                if campo not in datos:
                    raise PlazoInvalido(f"Falta «{campo}».")
            previo = {"id": f"m_{secrets.token_hex(4)}", "creado": ahora.isoformat()}
        else:
            propio = id_manual(id_)
            previo = next((m for m in manuales if m["id"] == propio), None)
            if previo is None:
                raise KeyError(id_)
        nuevo = {**previo}
        if "titulo" in datos:
            titulo = " ".join(str(datos["titulo"] or "").split())
            if not titulo or len(titulo) > MAX_TITULO:
                raise PlazoInvalido(f"El título va de 1 a {MAX_TITULO} caracteres.")
            nuevo["titulo"] = titulo
        if "fuente" in datos:
            fuente = " ".join(str(datos["fuente"] or "").split())
            if not fuente or len(fuente) > 200:
                raise PlazoInvalido("Toda fecha lleva su fuente: quién lo apunta y por qué.")
            nuevo["fuente"] = fuente
        if "fecha" in datos:
            nuevo["fecha"] = _fecha_manual(datos["fecha"])
            if id_ is not None and nuevo["fecha"] != previo.get("fecha"):
                # una fecha nueva es una afirmación nueva: de dónde sale y si es exacta
                for campo in ("fuente", "plazo_confirmado"):
                    if campo not in datos:
                        raise PlazoInvalido(f"Para cambiar la fecha, di también «{campo}».")
        if "plazo_confirmado" in datos:
            if not isinstance(datos["plazo_confirmado"], bool):
                raise PlazoInvalido("«plazo_confirmado» es true o false.")
            nuevo["plazo_confirmado"] = datos["plazo_confirmado"]
        for campo, validos in (("categoria", CATEGORIAS_PLAZO), ("tipo", TIPOS_PLAZO)):
            if campo in datos:
                if datos[campo] not in validos:
                    raise PlazoInvalido(f"«{campo}» es {', '.join(validos)}.")
                nuevo[campo] = datos[campo]
        for campo, tope in (("nota", 500), ("url", 2000)):
            if campo in datos:
                nuevo[campo] = str(datos[campo] or "").strip()[:tope]
        if nuevo.get("url") and not re.match(r"\Ahttps?://", nuevo["url"]):
            raise PlazoInvalido("El enlace empieza por http:// o https://.")
        if not nuevo.get("fecha"):
            nuevo["fecha"], nuevo["plazo_confirmado"] = None, False
        nuevo["actualizado"] = ahora.isoformat()
        resto = [m for m in manuales if m["id"] != nuevo["id"]]
        _escribir(raiz, FICHERO_MANUALES, {"plazos": [*resto, nuevo]})
    _avisar(raiz)
    return _con_acciones(_humanizar_plazo(_fila_manual(nuevo), ahora), ahora, set())


def buscar_manual(raiz: Path, id_: str, ahora: datetime | None = None) -> dict | None:
    """La fila de un plazo manual, como la ve la app; None si no existe."""
    propio = id_manual(id_)
    previo = next((m for m in leer_manuales(raiz) if m["id"] == propio), None) if propio else None
    if previo is None:
        return None
    ahora = ahora or datetime.now(timezone.utc)
    return _con_acciones(_humanizar_plazo(_fila_manual(previo), ahora), ahora, set())


def borrar_plazo(raiz: Path, id_: str, ahora: datetime | None = None) -> dict | None:
    """Borra un plazo manual y devuelve su fila (para deshacer). `PlazoInvalido`
    si no es manual (esos se ocultan); None si no existía."""
    propio = id_manual(id_)
    if propio is None:
        raise PlazoInvalido("Solo se borran los plazos apuntados a mano; los demás se ocultan.")
    with _cerrojo(raiz):
        manuales = leer_manuales(raiz)
        previo = next((m for m in manuales if m["id"] == propio), None)
        if previo is None:
            return None
        _escribir(raiz, FICHERO_MANUALES, {"plazos": [m for m in manuales if m["id"] != propio]})
    _avisar(raiz)
    ahora = ahora or datetime.now(timezone.utc)
    return _con_acciones(_humanizar_plazo(_fila_manual(previo), ahora), ahora, set())


def manual_crudo(raiz: Path, id_: str) -> dict | None:
    """El plazo manual tal como está guardado (para poder dejarlo como estaba)."""
    propio = id_manual(id_)
    return next((dict(m) for m in leer_manuales(raiz) if m["id"] == propio), None) if propio else None


def restaurar_manual(raiz: Path, id_: str, crudo: dict | None) -> None:
    """Deja el plazo manual `id_` como `crudo` (lo que dio `manual_crudo`); con
    None, lo quita. Es el «Deshacer» de lo que la secre apuntó o cambió."""
    propio = id_manual(id_)
    if propio is None or (crudo is not None and crudo.get("id") != propio):
        raise PlazoInvalido("Solo se restauran plazos apuntados a mano.")
    with _cerrojo(raiz):
        resto = [m for m in leer_manuales(raiz) if m["id"] != propio]
        _escribir(raiz, FICHERO_MANUALES, {"plazos": resto + ([dict(crudo)] if crudo else [])})
    _avisar(raiz)


def ocultar_plazo(raiz: Path, id_: str, oculto: bool = True) -> bool:
    """Oculta (o vuelve a mostrar) un plazo que viene de otra fuente. True si cambió."""
    id_ = str(id_ or "").strip()
    if not id_ or len(id_) > 300:
        raise PlazoInvalido("Falta el id del plazo.")
    if id_manual(id_):
        raise PlazoInvalido("Un plazo apuntado a mano se borra, no se oculta.")
    with _cerrojo(raiz):
        ocultos = leer_ocultos(raiz)
        antes = set(ocultos)
        (ocultos.add if oculto else ocultos.discard)(id_)
        if ocultos == antes:
            return False
        _escribir(raiz, FICHERO_OCULTOS, {"ocultos": sorted(ocultos)})
    _avisar(raiz)
    return True


def _escribir(raiz: Path, nombre: str, datos: dict) -> None:
    from lasecre.util.fs import escribir_atomico

    escribir_atomico(Path(raiz) / nombre, json.dumps(datos, ensure_ascii=False, indent=1))


def _avisar(raiz: Path) -> None:
    from lasecre import bandeja_avisos

    bandeja_avisos.avisar_cambio(raiz, "plazos")
