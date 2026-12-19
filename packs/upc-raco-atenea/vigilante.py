"""Pack upc-raco-atenea: el vigilante del Racó y Atenea con el contrato v1.

Envoltorio fino: la lógica sigue en `modulos/lasecre_upc/vigilante_raco.py` (y sus
pruebas en `tests/test_vigilante_raco.py`). Es la misma secuencia que
`pasada()` de `scripts/secre-vigilante-raco.py`, sin guardar ni emitir, que
pasan al runtime. Los eventos conservan `ORIGEN = "vigilante-raco"` (pack
propio), que es lo que el enrutador Q2 reconoce como `tarea_verificable`.
"""

from __future__ import annotations

from dataclasses import replace

from lasecre import eventos
from lasecre_upc import vigilante_raco as vr
from lasecre.packs.contrato import Contexto, Pasada, SinSesion


class Vigilante:
    slug = "upc-raco-atenea"

    def pasada(self, ctx: Contexto, estado_previo: dict) -> Pasada:
        lectores = {"raco": vr.leer_raco,
                    "atenea": lambda cliente: vr.leer_atenea(cliente, ctx.ahora)}
        lectores = {f: leer for f, leer in lectores.items() if f in ctx.clientes}
        entregas, leidas, sin_sesion, fallos = [], [], {}, {}
        for fuente, leer in lectores.items():
            try:
                entregas += leer(ctx.clientes[fuente])
                leidas.append(fuente)
            except (vr.SinSesion, SinSesion) as exc:
                sin_sesion[fuente] = exc.motivo
            except Exception as exc:  # noqa: BLE001 — una fuente caída no para la otra
                fallos[fuente] = type(exc).__name__   # solo el tipo: el texto puede llevar datos
        cambios, estado = vr.calcular_diff(estado_previo, entregas, ctx.ahora,
                                           primera_pasada=ctx.primera, fuentes=leidas)
        aviso, estado = vr.revisar_sesion(estado, sin_sesion, ctx.ahora,
                                          todas_ok=len(leidas) == len(lectores))
        if aviso:
            cambios.append(aviso)
        return Pasada(cambios=cambios, estado=estado, sin_sesion=sin_sesion, fallos=fallos)

    def a_evento(self, cambio: dict) -> eventos.Evento:
        evento = vr.a_evento(cambio)
        if "tipo_cambio" in evento.contexto:
            return evento
        # `sesion_recuperada` no lo trae y el runtime casa cada evento con su [[emite]].
        return replace(evento, contexto={**evento.contexto, "tipo_cambio": cambio["tipo"]})
