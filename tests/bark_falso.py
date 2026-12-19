"""Un servidor Bark de mentira en 127.0.0.1 para las pruebas.

Apunta cada POST (el JSON tal cual llega) y contesta como bark-server:
`{"code": 200}`. Con `caido = True` contesta 500. `descifrados()` devuelve
los pushes ya descifrados con la clave de la prueba (`openssl`), para
comprobar lo que de verdad vería el iPhone.
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from lasecre import bark

CLAVE = "clave-de-prueba-de-32-caracteres"  # 32 caracteres: AES-256
assert len(CLAVE) == 32


class BarkFalso:
    def __init__(self) -> None:
        self.recibidos: list[dict] = []
        self.caido = False
        falso = self

        class Manejador(BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802
                largo = int(self.headers.get("Content-Length") or 0)
                cuerpo = self.rfile.read(largo)
                if falso.caido:
                    self.send_response(500)
                    self.end_headers()
                    return
                falso.recibidos.append(json.loads(cuerpo or b"{}"))
                datos = json.dumps({"code": 200, "message": "success"}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(datos)))
                self.end_headers()
                self.wfile.write(datos)

            def log_message(self, *_args) -> None:
                pass

        self.servidor = ThreadingHTTPServer(("127.0.0.1", 0), Manejador)
        self.url = f"http://127.0.0.1:{self.servidor.server_address[1]}/llave-de-prueba"
        self._hilo = threading.Thread(target=self.servidor.serve_forever,
                                      kwargs={"poll_interval": 0.02}, daemon=True)
        self._hilo.start()

    def cerrar(self) -> None:
        self.servidor.shutdown()
        self.servidor.server_close()

    def descifrados(self) -> list[dict]:
        """Cada push como lo ve la app: el JSON descifrado y, fuera, `id` y `delete`."""
        vistos = []
        for crudo in self.recibidos:
            if "ciphertext" in crudo:
                dentro = json.loads(bark.descifrar(crudo["ciphertext"], CLAVE, crudo["iv"]))
                vistos.append({**dentro, **{k: v for k, v in crudo.items()
                                            if k not in ("ciphertext", "iv")}})
            else:
                vistos.append(dict(crudo))
        return vistos

    def env(self, ruta, clave: bool = True) -> None:
        """Escribe un `bark.env` de prueba que apunta a este servidor."""
        lineas = [f"BARK_URL={self.url}"]
        if clave:
            lineas.append(f"BARK_CIFRADO_CLAVE={CLAVE}")
        ruta.write_text("\n".join(lineas) + "\n", encoding="utf-8")
        ruta.chmod(0o600)
