"""Las plantillas de una instancia nueva (`config/nucleo/`).

Se renderizan con todos los marcadores de su README y no puede quedar
ninguno; el config.yaml lleva lo que el plugin y el enlace necesitan, y nada
de la caja de la persona. Sin dependencias: el YAML se mira como texto.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

NUCLEO = Path(__file__).resolve().parent.parent / "config" / "nucleo"
PLANTILLAS = ("config.yaml.in", "SOUL.md", "env.in", "webhook_subscriptions.json.in",
              "systemd/lasecre-gateway.service.in", "systemd/lasecre-enlace.service.in",
              "systemd/lasecre-lector.service.in", "systemd/lasecre-lector.timer.in",
              "systemd/lasecre-noche.service.in", "systemd/lasecre-noche.timer.in")
MARCADOR = re.compile(r"@([A-Z][A-Z0-9_]*)@")
VALORES = {
    "REPO": "/home/marta/src/secretaria-upc",
    "PERFIL": "/home/marta/.hermes/profiles/secre",
    "ESTADO": "/home/marta/.local/state/secre",
    "PYTHON": "/usr/bin/python3",
    "HERMES_VENV": "/home/marta/.hermes/hermes-agent/venv",
    "MODELO_PROVEEDOR": "custom",
    "MODELO": "falso-1",
    "MODELO_URL": "http://127.0.0.1:8599/v1",
    "MODELO_CLAVE_ENV": "SECRE_MODELO_CLAVE",
    "DUENO_NOMBRE": "Marta",
    "ZONA": "Europe/Madrid",
    "PUERTO_ENLACE": "8649",
    "SECRETO_CHAT_APP": "s" * 43,
    "SECRETO_COMPARTIDO": "c" * 43,
    "CLAVE_API_SERVER": "k" * 43,
    "MODELO_RESPALDO": "fallback_model:\n  provider: openrouter\n  model: respaldo-1\n",
    "SOUL_MODULOS": "",
}


def render(texto: str, valores: dict[str, str]) -> str:
    return MARCADOR.sub(lambda m: valores[m.group(1)], texto)


@pytest.fixture(scope="module")
def rendidas() -> dict[str, str]:
    return {nombre: render((NUCLEO / nombre).read_text(encoding="utf-8"), VALORES)
            for nombre in PLANTILLAS}


def test_el_readme_lista_exactamente_los_marcadores_de_las_plantillas():
    usados = set()
    for nombre in PLANTILLAS:
        usados |= set(MARCADOR.findall((NUCLEO / nombre).read_text(encoding="utf-8")))
    tabla = (NUCLEO / "README.md").read_text(encoding="utf-8").split("## Marcadores", 1)[1]
    documentados = set(re.findall(r"^\| `@([A-Z][A-Z0-9_]*)@` \|", tabla, re.M))
    assert usados == documentados == set(VALORES)


def test_no_queda_ningun_marcador(rendidas):
    for nombre, texto in rendidas.items():
        assert not MARCADOR.search(texto), nombre


def _bloque(texto: str, clave: str) -> str:
    """Las líneas de un bloque YAML de primer nivel (`clave:` y su sangría)."""
    lineas = texto.splitlines()
    inicio = lineas.index(f"{clave}:")
    cuerpo = []
    for linea in lineas[inicio + 1:]:
        if linea and not linea.startswith((" ", "#")):
            break
        cuerpo.append(linea)
    return "\n".join(cuerpo)


def test_el_yaml_tiene_lo_que_necesitan_el_plugin_y_el_enlace(rendidas):
    yaml = rendidas["config.yaml.in"]
    assert "\t" not in yaml
    modelo = _bloque(yaml, "model")
    assert "provider: custom" in modelo and "default: falso-1" in modelo
    custom = _bloque(yaml, "providers")
    assert "api: http://127.0.0.1:8599/v1" in custom and "key_env: SECRE_MODELO_CLAVE" in custom
    assert '["lasecre"]' in _bloque(yaml, "plugins")
    mcp = _bloque(yaml, "mcp_servers")
    assert "  secretaria:" in mcp
    assert 'PYTHONPATH: "/home/marta/src/secretaria-upc"' in mcp
    assert 'SECRE_PERFIL: "/home/marta/.hermes/profiles/secre"' in mcp
    assert 'SECRETARIA_RAIZ_ESTADO: "/home/marta/.local/state/secre"' in mcp
    # Hermes no pasa el .env al MCP: la clave de Composio va interpolada.
    assert 'COMPOSIO_API_KEY: "${COMPOSIO_API_KEY}"' in mcp
    # Las ~20 herramientas del núcleo, a la vista (sin tool_search).
    assert 'enabled: "off"' in _bloque(yaml, "tools")
    webhook = _bloque(yaml, "platforms")
    assert "enabled: true" in webhook and "host: 127.0.0.1" in webhook and "port: 8645" in webhook
    assert "secretaria" in _bloque(yaml, "platform_toolsets")
    # Hermes no hace streaming en el webhook por defecto (`_TIER_MINIMAL`): sin
    # esto, la app recibe el `final` sin ningún `delta`.
    display = _bloque(yaml, "display")
    assert "    webhook:\n      streaming: true" in display


def test_el_yaml_busca_en_internet_sin_claves(rendidas):
    """`web` en los dos canales. Búsqueda: `secre-openai` si hay proxy de
    OpenAI con su clave y, si no, Hermes cae a `web.backend` (`secre-local`:
    SearXNG o DuckDuckGo, sin claves ni nube; `tools/web_tools.py:
    _get_capability_backend`). Extraer, también por `secre-local`."""
    yaml = rendidas["config.yaml.in"]
    for canal in ("webhook", "telegram"):
        linea = next(x for x in _bloque(yaml, "platform_toolsets").splitlines()
                     if x.strip().startswith(canal + ":"))
        assert "web" in [t.strip() for t in linea.split("[", 1)[1].rstrip("]").split(",")], canal
    web = _bloque(yaml, "web")
    assert "  search_backend: secre-openai" in web
    assert "  backend: secre-local" in web
    assert "  extract_backend: secre-local" in web
    # t3_proyecto lee el índice de la instancia, no el de otra persona.
    assert 'SECRETARIA_PROYECTOS_TOML: "/home/marta/.local/state/secre/proyectos.toml"' \
        in _bloque(yaml, "mcp_servers")


def test_el_soul_dice_cuando_buscar_en_internet_y_citar(rendidas):
    alma = " ".join(rendidas["SOUL.md"].split())
    assert "`web_search`" in alma and "`web_extract`" in alma and "fuente" in alma


def test_sin_t3_la_marca_del_soul_queda_vacia(rendidas):
    plantilla = (NUCLEO / "SOUL.md").read_text(encoding="utf-8")
    assert "@SOUL_MODULOS@" in plantilla
    assert "Proyectos y hilos" not in rendidas["SOUL.md"] and "lanzar_hilo" not in rendidas["SOUL.md"]


def test_la_ruta_chat_app_lleva_su_secreto(rendidas):
    rutas = json.loads(rendidas["webhook_subscriptions.json.in"])
    assert rutas["chat-app"]["secret"] == "s" * 43
    assert rutas["chat-app"]["prompt"] == "chat-app {seq}"
    assert rutas["compartido"]["secret"] == "c" * 43


def test_el_env_no_trae_valores_de_claves(rendidas):
    env = dict(linea.split("=", 1) for linea in rendidas["env.in"].splitlines()
               if linea and not linea.startswith("#"))
    for clave in ("SECRE_MODELO_CLAVE", "COMPOSIO_API_KEY", "TELEGRAM_BOT_TOKEN"):
        assert env[clave] == ""
    assert env["SECRE_PERFIL"] == VALORES["PERFIL"]
    assert env["SECRETARIA_PUENTE_APP"] == "http://127.0.0.1:8649"


def test_las_unidades_llevan_perfil_puerto_y_tope_de_memoria(rendidas):
    gateway = rendidas["systemd/lasecre-gateway.service.in"]
    assert "HERMES_HOME=/home/marta/.hermes/profiles/secre" in gateway
    assert "-m hermes_cli.main gateway run" in gateway
    enlace = rendidas["systemd/lasecre-enlace.service.in"]
    assert "ExecStart=/usr/bin/python3 /home/marta/src/secretaria-upc/scripts/secre-enlace-t3" \
        in enlace
    assert "SECRE_PERFIL=/home/marta/.hermes/profiles/secre" in enlace
    assert "SECRE_PUERTO_ENLACE=8649" in enlace
    for unidad in (gateway, enlace):
        assert re.search(r"^MemoryMax=\d+[MG]$", unidad, re.M)


@pytest.mark.parametrize("prohibido", ["nicolas", "Nico", "UPC", "Racó", "cliproxy", "8317",
                                       "ubuntu-devbox", "nano", "cua", "whatsapp", "t3"])
def test_nada_de_la_caja_de_dueno(rendidas, prohibido):
    for nombre, texto in rendidas.items():
        # El repo, el plugin y el enlace se llaman así; no son de la instancia.
        texto = texto.replace("secretaria-upc", "").replace("secre-enlace-t3", "")
        assert not re.search(rf"\b{re.escape(prohibido)}\b", texto, re.I), (nombre, prohibido)


def test_la_api_de_hermes_va_solo_en_loopback_sin_herramientas_y_con_respaldo(rendidas):
    """Triggers v1 (paso 3): preguntar desde la Bandeja va por el `api_server`."""
    yaml = rendidas["config.yaml.in"]
    bloque = yaml[yaml.index("  api_server:\n    enabled"):]
    assert "host: 127.0.0.1" in bloque.split("\n\n")[0]
    assert "  api_server: [no_mcp]" in yaml
    assert "fallback_model:\n  provider: openrouter\n  model: respaldo-1" in yaml
    env = dict(linea.split("=", 1) for linea in rendidas["env.in"].splitlines()
               if linea and not linea.startswith("#"))
    assert env["API_SERVER_KEY"] == "k" * 43

