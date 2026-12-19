"""Imágenes con gpt-image-2 a través de CLIProxyAPI.

Desde el 2026-11-18 la secre gasta ChatGPT por el proxy: primero una cuenta y,
si se agota, la siguiente. El `image_gen` de Hermes usaba otro camino, el pool
`openai-codex` del perfil, con un token caducado desde el 6-11. Así las
imágenes salen por la misma cuenta que responde y cambian de cuenta solas.

Solo biblioteca estándar: el proveedor de Hermes que lo usa vive en el plugin.
"""

from __future__ import annotations

import json
import mimetypes
import os
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Callable

from lasecre.util.http import abrir

PROXY = os.environ.get("SECRETARIA_PROXY_URL", "http://127.0.0.1:8317")
MODELO = "gpt-image-2"
TAMANOS = {"landscape": "1536x1024", "square": "1024x1024", "portrait": "1024x1536"}
# gpt-image-2 en calidad alta puede pasar de 2 min.
TIEMPO_MAXIMO = 300

Http = Callable[[str, bytes, dict, int], bytes]


class ErrorImagen(Exception):
    """El proxy no devolvió una imagen."""


def _http(url: str, cuerpo: bytes, cabeceras: dict, timeout: int) -> bytes:
    peticion = urllib.request.Request(url, data=cuerpo, headers=cabeceras, method="POST")
    return abrir(peticion, timeout=timeout).cuerpo


def generar(prompt: str, formato: str, calidad: str, *, clave: str,
            url: str = PROXY, http: Http | None = None) -> dict:
    """{b64, revised_prompt} de una imagen nueva. Lanza ErrorImagen si no la hay."""
    cuerpo = {"model": MODELO, "prompt": prompt,
              "size": TAMANOS.get(formato, TAMANOS["square"]), "quality": calidad, "n": 1}
    return _pedir(url, "/v1/images/generations", json.dumps(cuerpo).encode(),
                  "application/json", clave, http)


def editar(prompt: str, fotos: list[tuple[bytes, str]], formato: str, calidad: str, *,
           clave: str, url: str = PROXY, http: Http | None = None) -> dict:
    """Como `generar`, a partir de las fotos de la persona (`/v1/images/edits`, hasta 16)."""
    frontera = f"secre-{uuid.uuid4().hex}"
    partes: list[bytes] = []
    campos = {"model": MODELO, "prompt": prompt, "n": "1", "quality": calidad,
              "size": TAMANOS.get(formato, TAMANOS["square"])}
    for nombre, valor in campos.items():
        partes.append(f'--{frontera}\r\nContent-Disposition: form-data; name="{nombre}"\r\n\r\n'
                      f"{valor}\r\n".encode())
    for datos, fichero in fotos[:16]:
        tipo = mimetypes.guess_type(fichero)[0] or "image/png"
        partes.append(f'--{frontera}\r\nContent-Disposition: form-data; name="image[]"; '
                      f'filename="{fichero}"\r\nContent-Type: {tipo}\r\n\r\n'.encode()
                      + datos + b"\r\n")
    partes.append(f"--{frontera}--\r\n".encode())
    return _pedir(url, "/v1/images/edits", b"".join(partes),
                  f"multipart/form-data; boundary={frontera}", clave, http)


def leer_foto(referencia: str) -> tuple[bytes, str]:
    """Los bytes y el nombre de una foto: ruta local (la caché de Telegram) o URL."""
    ruta = Path(referencia.removeprefix("file://"))
    if ruta.is_file():
        return ruta.read_bytes(), ruta.name
    with urllib.request.urlopen(referencia, timeout=30) as r:
        nombre = Path(urllib.parse.urlparse(referencia).path).name or "foto.png"
        return r.read(), nombre


def _pedir(url: str, ruta: str, cuerpo: bytes, tipo: str, clave: str, http: Http | None) -> dict:
    try:
        crudo = (http or _http)(url.rstrip("/") + ruta, cuerpo,
                                {"Authorization": f"Bearer {clave}", "Content-Type": tipo},
                                TIEMPO_MAXIMO)
        datos = json.loads(crudo)
    except Exception as exc:  # noqa: BLE001 — red, HTTP o JSON: el mismo aviso
        raise ErrorImagen(f"el proxy no generó la imagen ({type(exc).__name__}: {exc})") from exc
    primera = (datos.get("data") or [{}])[0]
    if not primera.get("b64_json"):
        raise ErrorImagen("el proxy respondió sin imagen")
    return {"b64": primera["b64_json"], "revised_prompt": primera.get("revised_prompt")}
