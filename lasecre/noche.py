"""La noche del núcleo: la memoria del día pasa al prefijo con el modelo de la instancia.

    secre noche [--dry-run]

Lo lanza su timer (`lasecre/unidades_nucleo.py`) a la hora de `consolidacion.HORA_SUENO` y, si el
ordenador estaba apagado, al encenderse (`Persistent=true`). Es lo que hace
`scripts/secre-sueno.py --perfil <perfil> --con-modelo` en la caja del autor
(docs/2026-12-16-hermes-solo-local.md §5), sin sus rutas, su modelo ni sus avisos:

1. La capa 1 (`lasecre.sueno`): purga lo caducado, busca duplicados y contradicciones y
   deja `DREAMS.md` en la raíz de estado.
2. Las capas 2 y 3 (`lasecre.consolidacion`): el modelo propone qué propuestas del diario
   suben al prefijo (`<perfil>/memories/MEMORY.md`); el código lo valida y pide tarjeta para
   lo que contradice o es una paráfrasis. El modelo es el de la instancia
   (`modelo_fondo.para_la_noche`): el local, o el de la nube solo con
   `[privacidad] consolidar_con_nube = true` y sin `solo_local`. Sin modelo, solo se
   resuelven las tarjetas de antes y lo pendiente sigue pendiente.

Si algo pide a la persona que mire, va a la Bandeja sin notificación. Sin memoria todavía
(nace con la primera escritura), calla. Sale con 0 aunque haya errores: van a `DREAMS.md`.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from lasecre import consolidacion as co
from lasecre import modelo_fondo, sueno


def _a_la_bandeja(raiz: Path) -> Callable[[dict], None]:
    def emitir(datos: dict) -> None:
        from lasecre import eventos

        eventos.Libro(raiz).registrar(eventos.Evento.desde_dict(datos), datetime.now(timezone.utc))
    return emitir


def pasada(raiz: Path, perfil: Path, ahora: datetime, modelo: modelo_fondo.ModeloFondo | None,
           responder: Callable[[list[dict]], str] | None = None, simular: bool = False) -> dict:
    """Una noche. `responder` sustituye al cliente de `modelo` (las pruebas)."""
    from lasecre import instancia

    raiz, perfil = Path(raiz), Path(perfil)
    memoria = raiz / "memoria"
    if not (memoria / ".git").exists():
        return {"ok": True, "estado": "sin_memoria"}
    if modelo is not None and responder is None:
        responder = modelo_fondo.responder(modelo, esfuerzo="high", tiempo=600.0)
    nombre = modelo.nombre if modelo is not None else None
    hecha: list = []

    def con_modelo():
        from lasecre.almacen import Almacen

        tarjetas = None if simular else co.TarjetasAlmacen(
            Almacen(raiz / "estado.sqlite3"), instancia.PROPIETARIO_APP, lambda: datetime.now(timezone.utc))
        res = co.consolidar(memoria, perfil / "memories" / "MEMORY.md", ahora, responder if modelo else None,
                            tarjetas, nombre, simular=simular,
                            origen=co.origenes_de_state_db(perfil / "state.db"), destino=co.destino_para(perfil))
        hecha.append(res)
        return res

    hoy = ahora.astimezone().date()
    informe = sueno.ejecutar(memoria, raiz, hoy, simular=simular, emitir=_a_la_bandeja(raiz), con_modelo=con_modelo)
    res = hecha[0] if hecha else None
    if res is not None and not simular and not res.errores:
        co.marcar_hecha(raiz, ahora)
    return {"ok": True, "estado": "hecha", "modelo": nombre,
            "al_prefijo": len(res.aplicadas) if res else 0, "tarjetas": len(res.tarjetas) if res else 0,
            "errores": list(informe.errores) + (list(res.errores) if res else [])}


def main(argv: list[str] | None = None) -> int:
    from lasecre import instancia, setup

    p = argparse.ArgumentParser(prog="secre noche", description="Consolida la memoria del día.")
    p.add_argument("--dry-run", action="store_true", help="no escribe nada")
    a = p.parse_args(sys.argv[1:] if argv is None else argv)
    ent = setup.Entorno.desde_os()
    try:
        inst = instancia.leer(ent.raiz)
    except instancia.InstanciaRota as error:
        inst = None
        print(f"noche: {error}; sin modelo", file=sys.stderr)
    modelo = modelo_fondo.para_la_noche(inst, setup.leer_env(ent.env), solo_local=instancia.solo_local(ent.raiz))
    r = pasada(ent.raiz, ent.perfil, datetime.now(timezone.utc), modelo, simular=a.dry_run)
    print(json.dumps(r, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
