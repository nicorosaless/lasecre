"""El repartidor único: qué le llega a la persona, por dónde y cómo (plan-secre-bark).

Decidido con la persona el 2026-11-24 (`docs/plan-secre-bark/plan.md`), en lugar de
las cuatro generaciones de reglas que había aquí (temas, tope, resúmenes,
tarjetas en el chat):

1. **Telegram es para hablar.** Solo van ahí la conversación, las tarjetas
   `necesito` con botones (`Repartidor.tarjeta`: aprobaciones de la secre,
   preguntas de hilos de T3) y el buenos días
   (`Repartidor.buenos_dias`). Una `necesito` sin respuesta en 20 minutos se
   recuerda por Bark (`Repartidor.recordar`).
2. **Todo lo demás es un evento** (`lasecre.eventos.Evento`) y va a Bark
   (`Repartidor.emitir`), cifrado (`lasecre.bark`). El productor nunca
   elige canal ni nivel. El repartidor decide:

   - el **nivel** por la tabla del grupo (`nivel`) y la urgencia, o por lo
     que la persona eligió para el grupo en la app (`[niveles]`, `solo_app` no
     notifica); de noche (23:00 a 08:00 o `[silencio]`) todo `passive` salvo
     lo `critica`, el correo personal urgente y un login que nadie esperaba;
   - el **`id`** estable de la clave (`bark.id_de`): lo repetido (misma clave
     o un texto casi igual en 24 h, `eventos.Libro`) edita la misma
     notificación con «×N» y en `passive`; `resuelto` la borra (`delete`);
   - las **reglas** que la persona dicta hablando (`lasecre.reglas_avisos`):
     silenciar, bajar a `passive`, subir a `timeSensitive`;
   - los **códigos** (punto 7): si un agente los espera (`lasecre.esperas`)
     no se mandan; si no, van a Bark `correo` con `copy`, `ttl=900` e
     `isArchive=0`. Nunca se guardan: ni en `eventos.sqlite3`, ni en la
     sesión de Hermes, ni en un log;
   - **sin clave de cifrado**, lo sensible (correo, códigos, logins) va por
     Telegram en texto llano, por la Bot API y sin espejo en la sesión, como
     antes; lo demás se queda apuntado y no sale (punto 6);
   - **si Bark falla**, solo lo urgente cae a Telegram; lo demás se marca y
     se reintenta (`Repartidor.reintentar`, cada pasada del timer de hilos).

3. **Sin tope diario, sin resúmenes de 13:00 y 20:00, sin cola**: el
   historial de Bark por grupos es el resumen.

Aquí también viven las piezas que comparten los productores: `en_silencio`,
`sin_codigos`, `clasificar` (las líneas marcadas del cron del correo) y
`anotar_fallo` (un cron que falla es un evento `ci`).

Sin Hermes: Telegram (`CanalBot`), Bark, el espejo en la sesión y el reloj
entran inyectados; los tests pasan dobles.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import subprocess
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from enum import Enum
from pathlib import Path
from typing import TYPE_CHECKING, Callable, Protocol
from zoneinfo import ZoneInfo

from lasecre.util.fs import cerrojo, escribir_atomico
from lasecre.instancia import zona_local

if TYPE_CHECKING:
    from lasecre.eventos import Evento, Fila
    from lasecre.tarjetas import Tarjeta

ZONA = zona_local()
HORA_SILENCIO = 23
HORA_DESPERTAR = 8

FICHERO_AJUSTES = "avisos.toml"
FICHERO_BUENOS_DIAS = "resumen-anterior.json"
FICHERO_RECORDADOS = "necesito-recordados.json"
# Una tarjeta `necesito` sin respuesta en este rato se recuerda por Bark.
RECORDAR_TRAS = timedelta(minutes=20)
# Lo que no salió por Bark se reintenta durante este rato; después se deja.
REINTENTAR_DURANTE = timedelta(hours=6)

PASIVO, ACTIVO, URGENTE = "passive", "active", "timeSensitive"
# Segundos entre las burbujas de una respuesta en Telegram (`Ajustes.rafaga`).
PAUSA_RAFAGA = 1.5
PAUSA_MAXIMA = 3.0

Reloj = Callable[[], datetime]
# `reflejo(chat, hilo, texto)`: deja una nota en la sesión de la conversación.
Reflejo = Callable[[str, "int | str | None", str], bool]


def en_silencio(ahora: datetime, inicio: int = HORA_SILENCIO, fin: int = HORA_DESPERTAR,
                activo: bool = True) -> bool:
    """¿Es de noche (por defecto 23:00-08:00 en Madrid)? La ventana cruza la
    medianoche si `inicio > fin`; con `inicio == fin` o `activo` falso, nunca."""
    if not activo or inicio == fin:
        return False
    hora = ahora.astimezone(ZONA).hour
    if inicio > fin:
        return hora >= inicio or hora < fin
    return inicio <= hora < fin


# --- niveles por grupo (pantalla de Ajustes de la app) -----------------------------

NIVELES = ("auto", "urgente", "normal", "silencioso", "solo_app")
# Los grupos de `eventos.GRUPOS` en el orden en que los enseña la app.
ORDEN_GRUPOS = ("correo", "cuentas", "agenda", "equnovo", "ci", "t3", "caja")
_IMPORTANTE = "Solo suena si esperar cuesta algo; lo urgente atraviesa No molestar"
_CRITICO = "Solo suena si esperar cuesta algo; solo lo crítico atraviesa No molestar"
_HILOS = "Sin sonar salvo que esperar cuesta algo (atascado o roto)"
# Qué hace «auto» en cada grupo (la tabla de `nivel`), para la app.
AUTO: dict[str, str] = {"correo": _IMPORTANTE, "cuentas": _IMPORTANTE, "agenda": _IMPORTANTE,
                        "equnovo": _IMPORTANTE, "ci": _CRITICO, "t3": _HILOS, "caja": _CRITICO}
NOMBRES_NIVEL: dict[str, tuple[str, str]] = {
    "auto": ("Automático", "Solo suena si esperar cuesta algo: dinero, seguridad o un plazo"),
    "urgente": ("Urgente", "Atraviesa No molestar"),
    "normal": ("Normal", "Suena; solo lo importante atraviesa No molestar"),
    "silencioso": ("Silencioso", "Solo al centro de notificaciones, sin sonar"),
    "solo_app": ("Solo en la app", "Sin notificación; queda en la app"),
}


class AjustesInvalidos(ValueError):
    """Un cambio de ajustes que no se puede guardar (el mensaje va a la app)."""


# --- códigos ------------------------------------------------------------------------

# Seis a ocho cifras seguidas son un código casi siempre; de cuatro a ocho, si
# la línea habla de códigos. Un importe o un año sin esa palabra se quedan, y
# sin esa palabra las cifras pegadas a letras o «_» (SEE123456, informe_123456)
# son una referencia, no un código; «G-123456» sí se tacha.
_CODIGO_LARGO = re.compile(r"(?<!\w)\d{6,8}(?!\w)")
_CODIGO_CORTO = re.compile(r"(?<!\d)\d{4,8}(?!\d)")
HABLA_DE_CODIGOS = re.compile(
    r"c[óo]digo|\bcodi\b|code|verificaci|verification|2fa|otp|pin\b|contraseña|password|"
    r"passcode|one[- ]time|un sol [úu]s|un solo uso|clave de (firma|acceso|operaci)|"
    r"clau d.acc[ée]s|clau de signatura|\btoken\b", re.I)
# Cerrado al fallo (La persona, 2026-12-07): si el texto no habla de códigos, un
# número largo solo se libera si es algo que se reconoce: un proceso, un aviso
# de una web o un número dentro de una URL sin parámetros de secreto.
_NO_ES_CODIGO_ANTES = re.compile(r"(?:\bproceso|\bpid|\baviso)\s*[:#]?\s*$", re.I)
_URL = re.compile(r"https?://\S+")
_URL_SECRETA = re.compile(r"[?&#](?:code|otp|token|pin|key|auth|secret|password|pass)\w*=", re.I)


def sin_codigos(texto: str) -> str:
    """El texto con los códigos tachados: lo que puede ir a disco o a un log."""
    texto = texto or ""
    if HABLA_DE_CODIGOS.search(texto):
        return _CODIGO_CORTO.sub("(código omitido)", texto)
    urls_limpias = [m.span() for m in _URL.finditer(texto) if not _URL_SECRETA.search(m.group(0))]

    def tachar(m: re.Match) -> str:
        if any(a <= m.start() < z for a, z in urls_limpias):
            return m.group(0)
        if _NO_ES_CODIGO_ANTES.search(texto[max(0, m.start() - 12):m.start()]):
            return m.group(0)
        return "(código omitido)"

    return _CODIGO_LARGO.sub(tachar, texto)


def codigo_de(texto: str) -> str | None:
    """El código de un aviso que lo trae («… es 88418944»), o None."""
    from lasecre.datos import lleva_codigo_de_verificacion

    if not lleva_codigo_de_verificacion(texto or ""):
        return None
    encontrado = _CODIGO_CORTO.search(texto)
    if encontrado:
        return encontrado.group(0)
    ficha = re.search(r"(?<![\w-])(?=[A-Za-z0-9]*\d)(?=[A-Za-z0-9]*[A-Za-z])[A-Za-z0-9]{4,10}(?![\w-])",
                      texto)
    return ficha.group(0) if ficha else None


# --- ajustes --------------------------------------------------------------------


def ruta_ajustes() -> Path:
    """`$SECRETARIA_AVISOS_TOML` o `avisos.toml` en la config de la instancia
    (`~/.config/<perfil>`; `secretaria-upc` sin `SECRE_PERFIL`)."""
    propia = os.environ.get("SECRETARIA_AVISOS_TOML")
    if propia:
        return Path(propia)
    from lasecre.bark import casa
    from lasecre.rutas import raiz_config_instancia

    return raiz_config_instancia(casa()) / FICHERO_AJUSTES


@dataclass(frozen=True)
class Ajustes:
    """`avisos.toml` de la caja. `chat`: el chat privado de la conversación
    (vacío: el de casa del `.env` del perfil). `siguientes`: los botones de
    siguiente paso (fase 6). `aprobar_con_botones`: las aprobaciones como
    tarjeta (fase 5). Las claves de antes (`un_chat`, `dedupe`,
    `tarjeta_viva`, `panel` y, desde el paso 3 del plan de reducción,
    `casos_auto` y `propuestas`) se ignoran: ya no hay temas ni tarjetas de
    aviso en el chat ni casos automáticos. `app_iphone`: el esquema de la app de
    avisos (`ios/Avisos`, «secreavisos»); con él, tocar un aviso de Bark abre
    la app en vez de la página.

    `canal` (`bark`, `ambos` o `app`), la tabla `[canales]` (lo mismo por
    grupo) y `agrupar` (`todo` o `grupo`) eligen por dónde salen los avisos
    (`lasecre.canales.CanalEnrutado`, contrato en
    `docs/plan-avisos-app/contrato-apns.md`). Un valor que no sea uno de
    esos, como el `canal` de los temas de antes, vale `bark`: lo de siempre.

    `[niveles]` (grupo → uno de `NIVELES`; solo se guardan los que no son
    `auto`) y `[silencio]` (`activo`, `inicio`, `fin`: la noche) los cambia
    la pantalla de Ajustes de la app (`guardar_ajustes`). Sin ellos, cada
    grupo va en `auto`: solo suena lo que cuesta esperar (`cuesta_esperar`).

    `rafaga` (2026-12-04, estilo Instinct): la respuesta de la conversación
    sale en Telegram en 1 a 4 burbujas (`lasecre.rafagas`), con
    `rafaga_pausa` segundos entre ellas (0 a 3; por defecto 1,5). `false`: un
    solo mensaje, como antes."""

    chat: str = ""
    app_iphone: str = ""
    siguientes: bool = True
    aprobar_con_botones: bool = True
    canal: str = "bark"
    canales: tuple[tuple[str, str], ...] = ()
    agrupar: str = "todo"
    niveles: tuple[tuple[str, str], ...] = ()
    silencio_activo: bool = True
    silencio_inicio: int = HORA_SILENCIO
    silencio_fin: int = HORA_DESPERTAR
    rafaga: bool = True
    rafaga_pausa: float = PAUSA_RAFAGA

    @property
    def usa_app(self) -> bool:
        """¿Pide `avisos.toml` la app para algún grupo?"""
        return self.canal != "bark" or any(modo != "bark" for _, modo in self.canales)

    def nivel_de(self, grupo: str) -> str:
        """El nivel que la persona eligió para el grupo (`auto` si ninguno)."""
        return dict(self.niveles).get(grupo, "auto")

    def en_silencio(self, ahora: datetime) -> bool:
        """¿Es de noche según `[silencio]`?"""
        return en_silencio(ahora, self.silencio_inicio, self.silencio_fin, self.silencio_activo)

    def como_dict(self) -> dict:
        """Lo que enseña la pantalla de Ajustes."""
        return {"niveles": {grupo: self.nivel_de(grupo) for grupo in ORDEN_GRUPOS},
                "silencio": {"activo": self.silencio_activo, "inicio": self.silencio_inicio,
                             "fin": self.silencio_fin},
                "agrupar": self.agrupar, "canal": self.canal, "usa_app": self.usa_app}

    @classmethod
    def leer(cls, ruta: Path | None = None) -> "Ajustes":
        import tomllib

        try:
            datos = tomllib.loads(Path(ruta or ruta_ajustes()).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return cls()

        def booleano(nombre: str, defecto: bool) -> bool:
            valor = datos.get(nombre)
            return valor if isinstance(valor, bool) else defecto

        from lasecre.eventos import GRUPOS

        modos = ("bark", "ambos", "app")
        canal = datos.get("canal") if datos.get("canal") in modos else "bark"
        crudos = datos.get("canales") if isinstance(datos.get("canales"), dict) else {}
        canales = tuple(sorted((g, m) for g, m in crudos.items() if g in GRUPOS and m in modos))
        agrupar = datos.get("agrupar") if datos.get("agrupar") in ("todo", "grupo") else "todo"
        chat = datos.get("chat")
        app = datos.get("app_iphone")
        crudos = datos.get("niveles") if isinstance(datos.get("niveles"), dict) else {}
        niveles = tuple(sorted((g, n) for g, n in crudos.items()
                               if g in GRUPOS and n in NIVELES and n != "auto"))
        silencio = datos.get("silencio") if isinstance(datos.get("silencio"), dict) else {}
        activo = silencio.get("activo")
        return cls(chat=str(chat) if isinstance(chat, (str, int)) and not isinstance(chat, bool) else "",
                   app_iphone=app if isinstance(app, str) and re.fullmatch(r"[a-z][a-z0-9+.-]*", app) else "",
                   siguientes=booleano("siguientes", True),
                   aprobar_con_botones=booleano("aprobar_con_botones", True),
                   canal=canal, canales=canales, agrupar=agrupar, niveles=niveles,
                   silencio_activo=activo if isinstance(activo, bool) else True,
                   silencio_inicio=_hora(silencio.get("inicio"), HORA_SILENCIO),
                   silencio_fin=_hora(silencio.get("fin"), HORA_DESPERTAR),
                   rafaga=booleano("rafaga", True),
                   rafaga_pausa=_pausa(datos.get("rafaga_pausa")))


def _pausa(valor) -> float:
    """Los segundos entre burbujas: un número de 0 a `PAUSA_MAXIMA`."""
    if isinstance(valor, bool) or not isinstance(valor, (int, float)):
        return PAUSA_RAFAGA
    return min(max(float(valor), 0.0), PAUSA_MAXIMA)


def _es_hora(valor) -> bool:
    return isinstance(valor, int) and not isinstance(valor, bool) and 0 <= valor <= 23


def _hora(valor, defecto: int) -> int:
    return valor if _es_hora(valor) else defecto


# --- guardar los ajustes de la app ---------------------------------------------------

# Lo que la app puede cambiar; el resto de `avisos.toml` no se toca.
_GESTIONADAS = ("agrupar", "niveles", "silencio")
_CABECERA = re.compile(r"^\[\[?\s*([A-Za-z0-9_.\-\"' ]+?)\s*\]\]?\s*(#.*)?$")
_AGRUPAR = re.compile(r"^agrupar\s*=\s*(\"[^\"\n]*\"|'[^'\n]*'|[^#\s]+)(\s*#.*)?$")


def _validar(cambios) -> dict:
    """Los cambios de la app comprobados; `AjustesInvalidos` si algo no vale."""
    from lasecre.eventos import GRUPOS

    if not isinstance(cambios, dict):
        raise AjustesInvalidos("los cambios tienen que ser un objeto")
    if set(cambios) - set(_GESTIONADAS):
        raise AjustesInvalidos(f"solo se pueden cambiar: {', '.join(_GESTIONADAS)}")
    if "niveles" in cambios:
        niveles = cambios["niveles"]
        if not isinstance(niveles, dict):
            raise AjustesInvalidos("«niveles» tiene que ser un objeto grupo → nivel")
        for grupo, nivel_ in niveles.items():
            if grupo not in GRUPOS:
                raise AjustesInvalidos(f"grupo desconocido (hay: {', '.join(ORDEN_GRUPOS)})")
            if nivel_ not in NIVELES:
                raise AjustesInvalidos(f"nivel desconocido para «{grupo}» (hay: {', '.join(NIVELES)})")
    if "silencio" in cambios:
        silencio = cambios["silencio"]
        if not isinstance(silencio, dict):
            raise AjustesInvalidos("«silencio» tiene que ser un objeto")
        for clave, valor in silencio.items():
            if clave == "activo":
                if not isinstance(valor, bool):
                    raise AjustesInvalidos("«silencio.activo» tiene que ser true o false")
            elif clave in ("inicio", "fin"):
                if not _es_hora(valor):
                    raise AjustesInvalidos(f"«silencio.{clave}» tiene que ser una hora de 0 a 23")
            else:
                raise AjustesInvalidos("en «silencio» solo valen activo, inicio y fin")
    if "agrupar" in cambios and cambios["agrupar"] not in ("todo", "grupo"):
        raise AjustesInvalidos("«agrupar» tiene que ser «todo» o «grupo»")
    return cambios


def _es_gestionada(nombre: str) -> bool:
    limpio = nombre.replace('"', "").replace("'", "").replace(" ", "")
    return limpio.split(".", 1)[0] in ("niveles", "silencio")


def _lineas_con_cabecera(lineas: list[str]) -> list[str | None]:
    """El nombre de la tabla de cada línea que es una cabecera (None si no lo
    es). Lo de dentro de una cadena de varias líneas nunca es cabecera."""
    nombres: list[str | None] = []
    dentro = ""
    for linea in lineas:
        if dentro:
            nombres.append(None)
            if linea.count(dentro) % 2:
                dentro = ""
            continue
        encontrada = _CABECERA.match(linea)
        nombres.append(encontrada.group(1) if encontrada else None)
        for comillas in ('"""', "'''"):
            if linea.count(comillas) % 2:
                dentro = comillas
                break
    return nombres


