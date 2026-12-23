"""Conexiones v2 en el enlace: «Probar ahora», catálogo para añadir, enlace de
Composio (instancia nueva y la caja de antes) y «Tu ordenador» en /api/instancia.
Composio y Tailscale de mentira; sin red."""
from __future__ import annotations

import json

import pytest
from tests import privado

from lasecre import conectar, conexiones, maquina
from lasecre.composio import ClienteHTTP

from tests.test_enlace_chat import CALENDAR_410, SIN_AUTH, caja, pedir  # noqa: F401 — fixture

URL = "https://connect.composio.dev/link/lk_SECRETO123"


class ComposioCLIFalso:
    """Lo que usa `conectar.enlace_legado_cuenta` de `ClienteHTTP`."""

    timeout_s = 5.0
    _es = staticmethod(ClienteHTTP._es)

    def __init__(self, cuentas, configs=()):
        self.cuentas, self.configs, self.llamadas = cuentas, list(configs), []

    def _leer_cuentas(self, timeout):
        return self.cuentas

    def _usuario(self, timeout):
        return "consumer-1"

    def _peticion(self, metodo, ruta, cuerpo=None, **kw):
        self.llamadas.append((metodo, ruta, cuerpo, kw.get("repetible", True)))
        if ruta.startswith("/api/v3.1/auth_configs"):
            return 200, {"items": self.configs}, b""
        return 201, {"redirect_url": URL, "connected_account_id": "ca_nueva"}, b""


def _cuenta(toolkit, alias, id_, status="ACTIVE", config="ac_gmail"):
    return {"id": id_, "alias": alias, "status": status, "user_id": "consumer-1",
            "toolkit": {"slug": toolkit}, "auth_config": {"id": config}}


class _Modulo:
    """Los globales del enlace cargado por la fixture (no está en `sys.modules`)."""

    def __init__(self, caja, monkeypatch):
        object.__setattr__(self, "_g", caja.puente.__mro__[1].do_GET.__globals__)
        object.__setattr__(self, "_mp", monkeypatch)

    def __getattr__(self, nombre):
        return self._g[nombre]

    def poner(self, nombre, valor):
        self._mp.setitem(self._g, nombre, valor)


GMAILS = [_cuenta("gmail", "google", "ca_g"), _cuenta("gmail", "upc", "ca_u", status="EXPIRED")]


# --- probar ahora -------------------------------------------------------------------------


def test_probar_lanza_la_sonda_y_devuelve_la_fila_nueva(caja, monkeypatch):
    modulo = _Modulo(caja, monkeypatch)
    sondadas = []

    def sondear(nombre):
        sondadas.append(nombre)
        conexiones.anotar(nombre, True, sonda=True)

    modulo.poner("sondear_una", sondear)
    conexiones.anotar("telegram", False, "HTTP 502 Bad Gateway")
    codigo, cuerpo, _ = pedir(caja, "POST", "/api/conexiones/telegram/probar")
    assert codigo == 200 and sondadas == ["telegram"]
    assert cuerpo["conexion"]["ok"] is True and cuerpo["conexion"]["mensaje"] == "Conectada"
    assert pedir(caja, "POST", "/api/conexiones/no_existe/probar")[0] == 404
    assert pedir(caja, "POST", "/api/conexiones/raco_web/probar")[0] == 409
    assert sondadas == ["telegram"]


@pytest.mark.parametrize("cabeceras", SIN_AUTH)
def test_probar_conectar_y_disponibles_piden_las_dos_llaves(caja, cabeceras):
    assert pedir(caja, "POST", "/api/conexiones/telegram/probar", None, cabeceras)[0] == 403
    assert pedir(caja, "POST", "/api/conexiones/gmail/conectar", {}, cabeceras)[0] == 403
    assert pedir(caja, "GET", "/api/conexiones/disponibles", None, cabeceras)[0] == 403


# --- catálogo -----------------------------------------------------------------------------


