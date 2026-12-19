"""Linter de estilo de la conversación (0 tokens).

Las reglas salen del corpus de Instinct (48 respuestas, 2026-09-09 a
2026-12-03), adoptado como base por la persona el 2026-12-05
(`docs/referencias/2026-12-05-memoria-y-conexiones/estilo-instinct.md`), y de
la sección «Cómo hablas» del SOUL. Solo mira lo que se puede medir sin modelo;
el tono lo juzga la cata.

    from lasecre.linter_estilo import revisar
    fallos = revisar(["Hecho, SBC primero.", "¿Te cuadra?"])

    python -m lasecre.linter_estilo --dias 30 --fuentes telegram,cron,eventos,tarjetas
    python -m lasecre.linter_estilo --jsonl docs/referencias/2026-12-07-revision-lenguaje/muestras.jsonl

La CLI repasa lo que ha recibido la persona (chat y crons de `state.db`, avisos de
`eventos.sqlite3`, tarjetas de `tarjetas.sqlite3`, todo en solo lectura) o un
`.jsonl` de muestras, y da los fallos por regla y por fuente o tipo. Sin
dependencias.
"""

from __future__ import annotations

import argparse
import html
import json
import re
import sqlite3
import sys
import time
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

MAX_BURBUJAS = 4
LARGO_BURBUJA = 600        # prosa
LARGO_LISTA = 1000         # una burbuja con lista
# La respuesta entera (plan del 2026-12-07): en c10 de la cata del 2026-12-05
# la candidata escribió 1698 caracteres en cuatro burbujas y pasaba limpia.
LARGO_TOTAL = 700
LARGO_TOTAL_LISTA = 1200
MAX_EMOJIS = 1

EMOJI = re.compile("[\U0001F000-\U0001FAFF☀-➿⭐⭕‼⁉]")
MULETILLAS = re.compile(
    r"¡\s*claro que s[ií]|\bpor supuesto\b|¡\s*genial\s*!|¡\s*perfecto\s*!|no dudes en|"
    r"espero que (esto |te )?(te )?(sirva|ayude)|av[ií]same si necesitas|"
    r"si necesitas (algo|cualquier cosa)|[eé]chale un ojo|encantad[ao] de ayudar|"
    r"excelente pregunta|como (modelo de lenguaje|ia)\b|¿(necesitas|quieres) (algo|alguna cosa) m[aá]s\?",
    re.I)
NARRACION = re.compile(
    r"^\s*(voy a (revisar|mirar|comprobar)|d[ée]jame (ver|comprobar|mirar)|"
    r"he revisado (tu|la|el)|estoy (revisando|mirando|comprobando))\b", re.I)
SALUDO = re.compile(r"^\s*¡?\s*(hola|buenas|hey)\b", re.I)
ENCABEZADO = re.compile(r"^\s*#{1,6}\s", re.M)
TABLA = re.compile(r"^\s*\|.*\|\s*$", re.M)
RAYA_HR = re.compile(r"^\s*([-*_])(\s*\1){2,}\s*$", re.M)
ANIDADA = re.compile(r"^([ \t]{2,}|\t)([-*•]|\d+[.)])\s", re.M)
ITEM = re.compile(r"^\s*([•·\-*–]|\d{1,2}[.)])\s+", re.M)
URL_SUELTA = re.compile(r"(?<![(\[<])\bhttps?://\S+")
SIGUIENTE = re.compile(r"^\s*SIGUIENTE:.*$", re.M)
CODIGO_O_ENLACE = re.compile(r"`[^`\n]*`|\]\([^)\s]*\)|https?://\S+")
# «**Hoy:** …» o «**Hoy**: …» abriendo una línea que no es de lista: el
# buenos días-formulario. Una negrita dentro de la frase o en una lista, sí.
ETIQUETA = re.compile(r"^\s*\*\*[^*\n]{1,40}?(:\*\*|\*\*\s*:)", re.M)
# Pretérito indefinido de 1.ª persona para algo de hoy («lo miré»): en España
# es «lo he mirado» (nota de la persona, cata del 2026-12-05). Heurística
# conservadora: solo los verbos de lo que hace la secre, y solo si la frase no
# trae un marcador de pasado cerrado (ayer, anoche, el jueves, el 1 dic, hace
# tres días, la semana pasada, en septiembre…), con el que el indefinido es
# correcto.
# Ampliado el 2026-12-07 con los que se colaron en la muestra y en producción
# (`informe.md` 2.2.A), y en 2.ª y 3.ª persona solo cuatro formas que casi
# siempre hablan de hoy («como pediste», «caducó a las 21:19»).
INDEFINIDO = re.compile(
    r"\b(mir|revis|comprob|busqu|pregunt|apunt|cambi|quit|borr|mand|avis|llam|"
    r"contest|guard|actualic|confirm|prob|encontr|dej|cre|añad|envi|"
    r"equivoqu|reinici|arregl|renov|fij|par|lanc|cerr|cancel|apliqu|solt)é\b|"
    r"\b(vi|puse|hice|dije|pude|le[ií]|escrib[ií]|abr[ií]|respond[ií]|aprend[ií]|sub[ií]|cre[ií])\b|"
    r"\b(pediste|preguntaste|caduc[oó]|se reinici[oó])\b", re.I)
