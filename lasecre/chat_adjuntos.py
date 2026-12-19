"""Los adjuntos del chat de la app: `<estado>/chat-adjuntos/<id>/`.

La app sube cada fichero aparte (`POST /api/chat/adjuntos?nombre=`) y luego lo cita
por `id` en el mensaje; el servidor resuelve la ruta y el tipo, nunca los acepta de la
app. Carpetas 0700 y ficheros 0600. Se borran a los 30 días, como el diario del chat.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path

CARPETA = "chat-adjuntos"
FICHA = "adjunto.json"
TOPE_BYTES = 25 * 1024 * 1024
DIAS_RETENCION = 30
_ID = re.compile(r"[0-9a-f]{16}")
_TIPO = re.compile(r"[a-z0-9][a-z0-9.+-]*/[a-z0-9][a-z0-9.+-]*")
_RARO = re.compile(r"[\x00-\x1f\x7f/\\:*?\"<>|]+")


class Invalido(ValueError):
    pass


def nombre_seguro(nombre: str | None) -> str:
    """El nombre visible sin carpetas ni caracteres raros; «adjunto» si no queda nada."""
    base = (nombre or "").replace("\\", "/").rsplit("/", 1)[-1]
    base = _RARO.sub("_", base).strip(" .")
    if len(base) > 120:
        raiz, punto, ext = base.rpartition(".")
        base = (raiz[: 119 - len(ext)] + punto + ext) if punto and len(ext) <= 10 else base[:120]
    return base or "adjunto"


def tipo_seguro(tipo: str | None) -> str:
    limpio = (tipo or "").split(";")[0].strip().lower()
    return limpio if _TIPO.fullmatch(limpio) else "application/octet-stream"


def clase_de(tipo: str) -> str:
    """`imagen`, `audio` o `documento`: cómo lo trata el agente."""
    if tipo.startswith("image/"):
        return "imagen"
    if tipo.startswith("audio/"):
        return "audio"
    return "documento"


class Adjuntos:
    def __init__(self, raiz: Path | str) -> None:
        self.carpeta = Path(raiz) / CARPETA

    def _de(self, id_: str) -> Path | None:
        return self.carpeta / id_ if isinstance(id_, str) and _ID.fullmatch(id_) else None

    def guardar(self, nombre: str | None, tipo: str | None, datos: bytes,
                ahora: datetime | None = None) -> dict:
        if not datos:
            raise Invalido("el adjunto está vacío")
        if len(datos) > TOPE_BYTES:
            raise Invalido("el adjunto pasa de 25 MB")
        self.carpeta.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(self.carpeta, 0o700)
        id_ = secrets.token_hex(8)
        carpeta = self.carpeta / id_
        carpeta.mkdir(mode=0o700)
        ficha = {"id": id_, "nombre": nombre_seguro(nombre), "tipo": tipo_seguro(tipo),
                 "bytes": len(datos),
                 "creado": (ahora or datetime.now(timezone.utc)).isoformat()}
        for fichero, contenido in ((ficha["nombre"], datos),
                                   (FICHA, json.dumps(ficha, ensure_ascii=False).encode())):
            fd = os.open(carpeta / fichero, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as f:
                f.write(contenido)
        return {k: ficha[k] for k in ("id", "nombre", "tipo", "bytes")}

    def resolver(self, id_: str) -> dict | None:
        """`{id, nombre, tipo, bytes, ruta}` o None si no existe."""
        carpeta = self._de(id_)
        if carpeta is None:
            return None
        try:
            ficha = json.loads((carpeta / FICHA).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        ruta = carpeta / nombre_seguro(ficha.get("nombre"))
        if not ruta.is_file():
            return None
        return {"id": id_, "nombre": ruta.name, "tipo": tipo_seguro(ficha.get("tipo")),
                "bytes": ruta.stat().st_size, "ruta": ruta}

    def limpiar(self, ahora: datetime | None = None, dias: int = DIAS_RETENCION) -> int:
        """Borra los de más de `dias` días (o sin ficha legible). Devuelve cuántos."""
        if not self.carpeta.is_dir():
            return 0
        limite = (ahora or datetime.now(timezone.utc)) - timedelta(days=dias)
        borrados = 0
        for carpeta in self.carpeta.iterdir():
            if not _ID.fullmatch(carpeta.name):
                continue
            try:
                creado = datetime.fromisoformat(
                    json.loads((carpeta / FICHA).read_text(encoding="utf-8"))["creado"])
            except (OSError, ValueError, KeyError, TypeError):
                creado = datetime.fromtimestamp(carpeta.stat().st_mtime, timezone.utc)
            if creado < limite:
                shutil.rmtree(carpeta, ignore_errors=True)
                borrados += 1
        return borrados
