"""¿Parece mal transcrita una nota de voz? (decisión de la persona, 2026-11-18)

Las notas de voz las transcribe Parakeet (`stt` del perfil), que solo
devuelve texto: no hay dato de confianza. Así que se mira el propio texto:

- **muy corta**: menos de `MINIMO_PALABRAS` palabras;
- **palabras repetidas**: la misma palabra tres veces seguidas;
- **palabras raras**: secuencias de consonantes imposibles en español,
  catalán o inglés, o letras de otro alfabeto;
- **palabras partidas**: tres trozos de una a tres letras que no son palabras
  cortas de verdad entre cuatro palabras seguidas («com prar le che»): así
  parte Parakeet lo que no reconoce.

Si parece dudosa, el plugin le añade al turno `contexto(...)`: si lo que pide
es una acción, la secre repite lo entendido y pide confirmación antes de
actuar. La regla también está en el system prompt del perfil, para cuando no
salte este detector. Sin Hermes dentro: el plugin solo adapta.
"""

from __future__ import annotations

import re
import unicodedata

MINIMO_PALABRAS = 4

# Hermes manda el transcrito como una línea entre comillas por nota de voz
# (`gateway/run.py`, `_enrich_message_with_transcription`).
_LINEA_CITADA = re.compile(r'^"(.*)"$')
_PALABRA = re.compile(r"[^\W\d_]+(?:['’-][^\W\d_]+)*", re.UNICODE)
_URL_O_CORREO = re.compile(r"\S+@\S+|\S+\.(?:com|es|edu|org|net|cat|io|dev)\S*|https?://\S+", re.I)
_CONSONANTES = re.compile(r"[bcdfghjklmnñpqrstvwxzç]{5,}", re.I)
_LATINAS = set("abcdefghijklmnopqrstuvwxyzñçàèéíïòóúüáâêôûœæ")
TROZOS_PARA_DUDAR = 3  # en una ventana de VENTANA_TROZOS palabras seguidas
VENTANA_TROZOS = 4
_TOKEN = re.compile(r"\w+(?:['’-]\w+)*", re.UNICODE)
# Palabras de una a tres letras que existen (español, catalán, inglés, y lo que
# la persona dice a menudo): lo demás de ese tamaño es un trozo de palabra.
_CORTAS = set("""
a al ah ay e o u y ya yo tu tú te ti me mi mí se sé si sí le lo la las los les el él en es
un una uno de del da dé di dio du no ni ha he han hay has iba ir id va vas van voy ves ver
vi vio fue fui son soy sea que qué con sin por pan mar sol sal mes día dos tres seis diez
mil hoy ok vale bien mal muy más mas tan tal mío tuyo suyo eso esa ese esto ésa ése su sus
nos os vos usted ud uds pm am h min seg km kg uni sbc xc mml ia ai ml api app pdf
pc tv wifi bus tren casa algo nada cada todo toda tras ante bajo luz voz vez fin red web
mail gym leo lee ves dar dad doy das den mes año ahí ahi ten veo ida oye pon dan dé tal
mac tvd opc opt pus mp ios api sql git ssh vpn gpt llm url dni ese iva cv tfg tfm
all for now see how low new top yes not but can get set run off
i amb per els les un una del al pel als és ho hi em et ens us
the of to and in is it on at by be we he an or as my me up do go so if no
""".split())

# Una nota corta que solo dice sí o no contesta a un «¿lo hago?».
_RESPUESTAS = {"sí", "si", "no", "vale", "ok", "okay", "venga", "dale", "claro", "perfecto",
               "hazlo", "adelante", "genial", "correcto", "exacto", "nop", "nope", "nada", "gracias"}

_VERBOS_DE_ACCION = (
    "manda", "mándale", "mándame", "envía", "envia", "enviale", "envíale", "escribe", "escríbele",
    "contesta", "responde", "borra", "elimina", "quita", "cancela", "apunta", "añade", "anade",
    "crea", "pon", "ponme", "agenda", "programa", "mueve", "cambia", "reserva", "compra", "paga",
    "invita", "sube", "lanza", "archiva", "marca", "acepta", "rechaza", "confirma", "recuérdame",
    "recuerdame", "avísame", "avisame", "llama", "descarga", "guarda", "olvida",
)


def transcrito(mensaje: str) -> str | None:
    """El texto de las notas de voz de un mensaje de Hermes, o None si no lo es."""
    lineas = [l.strip() for l in (mensaje or "").split("\n\n") if l.strip()]
    citadas = [_LINEA_CITADA.match(l) for l in lineas]
    if not lineas or not all(citadas):
        return None
    return " ".join(m.group(1).strip() for m in citadas if m).strip() or None


def motivos_de_duda(texto: str) -> list[str]:
    limpio = _URL_O_CORREO.sub(" ", texto or "")
    palabras = _PALABRA.findall(limpio)
    motivos = []
    if len(palabras) < MINIMO_PALABRAS and not all(p.lower() in _RESPUESTAS for p in palabras):
        motivos.append("muy corta")
    minusculas = [p.lower() for p in palabras]
    if any(minusculas[i] == minusculas[i + 1] == minusculas[i + 2]
           for i in range(len(minusculas) - 2)):
        motivos.append("palabras repetidas")
    if any(_rara(p) for p in palabras):
        motivos.append("palabras raras")
    tokens = [t.lower() for t in _TOKEN.findall(limpio)]
    trozo = [len(t) <= 3 and not any(c.isdigit() for c in t) and t not in _CORTAS for t in tokens]
    if any(sum(trozo[i:i + VENTANA_TROZOS]) >= TROZOS_PARA_DUDAR
           for i in range(max(1, len(trozo) - VENTANA_TROZOS + 1))):
        motivos.append("palabras partidas")
    return motivos


def parece_accion(texto: str) -> bool:
    """¿Pide hacer algo (mandar, borrar, apuntar…) en vez de preguntar?"""
    palabras = [p.lower() for p in _PALABRA.findall(texto or "")]
    return any(p in _VERBOS_DE_ACCION for p in palabras[:6])


def contexto(mensaje: str) -> str | None:
    """Lo que se le añade al turno si la nota de voz parece mal transcrita."""
    texto = transcrito(mensaje)
    if texto is None:
        return None
    motivos = motivos_de_duda(texto)
    if not motivos:
        return None
    return (
        "[Nota de la secre: este mensaje es una nota de voz transcrita automáticamente y "
        f"la transcripción parece dudosa ({', '.join(motivos)}). Si pide una acción "
        "(mandar, borrar, apuntar, mover, lanzar, comprar…), no la hagas todavía: repite en "
        "una línea lo que has entendido y pide confirmación («¿lo hago?»). Si solo es una "
        "pregunta, contesta normal y di qué has entendido si no está claro.]"
    )


def _rara(palabra: str) -> bool:
    base = "".join(c for c in unicodedata.normalize("NFC", palabra.lower()) if c.isalpha())
    if any(c not in _LATINAS for c in base):
        return True
    return bool(_CONSONANTES.search(base))
