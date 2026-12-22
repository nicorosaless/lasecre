#!/usr/bin/env python3
"""Un amigo delante de su terminal: lanza `curl … | bash` en una pty y hace lo que le piden.

    amigo.py <orden> <fichero .p8> <clave mala de Composio> <transcripción>

Abre los enlaces de Tailscale cuando los VE en pantalla (si el instalador los tapa, se queda
esperando y esto falla), pega la clave de avisos, se equivoca con la de Composio, se la
salta y acaba con el código de emparejar. Imprime JSON: {codigo, corto, segundos, vistos, se_ve_la_clave}.
"""

from __future__ import annotations

import json
import os
import pty
import re
import select
import sys
import time
from pathlib import Path

TOPE_S = 900
ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def main() -> int:
    orden, p8, clave_mala, destino = sys.argv[1:5]
    pem = Path(p8).read_text()
    ts = Path("/tmp/falso-ts")
    ts.mkdir(exist_ok=True)
    guion = [("https://login.tailscale.com/a/", lambda: (ts / "sesion").touch(), ""),
             ("Ruta: ", None, "pegar\n"),
             ("pégalo aquí", None, pem),
             ("https://login.tailscale.com/f/serve", lambda: (ts / "https").touch(), ""),
             ("API key: ", None, clave_mala + "\n"),
             ("API key: ", None, "\n")]                # se la salta: la pondrá en la app
    inicio = time.monotonic()
    pid, fd = pty.fork()
    if pid == 0:
        os.execvp("bash", ["bash", "-c", orden])
    texto, desde, vistos = "", 0, []
    while time.monotonic() - inicio < TOPE_S:
        if select.select([fd], [], [], 0.5)[0]:
            try:
                trozo = os.read(fd, 65536)
            except OSError:
                break
            if not trozo:
                break
            texto += ANSI.sub("", trozo.decode("utf-8", "replace"))
        if guion and (n := texto.find(guion[0][0], desde)) >= 0:
            clave, hacer, escribir = guion.pop(0)
            desde = n + len(clave)
            vistos.append(clave)
            time.sleep(0.3)          # lo que tarda `stty -echo` en llegar
            if hacer:
                hacer()
            if escribir:
                os.write(fd, escribir.encode())
    else:
        os.kill(pid, 9)
    _, estado = os.waitpid(pid, 0)
    Path(destino).write_text(texto)
    corto = re.search(r"\b([0-9A-HJKMNP-TV-Z]{4}-[0-9A-HJKMNP-TV-Z]{4})\b", texto[texto.find("Sin cámara"):])
    cuerpo = pem.splitlines()[1][5:25]
    print(json.dumps({"codigo": os.waitstatus_to_exitcode(estado), "corto": corto.group(1) if corto else "",
                      "segundos": round(time.monotonic() - inicio), "vistos": vistos, "faltan": [g[0] for g in guion],
                      "se_ve_la_clave": cuerpo in texto or clave_mala in texto}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
