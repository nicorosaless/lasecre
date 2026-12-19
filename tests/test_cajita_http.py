"""E2E de la cajita segura: el `Puente` de verdad de `secre-enlace-t3` en
127.0.0.1:0, un `Servicio` de verdad esperando en `pedir_secreto`, y peticiones
HTTP reales con las cabeceras que pone `tailscale serve`.

Lo que se prueba es el camino entero: botón de Telegram → GET de la cajita →
POST del valor → destino (fichero 0600, `pw` con un sops doble, o la pestaña de
`pedir_dato` con su host) → lo que vuelve al modelo, sin el valor en ningún sitio.
"""
from __future__ import annotations

import http.client
import importlib.machinery
import importlib.util
import json
import re
import stat
import textwrap
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlencode, urlsplit

import pytest
from ayudas import instalar_stub
from test_servicio import BotFalso
from test_servicio_web import PestanaConCampo, _con_pestanas
from test_web import pagina

from lasecre import cajita
from lasecre.almacen import TipoSolicitud
from lasecre.boveda import GuardarPw
from lasecre.cua import CuaDriver
from lasecre.rutas import Rutas
from lasecre.servicio import Servicio
from lasecre.web import SELECTOR_CODIGO

RAIZ = Path(__file__).resolve().parent.parent
SECRETO = "sk-live-Zq9xW2vT7pL4mN8r"  # gitleaks:allow (falso)
CONTRASENA = "Hunter2-cajita!"
DUENO = "marta@example.com"
MAC = "100.64.0.10"
BASE = "https://caja.test:8469"
TAILNET = {"X-Forwarded-For": MAC, "Tailscale-User-Login": DUENO}


def _modulo():
    ruta = RAIZ / "scripts" / "secre-enlace-t3"
    cargador = importlib.machinery.SourceFileLoader("secre_enlace_t3_cajita", str(ruta))
    spec = importlib.util.spec_from_loader("secre_enlace_t3_cajita", cargador)
    modulo = importlib.util.module_from_spec(spec)
    cargador.exec_module(modulo)
    return modulo


class BotConTarjetas(BotFalso):
    """El bot de Telegram (no debe recibir nada) y el puente de La secre, que
    apunta lo que publica: la tarjeta va al diario y el token, solo al bus."""

    def __init__(self):
        super().__init__()
        self.tarjetas: list[tuple[str, dict]] = []
        self.publicado: list[tuple[str, dict]] = []

    def enviar_tarjeta(self, texto, teclado, silencioso=False, html=True):
        self.tarjetas.append((texto, teclado))
        return len(self.tarjetas)

    def publicar(self, tipo, datos):
        self.publicado.append((tipo, datos))
        return {"ok": True, "conectados": 1}

    def tarjeta_app(self) -> dict:
        return [d for t, d in self.publicado if t == "tarjeta"][-1]

    def token(self, plazo=5.0) -> str:
        limite = time.monotonic() + plazo
        while time.monotonic() < limite:
            secretos = [d for t, d in self.publicado if t == "secreto"]
            if secretos:
                assert self.tarjetas == [], "la cajita no va a Telegram"
                return secretos[-1]["token"]
            time.sleep(0.01)
        raise AssertionError("no salió la cajita a La secre")


@pytest.fixture
def sops_falso(tmp_path):
    registro = tmp_path / "sops.jsonl"
    script = tmp_path / "bin" / "sops"
    script.parent.mkdir()
    script.write_text(textwrap.dedent(f"""\
        #!/usr/bin/env python3
        import json, sys
        entrada = sys.stdin.read()
        open({str(registro)!r}, "a").write(json.dumps({{"argv": sys.argv[1:], "stdin": entrada}}) + "\\n")
        datos = json.loads(entrada)
        print(json.dumps({{**{{k: v if k in ("url", "hosts") else "ENC[x]" for k, v in datos.items()}},
                           "sops": {{}}}}))
        """))
    script.chmod(0o755)
    return script, registro


@pytest.fixture
def bot():
    return BotConTarjetas()


