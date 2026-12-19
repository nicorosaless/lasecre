"""Reserva del escritorio compartido (Chrome de la secre y el display `:0`).

La secre y cualquier hilo de T3 manejan el mismo navegador y el mismo Xorg.
Gana quien llega primero: la reserva dura la tarea, no un clic, y caduca si su
dueño la abandona. El fichero se lee y escribe bajo `flock`, así que dos
procesos no pueden quedársela a la vez.
"""

from __future__ import annotations

import json
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable, Iterator
from uuid import uuid4

from lasecre.util.fs import cerrojo, escribir_atomico
from lasecre.instancia import zona_local

TTL_POR_DEFECTO = timedelta(minutes=15)


class Escritorio:
    def __init__(
        self,
        ruta: Path,
        dueno: str,
        reloj: Callable[[], datetime],
        ttl: timedelta = TTL_POR_DEFECTO,
    ) -> None:
        self.ruta = ruta
        self.dueno = dueno
        self.reloj = reloj
        self.ttl = ttl

    def tomar(self, motivo: str, turno: str | None = None) -> dict:
        """Toma o renueva. Con `turno`, la reserva queda a nombre de ese turno
        (la adopta si era de otro); sin él, conserva el `desde` de siempre."""
        with self._uso(), self._bloqueo() as actual:
            previo = (actual or {}).get("turno")
            otra_sesion = previo and turno and previo.rsplit("@", 1)[0] != turno.rsplit("@", 1)[0]
            if actual and (actual["dueno"] != self.dueno or otra_sesion):
                return {"ok": False, "estado": "ocupado", **actual}
            ahora = self.reloj()
            previa = actual or {}
            adopta = turno is not None and previa.get("turno") != turno
            reserva = {
                "dueno": self.dueno,
                "motivo": motivo,
                "desde": ahora.isoformat() if adopta else previa.get("desde", ahora.isoformat()),
                "caduca": (ahora + self.ttl).isoformat(),
            }
            if turno or previo:
                reserva["turno"] = turno or previo
            self._escribir(reserva)
            return {"ok": True, "estado": "tuyo", **reserva}

    def soltar(self, *, esperada: dict | None = None) -> dict | None:
        with self._uso(), self._bloqueo() as actual:
            if esperada is not None and (not actual or any(
                actual.get(k) != esperada.get(k) for k in ("dueno", "desde", "turno")
            )):
                return None
            if actual and actual["dueno"] != self.dueno:
                return {"ok": False, "estado": "ocupado", **actual}
            self.ruta.unlink(missing_ok=True)
            return {"ok": True, "estado": "libre"}

    def estado(self) -> dict:
        with self._bloqueo() as actual:
            if not actual:
                return {"ok": True, "estado": "libre"}
            return {"ok": True, "estado": "tuyo" if actual["dueno"] == self.dueno else "ocupado", **actual}

    @contextmanager
    def usar(self) -> Iterator[dict | None]:
        """Una acción suelta. Cede `None` si puede seguir o el aviso de ocupado.

        No crea reserva: solo respeta la de otro y evita que dos acciones se
        crucen en la misma pestaña, esperando a que acabe la que va delante.
        """
        with self._uso():
            with self._bloqueo() as actual:
                ocupado = None
                if actual and actual["dueno"] != self.dueno:
                    ocupado = {"ok": False, "estado": "ocupado", **actual}
            yield ocupado

    def _uso(self):
        return cerrojo(self.ruta.with_suffix(".uso.lock"), modo=0o666)

    @contextmanager
    def _bloqueo(self) -> Iterator[dict | None]:
        with cerrojo(self.ruta.with_suffix(".lock"), modo=0o666):
            yield self._vigente()

    def _vigente(self) -> dict | None:
        try:
            reserva = json.loads(self.ruta.read_text())
            if datetime.fromisoformat(reserva["caduca"]) <= self.reloj():
                return None
        except (OSError, ValueError, KeyError, TypeError):
            return None
        return reserva

    def _escribir(self, reserva: dict) -> None:
        escribir_atomico(self.ruta, json.dumps(reserva, ensure_ascii=False), modo=None)


