"""Prepara la carpeta de trabajo de una práctica a partir de lo descargado.

El original manda. Lo que se descargó de Raco se copia tal cual a `original/`
con su `SHA256SUMS`, y `statement.md` es una comodidad para leer y para que un
agente trabaje sobre texto: lleva escrito que es una extracción derivada y a qué
fichero y a qué hash hay que volver si algo no cuadra.

`RUN.md` no se rellena aquí. Sale con huecos marcados porque cómo se ejecuta una
práctica no se deduce del enunciado, y adivinarlo sería exactamente la clase de
invención que este proyecto no se permite.
"""

from __future__ import annotations

import hashlib
import shutil
import subprocess
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from lasecre_upc.raco.inventario import FechaConFuente, slug
from lasecre_upc import carpeta as carpeta_upc

_BLOQUE_SHA = 1 << 20


@dataclass(frozen=True, slots=True)
class Artefacto:
    """Un fichero que dejó la ingesta, con su sha256."""

    ruta: str
    sha256: str

    @classmethod
    def de_fichero(cls, ruta: Path | str) -> "Artefacto":
        p = Path(ruta)
        h = hashlib.sha256()
        with p.open("rb") as fh:
            while bloque := fh.read(_BLOQUE_SHA):
                h.update(bloque)
        return cls(ruta=str(p), sha256=h.hexdigest())

PDFTOTEXT = "/usr/bin/pdftotext"
MARCA_PENDIENTE = "_pendiente_"
SIN_PLAZO = "sin plazo confirmado"

_EXTENSIONES_TEXTO = (".md", ".txt")
_BLOQUE = 1 << 20


@dataclass(frozen=True, slots=True)
class PracticaPreparada:
    carpeta: Path
    originales: tuple[Path, ...]
    artefactos: tuple[Artefacto, ...]
    resumen: str


def _sha256(ruta: Path) -> str:
    h = hashlib.sha256()
    with ruta.open("rb") as fh:
        while bloque := fh.read(_BLOQUE):
            h.update(bloque)
    return h.hexdigest()


def _extraer(origen: Path) -> tuple[str, bool]:
    """Devuelve (texto, es_derivado). El segundo dice si hubo extracción de verdad."""
    sufijo = origen.suffix.lower()
    if sufijo in _EXTENSIONES_TEXTO:
        return origen.read_text(encoding="utf-8", errors="replace").rstrip("\n"), False
    if sufijo != ".pdf":
        return f"*{origen.name}: extracción pendiente (formato no soportado).*", False
    binario = PDFTOTEXT if Path(PDFTOTEXT).exists() else shutil.which("pdftotext")
    if binario is None:
        return f"*{origen.name}: extracción pendiente (pdftotext no está instalado).*", False
    salida = subprocess.run(
        [binario, "-layout", str(origen), "-"],
        capture_output=True,
        text=True,
        check=False,
    )
    if salida.returncode != 0:
        return (
            f"*{origen.name}: extracción pendiente "
            f"(pdftotext salió con {salida.returncode}).*",
            False,
        )
    texto = salida.stdout.replace("\x0c", "\n")
    limpio = "\n".join(linea.rstrip() for linea in texto.splitlines()).strip("\n")
    if not limpio:
        return f"*{origen.name}: extracción pendiente (el PDF no dio texto).*", False
    return limpio, True


def _plazo(fecha_entrega: FechaConFuente | None) -> str:
    if fecha_entrega is None:
        return SIN_PLAZO
    sello = "confirmada" if fecha_entrega.confirmada else "sin confirmar"
    return f"{fecha_entrega.fecha.isoformat()} ({sello}; fuente: {fecha_entrega.fuente})"


def _statement_md(
    titulo: str,
    asignatura: str,
    copiados: list[tuple[Path, str]],
    fecha_entrega: FechaConFuente | None,
) -> str:
    lineas = [
        f"# {titulo}",
        "",
        f"- Asignatura: `{asignatura}`",
        f"- Fecha de entrega: {_plazo(fecha_entrega)}",
    ]
    if not copiados:
        lineas.append("- Original: sin original descargado.")
    else:
        lineas.append("- Original (autoritativo):")
        for copia, digest in copiados:
            lineas.append(f"  - `original/{copia.name}` — sha256 `{digest}`")
    lineas += [
        "",
        "> El cuerpo de abajo es una **extracción derivada** del original. El fichero de",
        "> `original/` es el autoritativo: ante cualquier duda, discrepancia o cifra que",
        "> no cuadre, se lee el original y no esto.",
        "",
        "---",
        "",
    ]
    if not copiados:
        lineas += ["*Sin original descargado: no hay nada que extraer todavía.*", ""]
        return "\n".join(lineas).rstrip("\n") + "\n"
    for copia, _ in copiados:
        texto, derivado = _extraer(copia)
        lineas.append(f"## {copia.name}" + ("" if derivado else " (sin extraer)"))
        lineas += ["", texto, ""]
    return "\n".join(lineas).rstrip("\n") + "\n"