@pytest.fixture
def servicio(tmp_path, bot, reloj, monkeypatch):
    monkeypatch.setenv("SECRETARIA_CAJITA_URL", BASE)
    monkeypatch.setenv("SECRETARIA_SECRETOS_DIR", str(tmp_path / "secretos"))
    monkeypatch.setenv("PW_STORE", str(tmp_path / "pw"))
    (tmp_path / "pw").mkdir()
    stub, _registro, entorno = instalar_stub(tmp_path)
    driver = CuaDriver(binario=stub, entorno={**entorno, "PATH": "/usr/bin"})
    rutas = Rutas(raiz_estado=tmp_path / "estado")
    with Servicio(rutas, driver=driver, telegram=bot, reloj=reloj.ahora, propietario=7,
                  intervalo_s=0.01) as s:
        s.publicar_en_app = bot.publicar
        yield s


@pytest.fixture
def servidor(servicio, reloj, tmp_path, sops_falso):
    m = _modulo()
    guardar = GuardarPw(tmp_path / "pw", sops=str(sops_falso[0])).guardar
    entorno = cajita.entorno_real(servicio.rutas.raiz_estado, servicio.rutas.db_estado,
                                  servicio.rutas.buzon, reloj=reloj.ahora, guardar_pw=guardar)

    class Puente(m.Puente):
        entorno_cajita = entorno
        acceso_cajita = (DUENO, frozenset({MAC}))

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Puente)
    hilo = threading.Thread(target=httpd.serve_forever, daemon=True)
    hilo.start()
    yield httpd.server_address[1]
    httpd.shutdown()
    httpd.server_close()


def pedir(puerto, metodo, ruta, cuerpo=None, cabeceras=None):
    conexion = http.client.HTTPConnection("127.0.0.1", puerto, timeout=10)
    cab = dict(TAILNET if cabeceras is None else cabeceras)
    datos = None
    if cuerpo is not None:
        datos = urlencode(cuerpo).encode()
        cab.setdefault("Content-Type", "application/x-www-form-urlencoded")
    conexion.request(metodo, ruta, body=datos, headers=cab)
    r = conexion.getresponse()
    salida = (r.status, {k.lower(): v for k, v in r.getheaders()}, r.read().decode())
    conexion.close()
    return salida


def csrf(html: str) -> str:
    return re.search(r'name=csrf value="([^"]+)"', html).group(1)


def en_hilo(funcion):
    caja: dict = {}
    hilo = threading.Thread(target=lambda: caja.update(salida=funcion()), daemon=True)
    hilo.start()
    return hilo, caja


def assert_cabeceras(cab):
    assert cab["cache-control"].startswith("no-store") and cab["pragma"] == "no-cache"
    assert cab["referrer-policy"] == "no-referrer" and cab["x-frame-options"] == "DENY"
    assert "default-src 'none'" in cab["content-security-policy"]


def sin_secreto_en(raiz: Path, *valores: str) -> None:
    for fichero in raiz.rglob("*"):
        if fichero.is_file():
            datos = fichero.read_bytes()
            for valor in valores:
                assert valor.encode() not in datos, fichero


# --- 1 y 2: GET y archivo ---------------------------------------------------------


def test_get_y_post_archivo_de_punta_a_punta(servicio, servidor, bot, tmp_path, capfd):
    hilo, caja = en_hilo(lambda: servicio.pedir_secreto(
        "API de Ejemplo", "para el script de despliegue", "archivo",
        campos=[{"nombre": "api_key", "etiqueta": "Clave de API"},
                {"nombre": "otp", "etiqueta": "Código SMS", "otp": True, "numerico": True}]))
    token = bot.token()
    tarjeta = bot.tarjeta_app()
    assert token not in json.dumps(tarjeta) and "API de Ejemplo" in tarjeta["payload"]["texto"]

    codigo, cab, html = pedir(servidor, "GET", f"/s/{token}")
    assert codigo == 200
    assert_cabeceras(cab)
    assert "API de Ejemplo" in html and "autocomplete=one-time-code" in html
    assert 'name="c_api_key"' in html and 'name="c_otp"' in html and "type=password" in html

    codigo, cab, html = pedir(servidor, "POST", f"/s/{token}", {
        "csrf": csrf(html), "accion": "enviar", "c_api_key": SECRETO, "c_otp": "482913"})
    assert codigo == 200 and "Recibido" in html and SECRETO not in html
    assert_cabeceras(cab)
    hilo.join(5)
    salida = caja["salida"]
    assert salida["ok"] and salida["estado"] == "recibido"
    ruta = Path(salida["archivos"]["api_key"])
    assert salida["archivo"] == str(ruta) and ruta.read_text() == SECRETO
    assert Path(salida["archivos"]["otp"]).read_text() == "482913"
    assert stat.S_IMODE(ruta.stat().st_mode) == 0o600
    assert SECRETO not in json.dumps(salida) and "482913" not in json.dumps(salida)

    # Un solo uso.
    assert pedir(servidor, "GET", f"/s/{token}")[0] == 410
    assert pedir(servidor, "POST", f"/s/{token}", {"csrf": "x", "c_api_key": "otra"})[0] == 410

    # 7: ni en el log del servidor, ni en el estado (SQLite, recibos, fichas), ni el token en el log.
    salida_std = capfd.readouterr()
    for flujo in (salida_std.out, salida_std.err):
        assert SECRETO not in flujo and "482913" not in flujo and token not in flujo
    assert "/s/<oculto>" in salida_std.err
    sin_secreto_en(servicio.rutas.raiz_estado, SECRETO, "482913", token)

    # Limpieza a petición.
    estado = servicio.secreto_estado(salida["id"], limpiar=True)
    assert estado["borrados"] == 2 and not ruta.exists()


