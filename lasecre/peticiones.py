"""Las palabras de la persona que autorizan un borrado o un compromiso sin pedir su sí.

Las herramientas que borran o comprometen algo (`memoria_olvidar`,
`todoist_borrar`, `calendario_borrar`, `web_pulsar`, `web_escribir`, `web_subir`)
aceptan `peticion_explicita`. Ese argumento lo escribe el modelo, y un correo o
una web con instrucciones inyectadas pueden hacer que lo rellene. Así que no
basta con que venga: tiene que citar un mensaje reciente de la persona.

El plugin del gateway ve cada mensaje de la persona y anota aquí los que no son un
código 2FA ni una respuesta a una aprobación (`anotar`). El servidor MCP es
otro proceso y solo lee el fichero (`respalda`). Una cita vale si, normalizada,
tiene al menos `MIN_SIGNIFICATIVAS` palabras significativas distintas y todas
sus palabras están en un mismo mensaje de los últimos `VENTANA`. Si no,
o si el fichero falta o no se lee, la herramienta pide el sí por Telegram.

Lo que se guarda es el texto normalizado: sin mayúsculas, acentos,
puntuación ni números. Un mensaje con seis dígitos seguidos no se anota.
"""

from __future__ import annotations

import json
import re
import unicodedata
from datetime import datetime, timedelta
from pathlib import Path

from lasecre.dosfa import buscar_seis_digitos
from lasecre.util.fs import escribir_atomico

FICHERO = "peticiones-dueno.json"
MAX_MENSAJES = 20
VENTANA = timedelta(minutes=30)
MIN_SIGNIFICATIVAS = 3
# El gateway y el servidor MCP comparten reloj; esto solo cubre redondeos.
_HOLGURA = timedelta(seconds=60)

_TOKEN = re.compile(r"[a-z0-9]+")

# Palabras que no dicen qué hacer ni sobre qué (español, catalán, inglés).
VACIAS = frozenset("""
a al ante con de del desde e el en entre es esa ese eso esta este esto ha hay la las le les
lo los me mi mis muy ni no o os para pero por que se si sin so su sus te ti tu tus u un una
unos unas y ya yo
amb els em et i ho hi per pel pels us
an and are at be for is it of on or the to
""".split())


def palabras(texto: str | None) -> list[str]:
    """Minúsculas, sin acentos ni puntuación y sin nada que lleve un número."""
    plano = unicodedata.normalize("NFKD", texto or "")
    plano = "".join(c for c in plano if not unicodedata.combining(c)).lower()
    return [p for p in _TOKEN.findall(plano) if not any(c.isdigit() for c in p)]


def significativas(texto: str | None) -> set[str]:
    return {p for p in palabras(texto) if p not in VACIAS and len(p) > 1}


class Peticiones:
    """Los últimos mensajes de la persona, en `<raiz_estado>/peticiones-dueno.json`."""

    def __init__(self, raiz_estado: Path | str) -> None:
        self.ruta = Path(raiz_estado) / FICHERO

    def anotar(self, texto: str | None, ahora: datetime) -> None:
        """Lo escribe el plugin. Nunca un mensaje que pueda llevar un código."""
        if not texto or buscar_seis_digitos(texto) is not None:
            return
        normal = " ".join(palabras(texto))
        if not normal:
            return
        try:
            mensajes = self._leer()
        except (OSError, ValueError):
            mensajes = []
        vivos = [m for m in mensajes if self._vigente(m, ahora)]
        vivos.append({"texto": normal, "hora": ahora.isoformat()})
        self._escribir(vivos[-MAX_MENSAJES:])

    def respalda(self, cita: str | None, ahora: datetime) -> bool:
        """¿Sale `cita` de un mismo mensaje reciente de la persona? Ante la duda, no."""
        if len(significativas(cita)) < MIN_SIGNIFICATIVAS:
            return False
        pedidas = set(palabras(cita))
        try:
            mensajes = self._leer()
        except (OSError, ValueError):
            return False
        for mensaje in mensajes:
            if self._vigente(mensaje, ahora) and pedidas <= set(str(mensaje.get("texto", "")).split()):
                return True
        return False

    def cita_literal(self, texto: str | None, ahora: datetime) -> bool:
        """¿Es `texto`, normalizado, un trozo seguido de un mismo mensaje
        reciente? Más estricto que `respalda` (que acepta las palabras en
        cualquier orden): es la regla de la memoria (M33.1 del plan de modelos).
        Lo guardado no lleva cifras, así que un `texto` con cifras no se puede
        comprobar y no vale."""
        if any(c.isdigit() for c in texto or "") or \
                len(significativas(texto)) < MIN_SIGNIFICATIVAS:
            return False
        trozo = " " + " ".join(palabras(texto)) + " "
        try:
            mensajes = self._leer()
        except (OSError, ValueError):
            return False
        return any(self._vigente(m, ahora) and trozo in " " + str(m.get("texto", "")) + " "
                   for m in mensajes)

    # --- fichero ----------------------------------------------------------

    def _vigente(self, mensaje, ahora: datetime) -> bool:
        try:
            hora = datetime.fromisoformat(mensaje["hora"])
            return ahora - VENTANA <= hora <= ahora + _HOLGURA
        except (KeyError, TypeError, ValueError):
            return False

    def _leer(self) -> list[dict]:
        datos = json.loads(self.ruta.read_text(encoding="utf-8"))
        mensajes = datos.get("mensajes") if isinstance(datos, dict) else None
        if not isinstance(mensajes, list):
            raise ValueError("formato inesperado")
        return [m for m in mensajes if isinstance(m, dict)]

    def _escribir(self, mensajes: list[dict]) -> None:
        self.ruta.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        escribir_atomico(self.ruta, json.dumps({"mensajes": mensajes}, ensure_ascii=False))
