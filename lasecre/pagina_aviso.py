"""La página de un aviso: lo que abre tocar una notificación de Bark.

Bark no sabe abrir un aviso concreto (sin `url` va a su lista; lo dice su
`AppDelegate.handleNotification`), así que cada aviso tiene su página en
`secre-enlace-t3` (solo tailnet): `/a/<short_id>`. Se lee el aviso entero y
desde ahí se va a la fuente o a la secre. `/a/` lista los últimos, también
los viejos y los resueltos.

El `contexto` del evento no sale nunca aquí, igual que en Bark.

Gmail en el iPhone: `mail.google.com/...#inbox/<hilo>` abre la web móvil, que
no entiende el `#inbox/<hilo>` (la «URL rara»). Por eso la `fuente` de un
correo (`fuente_de`, contrato en `docs/plan-avisos-app/contrato-apns.md`) lleva
varias formas de abrirlo, en el orden en que las prueba la app: la app de
Gmail (`googlegmail:///cv=<hilo>`, sin `accountId`, que Google no documenta),
Apple Mail (`message://%3C<Message-ID>%3E`) y la web móvil
(`/mail/u/<email>/mu/mp/#cv/All%20Mail/<hilo>`). El hilo, el Message-ID y la
cuenta salen del `contexto` (`gmail_hilo`, `rfc822_message_id`,
`cuenta_email`); si no están, de `url_externa`. El `contexto` en sí no sale.

Sin red ni dependencias.
"""

from __future__ import annotations

import html
import re
from datetime import datetime, timezone
from urllib.parse import quote, urlsplit
from zoneinfo import ZoneInfo

from lasecre import pushes
from lasecre.instancia import zona_local

ZONA = zona_local()
_GMAIL_HILO = re.compile(r"#[a-z]+/([0-9a-f]{12,20})$", re.I)
_ENLACE_MD = re.compile(r"\[([^\]]+)\]\((https?://[^\s)]+)\)")


base = pushes.base_paginas
enlace = pushes.enlace_pagina


_HILO = re.compile(r"\A[0-9A-Za-z]{10,40}\Z")
_CUENTA_URL = re.compile(r"\A/mail/u/([^/]+)/")
_EMAIL = re.compile(r"\A[^@\s/]+@[^@\s/]+\Z")


def _hilo_gmail(url: str, contexto: dict | None = None) -> str:
    propio = str((contexto or {}).get("gmail_hilo") or "")
    if _HILO.match(propio):
        return propio
    if urlsplit(url or "").hostname != "mail.google.com":
        return ""
    hilo = _GMAIL_HILO.search(url or "")
    return hilo.group(1) if hilo else ""


def gmail_app(url: str, contexto: dict | None = None) -> str:
    """El hilo en la app de Gmail del iPhone; vacío si no hay un hilo de Gmail."""
    hilo = _hilo_gmail(url, contexto)
    return f"googlegmail:///cv={hilo}" if hilo else ""


def gmail_web_movil(url: str, contexto: dict | None = None) -> str:
    """El hilo en la web móvil de Gmail, en la cuenta que toca si se sabe."""
    hilo = _hilo_gmail(url, contexto)
    if not hilo:
        return ""
    email = str((contexto or {}).get("cuenta_email") or "").strip()
    cuenta = ""
    if _EMAIL.match(email):
        cuenta = quote(email, safe="@")
    else:
        de_url = _CUENTA_URL.match(urlsplit(url or "").path) if url else None
        if de_url and (de_url.group(1).isdigit() or _EMAIL.match(de_url.group(1))):
            cuenta = quote(de_url.group(1), safe="@")
    prefijo = f"/mail/u/{cuenta}" if cuenta else "/mail"
    return f"https://mail.google.com{prefijo}/mu/mp/#cv/All%20Mail/{hilo}"


def apple_mail(contexto: dict | None = None) -> str:
    """El mensaje en Apple Mail por su Message-ID (sin `<>`), si se sabe."""
    mensaje = str((contexto or {}).get("rfc822_message_id") or "").strip().strip("<>")
    if not mensaje or re.search(r"[\s<>]", mensaje) or len(mensaje) > 500:
        return ""
    return f"message://%3C{quote(mensaje, safe='@')}%3E"


_HILO_T3 = "https://app.t3.codes/threads/"


