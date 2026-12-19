"""Los gestos de `cua` en Chrome van en primer plano desde el primer intento.

Benchmark difícil, 2026-11-19: en Chrome sobre el `:0`, un `type_text` o un
`click` en segundo plano (el valor por defecto de cua) no llega a la página;
cua contesta con `escalation.target: foreground` y el modelo lo repite en
primer plano. Eso gastaba una llamada al modelo por gesto y, cuando el primero
sí había entrado, duplicaba el texto («alex.pruebaalex.prueba»). El sondeo
`scripts/bench_dificil/sondeo_cua.py` lo mide.

El plugin engancha `con_primer_plano` como middleware `tool_request` de
Hermes: si el gesto apunta a una ventana de Chrome y no dice cómo entregarse,
se le pone `delivery_mode: foreground`. Un `delivery_mode` explícito se
respeta. Sin Hermes: quién es Chrome lo dice `es_chrome(pid)`.

Dos gestos no entran ni en primer plano (sondeo del 2026-11-19, cua-driver
0.24, `:0` de GDM), y `consejo` los para en `pre_tool_call` con la forma que
sí funciona:

- `type_text`: teclea por XTest y, al devolver el foco, se pierden letras
  («Alex Prueba Martín» llega como «ueba Martn», 3/3) o nada. Pegar
  (`clipboard_write` y Ctrl+V) llegó entero 3/3, tildes incluidas.
- `click` sobre un radio o una casilla: Chrome solo les da la acción
  AT-SPI `check`, cua 0.24 cae al clic de píxel y no los marca (1/9). Un
  `press_key` espacio sobre su `element_token` los marca 3/3.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

PREFIJO = "mcp__cua__"
GESTOS = frozenset({"click", "double_click", "right_click", "type_text", "press_key", "hotkey",
                    "scroll", "drag"})
_NAVEGADORES = frozenset({"chrome", "chromium", "chromium-browse", "google-chrome", "helium"})


def es_chrome(pid: int, proc: Path = Path("/proc")) -> bool:
    """¿El proceso es un Chrome/Chromium? Por su `comm`; si no se puede leer, no."""
    try:
        nombre = (proc / str(int(pid)) / "comm").read_text().strip().lower()
    except (OSError, ValueError):
        return False
    return nombre in _NAVEGADORES


def con_primer_plano(tool_name: str, args, es_chrome: Callable[[int], bool] = es_chrome) -> dict | None:
    """Los argumentos con `delivery_mode: foreground`, o None si no hay que tocarlos."""
    if not (tool_name or "").startswith(PREFIJO) or tool_name[len(PREFIJO):] not in GESTOS:
        return None
    if not isinstance(args, dict) or args.get("delivery_mode"):
        return None
    pid = args.get("pid")
    objetivo = args.get("target")
    if pid is None and isinstance(objetivo, dict):
        pid = objetivo.get("pid")
    try:
        if pid is None or not es_chrome(int(pid)):
            return None
    except (TypeError, ValueError):
        return None
    return {**args, "delivery_mode": "foreground"}


_ACCIONES_DE_CLIC = frozenset({"click", "press", "activate", "doDefault", "jump", "open"})


def consejo(tool_name: str, args, elemento: dict | None,
            es_chrome: Callable[[int], bool] = es_chrome) -> str | None:
    """El motivo para parar un gesto que en Chrome no entra, con la alternativa."""
    if not (tool_name or "").startswith(PREFIJO) or not isinstance(args, dict):
        return None
    pid = args.get("pid")
    if pid is None and isinstance(args.get("target"), dict):
        pid = args["target"].get("pid")
    try:
        if pid is None or not es_chrome(int(pid)):
            return None
    except (TypeError, ValueError):
        return None
    nombre = tool_name[len(PREFIJO):]
    if nombre == "type_text" and str(args.get("text") or ""):
        return ("En Chrome type_text pierde o duplica letras. Pulsa el campo con click y, en la "
                "misma respuesta, clipboard_write(text=…) y press_key(key=\"v\", "
                "modifiers=[\"ctrl\"]); después press_key Return si hace falta. No lo repitas "
                "con type_text.")
    if nombre in ("click", "double_click") and isinstance(elemento, dict):
        acciones = {str(a) for a in elemento.get("actions") or ()}
        if "check" in acciones and not acciones & _ACCIONES_DE_CLIC:
            token = args.get("element_token") or "<element_token>"
            return (f"«{elemento.get('label') or 'ese control'}» es un radio o una casilla y en Chrome "
                    f"el clic no lo marca. Usa press_key(key=\"space\", element_token=\"{token}\").")
    return None
