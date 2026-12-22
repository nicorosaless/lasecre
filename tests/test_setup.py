"""`secre setup`: los pasos del contrato v1 §4, con todo lo externo de mentira."""

from __future__ import annotations

import json
import stat
import sys
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path

import pytest
from tests import privado

from lasecre import instancia, modulo, setup

CLAVE_COMPOSIO = "ak_composio_secreta_123"
CLAVE_MODELO = "sk-ant-secreta-456"

STATUS_OK = {
    "BackendState": "Running",
    "Self": {"UserID": 42, "DNSName": "caja.tail1234.ts.net.", "HostName": "caja"},
    "User": {"42": {"ID": 42, "LoginName": "marta@example.com", "DisplayName": "Marta Pérez"}},
}


class Ejecutor:
    """Responde según el principio de la orden y apunta todo lo que se le pide."""

    def __init__(self, respuestas: dict[tuple[str, ...], setup.Resultado] | None = None):
        self.respuestas = dict(respuestas or {})
        self.ordenes: list[list[str]] = []
        self.entornos: list[dict | None] = []

    def __call__(self, orden, entorno=None):
        self.ordenes.append(list(orden))
        self.entornos.append(entorno)
        mejor = None
        for prefijo, resultado in self.respuestas.items():
            if tuple(orden[: len(prefijo)]) == prefijo and (mejor is None or len(prefijo) > len(mejor[0])):
                mejor = (prefijo, resultado)
        return mejor[1] if mejor else setup.Resultado(0, "", "")


@dataclass
class Composio:
    """La API v3.1 de Composio, lo justo: auth configs, cuentas y enlaces."""

    clave: str = CLAVE_COMPOSIO
    conectadas: set = field(default_factory=set)
    configs: list = field(default_factory=list)
    llamadas: list = field(default_factory=list)
    # Lo que contestan los proveedores de modelos: URL → (estado, JSON). Sin entrada, sin red.
    modelos: dict = field(default_factory=dict)
    solo_lee: bool = False      # una clave creada sin marcar «Write All»

    def __call__(self, metodo, url, cabeceras, cuerpo, timeout):
        self.llamadas.append((metodo, url, cabeceras, json.loads(cuerpo) if cuerpo else None))
        if "composio.falso" not in url:
            return self.modelos.get(url, (0, None))
        if cabeceras.get("x-api-key") != self.clave:
            return 401, {"error": {"message": "invalid api key"}}
        ruta = url.split("://", 1)[1].split("/", 1)[1]
        if metodo == "POST" and self.solo_lee:      # como el de verdad: el permiso, antes que el cuerpo
            return 403, {"error": {"slug": "APIKey_InsufficientPermissions", "status": 403}}
        if metodo == "POST" and json.loads(cuerpo) == {}:
            return 400, {"error": {"slug": "HTTP_BadRequest", "status": 400}}
        if metodo == "GET" and ruta.startswith("api/v3.1/auth_configs"):
            items = self.configs
            if "toolkit_slug=" in ruta:
                slug = ruta.split("toolkit_slug=")[1].split("&")[0]
                items = [c for c in items if c["toolkit"]["slug"] == slug]
            return 200, {"items": items}
        if metodo == "POST" and ruta == "api/v3.1/auth_configs":
            datos = json.loads(cuerpo)
            nueva = {"id": f"ac_{datos['toolkit']['slug']}", "toolkit": {"slug": datos["toolkit"]["slug"]},
                     "is_composio_managed": True, "status": "ENABLED"}
            self.configs.append(nueva)
            return 201, {"toolkit": {"slug": datos["toolkit"]["slug"]}, "auth_config": {"id": nueva["id"]}}
        if metodo == "GET" and ruta.startswith("api/v3.1/connected_accounts"):
            return 200, {"items": [{"id": f"ca_{t}", "status": "ACTIVE", "toolkit": {"slug": t}}
                                   for t in sorted(self.conectadas)]}
        if metodo == "POST" and ruta == "api/v3.1/connected_accounts/link":
            datos = json.loads(cuerpo)
            return 201, {"link_token": "lt", "redirect_url": f"https://connect.composio.dev/link/{datos['auth_config_id']}"}
        return 404, None


@dataclass
class Oferta:
    codigo_largo: str
    codigo_corto: str
    caduca: datetime


class Dispositivos:
    def __init__(self, raiz):
        self.raiz = raiz

    def ofrecer(self, nombre=None):
        return Oferta("L" * 43, "ABCD-EFGH", datetime(2026, 12, 10, 12, 10, tzinfo=timezone.utc))

    def lista(self):
        return json.loads((Path(self.raiz) / "disp.json").read_text()) if (Path(self.raiz) / "disp.json").exists() else []


def enlace(url_base, codigo_largo):
    return f"secre://emparejar?u={url_base}&c={codigo_largo}"


