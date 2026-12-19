"""Credenciales del almacén `pw` de la persona, para los logins web de la secre.

`pw` es el gestor de contraseñas compartido entre el Mac y Ubuntu (sops + age).
Aquí solo se lee: usuario y contraseña de una entrada, con la contraseña
envuelta en `Credencial` para que no salga en ningún repr, y el código TOTP
envuelto en `Codigo`. Un fallo de `pw` no propaga su stdout ni su stderr:
podrían llevar el valor.

Los dominios de una entrada (`url` y `hosts`) quedan en claro en el fichero
cifrado (`unencrypted_regex: ^(url|hosts)$`): se leen sin descifrar nada, para
comprobar que la pestaña está donde toca antes de pedir la contraseña.
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from urllib.parse import urlsplit

from lasecre.dosfa import Codigo
from lasecre.credenciales import Credencial, Credenciales

BINARIO = Path.home() / ".local/bin/pw"
ALMACEN = Path.home() / ".local/share/pw/entries"
_NOMBRE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
_CODIGO = re.compile(r"\d{6,8}")


class PwError(Exception):
    """No cita la salida de `pw`."""


def host_de(url: str) -> str:
    """El host de una URL o de un dominio suelto, en minúsculas, como `pw`."""
    texto = (url or "").strip()
    if "://" not in texto:
        texto = "https://" + texto
    try:
        return (urlsplit(texto).hostname or "").lower()
    except ValueError:
        return ""


def host_coincide(entrada: str, pagina: str) -> bool:
    """¿`pagina` es el host de la entrada o un subdominio suyo? (`pw fill`)."""
    entrada, pagina = (entrada or "").lower(), (pagina or "").lower()
    return bool(entrada) and (pagina == entrada or pagina.endswith("." + entrada))


class CredencialesPw:
    def __init__(self, nombre: str, *, binario: Path | str = BINARIO,
                 almacen: Path | str = ALMACEN) -> None:
        self.nombre = nombre
        self.binario = Path(binario)
        self.almacen = Path(almacen)

    def cargar(self) -> Credenciales:
        usuario = self._campo("get", "username").strip()
        password = self._campo("get")
        if not usuario or not password:
            raise PwError(f"La entrada {self.nombre} de pw no tiene usuario y contraseña")
        return Credenciales(usuario=usuario, password=Credencial(password))

    def totp(self) -> Codigo:
        """El código TOTP de la entrada, sin que el valor salga de `Codigo`."""
        valor = self._campo("otp").strip()
        if not _CODIGO.fullmatch(valor):
            raise PwError(f"pw no dio un código TOTP para {self.nombre}")
        return Codigo(valor)

    def hosts(self) -> tuple[str, ...]:
        """Los dominios de login de la entrada (`url` y `hosts`), sin descifrar."""
        if not isinstance(self.nombre, str) or not _NOMBRE.fullmatch(self.nombre):
            raise PwError("nombre de entrada de pw no válido")
        ruta = self.almacen / f"{self.nombre}.sops.json"
        try:
            datos = json.loads(ruta.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise PwError(f"pw no tiene la entrada {self.nombre}") from None
        crudos = [datos.get("url") or ""] + list(datos.get("hosts") or [])
        vistos: list[str] = []
        for crudo in crudos:
            host = host_de(crudo) if isinstance(crudo, str) else ""
            if host and host not in vistos:
                vistos.append(host)
        return tuple(vistos)

    def _campo(self, orden: str, *campo: str) -> str:
        fallo = False
        try:
            proceso = subprocess.run(
                [str(self.binario), orden, self.nombre, *campo, "--stdout"],
                capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL,
            )
            fallo = proceso.returncode != 0
        except (OSError, subprocess.SubprocessError, UnicodeError):
            fallo = True
        if fallo:
            raise PwError(f"pw no pudo leer la entrada {self.nombre}") from None
        return proceso.stdout.removesuffix("\n")