def _texto_nuevo(texto: str, agrupar: str, niveles: dict[str, str],
                 silencio: dict[str, object]) -> str:
    """`avisos.toml` con `agrupar`, `[niveles]` y `[silencio]` nuevos y todo lo
    demás (comentarios y orden incluidos) como estaba."""
    lineas = texto.splitlines()
    cabeceras = _lineas_con_cabecera(lineas)
    quedan: list[str] = []
    quitando = False
    pendientes: list[str] = []   # comentarios y huecos al final de un bloque quitado
    for linea, cabecera in zip(lineas, cabeceras):
        if cabecera is not None:
            if quitando:
                # Lo suelto justo antes de una cabecera es de la tabla de después.
                quedan.extend(pendientes)
                pendientes = []
            quitando = _es_gestionada(cabecera)
            if not quitando:
                quedan.append(linea)
            continue
        if quitando:
            if not linea.strip() or linea.lstrip().startswith("#"):
                pendientes.append(linea)
            else:
                pendientes = []
            continue
        quedan.append(linea)
    if quitando:
        quedan.extend(pendientes)

    # `agrupar` en la zona de arriba: en su sitio si estaba; si no, tras la
    # última clave de arriba (al final caería dentro de la última tabla).
    nueva = f'agrupar = "{agrupar}"'
    arriba = next((i for i, nombre in enumerate(_lineas_con_cabecera(quedan)) if nombre is not None),
                  len(quedan))
    puesta = False
    for i in range(arriba):
        encontrada = _AGRUPAR.match(quedan[i])
        if encontrada:
            quedan[i] = nueva + (encontrada.group(2) or "")
            puesta = True
            break
    if not puesta:
        ultima = max((i for i in range(arriba)
                      if quedan[i].strip() and not quedan[i].lstrip().startswith("#")), default=-1)
        quedan.insert(ultima + 1, nueva)

    cuerpo = "\n".join(quedan).rstrip("\n")
    if niveles:
        cuerpo += "\n\n[niveles]\n" + "".join(
            f'{grupo} = "{niveles[grupo]}"\n' for grupo in ORDEN_GRUPOS if grupo in niveles)
    else:
        cuerpo += "\n"
    cuerpo += ("\n[silencio]\n"
               f"activo = {'true' if silencio['activo'] else 'false'}\n"
               f"inicio = {silencio['inicio']}\nfin = {silencio['fin']}\n")
    return cuerpo.lstrip("\n")