@pytest.fixture
def ent(tmp_path):
    home = tmp_path / "home"
    plantillas = tmp_path / "nucleo"
    (plantillas / "systemd").mkdir(parents=True)
    (plantillas / "README.md").write_text("Marcadores: @NADA@\n")
    (plantillas / "config.yaml.in").write_text("model:\n  provider: @MODELO_PROVEEDOR@\n  default: @MODELO@\n"
                                              "  api: @MODELO_URL@\n")
    (plantillas / "SOUL.md").write_text("Eres de @DUENO_NOMBRE@.\n")
    (plantillas / "env.in").write_text("@MODELO_CLAVE_ENV@=\nCOMPOSIO_API_KEY=\nSECRETARIA_RAIZ_ESTADO=@ESTADO@\n")
    (plantillas / "webhook_subscriptions.json.in").write_text('{"chat-app": {"secret": "@SECRETO_CHAT_APP@"}}')
    (plantillas / "systemd" / "lasecre-gateway.service.in").write_text(
        "[Service]\nEnvironment=HERMES_HOME=@PERFIL@\nExecStart=@HERMES_VENV@/bin/python\n")
    (plantillas / "systemd" / "lasecre-enlace.service.in").write_text("[Service]\nExecStart=@PYTHON@ -m x\n")
    for binario in ("python", "hermes"):
        (tmp_path / "venv" / "bin").mkdir(parents=True, exist_ok=True)
        (tmp_path / "venv" / "bin" / binario).write_text("#!/bin/sh\n")
    return setup.Entorno(
        home=home,
        perfil=home / ".hermes" / "profiles" / "secre",
        raiz=home / ".local" / "state" / "secre",
        repo=tmp_path / "repo",
        unidades=home / ".config" / "systemd" / "user",
        plantillas=plantillas,
        hermes_venv=tmp_path / "venv",
        composio_url="https://composio.falso",
        ejecutar=Ejecutor({("tailscale", "status", "--json"): setup.Resultado(0, json.dumps(STATUS_OK), "")}),
        http=Composio(),
        dispositivos=Dispositivos,
        enlace=enlace,
        qr_texto=lambda datos: f"[QR {datos}]",
        lanzar=lambda orden, entorno, log: pytest.fail("no se lanza nada"),
        dormir=lambda s: None,
    )


def env_de(ent) -> dict:
    return setup.leer_env(ent.perfil / ".env")


# --- dueño ---------------------------------------------------------------

def test_dueno_sale_de_tailscale_y_se_guarda(ent):
    r = setup.dueno(ent)
    assert r == {"ok": True, "paso": "dueno", "estado": "hecho", "detalle": "Marta Pérez (marta@example.com)"}
    inst = instancia.leer(ent.raiz)
    assert (inst.dueno_login, inst.dueno_nombre) == ("marta@example.com", "Marta Pérez")


def test_dueno_explicito_no_pregunta_a_tailscale(ent):
    r = setup.dueno(ent, login="ana@example.com")
    assert r["estado"] == "hecho"
    assert instancia.leer(ent.raiz).dueno_login == "ana@example.com"
    assert ent.ejecutar.ordenes == []


def test_dueno_sin_sesion_pide_el_login_con_su_url(ent):
    ent.ejecutar.respuestas[("tailscale", "status", "--json")] = setup.Resultado(
        0, json.dumps({"BackendState": "NeedsLogin", "AuthURL": "https://login.tailscale.com/a/abc"}), "")
    r = setup.dueno(ent)
    assert r["estado"] == "pendiente" and r["ok"] is True
    assert r["accion_humana"]["tipo"] == "enlace"
    assert r["accion_humana"]["url"] == "https://login.tailscale.com/a/abc"
    assert instancia.leer(ent.raiz) is None


def test_dueno_sin_tailscale_da_la_orden(ent):
    ent.ejecutar.respuestas[("tailscale", "status", "--json")] = setup.Resultado(127, "", "no existe")
    r = setup.dueno(ent)
    assert r["estado"] == "pendiente"
    assert r["accion_humana"]["tipo"] == "orden"
    assert "tailscale up" in r["accion_humana"]["orden"]


# --- modelo --------------------------------------------------------------

def test_modelo_con_clave_va_al_env_sin_salir_por_ningun_sitio(ent):
    r = setup.modelo(ent, "anthropic", modelo="claude-opus-5-5", clave=CLAVE_MODELO)
    assert r["estado"] == "hecho"
    assert CLAVE_MODELO not in json.dumps(r)
    assert env_de(ent)["ANTHROPIC_API_KEY"] == CLAVE_MODELO
    assert stat.S_IMODE((ent.perfil / ".env").stat().st_mode) == 0o600
    inst = instancia.leer(ent.raiz)
    assert (inst.modelo_proveedor, inst.modelo) == ("anthropic", "claude-opus-5-5")
    assert CLAVE_MODELO not in instancia.ruta(ent.raiz).read_text()


def test_modelo_con_clave_sin_clave_es_error(ent):
    r = setup.modelo(ent, "deepseek", modelo="deepseek-chat")
    assert r["ok"] is False and r["estado"] == "error"


def test_modelo_desconocido_es_error(ent):
    assert setup.modelo(ent, "inventado", modelo="x", clave="k")["estado"] == "error"


ANTHROPIC = "https://api.anthropic.com/v1/models?limit=1000"


def test_modelos_disponibles_salen_del_proveedor_con_la_clave(ent):
    ent.http.modelos[ANTHROPIC] = (200, {"data": [{"id": "claude-opus-5-5"}, {"id": "claude-haiku-5-5"}]})
    r = setup.modelos_disponibles(ent, "anthropic", clave=CLAVE_MODELO)
    assert r["modelos"] == ["claude-haiku-5-5", "claude-opus-5-5"] and r["clave"] == "valida"
    _, url, cab, _ = ent.http.llamadas[-1]
    assert url == ANTHROPIC and cab["x-api-key"] == CLAVE_MODELO
    assert CLAVE_MODELO not in json.dumps(r)


def test_modelos_disponibles_de_gemini_quitan_el_prefijo_y_los_que_no_generan(ent):
    url = setup.LISTADO_MODELOS["gemini"][0]
    ent.http.modelos[url] = (200, {"models": [
        {"name": "models/gemini-x", "supportedGenerationMethods": ["generateContent"]},
        {"name": "models/embedding-y", "supportedGenerationMethods": ["embedContent"]}]})
    assert setup.modelos_disponibles(ent, "gemini", clave="k")["modelos"] == ["gemini-x"]


def test_modelos_disponibles_sin_listado_no_inventan_nada(ent):
    r = setup.modelos_disponibles(ent, "minimax", clave="k")
    assert r["modelos"] == [] and r["clave"] == "sin_comprobar"
    assert ent.http.llamadas == []


def test_modelos_disponibles_usan_la_clave_guardada(ent):
    setup.poner_env(ent.env, "ANTHROPIC_API_KEY", CLAVE_MODELO)
    ent.http.modelos[ANTHROPIC] = (200, {"data": [{"id": "claude-opus-5-5"}]})
    assert setup.modelos_disponibles(ent, "anthropic")["modelos"] == ["claude-opus-5-5"]


