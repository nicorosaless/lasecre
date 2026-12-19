#!/usr/bin/env python3
"""Reenvía TCP de `0.0.0.0:<desde>` a `127.0.0.1:<hacia>` (modo demo).

El enlace escucha solo en 127.0.0.1 dentro del contenedor; `docker -p` llega
por la interfaz del contenedor. Esto los une sin tocar el enlace: los bytes
pasan tal cual, así que `Tailscale-User-Login` y las cabeceras de proxy de
`tailscale serve` llegan al enlace como en una máquina de verdad.
"""
import socket
import sys
import threading


def copiar(origen: socket.socket, destino: socket.socket) -> None:
    try:
        while datos := origen.recv(65536):
            destino.sendall(datos)
    except OSError:
        pass
    finally:
        for s in (origen, destino):
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


def main() -> None:
    desde, hacia = int(sys.argv[1]), int(sys.argv[2])
    oido = socket.create_server(("0.0.0.0", desde), reuse_port=True)
    while True:
        cliente, _ = oido.accept()
        try:
            servidor = socket.create_connection(("127.0.0.1", hacia), timeout=5)
            servidor.settimeout(None)
        except OSError:
            cliente.close()
            continue
        for a, b in ((cliente, servidor), (servidor, cliente)):
            threading.Thread(target=copiar, args=(a, b), daemon=True).start()


if __name__ == "__main__":
    main()
