"""Los cinco ficheros de contexto de una asignatura, regenerados desde el inventario.

Cuatro de los cinco son derivados: se reescriben enteros cada vez y la misma
entrada da los mismos bytes, así que regenerar no ensucia el diff de `~/src/upc`.
El quinto, `notes.md`, es del humano: nace vacío una vez y no se toca nunca más.

`deadlines.yaml` se escribe y se lee con un emisor y un lector propios. PyYAML no
está disponible y el dominio no tiene dependencias, pero un parser "que ya vale"
sería peor que ninguno: aquí el subconjunto es una lista plana de mapas con
valores cadena, fecha ISO o booleano, y todo lo que se sale se rechaza en vez de
interpretarse a ojo.
"""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path

from lasecre_upc.raco.inventario import Entregable, Inventario
from lasecre_upc import carpeta

CLAVES_PLAZO: tuple[str, ...] = ("titulo", "fecha", "fuente", "confirmada")

_AVISO = (
    "<!-- Generado por lasecre_upc.raco.contexto desde context/inventario.json.\n"
    "     No editar a mano: se regenera. Las notas propias van en notes.md. -->"
)
_AVISO_YAML = (
    "# Generado por lasecre_upc.raco.contexto desde context/inventario.json.\n"
    "# No editar a mano: se regenera. Subconjunto estricto de YAML\n"
    "# (lista plana de titulo / fecha / fuente / confirmada)."
)

_CADENA = re.compile(r'"((?:[^"\\\x00-\x1f]|\\["\\n])*)"\Z')
_FECHA_ISO = re.compile(r"\d{4}-\d{2}-\d{2}\Z")
_CLAVE = re.compile(r"[a-z_][a-z0-9_]*\Z")


class YamlNoSoportado(Exception):
    """El texto sale del subconjunto que este módulo sabe leer o escribir."""


# --- el subconjunto de YAML ------------------------------------------------


def _escapar(texto: str) -> str:
    escapado = texto.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
    if any(c < " " and c != "\n" for c in texto):
        raise YamlNoSoportado("una cadena con caracteres de control no cabe en el subconjunto")
    return f'"{escapado}"'


def _desescapar(crudo: str) -> str:
    salida: list[str] = []
    i = 0
    while i < len(crudo):
        c = crudo[i]
        if c != "\\":
            salida.append(c)
            i += 1
            continue
        siguiente = crudo[i + 1] if i + 1 < len(crudo) else ""
        if siguiente not in ('"', "\\", "n"):
            raise YamlNoSoportado(f"escape no soportado: \\{siguiente}")
        salida.append("\n" if siguiente == "n" else siguiente)
        i += 2
    return "".join(salida)


def _volcar_valor(valor: object) -> str:
    if isinstance(valor, bool):
        return "true" if valor else "false"
    if isinstance(valor, date):
        return valor.isoformat()
    if isinstance(valor, str):
        return _escapar(valor)
    raise YamlNoSoportado(f"tipo fuera del subconjunto: {type(valor).__name__}")


def _leer_valor(crudo: str) -> object:
    if crudo in ("true", "false"):
        return crudo == "true"
    if _FECHA_ISO.match(crudo):
        try:
            return date.fromisoformat(crudo)
        except ValueError as exc:
            raise YamlNoSoportado(f"fecha ilegible: {crudo!r}") from exc
    casa = _CADENA.match(crudo)
    if casa is None:
        raise YamlNoSoportado(
            f"valor fuera del subconjunto: {crudo!r} "
            "(solo cadenas entre comillas dobles, fechas ISO y true/false)"
        )
    return _desescapar(casa.group(1))


def volcar_yaml(items: list[dict[str, object]]) -> str:
    """Emite una lista plana de mapas. Cualquier otra forma es un error."""
    if not items:
        return _AVISO_YAML + "\n[]\n"
    lineas = [_AVISO_YAML]
    for item in items:
        if not isinstance(item, dict) or not item:
            raise YamlNoSoportado("cada elemento debe ser un mapa no vacío")
        for n, (clave, valor) in enumerate(item.items()):
            if not _CLAVE.match(clave):
                raise YamlNoSoportado(f"clave fuera del subconjunto: {clave!r}")
            guion = "- " if n == 0 else "  "
            lineas.append(f"{guion}{clave}: {_volcar_valor(valor)}")
    return "\n".join(lineas) + "\n"


def leer_yaml(texto: str) -> list[dict[str, object]]:
    """Lee lo que `volcar_yaml` escribe. Todo lo demás se rechaza, no se adivina."""
    items: list[dict[str, object]] = []
    vacia_explicita = False
    for numero, linea in enumerate(texto.splitlines(), start=1):
        if "\t" in linea:
            raise YamlNoSoportado(f"línea {numero}: tabulador")
        desnuda = linea.strip()
        if not desnuda or desnuda.startswith("#"):
            continue
        if desnuda == "[]":
            if items:
                raise YamlNoSoportado(f"línea {numero}: '[]' junto a elementos")
            vacia_explicita = True
            continue
        if vacia_explicita:
            raise YamlNoSoportado(f"línea {numero}: contenido después de '[]'")
        if linea.startswith("- "):
            items.append({})
            resto = linea[2:]
        elif linea.startswith("  ") and not linea[2:3].isspace():
            if not items:
                raise YamlNoSoportado(f"línea {numero}: continuación sin elemento")
            resto = linea[2:]
        else:
            raise YamlNoSoportado(f"línea {numero}: solo se admiten '- clave: valor' y '  clave: valor'")
        clave, separador, crudo = resto.partition(": ")
        if not separador:
            raise YamlNoSoportado(f"línea {numero}: se esperaba 'clave: valor'")
        if not _CLAVE.match(clave):
            raise YamlNoSoportado(f"línea {numero}: clave fuera del subconjunto: {clave!r}")
        if clave in items[-1]:
            raise YamlNoSoportado(f"línea {numero}: clave repetida: {clave!r}")
        items[-1][clave] = _leer_valor(crudo.strip())
    return items


