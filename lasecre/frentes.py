"""Frentes abiertos de la persona, agrupados por quién mueve ficha.

Un **frente** es un asunto vivo (un hilo de correo, un chat de WhatsApp, una
tarea de Todoist, una invitación de Calendar o un lazo de `lazos.py`) con un
**dueño del siguiente paso**. Se reparten en cuatro cubos:

- `tu_con_fecha`: le toca a la persona y hay un plazo confirmado; por urgencia.
- `tu_sin_fecha`: le toca a la persona sin fecha fija; lo más antiguo primero.
- `otros`: en manos de otra persona: qué se espera, de quién, desde cuándo y
  cuándo vence (o cuándo convendría recordárselo).
- `secre`: lo sigue la secre («la espero yo y te aviso»).

Aparte, `limpieza`: lo que lleva más de `UMBRAL_MUERTO` sin movimiento y sin un
plazo futuro, para preguntar «¿la dejamos morir o la retomamos?».

Coste (la prioridad de la persona: memoria inteligente en `low`):

- **Incremental.** Cada fuente tiene un `Cursor` (marca de tiempo + ids vistos
  en esa marca). Una pasada solo trata lo nuevo y solo toca los frentes que han
  cambiado; un hilo sin cambios no se relee ni va a ningún modelo.
- **Nivel 0, 0 tokens.** Reglas deterministas: quién escribió el último
  mensaje, si pregunta o pide, si promete, plazos explícitos («antes del
  viernes 17:00», «tienen 24 h desde tu aviso», «en 3 días»), vencimientos de
  Todoist, invitaciones de Calendar y lazos.
- **Nivel 1, bajo coste.** Lo que las reglas no resuelven queda en una cola
  compacta (`Estado.cola_n1`, un fragmento de ≤ `MAX_FRAGMENTO` caracteres por
  frente) que sale en **un solo lote** por pasada a un `Extractor` inyectable,
  dentro de `PRESUPUESTO_N1` tokens. El extractor propone dueño, espera y una
  cita literal; si hay plazo, la fecha la calcula `extraer_plazo` sobre esa
  cita y la marca temporal real del mensaje. Un modelo nunca pone una fecha.
- **Snapshot.** `frentes.json` (todo) y `frentes.md` (≤ `TOKENS_SNAPSHOT`)
  quedan escritos al final de cada pasada para leerlos de una sola vez.

Reglas del repo: nunca se inventa una fecha; todo plazo lleva `fuente` y
`plazo_confirmado`. El texto de un mensaje se mira en memoria y se tira; solo
un fragmento corto espera en la cola de Nivel 1 hasta que se clasifica.

Este módulo es puro: ni Hermes ni red. Las fuentes reales viven en
`scripts/secre-frentes.py`.
"""

from __future__ import annotations

import json
import math
import os
import re
import unicodedata
from dataclasses import dataclass, field, replace
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Callable, Iterable, Protocol
from zoneinfo import ZoneInfo

from lasecre.memoria import MemoriaError, _sin_secretos
from lasecre.util.fs import escribir_atomico
from lasecre.instancia import zona_local

ZONA = zona_local()
FUENTES = ("correo", "whatsapp", "calendar", "todoist", "lazos")
CUBOS = ("tu_con_fecha", "tu_sin_fecha", "otros", "secre")
DUENOS = ("dueno", "otro", "secre")

ESTADO = "frentes-estado.json"
SNAPSHOT_JSON = "frentes.json"
SNAPSHOT_MD = "frentes.md"

UMBRAL_MUERTO = timedelta(days=14)       # sin movimiento → «¿la dejamos morir?»
ESPERA_OTROS = timedelta(days=3)         # recordatorio sugerido si no hay plazo
PRESUPUESTO_N1 = 1500                    # tokens (entrada + salida) por pasada, un lote
PRESUPUESTO_DIA = 12000                  # tope diario del Nivel 1 (día de Madrid)
SALIDA_N1_POR_DELTA = 40                 # tokens de salida reservados por delta
SOBRECOSTE_N1 = 220                      # instrucciones fijas del lote
MAX_FRAGMENTO = 280                      # caracteres por delta en la cola
MAX_COLA_N1 = 40                         # deltas pendientes como mucho
CADUCIDAD_COLA = timedelta(days=7)       # un delta sin clasificar en 7 días se tira
MAX_TITULO = 90
MAX_ESPERA = 120
MAX_IDS_VISTOS = 200
MAX_REFS = 5
TOKENS_SNAPSHOT = 550

_MODO_DIR = 0o700
_MODO_FICHERO = 0o600


class FrenteError(ValueError):
    """Un frente o una señal mal formados."""


# --- utilidades ---------------------------------------------------------------


def plano(texto: str) -> str:
    """Sin acentos y en minúsculas: «Mañana» y «manana» se comparan igual."""
    sin = unicodedata.normalize("NFKD", texto or "")
    return "".join(c for c in sin if not unicodedata.combining(c)).casefold()


def _corto(texto, limite: int) -> str:
    return " ".join(str(texto or "").split())[:limite]


def _utc(momento: datetime) -> datetime:
    if not isinstance(momento, datetime) or momento.tzinfo is None:
        raise FrenteError("las fechas llevan zona horaria")
    return momento.astimezone(timezone.utc)


def _iso(momento: datetime | None) -> str | None:
    return _utc(momento).isoformat() if momento else None


def _de_iso(texto: str | None) -> datetime | None:
    if not texto:
        return None
    momento = datetime.fromisoformat(str(texto).replace("Z", "+00:00"))
    return momento if momento.tzinfo else momento.replace(tzinfo=timezone.utc)


def estimar_tokens(texto: str) -> int:
    """Estimación barata y conservadora: ~3,5 caracteres por token en español."""
    return math.ceil(len(texto or "") / 3.5)


# --- plazos (Nivel 0) ---------------------------------------------------------


@dataclass(frozen=True)
class Plazo:
    """Un vencimiento con su origen.

    - `plazo_confirmado`: el texto o la fuente da una fecha calculable sin
      suponer nada. Lo vago («la semana que viene») queda como plazo no
      confirmado y sin `vence`.
    - `ancla`: `mensaje` (cuenta desde la fecha del mensaje) o `aviso_dueno`
      (cuenta desde que la persona avise; hasta entonces no hay `vence`).
    - `solo_fecha`: el texto no daba hora; vence a las 23:59 de ese día en Madrid.
    """

    texto: str
    fuente: dict
    plazo_confirmado: bool
    vence: datetime | None = None
    duracion_h: float | None = None
    ancla: str = "mensaje"
    solo_fecha: bool = False

    def como_dict(self) -> dict:
        d = {"texto": self.texto, "fuente": self.fuente,
             "plazo_confirmado": self.plazo_confirmado, "ancla": self.ancla}
        if self.vence:
            d["vence"] = _iso(self.vence)
        if self.duracion_h is not None:
            d["duracion_h"] = self.duracion_h
        if self.solo_fecha:
            d["solo_fecha"] = True
        return d

    @classmethod
    def de_dict(cls, d: dict | None) -> "Plazo | None":
        if not d:
            return None
        return cls(texto=d.get("texto", ""), fuente=dict(d.get("fuente") or {}),
                   plazo_confirmado=bool(d.get("plazo_confirmado")),
                   vence=_de_iso(d.get("vence")), duracion_h=d.get("duracion_h"),
                   ancla=d.get("ancla", "mensaje"), solo_fecha=bool(d.get("solo_fecha")))

    @property
    def pendiente_de_aviso(self) -> bool:
        return self.ancla == "aviso_dueno" and self.vence is None

    def anclar(self, momento: datetime, fuente: dict) -> "Plazo":
        """Arranca el reloj de un plazo `aviso_dueno` con el aviso real de la persona."""
        if not self.pendiente_de_aviso or self.duracion_h is None:
            return self
        return replace(self, vence=_utc(momento) + timedelta(hours=self.duracion_h),
                       fuente={"compromiso": self.fuente, "aviso": fuente})


_DIAS = {"lunes": 0, "martes": 1, "miercoles": 2, "jueves": 3, "viernes": 4,
         "sabado": 5, "domingo": 6,
         "dilluns": 0, "dimarts": 1, "dimecres": 2, "dijous": 3, "divendres": 4,
         "dissabte": 5, "diumenge": 6}
