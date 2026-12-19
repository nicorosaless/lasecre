"""«Audita las sesiones»: una foto legible de quién trabaja en la caja.

Dos fuentes, una respuesta:

- **T3**: el runner más reciente de `~/.t3/ssh-launch/` declara la versión
  pineada; la sonda comprueba que `runtime/versions/<v>/t3` existe, corre y
  responde `--version`. El rastro de `t3-guard.log` dice si el guardián tuvo
  que reparar algo.
- **Vigilancias**: los pings de «cuando acabe» que siguen pendientes.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable, Sequence

Corre = Callable[[Sequence[str]], tuple[int, str]]

LINEAS_GUARD = 5


@dataclass(frozen=True, slots=True)
class Auditoria:
    t3: dict
    vigilancias: tuple[dict, ...]


def auditar(
    ahora: datetime,
    corre: Corre | None = None,
    t3_home: Path | None = None,
    vigilancias: tuple = (),
) -> Auditoria:
    return Auditoria(
        t3=_t3(t3_home or (Path.home() / ".t3"), corre),
        vigilancias=tuple(
            {
                "id": v.id,
                "tipo": v.tipo.value,
                "objetivo": v.objetivo,
                "descripcion": v.descripcion,
                "creada_en": v.creada_en.isoformat(),
            }
            for v in vigilancias
        ),
    )


# --- t3 ----------------------------------------------------------------------


def _t3(t3_home: Path, corre: Corre | None) -> dict:
    informe: dict = {"home": str(t3_home)}
    if not t3_home.is_dir():
        informe["estado"] = "ausente"
        return informe

    runners = sorted(
        t3_home.glob("ssh-launch/*/run-t3.sh"),
        key=lambda r: r.stat().st_mtime,
        reverse=True,
    )
    if not runners:
        informe["estado"] = "sin runner"
        return informe
    informe["runner"] = str(runners[0])

    version = _version_pineada(runners[0])
    informe["version"] = version
    if not version:
        informe["estado"] = "sin versión pineada"
        return informe

    binario = t3_home / "runtime" / "versions" / version / "t3"
    informe["binario"] = str(binario)
    if corre is None:
        informe["estado"] = "ejecutable" if binario.is_file() else "ausente"
    else:
        rc, salida = corre((str(binario), "--version"))
        informe["estado"] = "ok" if salida.strip() == f"t3 v{version}" else f"rc={rc}"
        informe["version_reportada"] = salida.strip()

    guard = t3_home / "t3-guard.log"
    if guard.is_file():
        try:
            informe["guard_log"] = guard.read_text().strip().splitlines()[-LINEAS_GUARD:]
        except OSError:
            informe["guard_log"] = []
    return informe


def _version_pineada(runner: Path) -> str:
    try:
        for linea in runner.read_text().splitlines():
            if linea.startswith("T3_ARCHIVE_VERSION="):
                return linea.split("=", 1)[1].strip().strip("'\"")
    except OSError:
        pass
    return ""


def resumen_texto(auditoria: Auditoria, ahora: datetime) -> str:
    """La auditoría en el tamaño de un mensaje de Telegram."""
    t3 = auditoria.t3
    estado = t3.get('estado', '?')
    version = t3.get('version') or 'sin versión'
    lineas = [f"T3 conectado ({version})." if estado == "ok" else f"T3: {estado} ({version})."]
    if auditoria.vigilancias:
        lineas.append("\nVigilando:")
        for v in auditoria.vigilancias:
            que = "proceso" if v['tipo'] == "pid" else v['tipo']
            lineas.append(f"• {v['descripcion'] or 'Sin nota'} ({que} {v['objetivo']})")
    return "\n".join(lineas)
