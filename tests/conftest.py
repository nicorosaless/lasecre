"""Relojes inyectables: el dominio nunca llama a datetime.now() por su cuenta."""
from __future__ import annotations

import socketserver
from collections.abc import Callable
from datetime import datetime, timedelta, timezone

import os

import pytest

# Los alias de las cuentas de Composio (`lasecre.cuentas`) se leen al importar los
# módulos: los tests usan dos, la de por defecto y otra, desde el principio.
os.environ.setdefault("SECRETARIA_CUENTAS", "google,upc")

T0 = datetime(2026, 9, 8, 12, 0, 0, tzinfo=timezone.utc)


class RelojFalso:
    """Reloj manual. `avanzar` mueve el instante; `ahora` lo lee."""

    def __init__(self, inicio: datetime = T0) -> None:
        self._ahora = inicio

    def ahora(self) -> datetime:
        return self._ahora

    def avanzar(self, **kwargs: float) -> datetime:
        self._ahora = self._ahora + timedelta(**kwargs)
        return self._ahora

    def __call__(self) -> datetime:
        return self._ahora


@pytest.fixture
def t0() -> datetime:
    return T0


@pytest.fixture
def reloj() -> RelojFalso:
    return RelojFalso()


@pytest.fixture
def ahora(reloj: RelojFalso) -> Callable[[], datetime]:
    return reloj.ahora



@pytest.fixture
def perfil_seguro(monkeypatch):
    """Un perfil de `web_*` de mentira: la web de citas de un seguro médico, con la
    pestaña propia de la secre, una entrada de `pw`, su carpeta de descargas y
    botones que comprometen a la persona («Solicitar cita», «Aceptar»)."""
    import re

    from lasecre import web

    perfil = web.Perfil("seguro", "secre", hosts=("miseguro.example",), entrada_pw="miseguro",
                        confirma=re.compile(r"confirm|enviar|solicitar|anular|cancelar|borrar|aceptar", re.I),
                        borra=re.compile(r"anular|cancelar|borrar", re.I), carpeta="Documents/salud/miseguro")
    monkeypatch.setattr(web, "PERFILES", (perfil, *web.PERFILES))
    monkeypatch.setitem(web._POR_NOMBRE, perfil.nombre, perfil)
    return perfil


@pytest.fixture(scope="session", autouse=True)
def _entorno_sesion_aislado(tmp_path_factory):
    """Aislamiento de sesión: un único directorio centinela sin crear miles de
    `tmp_path` en disco, cuotas/uso bloqueados una sola vez y `serve_forever`
    con `poll_interval=0.005` para no esperar 0,5 s en cada `shutdown()`."""
    vacio = tmp_path_factory.mktemp("sin-perfil")

    def _sin_cuotas_reales(*_args, **_kwargs):
        raise OSError("en los tests no se leen las cuotas de verdad")

    mp = pytest.MonkeyPatch()
    try:  # privados del autor: el árbol público no los trae
        from lasecre import cuotas, uso_semanal
    except ImportError:
        pass
    else:
        mp.setattr(cuotas, "leer_codex_proxy", _sin_cuotas_reales)
        mp.setattr(cuotas, "leer_respaldo", _sin_cuotas_reales)
        mp.setattr(uso_semanal, "leer_ficheros", _sin_cuotas_reales)
        mp.setattr(uso_semanal, "leer_uso", _sin_cuotas_reales)

    original_serve_forever = socketserver.BaseServer.serve_forever

    def _serve_forever_rapido(self, poll_interval: float = 0.005):
        return original_serve_forever(self, poll_interval=poll_interval)

    mp.setattr(socketserver.BaseServer, "serve_forever", _serve_forever_rapido)

    env_fijos = {
        "SECRETARIA_BARK_ENV": str(vacio / "no-existe-bark.env"),
        "SECRETARIA_AVISOS_REGLAS": str(vacio / "no-existe-reglas.toml"),
        "SECRETARIA_AVISO": "/bin/false",
        "SECRETARIA_HERMES_PYTHON": "/bin/false",
        "SECRETARIA_ENV_PERFIL": str(vacio / "no-existe.env"),
        "SECRETARIA_AVISOS_TOML": str(vacio / "no-existe.toml"),
        "SECRETARIA_T3_CACHES": str(vacio / "sin-caches-t3"),
        "SECRETARIA_SUSCRIPCIONES_TOML": str(vacio / "no-existe-suscripciones.toml"),
        "SECRETARIA_PROYECTOS_TOML": str(vacio / "no-existe-proyectos.toml"),
        "SECRE_CONEXIONES": str(vacio / "no-existe-conexiones.json"),
        "SECRETARIA_COMPOSIO_CONFIG": str(vacio / "sin-composio.json"),
        # La carpeta de la UPC (`lasecre_upc.carpeta`): nunca la de verdad.
        "SECRETARIA_RAIZ_UPC": str(vacio / "upc"),
        # La URL de las páginas de la instancia (en producción, `instancia.url_publica`).
        "SECRETARIA_PAGINAS_URL": "https://caja.ejemplo.ts.net:8469",
    }
    env_borrar = (
        "SECRETARIA_BOT_USUARIO",
        "TELEGRAM_BOT_TOKEN",
        "TELEGRAM_HOME_CHANNEL",
        "HERMES_HOME",
        "SECRETARIA_CUOTAS_ENSAYO",
    )
    for k, v in env_fijos.items():
        mp.setenv(k, v)
    for k in env_borrar:
        mp.delenv(k, raising=False)
    try:
        yield vacio, env_fijos, env_borrar
    finally:
        mp.undo()


@pytest.fixture(autouse=True)
def _sin_bark_ni_bot_reales(_entorno_sesion_aislado):
    """Restaura las variables centinela solo si un test las tocó sin `monkeypatch`."""
    import os

    _vacio, env_fijos, env_borrar = _entorno_sesion_aislado
    yield
    for k, v in env_fijos.items():
        if os.environ.get(k) != v:
            os.environ[k] = v
    for k in env_borrar:
        if k in os.environ:
            del os.environ[k]
