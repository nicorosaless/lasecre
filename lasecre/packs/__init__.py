"""SDK y runtime de los Automation Packs (contrato v1).

- `contrato`: esquema del manifiesto, cliente de red limitado y protocolos.
- `validador`: la fase automática del gate de PR y el `sha256` del badge.
- `cargar_pack(ruta)`: lee el manifiesto e instancia `Vigilante` (de
  `vigilante.py`) y `Verificador` (de `verificador.py`, si existe).
- `ejecutar_pasada(...)`: una pasada como la haría el runtime: el pack lee y
  compara, y aquí se convierten sus cambios en eventos, se rechaza lo que no
  case con `[[emite]]` y se para todo si un secreto aparece en la salida. Un
  fallo del pack deja solo el tipo de la excepción, nunca su texto.

Guardar el estado (0600, atómico), repartir los eventos y el timer de systemd
quedan fuera: el patrón es el de los vigilantes de los módulos.

Solo biblioteca estándar; no importa Hermes.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType

from lasecre import eventos
from lasecre.packs.contrato import (Contexto, Manifest, Poller, Verificador, comprobar_evento,
                                       leer_manifest)


class FugaDeSecreto(Exception):
    """Un secreto aparece en lo que el pack devuelve. No se emite ni se guarda nada."""


@dataclass(frozen=True)
class PackCargado:
    ruta: Path
    manifest: Manifest
    vigilante: Poller
    verificador: Verificador | None


@dataclass(frozen=True)
class EjecucionPasada:
    estado: dict
    eventos: list[eventos.Evento] = field(default_factory=list)
    rechazados: list[tuple[str, list[str]]] = field(default_factory=list)
    sin_sesion: dict[str, str] = field(default_factory=dict)
    fallos: dict[str, str] = field(default_factory=dict)
    error: str | None = None     # tipo de la excepción si la pasada entera falló


def _modulo(ruta: Path, slug: str, nombre: str) -> ModuleType:
    nombre_modulo = f"secretaria_pack_{slug.replace('-', '_')}_{nombre}"
    spec = importlib.util.spec_from_file_location(nombre_modulo, ruta / f"{nombre}.py")
    if spec is None or spec.loader is None:
        raise ImportError(f"no se puede cargar {nombre}.py de {slug}")
    modulo = importlib.util.module_from_spec(spec)
    sys.modules[nombre_modulo] = modulo
    spec.loader.exec_module(modulo)
    return modulo


def cargar_pack(ruta: Path | str) -> PackCargado:
    ruta = Path(ruta).resolve()
    manifest = leer_manifest(ruta)
    vigilante = _modulo(ruta, manifest.slug, "vigilante").Vigilante()
    verificador = None
    if (ruta / "verificador.py").is_file():
        verificador = _modulo(ruta, manifest.slug, "verificador").Verificador()
    return PackCargado(ruta=ruta, manifest=manifest, vigilante=vigilante, verificador=verificador)


def _contiene_secreto(salida: object, secretos: tuple[str, ...]) -> bool:
    texto = json.dumps(salida, ensure_ascii=False, default=repr)
    return any(s and s in texto for s in secretos)


def ejecutar_pasada(manifest: Manifest, poller: Poller, ctx: Contexto, estado_previo: dict, *,
                    secretos: tuple[str, ...] = ()) -> EjecucionPasada:
    """Una pasada del pack con las reglas del runtime. `secretos`: los valores
    que el runtime metió en los clientes, para comprobar que no salen."""
    try:
        pasada = poller.pasada(ctx, dict(estado_previo))
    except Exception as exc:  # noqa: BLE001 — se anota el tipo; el texto puede llevar datos
        return EjecucionPasada(estado=estado_previo, error=type(exc).__name__)

    emitidos: list[eventos.Evento] = []
    rechazados: list[tuple[str, list[str]]] = []
    for cambio in pasada.cambios:
        clave = str(cambio.get("clave", "")) if isinstance(cambio, dict) else ""
        try:
            evento = poller.a_evento(cambio)
        except Exception as exc:  # noqa: BLE001
            rechazados.append((clave, [f"a_evento falló: {type(exc).__name__}"]))
            continue
        errores = comprobar_evento(manifest, evento)
        if errores:
            rechazados.append((evento.clave, errores))
        else:
            emitidos.append(evento)

    resultado = EjecucionPasada(estado=pasada.estado, eventos=emitidos, rechazados=rechazados,
                                sin_sesion=dict(pasada.sin_sesion), fallos=dict(pasada.fallos))
    salida = {"eventos": [e.como_dict() for e in emitidos], "estado": pasada.estado,
              "rechazados": rechazados, "sin_sesion": resultado.sin_sesion,
              "fallos": resultado.fallos}
    if _contiene_secreto(salida, tuple(secretos)):
        raise FugaDeSecreto(f"un secreto aparece en la salida de {manifest.slug}; "
                            "no se emite ni se guarda nada")
    return resultado


__all__ = ["EjecucionPasada", "FugaDeSecreto", "PackCargado", "cargar_pack", "ejecutar_pasada"]
