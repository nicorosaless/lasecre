"""Dónde y con qué nombre queda un fichero bajado con la sesión del navegador.

Todo cae dentro de `~/src/upc`, en la carpeta que se pida (relativa a esa raíz)
o en `_descargas/<host>/`. No se pisa nada: si ya existe un fichero con el
mismo nombre y el mismo contenido se reutiliza; si el contenido es otro, se
guarda como «nombre (2).pdf».
"""

from __future__ import annotations

import hashlib
import mimetypes
import re
from pathlib import Path, PurePosixPath
from urllib.parse import unquote, urlsplit

from lasecre.util.fs import escribir_atomico

LIMITE_BYTES = 200 * 1024 * 1024


class DescargaError(Exception):
    """El mensaje no cita cookies, tokens ni el contenido descargado."""


_DRIVE_FICHERO = re.compile(r"^/file/d/([A-Za-z0-9_-]+)")
_DOCS = re.compile(r"^/(document|presentation|spreadsheets)/d/([A-Za-z0-9_-]+)")
_EXPORTACION = {
    "document": "export?format=pdf",
    "presentation": "export/pdf",
    "spreadsheets": "export?format=xlsx",
}


def url_de_descarga(url: str) -> str:
    """La vista de un fichero de Drive o de un Doc, convertida en su descarga."""
    partes = urlsplit(url)
    if partes.hostname == "drive.google.com":
        encontrado = _DRIVE_FICHERO.match(partes.path)
        if encontrado:
            return f"https://drive.google.com/uc?export=download&id={encontrado.group(1)}"
    if partes.hostname == "docs.google.com":
        encontrado = _DOCS.match(partes.path)
        if encontrado:
            tipo, ident = encontrado.groups()
            return f"https://docs.google.com/{tipo}/d/{ident}/{_EXPORTACION[tipo]}"
    return url


_MAX_NOMBRE = 180  # bytes


def _limpiar(nombre: str) -> str:
    nombre = PurePosixPath(nombre.replace("\\", "/")).name
    nombre = re.sub(r"[\x00-\x1f/]", "", nombre).strip().lstrip(".")
    # Por bytes, no por caracteres: el temporal de escribir_atomico añade hasta
    # 22 y el disco no admite más de 255 (revisión del 9-12).
    if len(nombre.encode()) <= _MAX_NOMBRE:
        return nombre
    extension = PurePosixPath(nombre).suffix
    if len(extension.encode()) > 16:
        extension = ""
    raiz = nombre[:len(nombre) - len(extension)] if extension else nombre
    tope = _MAX_NOMBRE - len(extension.encode())
    return raiz.encode()[:tope].decode("utf-8", "ignore").rstrip() + extension


def nombre_de(disposicion: str, url: str, tipo: str) -> str:
    nombre = ""
    extendido = re.search(r"filename\*\s*=\s*[^']*'[^']*'([^;]+)", disposicion or "", re.IGNORECASE)
    simple = re.search(r'filename\s*=\s*"?([^";]+)"?', disposicion or "", re.IGNORECASE)
    if extendido:
        nombre = unquote(extendido.group(1).strip())
    elif simple:
        nombre = simple.group(1).strip()
    if not _limpiar(nombre):
        nombre = unquote(PurePosixPath(urlsplit(url).path).name)
    nombre = _limpiar(nombre) or "descarga"
    if not PurePosixPath(nombre).suffix:
        extension = mimetypes.guess_extension(tipo or "") or ""
        nombre += extension
    return nombre


def carpeta_segura(raiz_upc: Path, carpeta: str) -> Path:
    relativa = PurePosixPath(carpeta.strip())
    if relativa.is_absolute() or not relativa.parts:
        raise DescargaError("la carpeta tiene que ser relativa a ~/src/upc")
    if any(parte in ("..", "") or parte.startswith(".") for parte in relativa.parts):
        raise DescargaError("la carpeta no puede subir de nivel ni ser oculta")
    raiz = Path(raiz_upc).resolve()
    destino = (raiz / relativa).resolve()
    if destino != raiz and raiz not in destino.parents:
        raise DescargaError("la carpeta queda fuera de ~/src/upc")
    return destino


def _sha256(datos: bytes) -> str:
    return hashlib.sha256(datos).hexdigest()


def guardar(datos: bytes, nombre: str, raiz_upc: Path, carpeta: str) -> Path:
    if len(datos) > LIMITE_BYTES:
        raise DescargaError("el fichero supera el límite de descarga")
    directorio = carpeta_segura(raiz_upc, carpeta)
    directorio.mkdir(parents=True, exist_ok=True)
    base = PurePosixPath(_limpiar(nombre) or "descarga")
    huella = _sha256(datos)
    for n in range(1, 1000):
        candidato = directorio / (base.name if n == 1 else f"{base.stem} ({n}){base.suffix}")
        if candidato.exists():
            if candidato.is_file() and _sha256(candidato.read_bytes()) == huella:
                return candidato
            continue
        escribir_atomico(candidato, datos, modo=0o644)
        return candidato
    raise DescargaError("demasiadas copias con el mismo nombre")