def test_openrouter_comprueba_la_clave_aparte(ent):
    ent.http.modelos[setup.LISTADO_MODELOS["openrouter"][0]] = (200, {"data": [{"id": "a/b"}]})
    ent.http.modelos[setup.COMPROBAR_CLAVE["openrouter"]] = (401, None)
    assert setup.modelos_disponibles(ent, "openrouter", clave="mala")["clave"] == "rechazada"


def test_modelo_con_clave_rechazada_no_se_guarda(ent):
    ent.http.modelos[ANTHROPIC] = (401, {"error": "invalid x-api-key"})
    r = setup.modelo(ent, "anthropic", modelo="claude-opus-5-5", clave="mala")
    assert r["estado"] == "error" and "no acepta" in r["detalle"]
    assert "ANTHROPIC_API_KEY" not in env_de(ent)
    assert instancia.leer(ent.raiz) is None


def test_modelo_que_no_sale_en_la_lista_avisa(ent):
    ent.http.modelos[ANTHROPIC] = (200, {"data": [{"id": "claude-opus-5-5"}]})
    r = setup.modelo(ent, "anthropic", modelo="claude-opus-9", clave=CLAVE_MODELO)
    assert r["estado"] == "hecho" and "no sale en la lista" in r["detalle"]


def test_cambiar_de_modelo_sin_repetir_la_clave(ent):
    assert setup.modelo(ent, "anthropic", modelo="claude-opus-5-5", clave=CLAVE_MODELO)["estado"] == "hecho"
    assert setup.modelo(ent, "anthropic", modelo="claude-haiku-5-5")["estado"] == "hecho"
    assert instancia.leer(ent.raiz).modelo == "claude-haiku-5-5"


def test_modelo_codex_lanza_el_codigo_de_dispositivo(ent, tmp_path):
    lanzadas = []

    def lanzar(orden, entorno, log):
        lanzadas.append((orden, entorno))
        log.write_text("To continue, follow these steps:\n\n  1. Open this URL in your browser:\n"
                       "     \x1b[94mhttps://auth.openai.com/codex/device\x1b[0m\n\n"
                       "  2. Enter this code:\n     \x1b[94mABCD-12345\x1b[0m\n\nWaiting for sign-in...\n")
        return 4242

    ent.lanzar = lanzar
    ent.vivo = lambda pid: pid == 4242
    r = setup.modelo(ent, "openai-codex")
    assert r["estado"] == "pendiente"
    assert r["accion_humana"] == {"tipo": "codigo", "url": "https://auth.openai.com/codex/device",
                                  "codigo": "ABCD-12345", "texto": "Entra con tu cuenta de ChatGPT y escribe el código"}
    orden, entorno = lanzadas[0]
    assert orden == [str(ent.hermes_venv / "bin" / "hermes"), "auth", "add", "openai-codex"]
    assert entorno["HERMES_HOME"] == str(ent.perfil)
    inst = instancia.leer(ent.raiz)
    assert (inst.modelo, inst.razonamiento) == ("gpt-6.2-sol", "low")
    # Repetir no lanza otro login mientras el primero espera.
    assert setup.modelo(ent, "openai-codex")["accion_humana"]["codigo"] == "ABCD-12345"
    assert len(lanzadas) == 1


def test_modelo_codex_sin_codigo_a_tiempo_da_la_orden(ent):
    ent.lanzar = lambda orden, entorno, log: (log.write_text("arrancando\n"), 7)[1]
    ent.vivo = lambda pid: False
    r = setup.modelo(ent, "openai-codex")
    assert r["estado"] == "pendiente"
    assert r["accion_humana"]["tipo"] == "orden"
    orden = r["accion_humana"]["orden"]
    # La ruta entera: `hermes` no está en el PATH tras instalar.sh.
    assert orden == f"HERMES_HOME={ent.perfil} {ent.hermes_venv}/bin/hermes auth add openai-codex"


def test_modelo_codex_ya_conectado_esta_hecho(ent):
    ent.perfil.mkdir(parents=True)
    (ent.perfil / "auth.json").write_text(json.dumps({"providers": {"openai-codex": {"tokens": {}}}}))
    assert setup.modelo(ent, "openai-codex")["estado"] == "hecho"


# --- composio y apps -----------------------------------------------------

def test_composio_valida_y_guarda_la_clave(ent):
    r = setup.composio(ent, CLAVE_COMPOSIO)
    assert r["estado"] == "hecho"
    assert CLAVE_COMPOSIO not in json.dumps(r)
    assert env_de(ent)["COMPOSIO_API_KEY"] == CLAVE_COMPOSIO
    metodo, url, cabeceras, _ = ent.http.llamadas[0]
    assert (metodo, url) == ("GET", "https://composio.falso/api/v3.1/auth_configs?limit=1")


def test_composio_clave_mala_no_se_guarda(ent):
    r = setup.composio(ent, "mala")
    assert r["estado"] == "error"
    assert "COMPOSIO_API_KEY" not in env_de(ent)


def test_composio_clave_que_solo_lee_no_se_guarda_y_dice_que_marcar(ent):
    ent.http.solo_lee = True
    r = setup.composio(ent, CLAVE_COMPOSIO)
    assert r["estado"] == "error" and "Write All" in r["detalle"]
    assert not setup.leer_env(ent.env).get("COMPOSIO_API_KEY")


def test_lanzar_deja_ver_lo_que_imprime_un_programa_que_sigue_esperando(tmp_path):
    """Hermes imprime el código de ChatGPT y espera. Sin terminal, Python lo guardaba en el buffer
    y el código no llegaba nunca a la app."""
    import os
    import signal
    import time

    log = tmp_path / "login.log"
    pid = setup._lanzar([sys.executable, "-c", "import time; print('code: ABCD-EFGHI'); time.sleep(60)"], {}, log)
    try:
        limite = time.monotonic() + 10
        while "ABCD-EFGHI" not in log.read_text() and time.monotonic() < limite:
            time.sleep(0.05)
        assert "ABCD-EFGHI" in log.read_text()
    finally:
        os.kill(pid, signal.SIGKILL)
        os.waitpid(pid, 0)


