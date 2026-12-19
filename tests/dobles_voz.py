"""Dobles de la app de voz: STT, Smart Turn, TTS y LLM falsos, y un Motor sin pipeline.

Solo los usan los tests que importan pipecat (venv de `voz/app`); el resto de la
suite los salta con `pytest.importorskip`.
"""

from __future__ import annotations

import asyncio
import time

import numpy as np

from voz.app.config import Config
from voz.app.llm import ErrorLLM, Turno as TurnoLLM
from voz.app.modelos import Audio, Modelos
from voz.app.motor import MarcaFrase, Motor, TurnoVoz
from voz.secre.falsa import SecreFalsa


class VadMudo:
    def probabilidad(self, trama) -> float:
        return 0.0


class SttFalso:
    """Devuelve los textos en orden; una excepción de la lista se lanza."""

    def __init__(self, *textos) -> None:
        self.textos = list(textos)

    def transcribir(self, audio) -> str:
        texto = self.textos.pop(0) if self.textos else ""
        if isinstance(texto, Exception):
            raise texto
        return texto


class FinSeguro:
    def probabilidad_fin(self, audio) -> float:
        return 0.9


class TtsFalso:
    def __init__(self, fallos: int = 0) -> None:
        self.fallos, self.dichos = fallos, []

    def sintetizar(self, texto: str) -> Audio:
        if self.fallos:
            self.fallos -= 1
            raise RuntimeError("CUDA out of memory")
        self.dichos.append(texto)
        return Audio(24000, np.zeros(240, np.float32))


class LlmFalso:
    """Cada `responder` devuelve un turno con las respuestas guionadas. `retener` hace
    que el RPC espere hasta que el test lo suelte; `interrupcion_lenta` que
    `interrumpir` no vuelva."""

    def __init__(self, *respuestas: str) -> None:
        self.respuestas = list(respuestas)
        self.pedidos: list[str] = []
        self.descartados: list[TurnoLLM] = []
        self.interrumpidos: list[TurnoLLM] = []
        self.retener: asyncio.Event | None = None
        self.en_rpc = asyncio.Event()
        self.interrupcion_lenta = False
        self.vivo_ = True
        self.hilos = 0

    def vivo(self) -> bool:
        return self.vivo_

    async def nuevo_hilo(self) -> str:
        self.hilos += 1
        self.vivo_ = True
        return f"hilo-{self.hilos}"

    async def responder(self, hilo: str, texto: str) -> TurnoLLM:
        self.pedidos.append(texto)
        self.en_rpc.set()
        if self.retener is not None:
            await self.retener.wait()
        turno = TurnoLLM(turn_id=f"t{len(self.pedidos)}", t_envio=time.time())
        respuesta = self.respuestas.pop(0) if self.respuestas else None
        if isinstance(respuesta, Exception):
            raise respuesta
        if respuesta is not None:
            turno.cola.put_nowait(respuesta)
            turno.texto = respuesta
            turno.cola.put_nowait(None)
            turno.terminado.set()
        return turno  # sin respuesta: el turno se queda abierto

    async def interrumpir(self, hilo: str, turno: TurnoLLM) -> None:
        self.interrumpidos.append(turno)
        if self.interrupcion_lenta:
            await asyncio.sleep(3600)
        turno.cola.put_nowait(None)
        turno.terminado.set()

    async def descartar(self, hilo: str, turno: TurnoLLM) -> None:
        await self.interrumpir(hilo, turno)
        self.descartados.append(turno)


def motor_de_prueba(stt=None, tts=None, llm=None, **cfg) -> Motor:
    modelos = Modelos(vad_factory=VadMudo, turno=FinSeguro(), stt=stt or SttFalso(), tts=tts or TtsFalso())
    publicados, filas = [], []
    motor = Motor(Config(**cfg), modelos, llm or LlmFalso(), "hilo-0", SecreFalsa(), set(),
                  publicados.append, filas.append)
    motor.publicados, motor.filas, motor.frames, motor.cortes = publicados, filas, [], 0

    def crear(coro, nombre=None):
        return asyncio.ensure_future(coro)

    async def cancelar(tarea, timeout=None):
        tarea.cancel()
        try:
            await tarea
        except BaseException:
            pass

    async def empujar(frame, direction=None):
        motor.frames.append(frame)
        if isinstance(frame, MarcaFrase) and frame.lado == "fin":
            motor.marca_oida(frame)  # el audio «suena» al instante

    async def cortar():
        motor.cortes += 1

    motor.create_task, motor.cancel_task, motor.push_frame = crear, cancelar, empujar
    motor.broadcast_interruption = cortar
    motor._t_voz_libre = 0.0
    return motor


def arrancar_locutor(motor: Motor) -> None:
    motor._locutor = motor.create_task(motor._bucle_locutor())


def abrir_turno(motor: Motor, n: int = 1) -> TurnoVoz:
    """La persona ha hablado y calla: turno abierto con audio, listo para `_evaluar_pausa`."""
    ahora = time.time()
    motor._n_turnos = n
    motor._turno = TurnoVoz(n, ahora - 1.0)
    motor._en_turno = True
    motor._audio_turno = [np.zeros(512, np.float32)]
    motor._t_ultima_voz = ahora
    return motor._turno


def pausa(motor: Motor, turno: TurnoVoz) -> asyncio.Task:
    motor._pausa = motor.create_task(motor._evaluar_pausa(turno))
    return motor._pausa


def tipos(motor: Motor, tipo: str) -> list[dict]:
    return [p for p in motor.publicados if p["tipo"] == tipo]


async def hasta(condicion, plazo: float = 1.0) -> None:
    fin = time.time() + plazo
    while not condicion():
        if time.time() > fin:
            raise AssertionError("la condición no se cumplió a tiempo")
        await asyncio.sleep(0.01)


def correr(caso, plazo: float = 3.0) -> None:
    """Ejecuta el caso con un plazo: un motor colgado falla el test en vez de colgarlo."""
    asyncio.run(asyncio.wait_for(caso(), plazo))


__all__ = ["ErrorLLM"]
