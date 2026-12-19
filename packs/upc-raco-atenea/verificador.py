"""¿Está entregada? Atenea lo dice; el Racó solo si `jo/practiques` lo trae.

- `atenea:<id>`: `mod_assign_get_submission_status`. `submitted` es `hecho`,
  `new`/`draft`/`reopened` es `pendiente` y sin estado, `desconocido`.
- `raco:<id>`: `jo/practiques` no trae estado de entrega (comprobado el
  2026-12-02), así que casi siempre es `desconocido`. Si algún día trae
  `entregada` o `lliurada` como booleano, cuenta, con su evidencia.

Sin cliente, sin sesión o con la fuente caída: `desconocido`, nunca un estado
inventado. El plazo del veredicto solo se rellena si la fuente lo da.
"""

from __future__ import annotations

from lasecre_upc import vigilante_raco as vr
from lasecre.packs.contrato import Contexto, Evidencia, Veredicto

FUENTE_ENVIO = "atenea:mod_assign_get_submission_status"


def _desconocido(fuente: str) -> Veredicto:
    return Veredicto("desconocido", (), plazo_iso=None, plazo_confirmado=False, fuente=fuente)


class Verificador:
    tipos = ("entrega",)

    def verificar(self, ctx: Contexto, clave: str) -> Veredicto:
        fuente, _, ident = clave.partition(":")
        cliente = ctx.clientes.get(fuente)
        if cliente is None or not ident:
            return _desconocido(vr.FUENTE_DE.get(fuente, fuente))
        try:
            if fuente == "atenea":
                return self._atenea(ctx, cliente, ident)
            if fuente == "raco":
                return self._raco(ctx, cliente, clave)
        except Exception:  # noqa: BLE001 — sin sesión, id raro o fuente caída: desconocido
            pass
        return _desconocido(vr.FUENTE_DE.get(fuente, fuente))

    def _atenea(self, ctx: Contexto, cliente, ident: str) -> Veredicto:
        envio = cliente.llamar("mod_assign_get_submission_status", {"assignid": int(ident)})
        estado = vr._estado_envio(envio)      # "submitted", "draft", "new" o ""
        entregada = vr._entregada_atenea(envio)
        if not estado or entregada is None:
            return _desconocido(FUENTE_ENVIO)
        evidencia = [Evidencia(fuente=FUENTE_ENVIO, campo="lastattempt.submission.status",
                               valor=estado, leida_iso=ctx.ahora.isoformat())]
        return Veredicto("hecho" if entregada else "pendiente", evidencia, plazo_iso=None,
                         plazo_confirmado=False, fuente=FUENTE_ENVIO)

    def _raco(self, ctx: Contexto, cliente, clave: str) -> Veredicto:
        entrega = next((e for e in vr.leer_raco(cliente) if e.clave == clave), None)
        if entrega is None or entrega.entregada is None:
            plazo = entrega.plazo_iso if entrega else None
            return Veredicto("desconocido", (), plazo_iso=plazo, plazo_confirmado=plazo is not None,
                             fuente=vr.FUENTE_RACO)
        evidencia = [Evidencia(fuente=vr.FUENTE_RACO, campo="entregada|lliurada",
                               valor=str(entrega.entregada), leida_iso=ctx.ahora.isoformat())]
        return Veredicto("hecho" if entrega.entregada else "pendiente", evidencia,
                         plazo_iso=entrega.plazo_iso, plazo_confirmado=entrega.plazo_iso is not None,
                         fuente=vr.FUENTE_RACO)