def test_composio_sin_clave_pide_sacarla(ent):
    r = setup.composio(ent)
    assert r["estado"] == "pendiente"
    assert r["accion_humana"]["tipo"] == "enlace"


def test_apps_conecta_gmail_creando_auth_config_y_enlace(ent):
    setup.composio(ent, CLAVE_COMPOSIO)
    ent.http.conectadas = {"googlecalendar"}
    r = setup.apps(ent, conectar="gmail")
    assert r["estado"] == "pendiente"
    assert r["accion_humana"] == {"tipo": "enlace", "url": "https://connect.composio.dev/link/ac_gmail",
                                  "texto": "Conecta Gmail"}
    assert r["detalle"] == "gmail: sin conectar; googlecalendar: conectado"
    creada = [c for c in ent.http.llamadas if c[0] == "POST" and c[1].endswith("/auth_configs") and c[3]]
    assert creada[0][3] == {"toolkit": {"slug": "gmail"}, "auth_config": {"type": "use_composio_managed_auth"}}
    enlace = [c for c in ent.http.llamadas if c[1].endswith("/connected_accounts/link") and c[3]][0]
    assert enlace[3] == {"auth_config_id": "ac_gmail", "user_id": "default"}
    # La segunda vez reutiliza el auth config.
    setup.apps(ent, conectar="gmail")
    assert len([c for c in ent.http.llamadas if c[0] == "POST" and c[1].endswith("/auth_configs") and c[3]]) == 1


def test_apps_pasa_volver_a_composio_para_volver_a_la_app(ent):
    setup.composio(ent, CLAVE_COMPOSIO)
    ent.http.conectadas = set()
    setup.apps(ent, conectar="gmail", volver="secre://onboarding")
    link = [c for c in ent.http.llamadas if c[1].endswith("/connected_accounts/link")]
    assert link[-1][3]["callback_url"] == "secre://onboarding"


def test_onboarding_enlace_app_lleva_volver_hasta_composio(ent, monkeypatch):
    from lasecre import onboarding

    vistos = []
    monkeypatch.setattr(setup, "apps", lambda e, conectar=None, volver=None, **kw: (
        vistos.append((conectar, volver)), {"estado": "pendiente", "accion_humana": {"url": "https://x"}})[1])
    sondas = onboarding.de_verdad(ent.raiz)
    assert sondas.enlace_app("gmail", "secre://onboarding") == "https://x"
    assert vistos == [("gmail", "secre://onboarding")]


def test_apps_todo_conectado_esta_hecho(ent):
    setup.composio(ent, CLAVE_COMPOSIO)
    ent.http.conectadas = {"gmail", "googlecalendar"}
    r = setup.apps(ent)
    assert r["estado"] == "hecho" and "accion_humana" not in r


def test_apps_sin_clave_esta_pendiente(ent):
    assert setup.apps(ent)["estado"] == "pendiente"


def test_conexiones_apps_para_la_app_sin_claves(ent):
    """Lo que enseña la pestaña Conexiones de una instancia nueva: Gmail y Calendar."""
    setup.composio(ent, CLAVE_COMPOSIO)
    ent.http.conectadas = {"googlecalendar"}
    filas = {f["nombre"]: f for f in setup.conexiones_apps(ent)}
    assert filas["googlecalendar"]["ok"] is True and filas["googlecalendar"]["tipo"] == "composio"
    assert filas["gmail"]["ok"] is False and "secre setup apps --conectar gmail" in filas["gmail"]["accion"]
    assert CLAVE_COMPOSIO not in repr(filas)
    # La app reconecta desde la fila: POST /api/conexiones/<nombre>/conectar.
    assert filas["gmail"]["conectar"] == "gmail" and filas["googlecalendar"]["conectar"] == "googlecalendar"


def test_conexiones_apps_traen_lo_que_pinta_la_app(ent):
    """R8: servicio estable, clase y estado en palabras; solo «Sin conectar» pide algo a la persona."""
    setup.composio(ent, CLAVE_COMPOSIO)
    ent.http.conectadas = {"googlecalendar"}
    filas = {f["nombre"]: f for f in setup.conexiones_apps(ent)}
    cal, gmail = filas["googlecalendar"], filas["gmail"]
    assert (cal["servicio"], gmail["servicio"]) == ("google_calendar", "gmail")
    assert cal["clase"] == gmail["clase"] == "app"
    assert cal["nombre_visible"] == "Google Calendar" and cal["mensaje"] == "Conectada"
    assert cal["necesita_accion"] is False
    assert gmail["mensaje"] == "Sin conectar" and gmail["necesita_accion"] is True


def test_conexiones_apps_sin_clave_no_piden_nada_a_la_persona(ent):
    for f in setup.conexiones_apps(ent):
        assert f["mensaje"] == "Sin configurar todavía" and f["necesita_accion"] is False
        assert f["conectar"] is None


def test_conexiones_apps_sin_clave_dice_que_falta_composio(ent):
    filas = setup.conexiones_apps(ent)
    assert [f["ok"] for f in filas] == [False, False]
    assert all("composio" in f["accion"] for f in filas)


def test_apps_conectar_otra_cosa_es_error(ent):
    setup.composio(ent, CLAVE_COMPOSIO)
    assert setup.apps(ent, conectar="slack")["estado"] == "error"


# --- módulos -------------------------------------------------------------

def test_modulos_activa_y_desactiva(ent):
    ent.modulos_validos = lambda: {"upc", "t3", "upc-raco-atenea"}
    r = setup.modulos(ent, activar=["upc", "upc-raco-atenea"])
    assert r["estado"] == "hecho" and r["activos"] == ["upc", "upc-raco-atenea"]
    r = setup.modulos(ent, desactivar=["upc"])
    assert instancia.leer(ent.raiz).modulos == ("upc-raco-atenea",)