# Días de la semana abreviados («el lun», «mié 10»): la persona los quiere enteros
# (2026-12-07). «mar» y «dom» también son palabras, así que solo cuentan
# delante de un número.
DIA_ABREVIADO = re.compile(r"\b(lun|mi[eé]|jue|vie|s[aá]b)\b\.?|\b(mar|dom)\.?\s+\d{1,2}\b", re.I)
# Meses abreviados detrás del día («10 ene», «23 nov, 23:59»): la persona los quiere
# enteros, «10 de enero» (2026-12-08). Solo detrás de un número, que «mar» y
# «may» sueltos son palabras. «10 mar» salta sea marzo o martes: los dos van enteros.
MES_ABREVIADO = re.compile(r"\b\d{1,2}\s+(ene|feb|mar|abr|may|jun|jul|ago|sep|sept|oct|nov|dic)\b\.?", re.I)
_DIAS = r"lunes|martes|mi[eé]rcoles|jueves|viernes|s[aá]bado|domingo|finde|fin de semana"
_MESES = (r"enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|setiembre|octubre|"
          r"noviembre|diciembre|ene|feb|mar|abr|may|jun|jul|ago|sep|sept|oct|nov|dic")
PASADO_CERRADO = re.compile(
    rf"\b(ayer|anoche|anteayer|antes de ayer|el otro d[ií]a|aquel d[ií]a|entonces|"
    rf"(el|este|ese|aquel) ({_DIAS})|la semana pasada|el mes pasado|el año pasado|"
    rf"en ({_MESES})\b|el \d{{1,2}}\b|\d{{1,2}} (de )?({_MESES})\b|hace \w+ (d[ií]as|semanas|meses)|"
    rf"en su d[ií]a|la [uú]ltima vez|la vez pasada)", re.I)

# Etiquetas de formulario sin negrita abriendo línea («Hoy: sin clases»). El
# título de una lista («Hoy:» y debajo los •) sí vale: no lleva nada detrás.
ETIQUETA_LLANA = re.compile(
    r"^[ \t]*(hoy|mañana|pendientes?|estudio|con reloj|próxima semana|esta semana|estado|"
    r"resumen|qué hacer|vencidas|agenda|clases)[ \t]*:[ \t]*\S", re.I | re.M)
# El formulario «• **clave** — dato» (La persona, c10: «formato feo»).
FORMULARIO = re.compile(
    r"^[ \t]*[•·\-*–][ \t]+\*\*[^*\n]{1,40}?(:\*\*|\*\*[ \t]*[—–:-])", re.M)
# Marcas del protocolo que tendrían que haberse consumido antes de enviar.
MARCA_FUGADA = re.compile(r"^\s*SIGUIENTE:|\[\[burbuja\]\]", re.M)
CODIGO_OMITIDO = "(código omitido)"
# Nombres de código que la persona no usa (los de las herramientas de los
# módulos, también: `_nombres_de_modulos`). Los suyos (T3, Todoist) sí.
NOMBRE_INTERNO = re.compile(
    r"\b(lanzar_hilo|pedir_dato|t3_panorama|tool_search|write_file|"
    r"eventos_recientes|avisos_regla|composio|frentes|jobops)\b|\bsecre:|\bev_[0-9a-z]{2,}"
    r"|\bSKILL\.md\b|\bprop-\d{4}w\d{1,2}-\d+\b|\bpid:\d|(?<![-\w])(?-i:MCP)(?![-\w])", re.I)
