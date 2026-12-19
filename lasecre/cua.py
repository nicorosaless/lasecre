"""Teclear y capturar en Xorg a través de `cua-driver mcp`, una llamada por proceso.

Hasta el 2026-11-19 se usaba `cua-driver call`, que necesita un daemon
(`cua-driver serve`) que en la caja no corre: «Cua Driver daemon is not
running». Así que `esperar_2fa` no habría podido teclear nunca. `cua-driver
mcp` habla JSON-RPC
por stdio, arranca en ~0,2 s y no necesita nada más.

Todo viaja **por stdin**: los dígitos de un 2FA puestos en `argv` quedan
legibles en `/proc/<pid>/cmdline` y en `ps` para cualquier otro proceso del
mismo usuario, y esta box la comparten varios agentes. Por eso este módulo
existe y no se llama a `subprocess` desde cualquier sitio.

Regla del módulo: ni el texto tecleado ni la respuesta cruda del driver
aparecen jamás en un mensaje de excepción. Lo que se cita es la herramienta y,
como mucho, el `code` que devolvió el driver.
"""

from __future__ import annotations

import base64
import json
import os
import queue
import subprocess
import threading
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterator

BINARIO_POR_DEFECTO = Path.home() / ".local" / "bin" / "cua-driver"
DISPLAY_POR_DEFECTO = ":0"
XAUTHORITY_POR_DEFECTO = "/run/user/1000/gdm/Xauthority"
VARIABLE_BINARIO = "SECRETARIA_CUA_DRIVER"
TIMEOUT_POR_DEFECTO = 60


class CuaError(Exception):
    """El driver no hizo lo que se le pidió. Nunca cita el texto enviado."""


class VentanaNoEncontrada(CuaError):
    pass


@dataclass(frozen=True, slots=True)
class Ventana:
    window_id: int
    pid: int
    app: str
    titulo: str
    en_pantalla: bool
    z_index: int = 0

    @property
    def destino(self) -> dict[str, int]:
        return {"pid": self.pid, "window_id": self.window_id}


@dataclass(frozen=True, slots=True, repr=False)
class EstadoVentana:
    """Captura y árbol AT-SPI de una ventana. El repr no lleva la imagen."""

    png: bytes
    elementos: tuple[dict, ...] = field(default_factory=tuple)
    arbol: str = ""

    def __repr__(self) -> str:
        return f"EstadoVentana(png={len(self.png)} bytes, elementos={len(self.elementos)})"


