"""`secre actualizar`: la orden del actualizador (`lasecre.actualizar`).

    secre actualizar                  # estado: versión, canal, última vez
    secre actualizar --ahora          # busca e instala ya, en este proceso
    secre actualizar --en-segundo-plano   # lo mismo, por la unidad (lo usa el enlace)
    secre actualizar --noche          # lo que lanza el timer (respeta «automático» y espera si está ocupada)
    secre actualizar --volver         # a la versión anterior, a propósito
    secre actualizar --canal nightly|estable  --automatico si|no  --fuente <url>

Sale una línea de JSON y el código 0 si `ok`.
"""

from __future__ import annotations

import argparse
import json
import os
import sys

from lasecre import actualizar as act

UNIDAD = "lasecre-actualizar.service"
MARCA_AHORA = "actualizar-ahora"


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="secre actualizar", exit_on_error=False)
    modo = p.add_mutually_exclusive_group()
    modo.add_argument("--ahora", action="store_true")
    modo.add_argument("--en-segundo-plano", action="store_true")
    modo.add_argument("--noche", action="store_true")
    modo.add_argument("--volver", action="store_true")
    p.add_argument("--canal", choices=act.CANALES)
    p.add_argument("--automatico", choices=("si", "no"))
    p.add_argument("--fuente")
    return p


def _segundos(nombre: str, defecto: float) -> float:
    try:
        return max(1.0, float(os.environ.get(nombre) or defecto))
    except ValueError:
        return defecto


def avisador(raiz):
    """Lo que pasa con una actualización llega a la Bandeja (y al iPhone) como un aviso de la caja."""
    def avisar(texto: str) -> None:
        try:
            from lasecre import avisos, eventos

            fallo = "he vuelto" in texto
            evento = eventos.Evento.desde_dict({
                "clave": "lasecre:actualizar", "origen": "lasecre-actualizar", "grupo": "caja",
                "titulo": texto[:120], "urgencia": "alta" if fallo else "baja"})
            avisos.Repartidor(raiz).emitir(evento)
        except Exception as exc:  # noqa: BLE001 — un aviso que no sale no para la actualización
            print(f"actualizar: no pude avisar ({type(exc).__name__})", file=sys.stderr)
    return avisar


def actualizador() -> act.Actualizador:
    from lasecre import setup

    ent = setup.Entorno.desde_os()
    base = act.Opciones()
    # Solo para acortar la prueba de pruebas/limpia; en una instalación no se tocan.
    opciones = act.Opciones(arranque_s=_segundos("LASECRE_ARRANQUE_S", base.arranque_s),
                            ventana_s=_segundos("LASECRE_VENTANA_S", base.ventana_s))
    def informar(contexto: dict) -> None:
        from lasecre import issues_cli

        issues_cli.redactar_y_avisar(ent.raiz, "actualizacion", contexto)

    return act.Actualizador(raiz=ent.raiz, perfil=ent.perfil, puerto=setup.puerto_instalado(ent), opciones=opciones,
                            avisar=avisador(ent.raiz), informar=informar)


def ejecutar(args: list[str], a: act.Actualizador | None = None) -> dict:
    try:
        o = _parser().parse_args(args)
    except (argparse.ArgumentError, SystemExit) as exc:
        return {"ok": False, "detalle": f"secre actualizar: {exc}" if isinstance(exc, argparse.ArgumentError)
                else "uso: secre actualizar [--ahora|--en-segundo-plano|--noche|--volver] [--canal …]"}
    a = a or actualizador()
    if o.canal or o.automatico or o.fuente is not None:
        try:
            act.cambiar(a.raiz, canal=o.canal, fuente=o.fuente,
                        automatico=None if o.automatico is None else o.automatico == "si")
        except act.ErrorActualizar as exc:
            return {"ok": False, "detalle": str(exc)}
    if o.ahora:
        return a.actualizar()
    if o.noche:
        marca = a.raiz / MARCA_AHORA
        if marca.exists():  # la pidió el iPhone: sin esperar ni mirar «automático»
            marca.unlink(missing_ok=True)
            return a.actualizar()
        return a.actualizar(noche=True)
    if o.en_segundo_plano:
        (a.raiz / MARCA_AHORA).touch()
        if not a.sis.gestor.arrancar(UNIDAD):
            (a.raiz / MARCA_AHORA).unlink(missing_ok=True)
            return {"ok": False, "detalle": f"no puedo arrancar {UNIDAD}"}
        return {"ok": True, "detalle": "Actualización en marcha"}
    if o.volver:
        return a.volver()
    return a.resumen()


def main(args: list[str]) -> int:
    salida = ejecutar(args)
    print(json.dumps(salida, ensure_ascii=False))
    return 0 if salida.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