def test_modulos_desconocido_es_error_y_no_cambia_nada(ent):
    ent.modulos_validos = lambda: {"upc"}
    r = setup.modulos(ent, activar=["upc", "inventado"])
    assert r["estado"] == "error" and "inventado" in r["detalle"]
    assert instancia.leer(ent.raiz) is None


@pytest.mark.parametrize("nombre", ["whatsapp", "escritorio"])
def test_modulo_con_riesgo_no_se_activa_sin_aceptarlo(ent, nombre):
    """Plan-nucleo §6.3: salen apagados y con su aviso; activarlos pide un sí explícito."""
    ent.modulos_validos = lambda: {nombre, "tareas"}
    r = setup.modulos(ent, activar=["tareas", nombre])
    assert r["estado"] == "pendiente" and r["accion_humana"]["tipo"] == "riesgo"
    assert r["accion_humana"]["texto"] == modulo.MODULOS[nombre].riesgo
    assert f"--activar {nombre} --acepto-riesgo" in r["accion_humana"]["orden"]
    assert instancia.leer(ent.raiz) is None          # no ha activado nada, tampoco «tareas»
    r = setup.modulos(ent, activar=["tareas", nombre], acepto_riesgo=True)
    assert r["estado"] == "hecho" and instancia.leer(ent.raiz).modulos == ("tareas", nombre)


def test_desactivar_un_modulo_con_riesgo_no_pide_nada(ent):
    ent.modulos_validos = lambda: {"whatsapp"}
    setup.modulos(ent, activar=["whatsapp"], acepto_riesgo=True)
    assert setup.modulos(ent, desactivar=["whatsapp"])["estado"] == "hecho"
    assert instancia.leer(ent.raiz).modulos == ()


def test_una_instancia_nueva_no_trae_whatsapp_ni_escritorio(ent):
    assert setup.modulos(ent)["activos"] == []


def test_modulos_validos_incluye_los_packs_del_catalogo(ent, tmp_path):
    (ent.repo / "packs").mkdir(parents=True)
    (ent.repo / "packs" / "catalogo.json").write_text(json.dumps({"packs": [{"slug": "upc-raco-atenea"}]}))
    assert "upc-raco-atenea" in ent.modulos_validos()


# --- plantillas y .env ----------------------------------------------------

def test_renderizar_falla_si_queda_un_marcador():
    assert setup.renderizar("a=@A@ b=@B@", {"A": "1", "B": "x@y.z"}) == "a=1 b=x@y.z"
    with pytest.raises(setup.PlantillaIncompleta, match="FALTA"):
        setup.renderizar("@A@ @FALTA@", {"A": "1"})


def test_completar_env_no_pisa_lo_que_ya_hay(tmp_path):
    ruta = tmp_path / ".env"
    ruta.write_text("COMPOSIO_API_KEY=mia\n# comentario\n")
    setup.completar_env(ruta, "COMPOSIO_API_KEY=\nNUEVA=1\n")
    texto = ruta.read_text()
    assert "COMPOSIO_API_KEY=mia" in texto and texto.count("COMPOSIO_API_KEY") == 1
    assert "NUEVA=1" in texto and "# comentario" in texto
    assert stat.S_IMODE(ruta.stat().st_mode) == 0o600


def test_poner_env_rechaza_saltos_de_linea(tmp_path):
    with pytest.raises(ValueError):
        setup.poner_env(tmp_path / ".env", "X", "a\nY=b")


# --- servicios -----------------------------------------------------------

def _listo_para_servicios(ent):
    setup.dueno(ent)
    setup.modelo(ent, "anthropic", modelo="claude-opus-5-5", clave=CLAVE_MODELO)


def test_servicios_renderiza_instala_y_publica(ent):
    _listo_para_servicios(ent)
    r = setup.servicios(ent)
    assert r["estado"] == "hecho", r
    assert r["url"] == "https://caja.tail1234.ts.net:8469"
    assert instancia.leer(ent.raiz).url == "https://caja.tail1234.ts.net:8469"
    assert (ent.perfil / "config.yaml").read_text() == (
        "model:\n  provider: anthropic\n  default: claude-opus-5-5\n  api: \n")
    assert stat.S_IMODE((ent.perfil / "config.yaml").stat().st_mode) == 0o600
    assert (ent.perfil / "SOUL.md").read_text() == "Eres de Marta Pérez.\n"
    assert not (ent.perfil / "README.md").exists()
    unidad = ent.unidades / "lasecre-gateway.service"
    assert f"HERMES_HOME={ent.perfil}" in unidad.read_text()
    assert stat.S_IMODE(unidad.stat().st_mode) == 0o644
    env = env_de(ent)
    assert env["ANTHROPIC_API_KEY"] == CLAVE_MODELO and env["SECRETARIA_RAIZ_ESTADO"] == str(ent.raiz)
    assert env["COMPOSIO_API_KEY"] == ""
    secreto = json.loads((ent.perfil / "webhook_subscriptions.json").read_text())["chat-app"]["secret"]
    assert len(secreto) >= 40
    assert stat.S_IMODE(ent.perfil.stat().st_mode) == 0o700
    plugin = ent.perfil / "plugins" / "lasecre"
    assert plugin.is_symlink() and plugin.readlink() == ent.repo / "plugin" / "lasecre"
    ordenes = ent.ejecutar.ordenes
    assert ["systemctl", "--user", "daemon-reload"] in ordenes
    assert ["systemctl", "--user", "enable", "--now", "lasecre-enlace.service", "lasecre-gateway.service"] in ordenes
    assert ["tailscale", "serve", "--bg", "--https=8469", "http://127.0.0.1:8649"] in ordenes