def guardar_ajustes(cambios: dict, ruta: Path | None = None) -> Ajustes:
    """Funde `cambios` (`niveles`, `silencio`, `agrupar`, como `Ajustes.como_dict`)
    con `avisos.toml` y lo escribe de una vez (temporal, fsync y rename; 0600).
    Lanza `AjustesInvalidos` sin escribir nada si un cambio no vale o si el
    fichero que hay no es TOML. Devuelve los ajustes que quedan."""
    import tomllib

    cambios = _validar(cambios)
    ruta = Path(ruta or ruta_ajustes())
    with _bloqueo(ruta):
        try:
            texto = ruta.read_text(encoding="utf-8")
        except FileNotFoundError:
            texto = ""
        try:
            antes = tomllib.loads(texto)
        except ValueError as error:
            raise AjustesInvalidos("avisos.toml no es TOML válido; no lo piso") from error
        actuales = Ajustes.leer(ruta) if texto else Ajustes()
        niveles = dict(actuales.niveles)
        for grupo, nivel_ in (cambios.get("niveles") or {}).items():
            if nivel_ == "auto":
                niveles.pop(grupo, None)
            else:
                niveles[grupo] = nivel_
        silencio = {"activo": actuales.silencio_activo, "inicio": actuales.silencio_inicio,
                    "fin": actuales.silencio_fin, **(cambios.get("silencio") or {})}
        if silencio["inicio"] == silencio["fin"]:
            raise AjustesInvalidos("el silencio no puede empezar y acabar a la misma hora")
        agrupar = cambios.get("agrupar", actuales.agrupar)

        nuevo = _texto_nuevo(texto, agrupar, niveles, silencio)
        try:
            despues = tomllib.loads(nuevo)
        except ValueError as error:
            raise AjustesInvalidos("no sé reescribir este avisos.toml sin romperlo") from error
        intactas = all(antes.get(clave) == despues.get(clave)
                       for clave in set(antes) | set(despues) if clave not in _GESTIONADAS)
        if not intactas or despues.get("agrupar") != agrupar \
                or despues.get("niveles", {}) != niveles or despues.get("silencio") != silencio:
            raise AjustesInvalidos("no sé reescribir este avisos.toml sin romperlo")
        _escribir_atomico(ruta, nuevo)
    return Ajustes.leer(ruta)


def _escribir_atomico(ruta: Path, contenido: str) -> None:
    """`escribir_atomico` con fsync, y fsync del directorio."""
    escribir_atomico(ruta, contenido, fsync=True)
    with contextlib.suppress(OSError):
        directorio = os.open(ruta.parent, os.O_RDONLY)
        try:
            os.fsync(directorio)
        finally:
            os.close(directorio)


# --- lo que decide el modelo del cron del correo ---------------------------------


class Tema(str, Enum):
    """Los temas de `secre-aviso <tema>` (el contrato antiguo). Cada uno es un
    grupo de Bark (`GRUPO_DE_TEMA`)."""

    PERSONAL = "personal"
    AGENDA = "agenda"
    TECNICO = "tecnico"
    ESTUDIO = "estudio"
    TRABAJO = "trabajo"
    T3 = "t3"
    INFORME = "informe"
    CUENTAS = "cuentas"


