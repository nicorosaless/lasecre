"""Una llamada al modelo fuera de un turno, en streaming y con respaldo.

Para lo que no es una conversación: preguntar desde la Bandeja (contrato de la
app §1.3). Habla el dialecto de OpenAI (`POST <url>/chat/completions` con
`stream: true`), que es lo que da el `api_server` de Hermes: así esta llamada
usa el mismo proveedor, la misma clave y el mismo `fallback_model` que el
gateway, sin saber cuál es. La llamada va sin herramientas: es de solo lectura.

**El respaldo** (la decisión de cuál es la toma el hilo de modelos; esto solo
es el enganche): `Modelo` prueba los destinos en orden y pasa al siguiente si
uno falla **antes del primer token**. Si falla a media respuesta, no se cambia
de modelo (la respuesta saldría cosida de dos): se corta y se dice.

Destinos (`desde_entorno`):

- principal: `SECRE_MODELO_URL` (o el `api_server` del gateway,
  `http://127.0.0.1:<API_SERVER_PORT o 8642>/v1`), `SECRE_MODELO_CLAVE` (o
  `API_SERVER_KEY` del `.env` del perfil) y `SECRE_MODELO_NOMBRE`
  (`hermes-agent`);
- respaldo, si está: `SECRE_MODELO_RESPALDO_URL`, `…_CLAVE` y `…_NOMBRE`.

Ninguna clave sale de aquí: ni en errores ni en logs. Solo biblioteca estándar.
"""

from __future__ import annotations

import json
import os
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterator, Mapping

PUERTO_GATEWAY = 8642
TIEMPO = 60.0


class ModeloCaido(Exception):
    """Ningún destino contestó. El texto se le puede decir a la persona."""


@dataclass(frozen=True)
class Destino:
    url: str
    clave: str = field(repr=False, default="")
    modelo: str = "hermes-agent"
    nombre: str = "principal"


# `abrir(peticion, timeout)` -> respuesta con `readline()` y `close()`.
Abrir = Callable[[urllib.request.Request, float], object]


def _abrir(peticion: urllib.request.Request, tiempo: float):
    return urllib.request.urlopen(peticion, timeout=tiempo)  # noqa: S310 — URL de configuración


def _deltas(respuesta) -> Iterator[str]:
    """Los trozos de texto de un stream de `chat/completions`."""
    while True:
        linea = respuesta.readline()
        if not linea:
            return
        linea = linea.decode("utf-8", "replace").strip() if isinstance(linea, bytes) else linea.strip()
        if not linea.startswith("data:"):
            continue
        datos = linea[5:].strip()
        if datos == "[DONE]":
            return
        try:
            trozo = json.loads(datos)
        except ValueError:
            continue
        for eleccion in trozo.get("choices") or []:
            texto = ((eleccion or {}).get("delta") or {}).get("content")
            if isinstance(texto, str) and texto:
                yield texto


class Modelo:
    def __init__(self, destinos: list[Destino], *, abrir: Abrir = _abrir,
                 tiempo: float = TIEMPO) -> None:
        if not destinos:
            raise ValueError("hace falta al menos un destino")
        self.destinos = list(destinos)
        self.abrir = abrir
        self.tiempo = tiempo
        self.usado: str | None = None   # el nombre del destino que contestó
        # `anotar(estado)`: `bien`, `respaldo` o `mal` (`caidas.anotar_modelo`).
        self.anotar: Callable[[str], None] | None = None

    def _anotar(self, estado: str) -> None:
        if self.anotar is not None:
            try:
                self.anotar(estado)
            except Exception:  # noqa: BLE001 — anotar nunca corta la respuesta
                pass

    def _peticion(self, destino: Destino, mensajes: list[dict]) -> urllib.request.Request:
        cuerpo = json.dumps({"model": destino.modelo, "messages": mensajes, "stream": True},
                            ensure_ascii=False).encode()
        cabeceras = {"Content-Type": "application/json", "Accept": "text/event-stream"}
        if destino.clave:
            cabeceras["Authorization"] = f"Bearer {destino.clave}"
        return urllib.request.Request(destino.url.rstrip("/") + "/chat/completions", data=cuerpo,
                                      method="POST", headers=cabeceras)

    def stream(self, mensajes: list[dict]) -> Iterator[str]:
        """El texto según llega. Cerrar el generador (la app colgó) cierra la
        conexión con el modelo. `ModeloCaido` si ningún destino contesta."""
        for destino in self.destinos:
            empezado = False
            respuesta = None
            try:
                respuesta = self.abrir(self._peticion(destino, mensajes), self.tiempo)
                for texto in _deltas(respuesta):
                    if not empezado:
                        empezado, self.usado = True, destino.nombre
                        self._anotar("bien" if destino is self.destinos[0] else "respaldo")
                    yield texto
                if empezado:
                    return
            except GeneratorExit:
                raise
            except Exception:  # noqa: BLE001 — el texto del error puede llevar la clave
                if empezado:
                    raise ModeloCaido("Se ha cortado la respuesta del modelo.") from None
            finally:
                if respuesta is not None:
                    try:
                        respuesta.close()
                    except Exception:  # noqa: BLE001
                        pass
        self._anotar("mal")
        raise ModeloCaido("No he podido hablar con el modelo; vuelve a probar en un rato.")


def _leer_env(ruta: Path) -> dict[str, str]:
    valores: dict[str, str] = {}
    try:
        lineas = ruta.read_text(encoding="utf-8").splitlines()
    except OSError:
        return valores
    for linea in lineas:
        linea = linea.strip()
        if not linea or linea.startswith("#") or "=" not in linea:
            continue
        clave, valor = linea.split("=", 1)
        valores[clave.strip().removeprefix("export ").strip()] = valor.strip().strip('"').strip("'")
    return valores


def desde_entorno(entorno: Mapping[str, str] | None = None,
                  perfil: Path | None = None) -> Modelo | None:
    """El modelo configurado, o None si no hay ningún destino con clave."""
    entorno = dict(os.environ if entorno is None else entorno)
    if perfil is None and entorno.get("SECRE_PERFIL"):
        perfil = Path(entorno["SECRE_PERFIL"])
    if perfil is not None:
        entorno = {**_leer_env(Path(perfil) / ".env"), **entorno}
    destinos = []
    puerto = entorno.get("API_SERVER_PORT") or str(PUERTO_GATEWAY)
    url = entorno.get("SECRE_MODELO_URL") or f"http://127.0.0.1:{puerto}/v1"
    clave = entorno.get("SECRE_MODELO_CLAVE") or entorno.get("API_SERVER_KEY") or ""
    if clave or entorno.get("SECRE_MODELO_URL"):
        destinos.append(Destino(url, clave, entorno.get("SECRE_MODELO_NOMBRE") or "hermes-agent"))
    if entorno.get("SECRE_MODELO_RESPALDO_URL"):
        destinos.append(Destino(entorno["SECRE_MODELO_RESPALDO_URL"],
                                entorno.get("SECRE_MODELO_RESPALDO_CLAVE") or "",
                                entorno.get("SECRE_MODELO_RESPALDO_NOMBRE") or "hermes-agent",
                                "respaldo"))
    return Modelo(destinos) if destinos else None


__all__ = ["Destino", "Modelo", "ModeloCaido", "desde_entorno"]
