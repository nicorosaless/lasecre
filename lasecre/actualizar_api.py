"""`/api/actualizacion`: lo que ve y toca la app de las actualizaciones del ordenador.

Contrato en `docs/lasecre/contratos-app.md` §6. El enlace solo adapta HTTP; aquí
va la lógica, sin red ni systemd propios (los pone `lasecre.actualizar`).

- `GET` → el estado: versión, canal, automático, fase en curso, el último
  resultado y la versión disponible si ya se buscó.
- `POST {"accion": "instalar"|"buscar", "uid"}`:
  - `instalar` (por defecto) lanza la unidad `lasecre-actualizar.service`
    con la marca «ahora» y responde 202; el progreso llega por el SSE
    (`event: actualizacion`);
  - `buscar` mira el canal ahora y responde con `disponible`.
- `PUT {"canal"?, "automatico"?}` → el estado.

El SSE no lleva `id:` (no se guarda en el diario): `evento(raiz, visto)` dice
si la fase cambió desde la última vez y qué mandar.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from lasecre import actualizar as act
from lasecre import actualizar_cli, version_api

RUTA = "/api/actualizacion"
_UID = re.compile(r"[0-9A-Za-z-]{8,64}")


def estado(a: act.Actualizador, api_app: str | None = None) -> dict:
    r = a.resumen()
    est = a.estado()
    actual = r["actual"]
    return {"ok": True,
            "actual": {"version": actual.get("version"), "canal": actual.get("canal"),
                       "secuencia": actual.get("secuencia")},
            "anterior": r["anterior"], "canal": est.canal, "automatico": est.automatico,
            "fuente": bool(est.fuente), "fase": est.fase or None,
            "version_en_curso": est.version_en_curso or None,
            "disponible": est.disponible or None, "ultimo": est.ultimo,
            "api": version_api.datos(), "app": version_api.de_la_app(api_app)}


def manejar(metodo: str, datos, a: act.Actualizador, api_app: str | None = None) -> tuple[int, dict]:
    datos = datos if isinstance(datos, dict) else {}

    if metodo == "GET":
        return 200, estado(a, api_app)
    if metodo == "PUT":
        canal, automatico = datos.get("canal"), datos.get("automatico")
        if canal is None and automatico is None:
            return 400, {"ok": False, "error": "manda «canal» o «automatico»"}
        if automatico is not None and not isinstance(automatico, bool):
            return 400, {"ok": False, "error": "«automatico» es true o false"}
        try:
            act.cambiar(a.raiz, canal=canal, automatico=automatico)
        except act.ErrorActualizar as exc:
            return 400, {"ok": False, "error": str(exc)}
        return 200, estado(a, api_app)
    if metodo == "POST":
        uid = datos.get("uid")
        if uid is not None and not (isinstance(uid, str) and _UID.fullmatch(uid)):
            return 400, {"ok": False, "error": "«uid» no válido"}
        accion = datos.get("accion") or "instalar"
        if accion == "buscar":
            try:
                a.buscar()
            except act.ErrorActualizar as exc:
                return 200, {**estado(a, api_app), "error": str(exc)}
            return 200, estado(a, api_app)
        if accion != "instalar":
            return 400, {"ok": False, "error": "«accion» es instalar o buscar"}
        est = a.estado()
        if uid and uid == est.ultimo_uid:
            return 202, {**estado(a, api_app), "repetida": True}
        if est.fase in ("bajando", "preparando", "cambiando", "probando", "vuelta_atras"):
            return 409, {**estado(a, api_app), "ok": False, "error": "ya hay una actualización en marcha"}
        r = actualizar_cli.ejecutar(["--en-segundo-plano"], a)
        if not r.get("ok"):
            return 500, {"ok": False, "error": r.get("detalle") or "no he podido lanzarla"}
        est = a.estado()
        est.ultimo_uid = uid or ""
        est.fase = "buscando"
        est.guardar(a.raiz)
        return 202, estado(a, api_app)
    return 405, {"ok": False, "error": "método no permitido"}


def evento(raiz: Path, visto: str | None) -> tuple[str | None, dict | None]:
    """(marca, datos) si la fase cambió desde `visto`; si no, (visto, None)."""
    try:
        datos = json.loads((Path(raiz) / act.FICHERO_ESTADO).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return visto, None
    marca = f"{datos.get('fase')}|{datos.get('version_en_curso')}|{datos.get('cambiado')}"
    if marca == visto:
        return visto, None
    if visto is None:  # la primera vez solo se apunta: el estado ya lo da el GET
        return marca, None
    ultimo = (datos.get("historial") or [None])[-1]
    return marca, {"fase": datos.get("fase") or None, "version": datos.get("version_en_curso") or
                   (ultimo or {}).get("version"), "ultimo": ultimo}