GRUPO_DE_TEMA = {Tema.PERSONAL: "correo", Tema.AGENDA: "agenda", Tema.TECNICO: "ci",
                 Tema.ESTUDIO: "agenda", Tema.TRABAJO: "equnovo", Tema.T3: "t3",
                 Tema.INFORME: "equnovo", Tema.CUENTAS: "cuentas"}


@dataclass(frozen=True)
class Linea:
    """Una línea marcada. `tema=None` es un FALLO (un evento `ci` del cron)."""

    tema: Tema | None
    urgente: bool
    texto: str
    tipo: str = ""   # "plazo" para los plazos; "alerta", un login que no es de la persona
    clave: str = ""  # `gmail:<hilo>` si el modelo marcó el hilo del correo


_PLAZO = re.compile(r"^PLAZO\s*:\s*", re.I)
_ALERTA = re.compile(r"^YA[\s_-]*CUENTA[\s_-]*ALERTA\s*:\s*", re.I)
_MARCAS = (
    # De la más larga a la más corta: «YA CUENTA ALERTA» antes que «YA
    # CUENTA», y las dos y «YA TÉCNICO» antes que «YA».
    (_ALERTA, Tema.CUENTAS, True),
    (re.compile(r"^YA[\s_-]*CUENTA\s*:\s*", re.I), Tema.CUENTAS, True),
    (re.compile(r"^YA[\s_-]*T[EÉ]CNICO\s*:\s*", re.I), Tema.TECNICO, True),
    (re.compile(r"^YA\s*:\s*", re.I), Tema.PERSONAL, True),
    (re.compile(r"^T[EÉ]CNICO\s*:\s*", re.I), Tema.TECNICO, False),
    (re.compile(r"^RESUMEN\s*:\s*", re.I), Tema.PERSONAL, False),
    (re.compile(r"^FALLO\s*:\s*", re.I), None, False),
    (_PLAZO, Tema.AGENDA, True),
)
_SILENCIOS = {"[SILENT]", "SILENT", "NO_REPLY", "NO REPLY"}
_HILO = re.compile(r"\s*\[hilo:\s*([A-Za-z0-9_-]{1,64})\s*\]")


def clasificar(respuesta: str, tema: Tema = Tema.PERSONAL) -> list[Linea]:
    """Las líneas marcadas de la respuesta del cron del correo.

    `YA:` personal, `YA TÉCNICO:` técnico, `YA CUENTA:` la seguridad de una
    cuenta (`YA CUENTA ALERTA:` si el login o el cambio no parece de la persona),
    `PLAZO:` un plazo, `FALLO:` un fallo del vigía. Una línea sin marca detrás de una marcada la continúa;
    suelta, es del `tema` y no urgente.
    """
    lineas: list[Linea] = []
    for cruda in (respuesta or "").splitlines():
        limpia = cruda.strip().lstrip("-·•* ").strip()
        if not limpia or limpia.upper() in _SILENCIOS:
            continue
        for patron, tema_marca, urgente in _MARCAS:
            encontrado = patron.match(limpia)
            if encontrado:
                texto = limpia[encontrado.end():].strip()
                if texto:
                    tipo = {_PLAZO: "plazo", _ALERTA: "alerta"}.get(patron, "")
                    lineas.append(Linea(tema_marca, urgente, texto, tipo=tipo))
                break
        else:
            if lineas:
                lineas[-1] = replace(lineas[-1], texto=f"{lineas[-1].texto} {limpia}")
            else:
                lineas.append(Linea(tema, False, limpia))
    return [_con_hilo(linea) for linea in lineas]


def _con_hilo(linea: Linea) -> Linea:
    hilos = _HILO.findall(linea.texto)
    if not hilos:
        return linea
    return replace(linea, texto=" ".join(_HILO.sub(" ", linea.texto).split()),
                   clave=f"gmail:{hilos[0]}")


def extraer_plazos(texto: str) -> tuple[str, list[str]]:
    """Saca las líneas `PLAZO: …` de un mensaje (el buenos días las añade al final)."""
    resto, plazos = [], []
    for linea in (texto or "").splitlines():
        encontrado = _PLAZO.match(linea.strip())
        if encontrado:
            if linea.strip()[encontrado.end():].strip():
                plazos.append(linea.strip()[encontrado.end():].strip())
        else:
            resto.append(linea)
    return "\n".join(resto).strip(), plazos


def anotar_fallo(raiz: Path, cron: str, error: str, ahora: datetime,
                 repartidor: "Repartidor | None" = None) -> str:
    """Un cron que falla es un evento `ci` (un cron roto, tabla del punto 2):
    sale una vez y lo repetido edita «×N». Nunca lanza."""
    from lasecre import eventos

    try:
        evento = eventos.Evento.desde_dict({
            "clave": f"cron:{cron or '?'}", "origen": "cron", "grupo": "ci", "urgencia": "alta",
            "titulo": f"Ha fallado el cron {cron or '?'}", "resumen": _motivo_corto(error)})
        return (repartidor or Repartidor(raiz, reloj=lambda: ahora)).emitir(evento)
    except Exception:  # noqa: BLE001 — un fallo al avisar de un fallo no tumba nada
        return "error"


def _motivo_corto(error: str) -> str:
    bajo = (error or "").lower()
    for clave, motivo in (("global inference config drifted", "No ha salido porque su modelo ya no es el de la config."),
                          ("overloaded", "El proveedor está saturado."), ("429", "Ha llegado al límite de uso."),
                          ("usage limit", "Ha llegado al límite de uso."),
                          ("rate limit", "Ha llegado al límite de uso."),
                          ("timeout", "Se ha quedado sin tiempo."), ("timed out", "Se ha quedado sin tiempo."),
                          ("interrupted", "Se ha interrumpido.")):
        if clave in bajo:
            return motivo
    primera = (error or "").strip().splitlines()[0] if (error or "").strip() else "error desconocido"
    return sin_codigos(primera[:120])


# --- ¿cuesta esperar? (el filtro de empuje, 2026-12-04) ----------------------------
#
# la persona, grill del 2026-12-04 (Q7), con el criterio de Instinct: «solo suena si
# esperar cuesta algo (dinero, seguridad o un plazo inminente)». Lo que solo
# tranquiliza o sigue igual de cierto mañana llega sin sonar. El productor que
# sabe que algo corre prisa lo marca `alta` o `critica`; para lo `normal`, esto
# busca el precio en el texto. Las listas se quedan cortas a propósito: más
# vale un aviso callado que un canal que acaba silenciado.

_DINERO = re.compile(r"\b(cargos?|cobr\w*|pagos?|factura\w*|recibos?|importe|tarjeta|transferencia|"
                     r"suscripci[oó]n)\b|€", re.I)
_ANOMALIA = re.compile(r"rechaz|fallid|fall[oó]\b|no se ha podido|impag|vencid|duplicad|"
                       r"no (lo |la )?reconoc|sospech|\braro\b|devuelt|bloquead|retenid", re.I)
_DINERO_SOLO = re.compile(r"\b(impago|multa|recargo|embargo|fraude)\b", re.I)
_SEGURIDAD = re.compile(r"fuga|filtrad|\bleak|credencial|comprometid|brecha|no autorizad|"
                        r"phishing|suplant|hacke|desconocid|alguien ha (entrado|accedido)|"
                        r"si no has sido t[uú]", re.I)
_SERVICIO = re.compile(r"suspend|\bca[ií]d[oa]s?\b|no responde|fuera de servicio|sin servicio|"
                       r"disco lleno|sin espacio", re.I)
_PRONTO = re.compile(r"\b(hoy|ma[ñn]ana|esta (tarde|noche)|[uú]ltimo d[ií]a|(24|48) ?h)\b", re.I)
_EN_RATO = re.compile(r"\ben \d+ ?(min|minutos?|h|horas?)\b", re.I)
# «terminado en 3 min» es lo que duró, no lo que queda.
_YA_PASO = re.compile(r"(terminad|acabad|complet|hech|tard|listo|durad)\w*\s+$", re.I)
_EN_DIAS = re.compile(r"\ben (\d+|un|una|dos) ?d[ií]as?\b", re.I)
# Más allá de esto, un plazo «en N días» sigue igual de cierto mañana.
DIAS_INMINENTE = 2


