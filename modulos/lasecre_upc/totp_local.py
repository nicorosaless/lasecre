"""TOTP local gratuito. La clave UPC persiste cifrada y solo se descifra en memoria."""

from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import struct
import time
import getpass
import json
import os
from pathlib import Path
import re
import subprocess
import sys

from lasecre.dosfa import Codigo
from lasecre.credenciales import Credencial, Credenciales

CONFIGURACION = Path.home() / ".config/secretaria-upc/totp.sops.json"
CONFIGURACION_LOGIN = Path.home() / ".config/secretaria-upc/login.sops.json"
IDENTIDAD = Path.home() / ".config/sops/age/keys.txt"


class AutenticadorError(Exception):
    """Mensaje fijo, sin stdout, stderr ni cadenas de excepciones externas."""


def _ejecutar(argv, *, entrada=None, entorno=None):
    fallo = False
    try:
        proceso = subprocess.run(
            [str(a) for a in argv], input=entrada, env=entorno,
            capture_output=True, text=True, timeout=30,
        )
        fallo = proceso.returncode != 0
    except (OSError, subprocess.SubprocessError, UnicodeError):
        fallo = True
    if fallo:
        raise AutenticadorError("La operación de TOTP local o cifrado falló")
    return proceso.stdout


def generar_codigo(secreto: str, instante: float) -> Codigo:
    clave = None
    if isinstance(secreto, str) and re.fullmatch(r"[A-Z2-7]{16,}", secreto):
        try:
            clave = base64.b32decode(secreto + "=" * (-len(secreto) % 8))
        except ValueError:
            pass
    if clave is None:
        raise AutenticadorError("La clave TOTP debe ser base32 válida")
    contador = int(instante // 30)
    firma = hmac.new(clave, struct.pack(">Q", contador), hashlib.sha1).digest()
    desplazamiento = firma[-1] & 15
    numero = int.from_bytes(firma[desplazamiento:desplazamiento + 4], "big") & 0x7fffffff
    return Codigo(f"{numero % 1000000:06d}")


def _leer_configuracion(configuracion, sops, campos):
    if not configuracion.exists():
        raise AutenticadorError("Acceso local pendiente de configurar")
    estado = configuracion.lstat()
    if (configuracion.is_symlink() or not configuracion.is_file()
            or estado.st_mode & 0o077 or estado.st_uid != os.getuid()):
        raise AutenticadorError("La configuración tiene permisos inseguros")
    entorno = dict(os.environ, SOPS_AGE_KEY_FILE=str(IDENTIDAD))
    texto = _ejecutar([sops, "decrypt", configuracion], entorno=entorno)
    fallo = False
    try:
        datos = json.loads(texto)
        fallo = not isinstance(datos, dict) or any(
            not isinstance(datos.get(k), str) or not datos[k].strip()
            for k in campos
        )
    except (ValueError, TypeError):
        fallo = True
    if fallo:
        raise AutenticadorError("Configuración de acceso local inválida")
    return datos


def _guardar_configuracion(configuracion, sops, datos):
    if configuracion.exists():
        raise AutenticadorError("Ya existe una configuración; se conserva")
    destinatario = _ejecutar(["age-keygen", "-y", IDENTIDAD]).strip()
    cifrado = _ejecutar([
        sops, "encrypt", "--age", destinatario,
        "--input-type", "json", "--output-type", "json",
        "--filename-override", "acceso.json",
    ], entrada=json.dumps(datos))
    configuracion.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    descriptor = os.open(configuracion, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w") as fichero:
        fichero.write(cifrado)


class AutenticadorLocal:
    def __init__(self, configuracion=CONFIGURACION, *, sops=None):
        self.configuracion = Path(configuracion)
        self.sops = Path(sops or Path.home() / ".local/bin/sops")

    def codigo(self, instante=None):
        datos = _leer_configuracion(self.configuracion, self.sops, ("secret",))
        return generar_codigo(datos["secret"], time.time() if instante is None else instante)

    def comprobar(self):
        self.codigo()
        return {"ok": True, "estado": "configurado_localmente"}

    def configurar(self):
        if self.configuracion.exists():
            raise AutenticadorError("Ya existe una configuración; se conserva")
        if not sys.stdin.isatty():
            raise AutenticadorError("Configura TOTP local desde una terminal interactiva")
        secreto = getpass.getpass("Clave manual del nuevo autenticador UPC, entrada oculta: ")
        secreto = secreto.replace(" ", "").upper().rstrip("=")
        generar_codigo(secreto, time.time())
        datos = {"secret": secreto}
        _guardar_configuracion(self.configuracion, self.sops, datos)
        return self.comprobar()


class CredencialesLocales:
    def __init__(self, configuracion=CONFIGURACION_LOGIN, *, sops=None):
        self.configuracion = Path(configuracion)
        self.sops = Path(sops or Path.home() / ".local/bin/sops")

    def cargar(self):
        datos = _leer_configuracion(self.configuracion, self.sops, ("usuario", "password"))
        return Credenciales(usuario=datos["usuario"], password=Credencial(datos["password"]))

    def configurar(self):
        if self.configuracion.exists():
            raise AutenticadorError("Ya existe un login guardado; se conserva")
        if not sys.stdin.isatty():
            raise AutenticadorError("Introduce las credenciales desde una terminal interactiva")
        usuario = input("Usuario UPC: ").strip()
        password = getpass.getpass("Contraseña UPC, entrada oculta: ")
        if not usuario or not password:
            raise AutenticadorError("Usuario y contraseña son obligatorios")
        _guardar_configuracion(self.configuracion, self.sops, {"usuario": usuario, "password": password})
        self.cargar()
        return {"ok": True, "estado": "login_guardado_localmente"}


def main():
    parser = argparse.ArgumentParser(description="Configurar TOTP local sin mostrar secretos")
    parser.add_argument("accion", choices=("configurar", "estado", "confirmar", "credenciales", "estado-login"))
    args = parser.parse_args()
    proveedor = AutenticadorLocal()
    try:
        if args.accion == "credenciales":
            resultado = CredencialesLocales().configurar()
        elif args.accion == "estado-login":
            CredencialesLocales().cargar()
            resultado = {"ok": True, "estado": "login_guardado_localmente"}
        elif args.accion == "confirmar":
            if not sys.stdin.isatty() or not sys.stdout.isatty():
                raise AutenticadorError("El código de confirmación solo se muestra en una terminal humana")
            print("Introduce este código en la UPC:", proveedor.codigo().revelar())
            return 0
        else:
            resultado = proveedor.configurar() if args.accion == "configurar" else proveedor.comprobar()
    except AutenticadorError as error:
        print(json.dumps({"ok": False, "mensaje": str(error)}, ensure_ascii=False))
        return 1
    print(json.dumps(resultado))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