@privado.modulo("lasecre_t3")
def test_disponibles_dice_que_hay_y_que_se_conecta_desde_la_app(caja, monkeypatch):
    _Modulo(caja, monkeypatch).poner("_composio_legado", lambda: ComposioCLIFalso(GMAILS))
    conexiones.anotar("gmail_google", True)
    conexiones.anotar("calendar", False, CALENDAR_410)
    codigo, cuerpo, _ = pedir(caja, "GET", "/api/conexiones/disponibles")
    assert codigo == 200
    por = {d["id"]: d for d in cuerpo["disponibles"]}
    assert por["gmail"]["conectada"] is True and por["gmail"]["desde_la_app"] is True  # otra cuenta
    assert por["googlecalendar"]["conectada"] is False and por["googlecalendar"]["desde_la_app"] is True
    assert por["todoist"]["servicio"] == "todoist" and por["todoist"]["para"]
    assert por["whatsapp"]["desde_la_app"] is False and "QR" in por["whatsapp"]["como"]
    assert {"telegram", "raco", "t3", "ordenador"} <= set(por)


def test_sin_composio_nada_se_conecta_desde_la_app():
    lista = conectar.disponibles([], desde_la_app=False)
    assert not any(d["desde_la_app"] for d in lista)
    assert all(d["como"] for d in lista)


# --- conectar: la caja de antes -----------------------------------------------------------


def _legado(caja, monkeypatch, cliente):
    _Modulo(caja, monkeypatch).poner("_composio_legado", lambda: cliente)


def test_volver_a_conectar_en_legado_refresca_la_misma_cuenta(caja, monkeypatch, capfd):
    cliente = ComposioCLIFalso(GMAILS)
    _legado(caja, monkeypatch, cliente)
    codigo, cuerpo, _ = pedir(caja, "POST", "/api/conexiones/gmail_upc/conectar", {"volver": "secre://conexiones"})
    assert codigo == 200 and cuerpo == {"ok": True, "url": URL, "cuenta": "ca_u"}
    (metodo, ruta, enviado, repetible), = cliente.llamadas
    assert (metodo, ruta) == ("POST", "/api/v3.1/connected_accounts/ca_u/refresh")
    assert enviado == {"redirect_url": "secre://conexiones"} and repetible is False
    assert URL not in capfd.readouterr().err


def test_una_cuenta_nueva_en_legado_usa_el_auth_config_de_las_que_ya_hay(caja, monkeypatch, capfd):
    cliente = ComposioCLIFalso(GMAILS)
    _legado(caja, monkeypatch, cliente)
    codigo, cuerpo, _ = pedir(caja, "POST", "/api/conexiones/gmail/conectar", {})
    assert codigo == 200 and cuerpo["url"] == URL
    (metodo, ruta, enviado, repetible), = cliente.llamadas
    assert ruta == "/api/v3.1/connected_accounts/link" and repetible is False
    assert enviado == {"auth_config_id": "ac_gmail", "user_id": "consumer-1"}
    err = capfd.readouterr().err
    assert URL not in err and "ac_gmail" not in err


def test_sin_cuentas_del_toolkit_usa_el_auth_config_gestionado_y_si_no_hay_es_409(caja, monkeypatch):
    cliente = ComposioCLIFalso(GMAILS, configs=[{"id": "ac_todo", "status": "ENABLED"}])
    _legado(caja, monkeypatch, cliente)
    codigo, cuerpo, _ = pedir(caja, "POST", "/api/conexiones/todoist/conectar", {})
    assert codigo == 200
    assert cliente.llamadas[-1][2] == {"auth_config_id": "ac_todo", "user_id": "consumer-1"}
    _legado(caja, monkeypatch, ComposioCLIFalso([]))
    codigo, cuerpo, _ = pedir(caja, "POST", "/api/conexiones/todoist/conectar", {})
    assert codigo == 409 and "desde tu ordenador" in cuerpo["error"]


def test_legado_sin_cli_de_composio_es_409(caja, monkeypatch):
    _legado(caja, monkeypatch, None)
    codigo, cuerpo, _ = pedir(caja, "POST", "/api/conexiones/calendar/conectar", {})
    assert codigo == 409 and cuerpo["error"] == "Composio no está configurado en tu ordenador"


