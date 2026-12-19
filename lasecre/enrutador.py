"""Enrutador Q2: a qué clase y canal va cada aviso, sin modelo (0 tokens).

Cada `eventos.Evento` cae en una de seis clases, por reglas fijas y en este
orden (la primera que encaja gana):

1. `efimero_secreto`: un código 2FA u OTP (`evento.copiar`). Solo push: nunca
   va al chat, a la sesión, al digest ni a disco, y el destino no lo nombra.
2. `telemetria_bandeja`: lo resuelto (un cron que vuelve, una entrega que se
   cierra), la telemetría de la caja y el hilo de T3 que termina sin pregunta
   ni fallo. A la bandeja, sin interrumpir.
3. `tarea_verificable`: entregas de un módulo, un PR propio, CI rojo en
   una rama activa y tareas de Todoist con fecha. Algo que se puede comprobar
   hecho o no. Con plazo confirmado a menos de 48 h o un plazo movido va
   directo al chat; si queda lejos, al digest de su grupo, y siempre con un
   siguiente paso («Bajar enunciado» o «Ya la entregué»).
4. `decision_humana`: lo que solo la persona puede decidir (correo personal urgente,
   invitación, factura o dinero, un login inesperado, un `necesito`, la
   pregunta o el fallo de un hilo de T3). Al chat.
5. `seguimiento_lazo`: un lazo abierto que espera la respuesta de otro.
6. `agrupable_digest`: lo informativo que puede esperar y se agrupa con lo de
   su tema (`clave_grupo_digest`): el de quien lo produce, `correo`, `lazos`…

El contrato de verificadores (`Verificador`, `ResultadoVerificacion`,
`RegistroVerificadores`) es la base de los packs de la comunidad: cada fuente
registra una función que dice si una tarea está `hecho`, `pendiente` o
`desconocido`, y lo que la persona declara queda como `declarada`, nunca como
`hecho`. Un verificador que falla da `desconocido`, nunca un estado inventado.

Solo biblioteca estándar; sin red.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Callable, Protocol

from lasecre import eventos

CLASES = ("tarea_verificable", "decision_humana", "seguimiento_lazo",
          "agrupable_digest", "telemetria_bandeja", "efimero_secreto")
CANALES = ("chat", "bandeja", "digest", "solo_push")
ACCIONES = ("bajar_enunciado", "abrir_hilo_t3", "declarar_entregada", "crear_borrador",
            "responder", "ver_fallo", "marcar_hecho", "abrir_pr")
ESTADOS_VERIFICACION = ("hecho", "pendiente", "desconocido", "declarada")

# Menos de esto hasta el plazo no espera al digest.
HORAS_CERCA = 48.0
_EMOJI = re.compile("[\U0001F000-\U0001FAFF☀-➿⭐⭕‼⁉]")
_INVITACION = re.compile(r"\binvitaci[oó]n\b|\bte invita\b|\bconvocatoria\b|\binvite\b", re.I)
_DINERO = re.compile(r"\bfactura\w*|\bcobr\w*|\bcargos?\b|\bpagos?\b|\bpagar\b|\brecibos?\b|"
                     r"\breembolso\b|\bimporte\b|\btransferencia\b|€", re.I)
_LOGIN = re.compile(r"inicio de sesi[oó]n|\blogin\b|\bacceso\b|alguien ha (entrado|accedido)|"
                    r"nuevo dispositivo|si no has sido t[uú]", re.I)
_NECESITO = re.compile(r"^\s*necesito\b", re.I)


# --- el contrato -------------------------------------------------------------------


@dataclass(frozen=True)
class SiguientePaso:
    etiqueta: str          # español natural, sin «;» ni emojis
    accion: str            # una de ACCIONES
    parametros: dict = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.etiqueta.strip() or ";" in self.etiqueta or _EMOJI.search(self.etiqueta):
            raise ValueError(f"etiqueta no válida: {self.etiqueta!r}")
        if self.accion not in ACCIONES:
            raise ValueError(f"acción desconocida: {self.accion!r}")


@dataclass(frozen=True)
class DestinoAviso:
    clase: str
    canal: str
    reflejar_en_sesion: bool
    siguiente_paso: SiguientePaso | None
    clave_grupo_digest: str
    motivo: str

    def __post_init__(self) -> None:
        if self.clase not in CLASES:
            raise ValueError(f"clase desconocida: {self.clase!r}")
        if self.canal not in CANALES:
            raise ValueError(f"canal desconocido: {self.canal!r}")


PASO_YA_ENTREGADA = SiguientePaso("Ya la entregué", "declarar_entregada")


def _destino(clase: str, canal: str, motivo: str, *, paso: SiguientePaso | None = None,
             grupo: str = "") -> DestinoAviso:
    # Lo que va al chat queda en la sesión para que la secre sepa de qué se habla.
    return DestinoAviso(clase=clase, canal=canal, reflejar_en_sesion=canal == "chat",
                        siguiente_paso=paso, clave_grupo_digest=grupo if canal == "digest" else "",
                        motivo=motivo)


# --- utilidades --------------------------------------------------------------------


def _horas_hasta_plazo(contexto: dict, ahora: datetime) -> float | None:
    """Horas hasta el plazo confirmado del contexto (None si no lo hay)."""
    plazo = contexto.get("plazo")
    if not isinstance(plazo, dict) or not plazo.get("plazo_confirmado"):
        return None
    return eventos.horas_hasta(plazo.get("vence") if isinstance(plazo.get("vence"), str) else None,
                               ahora)


def _cerca(horas: float | None) -> bool:
    return horas is not None and horas < HORAS_CERCA


def _grupo_digest(contexto: dict) -> str:
    """Con qué se agrupa en el digest: lo dice quien produce el evento
    (`contexto.grupo_digest`, p. ej. una asignatura); si no, la agenda."""
    return str(contexto.get("grupo_digest") or "").strip()[:80] or "agenda"


def _texto(evento: eventos.Evento) -> str:
    return f"{evento.titulo} {evento.resumen}"


# --- las reglas ----------------------------------------------------------------------


def _entrega(evento: eventos.Evento, contexto: dict, horas: float | None) -> DestinoAviso:
    tipo = contexto.get("tipo_cambio", "")
    parametros = {"clave": evento.clave, "url": evento.url_externa,
                  "asignatura": contexto.get("asignatura", ""), "fuente": contexto.get("fuente", "")}
    if tipo == "nueva":
        paso = SiguientePaso("Bajar enunciado", "bajar_enunciado", parametros)
    else:
        paso = SiguientePaso(PASO_YA_ENTREGADA.etiqueta, PASO_YA_ENTREGADA.accion, parametros)
    if tipo == "plazo_movido":
        return _destino("tarea_verificable", "chat", "plazo movido de una entrega", paso=paso)
    if _cerca(horas):
        return _destino("tarea_verificable", "chat", "entrega con plazo a menos de 48 h", paso=paso)
    return _destino("tarea_verificable", "digest", "entrega con plazo lejano, se agrupa",
                    paso=paso, grupo=_grupo_digest(contexto))


def _ci(evento: eventos.Evento, contexto: dict) -> DestinoAviso:
    if contexto.get("rama_activa") is False:
        return _destino("telemetria_bandeja", "bandeja", "CI rojo en una rama que no está activa")
    url = contexto.get("run_url") or evento.url_externa
    paso = SiguientePaso("Ver el fallo", "ver_fallo",
                         {"clave": evento.clave, "url": url, "repo": contexto.get("repo", ""),
                          "rama": contexto.get("rama", "")})
    return _destino("tarea_verificable", "chat", "CI rojo en una rama activa", paso=paso)


def _t3(evento: eventos.Evento, contexto: dict) -> DestinoAviso:
    estado = contexto.get("estado", "")
    parametros = {"threadId": contexto.get("threadId", ""), "url": evento.url_externa}
    if estado in ("pregunta", "aprobacion"):
        return _destino("decision_humana", "chat", "un hilo de T3 pregunta o pide aprobación",
                        paso=SiguientePaso("Abrir el hilo", "abrir_hilo_t3", parametros))
    if estado == "fallo":
        return _destino("decision_humana", "chat", "un hilo de T3 ha fallado",
                        paso=SiguientePaso("Ver el fallo", "ver_fallo", parametros))
    return _destino("telemetria_bandeja", "bandeja", "hilo de T3 sin pregunta ni fallo")


def _todoist(evento: eventos.Evento, horas: float | None) -> DestinoAviso:
    paso = SiguientePaso("Ya está hecho", "marcar_hecho", {"clave": evento.clave})
    if _cerca(horas):
        return _destino("tarea_verificable", "chat", "tarea de Todoist a menos de 48 h", paso=paso)
    return _destino("tarea_verificable", "digest", "tarea de Todoist con fecha lejana",
                    paso=paso, grupo="todoist")


def _lazo(evento: eventos.Evento) -> DestinoAviso:
    paso = SiguientePaso("Preparar un recordatorio", "crear_borrador", {"clave": evento.clave})
    if evento.urgencia in ("alta", "critica"):
        return _destino("seguimiento_lazo", "chat", "lazo abierto que corre prisa", paso=paso)
    return _destino("seguimiento_lazo", "digest", "lazo abierto esperando a otro",
                    paso=paso, grupo="lazos")


def _decision_correo(evento: eventos.Evento, motivo: str) -> DestinoAviso:
    return _destino("decision_humana", "chat", motivo,
                    paso=SiguientePaso("Preparar respuesta", "crear_borrador", {"clave": evento.clave}))


def clasificar(evento: eventos.Evento, *, ahora: datetime | None = None) -> DestinoAviso:
    """La clase y el canal de un evento. Pura y determinista: con el mismo
    evento y el mismo `ahora`, el mismo destino."""
    ahora = ahora or datetime.now(timezone.utc)
    contexto = evento.contexto or {}

    if evento.copiar is not None:
        return _destino("efimero_secreto", "solo_push", "código de un solo uso")
    if evento.estado == "resuelto":
        return _destino("telemetria_bandeja", "bandeja", "aviso resuelto")

    horas = _horas_hasta_plazo(contexto, ahora)
    if (contexto.get("tipo_cambio") in eventos.TIPOS_ENTREGA and isinstance(contexto.get("plazo"), dict)
            and evento.grupo == "agenda"):
        return _entrega(evento, contexto, horas)
    if evento.origen == "ci" and contexto.get("rama"):
        return _ci(evento, contexto)
    if contexto.get("tipo") == "pr" or evento.clave.startswith("pr:"):
        return _destino("tarea_verificable", "chat", "PR propio",
                        paso=SiguientePaso("Ver el PR", "abrir_pr",
                                           {"clave": evento.clave, "url": evento.url_externa}))
    if evento.origen == "todoist" and horas is not None:
        return _todoist(evento, horas)
    if evento.grupo == "t3" and evento.origen == "t3":
        return _t3(evento, contexto)
    if evento.origen == "lazos" or contexto.get("lazo"):
        return _lazo(evento)

    if contexto.get("necesito") or _NECESITO.match(evento.titulo):
        return _destino("decision_humana", "chat", "La persona tiene que hacer algo")
    if evento.grupo == "cuentas":
        if evento.urgencia in ("alta", "critica") or _LOGIN.search(_texto(evento)):
            return _destino("decision_humana", "chat", "acceso o cuenta que pide revisión")
        return _destino("telemetria_bandeja", "bandeja", "aviso de cuenta sin prisa")
    if evento.grupo == "correo":
        if _INVITACION.search(_texto(evento)):
            return _decision_correo(evento, "invitación")
        if _DINERO.search(_texto(evento)):
            return _decision_correo(evento, "factura o dinero")
        if evento.urgencia in ("alta", "critica"):
            return _decision_correo(evento, "correo personal urgente")
        return _destino("agrupable_digest", "digest", "correo que puede esperar", grupo="correo")

    if evento.grupo in ("caja", "ci") or evento.origen == "cron" or contexto.get("informativo"):
        if evento.urgencia == "critica":
            return _destino("decision_humana", "chat", "fallo crítico de la caja")
        return _destino("telemetria_bandeja", "bandeja", "telemetría de la caja")
    if evento.grupo == "agenda":
        if _cerca(horas) or evento.urgencia in ("alta", "critica"):
            return _destino("decision_humana", "chat", "algo de agenda que no espera")
        return _destino("agrupable_digest", "digest", "aviso informativo que puede esperar",
                        grupo=_grupo_digest(contexto))
    if evento.urgencia in ("alta", "critica"):
        return _destino("decision_humana", "chat", "urgente sin regla propia")
    return _destino("agrupable_digest", "digest", "informativo sin regla propia",
                    grupo=evento.grupo)


# --- verificadores ---------------------------------------------------------------------


@dataclass(frozen=True)
class ResultadoVerificacion:
    estado: str            # uno de ESTADOS_VERIFICACION
    evidencia: str
    fuente: str
    verificado_en: str     # ISO con zona

    def __post_init__(self) -> None:
        if self.estado not in ESTADOS_VERIFICACION:
            raise ValueError(f"estado de verificación desconocido: {self.estado!r}")


class Verificador(Protocol):
    def __call__(self, contexto: dict) -> ResultadoVerificacion: ...


class RegistroVerificadores:
    """Los verificadores por nombre. Un pack de la comunidad registra los suyos
    con `registrar`; ninguno puede pisar a otro."""

    def __init__(self, reloj: Callable[[], datetime] | None = None) -> None:
        self._reloj = reloj or (lambda: datetime.now(timezone.utc))
        self._verificadores: dict[str, Verificador] = {}

    def registrar(self, nombre: str, fn: Verificador) -> None:
        if not isinstance(nombre, str) or not nombre.strip():
            raise ValueError("el verificador necesita nombre")
        if not callable(fn):
            raise TypeError(f"el verificador «{nombre}» no es una función")
        if nombre in self._verificadores:
            raise ValueError(f"ya hay un verificador «{nombre}»")
        self._verificadores[nombre] = fn

    def nombres(self) -> tuple[str, ...]:
        return tuple(sorted(self._verificadores))

    def _desconocido(self, nombre: str, evidencia: str) -> ResultadoVerificacion:
        return ResultadoVerificacion("desconocido", evidencia, nombre, self._reloj().isoformat())

    def verificar(self, nombre: str, contexto: dict) -> ResultadoVerificacion:
        """El resultado del verificador, o `desconocido` si no existe, falla o
        devuelve algo que no es un `ResultadoVerificacion`."""
        fn = self._verificadores.get(nombre)
        if fn is None:
            return self._desconocido(nombre, "no hay verificador con ese nombre")
        try:
            resultado = fn(contexto)
        except Exception:  # noqa: BLE001 — falla seguro; el texto puede llevar secretos
            return self._desconocido(nombre, "el verificador ha fallado")
        if not isinstance(resultado, ResultadoVerificacion):
            return self._desconocido(nombre, "el verificador no ha dado un resultado válido")
        return resultado

    def declarar_hecho(self, *, fuente: str = "dueno",
                       evidencia: str = "El dueño dice que ya está hecho") -> ResultadoVerificacion:
        """Lo que alguien declara: `declarada`, que no es `hecho` comprobado."""
        return ResultadoVerificacion("declarada", evidencia, fuente, self._reloj().isoformat())