def test_valores_sin_t3_dejan_la_marca_vacia(ent):
    setup.modulos(ent, activar=["tareas"])
    assert setup._valores(ent, instancia.leer(ent.raiz))["SOUL_MODULOS"] == ""


@privado.modulo("lasecre_t3")
def test_valores_con_t3_traen_indice_y_tabla_de_delegar_sin_datos_de_dueno(ent):
    ent.raiz.mkdir(parents=True, exist_ok=True)
    (ent.raiz / "proyectos.toml").write_text(
        '[proyecto.huerto]\nruta = "~/src/huerto"\npara = "La web del huerto comunitario."\n'
        'alias = ["huerta"]\n[proyecto.viejo]\nruta = "~/src/viejo"\npara = "x"\nestado = "archivo"\n')
    setup.dueno(ent)
    setup.modulos(ent, activar=["t3"])
    bloque = setup._valores(ent, instancia.leer(ent.raiz))["SOUL_MODULOS"]
    assert bloque.startswith("## Proyectos y hilos de T3")
    assert "- huerto (huerta): La web del huerto comunitario." in bloque
    assert "sin que Marta Pérez lo pida" in bloque
    assert "| Un hilo |" in bloque and "| Tú |" in bloque and "t3_proyecto(clave)" in bloque
    for de_dueno in ("La persona", "UPC", "~/src/upc", "secre:", "Bark"):
        assert de_dueno not in bloque, de_dueno


@privado.modulo("lasecre_t3")
def test_valores_con_t3_sin_indice_mandan_a_t3_proyectos(ent):
    setup.modulos(ent, activar=["t3"])
    bloque = setup._valores(ent, instancia.leer(ent.raiz))["SOUL_MODULOS"]
    assert "t3_proyectos()" in bloque and "| Un hilo |" in bloque


def test_servicios_se_puede_repetir(ent):
    _listo_para_servicios(ent)
    assert setup.servicios(ent)["estado"] == "hecho"
    webhook = (ent.perfil / "webhook_subscriptions.json").read_text()
    setup.composio(ent, CLAVE_COMPOSIO)
    antes = env_de(ent)
    assert setup.servicios(ent)["estado"] == "hecho"
    assert env_de(ent) == antes and antes["COMPOSIO_API_KEY"] == CLAVE_COMPOSIO
    assert (ent.perfil / "webhook_subscriptions.json").read_text() == webhook


def _con_capa(ent, gancho: str | None, fuera: str | None = None):
    """Una capa de instancia (`config/instancia`) junto a las plantillas del núcleo."""
    (ent.plantillas / "systemd" / "lasecre-noche.service.in").write_text("[Service]\nExecStart=@PYTHON@\n")
    (ent.plantillas / "systemd" / "lasecre-noche.timer.in").write_text("[Timer]\nOnCalendar=daily\n")
    ent.capa = ent.plantillas.parent / "instancia"
    ent.capa.mkdir(parents=True, exist_ok=True)
    if gancho is not None:
        (ent.capa / setup.CAPA_GANCHO).write_text(gancho)
    if fuera is not None:
        (ent.capa / setup.CAPA_FUERA).write_text(fuera)
    llamadas = []

    def ejecutar_capa(orden, entorno=None):
        llamadas.append((list(orden), dict(entorno or {}), (ent.perfil / "config.yaml").exists(),
                         (ent.unidades / "lasecre-gateway.service").exists()))
        return setup.Resultado(1 if "falla" in gancho else 0, "", "algo\nfalla al final")

    ent.ejecutar_capa = ejecutar_capa
    return llamadas


def test_sin_capa_de_instancia_no_se_lanza_nada(ent):
    _listo_para_servicios(ent)
    ent.ejecutar_capa = lambda *a, **k: pytest.fail("sin capa no hay gancho")
    assert setup.servicios(ent)["estado"] == "hecho"


def test_desde_os_pone_la_capa_junto_a_las_plantillas_y_a_mano_no_hay(ent, tmp_path):
    ent_os = setup.Entorno.desde_os({"HOME": str(tmp_path)})
    assert ent_os.capa == ent_os.plantillas.parent / "instancia"
    assert ent.capa is None and setup.nucleo_fuera(ent) == set()


def test_la_capa_se_lanza_tras_el_perfil_y_antes_de_las_unidades(ent):
    _listo_para_servicios(ent)
    llamadas = _con_capa(ent, "#!/bin/sh\n")
    assert setup.servicios(ent)["estado"] == "hecho"
    [(orden, entorno, perfil_escrito, unidades_puestas)] = llamadas
    assert orden == [str(ent.capa / setup.CAPA_GANCHO)]
    assert perfil_escrito and not unidades_puestas
    assert entorno["SECRE_REPO"] == str(ent.repo) and entorno["SECRE_PERFIL"] == str(ent.perfil)
    assert entorno["SECRETARIA_RAIZ_ESTADO"] == str(ent.raiz)
    assert entorno["SECRE_HERMES"] == str(ent.hermes_venv)


def test_la_capa_que_falla_deja_servicios_en_error_sin_instalar_unidades(ent):
    _listo_para_servicios(ent)
    _con_capa(ent, "#!/bin/sh\n# falla\n")
    r = setup.servicios(ent)
    assert r["estado"] == "error" and "capa de la instancia" in r["detalle"] and "falla al final" in r["detalle"]
    assert not (ent.unidades / "lasecre-gateway.service").exists()


def test_la_capa_deja_fuera_unidades_del_nucleo(ent):
    _listo_para_servicios(ent)
    _con_capa(ent, "#!/bin/sh\n", "# la sustituye la instancia\nlasecre-noche\n")
    assert "lasecre-noche.timer" not in setup.unidades_previstas(ent)
    assert setup.servicios(ent)["estado"] == "hecho"
    assert not (ent.unidades / "lasecre-noche.service").exists()
    assert not (ent.unidades / "lasecre-noche.timer").exists()
    habilitar = [o for o in ent.ejecutar.ordenes if o[:4] == ["systemctl", "--user", "enable", "--now"]]
    assert habilitar and all("lasecre-noche.timer" not in o for o in habilitar)