def t3_escritorio(url: str) -> str:
    """El hilo de T3 en la app del Mac. El iPhone abre `app.t3.codes/threads/…`
    en la app (universal link), pero el Mac lo abre en el navegador: allí solo
    `t3code://threads/<entorno>/<hilo>` (mismo tramo, ya codificado) abre
    T3 Code (Nightly 0.1.14, `promptLinkAppPath`). Vacío si no es un hilo."""
    if not (url or "").startswith(_HILO_T3) or "?" in url or "#" in url:
        return ""
    resto = url[len(_HILO_T3):]
    return f"t3code://threads/{resto}" if resto.count("/") == 1 else ""


def fuente_de(fila) -> dict | None:
    """La `fuente` de un aviso (`eventos.Fila`) para la app: nombre, URL y,
    en un correo, cómo abrirlo directamente. None sin `url_externa` ni hilo."""
    contexto = fila.contexto if isinstance(getattr(fila, "contexto", None), dict) else {}
    url = fila.url_externa or ""
    app = gmail_app(url, contexto)
    if not url and not app:
        return None
    fuente = {"nombre": pushes.fuente(url) if url else "Gmail", "url": url, "app": app}
    mail = apple_mail(contexto) if app or pushes.fuente(url) == "Gmail" else ""
    if mail:
        fuente["mail"] = mail
    web = gmail_web_movil(url, contexto)
    if web:
        fuente["web_movil"] = web
        fuente["url"] = url or web
    return fuente


def _en_linea(texto: str) -> str:
    """Escapa y aplica lo poco de Markdown que llevan los avisos."""
    trozos, ultimo = [], 0
    for m in _ENLACE_MD.finditer(texto):
        trozos.append(_marcas(html.escape(texto[ultimo:m.start()])))
        trozos.append(f'<a href="{html.escape(m.group(2))}">{_marcas(html.escape(m.group(1)))}</a>')
        ultimo = m.end()
    trozos.append(_marcas(html.escape(texto[ultimo:])))
    return "".join(trozos)


def _marcas(escapado: str) -> str:
    escapado = re.sub(r"`([^`]+)`", r"<code>\1</code>", escapado)
    escapado = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", escapado)
    return re.sub(r"\\([\\`*_\[\]#>~|])", r"\1", escapado)


def markdown(md: str) -> str:
    """Párrafos, listas con «- », citas con «> », negrita, código y enlaces."""
    salida, lista = [], False
    for linea in (md or "").strip().splitlines():
        linea = linea.rstrip()
        if linea.lstrip().startswith(("- ", "* ")):
            if not lista:
                salida.append("<ul>")
                lista = True
            salida.append(f"<li>{_en_linea(linea.lstrip()[2:])}</li>")
            continue
        if lista:
            salida.append("</ul>")
            lista = False
        if not linea:
            continue
        if linea.startswith(">"):
            salida.append(f"<blockquote>{_en_linea(linea.lstrip('> '))}</blockquote>")
        else:
            salida.append(f"<p>{_en_linea(linea)}</p>")
    if lista:
        salida.append("</ul>")
    return "\n".join(salida)


def hace(cuando: datetime, ahora: datetime) -> str:
    segundos = max(0, int((ahora - cuando).total_seconds()))
    if segundos < 90:
        return "ahora"
    if segundos < 3600:
        return f"hace {segundos // 60} min"
    local = cuando.astimezone(ZONA)
    if segundos < 20 * 3600:
        return f"hace {segundos // 3600} h · {local:%H:%M}"
    return f"{local:%d/%m %H:%M}"


_CSS = """
 :root { color-scheme: light dark; --fondo: #f4f4f5; --tarjeta: #fff; --texto: #18181b;
         --suave: #71717a; --borde: #e4e4e7; --boton: #18181b; --boton-texto: #fff; }
 @media (prefers-color-scheme: dark) {
   :root { --fondo: #0b0b0c; --tarjeta: #18181b; --texto: #f4f4f5; --suave: #a1a1aa;
           --borde: #27272a; --boton: #f4f4f5; --boton-texto: #18181b; } }
 body { font: 17px/1.45 -apple-system, system-ui, sans-serif; background: var(--fondo);
        color: var(--texto); margin: 0; padding: 20px 16px 40px; }
 main { max-width: 560px; margin: 0 auto; }
 .grupo { display: flex; align-items: center; gap: 8px; color: var(--suave); font-size: 14px; }
 .grupo img { width: 22px; height: 22px; border-radius: 6px; }
 h1 { font-size: 22px; line-height: 1.25; margin: 10px 0 4px; }
 .cuando { color: var(--suave); font-size: 14px; margin: 0 0 16px; }
 .cuerpo { background: var(--tarjeta); border: 1px solid var(--borde); border-radius: 14px;
           padding: 4px 16px; margin: 0 0 18px; overflow-wrap: anywhere; }
 .cuerpo a { color: inherit; }
 code { font: 14px ui-monospace, monospace; background: var(--borde); padding: 1px 5px;
        border-radius: 5px; }
 blockquote { margin: 8px 0; padding-left: 12px; border-left: 3px solid var(--borde);
              color: var(--suave); }
 a.b { display: block; text-align: center; padding: 14px; border-radius: 12px;
       text-decoration: none; margin: 0 0 10px; font-weight: 600; }
 .principal { background: var(--boton); color: var(--boton-texto); }
 .otro { border: 1px solid var(--borde); color: var(--texto); background: var(--tarjeta); }
 .pie { text-align: center; margin-top: 18px; font-size: 15px; }
 .pie a { color: var(--suave); }
 ul.avisos { list-style: none; padding: 0; margin: 0; }
 ul.avisos li { border-bottom: 1px solid var(--borde); }
 ul.avisos a { display: flex; gap: 10px; padding: 12px 0; color: inherit; text-decoration: none; }
 ul.avisos img { width: 28px; height: 28px; border-radius: 7px; flex: none; }
 .t { font-weight: 600; } .s { color: var(--suave); font-size: 14px; }
 .resuelto { opacity: .55; }
"""