def _run_md(titulo: str) -> str:
    return f"""# Cómo ejecutar — {titulo}

Plantilla. La rellena quien haga la práctica, no la preparación: cómo se ejecuta
no se deduce del enunciado y adivinarlo sería inventar.

## Dependencias

- {MARCA_PENDIENTE}

## Comandos

```bash
# construir
{MARCA_PENDIENTE}

# ejecutar
{MARCA_PENDIENTE}

# probar
{MARCA_PENDIENTE}
```

## Notas de entorno

- Máquina donde se ejecuta: {MARCA_PENDIENTE}
- Formato de entrega que pide la asignatura: {MARCA_PENDIENTE}
"""


def _estado_md(titulo: str, hoy: date, copiados: int, fecha_entrega: FechaConFuente | None) -> str:
    return f"""# Estado — {titulo}

- Estado actual: **preparada**
- Preparada el: {hoy.isoformat()}
- Originales descargados: {copiados}
- Fecha de entrega: {_plazo(fecha_entrega)}

## Qué falta

- Rellenar `RUN.md` (dependencias y comandos siguen en `{MARCA_PENDIENTE}`).
- Resolver la fecha de entrega si arriba pone «{SIN_PLAZO}».
- Hacer la práctica y actualizar este fichero al entregarla.
- La entrega en Raco necesita aprobación explícita: no se envía nada sola.
"""


def preparar_practica(
    upc_root: Path | str,
    asignatura: str,
    titulo: str,
    originales: list[Path],
    *,
    fecha_entrega: FechaConFuente | None = None,
    hoy: date | None = None,
    subdirectorio: str = "practicas",
) -> PracticaPreparada:
    """Deja `upc/<asig>/<subdirectorio>/<slug>/` listo para trabajar.

    Repetible: `statement.md` y `ESTADO.md` se regeneran, `RUN.md` no se pisa
    una vez que alguien lo ha rellenado.
    """
    raiz = carpeta_upc.crear_asignatura(Path(upc_root).expanduser().resolve(), asignatura)
    carpeta = getattr(raiz, "laboratorios" if subdirectorio == "laboratorios" else "practicas")
    carpeta = carpeta / slug(titulo)
    directorio_original = carpeta / "original"
    directorio_original.mkdir(parents=True, exist_ok=True)

    copiados: list[tuple[Path, str]] = []
    for origen in sorted(Path(o) for o in originales):
        copia = directorio_original / origen.name
        shutil.copy2(origen, copia)
        copiados.append((copia, _sha256(copia)))
    copiados.sort(key=lambda par: par[0].name)

    sumas = directorio_original / "SHA256SUMS"
    sumas.write_text(
        "".join(f"{digest}  {copia.name}\n" for copia, digest in copiados), encoding="utf-8"
    )

    statement = carpeta / "statement.md"
    statement.write_text(
        _statement_md(titulo, asignatura, copiados, fecha_entrega), encoding="utf-8"
    )
    run = carpeta / "RUN.md"
    if not run.exists():
        run.write_text(_run_md(titulo), encoding="utf-8")
    estado = carpeta / "ESTADO.md"
    estado.write_text(
        _estado_md(titulo, hoy or date.today(), len(copiados), fecha_entrega), encoding="utf-8"
    )

    artefactos = tuple(
        Artefacto.de_fichero(ruta)
        for ruta in (statement, run, estado, sumas, *(c for c, _ in copiados))
    )
    relativa = carpeta.relative_to(Path(upc_root).expanduser().resolve())
    plural = "original" if len(copiados) == 1 else "originales"
    resumen = (
        f"Práctica «{titulo}» ({asignatura}) preparada en {relativa}: "
        f"{len(copiados)} {plural}, entrega {_plazo(fecha_entrega)}."
    )
    return PracticaPreparada(
        carpeta=carpeta,
        originales=tuple(c for c, _ in copiados),
        artefactos=artefactos,
        resumen=resumen,
    )
