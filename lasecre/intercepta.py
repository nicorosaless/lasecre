"""Qué hacer con un mensaje del propietario antes de que lo vea nadie más.

Este módulo es el cerebro del hook `pre_gateway_dispatch` y no importa Hermes:
recibe texto, remitente e instante, y devuelve un veredicto. El plugin lo
traduce a `{"action": "skip"}` y a la resolución del clarify.

Dos decisiones que no son obvias:

**Se falla cerrado.** Si hay una ventana 2FA abierta para el propietario y algo
revienta a mitad del proceso, el veredicto sigue siendo `skip`. El hook de
Hermes falla abierto (`gateway/run.py:14418-14420`), y fallar abierto aquí
significa mandar seis dígitos al LLM, a `state.db` y a `gateway.log`.

**El 2FA gana a la aprobación.** Un mensaje puede llevar las dos cosas ("sí,
314159"); el código es el que caduca en minutos y el que no puede repetirse.

**Un dato recogido se borra del chat.** El veredicto lleva `borrar`: el plugin
quita el mensaje de la persona con `deleteMessage` para que el código no se quede en
la conversación. Si el mensaje parece un código pero no se sabe cuál (dos
candidatos), tampoco pasa al modelo: se traga, se borra y `aviso` le pide a
La persona que lo mande solo.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timedelta

from lasecre.almacen import Almacen, EstadoSolicitud, Solicitud, TipoSolicitud
from lasecre.buzon import Buzon
from lasecre.datos import DESCRIPCION, Formato, extraer, parece_codigo
from lasecre.dosfa import DosFARechazado, RedactorDosFA
from lasecre.permisos import Accion, AprobacionRechazada

SI = frozenset(
    {"si", "s", "ok", "okay", "vale", "aprobar", "apruebo", "aprobado", "dale", "adelante", "venga"}
)
NO = frozenset(
    {"no", "n", "nope", "rechazar", "rechazo", "rechazado", "cancelar", "cancela", "para", "nada"}
)

_PALABRAS = re.compile(r"[a-z0-9]+")

# Una respuesta a «¿apruebo X?» es corta. Un párrafo es otra cosa.
MAX_PALABRAS_RESPUESTA = 4


@dataclass(frozen=True, slots=True)
class Veredicto:
    """Lo que el hook debe devolver. Nunca contiene el texto del mensaje."""

    accion: str
    razon: str = ""
    solicitud_id: str | None = None
    clarify_id: str | None = None
    # Quitar el mensaje de la persona del chat (llevaba, o parecía llevar, un dato).
    borrar: bool = False
    # Lo que hay que contestarle a la persona, sin citar nada de su mensaje.
    aviso: str | None = None

    @property
    def consumido(self) -> bool:
        return self.accion == "skip"


@dataclass(frozen=True, slots=True)
class Parada:
    """Lo que se llevó por delante un `/parar`."""

    tareas: tuple[str, ...]
    solicitudes: tuple[str, ...]
    codigos: int
    vigilancias: tuple[str, ...] = ()


PASA = Veredicto("allow")


def interpretar_respuesta(texto: str) -> bool | None:
    """`True` si es un sí, `False` si es un no, `None` si no responde nada.

    Las dos direcciones no se leen igual, y eso es deliberado. Un «no» de más
    cuesta una repetición; un «sí» de más entrega, envía o borra algo que no
    se puede deshacer. Así que:

    - un **no** vale en cualquier posición de un mensaje corto;
    - un **sí** inicia un mensaje corto o una confirmación enfática conocida;
    - una pregunta (`?`) no es una respuesta.

    Sin esta asimetría, «¿y qué pasa si lo entregas?» aprobaba la entrega.
    """
    limpio = _sin_tildes(texto).lower()
    if "?" in limpio or "¿" in limpio:
        return None
    palabras = _PALABRAS.findall(limpio)
    if not palabras or len(palabras) > MAX_PALABRAS_RESPUESTA:
        return None
    if set(palabras) & NO:
        return False
    # Confirmaciones enfáticas habituales, sin aceptar condicionales.
    if re.fullmatch(r"que si(?: (?:cojones|joder|ya|por favor))?", " ".join(palabras)):
        return True
    if palabras[0] in SI:
        return True
    return None


class Interceptor:
    """Decide sobre cada mensaje entrante y mantiene la sesión del propietario."""

    # Cuánto recuerda en memoria un dato entregado, para taparlo exactamente
    # en lo que ve el modelo justo después (`datos.tapar_valores`). Nunca en
    # disco: es la misma memoria en la que ya estuvo al leer el mensaje.
    RECUERDO = timedelta(seconds=120)

    def __init__(self, almacen: Almacen, buzon: Buzon, propietario: int) -> None:
        self.almacen = almacen
        self.buzon = buzon
        self.propietario = propietario
        self._entregados: list[tuple[datetime, str]] = []

    def entregados(self, ahora: datetime) -> list[str]:
        """Los datos depositados en los últimos `RECUERDO`; los viejos se olvidan."""
        self._entregados = [(t, v) for t, v in self._entregados if ahora - t <= self.RECUERDO]
        return [v for _t, v in self._entregados]

    # --- entrada ----------------------------------------------------------

    def recordar(
        self, session_key: str, chat_id: str, remitente_id: int, ahora: datetime
    ) -> None:
        """Anota dónde escribirle. Solo el propietario cuenta."""
        if remitente_id != self.propietario:
            return
        self.almacen.recordar_sesion(session_key, chat_id, remitente_id, ahora)

    def procesar(self, texto: str, remitente_id: int, ahora: datetime) -> Veredicto:
        hay_2fa = False
        try:
            pendientes = [
                s
                for s in self.almacen.pendientes(ahora)
                if s.propietario == remitente_id
            ]
            hay_2fa = any(s.tipo is TipoSolicitud.DOSFA for s in pendientes)
            # De la más reciente hacia atrás: dos logins encadenados dejan dos
            # ventanas abiertas, y el código que la persona acaba de leer es el de la
            # última que le pidieron.
            ambiguo: Veredicto | None = None
            for solicitud in reversed(pendientes):
                # Una ventana de texto se lo lleva todo: solo si no hay otra
                # espera viva a la que pudiera ir la respuesta (un «no»).
                if solicitud.formato is Formato.TEXTO and len(pendientes) > 1:
                    continue
                if solicitud.tipo is TipoSolicitud.DOSFA:
                    veredicto = self._consumir_codigo(solicitud, texto, remitente_id, ahora)
                    if veredicto is not None and veredicto.razon == "dato ambiguo":
                        # Para esta ventana no vale; quizá sí para otra más vieja.
                        ambiguo = ambiguo or veredicto
                    elif veredicto is not None:
                        return veredicto
            if ambiguo is not None:
                return ambiguo
            permisos = [s for s in pendientes if s.tipo is TipoSolicitud.APROBACION]
            # Una confirmación sin identificador no puede elegir entre dos acciones.
            if len(permisos) == 1:
                veredicto = self._resolver_permiso(
                    permisos[0], texto, remitente_id, ahora
                )
                if veredicto is not None:
                    return veredicto
        except Exception as exc:  # noqa: BLE001 — ver la nota del módulo
            # Si el almacén es lo que reventó, `hay_2fa` puede ser falso por no
            # haber podido leerlo. Un almacén ilegible no demuestra que no haya
            # ventana abierta, así que seis dígitos del propietario se tragan
            # igual: el precio es perder algún mensaje numérico mientras la
            # base esté rota, y el precio del otro camino es un código en el
            # log, en state.db y en el LLM.
            if hay_2fa or parece_codigo(texto):
                return Veredicto(
                    "skip", f"fallo con posible 2FA vivo: {type(exc).__name__}", borrar=True
                )
            return PASA
        return PASA

    # --- parada -----------------------------------------------------------

    def parar(self, ahora: datetime, detalle: str = "parada por Telegram") -> Parada:
        """Corta todo lo vivo: tareas, esperas, pings y códigos sin recoger."""
        tareas = self.almacen.cancelar_todas(ahora, detalle)
        solicitudes = self.almacen.expirar_pendientes(ahora)
        vigilancias = self.almacen.expirar_vigilancias(ahora)
        self.almacen.revocar_sesiones(ahora)  # «🕐 Esta sesión» también se acaba
        codigos = len(self.buzon.vaciar())
        return Parada(
            tareas=tareas,
            solicitudes=solicitudes,
            codigos=codigos,
            vigilancias=vigilancias,
        )

    def redactor(self, ahora: datetime) -> RedactorDosFA:
        """Redactor cargado con las ventanas 2FA vivas ahora mismo."""
        redactor = RedactorDosFA()
        for solicitud in self.almacen.pendientes(ahora, TipoSolicitud.DOSFA):
            redactor.registrar(solicitud.como_sesion_dosfa())
        return redactor

    # --- interno ----------------------------------------------------------

    def _consumir_codigo(
        self, solicitud: Solicitud, texto: str, remitente_id: int, ahora: datetime
    ) -> Veredicto | None:
        if remitente_id != solicitud.propietario or not solicitud.pendiente(ahora):
            return None
        if texto.lstrip().startswith("/"):
            return None  # un comando nunca es el dato
        extraido = extraer(solicitud.formato, texto)
        if extraido.valor is None:
            if not extraido.ambiguo:
                return None
            return Veredicto(
                "skip",
                "dato ambiguo",
                solicitud_id=solicitud.id,
                borrar=True,
                aviso=f"Veo más de un número y no sé cuál es. Mándame {DESCRIPCION[solicitud.formato]}.",
            )
        sesion = solicitud.como_sesion_dosfa()
        try:
            codigo = sesion.aceptar(extraido.valor, remitente_id, ahora)
        except DosFARechazado:
            # El dominio ya se negó (remitente ajeno, ventana muerta). No es
            # nuestro código: que siga su camino normal.
            return None
        self.buzon.depositar(solicitud.id, codigo.revelar(), solicitud.formato)
        self._entregados.append((ahora, codigo.revelar()))
        self.almacen.resolver(solicitud.id, EstadoSolicitud.CONCEDIDA, ahora)
        return Veredicto(
            "skip",
            "dato recogido",
            solicitud_id=solicitud.id,
            clarify_id=solicitud.clarify_id,
            borrar=True,
        )

    def _resolver_permiso(
        self, solicitud: Solicitud, texto: str, remitente_id: int, ahora: datetime
    ) -> Veredicto | None:
        respuesta = interpretar_respuesta(texto)
        if respuesta is None and solicitud.accion is Accion.ENVIAR and not any(c in texto for c in '?¿'):
            frase = " ".join(_PALABRAS.findall(_sin_tildes(texto).lower()))
            # Órdenes inequívocas referidas a la acción de envío pendiente.
            if frase in {"que la envies", "que lo envies", "enviala", "envialo"}:
                respuesta = True
            elif frase == "envia la invitacion" and "invitacion" in _sin_tildes(solicitud.detalle or '').lower():
                respuesta = True
        if respuesta is None:
            return None
        # El dominio de permisos es quien decide, igual que `SesionDosFA` en el
        # otro camino: comprueba que la acción exija aprobación, que el que
        # contesta sea el propietario y que la ventana siga viva.
        permiso = solicitud.como_aprobacion()
        resolver = permiso.conceder if respuesta else permiso.rechazar
        try:
            resolver(permiso.token, remitente_id, ahora)
        except AprobacionRechazada:
            return None
        estado = EstadoSolicitud.CONCEDIDA if respuesta else EstadoSolicitud.RECHAZADA
        if not self.almacen.resolver_si_viva(solicitud.id, estado, ahora):
            # Un botón de la tarjeta (fase 5) la resolvió entre medias: gana
            # el primero y este mensaje sigue su camino.
            return None
        return Veredicto(
            "skip",
            f"aprobacion {estado.value}",
            solicitud_id=solicitud.id,
            clarify_id=solicitud.clarify_id,
        )


def _sin_tildes(texto: str) -> str:
    descompuesto = unicodedata.normalize("NFD", texto)
    return "".join(c for c in descompuesto if unicodedata.category(c) != "Mn")
