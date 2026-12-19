"""De la carpeta de descargas de Raco al layout de `~/src/upc`, sin perder nada.

Un scrape de Raco es un directorio por asignatura con un `inventario.json` y los
ficheros que el navegador bajó. Esto los mueve a su sitio, funde el inventario
con el que ya había, regenera los ficheros de contexto, prepara una carpeta por
práctica y por laboratorio, y resume lo hecho por asignatura.

Se ejecuta tantas veces como haga falta: repetirla sobre las mismas descargas no
cambia un byte, y una fecha ya confirmada no la degrada un scrape posterior.

    python -m lasecre_upc.raco.ingesta ~/src/upc/_descargas/raco
"""

from __future__ import annotations

import argparse
import hashlib
import shutil
import sys
from dataclasses import dataclass, replace
from datetime import date, datetime, timezone
from pathlib import Path

from lasecre_upc.raco.contexto import escribir_contexto
from lasecre_upc.raco.inventario import (
    NOMBRE_INVENTARIO,
    Documento,
    Entregable,
    Inventario,
    cargar,
    fusionar,
    guardar,
    ruta_inventario,
)
from lasecre_upc.raco.practicas import Artefacto, PracticaPreparada, preparar_practica
from lasecre_upc import carpeta

_BLOQUE = 1 << 20


@dataclass(frozen=True, slots=True)
class ResumenAsignatura:
    asignatura: str
    practicas: int
    laboratorios: int
    notas: int
    documentos: int
    movidos: int
    plazos_confirmados: int
    plazos_sin_confirmar: int
    conflictos: int
    carpetas: tuple[Path, ...]
    artefactos: tuple[Artefacto, ...]

    @property
    def texto(self) -> str:
        return (
            f"{self.asignatura}: {self.practicas} prácticas, "
            f"{self.laboratorios} laboratorios, {self.notas} notas, "
            f"{self.documentos} documentos ({self.movidos} movidos); "
            f"plazos {self.plazos_confirmados} confirmados / "
            f"{self.plazos_sin_confirmar} sin confirmar, "
            f"{self.conflictos} en conflicto"
        )


@dataclass(frozen=True, slots=True)
class ResultadoIngesta:
    asignaturas: tuple[ResumenAsignatura, ...] = ()
    saltadas: tuple[str, ...] = ()

    @property
    def texto(self) -> str:
        lineas = [r.texto for r in self.asignaturas]
        if self.saltadas:
            lineas.append("saltadas (sin inventario.json): " + ", ".join(self.saltadas))
        return "\n".join(lineas) if lineas else "no había nada que ingerir"


def _sha256(ruta: Path) -> str:
    h = hashlib.sha256()
    with ruta.open("rb") as fh:
        while bloque := fh.read(_BLOQUE):
            h.update(bloque)
    return h.hexdigest()


def _mover_documentos(
    nuevo: Inventario, dir_descarga: Path, raiz_upc: Path, asignatura: str
) -> tuple[Inventario, int]:
    """Lleva lo descargado a `upc/<asig>/documentos/` y reescribe `ruta_local`.

    La `ruta_local` que trae el scrape es relativa al directorio de descarga; la
    que queda guardada es relativa a la raíz de `upc`, que es la que sigue
    valiendo cuando el repo se sincroniza con el Mac. Un documento que no se
    llegó a bajar sale con `ruta_local=None`, y `fusionar` conserva entonces la
    copia que ya hubiera.
    """
    destino_dir = raiz_upc / asignatura / "documentos"
    resueltos: list[Documento] = []
    movidos = 0
    for documento in nuevo.documentos:
        origen = dir_descarga / documento.ruta_local if documento.ruta_local else None
        if origen is None or not origen.is_file():
            resueltos.append(replace(documento, ruta_local=None, sha256=None))
            continue
        destino_dir.mkdir(parents=True, exist_ok=True)
        destino = destino_dir / origen.name
        shutil.move(str(origen), str(destino))
        movidos += 1
        resueltos.append(
            replace(
                documento,
                ruta_local=str(destino.relative_to(raiz_upc)),
                sha256=_sha256(destino),
            )
        )
    return replace(nuevo, documentos=tuple(resueltos)), movidos


