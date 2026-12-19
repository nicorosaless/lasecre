"""Una contraseña que entra una vez y solo sale hacia quien la teclea.

Mismo trato que el código 2FA de `lasecre.dosfa`: un objeto valor cuyo `repr`
no la enseña y con una única salida, `revelar()`, que usa el adaptador que la
teclea y nadie más. Lo usan `pw` (la bóveda) y los módulos que inician sesión
por su cuenta, con su propio TOTP.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True, repr=False)
class Credencial:
    """Una contraseña que solo el adaptador que la teclea puede leer."""

    _valor: str = field(repr=False)

    def revelar(self) -> str:
        return self._valor

    def __repr__(self) -> str:
        return "Credencial(<oculta>)"

    __str__ = __repr__

    def __format__(self, spec: str) -> str:
        return repr(self)


@dataclass(frozen=True, slots=True, repr=False)
class Credenciales:
    usuario: str
    password: Credencial

    def __repr__(self) -> str:
        return f"Credenciales(usuario={self.usuario!r}, password=<oculta>)"

    __str__ = __repr__
