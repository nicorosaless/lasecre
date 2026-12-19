"""Botones de acción de las tarjetas (plan `docs/plan-secre-una/plan.md`, 2.5).

Un botón de acción lleva `callback_data` «s:<acción>:<ficha>». La ficha son 10
caracteres aleatorios y apunta a una fila de la tabla `acciones` del libro de
tarjetas (`tarjetas.sqlite3`): acción, tarjeta, datos, caducidad y
`usada_en`. Todo cabe en los 64 bytes que admite Telegram.

- **Un solo uso.** La ficha se reclama (`usada_en`) antes de hacer nada; dos
  pulsaciones seguidas no contestan dos veces. Si el dominio falla por algo
  que se arregla solo (T3 caído), se suelta y el botón sigue valiendo. Si
  falla porque ya no hay nada que hacer (la pregunta ya se contestó en la
  app), se queda gastada.
- **Caduca.** Por defecto a las 48 horas, lo que Telegram deja editar un
  mensaje.
- **Solo el dueño.** `resolver` recibe quién pulsa y quién es el dueño, y no
  hace nada si no coinciden o si no hay dueño. El plugin lo comprueba
  también antes de llamar: la comprobación no depende de un método privado
  de Hermes.
- **Repintar no cambia la ficha.** La tarjeta de un hilo se repinta a menudo;
  `crear` devuelve la ficha viva que ya hubiera para la misma acción, tarjeta
  y datos. Si no, el teclado cambiaría en cada pasada y la tarjeta se
  editaría sin motivo.

Acciones de la fase 4, sobre un hilo de T3 con el cliente inyectado
(`llamar(herramienta, **args)`, el del cliente de T3 del módulo):

- `responder`: `t3_pending_request(action: respond)` con la opción elegida,
  el mismo camino que usa la secre cuando la persona contesta por texto.
- `parar`: `t3_thread_interrupt`.

Acciones de la fase 5, sobre una solicitud de aprobación de la secre con el
resolutor inyectado (`aprobar`, `lasecre.aprobaciones.Resolutor`):
`aprobar`, `sesion` (🕐 Esta sesión) y `rechazar`. La ficha lleva el id y la
huella de la solicitud; quien comprueba que coinciden es el resolutor. Si
dice que no hay nada que hacer (`NoVale`), la ficha se queda gastada y, si
la solicitud ya está cerrada, `quitar` pide quitar los botones de la tarjeta.
Al aprobar o rechazar se gastan también los demás botones de esa tarjeta.

Acción de la fase 6, `siguiente` (un botón de siguiente paso de una respuesta,
`lasecre.siguientes`): no hace nada en el dominio. Gasta su ficha y las de
las otras opciones de la misma respuesta, y devuelve en `texto` lo que el
plugin mete en la conversación como si la persona lo hubiera escrito.

Las acciones de la fase 12 (aplicar, descartar o ver una propuesta a las
fichas) salieron al laboratorio con las propuestas en el paso 3 del plan de
reducción: un botón viejo de esos responde «Este botón ya no sirve».

Las aprobaciones de permisos de un hilo de T3 no tienen botón: la herramienta
`t3_pending_request` responde preguntas, pero no puede aprobar una petición
de permiso. Esa tarjeta sigue con «Abrir en T3».

Sin red ni Hermes aquí.
"""

from __future__ import annotations

import json
import logging
import re
import secrets
import string
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable, Protocol
from zoneinfo import ZoneInfo

logger = logging.getLogger(__name__)

from lasecre import tarjetas
from lasecre.instancia import zona_local

ZONA = zona_local()
PREFIJO = "s:"
LARGO_FICHA = 10
ALFABETO = string.ascii_letters + string.digits
MAX_BYTES = 64
CADUCA = timedelta(hours=48)
ACCIONES = ("responder", "parar")
SIGUIENTE = "siguiente"
APROBACIONES = ("aprobar", "sesion", "rechazar")
_ACCION = re.compile(r"^[a-z]{1,20}$")
# T3 ya no tiene esa petición: se contestó en la app, o el hilo acabó.
_YA_NO = re.compile(r"unknown pending|pending request.*(not found|unknown|no longer)|"
                    r"not pending|no pending|already (answered|resolved|responded)", re.I)