def _preparar(
    fundido: Inventario,
    raiz_upc: Path,
    asignatura: str,
    hoy: date,
) -> tuple[list[PracticaPreparada], list[Artefacto]]:
    hechas: list[PracticaPreparada] = []
    artefactos: list[Artefacto] = []
    trabajos: list[tuple[Entregable, str]] = [
        *((p, "practicas") for p in fundido.practicas),
        *((lab, "laboratorios") for lab in fundido.laboratorios),
    ]
    for entregable, subdirectorio in trabajos:
        documento = fundido.documento_por_url(entregable.enunciado_url)
        originales: list[Path] = []
        if documento is not None and documento.ruta_local:
            local = raiz_upc / documento.ruta_local
            if local.is_file():
                originales.append(local)
        hecha = preparar_practica(
            raiz_upc,
            asignatura,
            entregable.titulo,
            originales,
            fecha_entrega=entregable.fecha_entrega,
            hoy=hoy,
            subdirectorio=subdirectorio,
        )
        hechas.append(hecha)
        artefactos.extend(hecha.artefactos)
    return hechas, artefactos


def ingerir(
    descargas: Path | str,
    raiz_upc: Path | str,
    *,
    ahora: datetime | None = None,
    hoy: date | None = None,
) -> ResultadoIngesta:
    origen_descargas = Path(descargas).expanduser()
    if not origen_descargas.is_dir():
        raise FileNotFoundError(f"{origen_descargas} no es un directorio de descargas")
    raiz = Path(raiz_upc).expanduser().resolve()
    momento = ahora or datetime.now(timezone.utc)
    dia = hoy or momento.date()

    resumenes: list[ResumenAsignatura] = []
    saltadas: list[str] = []
    for dir_asig in sorted(p for p in origen_descargas.iterdir() if p.is_dir()):
        scrape = dir_asig / NOMBRE_INVENTARIO
        if not scrape.is_file():
            saltadas.append(dir_asig.name)
            continue
        asignatura = dir_asig.name
        nuevo = cargar(scrape)
        nuevo, movidos = _mover_documentos(nuevo, dir_asig, raiz, asignatura)
        existente = cargar(ruta_inventario(raiz, asignatura), asignatura=nuevo.asignatura)
        fundido = fusionar(existente, nuevo)

        _, artefactos_practicas = _preparar(fundido, raiz, asignatura, dia)
        guardar(fundido, ruta_inventario(raiz, asignatura))
        contexto = escribir_contexto(fundido, raiz, asignatura)

        plazos = [e.fecha_entrega for e in fundido.entregables if e.fecha_entrega]
        resumen = ResumenAsignatura(
            asignatura=asignatura,
            practicas=len(fundido.practicas),
            laboratorios=len(fundido.laboratorios),
            notas=len(fundido.notas),
            documentos=len(fundido.documentos),
            movidos=movidos,
            plazos_confirmados=sum(1 for f in plazos if f.confirmada),
            plazos_sin_confirmar=sum(1 for f in plazos if not f.confirmada),
            conflictos=sum(1 for e in fundido.entregables if e.conflicto),
            carpetas=tuple(contexto),
            artefactos=(
                *(Artefacto.de_fichero(p) for p in contexto),
                *artefactos_practicas,
            ),
        )
        resumenes.append(resumen)
    return ResultadoIngesta(asignaturas=tuple(resumenes), saltadas=tuple(saltadas))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m lasecre_upc.raco.ingesta",
        description="Mueve un scrape de Raco a ~/src/upc y regenera el contexto.",
    )
    parser.add_argument("descargas", help="directorio con un subdirectorio por asignatura")
    parser.add_argument("--upc", default=str(carpeta.raiz()), help="raíz de ~/src/upc")
    parser.add_argument("--hoy", default=None, help="fecha ISO para ESTADO.md (pruebas)")
    args = parser.parse_args(argv)

    try:
        resultado = ingerir(
            args.descargas,
            args.upc,
            hoy=date.fromisoformat(args.hoy) if args.hoy else None,
        )
    except (FileNotFoundError, ValueError) as exc:
        print(f"ingesta: {exc}", file=sys.stderr)
        return 2
    print(resultado.texto)
    return 0


if __name__ == "__main__":  # pragma: no cover - punto de entrada
    raise SystemExit(main())