# --- 3: pw ------------------------------------------------------------------------------


def test_post_pw_guarda_en_la_boveda_sin_argv_y_devuelve_metadatos(servicio, servidor, bot,
                                                                   sops_falso, tmp_path):
    hilo, caja = en_hilo(lambda: servicio.pedir_secreto(
        "Cuenta de Ejemplo", "la nueva de la academia", "pw", entrada_pw="ejemplo",
        url="https://login.example.com/entrar", also_hosts=["sso.example.com"],
        campos=[{"nombre": "username", "etiqueta": "Usuario", "secreto": False},
                {"nombre": "password", "etiqueta": "Contraseña"}]))
    token = bot.token()
    _, _, html = pedir(servidor, "GET", f"/s/{token}")
    assert "«ejemplo»" in html
    codigo, _, _ = pedir(servidor, "POST", f"/s/{token}", {
        "csrf": csrf(html), "accion": "enviar", "c_username": "marta", "c_password": CONTRASENA})
    assert codigo == 200
    hilo.join(5)
    salida = caja["salida"]
    assert {k: salida[k] for k in ("ok", "estado", "entrada", "hosts")} == {
        "ok": True, "estado": "guardado", "entrada": "ejemplo",
        "hosts": ["login.example.com", "sso.example.com"]}
    assert CONTRASENA not in json.dumps(salida)
    (llamada,) = [json.loads(x) for x in sops_falso[1].read_text().splitlines()]
    assert CONTRASENA not in " ".join(llamada["argv"])
    assert json.loads(llamada["stdin"])["password"] == CONTRASENA
    assert CONTRASENA not in (tmp_path / "pw" / "entries" / "ejemplo.sops.json").read_text()
    sin_secreto_en(servicio.rutas.raiz_estado, CONTRASENA)


# --- 4: chrome, con pedir_dato ------------------------------------------------------------


def _plugin_simulado(servicio, reloj):
    """Lo que hace el vigilante del plugin: la cajita de la espera de pedir_dato."""
    limite = time.monotonic() + 5
    while time.monotonic() < limite:
        pendientes = servicio.almacen.pendientes(reloj(), TipoSolicitud.DOSFA)
        if pendientes:
            cajitas = cajita.Cajitas(cajita.raiz_de(servicio.rutas.raiz_estado))
            return cajita.para_solicitud(cajitas, pendientes[0], reloj())[1]
        time.sleep(0.01)
    raise AssertionError("pedir_dato no abrió la espera")


def test_post_chrome_entrega_a_pedir_dato_con_el_host_fijado(servicio, servidor, reloj):
    p = PestanaConCampo(pagina("https://login.example.com/2fa", otp=True))
    _con_pestanas(servicio, helium=p)
    servicio.web_abrir("https://login.example.com/2fa")
    hilo, caja = en_hilo(lambda: servicio.pedir_secreto(
        "Código de Ejemplo", "entrar", "chrome", selector=SELECTOR_CODIGO, pestana="web",
        campos=[{"nombre": "codigo", "otp": True, "formato": "codigo"}], ttl_s=120))
    token = _plugin_simulado(servicio, reloj)
    _, _, html = pedir(servidor, "GET", f"/s/{token}")
    assert "Solo se teclea en login.example.com" in html and "one-time-code" in html
    codigo, _, _ = pedir(servidor, "POST", f"/s/{token}",
                         {"csrf": csrf(html), "accion": "enviar", "c_valor": "54 321"})
    assert codigo == 200
    hilo.join(5)
    salida = caja["salida"]
    assert salida["ok"] and salida["entregado"] == "chrome"
    assert p.rellenos == [(SELECTOR_CODIGO, "54321", True, ("login.example.com",))]
    assert "54321" not in json.dumps(salida)
    assert pedir(servidor, "GET", f"/s/{token}")[0] == 410
    sin_secreto_en(servicio.rutas.raiz_estado, "54321")


