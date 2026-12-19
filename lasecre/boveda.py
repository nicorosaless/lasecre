"""Escribir en la bóveda `pw` (sops + age) sin que un valor toque `argv` ni un log.

`lasecre.pw` solo lee. Esto es lo que usa la cajita segura (`destino="pw"`)
para guardar una credencial nueva o cambiar campos de una que ya existe, con las
mismas reglas que `~/.local/bin/pw`:

- Entrada nueva: `sops encrypt --filename-override entries/<n>.sops.json
  --input-type json --output-type json /dev/stdin`, con el JSON por stdin y
  `cwd` en el almacén para que mande su `.sops.yaml` (`url` y `hosts` quedan en
  claro). La salida cifrada va a un temporal 0600 y se publica con `replace`.
- Entrada que ya existe: un `sops set --value-stdin <fichero> '["campo"]'` por
  campo. Así no se descifra nada en este proceso: solo se escribe.
- Luego `git add/commit` y `push` sin esperar mucho, como `pw` (`commit_push`).

Un fallo nunca cita la salida de sops ni de git: podría llevar el valor.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Callable, Iterable, Mapping

from lasecre.pw import host_de
from lasecre.util.fs import escribir_atomico

_NOMBRE = re.compile(r"\A[a-z0-9][a-z0-9._-]{0,63}\Z")
_CAMPO = re.compile(r"\A[a-z][a-z0-9_]{0,31}\Z")
# Los que `pw` deja en claro: no se pueden pasar como campo secreto.
_EN_CLARO = frozenset({"url", "hosts", "sops"})
_RUTAS_EXTRA = (Path.home() / ".local/bin", Path("/usr/local/bin"), Path("/opt/homebrew/bin"))
CLAVE_AGE = Path.home() / ".config/sops/age/keys.txt"

Ejecutar = Callable[..., subprocess.CompletedProcess]


class BovedaError(Exception):
    """No cita nunca la salida de sops ni de git."""


def validar_entrada(nombre: str) -> str:
    if not isinstance(nombre, str) or not _NOMBRE.match(nombre.strip()):
        raise BovedaError("nombre de entrada de pw no válido (minúsculas, cifras, . _ -)")
    return nombre.strip()


def validar_campo(nombre: str) -> str:
    if not _CAMPO.match(nombre or "") or nombre in _EN_CLARO:
        raise BovedaError(f"campo de pw no válido: {str(nombre)[:32]!r}")
    return nombre


def almacen_pw() -> Path:
    """El almacén de `pw` (`PW_STORE`, como el propio `pw`)."""
    return Path(os.environ.get("PW_STORE", "~/.local/share/pw")).expanduser()


def existe(entrada: str, almacen: Path | None = None) -> bool:
    """¿Hay ya una entrada con ese nombre? Sin descifrar nada."""
    nombre = validar_entrada(entrada)
    return ((almacen or almacen_pw()) / "entries" / f"{nombre}.sops.json").is_file()


def _binario(nombre: str) -> str:
    rutas = os.pathsep.join([str(p) for p in _RUTAS_EXTRA] + [os.environ.get("PATH", "")])
    encontrado = shutil.which(nombre, path=rutas)
    if not encontrado:
        raise BovedaError(f"falta {nombre} en el PATH")
    return encontrado


class GuardarPw:
    def __init__(self, almacen: Path | str | None = None, *, sops: str | None = None,
                 git: str | None = None, ejecutar: Ejecutar = subprocess.run,
                 subir: bool = True) -> None:
        self.almacen = Path(almacen) if almacen is not None else almacen_pw()
        self._sops = sops
        self._git = git
        self.ejecutar = ejecutar
        self.subir = subir

    def guardar(self, entrada: str, url: str, hosts: Iterable[str],
                valores: Mapping[str, str], *, solo_nueva: bool = False) -> dict:
        """Crea o actualiza `entrada`. Devuelve solo metadatos: nunca valores."""
        entrada = validar_entrada(entrada)
        if not self.almacen.is_dir():
            raise BovedaError("no hay almacén de pw en esta máquina (`pw init`)")
        secretos = {validar_campo(k): v for k, v in valores.items()}
        if not secretos or not all(isinstance(v, str) and v for v in secretos.values()):
            raise BovedaError("no hay nada que guardar")
        hosts_limpios = [h for h in dict.fromkeys(host_de(h) for h in (hosts or ())) if h]
        relativa = f"entries/{entrada}.sops.json"
        fichero = self.almacen / relativa
        if fichero.is_file():
            if solo_nueva:
                raise BovedaError("ya existe una entrada")
            for campo, valor in secretos.items():
                self._sops_set(relativa, campo, valor)
            if url:
                self._sops_set(relativa, "url", url)
            if hosts_limpios:
                previos = self._hosts_en_claro(fichero)
                juntos = list(dict.fromkeys([*previos, *hosts_limpios]))
                if juntos != previos:
                    self._sops_set(relativa, "hosts", juntos)
            accion = "actualizada"
        else:
            if not url or not host_de(url):
                raise BovedaError("entrada nueva de pw: falta la url de login")
            datos: dict = {"url": url}
            if hosts_limpios:
                datos["hosts"] = hosts_limpios
            datos.update(secretos)
            self._cifrar_nueva(relativa, fichero, datos, solo_nueva=solo_nueva)
            accion = "nueva"
        self._commit(f"pw: {'añade' if accion == 'nueva' else 'edita'} {entrada} (cajita de la secre)")
        return {"ok": True, "estado": "guardado", "entrada": entrada, "accion": accion,
                "hosts": self._hosts_de(fichero),
                "campos": sorted(secretos)}

    # --- sops ---------------------------------------------------------------

    def _entorno(self) -> dict[str, str]:
        entorno = dict(os.environ)
        if "SOPS_AGE_KEY_FILE" not in entorno and CLAVE_AGE.is_file():
            entorno["SOPS_AGE_KEY_FILE"] = str(CLAVE_AGE)
        return entorno

    def _correr(self, argv: list[str], entrada: str | None, que: str, timeout: int = 60):
        try:
            proceso = self.ejecutar(argv, input=entrada, capture_output=True, text=True,
                                    cwd=str(self.almacen), env=self._entorno(),
                                    timeout=timeout, check=False)
        except (OSError, subprocess.SubprocessError):
            raise BovedaError(f"{que} no se pudo ejecutar") from None
        if proceso.returncode != 0:
            raise BovedaError(f"{que} falló (código {proceso.returncode})")
        return proceso

    def _cifrar_nueva(self, relativa: str, fichero: Path, datos: dict, *, solo_nueva: bool = False) -> None:
        sops = self._sops or _binario("sops")
        proceso = self._correr(
            [sops, "encrypt", "--filename-override", relativa, "--input-type", "json",
             "--output-type", "json", "/dev/stdin"],
            json.dumps(datos), "sops encrypt")
        cifrado = proceso.stdout or ""
        try:
            json.loads(cifrado)["sops"]
        except (ValueError, KeyError, TypeError):
            raise BovedaError("sops no devolvió una entrada cifrada") from None
        if not solo_nueva:
            escribir_atomico(fichero, cifrado)
            return
        # Publicación exclusiva incluso si otro escritor ganó durante el cifrado.
        temporal = fichero.with_name(f".naru-{os.urandom(16).hex()}.tmp")
        escribir_atomico(temporal, cifrado)
        try:
            os.link(temporal, fichero)
        except FileExistsError:
            raise BovedaError("ya existe una entrada") from None
        finally:
            temporal.unlink(missing_ok=True)

    def _sops_set(self, relativa: str, campo: str, valor) -> None:
        sops = self._sops or _binario("sops")
        self._correr([sops, "set", "--value-stdin", relativa, json.dumps([campo])],
                     json.dumps(valor), "sops set")

    def _hosts_de(self, fichero: Path) -> list[str]:
        """`url` y `hosts`, en claro en el fichero cifrado: sin descifrar nada."""
        try:
            url = json.loads(fichero.read_text(encoding="utf-8")).get("url") or ""
        except (OSError, ValueError, AttributeError):
            url = ""
        return [h for h in dict.fromkeys([host_de(url), *self._hosts_en_claro(fichero)]) if h]

    def _hosts_en_claro(self, fichero: Path) -> list[str]:
        try:
            datos = json.loads(fichero.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        return [h for h in (host_de(x) for x in datos.get("hosts") or [] if isinstance(x, str)) if h]

    # --- git ----------------------------------------------------------------

    def _commit(self, mensaje: str) -> None:
        if not (self.almacen / ".git").exists():
            return
        git = self._git or _binario("git")
        base = [git, "-C", str(self.almacen)]
        self._correr([*base, "add", "-A"], None, "git add")
        cambios = self.ejecutar([*base, "diff", "--cached", "--quiet"], capture_output=True,
                                text=True, check=False, timeout=30)
        if cambios.returncode == 0:
            return
        self._correr([*base, "commit", "-q", "-m", mensaje], None, "git commit")
        if not self.subir:
            return
        try:  # como `pw`: si el repo central no responde, queda en local
            empuje = self.ejecutar([*base, "push", "-q"], capture_output=True, text=True,
                                   check=False, timeout=15)
            if empuje.returncode:
                self.ejecutar([*base, "pull", "--rebase", "-q"], capture_output=True, text=True,
                              check=False, timeout=15)
                self.ejecutar([*base, "push", "-q"], capture_output=True, text=True,
                              check=False, timeout=15)
        except (OSError, subprocess.SubprocessError):
            pass