def _documento(titulo: str, cuerpo: str) -> str:
    return (f'<!doctype html>\n<html lang="es"><head><meta charset="utf-8">\n'
            f'<meta name="viewport" content="width=device-width, initial-scale=1">\n'
            f"<title>{html.escape(titulo)}</title>\n<style>{_CSS}</style></head>\n"
            f"<body><main>\n{cuerpo}\n</main></body></html>")


def pagina(fila, *, bot: str, ahora: datetime) -> str:
    """La página de un aviso (`eventos.Fila`)."""
    e = html.escape
    veces = f" · ×{fila.veces}" if fila.veces > 1 else ""
    estado = " · resuelto" if fila.estado == "resuelto" else ""
    partes = []
    if fila.resumen:
        partes.append(f"<p>{e(fila.resumen)}</p>")
    if fila.detalle_md:
        partes.append(markdown(fila.detalle_md))
    cuerpo = f'<div class="cuerpo">{"".join(partes)}</div>' if partes else ""
    botones = []
    secre = pushes.enlace_secre(bot, fila.short_id)
    if secre:
        botones.append(f'<a class="b principal" href="{e(secre)}">Hablar con la secre</a>')
    origen = fuente_de(fila)
    if origen and origen.get("app"):
        botones.append(f'<a class="b otro" href="{e(origen["app"])}">Abrir en la app de Gmail</a>')
        if origen.get("mail"):
            botones.append(f'<a class="b otro" href="{e(origen["mail"])}">Abrir en Mail</a>')
        web = origen.get("web_movil") or origen["url"]
        botones.append(f'<a class="b otro" href="{e(web)}">Abrir en Gmail web</a>')
    elif origen:
        botones.append(f'<a class="b otro" href="{e(origen["url"])}">'
                       f"Abrir en {e(origen['nombre'])}</a>")
        if mac := t3_escritorio(origen["url"]):
            botones.append(f'<a class="b otro" href="{e(mac)}">Abrir en la app del Mac</a>')
    return _documento(fila.titulo, f"""
<div class="grupo"><img src="{e(pushes.icono(fila.grupo))}" alt="">
{e(pushes.SUBTITULOS.get(fila.grupo, fila.grupo))}</div>
<h1>{e(fila.titulo)}</h1>
<p class="cuando">{e(hace(fila.ultima, ahora))}{veces}{estado}</p>
{cuerpo}
{"".join(botones)}
<p class="pie"><a href="{e(base())}/a/">Todos los avisos</a></p>""")


def lista(filas, *, ahora: datetime) -> str:
    """Los últimos avisos, los más recientes arriba."""
    e = html.escape
    if not filas:
        return _documento("Avisos", "<h1>Avisos</h1><p>No hay avisos apuntados.</p>")
    items = []
    for fila in filas:
        clase = ' class="resuelto"' if fila.estado == "resuelto" else ""
        veces = f" · ×{fila.veces}" if fila.veces > 1 else ""
        items.append(
            f'<li{clase}><a href="{e(base())}/a/{quote(fila.short_id)}">'
            f'<img src="{e(pushes.icono(fila.grupo))}" alt=""><span>'
            f'<span class="t">{e(fila.titulo)}</span><br>'
            f'<span class="s">{e(pushes.SUBTITULOS.get(fila.grupo, fila.grupo))} · '
            f"{e(hace(fila.ultima, ahora))}{veces}</span></span></a></li>")
    return _documento("Avisos", f'<h1>Avisos</h1>\n<ul class="avisos">{"".join(items)}</ul>')