@pytest.mark.parametrize("cuerpo, codigo", [
    ({"volver": "https://malo.example/robar"}, 400),
    ({"volver": "javascript:alert(1)"}, 400),
])
def test_volver_solo_a_la_app(caja, monkeypatch, cuerpo, codigo):
    _legado(caja, monkeypatch, ComposioCLIFalso(GMAILS))
    assert pedir(caja, "POST", "/api/conexiones/gmail/conectar", cuerpo)[0] == codigo


def test_conectar_algo_que_no_es_de_composio_es_404(caja):
    assert pedir(caja, "POST", "/api/conexiones/whatsapp/conectar", {})[0] == 404


# --- conectar: instancia nueva ------------------------------------------------------------


def test_en_una_instancia_nueva_usa_la_clave_del_perfil_y_vacia_la_cache(caja, monkeypatch):
    from lasecre import instancia, setup

    modulo = _Modulo(caja, monkeypatch)
    monkeypatch.setattr(instancia, "leer", lambda raiz: object())
    monkeypatch.setattr(setup, "leer_env", lambda env: {"COMPOSIO_API_KEY": "ak_x"})
    pedidos = []

    def enlace(ent, clave, app, volver=None):
        pedidos.append((clave, app, volver))
        return URL

    monkeypatch.setattr(setup, "_enlace_conexion", enlace)
    modulo._CACHE_APPS.update(en=0, filas=[])
    codigo, cuerpo, _ = pedir(caja, "POST", "/api/conexiones/googlecalendar/conectar",
                              {"volver": "exp://100.1.2.3:8085/--/conexiones"})
    assert codigo == 200 and cuerpo["url"] == URL
    assert pedidos == [("ak_x", "googlecalendar", "exp://100.1.2.3:8085/--/conexiones")]
    assert modulo._CACHE_APPS == {}


# --- tu ordenador ---------------------------------------------------------------------------


ESTADO_TS = {"BackendState": "Running",
             "Self": {"DNSName": "marta-portatil.tail1234.ts.net.", "HostName": "caja-de-casa", "UserID": 7,
                      "TailscaleIPs": ["fd7a:115c::1", "100.64.0.26"], "Online": True},
             "User": {"7": {"LoginName": "marta@example.com", "DisplayName": "Marta Vidal"}}}


def test_la_maquina_sale_de_tailscale_uptime_y_git(tmp_path):
    maquina.vaciar_cache()
    ordenes = []

    def ejecutar(orden):
        ordenes.append(orden)
        return json.dumps(ESTADO_TS) if "status" in orden else "1a1e967\n"

    datos = maquina.datos_maquina(tmp_path, "0.9.0", ejecutar=ejecutar, leer_uptime=lambda: "3600.5 100.0",
                                  reloj=lambda: 1000.0)
    assert datos["nombre"] == "marta-portatil" and datos["tailscale"] == {"conectado": True, "ip": "100.64.0.26"}
    assert datos["commit"] == "1a1e967" and datos["version"] == "0.9.0" and datos["dueno"] == "Marta Vidal"
    assert datos["encendido_desde"].endswith("+00:00")
    # caché de 60 s: no vuelve a preguntar
    maquina.datos_maquina(tmp_path, "0.9.0", ejecutar=ejecutar, reloj=lambda: 1030.0)
    assert len(ordenes) == 2
    maquina.vaciar_cache()


def test_sin_tailscale_la_maquina_sale_igual_y_desconectada(tmp_path):
    maquina.vaciar_cache()
    datos = maquina.datos_maquina(tmp_path, "0.9.0", ejecutar=lambda orden: None, leer_uptime=lambda: "x",
                                  reloj=lambda: 5.0)
    assert datos["tailscale"] == {"conectado": False, "ip": None} and datos["nombre"]
    assert datos["encendido_desde"] is None and datos["commit"] is None
    maquina.vaciar_cache()