def test_servicios_sin_modelo_ni_dueno_arranca_con_el_recomendado(ent):
    """El instalador arranca la web antes de que la persona elija modelo: sin
    modelo, el perfil sale con el recomendado (gpt-6.2-sol low por ChatGPT)."""
    r = setup.servicios(ent)
    assert r["estado"] == "hecho", r
    assert "provider: openai-codex" in (ent.perfil / "config.yaml").read_text()
    assert "default: gpt-6.2-sol" in (ent.perfil / "config.yaml").read_text()
    assert (ent.unidades / "lasecre-enlace.service").exists()


def test_elegir_modelo_con_servicios_hechos_reescribe_el_perfil_y_reinicia_el_gateway(ent):
    setup.dueno(ent)
    assert setup.servicios(ent)["estado"] == "hecho"
    ent.ejecutar.ordenes.clear()
    r = setup.modelo(ent, "anthropic", modelo="claude-opus-5-5", clave=CLAVE_MODELO)
    assert r["estado"] == "hecho", r
    assert "provider: anthropic" in (ent.perfil / "config.yaml").read_text()
    assert ["systemctl", "--user", "restart", "lasecre-gateway.service"] in ent.ejecutar.ordenes


def test_elegir_modelo_sin_servicios_no_toca_systemd(ent):
    setup.modelo(ent, "anthropic", modelo="claude-opus-5-5", clave=CLAVE_MODELO)
    assert not any("restart" in o for o in ent.ejecutar.ordenes)


def test_servicios_con_systemctl_roto_es_error(ent):
    _listo_para_servicios(ent)
    ent.ejecutar.respuestas[("systemctl", "--user", "enable")] = setup.Resultado(1, "", "Failed to enable")
    r = setup.servicios(ent)
    assert r["estado"] == "error" and "Failed to enable" in r["detalle"]


# --- emparejar y estado --------------------------------------------------

def test_emparejar_da_enlace_codigo_y_qr(ent):
    instancia.cambiar(ent.raiz, url="https://caja.tail1234.ts.net:8469")
    r = setup.emparejar(ent, nombre="iPhone de Marta")
    enlace_ = "secre://emparejar?u=https://caja.tail1234.ts.net:8469&c=" + "L" * 43
    assert r == {"ok": True, "paso": "emparejar", "estado": "hecho", "enlace": enlace_,
                 "codigo_corto": "ABCD-EFGH", "url": "https://caja.tail1234.ts.net:8469",
                 "caduca": "2026-12-10T12:10:00+00:00", "qr": f"[QR {enlace_}]"}


def test_emparejar_sin_url_pide_los_servicios(ent):
    r = setup.emparejar(ent)
    assert r["estado"] == "pendiente" and "secre setup servicios" in r["detalle"]


def test_estado_lista_los_pasos_en_orden_y_no_toca_nada(ent):
    r = setup.estado(ent)
    assert [p["paso"] for p in r["pasos"]] == ["dueno", "modelo", "composio", "apps", "servicios", "emparejar"]
    assert r["listo"] is False
    assert instancia.leer(ent.raiz) is None
    assert not ent.perfil.exists()


def test_estado_listo_cuando_todo_esta_hecho(ent):
    _listo_para_servicios(ent)
    setup.composio(ent, CLAVE_COMPOSIO)
    ent.http.conectadas = {"gmail", "googlecalendar"}
    setup.servicios(ent)
    ent.ejecutar.respuestas[("systemctl", "--user", "is-active")] = setup.Resultado(0, "active\nactive\n", "")
    (ent.raiz / "disp.json").write_text(json.dumps([{"id": "d_1"}]))
    r = setup.estado(ent)
    assert {p["paso"]: p["estado"] for p in r["pasos"]} == dict.fromkeys(
        ["dueno", "modelo", "composio", "apps", "servicios", "emparejar"], "hecho")
    assert r["listo"] is True and r["ok"] is True


def test_entorno_desde_os_lee_las_variables_de_prueba(tmp_path):
    e = setup.Entorno.desde_os({"HOME": str(tmp_path), "SECRE_PERFIL": str(tmp_path / "p" / "secre2"),
                                "SECRE_TAILSCALE": "/x/ts", "SECRE_SYSTEMCTL": "/x/sc",
                                "SECRE_HERMES": "/x/h", "SECRE_COMPOSIO_URL": "http://c:1"})
    assert (e.perfil, e.nombre_perfil) == (tmp_path / "p" / "secre2", "secre2")
    assert e.raiz == tmp_path / ".local" / "state" / "secre2"
    assert (e.tailscale, e.systemctl, e.hermes, e.composio_url) == ("/x/ts", "/x/sc", "/x/h/bin/hermes", "http://c:1")
    assert e.unidades == tmp_path / ".config" / "systemd" / "user"
    d = setup.Entorno.desde_os({"HOME": str(tmp_path)})
    assert d.perfil == tmp_path / ".hermes" / "profiles" / "secre"


def test_entorno_sin_secre_hermes_no_cae_a_un_venv_que_no_existe(tmp_path):
    repo = Path(setup.__file__).resolve().parent.parent
    e = setup.Entorno.desde_os({"HOME": str(tmp_path)})
    assert e.hermes_venv != tmp_path / ".hermes" / "hermes-agent" / "venv"
    assert e.hermes_venv in (Path(sys.prefix).resolve(), Path(sys.prefix), (repo / ".hermes").resolve())


def test_entorno_sin_secre_hermes_usa_el_hermes_de_la_version_instalada(tmp_path):
    version = tmp_path / "versiones" / "v1"
    venv = tmp_path / "hermes" / "abc" / "venv"
    (venv / "bin").mkdir(parents=True)
    for b in ("python", "hermes"):
        (venv / "bin" / b).write_text("")
    version.mkdir(parents=True)
    (version / ".hermes").symlink_to(venv)
    assert setup.hermes_venv_por_defecto(tmp_path, version) == venv.resolve()


