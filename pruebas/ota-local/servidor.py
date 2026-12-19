#!/usr/bin/env python3
"""Un servidor de expo-updates (protocolo v1) para probar el cliente de la app en el simulador.

SOLO PARA PRUEBAS. La app de verdad baja sus JS de EAS Update (docs/lasecre/plan-instalar.md §1);
esto hace de EAS en la prueba del paso 4: sirve un `expo export` a la build Release del simulador.

    python3 -I pruebas/ota-local/servidor.py --dist <dir de expo export> --huella <runtimeVersion> [--puerto 18777]

- `GET /manifiesto`: si la app pide la misma huella nativa (`expo-runtime-version`) y no lleva ya
  este JS (`expo-current-update-id`), responde el manifiesto (multipart/mixed). Si la huella no
  coincide, o ya lo lleva, la directiva `noUpdateAvailable`. Cada petición sale en el log con lo
  que pidió y lo que se respondió.
- `GET /recursos/<ruta>`: los ficheros del export, solo los que nombra su metadata.json.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import sys
import uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

LIMITE = "lasecre-ota-prueba"


def b64url_sha256(datos: bytes) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(datos).digest()).rstrip(b"=").decode()


def preparar(dist: Path, huella: str, base: str) -> tuple[dict, dict[str, Path]]:
    meta = json.loads((dist / "metadata.json").read_text())["fileMetadata"]["ios"]
    servibles: dict[str, Path] = {}

    def recurso(ruta: str, ext: str, tipo: str) -> dict:
        fichero = dist / ruta
        datos = fichero.read_bytes()
        servibles[ruta] = fichero
        return {"hash": b64url_sha256(datos), "key": hashlib.md5(datos).hexdigest(),  # noqa: S324 (clave, no seguridad)
                "fileExtension": f".{ext}" if ext else "", "contentType": tipo,
                "url": f"{base}/recursos/{ruta}"}

    lanzador = recurso(meta["bundle"], "bundle", "application/javascript")
    assets = [recurso(a["path"], a.get("ext", ""), "application/octet-stream") for a in meta.get("assets", [])]
    id_ = str(uuid.UUID(bytes=hashlib.sha256(lanzador["hash"].encode()).digest()[:16], version=4))
    manifiesto = {"id": id_, "createdAt": datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
                  "runtimeVersion": huella, "launchAsset": lanzador, "assets": assets, "metadata": {},
                  "extra": {}}
    return manifiesto, servibles


def multipart(partes: list[tuple[str, dict]]) -> bytes:
    trozos = []
    for nombre, cuerpo in partes:
        trozos.append(f"--{LIMITE}\r\ncontent-type: application/json; charset=utf-8\r\n"
                      f'content-disposition: form-data; name="{nombre}"\r\n\r\n{json.dumps(cuerpo)}\r\n')
    trozos.append(f"--{LIMITE}--\r\n")
    return "".join(trozos).encode()


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--dist", required=True)
    p.add_argument("--huella", required=True)
    p.add_argument("--puerto", type=int, default=18777)
    p.add_argument("--base", default=None, help="URL con la que la app ve este servidor")
    a = p.parse_args()
    base = a.base or f"http://127.0.0.1:{a.puerto}"
    manifiesto, servibles = preparar(Path(a.dist), a.huella, base)
    print(json.dumps({"listo": True, "id": manifiesto["id"], "huella": a.huella,
                      "assets": len(manifiesto["assets"])}), flush=True)

    class Manejador(BaseHTTPRequestHandler):
        def log_message(self, *args) -> None:
            pass

        def _apuntar(self, **datos) -> None:
            print(json.dumps({"ruta": self.path.split("?")[0], **datos}, ensure_ascii=False), flush=True)

        def do_GET(self) -> None:  # noqa: N802
            ruta = self.path.split("?")[0]
            if ruta == "/manifiesto":
                pide = self.headers.get("expo-runtime-version")
                actual = self.headers.get("expo-current-update-id")
                canal = self.headers.get("expo-channel-name")
                if pide == a.huella and actual != manifiesto["id"]:
                    cuerpo, respuesta = multipart([("manifest", manifiesto), ("extensions", {"assetRequestHeaders": {}})]), "manifiesto"
                else:
                    cuerpo, respuesta = multipart([("directive", {"type": "noUpdateAvailable"})]), "noUpdateAvailable"
                self._apuntar(huella_app=pide, coincide=pide == a.huella, canal=canal, lleva=actual, respuesta=respuesta)
                self.send_response(200)
                self.send_header("expo-protocol-version", "1")
                self.send_header("expo-sfv-version", "0")
                self.send_header("cache-control", "private, max-age=0")
                self.send_header("content-type", f"multipart/mixed; boundary={LIMITE}")
                self.send_header("content-length", str(len(cuerpo)))
                self.end_headers()
                self.wfile.write(cuerpo)
                return
            if ruta.startswith("/recursos/") and ruta[len("/recursos/"):] in servibles:
                datos = servibles[ruta[len("/recursos/"):]].read_bytes()
                self._apuntar(bytes=len(datos))
                self.send_response(200)
                self.send_header("content-type", "application/octet-stream")
                self.send_header("content-length", str(len(datos)))
                self.end_headers()
                self.wfile.write(datos)
                return
            self._apuntar(respuesta=404)
            self.send_response(404)
            self.end_headers()

    ThreadingHTTPServer(("127.0.0.1", a.puerto), Manejador).serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