def test_instancia_legada_trae_la_maquina_y_el_dueno_de_tailscale(caja, monkeypatch, tmp_path):
    falso = tmp_path / "tailscale"
    falso.write_text(f"#!/bin/sh\ncat <<'X'\n{json.dumps(ESTADO_TS)}\nX\n", encoding="utf-8")
    falso.chmod(0o755)
    monkeypatch.setenv("SECRE_TAILSCALE", str(falso))
    maquina.vaciar_cache()
    codigo, datos, _ = pedir(caja, "GET", "/api/instancia", None, {"Authorization": f"Bearer {caja.token}"})
    maquina.vaciar_cache()
    assert codigo == 200 and datos["legado"] is True
    assert datos["dueno"] == "Marta Vidal"
    assert datos["maquina"]["nombre"] == "marta-portatil" and datos["maquina"]["tailscale"]["conectado"] is True
    assert datos["maquina"]["version"] == datos["version"]


# --- P4: estado vivo de Composio, catálogo entero y la vuelta del permiso -------------------


class ComposioVivo(ComposioCLIFalso):
    """Composio con catálogo y cuentas que cambian entre lecturas (INITIATED → ACTIVE)."""

    def __init__(self, cuentas, toolkits=(), configs=()):
        super().__init__(cuentas, configs)
        self.toolkits = list(toolkits)
        self.lecturas = []

    def _leer_cuentas(self, timeout):
        if self.lecturas:
            self.cuentas = self.lecturas.pop(0)
        return self.cuentas

    def _peticion(self, metodo, ruta, cuerpo=None, **kw):
        if ruta.startswith("/api/v3/toolkits"):
            self.llamadas.append((metodo, ruta, cuerpo, kw.get("repetible", True)))
            return 200, {"items": self.toolkits, "next_cursor": None}, b""
        if ruta == "/api/v3/auth_configs":
            self.llamadas.append((metodo, ruta, cuerpo, kw.get("repetible", True)))
            return 201, {"auth_config": {"id": "ac_nuevo"}}, b""
        return super()._peticion(metodo, ruta, cuerpo, **kw)


def _tk(slug, nombre, esquemas=("OAUTH2",), gestionados=("OAUTH2",), url=""):
    return {"slug": slug, "name": nombre, "auth_schemes": list(esquemas),
            "composio_managed_auth_schemes": list(gestionados),
            "meta": {"logo": f"https://logos.composio.dev/api/{slug}", "app_url": url,
                     "categories": [{"name": "productivity"}]}}


TOOLKITS = [_tk("gmail", "Gmail"), _tk("googlecalendar", "Google Calendar"), _tk("todoist", "Todoist"),
            _tk("notion", "Notion", url="https://www.notion.so"), _tk("github", "GitHub"),
            _tk("elevenlabs", "ElevenLabs", ("API_KEY",), ())]
CALENDARIOS = [_cuenta("googlecalendar", "google", "ca_cal", config="ac_cal")]


def _vivo(caja, monkeypatch, cuentas, toolkits=TOOLKITS, configs=()):
    modulo = _Modulo(caja, monkeypatch)
    cliente = ComposioVivo(cuentas, toolkits, configs)
    modulo.poner("_composio_legado", lambda: cliente)
    modulo.poner("_en_fondo", lambda tarea: tarea())  # el catálogo, sin hilos en los tests
    modulo.poner("sondear_una", lambda nombre: None)  # sin sondas reales contra Composio
    modulo._CACHE_CUENTAS.clear()
    return modulo, cliente


