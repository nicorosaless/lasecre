"""Lo proactivo se regula hablando (plan-secre-bark, punto 12).

«No me avises de X», «avísame siempre de Y», «eso no me importa»: la secre lo
guarda como una regla legible en `~/.config/secretaria-upc/avisos-reglas.toml`
(o `$SECRETARIA_AVISOS_REGLAS`) y el repartidor la aplica a cada evento. Se
puede editar a mano; el ejemplo está en `config/avisos-reglas.ejemplo.toml`.

    [[regla]]
    accion = "silenciar"          # silenciar | bajar | subir
    grupo = "ci"                  # opcionales: todos los que se den tienen que casar
    origen = "ci"
    remitente = "dependabot"
    repo = "kora"
    palabras = ["bump", "deps"]   # basta con una
    nota = "La persona, 2026-11-24: lo de dependabot no me importa"
    hasta = 2026-12-31            # opcional: deja de valer ese día

- `silenciar`: el evento se apunta (la secre lo puede consultar) pero no
  suena ni sale.
- `bajar`: sale en `passive`, sin encender la pantalla.
- `subir`: sale en `timeSensitive`, también de noche.

Si casan varias, gana `silenciar`, después `subir` y después `bajar`. Una
regla sin ningún filtro no vale (silenciaría todo). Un fichero roto no tumba
nada: sin reglas.

Solo biblioteca estándar (`tomllib` para leer; escribir es un `[[regla]]`
añadido al final, sin reescribir lo que la persona haya puesto a mano).
"""

from __future__ import annotations

import json
import os
import tomllib
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from lasecre import similitud
from lasecre.util.fs import escribir_atomico
from lasecre.instancia import zona_local

ACCIONES = ("silenciar", "subir", "bajar")
FILTROS = ("grupo", "origen", "remitente", "repo", "palabras")
ZONA = zona_local()


def ruta_reglas() -> Path:
    propia = os.environ.get("SECRETARIA_AVISOS_REGLAS")
    if propia:
        return Path(propia)
    from lasecre.bark import casa
    from lasecre.rutas import raiz_config_instancia

    return raiz_config_instancia(casa()) / "avisos-reglas.toml"


@dataclass(frozen=True)
class Regla:
    accion: str
    grupo: str = ""
    origen: str = ""
    remitente: str = ""
    repo: str = ""
    palabras: tuple[str, ...] = ()
    nota: str = ""
    hasta: date | None = None

    def __post_init__(self) -> None:
        if self.accion not in ACCIONES:
            raise ValueError(f"acción «{self.accion}» desconocida (hay: {', '.join(ACCIONES)})")
        if not any((self.grupo, self.origen, self.remitente, self.repo, self.palabras)):
            raise ValueError("una regla necesita al menos un filtro (grupo, origen, remitente, "
                             "repo o palabras)")

    @classmethod
    def desde_dict(cls, datos: dict) -> "Regla":
        if not isinstance(datos, dict):
            raise ValueError("una regla es una tabla")
        hasta = datos.get("hasta")
        if isinstance(hasta, datetime):
            hasta = hasta.date()
        elif isinstance(hasta, str) and hasta.strip():
            hasta = date.fromisoformat(hasta.strip())
        elif not isinstance(hasta, date):
            hasta = None
        palabras = datos.get("palabras") or ()
        if isinstance(palabras, str):
            palabras = (palabras,)
        return cls(accion=str(datos.get("accion") or "").strip(),
                   grupo=str(datos.get("grupo") or "").strip(),
                   origen=str(datos.get("origen") or "").strip(),
                   remitente=str(datos.get("remitente") or "").strip(),
                   repo=str(datos.get("repo") or "").strip(),
                   palabras=tuple(str(p).strip() for p in palabras if str(p).strip()),
                   nota=str(datos.get("nota") or "").strip(), hasta=hasta)

    def vigente(self, ahora: datetime) -> bool:
        return self.hasta is None or ahora.astimezone(ZONA).date() <= self.hasta

    def casa(self, evento, ahora: datetime) -> bool:
        """¿Vale para este evento (`lasecre.eventos.Evento`)?"""
        if not self.vigente(ahora):
            return False
        if self.grupo and self.grupo.lower() != evento.grupo.lower():
            return False
        if self.origen and self.origen.lower() != evento.origen.lower():
            return False
        contexto = evento.contexto or {}
        texto = similitud.normalizar(" ".join([
            evento.titulo, evento.resumen, evento.clave,
            str(contexto.get("remitente") or ""), str(contexto.get("repo") or "")]))
        if self.remitente and not _dentro(self.remitente, " ".join(
                [texto, similitud.normalizar(str(contexto.get("remitente") or ""))])):
            return False
        if self.repo and not _dentro(self.repo, " ".join(
                [similitud.normalizar(str(contexto.get("repo") or "")),
                 similitud.normalizar(evento.clave), texto])):
            return False
        if self.palabras and not any(_dentro(p, texto) for p in self.palabras):
            return False
        return True

    def como_toml(self) -> str:
        lineas = ["[[regla]]", f"accion = {_cadena(self.accion)}"]
        for nombre in ("grupo", "origen", "remitente", "repo"):
            valor = getattr(self, nombre)
            if valor:
                lineas.append(f"{nombre} = {_cadena(valor)}")
        if self.palabras:
            lineas.append("palabras = [" + ", ".join(_cadena(p) for p in self.palabras) + "]")
        if self.nota:
            lineas.append(f"nota = {_cadena(self.nota)}")
        if self.hasta:
            lineas.append(f"hasta = {self.hasta.isoformat()}")
        return "\n".join(lineas) + "\n"

    def describir(self) -> str:
        filtros = [f"{n}={getattr(self, n)}" for n in ("grupo", "origen", "remitente", "repo")
                   if getattr(self, n)]
        if self.palabras:
            filtros.append("palabras=" + "/".join(self.palabras))
        hasta = f" hasta el {self.hasta.isoformat()}" if self.hasta else ""
        return f"{self.accion} {' '.join(filtros)}{hasta}"