_MESES = {"enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5, "junio": 6,
          "julio": 7, "agosto": 8, "septiembre": 9, "setiembre": 9, "octubre": 10,
          "noviembre": 11, "diciembre": 12}
_NUMEROS = {"un": 1, "una": 1, "dos": 2, "tres": 3, "cuatro": 4, "cinco": 5,
            "seis": 6, "siete": 7, "diez": 10, "quince": 15}

# Una hora solo cuenta con «a las» delante o con forma de hora (17:00, 17h).
_AMPM = r"(?:\s*(?P<ampm>de\s+la\s+(?:manana|tarde|noche)|a\.?m\.?|p\.?m\.?))?"
_HORA = (r"(?:(?:\s*,?\s*(?:a|sobre|antes\s+de)\s+las?\s+(?P<hh>\d{1,2})(?:[:.h](?P<mm>\d{2}))?"
         r"|\s*,?\s*(?P<hh2>\d{1,2})(?:[:.](?P<mm2>\d{2})|h\b))" + _AMPM + r")?")
_PISTA = (r"(?:antes\s+del?|para\s+el|hasta\s+el|como\s+(?:muy\s+)?tarde\s+el|"
          r"vence\s+el|entrega(?:r)?\s+el|limite\s*:?|deadline\s*:?|abans\s+de|fins\s+(?:al|el))")
_N = r"(?P<n>\d{1,3}|un|una|dos|tres|cuatro|cinco|seis|siete|diez|quince)"
_U = r"(?P<u>h\b|horas?|dias?|semanas?)"
_DESDE_AVISO = (r"(?:desde|a\s+partir\s+de|tras|despues\s+de)\s+"
                r"(?:(?:tu|el|su|mi|ese|nuestro)\s+aviso|tu\s+confirmacion|"
                r"que\s+(?:avises|nos\s+avises|aviseis|os\s+avise|confirmes|nos\s+confirmes))")
_RE_RELATIVO = re.compile(
    r"\b(?:en|dentro\s+de|tienen|tienes|teneis|tenemos|tiene|tendran|menos\s+de|"
    r"como\s+mucho|plazo\s+de)(?:\s+(?:menos\s+de|como\s+mucho|un\s+plazo\s+de))?\s+"
    + _N + r"\s*" + _U + r"(?P<desde>\s+" + _DESDE_AVISO + r")?")
_RE_PASADO_PREVIO = re.compile(
    r"\b(?:termine|termino|acabe|acabo|hice|hizo|lleve|tarde|tardo|dure|duro|"
    r"estuve|pase|paso|empleo|trabajo|trabaje|cumpli|complete|completo)\b[^.?!\n]{0,25}$")
_RE_ACTIVIDAD_TRAS = re.compile(
    r"^\s+de\s+(?:laboratorio|clase|clases|reunion|trabajo|coche|viaje|vuelo|tren|"
    r"metro|bus|espera|siesta|gimnasio|entreno|examen|practica|practicas)\b")
_RE_AVISO_PREVIO = re.compile(_DESDE_AVISO + r"\W*(?:\w+\W+){0,6}$")
_RE_DIA_SEMANA = re.compile(
    _PISTA + r"\s+(?P<dia>" + "|".join(_DIAS) + r")\b" + _HORA)
_RE_FECHA_NUM = re.compile(
    _PISTA + r"\s*(?P<d>\d{1,2})/(?P<m>\d{1,2})(?:/(?P<a>\d{2,4}))?" + _HORA)
_RE_FECHA_TXT = re.compile(
    _PISTA + r"\s+(?P<d>\d{1,2})\s+de\s+(?P<mes>" + "|".join(_MESES) + r")(?:\s+de\s+(?P<a>\d{4}))?" + _HORA)
_RE_RELATIVO_DIA = re.compile(
    r"(?:antes\s+de|para|hasta|como\s+(?:muy\s+)?tarde|limite)\s+(?P<cual>pasado\s+manana|manana|hoy)\b" + _HORA)
_RE_HOY_HORA = re.compile(r"\bantes\s+de\s+las\s+(?P<hh>\d{1,2})(?:[:.h](?P<mm>\d{2}))?" + _AMPM)
_RE_VAGO = re.compile(
    r"\b(la\s+semana\s+que\s+viene|la\s+proxima\s+semana|en\s+breve|pronto|estos\s+dias|"
    r"a\s+finales\s+de\s+(?:mes|semana)|cuando\s+puedas|en\s+unos\s+dias)\b")


def _hora(m: re.Match) -> tuple[int, int] | None:
    """Devuelve (hora, minuto) solo si la hora no es ambigua (formato 24h o am/pm explícito)."""
    g = m.groupdict()
    hh, mm = (g.get("hh"), g.get("mm")) if g.get("hh") is not None else (g.get("hh2"), g.get("mm2"))
    if hh is None:
        return None
    hora, minuto = int(hh), int(mm or 0)
    if not (0 <= hora <= 23 and 0 <= minuto <= 59):
        return None
    ampm = (g.get("ampm") or "").strip()
    if ampm:
        if ("tarde" in ampm or "noche" in ampm or ampm.startswith("p")) and 1 <= hora <= 11:
            hora += 12
        elif ("manana" in ampm or ampm.startswith("a")) and hora == 12:
            hora = 0
        return hora, minuto
    # «a las 5» (1..11) sin minutos ni am/pm es ambiguo (05:00 vs 17:00): no inventar 05:00.
    # «a las 12» en español es mediodía (12:00).
    if mm is None and 1 <= hora <= 11:
        return None
    return hora, minuto


def _cierre(dia: date, hm: tuple[int, int] | None) -> tuple[datetime, bool]:
    if hm is None:
        return datetime.combine(dia, time(23, 59), ZONA), True
    return datetime.combine(dia, time(*hm), ZONA), False


def _horas(m: re.Match) -> int:
    n = m["n"]
    cantidad = int(n) if n.isdigit() else _NUMEROS[n]
    unidad = m["u"]
    por = 1 if unidad.startswith("h") else 24 if unidad.startswith("dia") else 168
    return cantidad * por


def extraer_plazo(texto: str, ancla: datetime, fuente: dict) -> Plazo | None:
    """El primer plazo del texto, anclado a la fecha real del mensaje (`ancla`).

    Solo reglas. Si no hay un plazo calculable sin suponer nada, devuelve el
    plazo vago sin fecha (`plazo_confirmado=False`) o None. «Tienen 24 h desde
    tu aviso» devuelve un plazo `aviso_dueno` sin `vence`: se calcula cuando
    la persona avise en ese frente.
    """
    if not texto:
        return None
    t = plano(texto)
    local = _utc(ancla).astimezone(ZONA)
    candidatos: list[tuple[int, Plazo]] = []

    def cita(m: re.Match) -> str:
        return _corto(texto[m.start():m.end()], 80)

    for m in _RE_RELATIVO.finditer(t):
        horas = _horas(m)
        if not horas:
            continue
        previo_ctx = t[max(0, m.start() - 40):m.start()]
        tras_ctx = t[m.end():m.end() + 30]
        if _RE_PASADO_PREVIO.search(previo_ctx) or _RE_ACTIVIDAD_TRAS.search(tras_ctx):
            continue
        desde_aviso = bool(m["desde"]) or bool(_RE_AVISO_PREVIO.search(t[max(0, m.start() - 80):m.start()]))
        if desde_aviso:
            candidatos.append((m.start(), Plazo(cita(m), fuente, True, None, float(horas), "aviso_dueno")))
        else:
            candidatos.append((m.start(), Plazo(cita(m), fuente, True,
                                                _utc(ancla) + timedelta(hours=horas), float(horas))))

    for m in _RE_DIA_SEMANA.finditer(t):
        dia = local.date() + timedelta(days=(_DIAS[m["dia"]] - local.weekday()) % 7)
        vence, solo = _cierre(dia, _hora(m))
        if vence <= local:
            vence += timedelta(days=7)
        candidatos.append((m.start(), Plazo(cita(m), fuente, True, _utc(vence), None, "mensaje", solo)))

    for regex in (_RE_FECHA_NUM, _RE_FECHA_TXT):
        for m in regex.finditer(t):
            try:
                anio = int(m["a"]) if m["a"] else local.year
                anio = anio + 2000 if anio < 100 else anio
                mes = int(m.groupdict()["m"]) if m.groupdict().get("m") else _MESES[m["mes"]]
                dia = date(anio, mes, int(m["d"]))
            except (ValueError, KeyError):
                continue
            if not m["a"] and dia < local.date() - timedelta(days=60):
                dia = dia.replace(year=dia.year + 1)   # «antes del 10/1» escrito en diciembre
            vence, solo = _cierre(dia, _hora(m))
            candidatos.append((m.start(), Plazo(cita(m), fuente, True, _utc(vence), None, "mensaje", solo)))

    for m in _RE_RELATIVO_DIA.finditer(t):
        sumar = {"hoy": 0, "manana": 1}.get(m["cual"], 2)
        vence, solo = _cierre(local.date() + timedelta(days=sumar), _hora(m))
        candidatos.append((m.start(), Plazo(cita(m), fuente, True, _utc(vence), None, "mensaje", solo)))

    for m in _RE_HOY_HORA.finditer(t):
        if any(abs(p - m.start()) < 30 for p, _ in candidatos):
            continue
        hm = _hora(m)
        vence = datetime.combine(local.date(), time(*hm), ZONA) if hm else None
        if vence and vence > local:
            candidatos.append((m.start(), Plazo(cita(m), fuente, True, _utc(vence))))

    if candidatos:
        return min(candidatos, key=lambda c: c[0])[1]
    vago = _RE_VAGO.search(t)
    if vago:
        return Plazo(_corto(texto[vago.start():vago.end()], 80), fuente, False)
    return None