@privado.modulo("lasecre_t3")
def test_calendar_con_el_cursor_viejo_sale_conectada_porque_composio_la_tiene_activa(caja, monkeypatch):
    """El síntoma de la build 202612110004: Calendar salía «Conectar» con la cuenta conectada."""
    _vivo(caja, monkeypatch, GMAILS + CALENDARIOS + [_cuenta("todoist", "personal", "ca_t", config="ac_t")])
    conexiones.anotar("calendar", False, CALENDAR_410)
    codigo, cuerpo, _ = pedir(caja, "GET", "/api/conexiones/disponibles")
    assert codigo == 200
    por = {d["id"]: d for d in cuerpo["disponibles"]}
    assert por["googlecalendar"]["conectada"] is True and por["googlecalendar"]["cuentas"] == 1
    # Todoist conectada sigue siendo de las que se conectan desde la app, no «en tu ordenador»
    assert por["todoist"]["conectada"] is True and por["todoist"]["desde_la_app"] is True
    assert por["notion"]["conectada"] is False and por["notion"]["desde_la_app"] is True
    assert por["notion"]["logo"] == "https://logos.composio.dev/api/notion"
    assert por["elevenlabs"]["auth"] == "clave" and por["elevenlabs"]["desde_la_app"] is False
    assert {"raco", "atenea", "whatsapp", "t3", "ordenador"} <= set(por)
    assert "mcp" not in por


def test_disponibles_busca_y_pagina(caja, monkeypatch):
    _vivo(caja, monkeypatch, GMAILS)
    codigo, cuerpo, _ = pedir(caja, "GET", "/api/conexiones/disponibles?q=noti")
    assert codigo == 200 and [d["id"] for d in cuerpo["disponibles"]] == ["notion"]
    codigo, cuerpo, _ = pedir(caja, "GET", "/api/conexiones/disponibles?por_pagina=2&pagina=1")
    assert len(cuerpo["disponibles"]) == 2 and cuerpo["siguiente"] == 2 and cuerpo["total"] > 2


def test_el_catalogo_se_baja_una_vez_y_queda_en_disco(caja, monkeypatch, tmp_path):
    _, cliente = _vivo(caja, monkeypatch, GMAILS)
    pedir(caja, "GET", "/api/conexiones/disponibles")
    pedir(caja, "GET", "/api/conexiones/disponibles?q=git")
    assert sum(1 for ll in cliente.llamadas if ll[1].startswith("/api/v3/toolkits")) == 1
    assert (tmp_path / "composio-toolkits.json").exists()


def test_sugeridas_salen_del_correo_indexado(caja, monkeypatch, tmp_path):
    from datetime import datetime, timedelta, timezone

    _vivo(caja, monkeypatch, GMAILS)
    ahora = datetime.now(timezone.utc)
    hilos = {str(i): {"de": "Notion <notify@mail.notion.so>", "fecha": (ahora - timedelta(days=i)).isoformat()}
             for i in range(12)}
    (tmp_path / "correo-hilos.json").write_text(json.dumps({"hilos": hilos}))
    cuerpo = pedir(caja, "GET", "/api/conexiones/disponibles")[1]
    notion = next(d for d in cuerpo["disponibles"] if d["id"] == "notion")
    assert notion["sugerida"] == {"motivo": "Te llegan 3 correos de Notion a la semana."}


def test_tras_el_permiso_el_estado_espera_a_que_composio_la_de_por_activa(caja, monkeypatch):
    """«Composio no confirmó el permiso»: la app leía el inventario, que no cambia hasta la sonda."""
    modulo, cliente = _vivo(caja, monkeypatch, GMAILS + CALENDARIOS)
    codigo, cuerpo, _ = pedir(caja, "POST", "/api/conexiones/googlecalendar/conectar", {})
    assert codigo == 200 and cuerpo["cuenta"] == "ca_nueva"
    nueva = _cuenta("googlecalendar", None, "ca_nueva", config="ac_cal")
    cliente.lecturas = [GMAILS + CALENDARIOS + [{**nueva, "status": "INITIATED"}],
                        GMAILS + CALENDARIOS + [nueva]]
    modulo.poner("conectar", conectar)
    monkeypatch.setattr(conectar, "PASO_ESPERA_S", 0.01)
    monkeypatch.setattr(conectar.time, "sleep", lambda s: None)
    codigo, cuerpo, _ = pedir(caja, "GET", "/api/conexiones/googlecalendar/estado?cuenta=ca_nueva&esperar=5")
    assert codigo == 200 and cuerpo == {"ok": True, "estado": "activa", "conectada": True}


