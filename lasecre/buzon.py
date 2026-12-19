"""El paso de un código 2FA entre dos procesos, por fichero y de un solo uso.

El plugin corre dentro del gateway y el servidor MCP corre dentro de Codex.
Comparten SQLite para el estado, pero el código **no** viaja por ahí: una fila
borrada deja páginas libres, un WAL y un `-shm`, y ninguno de los tres se puede
sobrescribir a mano. Un fichero 0600 en un directorio 0700 se recoge y se
desenlaza en la misma llamada, y eso sí es un final.

Ningún mensaje de error de este módulo cita el texto recibido.
"""

from __future__ import annotations

import os
import re
import secrets
from datetime import datetime, timedelta
from pathlib import Path

from lasecre.datos import Formato, validar
from lasecre.dosfa import Codigo

TTL_POR_DEFECTO = timedelta(minutes=15)
PREFIJO = "codigo-"
PREFIJO_TEMPORAL = ".tmp-"
PREFIJO_TUBERIA = "dato-"

_MODO_DIR = 0o700
_MODO_FICHERO = 0o600
_ID_VALIDO = re.compile(r"\A[A-Za-z0-9_-]{1,64}\Z")


class CodigoNoEntregado(Exception):
    """El depósito no se pudo hacer. El mensaje nunca incluye lo recibido."""


class Buzon:
    """Directorio de traspaso. Una entrada por solicitud pendiente."""

    def __init__(self, raiz: Path | str, ttl: timedelta = TTL_POR_DEFECTO) -> None:
        self.raiz = Path(raiz)
        self.ttl = ttl

    def ruta(self, solicitud_id: str) -> Path:
        return self.raiz / f"{PREFIJO}{_validar_id(solicitud_id)}"

    def depositar(
        self, solicitud_id: str, digitos: str, formato: Formato = Formato.CODIGO
    ) -> None:
        """Escribe el código y lo publica de golpe. Uno por solicitud.

        Se escribe en un temporal y se publica con `os.link`, que en el mismo
        directorio es atómico y además falla si el destino ya existe: se
        conserva la exclusión mutua sin dejar ninguna ventana.

        La ventana que había era real y costaba el código entero. Abriendo el
        nombre final con `O_CREAT` y escribiendo después, entre las dos cosas
        el fichero existía y estaba vacío; el lector —otro proceso: deposita
        el plugin, recoge el servidor MCP— veía `hay()` a True, entraba a
        `recoger`, leía la cadena vacía y devolvía None **tras haber borrado
        el fichero**. El 2FA moría con «el codigo ya no estaba en el buzon» y
        la persona tenía que repetir el login.
        """
        ruta = self.ruta(solicitud_id)
        if not validar(formato, digitos):
            raise CodigoNoEntregado(f"no es un dato de tipo {formato.value}")
        self._asegurar_raiz()
        temporal = self.raiz / f"{PREFIJO_TEMPORAL}{secrets.token_hex(8)}"
        fd = os.open(temporal, os.O_WRONLY | os.O_CREAT | os.O_EXCL, _MODO_FICHERO)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(digitos)
            try:
                os.link(temporal, ruta)
            except FileExistsError as exc:
                raise CodigoNoEntregado(
                    f"ya hay un código depositado para {solicitud_id}"
                ) from exc
        finally:
            self._borrar(temporal)

    def recoger(self, solicitud_id: str, formato: Formato = Formato.CODIGO) -> Codigo | None:
        """Lee y desenlaza en la misma llamada. Devuelve None si no había nada."""
        ruta = self.ruta(solicitud_id)
        try:
            with ruta.open("r", encoding="utf-8") as fh:
                bruto = fh.read().strip()
        except (FileNotFoundError, UnicodeDecodeError):
            return None
        finally:
            self._borrar(ruta)
        if not validar(formato, bruto):
            return None
        return Codigo(bruto)

    def hay(self, solicitud_id: str) -> bool:
        """¿Hay código para esta solicitud? No lo lee: solo mira si está.

        La espera del servidor MCP sondea con esto y solo llama a `recoger`
        cuando va a teclear, para que el código exista el menor tiempo posible
        dentro de un proceso de Python.
        """
        return self.ruta(solicitud_id).is_file()

    def pendientes(self) -> tuple[str, ...]:
        """Ids con código esperando. No lee ninguno."""
        return tuple(sorted(self._ids()))

    def barrer(self, ahora: datetime) -> tuple[str, ...]:
        """Borra los depósitos que nadie recogió dentro del TTL.

        Y de paso los temporales que dejó un proceso muerto entre escribir y
        publicar: no los ve nadie, pero llevan seis dígitos dentro.
        """
        limite = (ahora - self.ttl).timestamp()
        idos: list[str] = []
        for ruta, ident in self._entradas():
            if ruta.stat().st_mtime < limite:
                self._borrar(ruta)
                idos.append(ident)
        for ruta in (*self._temporales(), *self._tuberias()):
            if ruta.stat().st_mtime < limite:
                self._borrar(ruta)
        return tuple(sorted(idos))

    def _tuberias(self) -> tuple[Path, ...]:
        """Las de `publicar_en_tuberia`: borrar el nombre corta al escritor."""
        if not self.raiz.is_dir():
            return ()
        return tuple(r for r in sorted(self.raiz.iterdir()) if r.name.startswith(PREFIJO_TUBERIA))

    def _temporales(self) -> tuple[Path, ...]:
        if not self.raiz.is_dir():
            return ()
        return tuple(
            ruta
            for ruta in sorted(self.raiz.iterdir())
            if ruta.is_file() and ruta.name.startswith(PREFIJO_TEMPORAL)
        )

    def vaciar(self) -> tuple[str, ...]:
        """Se lleva todo, temporales incluidos. Es el `/parar` y el apagado."""
        idos = [ident for ruta, ident in self._entradas() if self._borrar(ruta)]
        for ruta in (*self._temporales(), *self._tuberias()):
            self._borrar(ruta)
        return tuple(sorted(idos))

    # --- interno ----------------------------------------------------------

    def _asegurar_raiz(self) -> None:
        self.raiz.mkdir(parents=True, exist_ok=True)
        os.chmod(self.raiz, _MODO_DIR)

    def _entradas(self) -> tuple[tuple[Path, str], ...]:
        if not self.raiz.is_dir():
            return ()
        return tuple(
            (ruta, ruta.name[len(PREFIJO) :])
            for ruta in sorted(self.raiz.iterdir())
            if ruta.is_file() and ruta.name.startswith(PREFIJO)
        )

    def _ids(self) -> tuple[str, ...]:
        return tuple(ident for _ruta, ident in self._entradas())

    def _borrar(self, ruta: Path) -> bool:
        try:
            ruta.unlink()
        except FileNotFoundError:
            return False
        return True