def test_elegir_modelo_no_reescribe_el_gateway_a_un_binario_que_no_existe(ent, tmp_path):
    """Regresión del 203/EXEC: el enlace (sin SECRE_HERMES) reescribía la unidad
    del gateway con ExecStart a ~/.hermes/hermes-agent/venv, que no existe."""
    setup.servicios(ent)
    unidad = ent.unidades / "lasecre-gateway.service"
    buena = unidad.read_text()
    assert f"ExecStart={ent.hermes_venv}/bin/python" in buena
    rota = replace(ent, hermes_venv=tmp_path / "no-existe" / "venv")
    r = setup.modelo(rota, "anthropic", modelo="claude-opus-5-5", clave=CLAVE_MODELO)
    assert r["estado"] == "error" and "Hermes" in r["detalle"]
    assert unidad.read_text() == buena
    assert ("systemctl", "--user", "restart", "lasecre-gateway.service") not in map(tuple, ent.ejecutar.ordenes)


def test_servicios_nunca_escribe_un_execstart_inexistente(ent, tmp_path):
    rota = replace(ent, hermes_venv=tmp_path / "no-existe")
    r = setup.servicios(rota)
    assert r["estado"] == "error"
    assert not (ent.unidades / "lasecre-gateway.service").exists()


def test_la_unidad_del_enlace_pasa_secre_hermes():
    texto = (Path(setup.__file__).resolve().parent.parent / "config" / "nucleo" / "systemd"
             / "lasecre-enlace.service.in").read_text()
    assert 'Environment="SECRE_HERMES=@HERMES_VENV@"' in texto


def test_modelo_custom_guarda_la_url_y_la_clave_es_opcional(ent):
    r = setup.modelo(ent, "custom", modelo="falso", api="http://127.0.0.1:8599/v1")
    assert r["estado"] == "hecho"
    inst = instancia.leer(ent.raiz)
    assert (inst.modelo_proveedor, inst.modelo_url) == ("custom", "http://127.0.0.1:8599/v1")
    assert setup.modelo(ent, "custom", modelo="falso")["estado"] == "error"
    setup.modelo(ent, "custom", modelo="falso", api="http://x/v1", clave="k")
    assert env_de(ent)["SECRE_MODELO_CLAVE"] == "k"


def test_las_plantillas_reales_de_config_nucleo_se_rellenan_enteras(ent):
    reales = Path(__file__).resolve().parent.parent / "config" / "nucleo"
    if not reales.is_dir():
        pytest.skip("config/nucleo aún no existe")
    ent.plantillas = reales
    ent.repo = reales.parent.parent
    setup.dueno(ent)
    ent.lanzar = lambda orden, entorno, log: 1
    ent.vivo = lambda pid: False
    setup.modelo(ent, "openai-codex")  # sin login: el modelo ya cuenta para las plantillas
    r = setup.servicios(ent)
    assert r["estado"] == "hecho", r
    for ruta in [*ent.perfil.rglob("*"), *ent.unidades.iterdir()]:
        if ruta.is_file() and not ruta.is_symlink():
            assert not setup._MARCADOR.search(ruta.read_text()), ruta
    assert env_de(ent)["SECRE_MODELO_CLAVE"] == ""


# --- el modelo desde la app (onboarding_api) -----------------------------

def test_la_app_ve_y_cambia_el_modelo_sin_que_salga_la_clave(ent):
    from lasecre import onboarding_api

    def pedir(metodo, ruta, datos=None):
        return onboarding_api.manejar(metodo, ruta, datos or {}, ent.raiz, lambda: None, entorno_de=lambda: ent)

    codigo, r = pedir("GET", "/api/onboarding/modelo")
    assert codigo == 200 and r["estado"] == "pendiente" and "anthropic" in r["proveedores"]
    ent.http.modelos[ANTHROPIC] = (200, {"data": [{"id": "claude-opus-5-5"}]})
    codigo, r = pedir("POST", "/api/onboarding/modelo/lista", {"proveedor": "anthropic", "clave": CLAVE_MODELO})
    assert codigo == 200 and r["modelos"] == ["claude-opus-5-5"]
    codigo, r = pedir("PUT", "/api/onboarding/modelo",
                      {"proveedor": "anthropic", "modelo": "claude-opus-5-5", "clave": CLAVE_MODELO})
    assert codigo == 200 and r["estado"] == "hecho" and CLAVE_MODELO not in json.dumps(r)
    codigo, r = pedir("GET", "/api/onboarding/modelo")
    assert (r["proveedor"], r["modelo"]) == ("anthropic", "claude-opus-5-5") and CLAVE_MODELO not in json.dumps(r)
    assert pedir("PUT", "/api/onboarding/modelo", {"proveedor": 3})[0] == 400


@pytest.mark.parametrize("id_,esperado", [("correo", 200), ("upc%3Araco", 200), ("-malo", 400), ("a" * 50, 400), ("%2E%2E", 400)])
def test_los_ids_de_nodo_son_los_de_la_app(ent, id_, esperado, monkeypatch):
    from lasecre import onboarding, onboarding_api

    monkeypatch.setattr(onboarding, "conectar", lambda raiz, i, sondas, volver: {"ok": True, "id": i})
    codigo, r = onboarding_api.manejar("POST", f"/api/onboarding/nodos/{id_}/conectar", {}, ent.raiz, lambda: None)
    assert codigo == esperado


def test_un_id_de_modulo_con_dos_puntos_llega_sin_escapar(ent, monkeypatch):
    from lasecre import onboarding, onboarding_api

    monkeypatch.setattr(onboarding, "conectar", lambda raiz, i, sondas, volver: {"ok": True, "id": i})
    codigo, r = onboarding_api.manejar("POST", "/api/onboarding/nodos/pack%3Anotion/conectar", {}, ent.raiz,
                                       lambda: None)
    assert codigo == 200 and r["id"] == "pack:notion"