def _dentro(aguja: str, pajar: str) -> bool:
    aguja = similitud.normalizar(aguja)
    return bool(aguja) and f" {aguja} " in f" {pajar} "


def _cadena(texto: str) -> str:
    # Un string básico de TOML es un string JSON sin `\/` ni escapes raros.
    return json.dumps(" ".join(str(texto).split()), ensure_ascii=False)


def leer(ruta: Path | None = None) -> list[Regla]:
    """Las reglas del fichero. Las que no valen se saltan; un fichero que no
    es TOML, ninguna."""
    try:
        datos = tomllib.loads((ruta or ruta_reglas()).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    reglas = []
    for crudo in datos.get("regla") or []:
        try:
            reglas.append(Regla.desde_dict(crudo))
        except (ValueError, TypeError):
            continue
    return reglas


_ORDEN = {"silenciar": 0, "subir": 1, "bajar": 2}


def para(evento, ahora: datetime, reglas: list[Regla] | None = None,
         ruta: Path | None = None) -> Regla | None:
    """La regla que manda sobre el evento, o None."""
    casan = [r for r in (leer(ruta) if reglas is None else reglas) if r.casa(evento, ahora)]
    return min(casan, key=lambda r: _ORDEN[r.accion]) if casan else None


# --- las reglas en el prompt del cron (Ola 1, W2) ---------------------------------------
# Aplicadas solo al evento, una regla `subir` no sirve si el modelo del cron
# calla el correo: no hay evento al que subir. Por eso el cron del correo
# también las lee en su prompt.

TITULO_PROMPT = "Reglas de avisos de la persona"
_EN_PROMPT = {"subir": "avísale siempre (aunque parezca rutinario)",
              "silenciar": "no le avises (aunque parezca importante)",
              "bajar": "avísale sin que suene, solo si es importante"}
_ORDEN_PROMPT = {"subir": 0, "silenciar": 1, "bajar": 2}


def _linea_prompt(regla: Regla) -> str:
    partes = [f"{n} {getattr(regla, n)}" for n in ("grupo", "origen", "remitente", "repo")
              if getattr(regla, n)]
    if regla.palabras:
        partes.append("si dice " + " o ".join(f"«{p}»" for p in regla.palabras))
    linea = f"- {_EN_PROMPT[regla.accion]}: {', '.join(partes)}"
    if regla.hasta:
        linea += f" (hasta el {regla.hasta.isoformat()})"
    nota = " ".join(regla.nota.split())
    if nota:
        linea += f". La persona: «{nota[:140]}{'…' if len(nota) > 140 else ''}»"
    return linea


def bloque_para_prompt(reglas: list[Regla], limite_chars: int = 1500,
                       ahora: datetime | None = None,
                       grupos: tuple[str, ...] | None = None) -> str:
    """Las reglas vigentes, en líneas cortas para el final del prompt de un
    cron: primero lo que hay que avisar siempre, luego lo que se calla y lo
    que no suena. `grupos`: solo las reglas sin grupo o de esos grupos.
    Cabe en `limite_chars`; lo que no cabe se cuenta. Vacío si no hay."""
    momento = ahora or datetime.now(ZONA)
    validas = [r for r in reglas if r.vigente(momento)
               and (grupos is None or not r.grupo or r.grupo.lower() in grupos)]
    if not validas:
        return ""
    lineas = [_linea_prompt(r) for r in sorted(validas, key=lambda r: _ORDEN_PROMPT[r.accion])]
    cabecera = (f"{TITULO_PROMPT} (las pidió él; mandan sobre los criterios de arriba, "
                "salvo las alertas de seguridad):")
    bloque, puestas = [cabecera], 0
    for linea in lineas:
        resto = len(lineas) - puestas - 1
        cola = f"\n… y {resto} reglas más." if resto else ""
        if len("\n".join(bloque + [linea])) + len(cola) > limite_chars:
            break
        bloque.append(linea)
        puestas += 1
    if puestas < len(lineas):
        bloque.append(f"… y {len(lineas) - puestas} reglas más.")
    texto = "\n".join(bloque)
    return texto if len(texto) <= limite_chars else ""


def anadir(regla: Regla, ruta: Path | None = None) -> Path:
    """Añade la regla al final del fichero (0600). Devuelve la ruta."""
    ruta = ruta or ruta_reglas()
    ruta.parent.mkdir(parents=True, exist_ok=True)
    previo = ruta.read_text(encoding="utf-8") if ruta.exists() else (
        "# Reglas de avisos de la secre (plan-secre-bark, punto 12). Se editan a mano\n"
        "# o diciéndoselo a la secre. Ejemplo: config/avisos-reglas.ejemplo.toml\n")
    nuevo = previo.rstrip("\n") + "\n\n" + regla.como_toml()
    tomllib.loads(nuevo)  # si no queda TOML válido, no se escribe
    escribir_atomico(ruta, nuevo)
    return ruta


__all__ = ["ACCIONES", "Regla", "TITULO_PROMPT", "anadir", "bloque_para_prompt", "leer", "para",
           "ruta_reglas"]
