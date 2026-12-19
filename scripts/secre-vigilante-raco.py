#!/usr/bin/env python3
"""secre-vigilante-raco — bústies y plazos nuevos o movidos del Racó y Atenea.

    secre-vigilante-raco.py                 una pasada (timer cada 2 h, 08:20-22:20)
    secre-vigilante-raco.py --seco          solo lectura: enseña lo detectado, no avisa ni guarda
    secre-vigilante-raco.py --primera       toma lo que hay como línea base (solo avisa ≤ 48 h)
    secre-vigilante-raco.py --fuentes raco  solo una fuente
    secre-vigilante-raco.py --estado <dir>  sobre otra raíz de estado (pruebas)

Lee `jo/practiques` de la API de la FIB con el token de `raco-oauth.json` y
las `*_get_*` de Atenea con la clave de `pw`, cada una por su lado: si una
falla, la otra sigue. Nunca abre un navegador ni inicia sesión; sin token
válido apunta `sin_sesion` y avisa como mucho una vez al día. No lee
enunciados: solo títulos, asignaturas y fechas (`lasecre_upc.vigilante_raco`).

Los cambios salen por `avisos.Repartidor` (grupo `agenda`, clave
`raco:<id>` o `atenea:<id>`) y el estado se guarda en
`raco-entregas-estado.json` de forma atómica. Imprime el informe en JSON.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime
from pathlib import Path

REPO = Path(os.environ.get("SECRETARIA_REPO") or Path(__file__).resolve().parents[1])
sys.path.insert(0, str(REPO))

import lasecre  # noqa: E402,F401  (pone modulos/ en sys.path)
from lasecre_upc import vigilante_raco as vr  # noqa: E402


def raiz_estado() -> Path:
    return Path(os.environ.get("SECRETARIA_RAIZ_ESTADO")
                or Path.home() / ".local/state/secretaria-upc")


def lectores_reales(raiz: Path, ahora: datetime, fuentes=vr.FUENTES) -> dict:
    def raco():
        from lasecre_upc.raco.api import NOMBRE_FICHERO, AlmacenToken, ApiRaco

        return vr.leer_raco(ApiRaco(AlmacenToken(raiz / NOMBRE_FICHERO)))

    def atenea():
        from lasecre_upc.atenea import ApiAtenea

        return vr.leer_atenea(ApiAtenea(), ahora)

    todos = {"raco": raco, "atenea": atenea}
    return {f: todos[f] for f in fuentes}


def pasada(raiz: Path, ahora: datetime, *, seco: bool = False, lectores: dict | None = None,
           repartidor=None, primera_pasada: bool = False) -> dict:
    lectores = lectores if lectores is not None else lectores_reales(raiz, ahora)
    previo = vr.leer_estado(raiz)
    entregas, leidas, sin_sesion, errores = [], [], {}, {}
    for fuente, leer in lectores.items():
        try:
            entregas += leer()
            leidas.append(fuente)
        except vr.SinSesion as exc:
            sin_sesion[fuente] = exc.motivo
        except Exception as exc:  # noqa: BLE001 — una fuente caída no para la otra
            errores[fuente] = f"{type(exc).__name__}: {exc}"[:200]
    cambios, estado = vr.calcular_diff(previo, entregas, ahora, primera_pasada=primera_pasada,
                                       fuentes=leidas)
    sesion, estado = vr.revisar_sesion(estado, sin_sesion, ahora,
                                       todas_ok=len(leidas) == len(lectores))
    if sesion:
        cambios.append(sesion)
    informe = {"ahora": ahora.isoformat(), "leidas": leidas, "sin_sesion": sin_sesion,
               "errores": errores, "entregas": len(estado["entregas"]),
               "cambios": cambios, "emitidos": {}}
    if seco:
        informe["eventos"] = [vr.a_evento(c).como_dict() for c in cambios]
        return informe
    if cambios:
        if repartidor is None:
            from lasecre import avisos

            repartidor = avisos.Repartidor(raiz)
        informe["emitidos"] = vr.emitir_cambios(repartidor, cambios)
    vr.guardar_estado(raiz, estado)
    return informe


def main(argv: list[str] | None = None) -> int:
    argumentos = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    argumentos.add_argument("--seco", action="store_true", help="no avisa ni guarda el estado")
    argumentos.add_argument("--primera", action="store_true",
                            help="línea base: solo avisa de lo que vence en 48 h o menos")
    argumentos.add_argument("--fuentes", default=",".join(vr.FUENTES), help="raco,atenea")
    argumentos.add_argument("--estado", type=Path, help="otra raíz de estado")
    opciones = argumentos.parse_args(argv)

    fuentes = [f for f in opciones.fuentes.split(",") if f]
    desconocidas = set(fuentes) - set(vr.FUENTES)
    if desconocidas:
        argumentos.error(f"fuentes desconocidas: {', '.join(sorted(desconocidas))}")
    raiz = opciones.estado or raiz_estado()
    ahora = vr.ahora_utc()
    informe = pasada(raiz, ahora, seco=opciones.seco, primera_pasada=opciones.primera,
                     lectores=lectores_reales(raiz, ahora, fuentes))
    print(json.dumps(informe, ensure_ascii=False, indent=2 if opciones.seco else None))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