def _nombres_de_modulos() -> re.Pattern:
    """Las APIs de los módulos (`*_api`) como nombres internos."""
    from lasecre import modulo

    nombres = sorted(n for n in modulo.union("herramientas") if n.endswith("_api"))
    return re.compile(r"\b(" + "|".join(map(re.escape, nombres)) + r")\b" if nombres else r"(?!)", re.I)


SOLO_ENLACES = re.compile(r"\]\([^)\s]*\)|https?://\S+")
# Primera línea de ficha: «Te necesito · enviar correo», «Caso · CI en rojo».
# Una a cuatro palabras de letras, « · » y el asunto. Solo en avisos y
# tarjetas: la secre escribe frases (revisión de la persona del 2026-12-07).
CABECERA_FICHA = re.compile(r"^\s*[^\W\d_][^\W_]*(?:[ ][^\W\d_][^\W_]*){0,3}[ ]·[ ]\S")
# Separador «·» dentro de una línea de aviso: «Para x · enviado 02/12 · cuenta
# google», «En 14 min · Opus 5.5 high · proyecto» (juez de plantillas del
# 2026-12-07). La línea que solo junta enlaces («[Abrir](…) · [Hablar](…)») vale.
ENLACE_MD = re.compile(r"\[[^\]\n]*\]\([^)\s]*\)")
SEPARADOR_MEDIO = re.compile(r"\S[ \t]+·[ \t]+\S")
# Una excepción de Python en el texto («OSError», «URLError»): va al log, no a la persona.
EXCEPCION = re.compile(r"\b(?:[A-Z][A-Za-z]+(?:Error|Exception)|Traceback)\b")
CONCORDANCIA = re.compile(r"(?<![\d,.])\b1 (tareas|notas|casos|esperas|vigilancias|c[oó]digos)\b", re.I)


@dataclass(frozen=True)
class Fallo:
    regla: str
    burbuja: int           # 0-based; -1 = la respuesta entera
    fragmento: str


def _prosa(texto: str) -> str:
    """El texto sin las líneas de lista ni la de SIGUIENTE."""
    return "\n".join(l for l in SIGUIENTE.sub("", texto).splitlines() if not ITEM.match(l))


def _codigo_fuera_de_contexto(texto: str) -> str | None:
    """La línea con «(código omitido)» que no habla de códigos (un número tachado de más)."""
    from lasecre.avisos import HABLA_DE_CODIGOS

    for linea in texto.splitlines():
        if CODIGO_OMITIDO in linea and not HABLA_DE_CODIGOS.search(linea.replace(CODIGO_OMITIDO, "")):
            return linea.strip()[:60]
    return None


