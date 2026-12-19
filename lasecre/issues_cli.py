"""`secre issues` y `/api/issues` (contratos-app §7): los borradores de issues y su publicación.

    secre issues                       # los borradores
    secre issues redactar --tipo usuario   # contexto JSON por stdin (lo usa la secre: «esto falla»)
    secre issues publicar <id>         # pide la aprobación (iPhone) y, con el sí, lo publica con gh
    secre issues descartar <id>

`publicar` bloquea hasta que el dueño contesta (como `solicitar_aprobacion`). Desde la app se
lanza como unidad transitoria (`systemd-run --user`), para no bloquear el enlace.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

from lasecre import issues

TIMEOUT_APROBACION_S = 15 * 60
MAX_URL_AVISO = 2000
RUTA = "/api/issues"
_UNO = re.compile(r"^/api/issues/([a-z0-9]{8,16})/(publicar|descartar)$")


def _raiz() -> Path:
    from lasecre import setup

    return setup.Entorno.desde_os().raiz


def aprobador(raiz: Path, id_: str, timeout_s: int = TIMEOUT_APROBACION_S):
    """La aprobación de siempre, con su tarjeta en la app.

    Fuera de un turno de Hermes nadie publica la tarjeta (lo hace el plugin cuando la secre llama a
    una herramienta), así que aquí se hace lo mismo que él: la solicitud en el almacén (acción
    `enviar`, irreversible, sin «Esta sesión»), la tarjeta `aprobacion` en el diario del chat (el
    enlace la manda a la app por el SSE) y esperar. Solo un sí del dueño la concede.
    """
    def aprobar(detalle: str) -> bool:
        from lasecre import aprobaciones
        from lasecre.almacen import EstadoSolicitud, TipoSolicitud
        from lasecre.chat_app import DiarioChat
        from lasecre.permisos import Accion
        from lasecre.servicio import Servicio

        with Servicio() as servicio:
            solicitud = servicio.almacen.crear_solicitud(
                TipoSolicitud.APROBACION, "publicar un informe en GitHub", servicio.propietario, servicio.reloj(),
                timeout_s=timeout_s, detalle=detalle, accion=Accion.ENVIAR)
            DiarioChat(raiz).registrar_salida(
                "tarjeta", {"clase": "aprobacion", "solicitud_id": solicitud.id,
                            "texto": aprobaciones.texto_app(solicitud), "irreversible": True,
                            "acciones": ["aprobar", "rechazar"], "turno": f"issue-{id_}"},
                uid=f"tarjeta-{solicitud.id}")
            return servicio._esperar_aprobacion(solicitud.id, timeout_s) is EstadoSolicitud.CONCEDIDA
    return aprobar


def avisar_borrador(raiz: Path, b: issues.Borrador) -> None:
    """El borrador llega a la Bandeja; con repo, el aviso abre `issues/new` ya relleno."""
    try:
        from lasecre import avisos, eventos

        datos = {"clave": f"lasecre:issue:{b.firma}", "origen": "lasecre-issues", "grupo": "caja",
                 "titulo": "He preparado un informe del fallo para GitHub", "urgencia": "baja",
                 "resumen": b.titulo[:200], "detalle_md": b.cuerpo[:3500]}
        # la Bandeja guarda URL de hasta 2000: el cuerpo se recorta para caber, no se pierde el enlace
        url = issues.url_nuevo(b.repo, b, maximo=MAX_URL_AVISO) if b.repo else ""
        if url and len(url) <= MAX_URL_AVISO:
            datos["url_externa"] = url
        avisos.Repartidor(raiz).emitir(eventos.Evento.desde_dict(datos))
    except Exception as exc:  # noqa: BLE001 — un aviso que no sale no rompe nada
        print(f"issues: no pude avisar ({type(exc).__name__})", file=sys.stderr)


def redactar_y_avisar(raiz: Path, tipo: str, contexto: dict) -> issues.Borrador | None:
    b = issues.redactar(raiz, tipo, contexto, nombres=issues.nombres_conocidos(raiz))
    if b is not None:
        avisar_borrador(raiz, b)
    return b


def redactar_de_fallo(raiz: Path, motivo: str | None, version: str) -> issues.Borrador | None:
    """«Esto falló» en el chat (`POST /api/chat/fallos`) → un borrador `usuario` para `/api/issues`.

    Solo el motivo que escribió la persona (anonimizado) y la versión: ni la respuesta ni el chat.
    Sin aviso en la Bandeja: la app lo enseña en Configuración → «Informar de un fallo»."""
    return issues.redactar(raiz, "usuario", {"version": version, "fase": "chat",
                                             "motivo": "«Esto falló» en una respuesta del chat",
                                             "descripcion": motivo or ""},
                           nombres=issues.nombres_conocidos(raiz))


def estado(raiz: Path) -> dict:
    tecnico = None
    try:
        perfil = json.loads((raiz / "onboarding.json").read_text(encoding="utf-8")).get("perfil") or {}
        tecnico = perfil.get("tecnico")
    except (OSError, ValueError, AttributeError):
        pass
    return {"ok": True, "repo": issues.repo_defecto(), "gh": issues.gh_con_sesion(), "tecnico": tecnico,
            "borradores": [b.para_app() for b in issues.Borradores(raiz).listar() if b.estado != "descartado"]}


def lanzar_publicar(id_: str, ejecutar=None) -> tuple[int, str]:
    """`systemd-run --user` con `secre issues publicar <id>`: espera la aprobación fuera del enlace.
    En macOS, el mismo `secre issues publicar` como proceso suelto (hereda el entorno)."""
    import subprocess

    orden = ["systemd-run", "--user", "--collect", f"--unit=lasecre-issue-{id_}",
             f"--setenv=PYTHONPATH={os.environ.get('PYTHONPATH', '')}",
             f"--setenv=SECRE_PERFIL={os.environ.get('SECRE_PERFIL', '')}",
             f"--setenv=SECRETARIA_RAIZ_ESTADO={os.environ.get('SECRETARIA_RAIZ_ESTADO', '')}",
             *([f"--setenv=LASECRE_GH={os.environ['LASECRE_GH']}"] if os.environ.get("LASECRE_GH") else []),
             sys.executable, "-m", "lasecre.cli", "issues", "publicar", id_]
    if ejecutar is not None:
        return ejecutar(orden)
    if sys.platform == "darwin":  # sin systemd-run: un proceso suelto, en su propia sesión
        try:
            subprocess.Popen(orden[orden.index(sys.executable):], stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        except OSError as exc:
            return 127, type(exc).__name__
        return 0, ""
    try:
        r = subprocess.run(orden, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 127, type(exc).__name__
    return r.returncode, r.stdout + r.stderr


def manejar(metodo: str, ruta: str, raiz: Path, lanzar=lanzar_publicar) -> tuple[int, dict]:
    """`GET /api/issues`, `POST /api/issues/<id>/publicar` (202) y `POST /api/issues/<id>/descartar`."""
    ruta = ruta.rstrip("/")
    try:
        if ruta == RUTA:
            if metodo != "GET":
                return 405, {"ok": False, "error": "método no permitido"}
            return 200, estado(raiz)
        m = _UNO.match(ruta)
        if not m:
            return 404, {"ok": False, "error": "no existe"}
        if metodo != "POST":
            return 405, {"ok": False, "error": "método no permitido"}
        id_, accion = m.groups()
        if accion == "descartar":
            return 200, issues.descartar(raiz, id_)
        b = issues.Borradores(raiz).leer(id_)
        if b.estado == "publicado":
            return 200, {"ok": True, "estado": "publicado", "url": b.url}
        if not b.repo:
            return 409, {"ok": False, "error": "No hay repo de destino: usa «Abrir en GitHub»"}
        if not issues.gh_con_sesion():
            return 409, {"ok": False, "error": "gh no tiene sesión en tu ordenador: usa «Abrir en GitHub»"}
        codigo, _ = lanzar(id_)
        if codigo != 0:
            return 500, {"ok": False, "error": "no he podido empezar a publicarlo"}
        return 202, {"ok": True, "estado": "esperando",
                     "detalle": "Te pido el sí en el iPhone con el texto exacto antes de publicarlo"}
    except issues.ErrorIssue as exc:
        return 409, {"ok": False, "error": str(exc)}


def main(args: list[str]) -> int:
    p = argparse.ArgumentParser(prog="secre issues", exit_on_error=False)
    sub = p.add_subparsers(dest="orden")
    r = sub.add_parser("redactar")
    r.add_argument("--tipo", required=True, choices=sorted(issues.TIPOS))
    sub.add_parser("publicar").add_argument("id")
    sub.add_parser("descartar").add_argument("id")
    try:
        o = p.parse_args(args)
    except (argparse.ArgumentError, SystemExit):
        print("uso: secre issues [redactar --tipo T | publicar <id> | descartar <id>]", file=sys.stderr)
        return 2
    raiz = _raiz()
    try:
        if o.orden == "redactar":
            contexto = json.loads(sys.stdin.read() or "{}")
            b = redactar_y_avisar(raiz, o.tipo, contexto if isinstance(contexto, dict) else {})
            salida = {"ok": True, "borrador": b.para_app() if b else None,
                      "detalle": "Borrador listo" if b else "Ya hay uno igual o se ha llegado al tope del día"}
        elif o.orden == "publicar":
            salida = issues.publicar(raiz, o.id, aprobar=aprobador(raiz, o.id))
        elif o.orden == "descartar":
            salida = issues.descartar(raiz, o.id)
        else:
            salida = estado(raiz)
    except (issues.ErrorIssue, ValueError) as exc:
        salida = {"ok": False, "detalle": str(exc)}
    print(json.dumps(salida, ensure_ascii=False))
    return 0 if salida.get("ok") else 1