_ESQUEMA = """
CREATE TABLE IF NOT EXISTS acciones (
    ficha TEXT PRIMARY KEY,
    accion TEXT NOT NULL,
    tarjeta TEXT NOT NULL,
    datos TEXT NOT NULL,
    creada TEXT NOT NULL,
    caduca TEXT NOT NULL,
    usada_en TEXT
)
"""


class ClienteT3(Protocol):
    def llamar(self, herramienta: str, **argumentos) -> dict: ...


class NoVale(Exception):
    """No hay nada que hacer con esta ficha: se queda gastada. `quitar`, si
    además la tarjeta debe perder los botones (la solicitud ya está cerrada)."""

    def __init__(self, mensaje: str, quitar: bool = False) -> None:
        super().__init__(mensaje)
        self.quitar = quitar


# `aprobar(acción, datos, quien, ahora, tarjeta) -> línea` (`aprobaciones.Resolutor`).
Aprobador = Callable[..., str]


@dataclass(frozen=True)
class Accion:
    ficha: str
    accion: str
    tarjeta: str
    datos: dict
    creada: datetime
    caduca: datetime
    usada_en: datetime | None = None


@dataclass(frozen=True)
class Resultado:
    """Lo que ha pasado. `aviso` va en el globo de la pulsación; `linea`, al
    final de la tarjeta («Has respondido «Sí» a las 18:52»); `html`, la tarjeta
    entera ya con esa línea y sin botones (vacío si no está en el libro)."""

    ok: bool
    aviso: str
    accion: str = ""
    tarjeta: str = ""
    linea: str = ""
    html: str = ""
    # Sin hacer nada, la tarjeta pierde igual los botones (ya no valen).
    quitar: bool = False
    # Fase 6 (`siguiente`): lo que entra en la conversación y en qué chat.
    texto: str = ""
    chat: str = ""


def callback_de(accion: str, ficha: str) -> str:
    texto = f"{PREFIJO}{accion}:{ficha}"
    if len(texto.encode()) > MAX_BYTES:
        raise ValueError(f"callback_data de más de {MAX_BYTES} bytes: {texto!r}")
    return texto


def partir(callback: str) -> tuple[str, str] | None:
    """`(acción, ficha)` de un «s:<acción>:<ficha>», o None si no lo es."""
    if not (callback or "").startswith(PREFIJO):
        return None
    partes = callback[len(PREFIJO):].split(":")
    if len(partes) != 2 or not _ACCION.match(partes[0]) or len(partes[1]) != LARGO_FICHA:
        return None
    return partes[0], partes[1]


def _escapar(texto: str) -> str:
    import html

    return html.escape(texto, quote=False)


def _hora(instante: datetime) -> str:
    return f"{instante.astimezone(ZONA):%H:%M}"