# Lo que en un título es un comando para la terminal: va al detalle, no al título.
_COMANDO = re.compile(r"`((?:sudo |systemctl|journalctl|docker|curl|ssh|bash|uv |pnpm|npm|git |~/|\./)[^`]*)`")
_ENLACE_PLANO = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_MARCAS_MD = re.compile(r"(\*\*|__|`|^#+\s*|^[-*>]\s+)", re.M)
ESTADOS = ("todos", "abiertos", "resueltos")
LIMITE_MAX = 200


def plano(texto: str) -> str:
    """Una línea sin Markdown: sin `**`, almohadillas, viñetas ni enlaces."""
    texto = _ENLACE_PLANO.sub(r"\1", texto or "")
    return " ".join(_MARCAS_MD.sub("", texto).split())


def titulo_humano(titulo: str) -> tuple[str, str]:
    """`(título, comando)`: el comando entre comillas invertidas sale del título."""
    comandos = _COMANDO.findall(titulo or "")
    limpio = plano(_COMANDO.sub("", titulo or "")).strip(" :;,-—")
    return limpio or plano(titulo), "\n".join(comandos)


MAX_TITULO_APP = 70


def recortar_titulo(titulo: str, maximo: int = MAX_TITULO_APP) -> str:
    """El título en `maximo` caracteres como mucho, cortado en una frontera de
    palabra y con «…». Sin espacios donde cortar, se corta a pelo."""
    titulo = (titulo or "").strip()
    if len(titulo) <= maximo:
        return titulo
    cabe = titulo[:maximo + 1]
    corte = cabe.rfind(" ")
    trozo = cabe[:corte] if corte >= maximo // 2 else titulo[:maximo]
    return trozo.rstrip(" ,;:.-—·") + "…"


def cierre_de(fila) -> str:
    """`tu`, `solo` o `info`: la regla de `bandeja_avisos.cierre_de`."""
    from lasecre import bandeja_avisos

    return bandeja_avisos.cierre_de(fila)


def titulo_entero(titulo: str, resumen: str) -> str:
    """El título sin cortar. Si el productor lo cortó con «…» y el resumen lo
    dice entero (empieza igual y sigue), vale el resumen."""
    base = titulo.rstrip("…").rstrip()
    resumen = plano(resumen)
    if titulo.endswith("…") and base and resumen.startswith(base) and len(resumen) > len(base):
        return resumen
    return titulo


def ocurrencias_api(fila, apuntadas: list[dict]) -> dict:
    """`GET /api/avisos/<id>/ocurrencias`: las de esta vez que se abrió (las
    últimas `veces`) y cuántas solo constan como cuenta (`sin_detalle`): las de
    antes de apuntarlas una a una o las ya podadas. Nada se inventa."""
    propias = apuntadas[-fila.veces:] if fila.veces > 0 else []
    return {"ok": True, "id": fila.short_id, "veces": fila.veces,
            "primera": fila.primera.isoformat(), "ultima": fila.ultima.isoformat(),
            "sin_detalle": max(0, fila.veces - len(propias)),
            "ocurrencias": [{"cuando": o["cuando"], "titulo": titulo_humano(o["titulo"])[0],
                             "resumen": plano(o["resumen"])} for o in propias]}


def _repite(linea: str, titulo: str) -> bool:
    """¿La línea dice lo mismo que el título (entero o cortado con «…»)?"""
    base = titulo.rstrip("…").rstrip()
    return bool(base) and (linea == titulo or linea.startswith(base))


def resumen_humano(fila, titulo: str) -> str:
    """El resumen o, sin él, la primera línea del detalle que no repita el
    título. Vacío si no hay nada más que decir: la app no pinta relleno."""
    for linea in [fila.resumen or "", *(fila.detalle_md or "").splitlines()]:
        if plano(linea) and not _repite(plano(linea), titulo):
            return plano(linea)
    return ""


def filtros(consulta: dict) -> tuple[str, int | None]:
    """`?estado=todos|abiertos|resueltos&limite=1..200` de `GET /api/avisos`. ValueError si no vale."""
    estado = (consulta.get("estado") or ["todos"])[0]
    if estado not in ESTADOS:
        raise ValueError("estado no válido")
    crudo = (consulta.get("limite") or [""])[0]
    if not crudo:
        return estado, None
    limite = int(crudo)
    if not 1 <= limite <= LIMITE_MAX:
        raise ValueError("limite fuera de rango")
    return estado, limite