def test_estado_sin_esperar_dice_si_hay_alguna_activa(caja, monkeypatch):
    _vivo(caja, monkeypatch, GMAILS)
    assert pedir(caja, "GET", "/api/conexiones/notion/estado")[1] == {"ok": True, "estado": "ninguna",
                                                                       "conectada": False}
    assert pedir(caja, "GET", "/api/conexiones/gmail_google/estado")[1]["conectada"] is True


def test_volver_a_conectar_una_fila_activa_la_sondea(caja, monkeypatch):
    modulo, _ = _vivo(caja, monkeypatch, GMAILS)
    sondadas = []
    modulo.poner("sondear_una", sondadas.append)
    pedir(caja, "GET", "/api/conexiones/gmail_google/estado?cuenta=ca_g&esperar=1")
    assert sondadas == ["gmail_google"]


def test_la_sonda_tras_volver_a_conectar_va_en_segundo_plano(caja, monkeypatch):
    modulo, _ = _vivo(caja, monkeypatch, GMAILS)
    sondadas, tareas = [], []
    modulo.poner("sondear_una", sondadas.append)
    modulo.poner("_en_fondo", tareas.append)
    codigo, cuerpo, _ = pedir(caja, "GET", "/api/conexiones/gmail_google/estado?cuenta=ca_g&esperar=1")
    assert codigo == 200 and cuerpo["estado"] == "activa"
    assert sondadas == [] and len(tareas) == 1
    tareas[0]()
    assert sondadas == ["gmail_google"]


def test_una_app_del_catalogo_con_oauth_de_composio_se_conecta_creando_su_config(caja, monkeypatch):
    _, cliente = _vivo(caja, monkeypatch, GMAILS)
    codigo, cuerpo, _ = pedir(caja, "POST", "/api/conexiones/notion/conectar", {"volver": "secre://conexiones"})
    assert codigo == 200 and cuerpo["url"] == URL
    creada = [ll for ll in cliente.llamadas if ll[1] == "/api/v3/auth_configs"]
    assert creada and creada[0][2]["auth_config"] == {"type": "use_composio_managed_auth"} and creada[0][3] is False
    assert cliente.llamadas[-1][2]["auth_config_id"] == "ac_nuevo"


def test_una_app_con_clave_no_se_conecta_por_enlace(caja, monkeypatch):
    _vivo(caja, monkeypatch, GMAILS)
    assert pedir(caja, "POST", "/api/conexiones/elevenlabs/conectar", {})[0] == 404
    assert pedir(caja, "POST", "/api/conexiones/no_existe_en_composio/conectar", {})[0] == 404


def test_la_lista_trae_lo_conectado_en_composio_que_el_inventario_no_sigue(caja, monkeypatch):
    _vivo(caja, monkeypatch, GMAILS + [_cuenta("github", "personal", "ca_gh", config="ac_gh")])
    filas = {f["nombre"]: f for f in pedir(caja, "GET", "/api/conexiones")[1]["conexiones"]}
    assert filas["github"]["nombre_visible"] == "GitHub" and filas["github"]["ok"] is True
    assert filas["github"]["se_prueba"] is False and filas["github"]["clase"] == "app"
    assert "gmail" not in filas  # Gmail ya la sigue el inventario


def test_una_instancia_nueva_tambien_trae_lo_conectado_en_composio(caja, monkeypatch):
    """Antes solo la caja legada enseñaba GitHub, Notion… conectados por la clave del proyecto."""
    from lasecre import instancia, setup

    instancia.guardar(caja.raiz, instancia.Instancia(dueno_login="dueno@example.com"))
    modulo, cliente = _vivo(caja, monkeypatch, GMAILS + [_cuenta("github", "personal", "ca_gh", config="ac_gh")])
    modulo.poner("_cliente_composio", lambda raiz: cliente)
    modulo._CACHE_APPS.clear()
    monkeypatch.setattr(setup, "conexiones_apps", lambda ent: [
        {"nombre": "gmail", "tipo": "composio", "ok": True, "error": "", "conectar": "gmail"}])
    filas = {f["nombre"]: f for f in pedir(caja, "GET", "/api/conexiones")[1]["conexiones"]}
    assert filas["github"]["ok"] is True and filas["github"]["clase"] == "app"
    assert filas["gmail"]["conectar"] == "gmail"  # una sola fila de Gmail: la de setup
    todas = pedir(caja, "GET", "/api/conexiones")[1]["conexiones"]
    assert len([f for f in todas if f["nombre"] == "gmail"]) == 1