class ReservaDelTurno:
    """Suelta al acabar el turno la reserva que tomó ese mismo turno.

    En el benchmark difícil (2026-11-19) la secre llegaba al tope de llamadas
    con el escritorio tomado y la reserva bloqueaba a los hilos de T3 los 15
    min de su caducidad. El plugin llama a `empezar` en `pre_llm_call`, a
    `anotar` tras cada herramienta y a `acabar` en `on_session_end`. Una
    reserva que viene de un turno anterior (su `desde` es de antes) se queda:
    puede ser un encargo que sigue esperando a la persona.

    La que toma cua lleva la sesión y una generación única. Si
    un turno muere sin `on_session_end` (respuesta truncada, stream caído,
    gateway reiniciado), el siguiente turno de esa sesión la adopta y la suelta
    al acabar (revisión del 9-12); antes, cada turno la renovaba con el
    `desde` viejo y no la soltaba nadie mientras la secre siguiera con cua.

    Desde el paso 4 del plan de reducción (2026-12-09), la secre ya no llama a
    `escritorio_tomar`: el plugin llama a `antes_de_herramienta` en
    `pre_tool_call` y la primera `mcp__cua__*` del turno toma la reserva. En 30
    días, 72 rondas del modelo eran solo tomar o soltar el escritorio.
    """

    TOMAR = "escritorio_tomar"
    CUA = "mcp__cua__"
    MOTIVO = "un encargo de la secre"
    # Las siguientes de cua renuevan la reserva si la última toma tiene más de
    # esto: un turno largo no la pierde a los 15 min, y un gesto no escribe en
    # disco cada vez.
    RENOVAR = timedelta(minutes=5)

    def __init__(self, escritorio: Escritorio, reloj: Callable[[], datetime]) -> None:
        self.escritorio = escritorio
        self.reloj = reloj
        self._inicio: dict[str, datetime] = {}
        self._tomada: set[str] = set()
        self._ultima_toma: dict[str, datetime] = {}
        self._turno: dict[str, str] = {}

    def empezar(self, sesion: str) -> None:
        inicio = self.reloj()
        self._inicio[sesion] = inicio
        self._turno[sesion] = f"{sesion}@{uuid4().hex}"
        self._tomada.discard(sesion)
        self._ultima_toma.pop(sesion, None)

    def _turno_de(self, sesion: str) -> str:
        if sesion not in self._turno:  # sin `empezar` (no debería pasar)
            self.empezar(sesion)
            self._inicio[sesion] -= timedelta(seconds=5)
        return self._turno[sesion]

    def antes_de_herramienta(self, sesion: str, herramienta: str) -> str | None:
        """Toma o renueva la reserva antes de un gesto de cua.

        Devuelve el motivo para bloquear la llamada si el escritorio es de
        otro, o `None` si puede seguir.
        """
        if herramienta not in ("mcp__secretaria__cua_actuar", "mcp__secretaria__paso_ejecutar", "mcp__secretaria__cua_secuencia") and not (herramienta or "").startswith(self.CUA):
            return None
        ahora = self.reloj()
        ultima = self._ultima_toma.get(sesion)
        turno = self._turno_de(sesion)
        actual = self.escritorio.estado()
        if actual.get("estado") == "ocupado":
            self._ultima_toma.pop(sesion, None)
            return mensaje_ocupado(actual)
        if ultima is not None and actual.get("turno") not in (None, turno):
            return mensaje_ocupado(actual)
        if ultima is not None and actual.get("estado") == "tuyo" and ahora - ultima < self.RENOVAR:
            return None
        # Una reserva explícita (`escritorio_tomar`) de otro turno se renueva
        # tal cual: puede ser un encargo que espera a la persona.
        explicita = (actual.get("estado") == "tuyo" and "turno" not in actual
                     and actual.get("motivo") != self.MOTIVO)
        if explicita:
            resultado = self.escritorio.tomar(actual.get("motivo") or self.MOTIVO)
        else:
            resultado = self.escritorio.tomar(self.MOTIVO, turno=turno)
        if not resultado.get("ok"):
            self._ultima_toma.pop(sesion, None)
            return mensaje_ocupado(resultado)
        self._ultima_toma[sesion] = ahora
        self._tomada.add(sesion)
        return None

    def anotar(self, sesion: str, herramienta: str, resultado) -> None:
        if not (herramienta or "").endswith(self.TOMAR):
            return
        texto = resultado if isinstance(resultado, str) else json.dumps(resultado, default=str)
        if '"tuyo"' in texto.replace('\\"', '"'):
            self._tomada.add(sesion)
            # Sin `empezar` (no debería pasar): vale la hora de la toma.
            self._inicio.setdefault(sesion, self.reloj() - timedelta(seconds=5))

    def acabar(self, sesion: str) -> dict | None:
        inicio = self._inicio.pop(sesion, None)
        turno = self._turno.pop(sesion, None)
        self._ultima_toma.pop(sesion, None)
        if sesion not in self._tomada:
            return None
        self._tomada.discard(sesion)
        actual = self.escritorio.estado()
        if actual.get("estado") != "tuyo" or inicio is None:
            return None
        if "turno" in actual:
            return self.escritorio.soltar(esperada=actual) if actual["turno"] == turno else None
        if datetime.fromisoformat(actual["desde"]) < inicio:
            return None
        return self.escritorio.soltar(esperada=actual)


def mensaje_ocupado(reserva: dict) -> str:
    """Lo que el modelo lee cuando el escritorio es de otro."""
    from zoneinfo import ZoneInfo

    hasta = ""
    try:
        caduca = datetime.fromisoformat(reserva["caduca"]).astimezone(zona_local())
        hasta = f" hasta las {caduca:%H:%M} como mucho"
    except (KeyError, TypeError, ValueError):
        pass
    return (f"El escritorio lo tiene {reserva.get('dueno') or 'otro'} para "
            f"{reserva.get('motivo') or 'una tarea'}{hasta}. No uses cua ahora: "
            "dile a la persona quién lo tiene y espera a que lo suelte.")
