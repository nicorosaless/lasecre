"""El núcleo no nombra ninguna institución (docs/lasecre/plan-nucleo.md §3).

La UPC vive en `modulos/lasecre_upc/`. Dentro de `lasecre/` y del plugin no
queda ninguna mención (`DEUDA` llegó a 0 el martes 15 de diciembre de 2026): un
fichero que la nombre falla. `secretaria-upc` no cuenta aquí: es el nombre de
ejecución de la instancia privada del autor (perfil y estado), que se migra en su corte.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
# Sin letra delante (no cuenta «interrupción» ni «caracola»); `raco_api`,
# «UPCommons» y `gmail_upc` sí.
INSTITUCION = re.compile(r"(?<![a-záéíóúñ])(upc(?!oming)|rac[oó](?![a-záéíóúñ])|atenea|fib\b)", re.I)

# Fecha de la foto: el martes 15 de diciembre de 2026 (rama P-2612-lasecre-nucleo).
DEUDA: dict[str, int] = {
}


def menciones() -> dict[str, int]:
    ficheros = subprocess.run(["git", "ls-files", "lasecre", "plugin"], cwd=RAIZ, check=True,
                              capture_output=True, text=True).stdout.split()
    salida = {}
    for f in ficheros:
        if not f.endswith(".py"):
            continue
        texto = (RAIZ / f).read_text(encoding="utf-8").replace("secretaria-upc", "").replace("SECRETARIA-UPC", "")
        n = len(INSTITUCION.findall(texto))
        if n:
            salida[f] = n
    return salida


def test_la_deuda_solo_encoge():
    hoy = menciones()
    nuevos = {f: n for f, n in hoy.items() if f not in DEUDA}
    suben = {f: (DEUDA[f], n) for f, n in hoy.items() if f in DEUDA and n > DEUDA[f]}
    assert not nuevos, f"nombran la institución y no estaban en la deuda: {nuevos}"
    assert not suben, f"más menciones que en la deuda (antes, ahora): {suben}"


def test_la_deuda_esta_al_dia():
    hoy = menciones()
    bajan = {f: (n, hoy.get(f, 0)) for f, n in DEUDA.items() if hoy.get(f, 0) < n}
    assert not bajan, f"baja estos números en DEUDA (antes, ahora): {bajan}"
