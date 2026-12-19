"""/modelo: con qué modelo y razonamiento trabaja la secre.

El gateway relee `model.provider`, `model.default` y `agent.reasoning_effort`
de config.yaml en cada turno, así que cambiar esas tres líneas basta: el
siguiente mensaje ya va con el modelo nuevo, sin reiniciar nada.

Las opciones son las medidas en el secrebench (docs/benchmark-secre.md). Haiku
no está: va por la suscripción de Claude y desde Hermes la API cobra uso extra.

El instalador reescribe config.yaml desde la plantilla, así que la elección se
guarda en `<estado>/modelo.json` y el instalador la vuelve a aplicar:

    python3 -m lasecre.modelo aplicar <config.yaml> <dir-estado>

Los crons de agente llevan el modelo fijado: Hermes salta un cron sin fijar si
el modelo global cambió desde que se creó («SKIPPED — global inference config
drifted»). /modelo y el instalador los vuelven a fijar al modelo vigente:

    python3 -m lasecre.modelo fijar-crons <config.yaml> <jobs.json> <hermes> <perfil>

Aquí no hay Hermes: solo texto de configuración, ficheros de estado y, para
fijar los crons, un editor que se inyecta (la CLI de Hermes o su API).
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from lasecre.util.fs import escribir_atomico


@dataclass(frozen=True)
class Eleccion:
    provider: str
    model: str
    effort: str


PRESETS: dict[str, Eleccion] = {
    "sol-low": Eleccion("cliproxy", "gpt-6.2-sol", "low"),
    "sol": Eleccion("cliproxy", "gpt-6.2-sol", "medium"),
    "terra": Eleccion("cliproxy", "gpt-6.1-terra", "medium"),
    "luna": Eleccion("cliproxy", "gpt-6-luna", "high"),
    "luna-medium": Eleccion("cliproxy", "gpt-6-luna", "medium"),
}

# Ventana de contexto de cada modelo, del catálogo de CLIProxyAPI
# (~/.config/cli-proxy-api/catalogo/models.json). config.yaml la repite en
# providers.cliproxy.models y, para el modelo por defecto, en
# model.context_length, que es la que /modelo reescribe.
VENTANAS: dict[str, int] = {
    "gpt-6.2-sol": 500000,
    "gpt-6.1-terra": 500000,
    "gpt-6.1-sol": 272000,
    "gpt-6-luna": 272000,
}

DESCRIPCION = {
    "sol-low": "GPT 6.2 Sol, low. El recomendado: 500k de contexto; sol ya ganaba a terra en el benchmark difícil.",
    "sol": "GPT 6.2 Sol, medium. Más razonamiento, algo más lento.",
    "terra": "GPT 6.1 Terra, medium. Más contexto (500k), pero 9,57 en el benchmark difícil.",
    "luna": "GPT 6 Luna, high. Igual de lento que Sol y falla más, sobre todo en el escritorio.",
    "luna-medium": "GPT 6 Luna, medium. El más rápido, pero se equivoca más (días completos, listas).",
}

# Las claves van a dos espacios bajo su sección; las de dentro de bloques de
# texto (system_prompt) van más indentadas y no casan.
_SECCION = re.compile(r"^(?P<seccion>[a-z_]+):\s*$")
_CLAVE = re.compile(r"^  (?P<clave>[a-z_]+):(?P<valor>.*)$")
_DONDE = {("model", "provider"): "provider", ("model", "default"): "model",
          ("agent", "reasoning_effort"): "effort"}


def _recorrer(texto: str):
    """(índice, sección, clave, valor) de cada clave de primer nivel de sección."""
    seccion = None
    for i, linea in enumerate(texto.splitlines(keepends=True)):
        if m := _SECCION.match(linea.rstrip("\n")):
            seccion = m["seccion"]
        elif not linea.startswith(" ") and linea.strip() and not linea.startswith("#"):
            seccion = None
        elif seccion and (m := _CLAVE.match(linea.rstrip("\n"))):
            yield i, seccion, m["clave"], m["valor"].strip().strip('"')


def actual(texto: str) -> Eleccion:
    valores = {_DONDE[(s, c)]: v for _i, s, c, v in _recorrer(texto) if (s, c) in _DONDE}
    if set(valores) != set(_DONDE.values()):
        raise ValueError(f"config.yaml sin {sorted(set(_DONDE.values()) - set(valores))}")
    return Eleccion(**valores)


def nombre_de(eleccion: Eleccion) -> str | None:
    return next((n for n, p in PRESETS.items() if p == eleccion), None)


def aplicar(texto: str, eleccion: Eleccion) -> str:
    actual(texto)  # falla antes de tocar nada si falta alguna clave
    lineas = texto.splitlines(keepends=True)
    for i, seccion, clave, _valor in list(_recorrer(texto)):
        fin = "\n" if lineas[i].endswith("\n") else ""
        if (seccion, clave) in _DONDE:
            lineas[i] = f"  {clave}: {getattr(eleccion, _DONDE[(seccion, clave)])}{fin}"
        elif (seccion, clave) == ("model", "context_length") and eleccion.model in VENTANAS:
            lineas[i] = f"  {clave}: {VENTANAS[eleccion.model]}{fin}"
    return "".join(lineas)


def guardar(dir_estado: Path, nombre: str) -> None:
    if nombre not in PRESETS:
        raise ValueError(f"modelo desconocido: {nombre}")
    ruta = Path(dir_estado) / "modelo.json"
    escribir_atomico(ruta, json.dumps({"nombre": nombre}), modo=None)


def elegido(dir_estado: Path) -> str | None:
    try:
        nombre = json.loads((Path(dir_estado) / "modelo.json").read_text()).get("nombre")
    except (OSError, ValueError, AttributeError):
        return None
    return nombre if nombre in PRESETS else None


def cambiar(config: Path, dir_estado: Path, nombre: str) -> Eleccion:
    """Aplica el preset a config.yaml (escritura atómica) y lo recuerda."""
    eleccion = PRESETS[nombre]
    nuevo = aplicar(config.read_text(encoding="utf-8"), eleccion)
    temporal = config.with_name(config.name + ".tmp")
    temporal.write_text(nuevo, encoding="utf-8")
    temporal.chmod(config.stat().st_mode & 0o777)
    temporal.replace(config)
    guardar(dir_estado, nombre)
    return eleccion


def fijar_crons(jobs: Path, eleccion: Eleccion,
                editar: Callable[[str, str, str], object]) -> list[str]:
    """Fija proveedor y modelo de `eleccion` en cada cron de agente que no los tenga.

    Lee `jobs.json` del perfil (solo lectura) y llama a `editar(id, proveedor,
    modelo)` por cada uno; los crons sin agente no usan modelo y no se tocan.
    Devuelve los nombres de los que fijó.
    """
    try:
        datos = json.loads(Path(jobs).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    lista = datos.get("jobs", []) if isinstance(datos, dict) else datos
    fijados = []
    for job in lista:
        if job.get("no_agent"):
            continue
        if (job.get("provider"), job.get("model")) == (eleccion.provider, eleccion.model):
            continue
        editar(job["id"], eleccion.provider, eleccion.model)
        fijados.append(job.get("name") or job["id"])
    return fijados


def editor_cli(hermes: str, perfil: str) -> Callable[[str, str, str], object]:
    """Editor de crons con `hermes -p <perfil> cron edit`, que toma el cerrojo de jobs.json."""
    def editar(id_: str, proveedor: str, modelo: str) -> None:
        subprocess.run([hermes, "-p", perfil, "cron", "edit", id_, "--model", modelo,
                        "--provider", proveedor], check=True, capture_output=True,
                       text=True, timeout=60)
    return editar


if __name__ == "__main__":
    if len(sys.argv) == 6 and sys.argv[1] == "fijar-crons":
        config, jobs, hermes, perfil = sys.argv[2:]
        eleccion = actual(Path(config).read_text(encoding="utf-8"))
        nombres = fijar_crons(Path(jobs), eleccion, editor_cli(hermes, perfil))
        print(f"crons fijados a {eleccion.provider}/{eleccion.model}: {', '.join(nombres)}"
              if nombres else f"crons ya en {eleccion.provider}/{eleccion.model}")
        sys.exit(0)
    if len(sys.argv) == 4 and sys.argv[1] == "aplicar":
        config, estado = Path(sys.argv[2]), Path(sys.argv[3])
        if nombre := elegido(estado):
            cambiar(config, estado, nombre)
            print(f"modelo {nombre} aplicado")
        else:
            print("sin modelo elegido: se queda el de la plantilla")
    else:
        print("uso: python3 -m lasecre.modelo aplicar <config.yaml> <dir-estado>\n"
              "     python3 -m lasecre.modelo fijar-crons <config.yaml> <jobs.json> "
              "<hermes> <perfil>", file=sys.stderr)
        sys.exit(2)
