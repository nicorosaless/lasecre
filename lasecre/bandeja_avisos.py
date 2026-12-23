"""La Bandeja de Naru, gestionable desde la lista y por la secre.

Una sola regla para la app (`GET /api/avisos`, `POST /api/avisos/<id>/accion`)
y para las herramientas de la secre (`bandeja_listar`, `bandeja_actuar`,
`bandeja_filtros`):

- `cierre` de cada aviso: `tu` (lo cierras tú: un correo que pide algo, un
  plazo), `solo` (operación de la caja, CI o T3: se cierra cuando se arregla)
  o `info` (no pide nada: un resumen, un «ya está», algo que terminó).
- `acciones` permitidas, la principal primero: `hecho` solo con `cierre: tu`;
  lo demás, `archivar`. `silenciar` siempre que esté abierto. `responder` si
  es un hilo de correo y `abrir` si hay un enlace. Un resuelto: solo `abrir`.
- Los filtros de la Bandeja viven en la caja (`bandeja-filtros.json`): qué
  chips se ven, en qué orden, y los personalizados (remitente, palabras,
  categoría o fuente).
- Cada cambio (de la app o de la secre) toca `naru-cambios.json`; el enlace lo
  vigila y manda el evento `bandeja` a la app, que vuelve a leer.

Sin red ni Hermes.
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import re
import secrets
import unicodedata
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from lasecre.instancia import zona_local

CIERRES = ("tu", "solo", "info")
ACCIONES = ("hecho", "archivar", "silenciar", "responder", "abrir")
# Lo que la caja ejecuta; `responder` y `abrir` los hace la app.
ACCIONES_CAJA = ("hecho", "archivar", "silenciar")

CATEGORIA = {"caja": "sistema", "ci": "sistema", "t3": "sistema", "correo": "correo",
             "agenda": "agenda", "cuentas": "cuentas", "equnovo": "proyectos"}
CATEGORIAS = ("sistema", "correo", "agenda", "cuentas", "proyectos", "otros")

# Alertas técnicas de la caja, de CI y de T3: se archivan (o el productor manda «ya
# está»). Un correo clasificado en «CI» no entra: lo cierras tú. Los servicios propios de
# una instancia se suman con `origenes_solo` en su legado (`lasecre.legado`).
ORIGENES_SOLO = ("caja", "ci", "t3")


def origenes_solo() -> tuple[str, ...]:
    from lasecre import legado

    propios = legado.valor("origenes_solo", [])
    return ORIGENES_SOLO + tuple(str(o) for o in propios if isinstance(propios, list))
# Resúmenes, procesos que terminaron y novedades que ya están en Plazos.
ORIGENES_INFO = ("vigilancia", "trabajo", "uso-semanal", "casos", "eventos-semana")
def _origenes_info_de_modulos() -> tuple[str, ...]:
    from lasecre import modulo

    return tuple(modulo.union("origenes_info"))


_NO_PIDE = re.compile(r"\bno te pide nada\b|\bno tienes que hacer nada\b", re.I)


def categoria_de(grupo: str) -> str:
    return CATEGORIA.get(grupo or "", "otros")


def _resolucion(titulo: str) -> bool:
    from lasecre.eventos import es_resolucion

    return es_resolucion(titulo or "") is not None


def cierre_de(fila) -> str:
    """`tu`, `solo` o `info` (ver arriba). Decide el origen, no el grupo: un
    correo clasificado en «CI» lo cierras tú, no se cierra solo."""
    ctx = fila.contexto if isinstance(getattr(fila, "contexto", None), dict) else {}
    titulo = fila.titulo or ""
    if (ctx.get("informativo") is True or fila.origen in ORIGENES_INFO + _origenes_info_de_modulos() or _resolucion(titulo)
            or titulo.lstrip().startswith("✅")
            or _NO_PIDE.search(f"{titulo} {fila.resumen or ''}")):
        return "info"
    if fila.origen in origenes_solo():
        return "solo"
    return "tu"


def hilo_gmail(fila) -> str:
    ctx = fila.contexto if isinstance(getattr(fila, "contexto", None), dict) else {}
    return str(ctx.get("gmail_hilo") or "")


# Buzones que no lee nadie: ni se les contesta ni «piden respuesta», aunque sean un hilo de correo.
_BUZON_AUTOMATICO = re.compile(
    r"\b(?:no|not|do[-_. ]?not)[-_. ]?(?:reply|responder|respongueu|contestar|contesteu)\b|\bnoreply|"
    r"\b(?:notifications?|notify|newsletter|mailer(?:-daemon)?|postmaster|alerts?|updates?|marketing)@|"
    r"@(?:news|newsletter|updates?|notify|notifications?|email|mailing|marketing)\.", re.I)
# Que un correo se pueda contestar no quiere decir que espere respuesta: tiene que pedir algo.
_PIDE_ALGO = re.compile(
    r"\?|\b(?:te|os) (?:pide|piden|pregunta|preguntan|propone|proponen|invita|invitan)\b|"
    r"\b(?:espera|esperan) (?:tu|una|vuestra) (?:respuesta|confirmación|contestación)\b|"
    r"\b(?:confirma|contesta|responde|contéstale|respóndele)\b", re.I)


def buzon_automatico(de: str) -> bool:
    return bool(_BUZON_AUTOMATICO.search(de or ""))


def _pide_respuesta(fila, acciones: list[str]) -> bool:
    """Lo que diga quien lo emitió (`pide_respuesta` en el contexto). Si no dice nada: un
    correo de una persona que pide algo. Un seguimiento espera a otro, no a ti."""
    pide = _ctx(fila).get("pide_respuesta")
    if isinstance(pide, bool):
        return pide
    return ("responder" in acciones and fila.origen != ORIGEN_SEGUIMIENTO
            and bool(_PIDE_ALGO.search(f"{fila.titulo or ''} {fila.resumen or ''}")))


def acciones_de(fila, *, resuelto: bool, fuente: dict | None) -> list[str]:
    """Lo que se puede hacer con el aviso, la principal primero."""
    abrir = ["abrir"] if fuente and (fuente.get("url") or fuente.get("app")) else []
    if resuelto:
        return abrir
    cierre = cierre_de(fila)
    fuera = ["hecho" if cierre == "tu" else "archivar", "silenciar"]
    if cierre == "tu" and hilo_gmail(fila) and not buzon_automatico(str(_ctx(fila).get("de") or "")):
        fuera.append("responder")
    return fuera + abrir


# --- Bandeja v3: los campos nuevos de cada aviso (contrato de la app §1.1) ---------------

# El `origen` que ve la app. Es un conjunto abierto: lo que no está aquí lo pone
# el productor en `contexto.origen_app` (un módulo, con sus propios nombres) o
# sale el origen del productor tal cual, y la app lo trata como `otro`.
ORIGEN_APP_POR_GRUPO = {"correo": "correo", "cuentas": "correo", "caja": "sistema",
                        "ci": "sistema", "t3": "sistema"}
ORIGEN_APP_POR_PRODUCTOR = {"whatsapp": "mensajes", "calendario": "calendario",
                            "eventos-semana": "calendario"}
# Los seguimientos (`lasecre.lazos`): algo tuyo que espera a otro.
ORIGEN_SEGUIMIENTO = "lazos"
_ZONA = zona_local()
_DIAS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")
_MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
          "septiembre", "octubre", "noviembre", "diciembre")
_FUENTE_PLAZO = {"correo": "el correo", "evento": "el texto del aviso", "linea": "el correo"}


def _ctx(fila) -> dict:
    ctx = getattr(fila, "contexto", None)
    return ctx if isinstance(ctx, dict) else {}


def origen_app(fila) -> str:
    ctx = _ctx(fila)
    propio = ctx.get("origen_app")
    if isinstance(propio, str) and propio.strip():
        return propio.strip()
    if fila.origen in ORIGEN_APP_POR_PRODUCTOR:
        return ORIGEN_APP_POR_PRODUCTOR[fila.origen]
    if ctx.get("gmail_mensaje") and ctx.get("de"):
        return "correo"      # un correo clasificado en «CI» sigue siendo un correo
    return ORIGEN_APP_POR_GRUPO.get(fila.grupo, fila.origen or "otro")


_FUENTE_TECNICA = re.compile(r"^\w+:\S+$")      # una URL o «campus:nombre_de_funcion»


def _fuente_legible(fuente, nombre_visible="") -> str:
    """El nombre que lee la persona. Una URL o el nombre de una función no lo son: `nombre_visible`."""
    if isinstance(fuente, str):
        texto = " ".join(fuente.split())[:80]
        visible = " ".join(str(nombre_visible or "").split())[:80]
        return visible if visible and _FUENTE_TECNICA.match(texto) else texto
    if isinstance(fuente, dict):
        nombre = fuente.get("nombre") or _FUENTE_PLAZO.get(str(fuente.get("fuente") or ""))
        return " ".join(str(nombre or "").split())[:80]
    return ""


def plazo_de(fila) -> dict:
    """`{"vence", "vence_fuente", "plazo_confirmado"}` del aviso. Sin una fuente
    que lo diga, `vence` va `null` (regla del repo: no se inventan fechas)."""
    from lasecre import eventos

    ctx = _ctx(fila)
    candidatos = []
    if isinstance(ctx.get("plazo"), dict):
        plazo = ctx["plazo"]
        candidatos.append((plazo.get("vence"), plazo.get("fuente"), plazo.get("plazo_confirmado")))
    candidatos.append((ctx.get("vence"), ctx.get("vence_fuente") or ctx.get("plazo_fuente"),
                       ctx.get("plazo_confirmado")))
    for vence, fuente, confirmado in candidatos:
        fecha = eventos._fecha(vence)
        nombre = _fuente_legible(fuente, ctx.get("fuente_nombre"))
        if fecha is not None and nombre:
            return {"vence": fecha.replace(microsecond=0).isoformat(), "vence_fuente": nombre,
                    "plazo_confirmado": confirmado is True}
    # «Lo cierro solo en 7 días», de un seguimiento, no es un plazo tuyo.
    if fila.grupo in ("correo", "agenda") and fila.origen != ORIGEN_SEGUIMIENTO:
        try:
            from lasecre import productores

            ancla = {"fuente": "evento", "id": f"ev_{fila.short_id}", "ancla": "primera"}
            deducido = productores.plazo_de_texto(f"{fila.titulo} {fila.resumen}", fila.primera, ancla)
        except Exception:  # noqa: BLE001 — sin plazo legible, sin plazo
            deducido = None
        fecha = eventos._fecha((deducido or {}).get("vence"))
        if fecha is not None:
            return {"vence": fecha.replace(microsecond=0).isoformat(),
                    "vence_fuente": _fuente_legible(deducido.get("fuente")) or "el texto del aviso",
                    "plazo_confirmado": deducido.get("plazo_confirmado") is True}
    return {"vence": None, "vence_fuente": None, "plazo_confirmado": False}


def fecha_entera(momento: datetime, ahora: datetime) -> str:
    """«hoy», «mañana» o «el lunes 21 de diciembre» (fechas enteras, nunca «lun»)."""
    local, hoy = momento.astimezone(_ZONA).date(), ahora.astimezone(_ZONA).date()
    if local == hoy:
        return "hoy"
    if (local - hoy).days == 1:
        return "mañana"
    if (local - hoy).days == -1:
        return "ayer"
    # A más de medio año, sin el año un plazo lejano parece ya vencido.
    anio = f" de {local.year}" if local.year != hoy.year and abs((local - hoy).days) > 180 else ""
    return f"el {_DIAS[local.weekday()]} {local.day} de {_MESES[local.month - 1]}{anio}"


def _quien(fila, de: str, plazo: dict) -> str:
    ctx = _ctx(fila)
    nombre = de.split("<", 1)[0].strip().strip('"') if de else ""
    if not nombre and de:
        nombre = de.strip("<>")
    for valor in (nombre, ctx.get("fuente_nombre"), plazo.get("vence_fuente") if plazo["vence"] else ""):
        if isinstance(valor, str) and valor.strip():
            return " ".join(valor.split())[:60]
    return ""


# Lo que un seguimiento escribe delante del asunto. En la lista ya se ve que es un seguimiento.
_DELANTE = re.compile(r"^(?:¿Lo cerramos o insistimos\?|Una semana más sin movimiento:|Sin respuesta:|(?:re|rv|fwd?):)\s*", re.I)
_SIN_RESPUESTA_EN = re.compile(r"^Sin respuesta en «(.+)»$")
_FIRMA = re.compile(r"\s*\(aviso de (?:Naru|la secre)\)\.?$", re.I)


def asunto_de(fila) -> str:
    """De qué va, para la lista: sin lo que se repite en todos los de su clase. Vacío si el
    título ya vale tal cual."""
    from lasecre import pagina_aviso

    entero = pagina_aviso.titulo_entero(pagina_aviso.titulo_humano(fila.titulo)[0], fila.resumen or "")
    texto = _FIRMA.sub("", entero).strip()
    if fila.origen == ORIGEN_SEGUIMIENTO:
        while (corto := _DELANTE.sub("", texto)) != texto:
            texto = corto
        dentro = _SIN_RESPUESTA_EN.match(texto)
        while dentro and (corto := _DELANTE.sub("", dentro[1])) != dentro[1]:
            dentro = _SIN_RESPUESTA_EN.match(f"Sin respuesta en «{corto}»")
        texto = dentro[1] if dentro else texto
    if not texto or texto == entero:
        return ""
    return texto[:1].upper() + texto[1:]


def campos_v3(fila, *, resuelto: bool, acciones: list[str], de: str, leido_en: str | None,
              ahora: datetime, regla: str = "") -> dict:
    """`leido`, `pide_respuesta`, `vigilando`, `tema`, `importante`, `motivo`,
    `vence` (con `vence_fuente` y `plazo_confirmado`) y `origen` del aviso.

    Lo que decide la secre (`tema`, `importante`, `motivo` en el `contexto`,
    `eventos.CAMPOS_SECRE`) manda; después, una regla de avisos dicha hablando
    (`regla`: `subir` lo sube a «Para ti», `silenciar` y `bajar` lo sacan); si
    no hay nada de eso, la regla del contrato."""
    from lasecre import eventos

    ctx = _ctx(fila)
    leido_momento = eventos._fecha(leido_en) if leido_en else None
    leido = leido_momento is not None and leido_momento >= fila.ultima.replace(microsecond=0)
    pide_respuesta = _pide_respuesta(fila, acciones) and not resuelto
    vigilando = ctx.get("vigilando") is True and not resuelto
    plazo = plazo_de(fila)
    vence = eventos._fecha(plazo["vence"]) if plazo["vence"] else None
    importante = ctx.get("importante")
    if not isinstance(importante, bool) and regla:
        importante = regla == "subir"
    if not isinstance(importante, bool):
        importante = (fila.urgencia in ("alta", "critica") or pide_respuesta or vigilando
                      or bool(ctx.get("trigger"))) and not (vence is not None and vence < ahora)
    tema = ctx.get("tema") if isinstance(ctx.get("tema"), str) and ctx.get("tema").strip() else None
    motivo = ctx.get("motivo") if isinstance(ctx.get("motivo"), str) else ""
    if not motivo:
        primero = ""
        if vence is not None and not resuelto:
            dia = fecha_entera(vence, ahora)
            primero = (f"Venció {dia}" if vence < ahora else
                       f"Vence {dia}") + ("" if plazo["plazo_confirmado"] else " (sin confirmar)")
        elif pide_respuesta:
            primero = "Pide respuesta"
        elif vigilando:
            primero = "Vigilando"
        elif ctx.get("trigger"):
            primero = "Lo estaba vigilando"
        quien = _quien(fila, de, plazo)
        motivo = " · ".join(p for p in (primero, quien) if p)
    return {"asunto": asunto_de(fila), "leido": leido, "pide_respuesta": pide_respuesta, "vigilando": vigilando,
            "tema": tema, "importante": importante, "motivo": motivo, **plazo,
            "origen": origen_app(fila), "productor": fila.origen}


# --- el aviso de cambios: lo vigila el enlace y lo manda a la app ----------------------

FICHERO_CAMBIOS = "naru-cambios.json"


def avisar_cambio(raiz: Path, que: str) -> int:
    """Apunta que cambió `que` (`avisos`, `plazos` o `filtros`). Devuelve la versión."""
    ruta = Path(raiz) / FICHERO_CAMBIOS
    with _cerrojo(raiz, "naru-cambios.lock"):
        version = leer_cambio(raiz)["version"] + 1
        _escribir(ruta, {"version": version, "que": que,
                         "cuando": datetime.now(timezone.utc).replace(microsecond=0).isoformat()})
    return version


def leer_cambio(raiz: Path) -> dict:
    try:
        datos = json.loads((Path(raiz) / FICHERO_CAMBIOS).read_text(encoding="utf-8"))
        return {"version": int(datos.get("version") or 0), "que": str(datos.get("que") or "")}
    except (OSError, ValueError, AttributeError, TypeError):
        return {"version": 0, "que": ""}


# --- actuar sobre un aviso ---------------------------------------------------------------

class AccionNoPermitida(ValueError):
    """La acción no cabe en ese aviso; el texto se le puede decir a la persona."""


def regla_silenciar(fila):
    """La regla de `avisos_regla` que calla los avisos como este: su grupo, su
    origen y el título (y el repo, si lo hay). `None` si no casaría con él."""
    from lasecre import eventos, reglas_avisos, similitud

    titulo = similitud.normalizar(fila.titulo) or similitud.normalizar(fila.clave)
    if not titulo:
        return None
    repo = str((fila.contexto or {}).get("repo") or "").strip()
    regla = reglas_avisos.Regla(
        accion="silenciar", grupo=fila.grupo, origen=fila.origen, repo=repo,
        palabras=(titulo,), nota=" ".join(f"Silenciado desde la app: {fila.titulo}".split())[:200])
    return regla if regla.casa(eventos.como_evento(fila), datetime.now(timezone.utc)) else None


def _quitar_regla(regla) -> bool:
    """Quita la regla tal como la escribió `reglas_avisos.anadir`; nada más del fichero."""
    from lasecre import reglas_avisos
    from lasecre.util.fs import escribir_atomico

    ruta = reglas_avisos.ruta_reglas()
    try:
        texto = ruta.read_text(encoding="utf-8")
    except OSError:
        return False
    bloque = regla.como_toml()
    if bloque not in texto:
        return False
    escribir_atomico(ruta, texto.replace(bloque, "", 1))
    return True


def resolver(libro, fila):
    """Pasa el aviso a `resuelto` en `eventos.sqlite3` (ni Gmail ni canales). Apunta de cuándo
    era: cerrarlo le pone la fecha de ahora, y al deshacer tiene que volver a su día."""
    from lasecre import eventos

    if fila.estado == "resuelto":
        return fila
    evento = eventos.como_evento(fila, estado="resuelto")
    evento = replace(evento, contexto={**(evento.contexto or {}), "ultima_abierto": fila.ultima.isoformat()})
    resuelta, _ = libro.registrar(evento, datetime.now(timezone.utc))
    return resuelta or fila


def actuar(raiz: Path, short_id: str, accion: str, *, origen: str = "app",
           uid: str | None = None) -> tuple[dict, object | None]:
    """Hace `accion` (`hecho`, `archivar`, `silenciar`, `leido` o `deshacer`) sobre el aviso.
    Devuelve `(respuesta, fila resuelta o None)`: con la fila, el que llama la
    quita de la app. `KeyError` si no existe; `AccionNoPermitida` si
    no cabe. Idempotente por `uid`."""
    from lasecre import eventos, pagina_aviso, reglas_avisos

    libro = eventos.Libro(raiz)
    fila = libro.buscar(short_id)
    if fila is None:
        raise KeyError(short_id)
    uid = uid or f"{origen}-{secrets.token_hex(8)}"
    if accion == "leido":
        # Contrato de la app §1.2: cabe en cualquier aviso, no se deshace, no
        # cambia el estado y no avisa a la app (es ella la que lo ha abierto).
        _, repetida = libro.responder(fila.short_id, uid=uid, accion="leido", origen=origen)
        return {"ok": True, "id": fila.short_id, "estado": "leido", "repetida": repetida}, None
    if libro.respuesta(uid) is not None:
        actual = libro.buscar(fila.short_id)
        return {"ok": True, "id": fila.short_id, "estado": actual.estado, "repetida": True}, None
    if accion == "deshacer":
        # `respuestas` va de la más vieja a la más nueva: se deshace la última
        previa = next((r for r in reversed(libro.respuestas(fila.short_id, limite=5))
                       if r.accion in ACCIONES_CAJA), None)
        libro.reabrir(fila.short_id)
        if previa is not None and previa.accion == "silenciar":
            regla = regla_silenciar(fila)
            if regla is not None:
                _quitar_regla(regla)
        libro.responder(fila.short_id, uid=uid, accion="reabrir", origen=origen)
        avisar_cambio(raiz, "avisos")
        return {"ok": True, "id": fila.short_id, "estado": "abierto", "repetida": False}, None
    resuelto = pagina_aviso._resuelto(fila)
    permitidas = acciones_de(fila, resuelto=resuelto, fuente=pagina_aviso.fuente_de(fila))
    if accion not in ACCIONES_CAJA or accion not in permitidas:
        caben = [a for a in permitidas if a in ACCIONES_CAJA] + ["deshacer"]
        raise AccionNoPermitida(f"«{accion}» no cabe en este aviso; caben: {', '.join(caben)}.")
    if accion == "silenciar":
        regla = regla_silenciar(fila)
        if regla is not None and regla not in reglas_avisos.leer():
            reglas_avisos.anadir(regla)
    resuelta = resolver(libro, fila)
    libro.responder(fila.short_id, uid=uid, accion="resuelto" if accion == "hecho" else accion,
                    origen=origen)
    avisar_cambio(raiz, "avisos")
    return ({"ok": True, "id": fila.short_id, "estado": "resuelto", "repetida": False,
             "deshacer": True}, resuelta)


# --- listar, para la secre ----------------------------------------------------------------

def _plano(texto: str) -> str:
    sin = unicodedata.normalize("NFKD", texto or "")
    return " ".join("".join(c for c in sin if not unicodedata.combining(c)).casefold().split())


def casa_filtro(filtro: dict, aviso: dict) -> bool:
    """¿El aviso (como en `GET /api/avisos`) entra en el filtro personalizado?
    Todas las condiciones que tenga; `palabras`, con que salga una."""
    conds = 0
    if filtro.get("remitente"):
        conds += 1
        if _plano(filtro["remitente"]) not in _plano(aviso.get("de") or ""):
            return False
    if filtro.get("categoria"):
        conds += 1
        if filtro["categoria"] != aviso.get("categoria"):
            return False
    if filtro.get("fuente"):
        conds += 1
        fuente = aviso.get("fuente") if isinstance(aviso.get("fuente"), dict) else {}
        donde = _plano(f"{aviso.get('origen') or ''} {aviso.get('productor') or ''} "
                       f"{fuente.get('nombre') or ''}")
        if _plano(filtro["fuente"]) not in donde:
            return False
    if filtro.get("palabras"):
        conds += 1
        texto = _plano(" ".join(str(aviso.get(k) or "") for k in
                                ("titulo_completo", "titulo", "resumen", "detalle", "de")))
        if not any(_plano(p) in texto for p in filtro["palabras"] if _plano(p)):
            return False
    return conds > 0


def listar(raiz: Path, *, categoria: str = "", estado: str = "abiertos", texto: str = "",
           filtro: str = "", limite: int = 20) -> dict:
    """Los avisos para la secre, cortos: id, título entero, resumen, categoría,
    urgencia, estado, cuándo y las acciones que caben."""
    from lasecre import eventos, pagina_aviso

    if estado not in pagina_aviso.ESTADOS:
        raise ValueError("estado es abiertos, resueltos o todos")
    if categoria and categoria not in CATEGORIAS:
        raise ValueError(f"categoria es {', '.join(CATEGORIAS)}")
    personal = None
    if filtro:
        personal = next((f for f in leer_filtros(raiz)["personalizados"] if f["id"] == filtro), None)
        if personal is None:
            raise ValueError("ese filtro no existe")
    libro = eventos.Libro(raiz)
    datos = pagina_aviso.api(libro.recientes(limite=pagina_aviso.LIMITE_MAX, activos=False),
                             bot="", estado=estado)
    buscado = _plano(texto)
    fuera = []
    for a in datos["avisos"]:
        if categoria and a["categoria"] != categoria:
            continue
        if personal is not None and not casa_filtro(personal, a):
            continue
        if buscado and buscado not in _plano(f"{a['titulo_completo']} {a['resumen']} {a.get('de', '')}"):
            continue
        fuera.append({"id": f"ev_{a['id']}", "titulo": a["titulo_completo"], "resumen": a["resumen"],
                      "categoria": a["categoria"], "urgencia": a["urgencia"],
                      "estado": "resuelto" if a["resuelto"] else "abierto", "cuando": a["ultima"],
                      "veces": a["veces"],
                      "acciones": [x for x in a["acciones"] if x in ACCIONES_CAJA]})
    return {"total": len(fuera), "avisos": fuera[:max(1, min(50, limite))]}


# --- filtros de la Bandeja ------------------------------------------------------------------

FICHERO_FILTROS = "bandeja-filtros.json"
FILTROS_BASE = ("para_ti", "urgente", "sistema", "correo", "agenda", "cuentas", "proyectos", "otros")
FILTROS_POR_DEFECTO = {"orden": list(FILTROS_BASE), "ocultos": ["urgente"], "personalizados": []}
_ID_FILTRO = re.compile(r"\Af_[0-9a-f]{6}\Z")
MAX_PERSONALIZADOS = 20


class FiltroInvalido(ValueError):
    """Un filtro que no se puede guardar; el texto se le puede decir a la persona."""


def _personalizado(crudo, id_: str | None = None) -> dict:
    if not isinstance(crudo, dict):
        raise FiltroInvalido("Cada filtro es un objeto.")
    nombre = " ".join(str(crudo.get("nombre") or "").split())
    if not 1 <= len(nombre) <= 30:
        raise FiltroInvalido("El nombre del filtro va de 1 a 30 caracteres.")
    palabras = crudo.get("palabras") or []
    if isinstance(palabras, str):
        palabras = [p for p in re.split(r"[,\n]", palabras)]
    if not isinstance(palabras, list):
        raise FiltroInvalido("«palabras» es una lista.")
    palabras = [" ".join(str(p).split())[:60] for p in palabras if str(p).strip()][:10]
    categoria = str(crudo.get("categoria") or "")
    if categoria and categoria not in CATEGORIAS:
        raise FiltroInvalido(f"La categoría es {', '.join(CATEGORIAS)}.")
    filtro = {"id": id_ or str(crudo.get("id") or "") or f"f_{secrets.token_hex(3)}",
              "nombre": nombre, "remitente": " ".join(str(crudo.get("remitente") or "").split())[:80],
              "palabras": palabras, "categoria": categoria,
              "fuente": " ".join(str(crudo.get("fuente") or "").split())[:40]}
    if not _ID_FILTRO.match(filtro["id"]):
        raise FiltroInvalido("El id de un filtro es f_ y seis cifras hexadecimales.")
    if not (filtro["remitente"] or filtro["palabras"] or filtro["categoria"] or filtro["fuente"]):
        raise FiltroInvalido("Un filtro necesita remitente, palabras, categoría o fuente.")
    return filtro


def normalizar_filtros(datos) -> dict:
    """La configuración válida: sin repetidos ni claves desconocidas; las que
    faltan, al final del orden. `FiltroInvalido` si un personalizado no vale."""
    if not isinstance(datos, dict):
        raise FiltroInvalido("Los filtros son un objeto.")
    crudos = datos.get("personalizados") or []
    if not isinstance(crudos, list) or len(crudos) > MAX_PERSONALIZADOS:
        raise FiltroInvalido(f"Como mucho {MAX_PERSONALIZADOS} filtros personalizados.")
    personalizados, vistos = [], set()
    for crudo in crudos:
        filtro = _personalizado(crudo)
        if filtro["id"] not in vistos:
            vistos.add(filtro["id"])
            personalizados.append(filtro)
    validas = set(FILTROS_BASE) | vistos
    orden = list(dict.fromkeys(k for k in (datos.get("orden") or []) if k in validas))
    orden += [k for k in [*FILTROS_BASE, *(f["id"] for f in personalizados)] if k not in orden]
    ocultos = datos.get("ocultos")
    ocultos = FILTROS_POR_DEFECTO["ocultos"] if ocultos is None else ocultos
    ocultos = list(dict.fromkeys(k for k in ocultos if k in validas)) if isinstance(ocultos, list) else []
    return {"orden": orden, "ocultos": ocultos, "personalizados": personalizados}


def leer_filtros(raiz: Path) -> dict:
    """La configuración guardada y `guardado`: False si aún no hay nada en la caja
    (la app sube entonces lo que tenía en el teléfono)."""
    try:
        datos = json.loads((Path(raiz) / FICHERO_FILTROS).read_text(encoding="utf-8"))
        return {**normalizar_filtros(datos), "guardado": True}
    except (OSError, ValueError):
        return {**normalizar_filtros(FILTROS_POR_DEFECTO), "guardado": False}


def guardar_filtros(raiz: Path, datos) -> dict:
    limpio = normalizar_filtros(datos)
    with _cerrojo(raiz, "bandeja-filtros.lock"):
        _escribir(Path(raiz) / FICHERO_FILTROS, limpio)
    avisar_cambio(raiz, "filtros")
    return {**limpio, "guardado": True}


def editar_filtros(raiz: Path, accion: str, *, id: str = "", orden: list | None = None,
                   **campos) -> dict:
    """`listar`, `crear`, `editar`, `borrar`, `ordenar`, `mostrar` u `ocultar`.
    Lee y escribe dentro del cerrojo: dos cambios a la vez no se pisan."""
    if accion == "listar":
        return {**leer_filtros(raiz), "guardado": True}
    with _cerrojo(raiz, "bandeja-filtros.lock"):
        limpio = normalizar_filtros(_editar(leer_filtros(raiz), accion, id, orden, campos))
        _escribir(Path(raiz) / FICHERO_FILTROS, limpio)
    avisar_cambio(raiz, "filtros")
    return {**limpio, "guardado": True}


def _editar(actual: dict, accion: str, id: str, orden: list | None, campos: dict) -> dict:
    actual = {k: v for k, v in actual.items() if k != "guardado"}
    if accion == "crear":
        nuevo = _personalizado(campos)
        actual["personalizados"].append(nuevo)
        actual["orden"].append(nuevo["id"])
    elif accion == "ordenar":
        if not isinstance(orden, list) or not orden:
            raise FiltroInvalido("«orden» es la lista de ids en el orden nuevo.")
        actual["orden"] = [*orden, *(k for k in actual["orden"] if k not in orden)]
    else:
        conocidos = {*FILTROS_BASE, *(f["id"] for f in actual["personalizados"])}
        if id not in conocidos:
            raise FiltroInvalido("Ese filtro no existe.")
        if accion in ("mostrar", "ocultar"):
            actual["ocultos"] = [k for k in actual["ocultos"] if k != id] + ([id] if accion == "ocultar" else [])
        elif id in FILTROS_BASE:
            raise FiltroInvalido("Los filtros de siempre no se editan ni se borran; se ocultan.")
        elif accion == "editar":
            actual["personalizados"] = [
                _personalizado({**f, **{k: v for k, v in campos.items() if v is not None}}, id)
                if f["id"] == id else f for f in actual["personalizados"]]
        elif accion == "borrar":
            actual["personalizados"] = [f for f in actual["personalizados"] if f["id"] != id]
        else:
            raise FiltroInvalido("accion es listar, crear, editar, borrar, ordenar, mostrar u ocultar.")
    return actual


# --- utilidades -------------------------------------------------------------------------------

@contextlib.contextmanager
def _cerrojo(raiz: Path, nombre: str):
    Path(raiz).mkdir(parents=True, exist_ok=True)
    with open(Path(raiz) / nombre, "a+") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


def _escribir(ruta: Path, datos: dict) -> None:
    from lasecre.util.fs import escribir_atomico

    escribir_atomico(ruta, json.dumps(datos, ensure_ascii=False, indent=1))


__all__ = ["ACCIONES", "ACCIONES_CAJA", "AccionNoPermitida", "CATEGORIAS", "CIERRES",
           "campos_v3", "fecha_entera", "origen_app", "plazo_de",
           "FiltroInvalido", "acciones_de", "actuar", "avisar_cambio", "casa_filtro",
           "categoria_de", "cierre_de", "editar_filtros", "guardar_filtros", "leer_cambio",
           "leer_filtros", "listar", "normalizar_filtros", "regla_silenciar", "resolver"]
