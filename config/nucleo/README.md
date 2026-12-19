# config/nucleo: plantillas de una instancia nueva

Lo que `secre setup servicios` (A3) escribe en una máquina limpia (contrato
v1, `docs/onboarding/contrato-v1.md`). Cada plantilla lleva marcadores
`@CLAVE@`; se sustituyen todos (un marcador sin valor es un error) y luego
no puede quedar ninguno (`tests/test_nucleo_plantillas.py`).

| Plantilla | Destino | Modo |
|---|---|---|
| `config.yaml.in` | `@PERFIL@/config.yaml` | 0600 |
| `SOUL.md` | `@PERFIL@/SOUL.md` | 0644 |
| `env.in` | `@PERFIL@/.env` (solo si no existe; si existe, se añaden las claves que falten) | 0600 |
| `webhook_subscriptions.json.in` | `@PERFIL@/webhook_subscriptions.json` (solo si no existe: los secretos no se rehacen) | 0600 |
| `systemd/lasecre-gateway.service.in` | `~/.config/systemd/user/lasecre-gateway.service` | 0644 |
| `systemd/lasecre-enlace.service.in` | `~/.config/systemd/user/lasecre-enlace.service` | 0644 |
| `systemd/lasecre-lector.{service,timer}.in` | `~/.config/systemd/user/lasecre-lector.{service,timer}` | 0644 |
| `systemd/lasecre-noche.{service,timer}.in` | `~/.config/systemd/user/lasecre-noche.{service,timer}` | 0644 |
| `systemd/lasecre-actualizar.{service,timer}.in` | `~/.config/systemd/user/lasecre-actualizar.{service,timer}` | 0644 |

Qué hace cada unidad, con qué orden y a qué hora está en una sola tabla,
`lasecre/unidades.py` (la referencia para traducirlas a launchd);
`tests/test_unidades_nucleo.py` comprueba que las plantillas dicen lo mismo. De
cada unidad con timer se habilita el timer, no el servicio.

Además, fuera de las plantillas: `@PERFIL@/plugins/lasecre` es un
symlink a `@REPO@/plugin/lasecre`, y `@ESTADO@` se crea con 0700.

## Marcadores

| Marcador | Qué es | Ejemplo |
|---|---|---|
| `@REPO@` | Ruta absoluta del checkout de este repo. | `/home/marta/src/secretaria-upc` |
| `@PERFIL@` | Ruta absoluta del perfil de Hermes; es `SECRE_PERFIL`. | `/home/marta/.hermes/profiles/secre` |
| `@ESTADO@` | Raíz de estado (`Rutas().raiz_estado`). | `/home/marta/.local/state/secre` |
| `@PYTHON@` | Python ≥ 3.11 con el que corren el MCP y el enlace (solo biblioteca estándar). | `/usr/bin/python3` |
| `@HERMES_VENV@` | El venv de Hermes Agent (fijado en `802c0e3`); el gateway es `@HERMES_VENV@/bin/python -m hermes_cli.main`. | `/home/marta/.hermes/hermes-agent/venv` |
| `@MODELO_PROVEEDOR@` | Proveedor de Hermes: `custom` o uno suyo (`openai-codex`, `anthropic`, `gemini`, `openrouter`, `deepseek`…). | `anthropic` |
| `@MODELO@` | Id del modelo para ese proveedor. | `claude-sonnet-5-5` |
| `@MODELO_URL@` | Base OpenAI-compatible del proveedor `custom` (con `/v1`). Con otro proveedor no se usa y va vacío. | `http://127.0.0.1:8599/v1` |
| `@MODELO_CLAVE_ENV@` | Nombre de la variable del `.env` con la clave del modelo. Con OAuth (openai-codex), `SECRE_MODELO_CLAVE` y vacía. | `ANTHROPIC_API_KEY` |
| `@DUENO_NOMBRE@` | Cómo se llama el dueño (lo que dice el SOUL). | `Marta` |
| `@ZONA@` | Zona horaria IANA del dueño (`TZ` de los servicios). | `Europe/Madrid` |
| `@PUERTO_ENLACE@` | Puerto local del enlace; es `SECRE_PUERTO_ENLACE`. | `8649` |
| `@SECRETO_CHAT_APP@` | Secreto HMAC de la ruta `chat-app` del webhook (32 bytes, `secrets.token_urlsafe(32)`). Firma también lo que el gateway empuja a `/interno/chat/evento`. | — |
| `@CLAVE_API_SERVER@` | Clave de la API local de Hermes (`api_server`, solo loopback) con la que el enlace pregunta desde la Bandeja. Se genera al instalar (`secrets.token_urlsafe(32)`) y el `.env` no la cambia después. | — |
| `@MODELO_RESPALDO@` | El bloque `fallback_model` de Hermes con `[modelo] respaldo` y `respaldo_proveedor` de `instancia.toml`; sin ellos, un comentario. | `fallback_model:` / `  provider: openrouter` / `  model: …` |
| `@SECRETO_COMPARTIDO@` | Ídem para la ruta `compartido`. | — |
| `@SOUL_MODULOS@` | Lo que aporta al SOUL cada módulo activo (`Modulo.soul`), p. ej. el índice de proyectos y cuándo delegar de `t3`. Sin módulos que aporten, vacío. | — |

El webhook local escucha siempre en `127.0.0.1:8645` (lo espera
`secre-enlace-t3`), y el nombre de la instancia es «La secre» (`[secre].nombre`).

## Búsqueda en internet

El toolset `web` va en los dos canales. `web_search` usa `secre-openai` si hay
proxy de OpenAI con su clave en el `.env` y, si no, DuckDuckGo (`ddgs`, sin
claves; `scripts/instalar.sh` instala el paquete en el venv de Hermes).
`web_extract` descarga la página directamente (`secre-directo`). `secre doctor`
dice cuál usa o qué falta.

## Lo que no está aquí

Nada de la caja del autor: ni CLIProxyAPI, ni STT, ni escritorio, ni T3, ni
WhatsApp, ni Telegram obligatorio. Sin `TELEGRAM_BOT_TOKEN` el plugin mete
el chat de la app por el adapter del webhook (`CHAT_APP_SIN_TELEGRAM`).