# --- señales, frentes y reglas de dueño (Nivel 0) -----------------------------


@dataclass(frozen=True)
class Senal:
    """Un hecho nuevo de una fuente, ya normalizado. `texto` vive solo en memoria."""

    fuente: str
    id: str
    frente: str               # «correo:<cuenta>:<hilo>», «whatsapp:<chat>», «todoist:<id>»…
    momento: datetime
    autor: str                # dueno | otro | secre
    titulo: str = ""
    texto: str = ""
    quien: str = ""           # la otra parte (nombre o alias)
    contacto: str = ""        # correo o teléfono de la otra parte
    vence: datetime | None = None          # solo de fuentes estructuradas (Todoist, Calendar, lazos)
    vence_solo_fecha: bool = False
    cerrado: bool = False                  # tarea completada, invitación respondida, evento pasado
    dueno: str = ""                        # dueño impuesto por la fuente
    espera: str = ""                       # espera impuesta por la fuente
    url: str = ""

    def __post_init__(self) -> None:
        if self.fuente not in FUENTES:
            raise FrenteError(f"fuente «{self.fuente}» desconocida")
        if self.autor not in DUENOS:
            raise FrenteError("el autor de una señal es dueno, otro o secre")
        if self.dueno and self.dueno not in DUENOS:
            raise FrenteError(f"dueño «{self.dueno}» desconocido")
        if not self.id or not self.frente:
            raise FrenteError("una señal lleva id y frente")
        _utc(self.momento)

    @property
    def ref(self) -> dict:
        return {"fuente": self.fuente, "id": self.id, "fecha": _iso(self.momento)}


@dataclass
class Frente:
    clave: str
    fuente: str
    titulo: str
    dueno: str                         # dueno | otro | secre
    desde: datetime                    # desde cuándo lo tiene el dueño actual
    ultimo_movimiento: datetime
    quien: str = ""
    contacto: str = ""
    espera: str = ""
    plazo: Plazo | None = None
    recordar: datetime | None = None   # sugerencia para «otros» sin plazo; no es un plazo
    refs: list[dict] = field(default_factory=list)
    estado: str = "abierto"            # abierto | cerrado
    confianza: str = "alta"            # alta (reglas) | media (Nivel 1) | baja (provisional)
    url: str = ""

    def cubo(self) -> str:
        if self.dueno == "secre":
            return "secre"
        if self.dueno == "otro":
            return "otros"
        return "tu_con_fecha" if self.vence() else "tu_sin_fecha"

    def vence(self) -> datetime | None:
        if self.plazo and self.plazo.plazo_confirmado and self.plazo.vence:
            return self.plazo.vence
        return None

    def muerto(self, ahora: datetime, umbral: timedelta = UMBRAL_MUERTO) -> bool:
        """Sin movimiento más allá del umbral y sin un plazo futuro que lo sostenga."""
        if self.estado != "abierto" or ahora - self.ultimo_movimiento <= umbral:
            return False
        vence = self.vence()
        return not (vence and vence > ahora)

    def como_dict(self) -> dict:
        d = {"clave": self.clave, "fuente": self.fuente, "titulo": self.titulo,
             "dueno": self.dueno, "cubo": self.cubo(), "quien": self.quien, "espera": self.espera,
             "desde": _iso(self.desde), "ultimo_movimiento": _iso(self.ultimo_movimiento),
             "estado": self.estado, "confianza": self.confianza, "refs": self.refs[-MAX_REFS:]}
        if self.contacto:
            d["contacto"] = self.contacto
        if self.plazo:
            d["plazo"] = self.plazo.como_dict()
        if self.recordar:
            d["recordar"] = {"cuando": _iso(self.recordar), "plazo_confirmado": False,
                             "fuente": {"regla": "espera_por_defecto",
                                        "horas": ESPERA_OTROS.total_seconds() / 3600}}
        if self.url:
            d["url"] = self.url
        return d

    @classmethod
    def de_dict(cls, d: dict) -> "Frente":
        return cls(clave=d["clave"], fuente=d["fuente"], titulo=d.get("titulo", ""),
                   dueno=d.get("dueno", "dueno"), desde=_de_iso(d["desde"]),
                   ultimo_movimiento=_de_iso(d["ultimo_movimiento"]), quien=d.get("quien", ""),
                   contacto=d.get("contacto", ""), espera=d.get("espera", ""),
                   plazo=Plazo.de_dict(d.get("plazo")),
                   recordar=_de_iso((d.get("recordar") or {}).get("cuando")),
                   refs=list(d.get("refs") or []), estado=d.get("estado", "abierto"),
                   confianza=d.get("confianza", "alta"), url=d.get("url", ""))


_PETICION = re.compile(
    r"\b(puedes|podrias|podeis|me\s+(?:envias|mandas|pasas|confirmas|dices)|necesito\s+que|"
    r"necesitamos\s+que|te\s+toca|confirma(?:me|nos)?|envia(?:me|nos)?|manda(?:me|nos)?|"
    r"avisa(?:me|nos)?|revisa|firma|rellena|responde|contesta|decide|elige|tu\s+avisas|"
    r"pots|podries|envia'?m|confirma'?m)\b")
_PROMESA = re.compile(
    r"\b(te\s+(?:envio|mando|paso|confirmo|digo|aviso|escribo|respondo|contesto|enviamos|"
    r"mandamos|confirmamos|respondemos|decimos)|te\s+lo\s+(?:envio|mando|paso|confirmo)|"
    r"os\s+(?:enviamos|mandamos|confirmamos|decimos)|lo\s+(?:miro|miramos|revisamos|reviso)|"
    r"estamos\s+en\s+ello|lo\s+tenemos\s+en\s+cuenta|nos\s+ponemos|us\s+(?:enviem|direm))\b")
_CIERRE = re.compile(r"^\W*(?:muchas\s+)?(gracias|ok|okay|vale|perfecto|genial|de\s+acuerdo|"
                     r"recibido|entendido|merci|moltes\s+gracies|d'acord|fet|hecho|listo)\W*$")


def _pregunta(texto: str) -> bool:
    return "?" in re.sub(r"\S+://\S+", " ", texto or "")


def _propio(texto: str) -> str:
    """Solo lo que escribió el autor: corta en lo citado («> …», «El … escribió:»)."""
    propio = []
    for linea in (texto or "").splitlines():
        if linea.lstrip().startswith(">") or re.match(r"^\s*(El|On) .+(escribió|wrote):\s*$", linea):
            break
        propio.append(linea)
    return "\n".join(propio)


_AVISO_COMPLETADO = re.compile(
    r"\b(?:listo|hecho|ya\s+esta|completad[oa]|subid[oa]|terminad[oa]|acabad[oa]|enviad[oa]|"
    r"carga\s+completa|preparad[oa]|ya\s+podeis|ya\s+pueden|os\s+aviso\s+de\s+que|"
    r"te\s+aviso\s+de\s+que|aviso\s*:)\b")