def _resuelto(fila) -> bool:
    from lasecre.eventos import es_resolucion

    return fila.estado == "resuelto" or es_resolucion(fila.titulo) is not None


def api(filas, *, bot: str, respuestas=None, estado: str = "todos", limite: int | None = None,
        leidos: dict[str, str] | None = None, ahora: datetime | None = None) -> dict:
    """Los avisos para la app del iPhone (`ios/Avisos`, Naru), en JSON. Sin `contexto`.
    `respuestas(short_id)` da las últimas respuestas de cada aviso
    (`eventos.Respuesta`); sin ella, la lista va vacía. El título va sin Markdown
    ni comandos (el comando pasa al detalle), el resumen nunca vacío, y un «Ya está
    resuelto lo de…» apuntado sale ya resuelto. `estado` y `limite` filtran.
    El título viaja entero (`titulo` y `titulo_completo`): la app decide cuánto
    enseña. `acciones`: lo que cabe con el aviso, la principal primero.

    Bandeja v3 (contrato de la app §1.1, `bandeja_avisos.campos_v3`): `leido`
    (con `leidos`, el último `leido` de cada aviso; sin él, nada está leído),
    `pide_respuesta`, `vigilando`, `tema`, `importante`, `motivo`, `vence`
    con `vence_fuente` y `plazo_confirmado`, y `origen` en los nombres de la
    app (el del productor pasa a `productor`)."""
    from lasecre import bandeja_avisos

    ahora = ahora or datetime.now(timezone.utc)
    leidos = leidos or {}
    reglas = _reglas()

    avisos = []
    for fila in filas:
        resuelto = _resuelto(fila)
        if (estado == "abiertos" and resuelto) or (estado == "resueltos" and not resuelto):
            continue
        if limite is not None and len(avisos) >= limite:
            break
        fuente = fuente_de(fila)
        historial = []
        if respuestas is not None:
            try:
                historial = [r.como_dict() for r in respuestas(fila.short_id)]
            except Exception:  # noqa: BLE001 — sin historial, el aviso igual
                historial = []
        completo, comando = titulo_humano(fila.titulo)
        completo = titulo_entero(completo, fila.resumen or "")
        titulo = completo
        detalle = fila.detalle_md or ""
        if comando:
            detalle = f"{detalle}\n\nComando:\n`{comando}`".strip()
        acciones = bandeja_avisos.acciones_de(fila, resuelto=resuelto, fuente=fuente)
        de = plano(str((fila.contexto or {}).get("de") or ""))
        avisos.append({
            "id": fila.short_id, "grupo": fila.grupo,
            "grupo_nombre": pushes.SUBTITULOS.get(fila.grupo, fila.grupo.capitalize()),
            "titulo": titulo, "titulo_completo": completo,
            "resumen": resumen_humano(fila, titulo), "detalle": detalle,
            "urgencia": fila.urgencia, "resuelto": resuelto, "cierre": cierre_de(fila),
            "acciones": acciones,
            "categoria": bandeja_avisos.categoria_de(fila.grupo),
            **bandeja_avisos.campos_v3(fila, resuelto=resuelto, acciones=acciones, de=de,
                                       leido_en=leidos.get(fila.short_id), ahora=ahora,
                                       regla=_regla_de(fila, reglas, ahora)),
            "de": de,
            "veces": fila.veces, "primera": fila.primera.replace(microsecond=0).isoformat(),
            "ultima": fila.ultima.replace(microsecond=0).isoformat(), "fuente": fuente,
            "secre": pushes.enlace_secre(bot, fila.short_id), "respuestas": historial,
        })
    grupos = {g: {"nombre": n, "icono": pushes.icono(g)} for g, n in pushes.SUBTITULOS.items()}
    return {"grupos": grupos, "avisos": avisos}


def _reglas() -> list:
    try:
        from lasecre import reglas_avisos

        return reglas_avisos.leer()
    except Exception:  # noqa: BLE001 — sin reglas legibles, sin reglas
        return []


def _regla_de(fila, reglas: list, ahora: datetime) -> str:
    """La acción de la regla de avisos que manda sobre el aviso, o ""."""
    if not reglas:
        return ""
    try:
        from lasecre import eventos, reglas_avisos

        regla = reglas_avisos.para(eventos.como_evento(fila), ahora, reglas)
    except Exception:  # noqa: BLE001
        return ""
    return regla.accion if regla else ""


__all__ = ["api", "cierre_de", "ocurrencias_api", "recortar_titulo", "filtros", "plano", "titulo_humano", "apple_mail", "base", "enlace", "fuente_de", "gmail_app", "gmail_web_movil",
           "hace", "lista", "markdown", "pagina"]
