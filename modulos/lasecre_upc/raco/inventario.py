"""Lo que Raco enseña de una asignatura, modelado para poder fundirse dos veces.

Un inventario se vuelve a leer cada vez que alguien mira Raco, y cada lectura
puede contradecir a la anterior. Las tres reglas que salen de ahí son el motivo
de que este módulo exista: una fecha sin `fuente` no llega a construirse, una
fecha confirmada nunca baja a sin confirmar, y dos fechas que no coinciden se
guardan las dos con `conflicto=True` en vez de que una gane en silencio.

`fusionar` es idempotente: pasar el mismo inventario nuevo dos veces da el mismo
resultado que pasarlo una. Es lo que permite que la ingesta se repita sin miedo.
"""

from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass, field, replace
from datetime import date
from enum import Enum
from pathlib import Path

NOMBRE_INVENTARIO = "inventario.json"

_NO_ALFANUMERICO = re.compile(r"[^a-z0-9]+")


class FuenteAusente(ValueError):
    """Una fecha o una nota llegó sin decir de dónde sale."""


class InventarioCorrupto(Exception):
    """El JSON del disco no es un inventario legible."""


class EstadoEntrega(str, Enum):
    PENDIENTE = "pendiente"
    EN_CURSO = "en_curso"
    ENTREGADA = "entregada"
    EVALUADA = "evaluada"


def slug(texto: str) -> str:
    """Identidad estable de un entregable: sin acentos, sin puntuación, en guiones."""
    plano = unicodedata.normalize("NFD", texto.strip().lower())
    plano = "".join(c for c in plano if unicodedata.category(c) != "Mn")
    return _NO_ALFANUMERICO.sub("-", plano).strip("-")


def _exigir_fuente(fuente: str, que: str) -> str:
    limpio = fuente.strip()
    if not limpio:
        raise FuenteAusente(f"{que} sin fuente: nada se anota sin decir de dónde sale")
    return limpio


@dataclass(frozen=True, slots=True)
class FechaConFuente:
    """Una fecha y de dónde salió. Sin lo segundo, lo primero es una invención."""

    fecha: date
    fuente: str
    confirmada: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "fuente", _exigir_fuente(self.fuente, "fecha"))

    def como_json(self) -> dict[str, object]:
        return {
            "fecha": self.fecha.isoformat(),
            "fuente": self.fuente,
            "confirmada": self.confirmada,
        }

    @classmethod
    def desde_json(cls, datos: dict[str, object]) -> "FechaConFuente":
        return cls(
            fecha=date.fromisoformat(str(datos["fecha"])),
            fuente=str(datos["fuente"]),
            confirmada=bool(datos["confirmada"]),
        )


@dataclass(frozen=True, slots=True)
class Asignatura:
    codigo: str
    nombre: str
    cuatrimestre: str

    def como_json(self) -> dict[str, str]:
        return {
            "codigo": self.codigo,
            "nombre": self.nombre,
            "cuatrimestre": self.cuatrimestre,
        }

    @classmethod
    def desde_json(cls, datos: dict[str, object]) -> "Asignatura":
        return cls(
            codigo=str(datos["codigo"]),
            nombre=str(datos["nombre"]),
            cuatrimestre=str(datos["cuatrimestre"]),
        )


@dataclass(frozen=True, slots=True)
class Entregable:
    """Base de prácticas y laboratorios: mismo modelo, distinta carpeta destino."""

    asignatura: str
    titulo: str
    enunciado_url: str | None = None
    fecha_entrega: FechaConFuente | None = None
    estado: EstadoEntrega = EstadoEntrega.PENDIENTE
    fechas_alternativas: tuple[FechaConFuente, ...] = field(default=())
    conflicto: bool = False

    @property
    def clave(self) -> tuple[str, str]:
        return (self.asignatura, slug(self.titulo))

    def como_json(self) -> dict[str, object]:
        return {
            "asignatura": self.asignatura,
            "titulo": self.titulo,
            "enunciado_url": self.enunciado_url,
            "fecha_entrega": self.fecha_entrega.como_json() if self.fecha_entrega else None,
            "estado": self.estado.value,
            "fechas_alternativas": [f.como_json() for f in self.fechas_alternativas],
            "conflicto": self.conflicto,
        }

    @classmethod
    def desde_json(cls, datos: dict[str, object]) -> "Entregable":
        entrega = datos.get("fecha_entrega")
        return cls(
            asignatura=str(datos["asignatura"]),
            titulo=str(datos["titulo"]),
            enunciado_url=_opcional(datos.get("enunciado_url")),
            fecha_entrega=FechaConFuente.desde_json(entrega) if entrega else None,  # type: ignore[arg-type]
            estado=EstadoEntrega(datos.get("estado", "pendiente")),
            fechas_alternativas=tuple(
                FechaConFuente.desde_json(f) for f in datos.get("fechas_alternativas", ())  # type: ignore[union-attr]
            ),
            conflicto=bool(datos.get("conflicto", False)),
        )