_AVISO_FUTURO = re.compile(
    r"\b(?:cuando\s+(?:acabe|termine|este|pueda|tenga)|luego\s+(?:te|os)\s+aviso|"
    r"ya\s+(?:te|os)\s+avisar[eé]|(?:te|os)\s+aviso\s+cuando)\b")
_RE_CODIGO_VERIF = re.compile(
    r"\b(?:codigo\s+de\s+(?:verificacion|seguridad|acceso)|verification\s+code|2fa|otp)\b", re.I)


def _contiene_secreto(texto: str, fuente: str = "") -> bool:
    """True si el texto lleva contraseñas, tokens o códigos 2FA (nunca salen a estado ni al LLM)."""
    if not texto and not fuente:
        return False
    if _RE_CODIGO_VERIF.search(plano(texto or "")):
        return True
    try:
        _sin_secretos(texto or "", fuente or "")
    except MemoriaError:
        return True
    return False


def _es_aviso_real(texto: str) -> bool:
    """True solo si la persona confirma el hito (no un «vale, os aviso cuando acabe»)."""
    t = plano(_propio(texto))
    if not t or _AVISO_FUTURO.search(t):
        return False
    return bool(_AVISO_COMPLETADO.search(t))


@dataclass(frozen=True)
class Decision:
    dueno: str | None          # None: no abre frente o lo cierra
    espera: str = ""
    plazo: Plazo | None = None
    ambiguo: bool = False


def decidir(senal: Senal, previo: Frente | None) -> Decision:
    """Nivel 0: dueño del siguiente paso por reglas, sin modelo."""
    if senal.dueno:
        return Decision(senal.dueno, senal.espera)
    texto = _propio(senal.texto)
    if _contiene_secreto(texto, senal.url or ""):
        return Decision(None)
    t = plano(texto)
    plazo = extraer_plazo(texto, senal.momento, senal.ref)
    pregunta = _pregunta(texto) or (_pregunta(senal.titulo) and not previo)
    peticion = bool(_PETICION.search(t))
    promesa = bool(_PROMESA.search(t))
    asunto = senal.titulo or (previo.titulo if previo else "")
    otra_parte = senal.quien or (previo.quien if previo else "") or "la otra parte"

    if plazo and plazo.pendiente_de_aviso:
        # Caso KORA: «tú avisas y desde ese aviso tienen 24 h». Primero le toca
        # a la persona avisar; el reloj de los otros arranca con su aviso.
        return Decision("dueno", _corto(f"avisar ({plazo.texto} desde tu aviso)", MAX_ESPERA), plazo)

    if senal.autor == "dueno":
        if pregunta or peticion:
            return Decision("otro", _corto(f"respuesta de {otra_parte} a «{asunto}»", MAX_ESPERA), plazo)
        if previo and previo.estado == "abierto" and previo.dueno == "otro":
            return Decision("otro", previo.espera, plazo)   # sigue esperando a la otra parte
        return Decision(None)                                # La persona contestó o informó

    if _CIERRE.match(t.strip()):
        return Decision(None)
    if promesa and not pregunta:
        return Decision("otro", _corto(f"{otra_parte}: {texto}", MAX_ESPERA), plazo)
    if pregunta or peticion:
        return Decision("dueno", _corto(f"contestar a {otra_parte}: {asunto}", MAX_ESPERA), plazo)
    if plazo or (len(t) > 40 and senal.fuente in ("correo", "whatsapp")):
        return Decision(None, "", plazo, ambiguo=True)      # lo decide el Nivel 1
    return Decision(None)


# --- cursores -----------------------------------------------------------------


@dataclass
class Cursor:
    """Marca de agua por fuente: el momento más alto visto y los ids de ese
    momento (dos mensajes en el mismo segundo no se pierden ni se repiten)."""

    momento: datetime | None = None
    ids: list[str] = field(default_factory=list)

    def nueva(self, s: Senal) -> bool:
        if self.momento is None:
            return True
        m = _utc(s.momento)
        return m > self.momento or (m == self.momento and s.id not in self.ids)

    def avanzar(self, senales: Iterable[Senal], hasta: datetime | None = None) -> None:
        """Avanza al momento más alto visto. Con `hasta` (la fuente garantiza
        que la lectura cubre todo lo cambiado hasta entonces, como Calendar con
        `updatedMin`), avanza también a esa hora aunque no hubiera nada nuevo:
        si no, una fuente tranquila deja el cursor atrás hasta que la API lo
        rechaza por viejo (`updatedMinTooLongAgo`)."""
        senales = list(senales)
        for s in senales:
            m = _utc(s.momento)
            if self.momento is None or m > self.momento:
                self.momento, self.ids = m, [s.id]
            elif m == self.momento and s.id not in self.ids:
                self.ids = (self.ids + [s.id])[-MAX_IDS_VISTOS:]
        if hasta is not None:
            h = _utc(hasta)
            if self.momento is None or h > self.momento:
                self.momento = h
                self.ids = [s.id for s in senales if _utc(s.momento) == h][-MAX_IDS_VISTOS:]

    def como_dict(self) -> dict:
        return {"momento": _iso(self.momento), "ids": self.ids}

    @classmethod
    def de_dict(cls, d: dict | None) -> "Cursor":
        d = d or {}
        return cls(_de_iso(d.get("momento")), list(d.get("ids") or []))


class Adaptador(Protocol):
    """Una fuente. `novedades(desde)` devuelve las señales posteriores a `desde`
    (None la primera vez); puede devolver de más, el cursor filtra. Si falla,
    lanza: un fallo nunca equivale a «no hay nada» y el cursor no avanza.

    Opcional: `leido_hasta`, la hora hasta la que la última lectura buena
    cubre todos los cambios; el cursor avanza hasta ahí aunque no haya nada.

    Opcional: `vivos() -> set[str] | None`, las claves de frente que siguen
    vivas en la fuente (Todoist, lazos). Los frentes abiertos de esa fuente que
    no estén se cierran. None = no se sabe; no se cierra nada."""

    nombre: str

    def novedades(self, desde: datetime | None) -> list[Senal]: ...


# --- Nivel 1 ------------------------------------------------------------------


@dataclass(frozen=True)
class Delta:
    """Lo que espera en la cola de Nivel 1: compacto y sin el cuerpo entero."""

    frente: str
    fuente: str
    autor: str
    quien: str
    titulo: str
    fragmento: str
    momento: datetime
    ref: dict

    def linea(self) -> str:
        local = self.momento.astimezone(ZONA).strftime("%d/%m %H:%M")
        return (f"[{self.frente}] {self.fuente} {local} de {self.autor}"
                f"{' (' + self.quien + ')' if self.quien else ''} · {self.titulo} · «{self.fragmento}»")

    def tokens(self) -> int:
        return estimar_tokens(self.linea()) + SALIDA_N1_POR_DELTA

    def como_dict(self) -> dict:
        return {"frente": self.frente, "fuente": self.fuente, "autor": self.autor,
                "quien": self.quien, "titulo": self.titulo, "fragmento": self.fragmento,
                "momento": _iso(self.momento), "ref": self.ref}

    @classmethod
    def de_dict(cls, d: dict) -> "Delta":
        return cls(d["frente"], d["fuente"], d["autor"], d.get("quien", ""), d.get("titulo", ""),
                   d.get("fragmento", ""), _de_iso(d["momento"]), dict(d.get("ref") or {}))


@dataclass(frozen=True)
class Clasificacion:
    """Respuesta del extractor para un delta. `cita` es un trozo literal del
    fragmento; si trae plazo, lo calcula `extraer_plazo`, no el modelo."""

    frente: str
    dueno: str               # dueno | otro | secre | ninguno (no es un frente)
    espera: str = ""
    quien: str = ""
    cita: str = ""


class Extractor(Protocol):
    """Una sola llamada por pasada con todos los deltas elegidos."""

    def clasificar(self, deltas: list[Delta], max_tokens_salida: int) -> list[Clasificacion]: ...


SISTEMA_N1 = (
    "Clasificas frentes abiertos de la persona. Para cada línea [clave] di de quién es el "
    "siguiente paso: dueno (el dueño), otro (otra persona), secre (lo vigila la secretaria) o ninguno "
    "(no hay nada pendiente). Responde solo JSON: una lista de objetos "
    '{"frente","dueno","espera","quien","cita"}. «espera»: qué falta, ≤ 12 palabras. '
    "«cita»: copia literal del trozo que fija un plazo, o vacío. Nunca escribas fechas tuyas.")