def coste(evento: "Evento") -> str:
    """Qué cuesta esperar a avisar: `dinero`, `seguridad`, `servicio`,
    `plazo` o "" (nada: puede esperar al chat o al buenos días)."""
    texto = f"{evento.titulo} {evento.resumen}"
    if _DINERO_SOLO.search(texto) or (_DINERO.search(texto) and _ANOMALIA.search(texto)):
        return "dinero"
    if _SEGURIDAD.search(texto):
        return "seguridad"
    if _SERVICIO.search(texto):
        return "servicio"
    if _PRONTO.search(texto):
        return "plazo"
    for rato in _EN_RATO.finditer(texto):
        if not _YA_PASO.search(texto[max(0, rato.start() - 30):rato.start()]):
            return "plazo"
    for numero in _EN_DIAS.findall(texto):
        dias = {"un": 1, "una": 1, "dos": 2}.get(numero.lower(), None)
        if (dias if dias is not None else int(numero)) <= DIAS_INMINENTE:
            return "plazo"
    return ""


def cuesta_esperar(evento: "Evento") -> bool:
    """¿Merece interrumpir? (`coste` no vacío)."""
    return bool(coste(evento))


# --- el nivel --------------------------------------------------------------------


def _de_la_tabla(evento: "Evento", login_raro: bool) -> str:
    """El nivel de `auto`: la tabla del punto 2 con el filtro de empuje.

    Suena lo `critica`, un login que nadie esperaba, el recordatorio de una
    tarjeta, un código y lo `alta` (time-sensitive en los grupos de personas y
    plazos, `active` en ci, caja y t3). Lo `normal` solo suena si
    `cuesta_esperar`, y un hilo de T3 que termina nunca."""
    if evento.urgencia == "baja":
        return PASIVO
    if evento.copiar:
        return ACTIVO
    if login_raro or evento.urgencia == "critica" or (evento.contexto or {}).get("recordatorio"):
        return URGENTE
    if evento.urgencia == "alta":
        return URGENTE if evento.grupo in ("correo", "agenda", "equnovo", "cuentas") else ACTIVO
    if evento.grupo != "t3" and cuesta_esperar(evento):
        return ACTIVO
    return PASIVO


def nivel(evento: "Evento", ahora: datetime, veces: int = 1, regla: str = "",
          login_raro: bool = False, *, ajustes: Ajustes | None = None,
          silenciado: bool = False) -> str:
    """El `level` de Bark (tabla del punto 2, noche del 9, reglas del 12).

    `silenciado`: «Silenciar todo hasta…» (`lasecre.silencio`) está puesto.
    Manda sobre todo lo demás, también sobre una regla `subir`: solo suena lo
    `critica` y un inicio de sesión que nadie esperaba.

    Las reglas dictadas hablando ganan; luego, el nivel que la persona eligió para
    el grupo en la app (`ajustes`; sin ellos, `auto`: la tabla con el filtro
    de empuje, `_de_la_tabla`). «Normal» es lo de antes del filtro: todo lo
    que no es `baja` suena. Un código
    no mira el grupo. `urgente` no se salta la noche: la noche es otro ajuste."""
    ajustes = ajustes if ajustes is not None else Ajustes()
    if silenciado and not (evento.urgencia == "critica" or login_raro):
        return PASIVO
    if regla == "subir":
        return URGENTE
    if regla == "bajar":
        return PASIVO
    preferido = "auto" if evento.copiar else ajustes.nivel_de(evento.grupo)
    if preferido == "urgente":
        base = ACTIVO if evento.urgencia == "baja" else URGENTE
    elif preferido == "normal":
        if evento.urgencia == "baja":
            base = PASIVO
        elif (evento.urgencia in ("alta", "critica") or login_raro
              or (evento.contexto or {}).get("recordatorio")):
            base = URGENTE
        else:
            base = ACTIVO
    elif preferido == "silencioso" and not (
            evento.urgencia == "critica" or login_raro
            or (evento.grupo == "cuentas" and evento.urgencia == "alta")):
        base = PASIVO
    else:
        # `auto`, `solo_app` (aquí solo llega lo crítico) y lo que atraviesa `silencioso`.
        base = _de_la_tabla(evento, login_raro)
    if base == PASIVO:
        return PASIVO
    if veces > 1 and evento.urgencia != "critica":
        return PASIVO
    if ajustes.en_silencio(ahora):
        de_noche = evento.urgencia == "critica" or login_raro or (
            evento.grupo in ("correo", "cuentas") and evento.urgencia == "alta")
        if not de_noche:
            return PASIVO
    return base


def sin_push(evento: "Evento", ajustes: Ajustes | None = None) -> bool:
    """¿Se queda el evento solo en la app, sin notificación? Su grupo está en
    `solo_app` y no es crítico ni un código: lo crítico siempre avisa."""
    ajustes = ajustes if ajustes is not None else Ajustes()
    return (ajustes.nivel_de(evento.grupo) == "solo_app" and evento.urgencia != "critica"
            and not evento.copiar)


# --- el repartidor -----------------------------------------------------------------