def revisar(burbujas: list[str], *, buenos_dias: bool = False, aviso: bool = False) -> list[Fallo]:
    """Fallos de estilo de una respuesta ya partida en burbujas.

    `aviso=True` para lo que no es conversación (Bark, tarjetas, crons): ahí
    ningún mensaje empieza por emoji. En la conversación vale uno."""
    burbujas = [b for b in burbujas if isinstance(b, str) and b.strip()]
    fallos: list[Fallo] = []
    if len(burbujas) > MAX_BURBUJAS:
        fallos.append(Fallo("burbujas", -1, f"{len(burbujas)} > {MAX_BURBUJAS}"))
    todo = "\n\n".join(burbujas)
    tope_total = LARGO_TOTAL_LISTA if ITEM.search(todo) else LARGO_TOTAL
    if len(todo) > tope_total:
        fallos.append(Fallo("largo_total", -1, f"{len(todo)} > {tope_total}"))
    if aviso and burbujas and EMOJI.match(burbujas[0].lstrip()):
        fallos.append(Fallo("emoji_aviso", 0, burbujas[0].lstrip()[:20]))
    if aviso:
        for i, b in enumerate(burbujas):
            primera = b.lstrip().split("\n", 1)[0]
            if CABECERA_FICHA.match(primera):
                fallos.append(Fallo("cabecera_ficha", i, primera[:60]))
            for linea in b.splitlines():
                resto = CODIGO_O_ENLACE.sub("", ENLACE_MD.sub("", linea))
                if SEPARADOR_MEDIO.search(resto) and resto.replace("·", "").strip():
                    fallos.append(Fallo("separador_medio", i, linea.strip()[:60]))
                    break
    emojis = EMOJI.findall(todo)
    if len(emojis) > MAX_EMOJIS:
        fallos.append(Fallo("emojis", -1, "".join(emojis)))
    for i, b in enumerate(burbujas):
        lista = bool(ITEM.search(b))
        tope = LARGO_LISTA if lista else LARGO_BURBUJA
        if len(b) > tope:
            fallos.append(Fallo("largo", i, f"{len(b)} > {tope}"))
        for regla, patron in (("muletilla", MULETILLAS), ("encabezado", ENCABEZADO),
                              ("tabla", TABLA), ("separador", RAYA_HR), ("lista_anidada", ANIDADA),
                              ("url_suelta", URL_SUELTA)):
            if m := patron.search(b):
                fallos.append(Fallo(regla, i, m.group(0).strip()[:60]))
        if "—" in _prosa(b):
            fallos.append(Fallo("raya", i, b[max(0, b.index("—") - 20):b.index("—") + 20]))
        sin_codigo = CODIGO_O_ENLACE.sub("", b)
        if ";" in sin_codigo:
            k = sin_codigo.index(";")
            fallos.append(Fallo("punto_y_coma", i, sin_codigo[max(0, k - 30):k + 20]))
        if m := DIA_ABREVIADO.search(sin_codigo):
            fallos.append(Fallo("dia_abreviado", i, m.group(0).strip()))
        if m := MES_ABREVIADO.search(sin_codigo):
            fallos.append(Fallo("mes_abreviado", i, m.group(0).strip()))
        if m := ETIQUETA.search(b):
            fallos.append(Fallo("etiqueta_negrita", i, m.group(0).strip()))
        for regla, patron, texto in (("etiqueta", ETIQUETA_LLANA, b), ("formulario", FORMULARIO, b),
                                     ("marca_fugada", MARCA_FUGADA, b),
                                     ("nombre_interno", NOMBRE_INTERNO, SOLO_ENLACES.sub("", b)),
                                     ("nombre_interno", _nombres_de_modulos(), SOLO_ENLACES.sub("", b)),
                                     ("concordancia", CONCORDANCIA, sin_codigo),
                                     ("excepcion", EXCEPCION, sin_codigo)):
            if m := patron.search(texto):
                fallos.append(Fallo(regla, i, m.group(0).strip()[:60]))
        if CODIGO_OMITIDO in b and (linea := _codigo_fuera_de_contexto(b)):
            fallos.append(Fallo("codigo_omitido", i, linea))
        for frase in re.split(r"(?<=[.!?¿¡])\s+|\n+", sin_codigo):
            m = next((m for m in INDEFINIDO.finditer(frase) if not m.group(0).isupper()), None)
            if m and not PASADO_CERRADO.search(frase):
                fallos.append(Fallo("indefinido_hoy", i, frase.strip()[:60]))
                break
        if lista and EMOJI.search("\n".join(l for l in b.splitlines() if ITEM.match(l))):
            fallos.append(Fallo("emoji_en_lista", i, ""))
    if burbujas:
        primera = burbujas[0].strip().splitlines()[0]
        if m := NARRACION.search(primera):
            fallos.append(Fallo("narracion", 0, m.group(0)))
        if not buenos_dias and (m := SALUDO.search(primera)):
            fallos.append(Fallo("saludo", 0, m.group(0)))
    return fallos


# --- CLI sobre las respuestas reales --------------------------------------------------

ESTADO = Path.home() / ".local/state/secretaria-upc"
STATE_DB = Path.home() / ".hermes/profiles/secretaria-upc/state.db"
FUENTES = ("telegram", "cron", "eventos", "tarjetas")
# Los resúmenes de compactación de Hermes no los lee la persona.
_RESUMEN_CONTEXTO = ("CONTEXT SUMMARY", "[CONTEXT COMPACTION", "[PRIOR CONTEXT")