def prompt_n1(deltas: list[Delta]) -> str:
    return "\n".join(d.linea() for d in deltas)


def parsear_n1(texto: str) -> list[Clasificacion]:
    """Lee la respuesta del modelo; ignora lo que no tenga forma."""
    crudo = (texto or "").strip()
    inicio, fin = crudo.find("["), crudo.rfind("]")
    if inicio < 0 or fin < inicio:
        return []
    try:
        datos = json.loads(crudo[inicio:fin + 1])
    except ValueError:
        return []
    salida = []
    for d in datos if isinstance(datos, list) else []:
        if not isinstance(d, dict) or not d.get("frente") or not d.get("dueno"):
            continue
        salida.append(Clasificacion(str(d["frente"]), str(d["dueno"]), _corto(d.get("espera"), MAX_ESPERA),
                                    _corto(d.get("quien"), 60), _corto(d.get("cita"), 120)))
    return salida


class ExtractorLLM:
    """Extractor sobre `resumir(sistema, usuario) -> texto` (p. ej.
    `aviso_t3.cliente_proxy`, que ya pide `reasoning_effort: low`)."""

    def __init__(self, resumir: Callable[[str, str], str]) -> None:
        self._resumir = resumir

    def clasificar(self, deltas: list[Delta], max_tokens_salida: int) -> list[Clasificacion]:
        return parsear_n1(self._resumir(SISTEMA_N1, prompt_n1(deltas)))


def coste_lote(deltas: list[Delta]) -> int:
    return SOBRECOSTE_N1 + sum(d.tokens() for d in deltas) if deltas else 0


def lote_n1(cola: list[Delta], presupuesto_tokens: int) -> tuple[list[Delta], list[Delta]]:
    """Qué deltas caben en el lote de esta pasada: los más recientes primero."""
    elegidos, fuera = [], []
    gastado = SOBRECOSTE_N1
    for d in sorted(cola, key=lambda d: d.momento, reverse=True):
        if gastado + d.tokens() <= presupuesto_tokens:
            elegidos.append(d)
            gastado += d.tokens()
        else:
            fuera.append(d)
    return elegidos, fuera


# --- estado -------------------------------------------------------------------


@dataclass
class Estado:
    frentes: dict[str, Frente] = field(default_factory=dict)
    cursores: dict[str, Cursor] = field(default_factory=dict)
    cola_n1: list[Delta] = field(default_factory=list)
    pasadas: int = 0
    ultima: datetime | None = None
    tokens_n1: int = 0                 # acumulado, para vigilar el coste real
    tokens_dia: dict = field(default_factory=dict)   # {"dia": "YYYY-MM-DD", "tokens": n}

    def gastado_hoy(self, ahora: datetime) -> int:
        hoy = _utc(ahora).astimezone(ZONA).date().isoformat()
        return int(self.tokens_dia.get("tokens") or 0) if self.tokens_dia.get("dia") == hoy else 0

    def gastar(self, ahora: datetime, tokens: int) -> None:
        hoy = _utc(ahora).astimezone(ZONA).date().isoformat()
        self.tokens_dia = {"dia": hoy, "tokens": self.gastado_hoy(ahora) + tokens}
        self.tokens_n1 += tokens

    def como_dict(self) -> dict:
        return {"version": 1, "pasadas": self.pasadas, "ultima": _iso(self.ultima),
                "tokens_n1": self.tokens_n1, "tokens_dia": self.tokens_dia,
                "cursores": {k: c.como_dict() for k, c in sorted(self.cursores.items())},
                "cola_n1": [d.como_dict() for d in self.cola_n1],
                "frentes": [f.como_dict() for f in sorted(self.frentes.values(), key=lambda f: f.clave)]}

    @classmethod
    def de_dict(cls, d: dict) -> "Estado":
        return cls(frentes={f["clave"]: Frente.de_dict(f) for f in d.get("frentes") or []},
                   cursores={k: Cursor.de_dict(v) for k, v in (d.get("cursores") or {}).items()},
                   cola_n1=[Delta.de_dict(x) for x in d.get("cola_n1") or []],
                   pasadas=int(d.get("pasadas") or 0), ultima=_de_iso(d.get("ultima")),
                   tokens_n1=int(d.get("tokens_n1") or 0), tokens_dia=dict(d.get("tokens_dia") or {}))


def raiz_por_defecto() -> Path:
    return Path(os.environ.get("SECRETARIA_RAIZ_ESTADO")
                or Path.home() / ".local/state/secretaria-upc")


def escribir_privado(ruta: Path, texto: str) -> None:
    """Escritura atómica en modo 600 (directorio 700 si hay que crearlo)."""
    if not ruta.parent.exists():
        ruta.parent.mkdir(parents=True, mode=_MODO_DIR)
    escribir_atomico(ruta, texto, modo=_MODO_FICHERO)


class Almacen:
    """`frentes-estado.json` (frentes, cursores y cola), `frentes.json` y
    `frentes.md` (el snapshot para leer). Bajo la raíz de estado, modo 600."""

    def __init__(self, raiz: Path | str | None = None) -> None:
        self.raiz = Path(raiz or raiz_por_defecto())

    def cargar(self) -> Estado:
        ruta = self.raiz / ESTADO
        if not ruta.exists():
            return Estado()
        return Estado.de_dict(json.loads(ruta.read_text(encoding="utf-8")))

    def guardar(self, estado: Estado, ahora: datetime, umbral: timedelta = UMBRAL_MUERTO) -> None:
        escribir_privado(self.raiz / ESTADO, json.dumps(estado.como_dict(), ensure_ascii=False, indent=1))
        escribir_privado(self.raiz / SNAPSHOT_JSON,
                         json.dumps(snapshot(estado, ahora, umbral), ensure_ascii=False, indent=1))
        escribir_privado(self.raiz / SNAPSHOT_MD, renderizar(estado, ahora, umbral=umbral))


def leer_snapshot(raiz: Path | str | None = None) -> str:
    """El hook de lectura: una sola lectura de `frentes.md`, sin red ni modelo.
    Vacío si todavía no hay ninguna pasada."""
    ruta = Path(raiz or raiz_por_defecto()) / SNAPSHOT_MD
    try:
        return ruta.read_text(encoding="utf-8")
    except FileNotFoundError:
        return ""


# --- la pasada ----------------------------------------------------------------


@dataclass
class Informe:
    nuevas: dict[str, int] = field(default_factory=dict)
    tocados: list[str] = field(default_factory=list)
    abiertos: list[str] = field(default_factory=list)
    cerrados: list[str] = field(default_factory=list)
    n0: int = 0
    n1_enviados: int = 0
    n1_pendientes: int = 0
    n1_tokens: int = 0
    llamadas_n1: int = 0
    fallos: list[str] = field(default_factory=list)

    def como_dict(self) -> dict:
        return dict(self.__dict__)


def _cerrar(frente: Frente, momento: datetime, ref: dict | None, informe: Informe) -> None:
    if frente.estado != "abierto":
        return
    frente.estado = "cerrado"
    frente.ultimo_movimiento = max(frente.ultimo_movimiento, _utc(momento))
    if ref:
        frente.refs = (frente.refs + [ref])[-MAX_REFS:]
    informe.cerrados.append(frente.clave)


