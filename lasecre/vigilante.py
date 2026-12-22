"""El hilo que ve una espera nueva y va a preguntar por Telegram.

Vive dentro del proceso del gateway, arrancado desde `register(ctx)`. Es la
mitad que falta del traspaso: el servidor MCP crea la solicitud y se bloquea,
y alguien tiene que darse cuenta y avisar a la persona. Un plugin puede lanzar su
propio hilo (notas §7) y es la vía más directa; el cron no serviría porque su
resolución es de un minuto y la ventana 2FA dura cinco.

Lo específico de Hermes —mandar el mensaje, registrar el clarify— entra
inyectado como `notificar`. Aquí solo está el ciclo: mirar, avisar, marcar.
"""

from __future__ import annotations

import re
import threading
import time
from datetime import datetime
from typing import Callable

from lasecre.datos import DESCRIPCION
from lasecre.almacen import SesionPropietario, Solicitud, TipoSolicitud
from lasecre.intercepta import Interceptor
try:  # privado del autor (la salud de su caja, con sudo): no sale al repo público
    from lasecre.salud import InformeSalud, avisos_de_salud, revisar_unidades
except ImportError:  # pragma: no cover - árbol público
    InformeSalud = avisos_de_salud = revisar_unidades = None
from lasecre.servicio import ahora_utc
from lasecre.vigilancias import (
    EstadoVigilancia,
    Sonda,
    TipoVigilancia,
    Vigilancia,
    comprobar,
)

INTERVALO_POR_DEFECTO = 1.0
BARRIDO_POR_DEFECTO = 300.0
SALUD_POR_DEFECTO = 60.0
MOTOR_POR_DEFECTO = 5.0
LATIDO_POR_DEFECTO = 10.0
# Una pasada puede tardar minutos (la primera tras arrancar pregunta a todas las fuentes) y no
# es una caída; a partir de aquí el hilo se da por atascado y el latido se calla.
ATASCO_MAXIMO = 15 * 60.0

# `notificar(solicitud, sesion) -> clarify_id | None`
Notificador = Callable[[Solicitud, SesionPropietario | None], str | None]
# `cerrar(solicitud, sesion) -> None`, cuando la espera deja de estar viva.
Cerrador = Callable[[Solicitud, SesionPropietario | None], None]
# `avisar_fin(vigilancia, sesion) -> bool`, cuando el objetivo vigilado acabó.
AvisoFin = Callable[[Vigilancia, SesionPropietario | None], bool]
# `avisar_salud(texto, reparada) -> bool`, cuando la caja se cae o se repara
# sola. `reparada` dice si el restart la levantó: entonces la persona no tiene que
# hacer nada y el aviso va al canal de la caja, no a él. Devolver False deja
# el incidente sin contar y se reintenta en la pasada siguiente.
AvisoSalud = Callable[[str, bool], bool]
# `confirmar(vigilancia, sesion) -> bool`, el «👁 vigilando» inicial.
Confirmador = Callable[[Vigilancia, SesionPropietario | None], bool]


def texto_de_vigilancia(vigilancia: Vigilancia) -> str:
    asunto = vigilancia.descripcion or vigilancia.objetivo
    return f"Vigilando «{asunto}». Te aviso cuando acabe."


def texto_de_fin(vigilancia: Vigilancia) -> str:
    resultado = vigilancia.resultado or "ha terminado"
    if vigilancia.descripcion and (m := _FIN_PROCESO.fullmatch(resultado.strip())):
        return f"Ha terminado «{vigilancia.descripcion}» (proceso {m.group(1)})."
    resultado = f"{resultado[:1].upper()}{resultado[1:]}"
    return f"{resultado}: «{vigilancia.descripcion}»." if vigilancia.descripcion else f"{resultado}."


_FIN_PROCESO = re.compile(r"el proceso (\d+) (?:ha terminado|terminó)", re.I)


def texto_de_aviso(solicitud: Solicitud) -> str:
    """Lo que la persona lee en el móvil. Corto: se responde con el pulgar."""
    if solicitud.tipo is TipoSolicitud.DOSFA:
        return (f"Para {solicitud.asunto}, pásame {DESCRIPCION[solicitud.formato]}. "
                "Lo tecleo sin leerlo y borro tu mensaje del chat.")
    # Sin tarjeta (canal sin botones o la tarjeta no ha salido): el mismo
    # texto que la tarjeta y la pregunta al final (`aprobaciones.texto_plano`).
    from lasecre import aprobaciones

    return aprobaciones.texto_plano(solicitud)