@dataclass(frozen=True, slots=True)
class Practica(Entregable):
    pass


@dataclass(frozen=True, slots=True)
class Laboratorio(Entregable):
    pass


@dataclass(frozen=True, slots=True)
class Nota:
    asignatura: str
    concepto: str
    valor: str
    fuente: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "fuente", _exigir_fuente(self.fuente, "nota"))

    @property
    def clave(self) -> tuple[str, str]:
        return (self.asignatura, slug(self.concepto))

    def como_json(self) -> dict[str, str]:
        return {
            "asignatura": self.asignatura,
            "concepto": self.concepto,
            "valor": self.valor,
            "fuente": self.fuente,
        }

    @classmethod
    def desde_json(cls, datos: dict[str, object]) -> "Nota":
        return cls(
            asignatura=str(datos["asignatura"]),
            concepto=str(datos["concepto"]),
            valor=str(datos["valor"]),
            fuente=str(datos["fuente"]),
        )


@dataclass(frozen=True, slots=True)
class Documento:
    asignatura: str
    titulo: str
    url: str
    ruta_local: str | None = None
    sha256: str | None = None

    @property
    def clave(self) -> tuple[str, str]:
        return (self.asignatura, self.url)

    def como_json(self) -> dict[str, object]:
        return {
            "asignatura": self.asignatura,
            "titulo": self.titulo,
            "url": self.url,
            "ruta_local": self.ruta_local,
            "sha256": self.sha256,
        }

    @classmethod
    def desde_json(cls, datos: dict[str, object]) -> "Documento":
        return cls(
            asignatura=str(datos["asignatura"]),
            titulo=str(datos["titulo"]),
            url=str(datos["url"]),
            ruta_local=_opcional(datos.get("ruta_local")),
            sha256=_opcional(datos.get("sha256")),
        )


@dataclass(frozen=True, slots=True)
class Inventario:
    asignatura: Asignatura
    practicas: tuple[Practica, ...] = field(default=())
    laboratorios: tuple[Laboratorio, ...] = field(default=())
    notas: tuple[Nota, ...] = field(default=())
    documentos: tuple[Documento, ...] = field(default=())

    @property
    def entregables(self) -> tuple[Entregable, ...]:
        return (*self.practicas, *self.laboratorios)

    def documento_por_url(self, url: str | None) -> Documento | None:
        if url is None:
            return None
        return next((d for d in self.documentos if d.url == url), None)

    def como_json(self) -> dict[str, object]:
        return {
            "asignatura": self.asignatura.como_json(),
            "practicas": [p.como_json() for p in self.practicas],
            "laboratorios": [lab.como_json() for lab in self.laboratorios],
            "notas": [n.como_json() for n in self.notas],
            "documentos": [d.como_json() for d in self.documentos],
        }

    @classmethod
    def desde_json(cls, datos: dict[str, object]) -> "Inventario":
        return cls(
            asignatura=Asignatura.desde_json(datos["asignatura"]),  # type: ignore[arg-type]
            practicas=tuple(Practica.desde_json(p) for p in datos["practicas"]),  # type: ignore[union-attr]
            laboratorios=tuple(Laboratorio.desde_json(x) for x in datos["laboratorios"]),  # type: ignore[union-attr]
            notas=tuple(Nota.desde_json(n) for n in datos["notas"]),  # type: ignore[union-attr]
            documentos=tuple(Documento.desde_json(d) for d in datos["documentos"]),  # type: ignore[union-attr]
        )


def _opcional(valor: object) -> str | None:
    return None if valor is None else str(valor)


# --- fusión ----------------------------------------------------------------


