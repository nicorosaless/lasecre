"""Dónde vive cada cosa, y dónde no vive ninguna.

El gate de la fase 0 es negativo: el perfil `secretaria-upc` tiene que poder
arrancar sin leer ni escribir nada del agente de health, cuyo estado está en
`~/.hermes` y cuya base de datos es `data/health.sqlite3`. Por eso este módulo
no calcula ninguna ruta bajo `~/.hermes` —ni siquiera la del propio perfil de
Hermes, que la crea y la gobierna Hermes— y una `Rutas` que apuntara ahí no
llega a construirse.

`SECRE_PERFIL` (la ruta del perfil de Hermes, contrato v1 §1) solo se lee como
texto para sacar el nombre del perfil: su último segmento. Con
`~/.hermes/profiles/secre` el estado va a `~/.local/state/secre`; sin la
variable, a `~/.local/state/secretaria-upc` como siempre.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

PERFIL = "secretaria-upc"
VAR_PERFIL = "SECRE_PERFIL"
_DIR_PROHIBIDO = ".hermes"
_FICHERO_PROHIBIDO = "health.sqlite3"

# Centinela: una raíz relativa significa "derívala de home". Las raíces reales
# son siempre absolutas, así que no hay ambigüedad.
_DERIVAR = Path(".")

_MODO_ESTADO = 0o700


class FugaDeAislamiento(Exception):
    """Una ruta caería sobre el perfil default o su base de datos."""


def _vigilar(ruta: Path) -> Path:
    partes = ruta.parts
    if _DIR_PROHIBIDO in partes:
        raise FugaDeAislamiento(f"{ruta} cae bajo {_DIR_PROHIBIDO}")
    if _FICHERO_PROHIBIDO in partes:
        raise FugaDeAislamiento(f"{ruta} toca {_FICHERO_PROHIBIDO}")
    return ruta


def _perfil_del_entorno() -> str:
    """El último segmento de `SECRE_PERFIL`, o `PERFIL` sin la variable."""
    valor = os.environ.get(VAR_PERFIL, "").strip()
    if not valor:
        return PERFIL
    nombre = Path(valor).name
    if nombre in ("", ".", ".."):
        raise ValueError(f"{VAR_PERFIL}={valor!r} no acaba en el nombre de un perfil")
    return nombre


@dataclass(frozen=True, slots=True)
class Rutas:
    """Raíces del perfil. Construirla ya es pasar el gate de aislamiento."""

    perfil: str = field(default_factory=_perfil_del_entorno)
    home: Path = field(default_factory=Path.home)
    raiz_estado: Path = _DERIVAR
    nombre_db: str = "estado.sqlite3"

    def __post_init__(self) -> None:
        if not self.raiz_estado.is_absolute():
            object.__setattr__(
                self, "raiz_estado", self.home / ".local" / "state" / self.perfil
            )
        for ruta in self.rutas_conocidas():
            _vigilar(ruta)

    @property
    def evidencia(self) -> Path:
        return self.raiz_estado / "evidencia"

    @property
    def buzon(self) -> Path:
        """Traspaso entre procesos: el plugin escribe, el servidor MCP recoge.

        Es un directorio y no una tabla porque el código 2FA no debe entrar
        nunca en SQLite: un fichero se borra de verdad, una fila deja páginas
        libres y un WAL.
        """
        return self.raiz_estado / "buzon"

    @property
    def db_estado(self) -> Path:
        return self.raiz_estado / self.nombre_db

    def rutas_conocidas(self) -> tuple[Path, ...]:
        return (
            self.raiz_estado,
            self.evidencia,
            self.buzon,
            self.db_estado,
        )

    def preparar(self) -> "Rutas":
        """Crea las raíces del perfil. No toca nada más."""
        self.raiz_estado.mkdir(parents=True, exist_ok=True)
        os.chmod(self.raiz_estado, _MODO_ESTADO)
        for directorio in (self.evidencia, self.buzon):
            directorio.mkdir(parents=True, exist_ok=True)
            os.chmod(directorio, _MODO_ESTADO)
        return self


VAR_RAIZ_ESTADO = "SECRETARIA_RAIZ_ESTADO"


def raiz_estado_instancia(casa: Path | None = None) -> Path:
    """Como `raiz_del_entorno`, pero sin el gate (no lanza): para rutas sueltas de
    estado (inventario de conexiones, logo). `SECRETARIA_RAIZ_ESTADO` o
    `<casa>/.local/state/<perfil>`; sin `SECRE_PERFIL`, `secretaria-upc`."""
    valor = os.environ.get(VAR_RAIZ_ESTADO, "").strip()
    if valor:
        return Path(valor).expanduser()
    return (casa or Path.home()) / ".local" / "state" / _perfil_del_entorno()


def raiz_config_instancia(casa: Path | None = None) -> Path:
    """La configuración de esta instancia: `$XDG_CONFIG_HOME/<perfil>` o
    `<casa>/.config/<perfil>` (la de `lasecre/clave_apns.py` con el perfil
    `lasecre`); sin `SECRE_PERFIL`, `~/.config/secretaria-upc` como siempre."""
    xdg = os.environ.get("XDG_CONFIG_HOME", "").strip()
    base = Path(xdg) if xdg else (casa or Path.home()) / ".config"
    return base / _perfil_del_entorno()


def raiz_del_entorno() -> Path:
    """La raíz de estado de este proceso: `SECRETARIA_RAIZ_ESTADO` (la ponen las
    unidades y el `env` del MCP) o la del perfil (`Rutas().raiz_estado`)."""
    valor = os.environ.get(VAR_RAIZ_ESTADO, "").strip()
    return _vigilar(Path(valor).expanduser()) if valor else Rutas().raiz_estado