def _ro(ruta: str | Path) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{ruta}?mode=ro", uri=True)


def respuestas_state_db(state_db: str, desde: float,
                        fuentes: tuple[str, ...] = ("telegram",)) -> list[tuple[str, float, str]]:
    """`(fuente, timestamp, texto)` de los mensajes finales de la secre (sin
    llamadas a herramientas), uno por `(session_id, content)`: `state.db`
    guarda el mismo mensaje varias veces dentro de una sesión."""
    if not fuentes:
        return []
    con = _ro(state_db)
    try:
        filas = con.execute(
            "select s.source, min(m.timestamp), m.content from messages m "
            "join sessions s on s.id = m.session_id "
            "where m.role = 'assistant' and m.tool_calls is null and m.content is not null "
            f"and trim(m.content) != '' and s.source in ({','.join('?' * len(fuentes))}) "
            "and m.timestamp >= ? group by m.session_id, m.content order by 2",
            (*fuentes, desde)).fetchall()
    finally:
        con.close()
    return [(f, t, c) for f, t, c in filas if not any(r in c for r in _RESUMEN_CONTEXTO)]


def _iso(desde: float) -> str:
    return datetime.fromtimestamp(desde, timezone.utc).isoformat()


def avisos_eventos(eventos_db: str | Path, desde: float) -> list[tuple[list[str], bool]]:
    """`(título, resumen, detalle)` de cada evento como burbujas, y si es sensible."""
    con = _ro(eventos_db)
    try:
        filas = con.execute("select titulo, resumen, detalle_md, sensible from eventos "
                            "where ultima >= ? order by ultima", (_iso(desde),)).fetchall()
    finally:
        con.close()
    return [([x for x in (t, r, d) if x and x.strip()], bool(s)) for t, r, d, s in filas]


def _html_a_markdown(texto: str) -> str:
    texto = re.sub(r"</?(b|strong)>", "**", texto)
    texto = re.sub(r'<a href="([^"]*)">(.*?)</a>', r"[\2](\1)", texto)
    return html.unescape(re.sub(r"<[^>]+>", "", texto))


def textos_tarjetas(tarjetas_db: str | Path, desde: float) -> list[str]:
    """Las tarjetas de Telegram tal como se ven (el HTML pasado a Markdown)."""
    con = _ro(tarjetas_db)
    try:
        filas = con.execute("select texto from tarjetas where actualizada >= ? order by actualizada",
                            (_iso(desde),)).fetchall()
    finally:
        con.close()
    return [_html_a_markdown(t) for (t,) in filas if t and t.strip()]


def _burbujas_chat(texto: str) -> list[str]:
    from lasecre import rafagas

    return [SIGUIENTE.sub("", b).strip() for b in rafagas.partir(texto)]


def _burbujas_cron(texto: str) -> list[str]:
    """Como en producción: los PLAZO y el SIGUIENTE los consume el buenos días."""
    from lasecre import avisos, siguientes

    return _burbujas_chat(siguientes.partir(avisos.extraer_plazos(texto)[0])[0])


def piezas_reales(fuentes: tuple[str, ...], desde: float, *, state_db: str | Path,
                  eventos_db: str | Path, tarjetas_db: str | Path) -> list[dict]:
    """Lo que ha recibido la persona, listo para `revisar`: `{grupo, burbujas, aviso, sensible}`.

    En un evento, `pagina`: el detalle es la página del aviso, no un mensaje,
    así que no cuenta para el largo ni para las burbujas."""
    piezas = []
    de_state = tuple(f for f in fuentes if f in ("telegram", "cron"))
    for fuente, _, texto in respuestas_state_db(str(state_db), desde, de_state):
        cron = fuente == "cron"
        piezas.append({"grupo": fuente, "burbujas": _burbujas_cron(texto) if cron else _burbujas_chat(texto),
                       "aviso": cron, "sensible": False})
    if "eventos" in fuentes:
        piezas += [{"grupo": "eventos", "burbujas": b, "aviso": True, "sensible": s, "pagina": True}
                   for b, s in avisos_eventos(eventos_db, desde)]
    if "tarjetas" in fuentes:
        piezas += [{"grupo": "tarjetas", "burbujas": [t], "aviso": True, "sensible": False}
                   for t in textos_tarjetas(tarjetas_db, desde)]
    return piezas