def _fundir_fecha(
    vieja: FechaConFuente | None,
    nueva: FechaConFuente | None,
    alternativas: tuple[FechaConFuente, ...],
) -> tuple[FechaConFuente | None, tuple[FechaConFuente, ...], bool]:
    """Devuelve (principal, alternativas, conflicto).

    El único ascenso permitido es de sin confirmar a confirmada sobre la misma
    fecha. Todo lo demás que no coincide se guarda entero.
    """
    if nueva is None:
        return vieja, alternativas, bool(alternativas)
    if vieja is None:
        return nueva, alternativas, bool(alternativas)
    if vieja.fecha == nueva.fecha:
        # Misma fecha: gana la confirmada. Nunca al revés.
        principal = nueva if nueva.confirmada and not vieja.confirmada else vieja
        return principal, alternativas, bool(alternativas)
    if nueva.confirmada and not vieja.confirmada:
        principal, desplazada = nueva, vieja
    else:
        principal, desplazada = vieja, nueva
    guardadas = tuple(
        f for f in (*alternativas, desplazada) if f.fecha != principal.fecha
    )
    sin_duplicar: list[FechaConFuente] = []
    for f in guardadas:
        if f not in sin_duplicar:
            sin_duplicar.append(f)
    return principal, tuple(sin_duplicar), True


def _fundir_entregable(viejo: Entregable, nuevo: Entregable) -> Entregable:
    fecha, alternativas, conflicto = _fundir_fecha(
        viejo.fecha_entrega, nuevo.fecha_entrega, viejo.fechas_alternativas
    )
    return replace(
        viejo,
        titulo=nuevo.titulo or viejo.titulo,
        enunciado_url=nuevo.enunciado_url or viejo.enunciado_url,
        fecha_entrega=fecha,
        # Raco manda sobre el estado: es el único que sabe si algo está entregado.
        estado=nuevo.estado,
        fechas_alternativas=alternativas,
        conflicto=conflicto or viejo.conflicto,
    )


def _fundir_documento(viejo: Documento, nuevo: Documento) -> Documento:
    return replace(
        viejo,
        titulo=nuevo.titulo or viejo.titulo,
        ruta_local=nuevo.ruta_local or viejo.ruta_local,
        sha256=nuevo.sha256 or viejo.sha256,
    )


def _fundir_lista(viejos, nuevos, fundir):
    """Funde por clave conservando el orden: primero lo viejo, luego lo que llega."""
    resultado = list(viejos)
    indice = {item.clave: i for i, item in enumerate(resultado)}
    for nuevo in nuevos:
        i = indice.get(nuevo.clave)
        if i is None:
            indice[nuevo.clave] = len(resultado)
            resultado.append(nuevo)
        else:
            resultado[i] = fundir(resultado[i], nuevo)
    return tuple(resultado)


def fusionar(existente: Inventario, nuevo: Inventario) -> Inventario:
    """Funde dos lecturas de la misma asignatura. Aplicar dos veces no cambia nada."""
    return Inventario(
        asignatura=nuevo.asignatura if nuevo.asignatura != existente.asignatura else existente.asignatura,
        practicas=_fundir_lista(existente.practicas, nuevo.practicas, _fundir_entregable),
        laboratorios=_fundir_lista(existente.laboratorios, nuevo.laboratorios, _fundir_entregable),
        notas=_fundir_lista(existente.notas, nuevo.notas, lambda _v, n: n),
        documentos=_fundir_lista(existente.documentos, nuevo.documentos, _fundir_documento),
    )


# --- persistencia ----------------------------------------------------------


def ruta_inventario(raiz_upc: Path | str, asignatura: str) -> Path:
    return Path(raiz_upc) / asignatura / "context" / NOMBRE_INVENTARIO


def guardar(inventario: Inventario, ruta: Path | str) -> Path:
    """Escribe JSON estable: mismas piezas, mismos bytes."""
    destino = Path(ruta)
    destino.parent.mkdir(parents=True, exist_ok=True)
    texto = json.dumps(inventario.como_json(), ensure_ascii=False, indent=2, sort_keys=True)
    destino.write_text(texto + "\n", encoding="utf-8")
    return destino


def cargar(ruta: Path | str, asignatura: Asignatura | None = None) -> Inventario:
    """Lee el inventario. Si no existe y se da la asignatura, devuelve uno vacío."""
    origen = Path(ruta)
    if not origen.exists():
        if asignatura is None:
            raise InventarioCorrupto(f"{origen} no existe y no se dio asignatura")
        return Inventario(asignatura=asignatura)
    try:
        datos = json.loads(origen.read_text(encoding="utf-8"))
        if not isinstance(datos, dict):
            raise TypeError("el inventario debe ser un objeto JSON")
        return Inventario.desde_json(datos)
    except (json.JSONDecodeError, KeyError, TypeError, ValueError, FuenteAusente) as exc:
        raise InventarioCorrupto(f"{origen}: {exc}") from exc
