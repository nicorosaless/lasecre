"""`consultar_experto(pregunta, contexto_minimo)` (M7, M8 y M10 del plan de modelos).

Cuando el modelo de la secre no puede resolver algo con seguridad, pregunta a
un modelo mejor. Aquí solo vive la regla; quién contesta es un
`ProveedorExperto` inyectable. En F6a no hay ningún proveedor real: sin
proveedor, el experto es el usuario (M7), y lo dice el resultado.

Reglas:

- **Nada secreto sale.** La pregunta y el contexto pasan por `redactar`
  (claves, bearers, cookies, tokens y tiradas de 6+ cifras de
  `conexiones.tapar_secretos`; códigos de `avisos.sin_codigos`; enlaces
  `otpauth://` y claves privadas) y por el redactor extra de quien llama (el
  MCP pasa el de las sesiones 2FA vivas, `Servicio._redactar`).
- **«No sacar nada de mi equipo»** (M10, `instancia.solo_local`): con el
  interruptor puesto, un proveedor de la nube no recibe nada y el resultado lo
  dice. Un experto local sí vale.
- **Lección provisional del día** (M8): lo que resuelve se añade al diario de
  la memoria como `leccion_provisional`, `untrusted` (no lo dijo el usuario) y
  con `expires` al día siguiente. Se lee buscando (`memoria_buscar`), nunca va
  al prefijo, y la consolidación nocturna (M31) decide si se queda.

Solo biblioteca estándar; no importa Hermes.
"""
from __future__ import annotations

import hashlib
import re
from datetime import date, datetime, timedelta
from typing import Callable, Protocol

from lasecre.memoria import MemoriaError

MAX_PREGUNTA = 1000
MAX_CONTEXTO = 4000
MAX_LECCION = 600
TEMA_LECCIONES = "lecciones"
MARCA = "<oculto>"

_OTPAUTH = re.compile(r"otpauth://\S+", re.IGNORECASE)
_CLAVE_PRIVADA = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(-----END [A-Z ]*PRIVATE KEY-----|$)",
                            re.DOTALL)
_SECRETO_SUELTO = re.compile(r"\b(secret|password|contrase[ñn]a|seed|totp|otp)\s*(?:[:=]|\bes\b|\bis\b)\s*\S+",
                             re.IGNORECASE)

MENSAJE_SOLO_LOCAL = ("No puedo consultar a un experto sin sacar datos de tu equipo: está puesto "
                      "«No sacar nada de mi equipo». Pregúntale al usuario.")
MENSAJE_SIN_EXPERTO = ("No hay ningún modelo experto conectado: el experto es el usuario. "
                       "Pregúntale lo que necesitas, con lo que ya has probado.")


class ProveedorExperto(Protocol):
    """Quién contesta. `en_la_nube` decide si el interruptor de M10 lo bloquea."""

    nombre: str
    en_la_nube: bool

    def consultar(self, pregunta: str, contexto: str) -> str: ...


def redactar(texto: str, extra: Callable[[str], str] | None = None) -> str:
    """El texto sin secretos ni códigos, listo para salir del equipo."""
    from lasecre.avisos import sin_codigos
    from lasecre.conexiones import tapar_secretos

    limpio = _CLAVE_PRIVADA.sub(MARCA, texto or "")
    limpio = _OTPAUTH.sub(MARCA, limpio)
    limpio = _SECRETO_SUELTO.sub(lambda m: f"{m.group(1)}: {MARCA}", limpio)
    limpio = tapar_secretos(limpio)
    limpio = sin_codigos(limpio)
    return extra(limpio) if extra else limpio


def caducidad_leccion(ahora: datetime) -> date:
    """Una lección provisional vale para el día en que se aprendió."""
    return ahora.date() + timedelta(days=1)


def consultar_experto(pregunta: str, contexto_minimo: str, *, proveedor: ProveedorExperto | None,
                      diario=None, solo_local: bool = False, ahora: datetime,
                      redactar_extra: Callable[[str], str] | None = None) -> dict:
    """Pregunta al experto con lo mínimo y sin secretos. Nunca lanza."""
    pregunta, contexto_minimo = (pregunta or "").strip(), (contexto_minimo or "").strip()
    if not pregunta:
        return {"ok": False, "estado": "invalida", "error": "falta la pregunta"}
    if len(pregunta) > MAX_PREGUNTA or len(contexto_minimo) > MAX_CONTEXTO:
        return {"ok": False, "estado": "invalida",
                "error": f"demasiado largo: pregunta ≤ {MAX_PREGUNTA} y contexto_minimo ≤ "
                         f"{MAX_CONTEXTO} caracteres; manda solo lo necesario"}
    if proveedor is None:
        return {"ok": False, "estado": "sin_experto", "mensaje": MENSAJE_SIN_EXPERTO}
    if solo_local and getattr(proveedor, "en_la_nube", True):
        return {"ok": False, "estado": "solo_local", "mensaje": MENSAJE_SOLO_LOCAL}
    p_limpia = redactar(pregunta, redactar_extra)
    c_limpio = redactar(contexto_minimo, redactar_extra)
    redactado = p_limpia != pregunta or c_limpio != contexto_minimo
    try:
        respuesta = str(proveedor.consultar(p_limpia, c_limpio) or "").strip()
    except Exception as exc:  # noqa: BLE001 — el experto es opcional
        return {"ok": False, "estado": "error", "error": type(exc).__name__,
                "mensaje": "El experto no contestó. Pregúntale al usuario."}
    salida = {"ok": True, "estado": "resuelto", "respuesta": respuesta,
              "experto": proveedor.nombre, "redactado": redactado}
    if diario is not None and respuesta:
        leccion = _guardar_leccion(diario, p_limpia, respuesta, proveedor.nombre, ahora)
        if leccion:
            salida["leccion"] = leccion
    return salida


def _guardar_leccion(diario, pregunta: str, respuesta: str, nombre: str, ahora: datetime) -> str | None:
    from lasecre.diario_memoria import UNTRUSTED

    texto = " ".join(f"{pregunta} → {redactar(respuesta)}".split())[:MAX_LECCION]
    clave = "experto-" + hashlib.sha256(pregunta.encode()).hexdigest()[:10]
    fuente = f"experto {nombre} el {ahora.date().isoformat()}".replace(";", ",")
    try:
        return diario.proponer(TEMA_LECCIONES, clave, texto, fuente, UNTRUSTED,
                               caduca=caducidad_leccion(ahora).isoformat(),
                               tipo="leccion_provisional", origen=f"experto:{nombre}")["id"]
    except MemoriaError:
        return None  # sin lección, la respuesta sigue valiendo


__all__ = ["MAX_CONTEXTO", "MAX_PREGUNTA", "ProveedorExperto", "caducidad_leccion",
           "consultar_experto", "redactar"]