def piezas_jsonl(ruta: str | Path) -> list[dict]:
    """Las muestras de `evals/estilo/muestra.py`: todo lo que no es conversación es un aviso."""
    piezas = []
    for linea in Path(ruta).read_text(encoding="utf-8").splitlines():
        if not linea.strip():
            continue
        item = json.loads(linea)
        tipo = item.get("tipo", "?")
        piezas.append({"grupo": tipo, "burbujas": item.get("burbujas") or [item.get("texto", "")],
                       "aviso": not tipo.startswith("conv_"), "buenos_dias": tipo.startswith("buenos_dias"),
                       "sensible": False})
    return piezas


_DE_MENSAJE = {"largo", "largo_total", "burbujas"}


def informe(piezas: list[dict], *, ejemplos: int = 2) -> dict:
    """Respuestas con fallo, por grupo (fuente o tipo) y por regla."""
    por_regla: Counter[str] = Counter()
    por_grupo: dict[str, dict[str, int]] = {}
    muestras: dict[str, list[str]] = {}
    con_fallo = 0
    for pz in piezas:
        fallos = revisar(pz["burbujas"], buenos_dias=pz.get("buenos_dias", False), aviso=pz["aviso"])
        if pz.get("pagina"):
            fallos = [f for f in fallos if f.regla not in _DE_MENSAJE]
        grupo = por_grupo.setdefault(pz["grupo"], {"respuestas": 0, "con_fallo": 0})
        grupo["respuestas"] += 1
        grupo["con_fallo"] += bool(fallos)
        con_fallo += bool(fallos)
        for f in {f.regla: f for f in fallos}.values():
            por_regla[f.regla] += 1
            lista = muestras.setdefault(f.regla, [])
            if len(lista) < ejemplos:
                lista.append("(sensible)" if pz["sensible"] else f.fragmento)
    return {"respuestas": len(piezas), "con_fallo": con_fallo, "por_grupo": por_grupo,
            "por_regla": dict(por_regla.most_common()), "ejemplos": muestras}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--state-db", default=str(STATE_DB))
    p.add_argument("--eventos-db", default=str(ESTADO / "eventos.sqlite3"))
    p.add_argument("--tarjetas-db", default=str(ESTADO / "tarjetas.sqlite3"))
    p.add_argument("--fuentes", default="telegram",
                   help=f"separadas por comas, de {','.join(FUENTES)}")
    p.add_argument("--jsonl", help="muestras de evals/estilo/muestra.py en vez de lo real")
    p.add_argument("--dias", type=float, default=7)
    p.add_argument("--json", action="store_true")
    p.add_argument("--ejemplos", type=int, default=2, help="ejemplos por regla")
    a = p.parse_args(argv)
    if a.jsonl:
        piezas, clave = piezas_jsonl(a.jsonl), "por_tipo"
    else:
        fuentes = tuple(f.strip() for f in a.fuentes.split(",") if f.strip())
        if desconocidas := set(fuentes) - set(FUENTES):
            p.error(f"fuentes desconocidas: {', '.join(sorted(desconocidas))}")
        piezas = piezas_reales(fuentes, time.time() - a.dias * 86400, state_db=a.state_db,
                               eventos_db=a.eventos_db, tarjetas_db=a.tarjetas_db)
        clave = "por_fuente"
    datos = informe(piezas, ejemplos=a.ejemplos)
    datos[clave] = datos.pop("por_grupo")
    if a.json:
        print(json.dumps(datos, ensure_ascii=False, indent=2))
    else:
        print(f"{datos['respuestas']} respuestas, {datos['con_fallo']} con algún fallo")
        for grupo, n in datos[clave].items():
            print(f"  [{grupo}] {n['con_fallo']} de {n['respuestas']}")
        for regla, n in datos["por_regla"].items():
            print(f"  {regla}: {n}  {datos['ejemplos'][regla]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
