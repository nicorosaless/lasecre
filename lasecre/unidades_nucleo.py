"""Las unidades del núcleo (la referencia; los gestores están en `lasecre/unidades.py`): qué corre, con qué orden y cuándo, en una sola tabla.

En Linux son las plantillas de `config/nucleo/systemd/` (`<nombre>.service.in` y, si tiene
horario, `<nombre>.timer.in`), que instala `secre setup servicios`. La tabla es la
referencia para traducirlas a otro gestor (launchd en macOS): `orden` es el `ExecStart`
literal, con los mismos marcadores `@…@` de `config/nucleo/README.md`, y `horario` es el
del timer. `tests/test_unidades_nucleo.py` comprueba que tabla y plantillas dicen lo mismo.

- `servicio`: siempre en marcha; se reinicia si se cae.
- `periodica`: una pasada y sale (`oneshot`). Con `cada_s`, la primera a los `primera_s` de
  arrancar y después cada `cada_s` desde que acabó la anterior; con `a_las`, cada día a esa
  hora local, más hasta `al_azar_s` al azar, y al encender si se perdió (`Persistent`).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import time

from lasecre import consolidacion


@dataclass(frozen=True)
class Horario:
    cada_s: int | None = None
    primera_s: int = 60
    a_las: time | None = None
    al_azar_s: int = 0


@dataclass(frozen=True)
class Unidad:
    nombre: str
    tipo: str                    # servicio | periodica
    orden: tuple[str, ...]
    descripcion: str
    horario: Horario | None = None


_CLI = ("@PYTHON@", "-m", "lasecre.cli")

UNIDADES: tuple[Unidad, ...] = (
    Unidad("lasecre-gateway", "servicio", ("@HERMES_VENV@/bin/python", "-m", "hermes_cli.main", "gateway", "run"),
           "El gateway de Hermes del perfil: el chat y los turnos de la secre."),
    Unidad("lasecre-enlace", "servicio", ("@PYTHON@", "@REPO@/scripts/secre-enlace-t3"),
           "El enlace de la app: emparejar, chat, Bandeja, Plazos y la web de bienvenida."),
    Unidad("lasecre-lector", "periodica", _CLI + ("lector",),
           "Lee el correo y el calendario conectados: Plazos, Bandeja y «Esta semana» (lasecre/lector.py).",
           Horario(cada_s=20 * 60, primera_s=60)),
    Unidad("lasecre-noche", "periodica", _CLI + ("noche",),
           "Consolida la memoria del día con el modelo de la instancia (lasecre/noche.py).",
           Horario(a_las=consolidacion.HORA_SUENO)),
    Unidad("lasecre-actualizar", "periodica", _CLI + ("actualizar", "--noche"),
           "Busca e instala la versión nueva del canal, a prueba y con vuelta atrás.",
           Horario(a_las=time(4, 30), al_azar_s=45 * 60)),
)

LECTOR = "lasecre-lector.service"


def a_habilitar() -> list[str]:
    """Lo que se habilita y arranca: cada servicio y, de cada periódica, su timer."""
    return [f"{u.nombre}.{'timer' if u.horario else 'service'}" for u in UNIDADES]


__all__ = ["Horario", "LECTOR", "UNIDADES", "Unidad", "a_habilitar"]