# --- Composio no frena lo local ---------------------------------------------------------------


class ComposioCaido(ComposioVivo):
    def __init__(self):
        super().__init__([], [])
        self.plazos = []

    def _leer_cuentas(self, timeout):
        self.plazos.append(timeout)
        raise TimeoutError("Composio no contesta")


def test_un_fallo_al_leer_las_cuentas_tambien_se_guarda_30_s_y_espera_poco(caja, monkeypatch):
    modulo, _ = _vivo(caja, monkeypatch, [])
    caido = ComposioCaido()
    modulo.poner("_composio_legado", lambda: caido)
    for _ in range(3):
        assert pedir(caja, "GET", "/api/conexiones/disponibles")[0] == 200
        assert pedir(caja, "GET", "/api/conexiones")[0] == 200
    assert len(caido.plazos) == 1 and caido.plazos[0] <= 5


@privado.modulo("lasecre_t3")
def test_el_catalogo_se_baja_en_segundo_plano_y_mientras_tanto_sale_lo_propio(caja, monkeypatch):
    modulo, cliente = _vivo(caja, monkeypatch, GMAILS + [_cuenta("github", "personal", "ca_gh", config="ac_gh")])
    tareas = []
    modulo.poner("_en_fondo", tareas.append)
    codigo, cuerpo, _ = pedir(caja, "GET", "/api/conexiones/disponibles")
    assert codigo == 200 and cuerpo["cargando"] is True
    por = {d["id"]: d for d in cuerpo["disponibles"]}
    assert por["gmail"]["conectada"] is True and {"raco", "t3", "ordenador"} <= set(por)
    assert por["github"]["conectada"] is True  # lo conectado sale aunque falte el catálogo
    assert "notion" not in por
    pedir(caja, "GET", "/api/conexiones/disponibles")
    assert len(tareas) == 1  # un solo vuelo
    assert not any(ll[1].startswith("/api/v3/toolkits") for ll in cliente.llamadas)
    tareas[0]()
    codigo, cuerpo, _ = pedir(caja, "GET", "/api/conexiones/disponibles")
    assert cuerpo["cargando"] is False and "notion" in {d["id"] for d in cuerpo["disponibles"]}
    assert len(tareas) == 1


def test_si_el_catalogo_no_baja_no_se_queda_cargando(caja, monkeypatch):
    modulo, cliente = _vivo(caja, monkeypatch, GMAILS)
    cliente.toolkits = None  # `_peticion` revienta al pedir el catálogo
    monkeypatch.setattr(cliente, "_peticion", lambda *a, **k: (500, None, b""))
    codigo, cuerpo, _ = pedir(caja, "GET", "/api/conexiones/disponibles")
    assert codigo == 200 and cuerpo["cargando"] is False and "gmail" in {d["id"] for d in cuerpo["disponibles"]}


def test_conectar_con_el_catalogo_aun_cargando_o_roto_no_es_un_500(caja, monkeypatch):
    modulo, _ = _vivo(caja, monkeypatch, GMAILS)
    modulo.poner("_en_fondo", lambda tarea: None)
    codigo, cuerpo, _ = pedir(caja, "POST", "/api/conexiones/notion/conectar", {})
    assert codigo == 503 and "cargando" in cuerpo["error"]

    def roto(raiz):
        raise OSError("disco")

    modulo.poner("_catalogo_y_carga", roto)
    codigo, cuerpo, _ = pedir(caja, "POST", "/api/conexiones/notion/conectar", {})
    assert codigo == 502 and cuerpo["ok"] is False