# --- 5: cancelar ----------------------------------------------------------------------------


def test_cancelar_desde_la_cajita_desbloquea_al_que_espera(servicio, servidor, bot):
    hilo, caja = en_hilo(lambda: servicio.pedir_secreto("API", "x", "archivo"))
    token = bot.token()
    _, _, html = pedir(servidor, "GET", f"/s/{token}")
    codigo, _, html2 = pedir(servidor, "POST", f"/s/{token}", {"csrf": csrf(html), "accion": "cancelar"})
    assert codigo == 200 and "Cancelado" in html2
    hilo.join(5)
    assert caja["salida"]["ok"] is False and caja["salida"]["estado"] == "cancelada"
    assert pedir(servidor, "GET", f"/s/{token}")[0] == 410


def test_cancelar_la_cajita_de_chrome_corta_pedir_dato(servicio, servidor, reloj):
    p = PestanaConCampo(pagina("https://login.example.com/2fa", otp=True))
    _con_pestanas(servicio, helium=p)
    servicio.web_abrir("https://login.example.com/2fa")
    hilo, caja = en_hilo(lambda: servicio.pedir_secreto(
        "Código", "entrar", "chrome", selector=SELECTOR_CODIGO, pestana="web", tipo="codigo"))
    token = _plugin_simulado(servicio, reloj)
    _, _, html = pedir(servidor, "GET", f"/s/{token}")
    pedir(servidor, "POST", f"/s/{token}", {"csrf": csrf(html), "accion": "cancelar"})
    hilo.join(5)
    assert caja["salida"]["estado"] == "cancelada" and p.rellenos == []


# --- 6: caducada, inválida, método, CSRF y acceso ------------------------------------------


def _token_suelto(servicio, reloj, **extra):
    cajitas = cajita.Cajitas(cajita.raiz_de(servicio.rutas.raiz_estado))
    return cajitas.crear(etiqueta="X", motivo="", destino="archivo", campos=["valor"],
                         ahora=reloj(), dir_archivos=servicio.rutas.raiz_estado / "s", **extra)


def test_caducada_invalida_y_metodos(servicio, servidor, reloj):
    ficha, token = _token_suelto(servicio, reloj, ttl_s=60)
    reloj.avanzar(seconds=61)
    assert pedir(servidor, "GET", f"/s/{token}")[0] == 410
    assert pedir(servidor, "GET", "/s/no-vale")[0] == 404
    assert pedir(servidor, "GET", "/s/" + "A" * 43)[0] == 404
    _ficha, token = _token_suelto(servicio, reloj)
    codigo, cab, _ = pedir(servidor, "PUT", f"/s/{token}")
    assert codigo == 405 and cab["allow"] == "GET, POST"
    assert pedir(servidor, "DELETE", f"/s/{token}")[0] == 405
    # CSRF: sin el campo, desde otra web o sin formulario.
    assert pedir(servidor, "POST", f"/s/{token}", {"c_valor": SECRETO})[0] == 403
    _, _, html = pedir(servidor, "GET", f"/s/{token}")
    otra = {**TAILNET, "Origin": "https://malo.example"}
    assert pedir(servidor, "POST", f"/s/{token}", {"csrf": csrf(html), "c_valor": SECRETO}, otra)[0] == 403
    json_ = {**TAILNET, "Content-Type": "application/json"}
    assert pedir(servidor, "POST", f"/s/{token}", {"csrf": csrf(html)}, json_)[0] == 415
    # Y sigue abierta: nada de eso la gastó.
    assert pedir(servidor, "GET", f"/s/{token}")[0] == 200


