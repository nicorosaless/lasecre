"""Por dónde llega al iPhone lo que la secre avisa por su cuenta: la app, por APNs.

El repartidor (`lasecre.avisos.Repartidor`) monta el aviso (`lasecre.pushes.push`) y llama a
`disponible`, `enviar(aviso)` y `borrar(id)`. Va cifrado de punta a punta (`lasecre.apns`), así que
puede llevar códigos. Ningún error lleva el token, la clave ni el texto del aviso.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping


class CanalError(Exception):
    """El aviso no salió. El mensaje no lleva ni la clave ni el cuerpo."""


class SinConfigurar(CanalError):
    """No hay ninguna app emparejada: no se manda nada."""


class CanalApns:
    """La app La secre por APNs (`lasecre.apns`). Disponible si hay
    emparejamiento y alguna instalación de La secre: la app Avisos ya no recibe
    alertas (19-12-2026). `borrar` es un push de fondo.

    `fuente_de(short_id)` da la `fuente` del aviso (la de `/api/avisos`) para
    meterla en el texto cifrado; sin ella, `fuente` va a null."""

    nombre = "app"

    def __init__(self, raiz=None, *, emisor=None, ruta_clave=None, agrupar: str = "todo",
                 fuente_de: Callable[[str], Mapping | None] | None = None,
                 solo_dispositivo: str | None = None,
                 reloj: Callable[[], object] | None = None) -> None:
        from lasecre import apns

        self._solo_dispositivo = solo_dispositivo

        self._apns = apns
        self._raiz = raiz
        self.dispositivos = apns.Dispositivos(raiz)
        self._ruta_clave = ruta_clave
        self._emisor = emisor
        self.agrupar = agrupar if agrupar in apns.AGRUPAR else "todo"
        self._fuente_de = fuente_de
        self._reloj = reloj

    def __repr__(self) -> str:
        return f"CanalApns(disponible={self.disponible})"

    @property
    def emisor(self):
        if self._emisor is None:
            self._emisor = self._apns.EmisorScript(raiz=self._raiz)
        return self._emisor

    def _emparejamiento(self):
        return self._apns.leer_emparejamiento(self._ruta_clave)

    def _hay_la_secre(self) -> bool:
        return any(d.get("app") == self._apns.NARU for d in self.dispositivos.destinos().values())

    @property
    def disponible(self) -> bool:
        return self._emparejamiento() is not None and self._hay_la_secre()

    def _mandar(self, envio: dict, que: str) -> None:
        emp = self._emparejamiento()
        if emp is None or not self._hay_la_secre():
            raise SinConfigurar("La secre sin emparejar o sin dispositivos")
        try:
            resultados = self._apns.mandar(envio, emisor=self.emisor, emp=emp,
                                           dispositivos=self.dispositivos, solo_dispositivo=self._solo_dispositivo)
        except self._apns.ApnsError as error:
            raise CanalError(str(error)) from None
        except Exception as error:  # noqa: BLE001 — el envío lleva la clave
            raise CanalError(f"APNs no {que} el aviso ({type(error).__name__})") from None
        if not any(isinstance(r, dict) and r.get("estado") == 200 for r in resultados):
            razones = sorted({str(r.get("razon") or r.get("estado")) for r in resultados
                              if isinstance(r, dict)})
            raise CanalError(f"APNs no {que} el aviso ({', '.join(razones)[:120] or 'sin respuesta'})")

    def enviar(self, aviso: Mapping) -> None:
        fuente = None
        if self._fuente_de and aviso.get("aviso"):
            try:
                fuente = self._fuente_de(str(aviso["aviso"]))
            except Exception:  # noqa: BLE001 — sin fuente, la app abre el aviso
                fuente = None
        ahora = self._reloj() if self._reloj else None
        try:
            envio = self._apns.envio_alerta(aviso, agrupar=self.agrupar, fuente=fuente, ahora=ahora)
        except self._apns.ApnsError as error:
            raise CanalError(str(error)) from None
        self._mandar(envio, "aceptó")

    def borrar(self, clave: str) -> None:
        self._mandar(self._apns.envio_borrar([str(clave)]), "borró")


__all__ = ["CanalApns", "CanalError", "SinConfigurar"]