# --- los cuatro derivados --------------------------------------------------


def _celda(texto: str) -> str:
    return texto.replace("|", "\\|")


def _fecha_legible(entregable: Entregable) -> str:
    f = entregable.fecha_entrega
    if f is None:
        return "sin plazo confirmado"
    sello = "confirmada" if f.confirmada else "sin confirmar"
    return f"{f.fecha.isoformat()} ({sello}; fuente: {f.fuente})"


def curso_md(inventario: Inventario) -> str:
    a = inventario.asignatura
    lineas = [
        f"# {a.codigo} — {a.nombre}",
        "",
        _AVISO,
        "",
        f"- Código: `{a.codigo}`",
        f"- Cuatrimestre: `{a.cuatrimestre}`",
        f"- Prácticas inventariadas: {len(inventario.practicas)}",
        f"- Laboratorios inventariados: {len(inventario.laboratorios)}",
        "",
        "## Documentos",
        "",
    ]
    if not inventario.documentos:
        lineas.append("Sin documentos inventariados.")
    else:
        lineas += [
            "| Título | Origen | Copia local | sha256 |",
            "|---|---|---|---|",
        ]
        for d in inventario.documentos:
            lineas.append(
                f"| {_celda(d.titulo)} | {_celda(d.url)} "
                f"| {_celda(d.ruta_local or '—')} | `{d.sha256 or '—'}` |"
            )
    return "\n".join(lineas) + "\n"


def evaluacion_md(inventario: Inventario) -> str:
    lineas = [
        f"# Evaluación — {inventario.asignatura.nombre}",
        "",
        _AVISO,
        "",
    ]
    if not inventario.notas:
        lineas.append("Sin notas publicadas en Raco.")
    else:
        lineas += ["| Concepto | Valor | Fuente |", "|---|---|---|"]
        for n in inventario.notas:
            lineas.append(f"| {_celda(n.concepto)} | {_celda(n.valor)} | {_celda(n.fuente)} |")
    return "\n".join(lineas) + "\n"


def plazos_yaml(inventario: Inventario) -> str:
    items = [
        {
            "titulo": e.titulo,
            "fecha": e.fecha_entrega.fecha,
            "fuente": e.fecha_entrega.fuente,
            "confirmada": e.fecha_entrega.confirmada,
        }
        for e in inventario.entregables
        if e.fecha_entrega is not None
    ]
    return volcar_yaml(items)


def _bloque_entregables(titulo: str, entregables: tuple[Entregable, ...]) -> list[str]:
    lineas = [f"## {titulo}", ""]
    if not entregables:
        lineas += [f"Sin {titulo.lower()} inventariados.", ""]
        return lineas
    for e in entregables:
        lineas.append(f"- **{e.titulo}** — estado: `{e.estado.value}` · entrega: {_fecha_legible(e)}")
        if e.enunciado_url:
            lineas.append(f"  - Enunciado: {e.enunciado_url}")
        if e.conflicto and e.fechas_alternativas:
            otras = "; ".join(
                f"{f.fecha.isoformat()} (fuente: {f.fuente})" for f in e.fechas_alternativas
            )
            lineas.append(f"  - Conflicto de fechas sin resolver: {otras}")
    lineas.append("")
    return lineas


def proyectos_md(inventario: Inventario) -> str:
    lineas = [f"# Trabajo — {inventario.asignatura.nombre}", "", _AVISO, ""]
    lineas += _bloque_entregables("Prácticas", inventario.practicas)
    lineas += _bloque_entregables("Laboratorios", inventario.laboratorios)
    return "\n".join(lineas).rstrip("\n") + "\n"


def escribir_contexto(
    inventario: Inventario, raiz_upc: Path | str, asignatura: str
) -> tuple[Path, ...]:
    """Regenera los cuatro derivados y crea `notes.md` vacío la primera vez.

    `asignatura` es el nombre del directorio bajo `~/src/upc`, no el código:
    quien llama lo lee del sistema de ficheros, no lo deduce del inventario.
    """
    destino = carpeta.crear_asignatura(Path(raiz_upc).expanduser().resolve(), asignatura)
    derivados = (
        (destino.curso, curso_md(inventario)),
        (destino.evaluacion, evaluacion_md(inventario)),
        (destino.plazos, plazos_yaml(inventario)),
        (destino.proyectos, proyectos_md(inventario)),
    )
    for ruta, texto in derivados:
        ruta.write_text(texto, encoding="utf-8")
    if not destino.notas.exists():
        destino.notas.write_text("", encoding="utf-8")
    return (*(ruta for ruta, _ in derivados), destino.notas)