class Repartidor:
    """`emitir(evento)` para Bark; `tarjeta`, `buenos_dias` y `recordar` para Telegram."""

    def __init__(self, raiz: Path, reloj: Reloj | None = None, bark=None,
                 telegram: "Canal | None" = None, reflejo: Reflejo | None = None,
                 bot: str | None = None, reglas: list | None = None, esperas=None,
                 ajustes: Ajustes | None = None) -> None:
        from lasecre import bark as barks
        from lasecre import eventos

        self.raiz = Path(raiz)
        self.reloj = reloj or (lambda: datetime.now(timezone.utc))
        self._canal = telegram
        if bark is None and os.environ.get("SECRETARIA_CANAL_AVISOS"):
            # Otro canal (`lasecre.canales`): Telegram, ntfy o webhook. Sin
            # la variable, Bark como siempre.
            from lasecre import canales

            bark = canales.construir_canal_avisos(telegram=lambda: self.canal,
                                                  destino=self.destino)
        elif bark is None:
            # `avisos.toml` puede pedir la app por APNs (`canal`, `[canales]`);
            # sin eso, Bark tal cual.
            bark = self._enrutado(ajustes or Ajustes.leer())
        self.bark = bark if bark is not None else barks.Bark()
        self.reflejo = reflejo or hermes_reflejar
        # Pausa entre las burbujas del buenos días v2 (los tests la cambian).
        self.dormir: Callable[[float], None] = __import__("time").sleep
        self._bot = bot
        self._reglas = reglas
        self._esperas = esperas
        self._ajustes = ajustes
        self.libro = eventos.Libro(self.raiz)

    def _enrutado(self, ajustes: Ajustes):
        """Bark y la app por grupo, o None si `avisos.toml` no pide la app."""
        if not ajustes.usa_app:
            return None
        from lasecre import bark as barks
        from lasecre import canales

        return canales.CanalEnrutado(
            canales.CanalBark(barks.Bark()), self._app(ajustes.agrupar),
            canal=ajustes.canal, canales=dict(ajustes.canales))

    def _app(self, agrupar: str = "todo"):
        from lasecre import canales

        return canales.CanalApns(self.raiz, agrupar=agrupar, fuente_de=self._fuente,
                                 reloj=self.reloj)

    def _fuente(self, short_id: str) -> dict | None:
        from lasecre import pagina_aviso

        fila = self.libro.buscar(short_id)
        return pagina_aviso.fuente_de(fila) if fila is not None else None

    # --- piezas ---------------------------------------------------------------

    @property
    def ajustes(self) -> Ajustes:
        return self._ajustes if self._ajustes is not None else Ajustes.leer()

    @property
    def canal(self) -> "Canal":
        """Telegram por la Bot API directa (con botones, editable)."""
        if self._canal is None:
            self._canal = CanalBot()
        return self._canal

    @property
    def bot(self) -> str:
        """El usuario del bot (para «Hablar con la secre»), de `getMe` y cacheado."""
        if self._bot is None:
            from lasecre.telegram import usuario_del_bot

            self._bot = usuario_del_bot(self.raiz, env_perfil=_env_perfil())
        return self._bot

    @property
    def esperas(self):
        if self._esperas is None:
            from lasecre.esperas import Esperas

            self._esperas = Esperas(self.raiz)
        return self._esperas

    def destino(self) -> str:
        chat = self.ajustes.chat
        return f"telegram:{chat}" if chat else "telegram"

    def _regla(self, evento: "Evento", ahora: datetime):
        from lasecre import reglas_avisos

        try:
            return reglas_avisos.para(evento, ahora, self._reglas)
        except Exception:  # noqa: BLE001 — sin reglas legibles, sin reglas
            return None

    # --- Bark ------------------------------------------------------------------

    def emitir(self, evento: "Evento") -> str:
        """Reparte un evento. Devuelve qué pasó:

        `enviado` (aviso nuevo en Bark), `editado` (repetido: misma
        notificación, «×N»), `borrado` (resuelto), `nada` (resuelto de algo
        que no salió), `silenciado` (una regla), `solo-app` (su grupo está en
        «Solo en la app»: queda en el libro, sin notificación), `recogido` (un
        código que espera un agente), `login-esperado`, `telegram` (sin clave
        o con Bark caído, por Telegram), `sin-clave` (apuntado, no sale) o
        `pendiente` (Bark falló; se reintenta).
        """
        from lasecre import bark as barks
        from lasecre import esperas as esperas_mod

        ahora = self.reloj()
        ajustes = self.ajustes
        texto = f"{evento.titulo} {evento.resumen}"
        if evento.grupo in ("correo", "cuentas") and evento.copiar is None:
            codigo = codigo_de(texto)
            if codigo:
                evento = replace(evento, copiar=codigo)
        if evento.copiar is not None:
            return self._codigo(evento, ahora, ajustes)
        login_raro = False
        if evento.grupo in ("correo", "cuentas") and esperas_mod.es_login(texto):
            if self.esperas.para(texto, ahora) is not None:
                return "login-esperado"
            # En `cuentas` el cron ya dice si el login es de la persona: solo la
            # alerta (urgencia alta) cuenta como inesperado.
            login_raro = evento.grupo == "correo"
        regla = self._regla(evento, ahora)
        fila, previa = self.libro.registrar(evento, ahora)
        if fila is None:
            return "nada"
        if evento.estado == "resuelto":
            return self._borrar(fila)
        if regla is not None and regla.accion == "silenciar":
            return "silenciado"
        if sin_push(evento, ajustes):
            return "solo-app"
        veces = fila.veces
        evento_base = replace(evento, clave=fila.clave)
        accion_regla = regla.accion if regla else ""
        from lasecre import silencio
        nivel_ = nivel(evento, ahora, veces, accion_regla, login_raro, ajustes=ajustes,
                       silenciado=silencio.activo(self.raiz, ahora))
        from lasecre import presupuesto
        reservado_nuevo = False
        if (nivel_ != PASIVO
                and not presupuesto.es_exento(evento, regla=accion_regla, login_raro=login_raro)):
            estado_p = presupuesto.reservar(self.raiz, ahora, fila.clave)
            if estado_p == "lleno":
                nivel_ = PASIVO
            elif estado_p == "nuevo":
                reservado_nuevo = True
        push = self._push(evento_base, fila, nivel_, ajustes)
        if not self.bark.disponible:
            if reservado_nuevo:
                presupuesto.liberar(self.raiz, ahora, fila.clave)
            if evento.sensible or evento.grupo == "correo" or login_raro:
                return self._a_telegram(evento)
            return "sin-clave"
        try:
            self.bark.enviar(push)
        except barks.BarkError:
            if reservado_nuevo:
                presupuesto.liberar(self.raiz, ahora, fila.clave)
            # Solo lo urgente, y solo la primera vez: un repetido espera.
            if fila.veces == 1 and (push["level"] == URGENTE
                                    or evento.urgencia in ("alta", "critica")):
                return self._a_telegram(evento)
            self.libro.marcar(fila.short_id, pendiente=True)
            return "pendiente"
        self.libro.marcar(fila.short_id, enviado=True, pendiente=False,
                          bark_id=push["id"])
        return "editado" if previa is not None and previa.enviado else "enviado"

    def _push(self, evento: "Evento", fila: "Fila", nivel_: str,
              ajustes: Ajustes | None = None) -> dict:
        from lasecre import bark as barks
        from lasecre import pushes

        return pushes.push(evento, id_=barks.id_de(fila.clave), nivel=nivel_, veces=fila.veces,
                           ultima=fila.ultima, bot=self.bot, short_id=fila.short_id,
                           app=(ajustes if ajustes is not None else Ajustes.leer()).app_iphone)

    def _codigo(self, evento: "Evento", ahora: datetime, ajustes: Ajustes | None = None) -> str:
        """Punto 7: lo recoge el agente que lo espera o va a Bark `correo` con
        `copy`. Nunca se guarda en ningún sitio."""
        from lasecre import bark as barks
        from lasecre import pushes

        texto = f"{evento.titulo} {evento.resumen}"
        if self.esperas.para(texto, ahora) is not None:
            return "recogido"
        evento = replace(evento, grupo="correo", url_externa="")
        if not self.bark.disponible:
            return self._a_telegram(evento)
        push = pushes.push(evento, id_=barks.id_de(f"codigo:{evento.clave}"),
                           nivel=nivel(evento, ahora, ajustes=ajustes), bot=self.bot)
        try:
            self.bark.enviar(push)
        except barks.BarkError:
            return self._a_telegram(evento)
        return "enviado"

    def _borrar(self, fila: "Fila") -> str:
        from lasecre import bark as barks

        if not fila.enviado:
            return "nada"
        try:
            self.bark.borrar(fila.bark_id or barks.id_de(fila.clave))
        except barks.BarkError:
            return "pendiente"
        return "borrado"

    def resolver(self, short_id: str) -> str | None:
        """Pasa a `resuelto` el aviso `short_id`, solo en local, y lo quita de
        Bark y de la app. Nunca toca la fuente (ni archiva un correo). Devuelve
        lo de `emitir` (`borrado`, `nada`, `pendiente`), `ya-resuelto` o None
        si no existe."""
        from lasecre import canales, eventos

        fila = self.libro.buscar(short_id)
        if fila is None:
            return None
        if fila.estado == "resuelto":
            return "ya-resuelto"
        # Sin pasar por `emitir`: un resuelto no busca códigos ni reglas.
        fila, _ = self.libro.registrar(eventos.como_evento(fila, estado="resuelto"), self.reloj())
        if fila is None:
            return "nada"
        resultado = self._borrar(fila)
        if fila.enviado and not isinstance(self.bark, canales.CanalEnrutado):
            # El aviso pudo salir por la app antes de quitarla de `avisos.toml`.
            from lasecre import bark as barks

            app = self._app()
            with contextlib.suppress(barks.BarkError):
                if app.disponible:
                    app.borrar(fila.bark_id or barks.id_de(fila.clave))
        return resultado

    def _a_telegram(self, evento: "Evento") -> str:
        """El aviso en texto llano por la Bot API, sin espejo en la sesión de
        Hermes (así un código no llega nunca a `state.db`)."""
        from lasecre import pushes

        try:
            self.canal.enviar(self.destino(), pushes.texto_telegram(evento), None, False, False)
        except Exception:  # noqa: BLE001 — ni Bark ni Telegram: queda apuntado
            return "pendiente"
        return "telegram"

    def reintentar(self) -> int:
        """Vuelve a mandar lo que Bark no aceptó en las últimas 6 horas.
        Devuelve cuántos han salido."""
        from lasecre import bark as barks
        from lasecre import eventos

        if not self.bark.disponible:
            return 0
        ahora = self.reloj()
        ajustes = self.ajustes
        salidos = 0
        with contextlib.suppress(Exception):
            self.libro.soltar_pendientes(ahora - REINTENTAR_DURANTE)
        for fila in self.libro.pendientes(ahora - REINTENTAR_DURANTE):
            evento = eventos.como_evento(fila)
            push = self._push(evento, fila, nivel(evento, ahora, fila.veces,
                                                  getattr(self._regla(evento, ahora), "accion", ""),
                                                  ajustes=ajustes), ajustes)
            try:
                self.bark.enviar(push)
            except barks.BarkError:
                break  # sigue caído: la próxima pasada
            self.libro.marcar(fila.short_id, pendiente=False, enviado=True, bark_id=push["id"])
            salidos += 1
        return salidos

    # --- Telegram: tarjetas `necesito` y buenos días ---------------------------

    def tarjeta(self, tarjeta: "Tarjeta", suena: bool = True) -> str:
        """Manda o edita una tarjeta (`necesito`, `caso`): `enviado`, `editado`
        o `igual`. De noche sale en silencio. Lo que suena deja su cabecera en
        la sesión de la conversación: si la persona contesta, la secre sabe de qué
        le habla. Lanza si Telegram no la acepta."""
        from lasecre import apns, render, tarjetas

        destino = self.destino()
        ahora = self.reloj()
        suena = suena and not self.ajustes.en_silencio(ahora)
        html, teclado = render.pintar(tarjeta)
        libro = tarjetas.Libro(self.raiz)
        with libro.cerrojo():
            try:
                fila = libro.buscar(tarjeta.clave)
            except Exception:  # noqa: BLE001 — sin libro, como clave nueva
                fila = None
            accion = tarjetas.comparar(fila, destino, html, teclado)
            if accion == tarjetas.IGUAL:
                return "igual"
            if accion == tarjetas.EDITAR:
                try:
                    render.entregar(tarjeta, lambda texto, botones, es_html: self.canal.editar(
                        destino, fila.message_id, texto, botones, es_html))
                except Exception:  # noqa: BLE001 — borrada o perdida: sale una nueva
                    pass
                else:
                    self._apuntar(libro, tarjeta, destino, fila.message_id, html, teclado, ahora,
                                  creada=fila.creada)
                    return "editado"
            naru = tarjeta.contexto.get("clase") == "hilo" and apns.activo_naru(self.raiz)
            try:
                mensaje = render.entregar(tarjeta, lambda texto, botones, es_html: self.canal.enviar(
                    destino, texto, botones, not suena or naru, es_html))
            except Exception:
                if not naru:
                    raise
                mensaje = None
            mensaje = None if mensaje in (None, "") else str(mensaje)
            self._apuntar(libro, tarjeta, destino, mensaje, html, teclado, ahora)
        if naru:
            apns.avisar_naru(self.raiz, "actividad", "Un hilo de T3 te necesita", tarjeta.clave,
                             silencioso=not suena)
        if suena:
            cabecera = render.pintar_plano(tarjeta)[0].split("\n", 1)[0]
            self._reflejar(f"[Le mandé a la persona a las {ahora.astimezone(ZONA):%H:%M}] {cabecera}")
        return "enviado"

    @staticmethod
    def _apuntar(libro, tarjeta, destino, mensaje, html, teclado, ahora, creada=None) -> None:
        try:
            libro.poner(tarjeta.clave, tarjeta.clase, destino, mensaje, html, ahora, teclado,
                        creada=creada, estado=tarjeta.estado, contexto=tarjeta.contexto)
        except Exception:  # noqa: BLE001 — la tarjeta ya ha salido
            pass

    def _reflejar(self, texto: str) -> None:
        destino = self.destino()
        partes = destino.split(":")
        chat = partes[1] if len(partes) > 1 and partes[1] else ""
        try:
            chat = chat or getattr(self.canal, "chat", lambda _d: "")(destino)
            if chat:
                self.reflejo(chat, None, sin_codigos(texto))
        except Exception:  # noqa: BLE001 — el mensaje ya ha salido
            pass

    def buenos_dias(self, texto: str) -> str | None:
        """El buenos días, muy corto: lo que escribe el modelo y, si hay
        tarjetas que esperan, una línea «✋ N cosas te esperan». Sin «De
        anoche». Queda entero en la sesión (La persona le contesta) y borra el
        buenos días anterior. Devuelve el message_id. Lanza si no sale: el
        cron lo entrega por su cuenta.

        Buenos días v2 (2026-12-07): si el modelo separa burbujas con
        `[[burbuja]]`, la primera va en la tarjeta con la cabecera ☀️ y las
        demás salen solas, con `PAUSA_RAFAGA` entre ellas, como la
        conversación. Sin la marca, un solo mensaje, como siempre.

        Fase E (2026-12-07): entre burbujas sale «escribiendo…» y, al final,
        sin sonar, la cita plegada con lo que la secre hizo sola sin avisar
        desde el buenos días anterior (`lasecre.pasadas`). Va la última
        para no partir las burbujas, y se borra con ellas al día siguiente."""
        from lasecre import rafagas, render, siguientes
        from lasecre.tarjetas import Tarjeta

        ahora = self.reloj().astimezone(ZONA)
        # «SIGUIENTE: A | B» lo quita el plugin en la conversación; aquí no
        # pasa por él. Sin botones: la pregunta queda en el texto.
        texto, _ = siguientes.partir(texto)
        if rafagas.limpiar(texto) != texto:
            primera, *resto = [b.strip() for b in rafagas.partir(texto) if b.strip()] or [""]
        else:
            primera, resto = texto, []
        lineas = _partir_saludo(primera)
        esperan = self._necesito_pendientes()
        espera = ("" if not esperan else f"{esperan} cosa te espera" if esperan == 1
                  else f"{esperan} cosas te esperan")
        if espera and resto:
            resto[-1] = f"{resto[-1]}\n\n{espera}"
        elif espera:
            lineas.append(espera)
        if not lineas:
            return None
        tarjeta = Tarjeta("informe", f"buenos-dias:{ahora:%Y-%m-%d}",
                          f"{DIAS[ahora.weekday()]} {ahora.day}", tuple(lineas),
                          etiqueta="Buenos días")
        from lasecre import apns, chat_app
        if apns.activo_naru(self.raiz):
            diario = chat_app.DiarioChat(self.raiz)
            uid = f"saludo-{ahora:%Y%m%d}"
            diario.registrar_salida("final", {"texto": "\n\n".join(["\n".join(lineas), *resto]),
                                              "turno": uid, "n": 1}, uid=uid)
            if apns.avisar_naru(self.raiz, "chat", "Tienes el resumen de hoy", uid,
                               silencioso=self.ajustes.en_silencio(ahora)):
                self._reflejar("[Buenos días en la app] " + "\n".join(lineas + resto))
                return uid
        mensaje = render.entregar(tarjeta, lambda texto_, botones, es_html: self.canal.enviar(
            self.destino(), texto_, botones, False, es_html))
        mensajes = [mensaje]
        for burbuja in resto:
            # Telegram apaga «escribiendo…» al llegar cada burbuja (fase E).
            self._escribiendo()
            self.dormir(PAUSA_RAFAGA)
            try:
                mensajes.append(self.canal.enviar(self.destino(), burbuja, None, False, False))
            except Exception:  # noqa: BLE001 — la tarjeta ya salió: no se repite
                break
        mensajes.append(self._lo_de_esta_noche())
        self._reflejar(f"[Buenos días que le mandé a la persona a las {ahora:%H:%M}]\n"
                       + "\n".join(lineas + resto))
        self._cambiar_buenos_dias(*mensajes)
        return None if mensaje in (None, "") else str(mensaje)

    def _escribiendo(self) -> None:
        escribir = getattr(self.canal, "escribiendo", None)
        if escribir is None:
            return
        try:
            escribir(self.destino())
        except Exception:  # noqa: BLE001 — sin «escribiendo…», igual
            pass

    def _lo_de_esta_noche(self) -> str | None:
        """La cita «Esta noche he hecho N cosas sin avisarte», o None. Cuenta
        desde el buenos días anterior (como mucho, 24 h). Nunca lanza."""
        from lasecre import pasadas
        from lasecre.render import es_error_de_formato

        ahora = self.reloj()
        desde = ahora - timedelta(hours=24)
        try:
            anterior = json.loads((self.raiz / FICHERO_BUENOS_DIAS).read_text(encoding="utf-8"))
            desde = max(desde, datetime.fromisoformat(anterior["cuando"]))
        except (OSError, ValueError, KeyError, TypeError):
            pass
        try:
            html, plano = pasadas.cita(pasadas.sin_avisar(self.raiz, desde))
            if not html:
                return None
            try:
                return self.canal.enviar(self.destino(), html, None, True, True)
            except Exception as error:  # noqa: BLE001
                if not es_error_de_formato(error):
                    raise
                return self.canal.enviar(self.destino(), plano, None, True, False)
        except Exception:  # noqa: BLE001 — el buenos días ya salió
            return None

    def _necesito_pendientes(self) -> int:
        from lasecre import tarjetas

        try:
            return len(tarjetas.Libro(self.raiz).pendientes(
                "necesito", self.reloj() - timedelta(days=2)))
        except Exception:  # noqa: BLE001 — sin libro, sin línea
            return 0

    def _cambiar_buenos_dias(self, *mensajes) -> None:
        """Un buenos días nuevo borra el anterior (se lee una vez)."""
        ruta = self.raiz / FICHERO_BUENOS_DIAS
        try:
            anterior = json.loads(ruta.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            anterior = {}
        nuevo = [str(m) for m in mensajes if m not in (None, "")]
        escribir_atomico(ruta, json.dumps({"destino": self.destino(), "mensajes": nuevo,
                                           "cuando": self.reloj().isoformat()}))
        if not isinstance(anterior, dict):
            return
        for viejo in anterior.get("mensajes") or []:
            if str(viejo) in nuevo:
                continue
            try:
                self.canal.borrar(str(anterior.get("destino") or "telegram"), str(viejo))
            except Exception:  # noqa: BLE001 — viejo o ya borrado: se queda
                pass

    def recordar(self) -> int:
        """Las tarjetas `necesito` que llevan 20 minutos sin respuesta, una vez
        cada una, a Bark (`timeSensitive`; tocarlo abre el chat de la secre).
        Al resolverse, el recordatorio se borra. Devuelve cuántos ha mandado."""
        from lasecre import eventos, tarjetas

        ahora = self.reloj()
        ruta = self.raiz / FICHERO_RECORDADOS
        with _bloqueo(ruta):
            try:
                recordados = json.loads(ruta.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                recordados = {}
            if not isinstance(recordados, dict):
                recordados = {}
            libro = tarjetas.Libro(self.raiz)
            pendientes = {f.clave: f for f in libro.pendientes("necesito", ahora - timedelta(days=2))}
            mandados = 0
            for clave, fila in pendientes.items():
                if clave in recordados or ahora - fila.creada < RECORDAR_TRAS:
                    continue
                if not fila.message_id:
                    continue
                cabecera = (fila.texto.split("\n", 1)[0])
                cabecera = re.sub(r"<[^>]+>", "", cabecera).split("·", 1)[-1].strip() or "una tarjeta"
                evento = eventos.Evento.desde_dict({
                    "clave": f"necesito:{clave}", "origen": "secre",
                    "grupo": "t3" if clave.startswith("hilo:") else "agenda", "urgencia": "alta",
                    "titulo": f"Te espero en Telegram: {cabecera}"[:200],
                    "resumen": "Lleva 20 min esperando tu respuesta.",
                    "contexto": {"recordatorio": True, "tarjeta": clave}})
                if self.emitir(evento) in ("enviado", "editado", "telegram"):
                    recordados[clave] = ahora.isoformat()
                    mandados += 1
            for clave in [c for c in recordados if c not in pendientes]:
                with contextlib.suppress(Exception):
                    self.emitir(eventos.Evento.desde_dict({
                        "clave": f"necesito:{clave}", "origen": "secre", "grupo":
                        "t3" if clave.startswith("hilo:") else "agenda", "estado": "resuelto"}))
                del recordados[clave]
            escribir_atomico(ruta, json.dumps(recordados))
        return mandados


DIAS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")
_SALUDO = re.compile(r"^[\W_]*buen[oa]s?\s+d[ií]as\b", re.I)


def _partir_saludo(texto: str) -> list[str]:
    """Las líneas del buenos días sin el saludo (ya lo dice la cabecera)."""
    lineas = [linea.rstrip() for linea in (texto or "").strip().splitlines()]
    if lineas and _SALUDO.match(lineas[0]):
        lineas = lineas[1:]
    return [linea for linea in lineas if linea.strip()]


def _bloqueo(ruta: Path):
    return cerrojo(ruta.with_suffix(".lock"))




# --- Telegram -----------------------------------------------------------------------


class Canal(Protocol):
    """La Bot API de Telegram. `destino` es `telegram` o `telegram:<chat>`."""

    tarjetas: bool

    def enviar(self, destino: str, texto: str, teclado: dict | None = None,
               silencioso: bool = False, html: bool = False) -> str | None: ...

    def editar(self, destino: str, message_id: str, texto: str, teclado: dict | None = None,
               html: bool = False) -> None: ...

    def borrar(self, destino: str, message_id: str) -> None: ...


class CanalBot:
    """La Bot API directa: HTML, botones, editar y en silencio. El token y el
    chat de casa salen del entorno o del `.env` del perfil
    (`lasecre.telegram`). No deja nada en la sesión de Hermes. Sale aunque
    el gateway esté caído. `SECRETARIA_TELEGRAM_API` desvía a un servidor
    local en las pruebas."""

    tarjetas = True

    def __init__(self, transporte=None, env_perfil: str | Path | None = None) -> None:
        self._transporte = transporte
        self._env = env_perfil

    def _bot(self, destino: str):
        from lasecre.telegram import Telegram, TelegramNoConfigurado

        bot = Telegram.desde_entorno(env_perfil=self._env or _env_perfil(),
                                     transporte=self._transporte)
        if bot is None:
            raise TelegramNoConfigurado("faltan el token o el chat de casa del perfil")
        partes = (destino or "").split(":")
        if len(partes) >= 2 and partes[1]:
            bot.chat_id = partes[1]
        return bot

    def enviar(self, destino: str, texto: str, teclado: dict | None = None,
               silencioso: bool = False, html: bool = False) -> str | None:
        return str(self._bot(destino).enviar_tarjeta(texto, teclado, silencioso=silencioso,
                                                     html=html))

    def editar(self, destino: str, message_id: str, texto: str, teclado: dict | None = None,
               html: bool = False) -> None:
        self._bot(destino).editar_tarjeta(int(message_id), texto, teclado, html=html)

    def borrar(self, destino: str, message_id: str) -> None:
        self._bot(destino).borrar_estado(int(message_id))

    def escribiendo(self, destino: str) -> None:
        self._bot(destino).escribiendo()

    def chat(self, destino: str) -> str:
        return self._bot(destino).chat_id


def _env_perfil() -> str:
    """El `.env` del perfil: `SECRETARIA_ENV_PERFIL`, `$HERMES_HOME/.env` o el
    de siempre."""
    return os.environ.get("SECRETARIA_ENV_PERFIL") or (
        str(Path(os.environ["HERMES_HOME"]) / ".env") if os.environ.get("HERMES_HOME")
        else str(Path.home() / ".hermes/profiles/secretaria-upc/.env"))


_REFLEJAR = """
import json, sys
from gateway.mirror import mirror_to_session
datos = json.load(sys.stdin)
dejado = mirror_to_session(platform="telegram", chat_id=datos["chat"], message_text=datos["texto"],
                           source_label="aviso", thread_id=datos["hilo"], role="user")
sys.exit(0 if dejado else 1)
"""


def hermes_reflejar(chat: str, hilo: int | str | None, texto: str) -> bool:
    """Deja una nota en la sesión de Hermes del chat (la de la conversación).

    `gateway.mirror.mirror_to_session` con `role="user"`: dos turnos de la
    secre seguidos rompen a los proveedores que exigen alternancia. Corre con
    el Python de Hermes porque los crons usan el del sistema. False si algo
    falla; nunca lanza. El texto llega ya sin códigos (`sin_codigos`).
    """
    python = os.environ.get("SECRETARIA_HERMES_PYTHON") or str(
        Path.home() / ".hermes/hermes-agent/venv/bin/python")
    entorno = {**os.environ, "HERMES_HOME": os.environ.get("HERMES_HOME") or str(
        Path.home() / ".hermes/profiles/secretaria-upc")}
    datos = json.dumps({"chat": str(chat), "hilo": None if hilo is None else str(hilo),
                        "texto": sin_codigos(texto)}, ensure_ascii=False)
    try:
        proceso = subprocess.run([python, "-c", _REFLEJAR], input=datos, capture_output=True,
                                 text=True, timeout=60, env=entorno)
    except (OSError, subprocess.SubprocessError):
        return False
    return proceso.returncode == 0


__all__ = ["ACTIVO", "AUTO", "Ajustes", "AjustesInvalidos", "Canal", "CanalBot", "GRUPO_DE_TEMA",
           "Linea", "NIVELES", "NOMBRES_NIVEL", "ORDEN_GRUPOS", "PASIVO", "Repartidor", "Tema",
           "URGENTE", "ZONA", "anotar_fallo", "clasificar", "codigo_de", "coste",
           "cuesta_esperar",
           "en_silencio", "extraer_plazos", "guardar_ajustes", "hermes_reflejar", "nivel",
           "ruta_ajustes", "sin_codigos", "sin_push"]