class Botones:
    """La tabla `acciones`, dentro de `tarjetas.sqlite3`."""

    def __init__(self, raiz: Path | str) -> None:
        self.libro = tarjetas.Libro(raiz)

    def crear(self, accion: str, tarjeta: str, datos: dict, ahora: datetime,
              caduca: timedelta = CADUCA) -> str:
        """El `callback_data` de un botón. Reutiliza la ficha viva que ya haya
        para la misma acción, tarjeta y datos."""
        if not _ACCION.match(accion or ""):
            raise ValueError(f"acción de botón no válida: {accion!r}")
        callback_de(accion, "x" * LARGO_FICHA)  # que quepa antes de apuntar nada
        crudo = json.dumps(datos, sort_keys=True, ensure_ascii=False)
        with self.libro.conexion() as conexion:
            conexion.execute(_ESQUEMA)
            for ficha, hasta in conexion.execute(
                    "SELECT ficha, caduca FROM acciones WHERE accion = ? AND tarjeta = ?"
                    " AND datos = ? AND usada_en IS NULL", (accion, tarjeta, crudo)):
                if datetime.fromisoformat(hasta) > ahora + caduca / 2:
                    return callback_de(accion, ficha)
            ficha = "".join(secrets.choice(ALFABETO) for _ in range(LARGO_FICHA))
            conexion.execute(
                "INSERT INTO acciones (ficha, accion, tarjeta, datos, creada, caduca)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (ficha, accion, tarjeta, crudo, ahora.isoformat(), (ahora + caduca).isoformat()))
        return callback_de(accion, ficha)

    def leer(self, callback: str) -> Accion | None:
        partes = partir(callback)
        if partes is None:
            return None
        with self.libro.conexion() as conexion:
            conexion.execute(_ESQUEMA)
            crudo = conexion.execute(
                "SELECT ficha, accion, tarjeta, datos, creada, caduca, usada_en FROM acciones"
                " WHERE ficha = ?", (partes[1],)).fetchone()
        if crudo is None or crudo[1] != partes[0]:
            return None
        return Accion(crudo[0], crudo[1], crudo[2], json.loads(crudo[3]),
                      datetime.fromisoformat(crudo[4]), datetime.fromisoformat(crudo[5]),
                      datetime.fromisoformat(crudo[6]) if crudo[6] else None)

    def _reclamar(self, ficha: str, ahora: datetime) -> bool:
        with self.libro.conexion() as conexion:
            cursor = conexion.execute("UPDATE acciones SET usada_en = ? WHERE ficha = ?"
                                      " AND usada_en IS NULL", (ahora.isoformat(), ficha))
            return cursor.rowcount == 1

    def gastar_tarjeta(self, tarjeta: str, ahora: datetime) -> int:
        """Gasta todas las fichas vivas de una tarjeta (una aprobación ya
        resuelta, por texto o por otro botón). Devuelve cuántas."""
        with self.libro.conexion() as conexion:
            conexion.execute(_ESQUEMA)
            cursor = conexion.execute("UPDATE acciones SET usada_en = ? WHERE tarjeta = ?"
                                      " AND usada_en IS NULL", (ahora.isoformat(), tarjeta))
            return cursor.rowcount

    def _soltar(self, ficha: str) -> None:
        with self.libro.conexion() as conexion:
            conexion.execute("UPDATE acciones SET usada_en = NULL WHERE ficha = ?", (ficha,))

    def resolver(self, callback: str, quien: int, dueno: int, ahora: datetime,
                 t3: ClienteT3, aprobar: Aprobador | None = None) -> Resultado:
        """Gasta la ficha y hace la acción en el dominio."""
        if not dueno or quien != dueno:
            return Resultado(False, "Solo puede contestar el dueño de la secre")
        accion = self.leer(callback)
        if accion is None:
            return Resultado(False, "Este botón ya no sirve")
        es_aprobacion = accion.accion in APROBACIONES
        if accion.usada_en is not None:
            return Resultado(False, "Ya estaba hecho", accion.accion, accion.tarjeta,
                             quitar=es_aprobacion)
        if ahora >= accion.caduca:
            return Resultado(False, "Este botón ha caducado. Contéstale por texto o en T3.",
                             accion.accion, accion.tarjeta, quitar=es_aprobacion)
        if es_aprobacion:
            return self._aprobacion(accion, quien, ahora, aprobar)
        if accion.accion == SIGUIENTE:
            return self._siguiente(accion, ahora)
        if accion.accion not in ACCIONES:
            return Resultado(False, "Este botón ya no sirve", accion.accion, accion.tarjeta)
        if not self._reclamar(accion.ficha, ahora):
            return Resultado(False, "Ya estaba hecho", accion.accion, accion.tarjeta)
        try:
            linea = _EJECUTORES[accion.accion](t3, accion.datos)
        except Exception as error:  # noqa: BLE001 — T3 y la red: se dice, no se cae
            if _YA_NO.search(str(error)):
                return Resultado(False, "El hilo ya no espera esa respuesta", accion.accion,
                                 accion.tarjeta)
            logger.warning("botones: no se pudo hablar con T3 (%s)", accion.accion, exc_info=error)
            self._soltar(accion.ficha)
            return Resultado(False, "No he podido hablar con T3. Prueba otra vez o contesta allí.",
                             accion.accion, accion.tarjeta)
        linea = f"{linea} a las {_hora(ahora)}"
        html = self._cerrar_tarjeta(accion, linea, ahora)
        return Resultado(True, linea, accion.accion, accion.tarjeta, linea, html)

    def _aprobacion(self, accion: Accion, quien: int, ahora: datetime,
                    aprobar: Aprobador | None) -> Resultado:
        """Aprobar, «esta sesión» o rechazar una solicitud de la secre."""
        if aprobar is None:  # sin resolutor la ficha no se toca: sigue valiendo
            return Resultado(False, "Ahora no puedo con este botón: contéstame «vale» o «no»",
                             accion.accion, accion.tarjeta)
        if not self._reclamar(accion.ficha, ahora):
            return Resultado(False, "Ya estaba hecho", accion.accion, accion.tarjeta, quitar=True)
        try:
            linea = aprobar(accion.accion, accion.datos, quien, ahora, accion.tarjeta)
        except NoVale as error:
            if error.quitar:
                self.gastar_tarjeta(accion.tarjeta, ahora)
            return Resultado(False, str(error), accion.accion, accion.tarjeta,
                             quitar=error.quitar)
        except Exception as error:  # noqa: BLE001 — el almacén ocupado: se puede reintentar
            logger.warning("botones: no se pudo aplicar la aprobación", exc_info=error)
            self._soltar(accion.ficha)
            return Resultado(False, "No he podido aplicarlo. Contéstame «vale» o «no».", accion.accion, accion.tarjeta)
        self.gastar_tarjeta(accion.tarjeta, ahora)
        html = self._cerrar_tarjeta(accion, linea, ahora)
        return Resultado(True, linea, accion.accion, accion.tarjeta, linea, html)

    def _siguiente(self, accion: Accion, ahora: datetime) -> Resultado:
        """Un botón de siguiente paso: una opción, una vez, y las demás fuera."""
        if not self._reclamar(accion.ficha, ahora):
            return Resultado(False, "Ya estaba hecho", accion.accion, accion.tarjeta, quitar=True)
        self.gastar_tarjeta(accion.tarjeta, ahora)
        texto = str(accion.datos.get("texto") or "").strip()
        if not texto:
            return Resultado(False, "Este botón ya no sirve", accion.accion, accion.tarjeta,
                             quitar=True)
        corto = texto if len(texto) <= 60 else texto[:59] + "…"
        return Resultado(True, f"«{corto}»", accion.accion, accion.tarjeta, texto=texto,
                         chat=str(accion.datos.get("chat") or ""))

    def _cerrar_tarjeta(self, accion: Accion, linea: str, ahora: datetime) -> str:
        """La tarjeta, con la línea de lo hecho y sin botones; en el libro, resuelta."""
        try:
            fila = self.libro.buscar(accion.tarjeta)
        except Exception:  # noqa: BLE001 — sin libro, solo se quitan los botones
            return ""
        if fila is None or not fila.texto:
            return ""
        html = f"{fila.texto}\n{_escapar(linea)}"
        contexto = dict(fila.contexto)
        if accion.accion == "parar":
            contexto["parado"] = ahora.isoformat()
        self.libro.marcar(accion.tarjeta, html, "resuelto", ahora, contexto=contexto)
        return html


def _responder(t3: ClienteT3, datos: dict) -> str:
    t3.llamar("t3_pending_request", action="respond", threadId=datos["threadId"],
              requestId=datos["requestId"],
              answers={datos["questionId"]: datos["respuesta"]})
    return f"Has respondido «{datos.get('etiqueta') or datos['respuesta']}»"


def _parar(t3: ClienteT3, datos: dict) -> str:
    t3.llamar("t3_thread_interrupt", threadId=datos["threadId"],
              reason="La persona lo ha parado desde Telegram")
    return "Parado"


_EJECUTORES = {"responder": _responder, "parar": _parar}


__all__ = ["ACCIONES", "APROBACIONES", "Accion", "Botones", "CADUCA", "NoVale", "PREFIJO",
           "Resultado", "SIGUIENTE", "callback_de", "partir"]
