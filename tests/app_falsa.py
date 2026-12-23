"""La app de mentira para las pruebas del repartidor: un canal con la forma de `canales.CanalApns`.

`recibidos` apunta, en orden, cada aviso y cada borrado (`{"id", "delete": "1"}`). Con `caido = True`
falla como APNs; con `disponible = False`, es que no hay ninguna app emparejada.
"""

from __future__ import annotations

from lasecre.canales import CanalError


class AppFalsa:
    def __init__(self, disponible: bool = True) -> None:
        self.recibidos: list[dict] = []
        self.caido = False
        self.disponible = disponible

    def _apunta(self, dato: dict) -> None:
        if self.caido:
            raise CanalError("APNs no aceptó el aviso (caído)")
        self.recibidos.append(dato)

    def enviar(self, aviso) -> None:
        self._apunta({k: v for k, v in aviso.items() if v not in (None, "")})

    def borrar(self, clave: str) -> None:
        self._apunta({"id": str(clave), "delete": "1"})