class CuaDriver:
    """Una llamada = un proceso. Sin estado propio salvo la configuración."""

    def __init__(
        self,
        binario: Path | str | None = None,
        entorno: dict[str, str] | None = None,
        timeout_s: int = TIMEOUT_POR_DEFECTO,
    ) -> None:
        self.binario = Path(binario or os.environ.get(VARIABLE_BINARIO) or BINARIO_POR_DEFECTO)
        self.timeout_s = timeout_s
        self.entorno = dict(os.environ if entorno is None else entorno)
        self.entorno.setdefault("DISPLAY", DISPLAY_POR_DEFECTO)
        self.entorno.setdefault("XAUTHORITY", XAUTHORITY_POR_DEFECTO)

    # --- transporte -------------------------------------------------------

    def llamar(self, herramienta: str, argumentos: dict[str, object]) -> dict:
        """Ejecuta una herramienta en un proceso propio. El payload va por stdin.

        Devuelve el `structuredContent`, con la captura (si la hubo) en
        `screenshot_png_b64`. Ningún error cita la salida del driver: puede
        arrastrar el eco de lo que se acababa de teclear.
        """
        with self.sesion() as sesion:
            return sesion.llamar(herramienta, argumentos)

    @contextmanager
    def sesion(self) -> Iterator["_Sesion"]:
        """Varias llamadas en el mismo proceso: los `element_token` de un
        `get_window_state` solo valen en el proceso que los leyó."""
        sesion = _Sesion(self.binario, self.entorno, self.timeout_s)
        try:
            yield sesion
        finally:
            sesion.cerrar()

    # --- ventanas ---------------------------------------------------------

    def ventanas(self) -> tuple[Ventana, ...]:
        respuesta = self.llamar("list_windows", {})
        crudas = respuesta.get("windows") or []
        return tuple(
            Ventana(
                window_id=int(v.get("window_id", 0)),
                pid=int(v.get("pid", 0)),
                app=str(v.get("app_name", "")),
                titulo=str(v.get("title", "")),
                en_pantalla=bool(v.get("is_on_screen", False)),
                z_index=int(v.get("z_index") or 0),
            )
            for v in crudas
        )

    def buscar(self, titulo: str) -> Ventana:
        """Primera ventana cuyo título o app contenga `titulo`.

        Se prefiere una que esté en pantalla: una ventana tapada no se puede
        capturar (`BadMatch` en XGetImage), medido por el carril B.
        """
        aguja = titulo.strip().lower()
        candidatas = [
            v
            for v in self.ventanas()
            if aguja in v.titulo.lower() or aguja in v.app.lower()
        ]
        if not candidatas:
            raise VentanaNoEncontrada(f"ninguna ventana contiene {titulo!r}")
        candidatas.sort(key=lambda v: (not v.en_pantalla, -v.z_index))
        return candidatas[0]

    # --- acciones ---------------------------------------------------------

    def enfocar(self, ventana: Ventana) -> None:
        self._exigir("bring_to_front", self.llamar("bring_to_front", ventana.destino))

    def teclear(self, ventana: Ventana, texto: str) -> None:
        """Escribe en la ventana. Escala a `foreground` si el fondo se niega.

        `texto` no vuelve a nombrarse a partir de aquí: si algo falla, el error
        habla de la herramienta y del `code`, nunca de lo escrito.
        """
        peticion = dict(ventana.destino, text=texto, delivery_mode="background")
        respuesta = self.llamar("type_text", peticion)
        if _pide_primer_plano(respuesta):
            respuesta = self.llamar(
                "type_text", dict(peticion, delivery_mode="foreground")
            )
        self._exigir("type_text", respuesta)

    def pulsar(self, ventana: Ventana, tecla: str) -> None:
        peticion = dict(ventana.destino, key=tecla, delivery_mode="background")
        respuesta = self.llamar("press_key", peticion)
        if _pide_primer_plano(respuesta):
            respuesta = self.llamar(
                "press_key", dict(peticion, delivery_mode="foreground")
            )
        self._exigir("press_key", respuesta)

    def teclear_y_entrar(self, ventana: Ventana, texto: str) -> None:
        """El gesto completo del 2FA: traer al frente, escribir, Enter."""
        self.enfocar(ventana)
        self.teclear(ventana, texto)
        self.pulsar(ventana, "Return")

    def campos(self, ventana: Ventana) -> list[str]:
        """Etiquetas de los campos de texto de la página. Nunca sus valores."""
        respuesta = self.llamar("get_window_state", dict(ventana.destino, max_elements=400))
        return [str(e.get("label") or "") for e in _campos_de_pagina(respuesta)]

    def rellenar_campo(self, ventana: Ventana, etiqueta: str, texto: str, enter: bool = False) -> None:
        """Escribe `texto` en el campo cuya etiqueta contiene `etiqueta`.

        Medido el 2026-11-19 en `:0` con Chrome: teclear sin enfocar no llega
        al campo y `set_value` no vale (no expone EditableText). Lo que sí:
        en una misma sesión, leer el árbol, pulsar el campo por su
        `element_token` para darle el foco y teclear. Sin etiqueta vale el
        único campo de la página; si hay varios o ninguno, error sin teclear.
        """
        with self.sesion() as sesion:
            estado = sesion.llamar("get_window_state", dict(ventana.destino, max_elements=400))
            campos = _campos_de_pagina(estado)
            aguja = (etiqueta or "").strip().lower()
            if aguja:
                campos = [c for c in campos if aguja in str(c.get("label") or "").lower()]
            if len(campos) != 1:
                raise CuaError(f"rellenar_campo: {len(campos)} campos con esa etiqueta")
            token = campos[0].get("element_token")
            self._exigir("click", sesion.llamar("click", dict(ventana.destino, element_token=token)))
            self._entregar(sesion, "type_text", dict(ventana.destino, text=texto))
            if enter:
                self._entregar(sesion, "press_key", dict(ventana.destino, key="Return"))

    def _entregar(self, sesion: "_Sesion", herramienta: str, peticion: dict) -> None:
        respuesta = sesion.llamar(herramienta, dict(peticion, delivery_mode="background"))
        if _pide_primer_plano(respuesta):
            respuesta = sesion.llamar(herramienta, dict(peticion, delivery_mode="foreground"))
        self._exigir(herramienta, respuesta)

    def estado(self, ventana: Ventana) -> EstadoVentana:
        """Captura y árbol en una sola llamada: para mirar antes de enseñar."""
        respuesta = self.llamar("get_window_state", dict(ventana.destino, max_elements=400))
        elementos = tuple(e for e in respuesta.get("elements") or () if isinstance(e, dict))
        return EstadoVentana(self._png(respuesta), elementos, str(respuesta.get("tree_markdown") or ""))

    def _png(self, respuesta: dict) -> bytes:
        self._exigir("get_window_state", respuesta)
        b64 = respuesta.get("screenshot_png_b64")
        if not isinstance(b64, str) or not b64:
            raise CuaError("get_window_state: no devolvió captura")
        try:
            return base64.b64decode(b64, validate=True)
        except (ValueError, TypeError) as exc:
            raise CuaError("get_window_state: la captura no es base64") from exc

    # --- interno ----------------------------------------------------------

    @staticmethod
    def _exigir(herramienta: str, respuesta: dict) -> dict:
        codigo = _codigo(respuesta)
        if codigo is not None or respuesta.get("effect") == "refused":
            raise CuaError(f"{herramienta}: {codigo or 'refused'}")
        # Ojo: en primer plano (`route: global_input`) cua-driver 0.24 contesta
        # `escalation.reason: delivery_failed` aunque haya tecleado (medido el
        # 2026-11-19 en `:0`). No es una señal de fallo y no se puede leer el
        # campo sin leer el dato: quien llama comprueba la pantalla después.
        return respuesta