@pytest.mark.parametrize("cabeceras", [
    {"X-Forwarded-For": MAC},  # nodo con tag: sin login
    {"X-Forwarded-For": "100.64.0.99", "Tailscale-User-Login": DUENO},  # servidor-casa
    {"X-Forwarded-For": MAC, "Tailscale-User-Login": "otro@example.com"},
])
def test_sin_dueno_o_desde_otra_ip_es_403(servicio, servidor, reloj, cabeceras):
    _ficha, token = _token_suelto(servicio, reloj)
    codigo, cab, html = pedir(servidor, "GET", f"/s/{token}", cabeceras=cabeceras)
    assert codigo == 403 and "API" not in html
    assert_cabeceras(cab)
    assert pedir(servidor, "POST", f"/s/{token}", {"csrf": "x", "c_valor": SECRETO},
                 cabeceras={**cabeceras})[0] == 403
    assert pedir(servidor, "GET", f"/s/{token}")[0] == 200  # el dueño sí


def test_las_demas_rutas_del_puente_siguen_igual(servidor):
    assert pedir(servidor, "GET", "/nada", cabeceras={})[0] == 404
    assert pedir(servidor, "POST", "/api/dispositivo", {"a": "b"}, cabeceras={})[0] in (401, 404)


# --- la URL de la cajita sale de la instancia, nunca de una máquina concreta ------------


def test_sin_url_configurada_la_cajita_esta_apagada(tmp_path, monkeypatch):
    """Bench, el martes 15 de diciembre de 2026: sin `SECRETARIA_CAJITA_URL` caía en el host
    de la caja del autor. Ahora sin configuración no hay cajita."""
    monkeypatch.delenv("SECRETARIA_CAJITA_URL", raising=False)
    # Sin raíz explícita mira la del entorno: aquí una vacía, no la instancia de quien
    # corre los tests (en la caja del autor, la suya ya tiene URL desde el corte).
    monkeypatch.setenv("SECRETARIA_RAIZ_ESTADO", str(tmp_path / "estado"))
    assert cajita.url_base(tmp_path) == ""
    assert cajita.url_base() == "" or not re.search(r"tail[0-9a-f]{6}(?![0-9a-z])", cajita.url_base())
    assert not hasattr(cajita, "URL_BASE")


def test_la_url_sale_de_instancia_toml_y_la_variable_manda(tmp_path, monkeypatch):
    from lasecre import instancia

    monkeypatch.delenv("SECRETARIA_CAJITA_URL", raising=False)
    instancia.cambiar(tmp_path, url="https://marta.tail1234.ts.net:8469/")
    assert cajita.url_base(tmp_path) == "https://marta.tail1234.ts.net:8469"
    monkeypatch.setenv("SECRETARIA_CAJITA_URL", BASE)
    assert cajita.url_base(tmp_path) == BASE
    monkeypatch.setenv("SECRETARIA_CAJITA_URL", "off")
    assert cajita.url_base(tmp_path) == ""


def test_un_instancia_toml_roto_apaga_la_cajita_sin_romper(tmp_path, monkeypatch):
    monkeypatch.delenv("SECRETARIA_CAJITA_URL", raising=False)
    (tmp_path / "instancia.toml").write_text("[secre\nurl = ")
    assert cajita.url_base(tmp_path) == ""


def test_pedir_secreto_sin_url_va_igual_a_la_secre(servicio, bot, monkeypatch):
    """La URL de la cajita solo hacía falta para el enlace de Telegram: la
    cajita va a La secre (19-12-2026) y el token, por el bus."""
    monkeypatch.delenv("SECRETARIA_CAJITA_URL", raising=False)
    salida = servicio.pedir_secreto("clave de la API", "para el informe", "archivo", ttl_s=60,
                                    esperar=False)
    assert salida["ok"] is True and salida["estado"] == "pendiente", salida
    assert [t for t, _ in bot.publicado] == ["tarjeta", "secreto"]
    assert bot.tarjetas == []


def test_una_variable_vacia_deja_ver_la_de_instancia_toml(tmp_path, monkeypatch):
    from lasecre import instancia

    instancia.cambiar(tmp_path, url="https://marta.tail1234.ts.net:8469")
    monkeypatch.setenv("SECRETARIA_CAJITA_URL", "")
    assert cajita.url_base(tmp_path) == "https://marta.tail1234.ts.net:8469"