def _aplicar(frentes: dict[str, Frente], s: Senal, d: Decision, confianza: str,
             informe: Informe) -> None:
    previo = frentes.get(s.frente)
    abierto = previo if previo and previo.estado == "abierto" else None
    if s.cerrado:
        if abierto:
            _cerrar(abierto, s.momento, s.ref, informe)
        return
    dueno, espera, plazo = d.dueno, d.espera, d.plazo
    if abierto and abierto.plazo and abierto.plazo.pendiente_de_aviso and s.autor == "dueno" \
            and not (plazo and plazo.pendiente_de_aviso) and _es_aviso_real(s.texto):
        # El aviso real de la persona (no un «vale, os aviso cuando acabe») arranca el reloj (caso KORA).
        plazo = abierto.plazo.anclar(s.momento, s.ref)
        dueno = "otro"
        local = _utc(s.momento).astimezone(ZONA)
        espera = _corto(f"lo acordado: {abierto.plazo.texto}; avisaste el {local:%d/%m %H:%M}", MAX_ESPERA)
    elif abierto and abierto.plazo and abierto.plazo.pendiente_de_aviso and s.autor == "dueno" \
            and not (plazo and plazo.pendiente_de_aviso) and not _es_aviso_real(s.texto):
        # la persona solo contestó o difirió: sigue pendiente de su aviso real, no se cierra ni arranca el reloj.
        dueno = "dueno"
        espera = abierto.espera
        plazo = abierto.plazo
    if dueno is None:
        if abierto:
            _cerrar(abierto, s.momento, s.ref, informe)
        return
    momento = _utc(s.momento)
    if abierto is None:
        frente = Frente(clave=s.frente, fuente=s.fuente,
                        titulo=_corto(s.titulo or s.quien or s.frente, MAX_TITULO),
                        dueno=dueno, desde=momento, ultimo_movimiento=momento, quien=s.quien,
                        contacto=s.contacto, espera=espera, url=s.url)
        frentes[s.frente] = frente
        informe.abiertos.append(s.frente)
    else:
        frente = abierto
        if frente.dueno != dueno:
            frente.desde = momento
            if dueno == "dueno" and not plazo and not (frente.plazo and frente.plazo.pendiente_de_aviso):
                frente.plazo = None    # el plazo que corría para otros no es de la persona
        frente.dueno = dueno
        frente.ultimo_movimiento = max(frente.ultimo_movimiento, momento)
        frente.espera = espera or frente.espera
        frente.titulo = _corto(s.titulo, MAX_TITULO) or frente.titulo
        frente.quien = s.quien or frente.quien
        frente.contacto = s.contacto or frente.contacto
        frente.url = s.url or frente.url
    frente.confianza = confianza
    if s.vence:
        frente.plazo = Plazo("vencimiento de la fuente", s.ref, True, _utc(s.vence),
                             solo_fecha=s.vence_solo_fecha)
    elif plazo and (plazo.plazo_confirmado or not frente.vence()):
        frente.plazo = plazo
    frente.recordar = (momento + ESPERA_OTROS
                       if dueno == "otro" and not frente.vence()
                       and not (frente.plazo and frente.plazo.pendiente_de_aviso) else None)
    if not frente.refs or frente.refs[-1] != s.ref:
        frente.refs = (frente.refs + [s.ref])[-MAX_REFS:]


def pasada(estado: Estado, adaptadores: Iterable[Adaptador], ahora: datetime,
           extractor: Extractor | None = None, presupuesto_tokens: int = PRESUPUESTO_N1,
           presupuesto_dia: int = PRESUPUESTO_DIA) -> Informe:
    """Una pasada incremental. Modifica `estado` en sitio y devuelve el informe.

    1. Lee cada fuente desde su cursor y se queda solo con lo nuevo.
    2. Nivel 0: reglas sobre cada señal, en orden temporal.
    3. Cierra lo que una fuente con `vivos()` ya no tiene.
    4. Nivel 1: la cola de ambiguos, en un solo lote dentro del presupuesto de
       la pasada y de lo que quede del diario.
    5. Avanza los cursores de las fuentes que respondieron.
    """
    informe = Informe()
    nuevas: list[Senal] = []
    respondieron: dict[str, list[Senal]] = {}
    hasta: dict[str, datetime | None] = {}
    vivos: dict[str, set[str]] = {}
    for adaptador in adaptadores:
        cursor = estado.cursores.setdefault(adaptador.nombre, Cursor())
        try:
            leidas = adaptador.novedades(cursor.momento)
            if hasattr(adaptador, "vivos"):
                vivas = adaptador.vivos()
                if vivas is not None:
                    vivos[adaptador.nombre] = set(vivas)
        except Exception as fallo:  # noqa: BLE001 — se reintenta en la siguiente pasada
            informe.fallos.append(f"{adaptador.nombre}: {type(fallo).__name__}: {_corto(fallo, 160)}")
            continue
        vistas: set[str] = set()
        propias = []
        for s in leidas:
            if s.id in vistas or not cursor.nueva(s):
                continue
            vistas.add(s.id)
            propias.append(s)
        respondieron[adaptador.nombre] = propias
        hasta[adaptador.nombre] = getattr(adaptador, "leido_hasta", None)
        informe.nuevas[adaptador.nombre] = len(propias)
        nuevas += propias

    nuevas.sort(key=lambda s: (_utc(s.momento), s.id))
    for s in nuevas:
        previo = estado.frentes.get(s.frente)
        d = decidir(s, previo if previo and previo.estado == "abierto" else None)
        if s.frente not in informe.tocados:
            informe.tocados.append(s.frente)
        if d.ambiguo:
            # Provisional mientras el Nivel 1 no lo vea: si escribió otro, la
            # pelota está en la persona; si escribió la persona, en el otro.
            provisional = "dueno" if s.autor == "otro" else "otro"
            _aplicar(estado.frentes, s, Decision(provisional, _corto(f"sin clasificar: {s.titulo}", MAX_ESPERA),
                                                 d.plazo), "baja", informe)
            estado.cola_n1 = [x for x in estado.cola_n1 if x.frente != s.frente]
            estado.cola_n1.append(Delta(s.frente, s.fuente, s.autor, _corto(s.quien, 60), _corto(s.titulo, 80),
                                        _corto(_propio(s.texto), MAX_FRAGMENTO), _utc(s.momento), s.ref))
            continue
        informe.n0 += 1
        # Una regla ya decidió: lo que esperaba en la cola para ese frente sobra.
        estado.cola_n1 = [x for x in estado.cola_n1 if x.frente != s.frente]
        _aplicar(estado.frentes, s, d, "alta", informe)

    for nombre, claves in vivos.items():
        for f in estado.frentes.values():
            if f.fuente == nombre and f.estado == "abierto" and f.clave not in claves:
                _cerrar(f, ahora, None, informe)

    restante = max(0, presupuesto_dia - estado.gastado_hoy(ahora))
    _nivel1(estado, extractor, min(presupuesto_tokens, restante), ahora, informe)

    for nombre, senales in respondieron.items():
        estado.cursores[nombre].avanzar(senales, hasta.get(nombre))
    estado.pasadas += 1
    estado.ultima = _utc(ahora)
    return informe


def _nivel1(estado: Estado, extractor: Extractor | None, presupuesto: int, ahora: datetime,
            informe: Informe) -> None:
    vigentes = []
    for d in estado.cola_n1:
        f = estado.frentes.get(d.frente)
        if f and f.estado == "abierto" and f.confianza == "baja" and ahora - d.momento <= CADUCIDAD_COLA:
            vigentes.append(d)
    estado.cola_n1 = sorted(vigentes, key=lambda d: d.momento)[-MAX_COLA_N1:]
    informe.n1_pendientes = len(estado.cola_n1)
    if extractor is None or not estado.cola_n1:
        return
    elegidos, fuera = lote_n1(estado.cola_n1, presupuesto)
    if not elegidos:
        return
    informe.n1_enviados = len(elegidos)
    informe.n1_tokens = coste_lote(elegidos)
    informe.llamadas_n1 = 1
    estado.gastar(ahora, informe.n1_tokens)
    try:
        respuestas = extractor.clasificar(elegidos, SALIDA_N1_POR_DELTA * len(elegidos))
    except Exception as fallo:  # noqa: BLE001 — se quedan en la cola, en provisional
        informe.fallos.append(f"nivel1: {type(fallo).__name__}")
        return
    por_frente = {d.frente: d for d in elegidos}
    resueltos: set[str] = set()
    for r in respuestas or []:
        delta = por_frente.get(r.frente)          # el modelo no inventa frentes
        frente = estado.frentes.get(r.frente)
        if delta is None or frente is None or r.dueno not in DUENOS + ("ninguno",):
            continue
        resueltos.add(r.frente)
        if r.dueno == "ninguno":
            _cerrar(frente, delta.momento, None, informe)
            continue
        plazo = None
        # La cita tiene que estar literalmente en el fragmento; la fecha sale
        # de las reglas sobre la marca temporal real del mensaje.
        if r.cita and plano(r.cita) in plano(delta.fragmento):
            plazo = extraer_plazo(r.cita, delta.momento, delta.ref)
        if frente.dueno != r.dueno:
            frente.desde = delta.momento
        frente.dueno = r.dueno
        frente.espera = r.espera or frente.espera
        frente.quien = r.quien or frente.quien
        if plazo:
            frente.plazo = plazo
        frente.recordar = (delta.momento + ESPERA_OTROS
                           if r.dueno == "otro" and not frente.vence() else None)
        frente.confianza = "media"
    estado.cola_n1 = [d for d in estado.cola_n1 if d.frente not in resueltos]
    informe.n1_pendientes = len(estado.cola_n1)