_ROLES_CAMPO = ("entry", "text", "password text", "spin button")


def _campos_de_pagina(estado: dict) -> list[dict]:
    """Campos de texto editables; en un navegador, solo los de la página."""
    elementos = [e for e in estado.get("elements") or () if isinstance(e, dict)
                 and str(e.get("role") or "").lower() in _ROLES_CAMPO and e.get("element_token")]
    de_pagina = [e for e in elementos if e.get("in_web_content")]
    return de_pagina or elementos


class _Sesion:
    """Un `cua-driver mcp` vivo para varias llamadas seguidas."""

    def __init__(self, binario: Path, entorno: dict[str, str], timeout_s: int) -> None:
        self.timeout_s = timeout_s
        try:
            self.proceso = subprocess.Popen(
                [str(binario), "mcp"],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                env=entorno,
            )
        except (FileNotFoundError, PermissionError) as exc:
            raise CuaError(f"no existe el binario {binario}") from exc
        self._lineas: queue.Queue[str] = queue.Queue()
        self._id = 1
        threading.Thread(target=self._leer, daemon=True).start()
        try:
            self._mandar({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
                "protocolVersion": "2025-06-18", "capabilities": {},
                "clientInfo": {"name": "secretaria", "version": "1"}}})
            self._esperar(1, "initialize")
            self._mandar({"jsonrpc": "2.0", "method": "notifications/initialized"})
        except CuaError:
            self.cerrar()
            raise

    def llamar(self, herramienta: str, argumentos: dict[str, object]) -> dict:
        self._id += 1
        self._mandar({"jsonrpc": "2.0", "id": self._id, "method": "tools/call",
                      "params": {"name": herramienta, "arguments": argumentos}})
        resultado = self._esperar(self._id, herramienta)
        if resultado.get("isError") and not isinstance(resultado.get("structuredContent"), dict):
            raise CuaError(f"{herramienta}: el driver devolvió un error")
        respuesta = dict(resultado.get("structuredContent") or {})
        for contenido in resultado.get("content") or []:
            if isinstance(contenido, dict) and contenido.get("type") == "image" and contenido.get("data"):
                respuesta.setdefault("screenshot_png_b64", contenido["data"])
        return respuesta

    def cerrar(self) -> None:
        try:
            self.proceso.stdin.close()  # type: ignore[union-attr]
        except OSError:
            pass
        try:
            self.proceso.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.proceso.kill()

    def _leer(self) -> None:
        for linea in self.proceso.stdout:  # type: ignore[union-attr]
            self._lineas.put(linea)
        self._lineas.put("")

    def _mandar(self, mensaje: dict) -> None:
        try:
            self.proceso.stdin.write(json.dumps(mensaje) + "\n")  # type: ignore[union-attr]
            self.proceso.stdin.flush()  # type: ignore[union-attr]
        except (BrokenPipeError, OSError) as exc:
            raise CuaError(f"el driver salió con {self.proceso.poll()}") from exc

    def _esperar(self, ident: int, herramienta: str) -> dict:
        while True:
            try:
                linea = self._lineas.get(timeout=self.timeout_s)
            except queue.Empty:
                self.proceso.kill()
                raise CuaError(f"{herramienta}: el driver no respondió a tiempo") from None
            if not linea:
                raise CuaError(f"{herramienta}: el driver salió con {self.proceso.wait()}")
            try:
                mensaje = json.loads(linea)
            except json.JSONDecodeError:
                raise CuaError(f"{herramienta}: el driver no devolvió JSON") from None
            if not isinstance(mensaje, dict) or mensaje.get("id") != ident:
                continue  # notificaciones y logs del protocolo
            if "error" in mensaje:
                raise CuaError(f"{herramienta}: el driver rechazó la petición")
            resultado = mensaje.get("result")
            if not isinstance(resultado, dict):
                raise CuaError(f"{herramienta}: el driver devolvió {type(resultado).__name__}")
            return resultado


def _pide_primer_plano(respuesta: dict) -> bool:
    escalada = respuesta.get("escalation")
    return _codigo(respuesta) == "background_unavailable" or (
        isinstance(escalada, dict) and escalada.get("target") == "foreground")


def _codigo(respuesta: dict) -> str | None:
    codigo = respuesta.get("code")
    return str(codigo) if isinstance(codigo, str) else None
