"""La versión de la API entre la app y el ordenador (`docs/lasecre/contratos-app.md` §6.6).

La app manda `X-Lasecre-Api: <n>` en cada petición y `GET /api/instancia` contesta con
`api: {version, minima_app}`. Cada lado decide con eso si encajan (`movil/src/actualizar/compat.ts`).

- `API`: la que habla este backend. Solo sube con un cambio del contrato que no sea aditivo.
- `MINIMA_APP`: la app más vieja a la que este backend aún sirve. Subirla deja fuera a los
  iPhones que no se hayan actualizado: la app les dirá que se actualicen.
"""

from __future__ import annotations

import json
from pathlib import Path

API = 1
MINIMA_APP = 1
CABECERA = "X-Lasecre-Api"


_APP = Path(__file__).resolve().parent.parent / "config" / "lasecre" / "app.json"


def testflight(ruta: Path = _APP) -> str:
    """El enlace público del grupo de TestFlight (amigos). Lo da el ordenador para poder cambiarlo
    sin build nueva de la app; vacío hasta que exista. Solo `https://testflight.apple.com/…`."""
    try:
        url = str(json.loads(ruta.read_text(encoding="utf-8")).get("testflight") or "").strip()
    except (OSError, ValueError, AttributeError):
        return ""
    return url if url.startswith("https://testflight.apple.com/") else ""


def datos() -> dict:
    d = {"version": API, "minima_app": MINIMA_APP}
    enlace = testflight()
    if enlace:
        d["testflight"] = enlace
    return d


def de_la_app(cabecera: str | None) -> dict | None:
    """Lo que el ordenador sabe de la app que pregunta: su API y si encaja. Sin cabecera, None."""
    try:
        api = int((cabecera or "").strip())
    except ValueError:
        return None
    if api < 1:
        return None
    if api < MINIMA_APP:
        return {"api": api, "compatible": False, "que_hacer": "actualizar_app"}
    if api > API:
        # Una app que pide una API que este ordenador no tiene: el ordenador va por detrás.
        return {"api": api, "compatible": False, "que_hacer": "actualizar_ordenador"}
    return {"api": api, "compatible": True, "que_hacer": None}