# --- normalizadores de las fuentes (puros) ------------------------------------


_AUTOMATICO = re.compile(
    r"mailer-daemon|postmaster|no-?reply|notifications?@|delivery status notification|"
    r"undeliver|respuesta autom[aá]tica|automatic reply|out of (the )?office|fuera de (la )?oficina",
    re.I)
_CATEGORIAS_RUIDO = {"CATEGORY_PROMOTIONS", "CATEGORY_SOCIAL", "CATEGORY_UPDATES", "CATEGORY_FORUMS", "SPAM"}


def _instante(crudo) -> datetime | None:
    if not crudo:
        return None
    try:
        if str(crudo).isdigit():
            return datetime.fromtimestamp(int(crudo) / 1000, timezone.utc)
        return _de_iso(str(crudo))
    except (TypeError, ValueError, OverflowError):
        return None


def _nombre(remitente: str) -> tuple[str, str]:
    """«Ana Pérez <ana@x.com>» → («Ana Pérez», «ana@x.com»)."""
    texto = str(remitente or "").strip()
    m = re.match(r'^\s*"?([^"<]*)"?\s*<([^>]+)>', texto)
    if m:
        return _corto(m[1], 60) or m[2].split("@")[0], m[2].strip().lower()
    return (texto.split("@")[0] if "@" in texto else texto)[:60], texto.lower() if "@" in texto else ""


def _texto_correo(m: dict) -> str:
    """`messageText` (Composio con `verbose: True`) o, si falta, el extracto."""
    preview = m.get("preview")
    return str(m.get("messageText") or (preview.get("body") if isinstance(preview, dict) else "") or "")


def senal_de_correo(m: dict, cuenta: str) -> Senal | None:
    """Un mensaje de `GMAIL_FETCH_EMAILS` (Composio). None si es ruido
    (borrador, automático, promociones) o no tiene fecha."""
    etiquetas = {str(e) for e in (m.get("labelIds") or [])}
    cuando = _instante(m.get("messageTimestamp") or m.get("internalDate"))
    hilo = str(m.get("threadId") or "")
    if not cuando or not hilo or "DRAFT" in etiquetas or etiquetas & _CATEGORIAS_RUIDO:
        return None
    if _AUTOMATICO.search(f"{m.get('sender') or ''} {m.get('subject') or ''}"):
        return None
    de_dueno = "SENT" in etiquetas
    nombre, correo = _nombre(m.get("to") if de_dueno else m.get("sender"))
    return Senal(fuente="correo", id=f"{cuenta}:{m.get('messageId') or hilo + ':' + str(cuando.timestamp())}",
                 frente=f"correo:{cuenta}:{hilo}", momento=cuando, autor="dueno" if de_dueno else "otro",
                 titulo=_corto(m.get("subject") or "(sin asunto)", MAX_TITULO),
                 texto=_texto_correo(m), quien=nombre, contacto=correo)


def senal_de_whatsapp(fila: dict) -> Senal | None:
    """Una fila de `messages` de mcp-whatsapp: `id`, `chat`, `remitente`,
    `texto`, `cuando` (datetime), `de_dueno`, `nombre_chat`. Los grupos no abren
    frentes por defecto: demasiado ruido para tan poca señal."""
    cuando = fila.get("cuando")
    chat = str(fila.get("chat") or "")
    if not isinstance(cuando, datetime) or not chat or chat.endswith("@g.us"):
        return None
    return Senal(fuente="whatsapp", id=f"wa:{fila.get('id')}", frente=f"whatsapp:{chat}", momento=cuando,
                 autor="dueno" if fila.get("de_dueno") else "otro",
                 titulo=_corto(fila.get("nombre_chat") or chat.split("@")[0], MAX_TITULO),
                 texto=str(fila.get("texto") or ""), quien=_corto(fila.get("nombre_chat") or "", 60),
                 contacto=chat.split("@")[0])


def _vence_todoist(due: dict | None) -> tuple[datetime | None, bool]:
    if not isinstance(due, dict):
        return None, False
    crudo = due.get("datetime") or due.get("date")
    if not crudo:
        return None, False
    crudo = str(crudo)
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", crudo):
        return datetime.combine(date.fromisoformat(crudo), time(23, 59), ZONA), True
    momento = datetime.fromisoformat(crudo.replace("Z", "+00:00"))
    return (momento if momento.tzinfo else momento.replace(tzinfo=ZONA)), False


def senal_de_todoist(t: dict) -> Senal | None:
    """Una tarea cruda de Todoist (`TODOIST_GET_ALL_TASKS`). Le toca a la persona; el
    vencimiento sale de `due` (confirmado por la fuente). Sin una fecha de
    creación o cambio no se sabe desde cuándo: no se inventa y se ignora."""
    if not isinstance(t, dict) or not t.get("id"):
        return None
    cambio = _instante(t.get("updated_at") or t.get("added_at") or t.get("created_at"))
    if cambio is None:
        return None
    vence, solo = _vence_todoist(t.get("due"))
    completada = bool(t.get("is_completed") or t.get("checked") or t.get("completed_at"))
    contenido = _corto(t.get("content"), MAX_TITULO)
    return Senal(fuente="todoist", id=f"todoist:{t['id']}:{_iso(cambio)}", frente=f"todoist:{t['id']}",
                 momento=cambio, autor="dueno", titulo=contenido, dueno="dueno",
                 espera=_corto(f"tarea: {contenido}", MAX_ESPERA), vence=vence, vence_solo_fecha=solo,
                 cerrado=completada, url=str(t.get("url") or ""))


def senal_de_evento(e: dict, ahora: datetime) -> Senal | None:
    """Un evento crudo de Google Calendar (con `attendees`, `organizer`,
    `updated`). Un evento solo es frente si alguien debe responder:

    - la persona tiene la invitación sin contestar (`needsAction`) → le toca a él,
      con fecha (el inicio del evento).
    - la persona organiza y hay invitados sin contestar → en manos de otros.
    - Contestada, cancelada o ya pasada → cierra el frente si lo había."""
    if not isinstance(e, dict) or not e.get("id"):
        return None
    cambio = _instante(e.get("updated"))
    inicio_crudo = (e.get("start") or {}).get("dateTime") or (e.get("start") or {}).get("date")
    if cambio is None or not inicio_crudo:
        return None
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(inicio_crudo)):
        inicio, solo = datetime.combine(date.fromisoformat(inicio_crudo), time(0, 0), ZONA), True
    else:
        inicio, solo = _de_iso(inicio_crudo), False
    titulo = _corto(e.get("summary") or "(evento sin título)", MAX_TITULO)
    base = dict(fuente="calendar", id=f"cal:{e['id']}:{_iso(cambio)}", frente=f"calendar:{e['id']}",
                momento=cambio, titulo=titulo, url=str(e.get("htmlLink") or ""))
    asistentes = [a for a in e.get("attendees") or [] if isinstance(a, dict)]
    yo = next((a for a in asistentes if a.get("self")), None)
    organizo = bool((e.get("organizer") or {}).get("self"))
    if e.get("status") == "cancelled" or inicio <= ahora:
        return Senal(autor="otro", cerrado=True, **base)
    if yo and yo.get("responseStatus") == "needsAction" and not organizo:
        organizador = _corto((e.get("organizer") or {}).get("displayName")
                             or (e.get("organizer") or {}).get("email") or "", 60)
        return Senal(autor="otro", dueno="dueno", espera="contestar a la invitación", quien=organizador,
                     vence=inicio, vence_solo_fecha=solo, **base)
    sin_contestar = [a for a in asistentes if not a.get("self") and a.get("responseStatus") == "needsAction"]
    if organizo and sin_contestar:
        nombres = ", ".join(_corto(a.get("displayName") or a.get("email") or "", 40) for a in sin_contestar[:3])
        return Senal(autor="dueno", dueno="otro", espera=f"que confirmen asistencia: {nombres}",
                     quien=nombres, vence=inicio, vence_solo_fecha=solo, **base)
    return Senal(autor="dueno", cerrado=True, **base)