def _validar_id(solicitud_id: str) -> str:
    if not _ID_VALIDO.match(solicitud_id):
        raise CodigoNoEntregado(f"id de solicitud inválido: {solicitud_id!r}")
    return solicitud_id


def publicar_en_tuberia(raiz: Path | str, valor: str, ttl_s: float) -> Path:
    """Deja `valor` en una tubería con nombre (0600) que se lee una sola vez.

    Es el destino `fichero` de `pedir_dato`: una herramienta que lee el dato de
    un fichero (`--code-file`, `< ruta`) lo recibe sin que pase por el modelo
    ni toque el disco, porque una FIFO no guarda nada. Un hilo espera al
    lector hasta `ttl_s`, escribe, cierra y borra el nombre; si nadie lee,
    borra el nombre igual. Mientras tanto el valor solo vive en este proceso.
    """
    import errno
    import threading
    import time

    directorio = Path(raiz)
    directorio.mkdir(parents=True, exist_ok=True)
    os.chmod(directorio, _MODO_DIR)
    ruta = directorio / f"{PREFIJO_TUBERIA}{secrets.token_hex(8)}"
    os.mkfifo(ruta, _MODO_FICHERO)
    os.chmod(ruta, _MODO_FICHERO)
    datos = valor.encode("utf-8")
    limite = time.monotonic() + ttl_s

    def escribir() -> None:
        try:
            while time.monotonic() < limite:
                try:
                    fd = os.open(ruta, os.O_WRONLY | os.O_NONBLOCK)
                except OSError as exc:
                    if exc.errno in (errno.ENXIO, errno.EAGAIN):
                        time.sleep(0.05)  # aún no hay lector
                        continue
                    return  # ENOENT: /parar o el barrido borraron el nombre
                try:
                    os.set_blocking(fd, True)
                    os.write(fd, datos)
                finally:
                    os.close(fd)
                return
        finally:
            try:
                ruta.unlink()
            except FileNotFoundError:
                pass

    threading.Thread(target=escribir, name="secretaria-tuberia", daemon=True).start()
    return ruta
