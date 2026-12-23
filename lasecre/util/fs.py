"""Escritura atómica y cerrojos de fichero, los de todos los almacenes de la secre."""

from __future__ import annotations

import contextlib
import fcntl
import os
from collections.abc import Iterator
from pathlib import Path


def casa() -> Path:
    """El home de la cuenta, no `$HOME`: los crons de Hermes corren con `HOME`
    en el home del perfil, donde no está la configuración."""
    import pwd

    try:
        return Path(pwd.getpwuid(os.getuid()).pw_dir)
    except KeyError:
        return Path.home()


def escribir_atomico(ruta: Path | str, contenido: str | bytes, *, modo: int | None = 0o600,
                     fsync: bool = False) -> None:
    """Reescribe `ruta` entera o la deja como estaba.

    Temporal exclusivo (`O_EXCL`, nombre aleatorio) en el mismo directorio,
    creado con `modo` (como `os.open`: la umask manda; `None` es 0666, lo de
    `open`), `fsync` si se pide y `os.replace`. Crea el directorio si falta.
    El texto va en UTF-8. Si algo falla, el temporal se borra y el error sube.
    """
    ruta = Path(ruta)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    temporal = ruta.with_name(f".{ruta.name}.{os.getpid()}.{os.urandom(4).hex()}.tmp")
    descriptor = os.open(temporal, os.O_CREAT | os.O_EXCL | os.O_WRONLY,
                         0o666 if modo is None else modo)
    try:
        try:
            datos = memoryview(contenido.encode("utf-8") if isinstance(contenido, str) else contenido)
            while datos:
                datos = datos[os.write(descriptor, datos):]
            if fsync:
                os.fsync(descriptor)
        finally:
            os.close(descriptor)
        os.replace(temporal, ruta)
    except BaseException:
        with contextlib.suppress(OSError):
            temporal.unlink()
        raise


@contextlib.contextmanager
def cerrojo(ruta: Path | str, *, compartido: bool = False, bloqueante: bool = True,
            modo: int = 0o600) -> Iterator[int]:
    """`flock` sobre el fichero `ruta` (lo crea con `modo` si falta, y su directorio).

    Exclusivo salvo `compartido`. Sin `bloqueante`, `BlockingIOError` si otro
    lo tiene. Cada entrada abre su descriptor, así que vale entre procesos y
    entre hilos. Cede el descriptor.
    """
    ruta = Path(ruta)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(ruta, os.O_CREAT | os.O_RDWR, modo)
    try:
        fcntl.flock(descriptor, (fcntl.LOCK_SH if compartido else fcntl.LOCK_EX)
                    | (0 if bloqueante else fcntl.LOCK_NB))
        try:
            yield descriptor
        finally:
            fcntl.flock(descriptor, fcntl.LOCK_UN)
    finally:
        os.close(descriptor)
