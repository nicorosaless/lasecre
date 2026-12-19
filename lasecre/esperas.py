"""Logins esperados: lo que inician los agentes no le suena a la persona.

Plan `docs/plan-secre-una/plan.md`, sección 2.4. Cuando un agente (la secre
con el login delegado de un módulo, cualquier otro con `secre-espera login <servicio>`)
va a iniciar sesión en un servicio, abre una espera de unos minutos. Mientras
está abierta, los correos que ese login provoca no molestan:

| Correo | Con espera abierta de ese servicio | Sin espera |
|---|---|---|
| Código de verificación | No se manda: el agente lo recoge por su vía | Bark `correo` con `copy`, `ttl=900`, sin archivar |
| «Nuevo inicio de sesión» | No se manda | Suena, también de noche: nadie lo esperaba |

Lo aplica `avisos.Repartidor.emitir` (plan-secre-bark, punto 7).

El registro es `<raíz de estado>/esperas.json` (0600, bajo `flock`): una lista
de `{servicio, hasta}`, y `origen` si lo dan. Nada más: ni códigos ni
cuentas. Lo vencido se limpia al escribir.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from lasecre import similitud
from lasecre.util.fs import cerrojo, escribir_atomico

FICHERO = "esperas.json"
MINUTOS = 15

_CODIGO = re.compile(r"c[óo]digo|code|verificaci|verification|2fa|otp|\bpin\b", re.I)
_CIFRAS = re.compile(r"(?<!\d)\d{4,8}(?!\d)")
# Sobre el texto normalizado (sin acentos ni cifras).
_LOGIN = re.compile(r"inicio de sesion|iniciado sesion|iniciado la sesion|sign ?in\b|new login"
                    r"|nuevo acceso|nuevo dispositivo|new device|logged in|new sign")


def es_codigo(texto: str) -> bool:
    """¿Trae el texto un código de verificación (la palabra y las cifras)?"""
    return bool(_CODIGO.search(texto or "")) and bool(_CIFRAS.search(texto or ""))


def es_login(texto: str) -> bool:
    """¿Avisa el texto de un inicio de sesión? Un código no lo es."""
    if es_codigo(texto):
        return False
    return bool(_LOGIN.search(similitud.normalizar(texto)))


def servicio_normal(nombre: str) -> str:
    return similitud.normalizar(nombre)


@dataclass(frozen=True)
class Espera:
    servicio: str
    hasta: datetime
    origen: str = ""


def raiz_por_defecto() -> Path:
    return Path(os.environ.get("SECRETARIA_RAIZ_ESTADO")
                or Path.home() / ".local/state/secretaria-upc")


class Esperas:
    def __init__(self, raiz: Path | str) -> None:
        self.ruta = Path(raiz) / FICHERO

    def _bloqueo(self):
        return cerrojo(self.ruta.with_suffix(".lock"))

    def _leer(self) -> list[Espera]:
        try:
            datos = json.loads(self.ruta.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        resultado = []
        for fila in datos if isinstance(datos, list) else []:
            try:
                resultado.append(Espera(str(fila["servicio"]), datetime.fromisoformat(fila["hasta"]),
                                        str(fila.get("origen") or "")))
            except (KeyError, TypeError, ValueError):
                continue
        return resultado

    def _escribir(self, filas: list[Espera]) -> None:
        datos = [{"servicio": f.servicio, "hasta": f.hasta.isoformat(),
                  **({"origen": f.origen} if f.origen else {})} for f in filas]
        escribir_atomico(self.ruta, json.dumps(datos, ensure_ascii=False, indent=1))

    def abrir(self, servicio: str, ahora: datetime, minutos: int = MINUTOS, origen: str = "") -> Espera:
        """Abre (o alarga) la espera de `servicio` hasta `ahora + minutos`."""
        nombre = servicio_normal(servicio)
        if not nombre:
            raise ValueError("una espera necesita servicio")
        nueva = Espera(nombre, ahora + timedelta(minutes=int(minutos)), " ".join((origen or "").split())[:80])
        with self._bloqueo():
            filas = [f for f in self._leer() if f.hasta > ahora and f.servicio != nombre]
            filas.append(nueva)
            self._escribir(filas)
        return nueva

    def cerrar(self, servicio: str) -> None:
        nombre = servicio_normal(servicio)
        with self._bloqueo():
            self._escribir([f for f in self._leer() if f.servicio != nombre])

    def abiertas(self, ahora: datetime) -> list[Espera]:
        return [f for f in self._leer() if f.hasta > ahora]

    def abierta(self, servicio: str, ahora: datetime) -> bool:
        nombre = servicio_normal(servicio)
        return any(f.servicio == nombre for f in self.abiertas(ahora))

    def para(self, texto: str, ahora: datetime) -> Espera | None:
        """La espera abierta del servicio que nombra el texto (palabra entera)."""
        palabras = f" {similitud.normalizar(texto)} "
        for espera in self.abiertas(ahora):
            if f" {espera.servicio} " in palabras:
                return espera
        return None


def anotar(servicio: str, minutos: int = MINUTOS, origen: str = "",
           raiz: Path | str | None = None, ahora: datetime | None = None) -> bool:
    """Abre una espera sin lanzar nunca: lo usan las herramientas que inician
    sesión, a las que un fallo aquí no puede parar. True si quedó anotada."""
    try:
        Esperas(raiz or raiz_por_defecto()).abrir(servicio, ahora or datetime.now(timezone.utc),
                                                  minutos, origen)
    except Exception:  # noqa: BLE001 — sin espera, el correo suena como siempre
        return False
    return True


__all__ = ["Espera", "Esperas", "FICHERO", "MINUTOS", "anotar", "es_codigo", "es_login"]
