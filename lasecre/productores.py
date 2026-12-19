"""De lo que dicen los productores a eventos (plan-secre-bark, punto 8).

Los productores siguen hablando como antes (una línea marcada del cron del
correo, un `secre-aviso <tema>` de otro agente, un correo de GitHub
Actions, un plazo del buenos días); aquí se traduce cada cosa a un
`eventos.Evento`. Ninguno elige canal ni nivel: solo grupo, clave y
urgencia, y lo demás lo decide `avisos.Repartidor`.

Correo (`config/cron/correo-importante.md`):

| Marca | Grupo | Urgencia |
|---|---|---|
| `YA:` personal | `correo` | `alta` si habla de hoy, mañana, una hora o un plazo de ≤ 48 h; `normal` si no |
| `YA TÉCNICO:` | `ci` | `normal` (`correo` si habla de dinero, créditos, cuotas o suscripciones) |
| `YA CUENTA:` | `cuentas` | `normal` (un login, un permiso, un cambio de contraseña) |
| `YA CUENTA ALERTA:` | `cuentas` | `alta` (un login o un cambio que no parece de la persona) |
| `PLAZO:` | `agenda` | `alta` (es de hoy o mañana) |
| `RESUMEN:`, `TÉCNICO:` | como su marca | `baja` (no enciende la pantalla) |
| `FALLO:` | `ci` (el cron del correo) | `normal` |

Un correo de GitHub Actions («[org/repo] Run failed: CI - main (abc1234)»)
no pasa por el modelo: es un evento `ci` con su repo, rama y workflow en el
contexto, para que el sondeo de `gh run list` lo borre al volver a verde
(punto 11).

Cada evento de un correo guarda en `contexto` los ids con los que se puede
actuar (plan-avisos-app, fase 0): `gmail_hilo` siempre que haya hilo, y
`gmail_mensaje`, `de` y `asunto` si el vigía del correo los dejó en su
índice (`correo-hilos.json`, `leer_hilos`). Nunca el cuerpo del correo.
Con el índice llegan también `cuenta` (un alias de `lasecre.cuentas`: el de composio
donde vive el hilo), `cuenta_email` (la dirección de esa cuenta, si el vigía
la sabe) y `rfc822_message_id` (el `Message-ID` del último mensaje, sin `<>`,
solo si vino en sus cabeceras). Lo que no está no se inventa.

Plazos (`frentes.extraer_plazo`): un «tienes 24 h para confirmar», un «te
quedan 48 horas» o un «antes del 6 de diciembre» se ancla a la fecha real del
correo (`fecha` del índice del vigía) o, si el índice no la tiene, a la hora
de la pasada del cron (`ancla: pasada`). El plazo calculado va al `contexto`
(`plazo`: texto, vence, `plazo_confirmado` y `fuente`) y, si vence en 48 h o
menos, sube la urgencia a `alta`. Sin ancla en el texto («pronto», «en
breve») no hay plazo: nunca se inventa una fecha.

Dinero, créditos, facturas, cuotas, suscripciones o caducidades personales no
son de CI aunque el modelo los marque `YA TÉCNICO:`: van a `correo`.

`motivos_repaso` / `requiere_repaso_inmediato` dicen si un evento recién
clasificado merece el `repaso` cruzado en el acto (`lasecre/repaso.py`):
un plazo real de ≤ 48 h, una fecha que puede chocar (hackathon, viaje,
examen, evento) o dinero o una plaza personal en juego.

Sin red ni dependencias.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

from lasecre import cuentas
from lasecre import avisos, frentes, similitud
from lasecre.avisos import Linea, Tema
from lasecre.eventos import Evento

_PRONTO = re.compile(r"\b(hoy|mañana|manana|esta tarde|esta noche|ahora)\b|\b\d{1,2}:\d{2}\b", re.I)
# Lo que `frentes.extraer_plazo` no cubre: «te quedan 48 horas», «dispones de
# 36 h», «últimas 24 h», «24 h para confirmar». Siempre una cantidad y una
# unidad; sin ellas no hay plazo.
_RELATIVO_EXTRA = re.compile(
    r"\b(?:quedan?|te\s+quedan|os\s+quedan|dispones\s+de|disponeis\s+de|disposa\s+de|"
    r"ultimas|teneis\s+hasta|tens)\s+(?P<n>\d{1,3})\s*(?P<u>h\b|horas?|hores|dias?)"
    r"|\b(?P<n2>\d{1,3})\s*(?P<u2>h\b|horas?|hores)\s+(?:para|per)\b")
PLAZO_INMEDIATO = timedelta(hours=48)
# Dinero o algo de pago personal: nunca es de CI. «Caduca» solo no basta (un
# token de GitHub que caduca es de CI); los créditos que caducan ya llevan cifra.
_DINERO = re.compile(
    r"\d[\d.,]*\s*(?:€|\$|eur\b|euros?\b|usd\b|dolares\b)|[€$]\s*\d|"
    r"\b(?:factura|facturas|cargo|cobro|cobrado|pago|pagar|reembolso|devolucion|recibo|"
    r"creditos?|saldo|suscripcion|suscripciones|cuota|renovacion|se\s+renueva|"
    r"precio|tarifa|matricula|beca)\b")
# Una plaza o una participación personal que se pierde si no se actúa.
_PLAZA = re.compile(
    r"\b(?:plaza|participacion|participacio|inscripcion|inscripcio|admitid[oa]|"
    r"seleccionad[oa]|aceptad[oa]|confirma(?:r|cion)?\s+(?:tu\s+|la\s+)?(?:asistencia|plaza|"
    r"participacion))\b")
# Algo con fecha que puede chocar con otra cosa: hackathons, viajes, exámenes, eventos.
_CONFLICTO = re.compile(
    r"\b(?:hack\w*|hackathon|marato|viaje|vuelo|tren|billete|examen|examenes|parcial|"
    r"entrevista|congreso|conferencia|jornadas?|career\s+day|evento|torneo|competicion)\b")
_FECHA_EN_TEXTO = re.compile(
    r"\b\d{1,2}(?:\s*[-–y]\s*\d{1,2})?\s+(?:de\s+)?(?:ene|feb|mar|abr|may|jun|jul|ago|sep|oct|"
    r"nov|dic)\w*|\b\d{1,2}/\d{1,2}\b|\b(?:lunes|martes|miercoles|jueves|viernes|sabado|domingo|"
    r"manana|hoy)\b")
_URL = re.compile(r"https?://[^\s<>()\[\]]+")


def _titulo(texto: str, limite: int = 120) -> str:
    texto = " ".join((texto or "").split())
    return texto if len(texto) <= limite else texto[:limite - 1].rstrip() + "…"


_FIN_FRASE = re.compile(r"[.!?](?=\s)")


def _titulo_y_resumen(texto: str, limite: int = 120) -> tuple[str, str]:
    """El título (la primera frase si cabe) y el resto como resumen, sin
    repetir el título. Si ninguna frase cabe, el título se corta por palabra
    con «…» y el texto entero va al resumen: el final nunca se pierde."""
    texto = " ".join((texto or "").split())
    if len(texto) <= limite:
        return texto, ""
    cortes = [m.end() for m in _FIN_FRASE.finditer(texto) if 30 <= m.end() <= limite]
    if cortes:
        return texto[:cortes[-1]], texto[cortes[-1]:].strip()[:600]
    corte = texto[:limite - 1].rsplit(" ", 1)[0].rstrip(" ,.;:")
    return corte + "…", texto[:600]


def _clave_de_texto(prefijo: str, texto: str) -> str:
    normal = similitud.normalizar(texto)[:120] or "aviso"
    return f"{prefijo}:{normal.replace(' ', '-')}"


# --- enlaces de correo: un solo sitio los construye ---------------------------------
# `url_correo` y `gmail_borrador` son el punto único para código nuevo. `gmail`
# sigue con `#inbox/` (lo fijan los avisos ya emitidos y sus tests) hasta probar
# `#all/` en el iPhone de la persona; entonces puede pasar a llamar a `url_correo`.
# El `display_url` que devuelve Composio al crear un borrador
# (`/u/0/#drafts/r-…`) no abre nada: el id `r-…` es del borrador, no del
# mensaje, y `/u/0/` puede ser otra cuenta. Nunca se reenvía tal cual.

GMAIL_WEB = "https://mail.google.com/mail/u"
CLIENTES_CORREO = ("gmail", "apple_mail")


def _usuario_gmail(cuenta_email: str) -> str:
    """`/u/<dirección>/` si hay una dirección; si no, la primera sesión (`0`)."""
    return quote(cuenta_email, safe="@") if "@" in (cuenta_email or "") else "0"


def gmail(hilo: str, cuenta_email: str = "") -> str:
    """El hilo en Gmail web. Con la dirección de la cuenta, en esa cuenta
    (`/u/<dirección>/`); sin ella, la primera sesión (`/u/0/`)."""
    return f"{GMAIL_WEB}/{_usuario_gmail(cuenta_email)}/#inbox/{quote(hilo, safe='')}"


def url_correo(hilo: str, *, cuenta_email: str = "", cliente: str = "gmail",
               rfc822_message_id: str = "") -> str:
    """El enlace a un correo. `gmail`: el hilo en Gmail web, en su cuenta y en
    `#all/` (abre también un hilo archivado). `apple_mail`: `message://<id>`
    con el `Message-ID` RFC 822 del correo; sin él, el de Gmail."""
    if cliente not in CLIENTES_CORREO:
        raise ValueError(f"cliente «{cliente}» desconocido (hay: {', '.join(CLIENTES_CORREO)})")
    rfc822 = (rfc822_message_id or "").strip().strip("<>")
    if cliente == "apple_mail" and rfc822:
        return f"message://{quote('<' + rfc822 + '>', safe='')}"
    return f"{GMAIL_WEB}/{_usuario_gmail(cuenta_email)}/#all/{quote(hilo, safe='')}"


def gmail_borrador(message_id: str = "", thread_id: str = "", cuenta_email: str = "",
                   draft_id: str = "") -> str:
    """El borrador en Gmail web: abierto para editar por el id de su mensaje
    (`#drafts?compose=<message_id>`); sin él, su hilo; sin nada, la carpeta de
    borradores. `draft_id` (`r-…`) no sirve para abrirlo y no se usa."""
    del draft_id  # se acepta para que quien lo tenga a mano no lo meta en la URL
    usuario = _usuario_gmail(cuenta_email)
    if message_id:
        return f"{GMAIL_WEB}/{usuario}/#drafts?compose={quote(message_id, safe='')}"
    if thread_id:
        return url_correo(thread_id, cuenta_email=cuenta_email)
    return f"{GMAIL_WEB}/{usuario}/#drafts"


# El índice hilo → metadatos que deja `scripts/secre-correo-nuevo.py`.
FICHERO_HILOS = "correo-hilos.json"


def leer_hilos(raiz: Path | str) -> dict:
    """El índice de hilos del vigía del correo (`{hilo: {de, asunto, mensaje,
    fecha}}`). Vacío si no hay o está roto."""
    try:
        datos = json.loads((Path(raiz) / FICHERO_HILOS).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    hilos = datos.get("hilos") if isinstance(datos, dict) else None
    return hilos if isinstance(hilos, dict) else {}


def contexto_de_hilo(hilo: str, hilos: dict | None = None) -> dict:
    """Los ids de un hilo de Gmail para el `contexto`: el hilo y, si el índice
    lo tiene, el último mensaje, el remitente y el asunto."""
    if not hilo:
        return {}
    contexto = {"gmail_hilo": hilo}
    datos = (hilos or {}).get(hilo)
    if isinstance(datos, dict):
        for nombre, campo in (("gmail_mensaje", "mensaje"), ("de", "de"), ("asunto", "asunto"),
                              ("cuenta", "cuenta"), ("cuenta_email", "cuenta_email"),
                              ("rfc822_message_id", "rfc822_message_id")):
            valor = datos.get(campo)
            if isinstance(valor, str) and valor:
                contexto[nombre] = valor[:300]
        if contexto.get("cuenta") not in CUENTAS:
            contexto.pop("cuenta", None)
    return contexto


# Los alias de las cuentas de Gmail en composio.
CUENTAS = cuentas.alias()


def _ahora(ahora: datetime | None) -> datetime:
    momento = ahora or datetime.now(timezone.utc)
    return momento if momento.tzinfo else momento.replace(tzinfo=timezone.utc)


def _fecha_del_hilo(hilo: str, hilos: dict | None) -> datetime | None:
    datos = (hilos or {}).get(hilo) if hilo else None
    crudo = datos.get("fecha") if isinstance(datos, dict) else None
    if not isinstance(crudo, str) or not crudo:
        return None
    try:
        fecha = datetime.fromisoformat(crudo.replace("Z", "+00:00"))
    except ValueError:
        return None
    return fecha if fecha.tzinfo else None


def plazo_de_texto(texto: str, ancla: datetime, fuente: dict) -> dict | None:
    """El plazo confirmado y con fecha del texto, como dict para el `contexto`
    (`texto`, `vence`, `plazo_confirmado`, `fuente`). None si no hay ninguno:
    un plazo vago o sin ancla no se apunta."""
    plazo = frentes.extraer_plazo(texto, ancla, fuente)
    if plazo is not None and plazo.plazo_confirmado and plazo.vence is not None:
        return {"texto": plazo.texto, "vence": plazo.vence.astimezone(timezone.utc).isoformat(),
                "plazo_confirmado": True, "fuente": dict(fuente)}
    extra = _RELATIVO_EXTRA.search(frentes.plano(texto))
    if extra is None:
        return None
    n, u = (extra["n"], extra["u"]) if extra["n"] else (extra["n2"], extra["u2"])
    horas = int(n) * (24 if u.startswith("dia") else 1)
    if not horas:
        return None
    vence = ancla.astimezone(timezone.utc) + timedelta(hours=horas)
    return {"texto": " ".join(extra.group(0).split())[:80], "vence": vence.isoformat(),
            "plazo_confirmado": True, "fuente": dict(fuente)}


def _plazo_de_linea(texto: str, clave: str, hilos: dict | None, ahora: datetime) -> dict | None:
    hilo = clave.removeprefix("gmail:") if clave.startswith("gmail:") else ""
    fecha = _fecha_del_hilo(hilo, hilos)
    ancla = fecha or ahora
    fuente = {"fuente": "correo", "id": clave or "linea", "ancla": "correo" if fecha else "pasada",
              "fecha": ancla.astimezone(timezone.utc).isoformat()}
    return plazo_de_texto(texto, ancla, fuente)


def _vence(contexto: dict) -> datetime | None:
    plazo = (contexto or {}).get("plazo")
    if not isinstance(plazo, dict) or not plazo.get("plazo_confirmado"):
        return None
    try:
        vence = datetime.fromisoformat(str(plazo.get("vence") or ""))
    except ValueError:
        return None
    return vence if vence.tzinfo else None


def _inmediato(contexto: dict, ahora: datetime) -> bool:
    vence = _vence(contexto)
    return vence is not None and ahora <= vence <= ahora + PLAZO_INMEDIATO


def es_dinero(texto: str) -> bool:
    """Dinero, créditos, facturas, cuotas, suscripciones o caducidades."""
    return bool(_DINERO.search(frentes.plano(texto)))


def evento_de_linea(linea: Linea, origen: str = "correo", hilos: dict | None = None,
                    ahora: datetime | None = None) -> Evento | None:
    """El evento de una línea marcada del cron del correo (None si no hay texto).
    `hilos`: el índice del vigía (`leer_hilos`) para los ids del contexto.
    `ahora`: la hora de la pasada (ancla de los plazos si el índice no da la
    fecha del correo)."""
    texto = (linea.texto or "").strip()
    if not texto:
        return None
    ahora = _ahora(ahora)
    url, contexto = "", {}
    if linea.clave.startswith("gmail:"):
        contexto = contexto_de_hilo(linea.clave.removeprefix("gmail:"), hilos)
        url = gmail(linea.clave.removeprefix("gmail:"), contexto.get("cuenta_email", ""))
    if linea.tema is not None:
        plazo = _plazo_de_linea(texto, linea.clave, hilos, ahora)
        if plazo is not None:
            contexto = {**contexto, "plazo": plazo}
    if linea.tema is None:
        return Evento.desde_dict({"clave": f"cron:{origen}", "origen": "cron", "grupo": "ci",
                                  "titulo": f"Ha fallado el cron {origen}", "resumen": _titulo(texto, 300)})
    titulo, resumen = _titulo_y_resumen(texto)
    if linea.tipo == "plazo" or linea.tema is Tema.AGENDA:
        return Evento.desde_dict({"clave": linea.clave or _clave_de_texto("plazo", texto),
                                  "origen": origen, "grupo": "agenda", "urgencia": "alta",
                                  "titulo": titulo, "resumen": resumen,
                                  "url_externa": url, "contexto": contexto})
    if linea.tema is Tema.CUENTAS:
        return Evento.desde_dict({"clave": linea.clave or _clave_de_texto("cuentas", texto),
                                  "origen": origen, "grupo": "cuentas",
                                  "urgencia": "alta" if linea.tipo == "alerta" else "normal",
                                  "titulo": titulo, "resumen": resumen,
                                  "url_externa": url, "sensible": True, "contexto": contexto})
    if linea.tema is Tema.TECNICO and not es_dinero(texto):
        return Evento.desde_dict({"clave": linea.clave or _clave_de_texto("correo-tecnico", texto),
                                  "origen": origen, "grupo": "ci",
                                  "urgencia": "normal" if linea.urgente else "baja",
                                  "titulo": titulo, "resumen": resumen, "url_externa": url,
                                  "contexto": contexto})
    pronto = _PRONTO.search(texto) or _inmediato(contexto, ahora)
    urgencia = "baja" if not linea.urgente else ("alta" if pronto else "normal")
    return Evento.desde_dict({"clave": linea.clave or _clave_de_texto("correo", texto),
                              "origen": origen, "grupo": "correo", "urgencia": urgencia,
                              "titulo": titulo, "resumen": resumen,
                              "url_externa": url, "sensible": True, "contexto": contexto})


def eventos_de_respuesta(respuesta: str, origen: str = "correo",
                         hilos: dict | None = None, ahora: datetime | None = None) -> list[Evento]:
    """Todos los eventos de la respuesta del modelo del cron del correo."""
    hechos = []
    for linea in avisos.clasificar(respuesta):
        evento = evento_de_linea(linea, origen, hilos, ahora)
        if evento is not None:
            hechos.append(evento)
    return hechos


def evento_de_plazo(texto: str, origen: str = "buenos-dias") -> Evento:
    """Un «PLAZO: …» del buenos días: `agenda`, urgente (es de hoy o mañana)."""
    return evento_de_linea(Linea(Tema.AGENDA, True, texto, tipo="plazo"), origen)


# --- repaso cruzado en el acto ----------------------------------------------------------

GRUPOS_REPASO = ("correo", "agenda")


def motivos_repaso(evento: Evento, ahora: datetime | None = None) -> list[str]:
    """Por qué este evento merece el `repaso` cruzado ya, sin esperar a la
    corrida programada: `plazo_48h` (un plazo real que vence en 48 h o
    menos), `conflicto` (una fecha que puede chocar con otra cosa: hackathon,
    viaje, examen, evento), `dinero` o `plaza` (algo personal que se pierde o
    se cobra). Vacío si no hay motivo o el evento no es de `correo`/`agenda`."""
    if evento.grupo not in GRUPOS_REPASO or evento.estado == "resuelto" or evento.es_codigo:
        return []
    ahora = _ahora(ahora)
    texto = frentes.plano(f"{evento.titulo} {evento.resumen}")
    motivos = []
    if _inmediato(evento.contexto, ahora):
        motivos.append("plazo_48h")
    if _CONFLICTO.search(texto) and (_FECHA_EN_TEXTO.search(texto) or _vence(evento.contexto)):
        motivos.append("conflicto")
    if _DINERO.search(texto):
        motivos.append("dinero")
    if _PLAZA.search(texto):
        motivos.append("plaza")
    return motivos


def requiere_repaso_inmediato(evento: Evento, ahora: datetime | None = None) -> bool:
    """Si el flujo del correo tiene que lanzar el `repaso` en el acto."""
    return bool(motivos_repaso(evento, ahora))


# --- secre-aviso <tema> (el contrato de los otros agentes) --------------------------

CLASE_A_GRUPO = {"correo": "correo", "plazo": "agenda", "sistema": "ci", "agente": "equnovo",
                 "hilo": "t3", "necesito": "equnovo", "informe": "equnovo", "caso": "t3"}


def _sin_emoji(texto: str) -> str:
    from lasecre.render import _sin_emoji_inicial

    return _sin_emoji_inicial(texto)


def evento_de_aviso(tema: Tema, texto: str, *, tipo: str | None = None, bark: bool = False,
                    clave: str | None = None, origen: str | None = None,
                    grupo: str | None = None, urgencia: str | None = None,
                    url: str | None = None, suena: bool | None = None,
                    clase: str | None = None, botones=()) -> Evento:
    """El evento de un `secre-aviso <tema>`: la primera línea es el título; el
    resto, el detalle. `--bark` era «urgente»: `alta`. `--no-suena`: `baja`.
    El proyecto de un agente (`trabajo`, `informe`) va al grupo de proyectos ("equnovo")."""
    primera, _, resto = (texto or "").strip().partition("\n")
    grupo = grupo or (CLASE_A_GRUPO.get(clase or "") if clase else None) \
        or avisos.GRUPO_DE_TEMA[tema]
    if urgencia is None:
        urgencia = "alta" if bark else ("baja" if suena is False else "normal")
    enlace = url or next((b.url for b in botones or () if getattr(b, "url", "")), "") \
        or (_URL.search(texto).group(0).rstrip(".,;:!?»") if _URL.search(texto) else "")
    detalle = resto.strip()
    origen = origen or tipo or tema.value
    return Evento.desde_dict({
        "clave": clave or _clave_de_texto(f"aviso:{origen}", primera),
        "origen": origen[:80], "grupo": grupo, "urgencia": urgencia,
        "titulo": _titulo(_sin_emoji(primera), 200) or "Aviso", "resumen": _titulo(detalle.splitlines()[0], 300)
        if detalle else "", "detalle_md": detalle[:4000] if "\n" in detalle else "",
        "url_externa": enlace, "sensible": grupo in ("correo", "cuentas")})


# --- correos de GitHub Actions --------------------------------------------------------

_ACTIONS = re.compile(r"^\[(?P<repo>[\w.-]+/[\w.-]+)\]\s+Run (?P<que>failed|cancelled)"
                      r"(?: at startup)?:\s+(?P<workflow>.+?)\s+-\s+(?P<rama>\S+)"
                      r"(?:\s+\((?P<sha>[0-9a-f]{7,40})\))?\s*$", re.I)
_RUN_NUMERO = re.compile(r"workflow run #(\d{1,9})\b", re.I)
_RUN_URL = re.compile(r"https://github\.com/[\w.-]+/[\w.-]+/actions/runs/(\d{1,20})")


_FRASES_ACTIONS = {"all jobs have failed": "Han fallado todos los jobs.",
                   "all jobs were cancelled": "Se han cancelado todos los jobs.",
                   "all jobs were canceled": "Se han cancelado todos los jobs."}


def _vista_actions(vista: str) -> str:
    """La vista previa de GitHub sin «[repo] … workflow run …:» delante, y en
    castellano si es una de las frases de siempre."""
    cola = re.sub(r"^\[[^\]]+\]\s.*?workflow run\s.*?:\s*", "", vista, flags=re.I).strip()
    return _FRASES_ACTIONS.get(cola.rstrip(".").lower(), cola)


def evento_de_actions(asunto: str, remitente: str = "", vista: str = "",
                      enlace: str = "", hilo: str = "", mensaje: str = "",
                      correo: dict | None = None) -> Evento | None:
    """Un correo de fallo de GitHub Actions como evento `ci` (None si no lo es).

    La clave es `ci:<repo>:<rama>:<workflow>`: suena una vez por repo, rama y
    workflow, lo repetido edita, y el sondeo lo borra al volver a verde. Si la
    vista previa del correo los trae, el contexto lleva el número del run
    («View workflow run #4127») y su id y URL; con `hilo` y `mensaje`, los
    ids del correo en Gmail; con `correo`, su `cuenta`, `cuenta_email` y
    `rfc822_message_id` (los que haya).
    """
    if "github" not in (remitente or "").lower():
        return None
    encontrado = _ACTIONS.match(" ".join((asunto or "").split()))
    if not encontrado:
        return None
    repo, rama, workflow = encontrado["repo"], encontrado["rama"], encontrado["workflow"].strip()
    corto = repo.split("/", 1)[1]
    vista = " ".join((vista or "").split())
    numero, url_run = _RUN_NUMERO.search(vista), _RUN_URL.search(vista)
    if url_run and not url_run.group(0).startswith(f"https://github.com/{repo}/"):
        url_run = None  # el run de otro repo no es de este fallo
    vista = re.sub(r"\s*View workflow run.*$", "", vista, flags=re.I)
    return Evento.desde_dict({
        "clave": f"ci:{repo}:{rama}:{workflow}", "origen": "ci", "grupo": "ci", "urgencia": "alta",
        "titulo": f"{corto} en rojo: {workflow} ({rama})",
        "resumen": _titulo(_vista_actions(vista), 300) if vista else "",
        "url_externa": f"https://github.com/{repo}/actions", "contexto": {
            "repo": repo, "rama": rama, "workflow": workflow,
            **({"sha": encontrado["sha"]} if encontrado["sha"] else {}),
            **({"run_numero": int(numero.group(1))} if numero else {}),
            **({"run_id": url_run.group(1), "run_url": url_run.group(0)} if url_run else {}),
            **({"gmail": enlace} if enlace else {}),
            **({"gmail_hilo": hilo} if hilo else {}),
            **({"gmail_mensaje": mensaje} if mensaje else {}),
            **{k: v[:300] for k, v in (correo or {}).items()
               if k in ("cuenta", "cuenta_email", "rfc822_message_id")
               and isinstance(v, str) and v and (k != "cuenta" or v in CUENTAS)}}})


__all__ = ["CLASE_A_GRUPO", "CUENTAS", "FICHERO_HILOS", "GRUPOS_REPASO", "PLAZO_INMEDIATO",
           "contexto_de_hilo", "es_dinero", "evento_de_actions", "evento_de_aviso",
           "evento_de_linea", "evento_de_plazo", "eventos_de_respuesta", "gmail", "gmail_borrador",
           "leer_hilos", "motivos_repaso", "plazo_de_texto", "requiere_repaso_inmediato",
           "url_correo"]