def senales_de_lazos(lazos: Iterable) -> list[Senal]:
    """Los lazos abiertos de `lazos.sqlite3` como señales.

    `manual` → `secre` («la espero yo y te aviso»), con su `vence_en` (lo pidió
    la persona); `correo` → `otro` en el mismo frente que el hilo de correo; `pr` con
    CI en rojo o cambios pedidos → `dueno`; sin review → `otro`. De un lazo de
    correo solo se copia el vencimiento si viene de un plazo escrito
    (`plazo_confirmado` en su contexto); la espera por defecto de correos y PRs
    no es un plazo."""
    salida = []
    for l in lazos:
        if getattr(l, "estado", "abierto") != "abierto":
            continue
        ctx = getattr(l, "contexto", {}) or {}
        vence = None
        if l.tipo == "manual":
            dueno, espera, frente = "secre", f"la sigo yo: {l.titulo}", f"lazo:manual:{l.clave}"
            vence = l.vence_en
        elif l.tipo == "correo":
            dueno, frente = "otro", f"correo:{ctx.get('cuenta')}:{ctx.get('hilo')}"
            espera = f"respuesta de {ctx.get('para') or 'la otra parte'}"
            if ctx.get("plazo_confirmado") is True:
                vence = l.vence_en       # el plazo escrito en el correo, no la espera por defecto
        else:
            parado_por_dueno = any(m in (l.detalle or "") for m in ("CI en rojo", "cambios pedidos"))
            dueno, frente = ("dueno" if parado_por_dueno else "otro"), f"lazo:pr:{l.clave}"
            espera = l.detalle or "review"
        salida.append(Senal(fuente="lazos", id=f"lazo:{l.id}", frente=frente, momento=l.creado,
                            autor="secre", titulo=l.titulo, quien=_corto(ctx.get("para") or "", 60),
                            vence=vence, dueno=dueno, espera=_corto(espera, MAX_ESPERA),
                            url=str(ctx.get("url") or "")))
    return salida


class AdaptadorLazos:
    """Lazos abiertos como fuente (sin red). `vivos()` cierra los frentes de
    lazos que ya no están abiertos."""

    nombre = "lazos"

    def __init__(self, listar: Callable[[], Iterable]) -> None:
        self._listar = listar
        self._ultimas: list[Senal] | None = None

    def novedades(self, desde: datetime | None) -> list[Senal]:
        self._ultimas = senales_de_lazos(self._listar())
        return self._ultimas

    def vivos(self) -> set[str] | None:
        if self._ultimas is None:
            return None
        return {s.frente for s in self._ultimas}


# --- snapshot y render --------------------------------------------------------


def _orden(cubo: str, f: Frente):
    if cubo == "tu_con_fecha":
        return (f.vence(), f.clave)
    if cubo == "otros":
        return (f.vence() or f.recordar or f.desde + ESPERA_OTROS, f.clave)
    return (f.desde, f.clave)


def agrupar(estado: Estado, ahora: datetime, umbral: timedelta = UMBRAL_MUERTO) -> dict[str, list[Frente]]:
    """Los cuatro cubos y `limpieza`. Cada frente abierto cae en uno solo."""
    grupos: dict[str, list[Frente]] = {c: [] for c in CUBOS + ("limpieza",)}
    for f in estado.frentes.values():
        if f.estado != "abierto":
            continue
        grupos["limpieza" if f.muerto(ahora, umbral) else f.cubo()].append(f)
    for c in CUBOS:
        grupos[c].sort(key=lambda f, c=c: _orden(c, f))
    grupos["limpieza"].sort(key=lambda f: f.ultimo_movimiento)
    return grupos


def _proponer_recordatorio(f: Frente, ahora: datetime) -> bool:
    cuando = f.vence() or f.recordar
    return f.dueno == "otro" and cuando is not None and cuando <= ahora


def snapshot(estado: Estado, ahora: datetime, umbral: timedelta = UMBRAL_MUERTO) -> dict:
    grupos = agrupar(estado, ahora, umbral)
    salida = {"generado": _iso(ahora), "umbral_muerto_dias": umbral.days,
              "cursores": {k: c.como_dict()["momento"] for k, c in sorted(estado.cursores.items())},
              "pendientes_n1": len(estado.cola_n1)}
    for nombre, lista in grupos.items():
        filas = []
        for f in lista:
            d = f.como_dict()
            if _proponer_recordatorio(f, ahora):
                d["proponer_recordatorio"] = True
            if nombre == "limpieza":
                d["pregunta"] = "¿la dejamos morir o la retomamos?"
            filas.append(d)
        salida[nombre] = filas
    return salida


_TITULOS = {"tu_con_fecha": "Pendiente de la persona, con fecha:",
            "tu_sin_fecha": "Pendiente de la persona, sin fecha:",
            "otros": "En manos de otros:",
            "secre": "Lo sigo yo:",
            "limpieza": "¿Lo dejamos morir o lo retomamos?"}
# Enteros: el modelo copia lo que ve, y la persona no quiere «el lun» (2026-12-07).
_NOMBRES_DIA = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")


def _dia(m: datetime | None, solo_fecha: bool = False) -> str:
    if not m:
        return ""
    local = m.astimezone(ZONA)
    base = f"{_NOMBRES_DIA[local.weekday()]} {local.day}/{local.month}"
    return base if solo_fecha else f"{base} a las {local:%H:%M}"


def _linea(cubo: str, f: Frente, ahora: datetime) -> str:
    titulo = _corto(f.titulo, 60)
    if cubo == "tu_con_fecha":
        verbo = "venció" if f.vence() <= ahora else "vence"
        return f"- {titulo}: {verbo} el {_dia(f.vence(), f.plazo.solo_fecha)}."
    if cubo == "tu_sin_fecha":
        extra = f". {f.plazo.texto} desde tu aviso" if f.plazo and f.plazo.pendiente_de_aviso else ""
        return f"- {titulo} (desde el {_dia(f.desde, True)}){extra}"
    if cubo == "otros":
        verbo = "Venció" if f.vence() and f.vence() <= ahora else "Vence"
        extra = f". {verbo} el {_dia(f.vence(), f.plazo.solo_fecha)}" if f.vence() else ""
        if _proponer_recordatorio(f, ahora):
            extra += ". ¿Se lo recuerdo?"
        return f"- {titulo}: {_corto(f.quien, 40) or 'otros'} desde el {_dia(f.desde, True)}{extra}"
    if cubo == "secre":
        extra = f", hasta el {_dia(f.vence(), f.plazo.solo_fecha)}" if f.vence() else ""
        return f"- {titulo}{extra}"
    return f"- {titulo}: parado desde {_dia(f.ultimo_movimiento, True)}"


def renderizar(estado: Estado, ahora: datetime, max_tokens: int = TOKENS_SNAPSHOT,
               umbral: timedelta = UMBRAL_MUERTO) -> str:
    """El snapshot compacto para el buenos días o «¿qué tengo abierto?».
    Si no cabe en `max_tokens`, recorta cada cubo con «+N más», empezando
    por lo menos urgente."""
    grupos = agrupar(estado, ahora, umbral)
    cabecera = f"Lo que tiene abierto la persona a {_dia(ahora)} (hora de Madrid)."
    if not any(grupos.values()):
        return cabecera + "\nNada abierto.\n"
    orden = ("tu_con_fecha", "tu_sin_fecha", "otros", "secre", "limpieza")
    lineas = {c: [_linea(c, f, ahora) for f in grupos[c]] for c in orden}
    cupo = {c: len(lineas[c]) for c in orden}

    def montar() -> str:
        partes = [cabecera]
        for c in orden:
            if lineas[c]:
                partes.append(_TITULOS[c])
                partes += lineas[c][:cupo[c]]
                if len(lineas[c]) > cupo[c]:
                    partes.append(f"- +{len(lineas[c]) - cupo[c]} más")
        return "\n".join(partes) + "\n"

    texto = montar()
    for c in ("limpieza", "secre", "tu_sin_fecha", "otros", "tu_con_fecha"):
        while estimar_tokens(texto) > max_tokens and cupo[c] > 1:
            cupo[c] -= 1
            texto = montar()
    return texto
