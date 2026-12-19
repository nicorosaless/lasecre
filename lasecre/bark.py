"""Bark: el canal de los avisos de la secre al iPhone (plan-secre-bark, puntos 2 y 6).

Desde el 2026-11-24 la secre ya no pasa por un script de avisos de la caja:
manda ella el JSON a `BARK_URL` (`bark.env`, 0600, `ruta_env`) con los
parámetros de Bark (`group`, `icon`, `level`, `markdown`, `url`, `id`,
`delete`, `ttl`, `copy`, `isArchive`; https://github.com/Finb/Bark/blob/master/docs/en-us/params.md).

**Todo va cifrado** (docs/en-us/encryption.md y
`NotificationServiceExtension/Processor/CiphertextProcessor.swift` de Bark):
el push entero se pasa a JSON, se cifra con AES-256-CBC (PKCS7) y va en
`ciphertext` (base64) con su `iv` (16 caracteres, uno nuevo por push). La app
descifra con la clave que la persona puso en «Push Encryption» y usa el JSON
descifrado como si fuera el push. Fuera del cifrado solo queda `id`, que lo
necesita el servidor para reemplazar o borrar (`apns-collapse-id`): es un
hash de la clave del evento, no dice nada. Un borrado (`delete`) no lleva
contenido.

La clave vive en `bark.env`:

    BARK_URL=https://api.day.app/<llave del dispositivo>
    BARK_CIFRADO_CLAVE=<32 caracteres ASCII>     # AES-256
    BARK_CIFRADO_IV=<16 caracteres>              # opcional: sin él, uno al azar por push

Sin `BARK_CIFRADO_CLAVE` (o con una que no mide 32), `Bark.disponible` es
False y no sale nada por Bark: el repartidor manda lo sensible por Telegram,
como antes, y lo demás espera a que haya clave (punto 6).

El cifrado es AES-CBC con PKCS7 de la `libcrypto` del sistema (la misma
OpenSSL que trae `openssl` y que enlaza Python) por `ctypes`: el dominio sigue
sin dependencias y la clave no sale del proceso. Antes iba por `openssl enc
-K <hex>` y cualquiera que mirase `ps` o `/proc/<pid>/cmdline` la veía;
`openssl enc` no acepta una clave raw por fichero ni por descriptor (`-kfile`
y `-pass` derivan otra clave), así que el subproceso no tenía arreglo.
Nunca se imprime ni se registra la clave, ni el cuerpo de un push: los
errores dicen el código HTTP y nada más.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import string
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from lasecre.util.http import abrir

LARGO_CLAVE = 32   # AES-256
LARGO_IV = 16      # CBC
_IV = string.ascii_letters + string.digits

# `post(url, cuerpo) -> respuesta JSON`; para las pruebas.
Post = Callable[[str, bytes], dict]


class BarkError(Exception):
    """El push no salió. El mensaje no lleva ni la clave ni el cuerpo."""


class SinClave(BarkError):
    """No hay clave de cifrado: no se manda nada por Bark."""


def ruta_env() -> Path:
    """`$SECRETARIA_BARK_ENV`, el de la caja del autor (`lasecre.legado`) o
    `~/.config/lasecre/bark.env`."""
    from lasecre import legado

    propia = os.environ.get("SECRETARIA_BARK_ENV")
    if propia:
        return Path(propia)
    del_autor = legado.valor("bark_env")
    if del_autor:
        return casa() / str(del_autor).removeprefix("~/")
    return casa() / ".config" / "lasecre" / "bark.env"


def casa() -> Path:
    """El home de la cuenta, no `$HOME`: los crons de Hermes corren con `HOME`
    en el home del perfil, donde no está el `bark.env`."""
    import pwd

    try:
        return Path(pwd.getpwuid(os.getuid()).pw_dir)
    except KeyError:
        return Path.home()


def _leer_env(ruta: Path) -> dict[str, str]:
    valores = {}
    for linea in ruta.read_text(encoding="utf-8").splitlines():
        limpia = linea.strip()
        if not limpia or limpia.startswith("#") or "=" not in limpia:
            continue
        nombre, _, valor = limpia.partition("=")
        valores[nombre.strip()] = valor.strip().strip('"').strip("'")
    return valores


@dataclass(frozen=True)
class Config:
    url: str
    clave: str = field(default="", repr=False)
    iv: str = field(default="", repr=False)

    def __str__(self) -> str:
        return f"Bark({self.url.split('//')[-1].split('/')[0]}, cifra={self.cifra})"

    @property
    def cifra(self) -> bool:
        return len(self.clave.encode()) == LARGO_CLAVE and self.clave.isascii()

    @classmethod
    def leer(cls, ruta: Path | str | None = None) -> "Config | None":
        """La de `bark.env`; None sin fichero o sin `BARK_URL`."""
        try:
            valores = _leer_env(Path(ruta) if ruta else ruta_env())
        except OSError:
            return None
        url = valores.get("BARK_URL", "").rstrip("/")
        if not url.startswith(("http://", "https://")):
            return None
        iv = valores.get("BARK_CIFRADO_IV", "")
        return cls(url, valores.get("BARK_CIFRADO_CLAVE", ""),
                   iv if len(iv.encode()) == LARGO_IV and iv.isascii() else "")


_LIBCRYPTO = None


def _libcrypto():
    """La `libcrypto` del sistema, con los prototipos que se usan, o BarkError."""
    global _LIBCRYPTO
    if _LIBCRYPTO is not None:
        return _LIBCRYPTO
    import ctypes
    import ctypes.util

    nombre = ctypes.util.find_library("crypto")
    try:
        lib = ctypes.CDLL(nombre or "libcrypto.so.3")
    except OSError:
        raise BarkError("no encuentro libcrypto (OpenSSL) para cifrar") from None
    p, i, c = ctypes.c_void_p, ctypes.c_int, ctypes.c_char_p
    lib.EVP_CIPHER_CTX_new.restype = p
    lib.EVP_CIPHER_CTX_new.argtypes = []
    lib.EVP_CIPHER_CTX_free.restype = None
    lib.EVP_CIPHER_CTX_free.argtypes = [p]
    for bits in (128, 192, 256):
        funcion = getattr(lib, f"EVP_aes_{bits}_cbc")
        funcion.restype = p
        funcion.argtypes = []
    lib.EVP_CipherInit_ex.restype = i
    lib.EVP_CipherInit_ex.argtypes = [p, p, p, c, c, i]
    lib.EVP_CipherUpdate.restype = i
    lib.EVP_CipherUpdate.argtypes = [p, c, ctypes.POINTER(i), c, i]
    lib.EVP_CipherFinal_ex.restype = i
    lib.EVP_CipherFinal_ex.argtypes = [p, c, ctypes.POINTER(i)]
    _LIBCRYPTO = lib
    return lib


def _aes_cbc(entrada: bytes, clave: str, iv: str, cifra: bool) -> bytes:
    """AES-CBC con PKCS7 (lo de `openssl enc -aes-N-cbc`), sin salir del proceso."""
    import ctypes

    llave, vector = clave.encode(), iv.encode()
    bits = len(llave) * 8
    if bits not in (128, 192, 256):
        raise BarkError("la clave de cifrado mide 16, 24 o 32 caracteres")
    if len(vector) != LARGO_IV:
        raise BarkError("el iv mide 16 caracteres")
    lib = _libcrypto()
    ctx = lib.EVP_CIPHER_CTX_new()
    if not ctx:
        raise BarkError("libcrypto no pudo cifrar")
    try:
        salida = ctypes.create_string_buffer(len(entrada) + 32)
        hecho, final = ctypes.c_int(0), ctypes.c_int(0)
        algoritmo = getattr(lib, f"EVP_aes_{bits}_cbc")()
        if lib.EVP_CipherInit_ex(ctx, algoritmo, None, llave, vector, 1 if cifra else 0) != 1 \
                or lib.EVP_CipherUpdate(ctx, salida, ctypes.byref(hecho), entrada,
                                        len(entrada)) != 1:
            raise BarkError("libcrypto no pudo cifrar")
        resto = ctypes.create_string_buffer(32)
        if lib.EVP_CipherFinal_ex(ctx, resto, ctypes.byref(final)) != 1:
            raise BarkError("libcrypto no pudo cifrar" if cifra else "no se pudo descifrar")
        return salida.raw[:hecho.value] + resto.raw[:final.value]
    finally:
        lib.EVP_CIPHER_CTX_free(ctx)


def cifrar(texto: str, clave: str, iv: str) -> str:
    """`ciphertext` de Bark: AES-CBC con PKCS7 y base64 en una línea."""
    return base64.b64encode(_aes_cbc(texto.encode("utf-8"), clave, iv, cifra=True)).decode()


def descifrar(cifrado: str, clave: str, iv: str) -> str:
    """Lo contrario de `cifrar` (pruebas y `secre-bark-muestra`)."""
    try:
        crudo = base64.b64decode(cifrado.strip(), validate=True)
    except (ValueError, TypeError):
        raise BarkError("no se pudo descifrar") from None
    return _aes_cbc(crudo, clave, iv, cifra=False).decode("utf-8")


def id_de(clave: str) -> str:
    """El `id` de Bark de un asunto: estable, corto y sin nada legible."""
    return "s" + hashlib.sha256(f"secre:{clave}".encode()).hexdigest()[:20]


def _post(url: str, cuerpo: bytes) -> dict:
    peticion = urllib.request.Request(url, data=cuerpo, method="POST",
                                      headers={"Content-Type": "application/json; charset=utf-8"})
    try:
        crudo = abrir(peticion, timeout=15).cuerpo
    except urllib.error.HTTPError as error:
        raise BarkError(f"Bark contestó HTTP {error.code}") from None
    except Exception as error:  # noqa: BLE001 — la URL lleva la llave del dispositivo
        raise BarkError(f"Bark no responde ({type(error).__name__})") from None
    try:
        return json.loads(crudo or b"{}")
    except ValueError:
        raise BarkError("Bark contestó algo ilegible") from None


class Bark:
    """El canal. `config=None` lee `bark.env` al usarlo; `post` es el HTTP."""

    def __init__(self, config: Config | None = None, post: Post | None = None) -> None:
        self._config = config
        self._leida = config is not None
        self._post = post or _post

    @property
    def config(self) -> Config | None:
        if not self._leida:
            self._config = Config.leer()
            self._leida = True
        return self._config

    @property
    def disponible(self) -> bool:
        config = self.config
        return bool(config and config.cifra)

    def cuerpo(self, push: dict) -> dict:
        """Lo que va por la red: `ciphertext`, `iv` e `id`."""
        config = self.config
        if not (config and config.cifra):
            raise SinClave("sin clave de cifrado de Bark")
        iv = config.iv or "".join(secrets.choice(_IV) for _ in range(LARGO_IV))
        dentro = {k: v for k, v in push.items() if v not in (None, "") and k != "id"}
        fuera = {"ciphertext": cifrar(json.dumps(dentro, ensure_ascii=False), config.clave, iv),
                 "iv": iv}
        if push.get("id"):
            fuera["id"] = str(push["id"])
        return fuera

    def _mandar(self, cuerpo: dict) -> None:
        config = self.config
        if config is None:
            raise SinClave("sin BARK_URL")
        respuesta = self._post(config.url, json.dumps(cuerpo).encode())
        if not isinstance(respuesta, dict) or respuesta.get("code") != 200:
            codigo = respuesta.get("code") if isinstance(respuesta, dict) else "?"
            raise BarkError(f"Bark rechazó el push (code {codigo})")

    def enviar(self, push: dict) -> None:
        """Manda el push cifrado. Lanza `SinClave` o `BarkError`."""
        self._mandar(self.cuerpo(push))

    def borrar(self, id_: str) -> None:
        """Quita la notificación `id_` del centro y del historial de Bark."""
        if not self.config:
            raise SinClave("sin BARK_URL")
        self._mandar({"id": str(id_), "delete": "1"})


__all__ = ["Bark", "BarkError", "Config", "SinClave", "cifrar", "descifrar", "id_de", "ruta_env"]