class Vigilante:
    """Sondea las solicitudes sin avisar y avisa de cada una, una sola vez."""

    def __init__(
        self,
        interceptor: Interceptor,
        notificar: Notificador,
        intervalo_s: float = INTERVALO_POR_DEFECTO,
        reloj: Callable[[], datetime] = ahora_utc,
        cerrar: Cerrador | None = None,
        cada_barrido_s: float = BARRIDO_POR_DEFECTO,
        avisar_fin: AvisoFin | None = None,
        confirmar: Confirmador | None = None,
        sonda: Sonda | None = None,
        avisar_salud: AvisoSalud | None = None,
        cada_salud_s: float = SALUD_POR_DEFECTO,
        revisar_salud: Callable[[], InformeSalud] | None = None,
        motor=None,
        cada_motor_s: float = MOTOR_POR_DEFECTO,
        cada_latido_s: float = LATIDO_POR_DEFECTO,
        atasco_s: float = ATASCO_MAXIMO,
    ) -> None:
        self.interceptor = interceptor
        self.notificar = notificar
        self.cerrar = cerrar
        self.avisar_fin = avisar_fin
        self.confirmar = confirmar
        self.sonda = sonda or Sonda()
        self.avisar_salud = avisar_salud
        self.revisar_salud = revisar_salud or revisar_unidades
        self.cada_salud_s = cada_salud_s
        # Los triggers v1 (`lasecre.triggers.Motor`): respuestas, remitentes,
        # plazos, eventos, fuentes de módulos y tareas. Sin motor, solo `pid`.
        self.motor = motor
        self.cada_motor_s = cada_motor_s
        self.cada_latido_s = cada_latido_s
        self.atasco_s = atasco_s
        self._paso_desde: float | None = None
        self._ultimo_motor = 0.0
        self._ha_vuelto = False
        self.intervalo_s = intervalo_s
        self.cada_barrido_s = cada_barrido_s
        self.reloj = reloj
        self._parar = threading.Event()
        self._hilo: threading.Thread | None = None
        # Lo que ya se avisó y sigue abierto. Sirve para darse cuenta de cuándo
        # se cierra: una espera resuelta o caducada hay que cerrarla también en
        # el clarify, o el gateway se traga los mensajes siguientes de la persona.
        self._abiertas: set[str] = set()
        self._ultimo_barrido = 0.0
        self._ultima_salud = 0.0
        # Unidad caída -> ya lo contó. Evita un Telegram por minuto mientras el
        # servicio siga muerto; se limpia al volver a `active`.
        self._salud_contada: set[str] = set()

    def paso(self) -> tuple[str, ...]:
        """Una pasada. Devuelve los ids avisados. No lanza nunca.

        Si el aviso falla, la solicitud se queda sin marcar y se reintenta en
        la pasada siguiente: es mejor un aviso repetido que una espera muda de
        cinco minutos que acaba en timeout sin que nadie se enterara.
        """
        ahora = self.reloj()
        avisadas: list[str] = []
        try:
            pendientes = self.interceptor.almacen.sin_avisar(ahora)
            sesion = self.interceptor.almacen.sesion()
        except Exception:  # noqa: BLE001 — el hilo no se muere por una pasada
            return ()
        for solicitud in pendientes:
            try:
                clarify_id = self.notificar(solicitud, sesion)
            except Exception:  # noqa: BLE001 — ver el docstring
                continue
            if clarify_id is None:
                continue
            self.interceptor.almacen.marcar_avisada(solicitud.id, clarify_id)
            self._abiertas.add(solicitud.id)
            avisadas.append(solicitud.id)
        self._cerrar_las_que_ya_no_estan(sesion, ahora)
        self._barrer_buzon(ahora)
        self._pasar_motor(ahora)
        self._barrer_vigilancias(sesion, ahora)
        self._revisar_salud()
        return tuple(avisadas)

    def _cerrar_las_que_ya_no_estan(self, sesion, ahora: datetime) -> None:
        """Avisa del cierre de cada espera que ya no está viva, una sola vez."""
        for solicitud_id in sorted(self._abiertas):
            try:
                solicitud = self.interceptor.almacen.solicitud(solicitud_id)
            except Exception:  # noqa: BLE001
                continue
            if solicitud is not None and solicitud.pendiente(ahora):
                continue
            self._abiertas.discard(solicitud_id)
            if self.cerrar is None or solicitud is None:
                continue
            try:
                self.cerrar(solicitud, sesion)
            except Exception:  # noqa: BLE001 — cerrar es limpieza, no camino crítico
                continue

    def _barrer_buzon(self, ahora: datetime) -> None:
        """Cada pocos minutos, los códigos que nadie recogió.

        El TTL del buzón es de quince minutos pero la limpieza es diaria, así
        que sin esto un código depositado justo cuando venció la ventana podía
        quedarse en disco casi un día.
        """
        transcurrido = time.monotonic() - self._ultimo_barrido
        if transcurrido < self.cada_barrido_s:
            return
        self._ultimo_barrido = time.monotonic()
        try:
            self.interceptor.buzon.barrer(ahora)
        except Exception:  # noqa: BLE001
            return

    def _barrer_vigilancias(self, sesion, ahora: datetime) -> None:
        """Confirma las nuevas, cierra las que acabaron, caduca las vencidas.

        El orden importa: primero se mira si el objetivo ya acabó —una
        vigilancia creada sobre algo terminado avisa del fin, no del
        «vigilando»— y solo si sigue viva se confirma.
        """
        try:
            vivas = self.interceptor.almacen.vigilancias_vivas(ahora)
        except Exception:  # noqa: BLE001
            return
        for vigilancia in vivas:
            if vigilancia.tipo is not TipoVigilancia.PID:
                continue  # las evalúa el motor de triggers
            try:
                resultado = comprobar(vigilancia, ahora, self.sonda)
            except Exception:  # noqa: BLE001 — una sonda rota no para el hilo
                continue
            if resultado.hecha:
                self._cumplir(vigilancia, sesion, ahora, resultado.motivo)
            elif not vigilancia.avisada:
                self._confirmar(vigilancia, sesion)
        try:
            self.interceptor.almacen.caducar_vigilancias(ahora)
        except Exception:  # noqa: BLE001
            return

    def _cumplir(self, vigilancia: Vigilancia, sesion, ahora: datetime, motivo: str) -> None:
        resuelta = self.interceptor.almacen.resolver_vigilancia(
            vigilancia.id, EstadoVigilancia.HECHA, ahora, motivo
        )
        if self.motor is not None:
            try:
                self.motor.al_cumplir_pid(resuelta, motivo, ahora)
            except Exception:  # noqa: BLE001 — la vigilancia ya está cerrada
                pass
        if self.avisar_fin is None:
            return
        try:
            self.avisar_fin(resuelta, sesion)
        except Exception:  # noqa: BLE001 — la vigilancia ya está cerrada
            pass

    def _confirmar(self, vigilancia: Vigilancia, sesion) -> None:
        if self.confirmar is None:
            self.interceptor.almacen.marcar_vigilancia_avisada(vigilancia.id)
            return
        try:
            if self.confirmar(vigilancia, sesion):
                self.interceptor.almacen.marcar_vigilancia_avisada(vigilancia.id)
        except Exception:  # noqa: BLE001 — sin confirmar no hay marca; reintenta
            pass

    def _pasar_motor(self, ahora: datetime) -> None:
        """Cada pocos segundos, los triggers que tocan. El motor no lanza."""
        if self.motor is None:
            return
        if not self._ha_vuelto:
            # La primera pasada tras arrancar: «Mientras estaba apagada…» si hubo hueco.
            self._ha_vuelto = True
            try:
                self.motor.al_volver(ahora)
            except Exception:  # noqa: BLE001
                pass
        if time.monotonic() - self._ultimo_motor < self.cada_motor_s:
            return
        self._ultimo_motor = time.monotonic()
        try:
            self.motor.latir(ahora)
            self.motor.pasada(ahora)
        except Exception:  # noqa: BLE001 — el hilo no se muere por una pasada
            return

    def _revisar_salud(self) -> None:
        """La caja se mira a sí misma cada minuto: acceso primero.

        `ssh.service` y `tailscaled.service` caídos se reinician solos —el
        sudoers acotado lo permite y es la función que la persona pidió—; lo demás
        solo se cuenta. El aviso va una vez por incidente, no una por pasada.
        """
        if self.avisar_salud is None or self.revisar_salud is None:
            return
        if time.monotonic() - self._ultima_salud < self.cada_salud_s:
            return
        self._ultima_salud = time.monotonic()
        try:
            informe = self.revisar_salud()
        except Exception:  # noqa: BLE001 — un systemctl roto no mata el hilo
            return
        for unidad, estado in informe.estados.items():
            if estado == "active":
                self._salud_contada.discard(unidad)
        for unidad, texto in avisos_de_salud(informe):
            if unidad in self._salud_contada:
                continue
            try:
                if self.avisar_salud(texto, unidad in informe.reiniciadas):
                    self._salud_contada.add(unidad)
            except Exception:  # noqa: BLE001
                continue

    # --- hilo -------------------------------------------------------------

    def arrancar(self) -> threading.Thread:
        if self._hilo is not None and self._hilo.is_alive():
            return self._hilo
        self._parar.clear()
        self._hilo = threading.Thread(
            target=self._bucle, name="secretaria-vigilante", daemon=True
        )
        self._hilo.start()
        threading.Thread(target=self._latir, args=(self._hilo,), name="secretaria-latido", daemon=True).start()
        return self._hilo

    def parar(self, timeout_s: float = 5.0) -> None:
        self._parar.set()
        if self._hilo is not None:
            self._hilo.join(timeout_s)
            self._hilo = None

    def _bucle(self) -> None:
        while not self._parar.is_set():
            self._paso_desde = time.monotonic()
            try:
                self.paso()
            finally:
                self._paso_desde = None
            self._parar.wait(self.intervalo_s)

    def _latir(self, hilo: threading.Thread) -> None:
        """Mantiene el latido durante las pasadas largas. Con el latido dentro de la pasada,
        una fuente lenta parecía una caída y la actualización sana se deshacía sola
        (21-12-2026, «secre doctor falla en plugin»)."""
        while not self._parar.wait(self.cada_latido_s) and hilo.is_alive():
            desde = self._paso_desde
            if self.motor is None or (desde is not None and time.monotonic() - desde > self.atasco_s):
                continue
            try:
                self.motor.mantener_latido()
            except Exception:  # noqa: BLE001 — sin disco para el latido, se reintenta
                continue
