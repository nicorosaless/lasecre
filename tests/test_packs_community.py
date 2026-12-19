"""lasecre/packs: contrato v1 de los Automation Packs, cliente de red limitado,
gate automático del PR (`validador`) y la CLI `python -m lasecre.packs`.

Contrato: docs/app-secre/automatizaciones-community.md."""

from __future__ import annotations

import json
import textwrap
from datetime import datetime, timezone
from pathlib import Path

import pytest

from lasecre import enrutador, eventos
from lasecre.packs import EjecucionPasada, FugaDeSecreto, cargar_pack, ejecutar_pasada
from lasecre.packs import __main__ as cli
from lasecre.packs import contrato, validador
from lasecre.packs.contrato import (ClienteRedRestringido, Contexto, Evidencia, Manifest,
                                       ManifestInvalido, Pasada, PermisoDenegado, ResultadoPoller,
                                       Veredicto)

RAIZ = Path(__file__).resolve().parent.parent
PACK_RACO = RAIZ / "packs" / "upc-raco-atenea"
CATALOGO = RAIZ / "packs" / "catalogo.json"
AHORA = datetime(2026, 12, 9, 10, 20, tzinfo=timezone.utc)


# --- un pack community mínimo y válido ---------------------------------------------------

MANIFIESTO = """\
contrato = 1

[pack]
slug = "{slug}"
nombre = "Ejemplo de prueba"
version = "0.1.0"
autor = "persona-a"
licencia = "MIT"
descripcion = "Avisa cuando cambia algo en la web de ejemplo."
categoria = "otros"

[permisos]
solo_lectura_api = true
sin_login = true
red_dominios = ["api.example.org"]
escritura = []
datos_que_lee = ["Título y fecha de cada elemento"]
datos_que_no_lee = ["Adjuntos"]

[[secretos]]
nombre = "token_ejemplo"
origen = "pw"
entrada_pw = "ejemplo-token"
campo = "password"
rota = false
para = "Leer la lista de elementos."

[frecuencia]
cada = "2h"
ventana = "08:00-22:00"
zona = "Europe/Madrid"
minimo = "30m"

[[emite]]
clase = "nueva"
grupo = "agenda"
clave = "ejemplo:{{id}}"
urgencia_max = "normal"
con_plazo = true
cierra = false
live_activity = false

[[emite]]
clase = "cerrada"
grupo = "agenda"
clave = "ejemplo:{{id}}"
urgencia_max = "baja"
con_plazo = false
cierra = true
live_activity = false
"""

VIGILANTE = '''\
"""Pack de ejemplo."""

from __future__ import annotations

from lasecre import eventos
from lasecre.packs.contrato import Contexto, Pasada

URL = "https://api.example.org/v1/elementos"


class Vigilante:
    slug = "{slug}"

    def pasada(self, ctx: Contexto, estado_previo: dict) -> Pasada:
        datos = ctx.clientes["ejemplo"].get(URL)
        vistos = dict(estado_previo.get("vistos", {{}}))
        cambios = []
        for item in datos:
            if item["id"] not in vistos and not ctx.primera:
                cambios.append({{"tipo": "nueva", "id": item["id"], "vence": item.get("vence")}})
            vistos[item["id"]] = item.get("vence")
        return Pasada(cambios=cambios, estado={{"vistos": vistos}})

    def a_evento(self, cambio: dict) -> eventos.Evento:
        return eventos.Evento(
            clave="ejemplo:" + cambio["id"], origen="pack:{slug}", grupo="agenda",
            titulo="Elemento nuevo",
            contexto={{"tipo_cambio": cambio["tipo"],
                      "plazo": {{"vence": cambio["vence"], "fuente": URL,
                                "plazo_confirmado": cambio["vence"] is not None}}}})
'''

PRUEBAS = '''\
from __future__ import annotations


def test_extrae_del_formato_real():
    assert True


def test_no_inventa_fechas():
    assert True


def test_primera_pasada_no_inunda():
    assert True


def test_idempotente():
    assert True


def test_un_cambio_por_clave():
    assert True


def test_sin_sesion():
    assert True


def test_fuente_caida_conserva():
    assert True


def test_eventos_declarados():
    assert True


def test_verificador_hecho_con_evidencia():
    assert True


def test_sin_secretos_en_salida():
    assert True
'''


def _pack(tmp_path: Path, slug: str = "pack-ejemplo", *, manifiesto: str | None = None,
          vigilante: str | None = None, pruebas: str | None = None,
          extra: dict[str, str] | None = None) -> Path:
    ruta = tmp_path / slug
    (ruta / "tests").mkdir(parents=True)
    (ruta / "manifest.toml").write_text(manifiesto if manifiesto is not None
                                        else MANIFIESTO.format(slug=slug), encoding="utf-8")
    (ruta / "vigilante.py").write_text(vigilante if vigilante is not None
                                       else VIGILANTE.format(slug=slug), encoding="utf-8")
    (ruta / "README.md").write_text("# Ejemplo\n\nQué hace, qué lee y qué no lee.\n", encoding="utf-8")
    (ruta / "tests" / "test_vigilante.py").write_text(pruebas if pruebas is not None else PRUEBAS,
                                                      encoding="utf-8")
    for nombre, contenido in (extra or {}).items():
        (ruta / nombre).parent.mkdir(parents=True, exist_ok=True)
        (ruta / nombre).write_text(contenido, encoding="utf-8")
    return ruta


def _manifest(**cambios) -> Manifest:
    import tomllib

    datos = tomllib.loads(MANIFIESTO.format(slug="pack-ejemplo"))
    for ruta, valor in cambios.items():
        seccion, _, clave = ruta.partition("__")
        if clave:
            datos[seccion][clave] = valor
        else:
            datos[seccion] = valor
    return Manifest.desde_dict(datos)


def _errores(**cambios) -> list[str]:
    with pytest.raises(ManifestInvalido) as exc:
        _manifest(**cambios)
    return exc.value.errores


def _check(informe, nombre):
    [check] = [c for c in informe.comprobaciones if c.nombre == nombre]
    return check


# --- Manifest -------------------------------------------------------------------------------


def test_manifest_del_pack_de_referencia_tal_cual_el_documento():
    manifest = contrato.leer_manifest(PACK_RACO)
    assert manifest.slug == "upc-raco-atenea" and manifest.contrato == 1
    assert manifest.permisos.solo_lectura_api is True and manifest.permisos.sin_login is True
    assert manifest.permisos.red_dominios == ("api.fib.upc.edu", "atenea.upc.edu")
    assert [s.nombre for s in manifest.secretos] == ["raco_oauth", "atenea_token"]
    assert manifest.frecuencia.cada == "2h" and manifest.frecuencia.zona == "Europe/Madrid"
    assert [e.clase for e in manifest.emite] == [
        "nueva", "plazo_movido", "hito_48h", "hito_6h", "entregada", "sin_sesion",
        "sesion_recuperada"]
    assert manifest.verificador is not None and manifest.verificador.tipos == ("entrega",)


def test_manifest_valido_minimo():
    manifest = _manifest()
    assert manifest.pack.categoria == "otros"
    assert manifest.clase("nueva").con_plazo is True
    assert manifest.clase("no_existe") is None


def test_manifest_junta_todos_los_obligatorios_que_faltan():
    errores = _errores(pack={"slug": "pack-ejemplo"})
    texto = "\n".join(errores)
    for campo in ("nombre", "version", "autor", "licencia", "descripcion", "categoria"):
        assert f"pack.{campo}" in texto


@pytest.mark.parametrize("cambio, trozo", [
    ({"pack__slug": "Pack_Malo"}, "pack.slug"),
    ({"pack__slug": "ab"}, "pack.slug"),
    ({"pack__version": "1.0"}, "pack.version"),
    ({"pack__categoria": "juegos"}, "pack.categoria"),
    ({"pack__nombre": "x" * 41}, "pack.nombre"),
    ({"pack__descripcion": "x" * 141}, "pack.descripcion"),
    ({"permisos__red_dominios": ["*.example.org"]}, "comodín"),
    ({"permisos__red_dominios": ["https://api.example.org"]}, "host"),
    ({"permisos__red_dominios": ["127.0.0.1"]}, "IP"),
    ({"permisos__red_dominios": ["api.example.org:8443"]}, "host"),
    ({"permisos__solo_lectura_api": "sí"}, "permisos.solo_lectura_api"),
    ({"frecuencia__cada": "10m"}, "minimo"),
    ({"frecuencia__zona": "Marte/Olympus"}, "frecuencia.zona"),
    ({"frecuencia__ventana": "8-22"}, "frecuencia.ventana"),
    ({"contrato": 2}, "contrato"),
    ({"sobra": 1}, "sobra"),
])
def test_manifest_rechaza(cambio, trozo):
    assert any(trozo in e for e in _errores(**cambio)), _errores(**cambio)


def test_manifest_un_secreto_nunca_lleva_valor_ni_otp_raro():
    base = {"nombre": "token", "origen": "pw", "entrada_pw": "x", "campo": "password", "para": "x"}
    errores = _errores(secretos=[{**base, "valor": "abc"}])
    assert any("valor" in e and "nunca" in e for e in errores)
    assert any("secretos[0].origen" in e for e in _errores(secretos=[{**base, "origen": "env"}]))
    assert any("secretos[0].campo" in e for e in _errores(secretos=[{**base, "campo": "pin"}]))


def test_manifest_emite_con_grupo_urgencia_y_live_activity_coherentes():
    clase = {"clase": "x", "grupo": "agenda", "clave": "e:{id}", "urgencia_max": "normal",
             "con_plazo": False, "cierra": False, "live_activity": False}
    assert any("emite[0].grupo" in e for e in _errores(emite=[{**clase, "grupo": "fiesta"}]))
    assert any("emite[0].urgencia_max" in e for e in _errores(emite=[{**clase, "urgencia_max": "ya"}]))
    assert any("live_activity" in e for e in _errores(emite=[{**clase, "live_activity": True}]))
    assert any("repetida" in e for e in _errores(emite=[clase, clase]))
    assert any("emite" in e for e in _errores(emite=[]))


# --- ClienteRedRestringido --------------------------------------------------------------------


class Transporte:
    def __init__(self, respuesta=None):
        self.llamadas = []
        self.respuesta = respuesta if respuesta is not None else {"ok": True}

    def __call__(self, url, parametros=None):
        self.llamadas.append((url, parametros))
        return self.respuesta


def _publica(host):
    return ["147.83.2.135"]


def _cliente(transporte=None, *, resolver=_publica, dominios=("api.example.org",), **kw):
    permisos = contrato.Permisos(solo_lectura_api=True, sin_login=True, red_dominios=tuple(dominios),
                                 datos_que_lee=("x",))
    return ClienteRedRestringido(permisos, base="https://api.example.org/v1/",
                                 transporte=transporte or Transporte(), resolver=resolver, **kw)


def test_cliente_get_ruta_relativa_y_absoluta_declarada():
    transporte = Transporte({"results": []})
    cliente = _cliente(transporte)
    assert cliente.get("elementos", {"pagina": "2"}) == {"results": []}
    cliente.get("https://api.example.org/v1/otra?x=1")
    assert transporte.llamadas == [("https://api.example.org/v1/elementos", {"pagina": "2"}),
                                   ("https://api.example.org/v1/otra?x=1", None)]


@pytest.mark.parametrize("url", [
    "https://evil.example.com/x",
    "https://api.example.org.evil.com/x",
    "https://api.example.org@evil.com/x",
    "https://evil.com#@api.example.org",
    "//evil.com/x",
    "http://api.example.org/x",
    "https://api.example.org:8443/x",
    "file:///etc/passwd",
    "https://127.0.0.1/x",
    "https://169.254.169.254/latest/meta-data",
    "https://[::1]/x",
    "https://10.0.0.1/x",
    "https://api.example.org\\@evil.com/x",
    "https://api.example.org/x\n",
])
def test_cliente_bloquea_ssrf_y_dominios_fuera_de_lista(url):
    transporte = Transporte()
    with pytest.raises(PermisoDenegado):
        _cliente(transporte).get(url)
    assert transporte.llamadas == []


@pytest.mark.parametrize("ip", ["127.0.0.1", "10.1.2.3", "192.168.1.10", "169.254.169.254",
                                "100.64.0.1", "::1", "fd00::1", "::ffff:10.0.0.1", "0.0.0.0"])
def test_cliente_bloquea_dominio_declarado_que_resuelve_a_ip_privada(ip):
    transporte = Transporte()
    with pytest.raises(PermisoDenegado, match="privada"):
        _cliente(transporte, resolver=lambda host: ["147.83.2.135", ip]).get("elementos")
    assert transporte.llamadas == []


def test_cliente_sin_resolucion_no_sale():
    with pytest.raises(PermisoDenegado):
        _cliente(resolver=lambda host: []).get("elementos")


@pytest.mark.parametrize("metodo", ["post", "put", "patch", "delete"])
def test_cliente_solo_get(metodo):
    transporte = Transporte()
    with pytest.raises(PermisoDenegado):
        getattr(_cliente(transporte), metodo)("elementos", {"a": "b"})
    assert transporte.llamadas == []


def test_cliente_llamar_solo_funciones_de_lectura_en_dominio_declarado():
    llamadas = []

    def llamador(funcion, parametros=None):
        llamadas.append(funcion)
        return {"userid": 1}

    cliente = _cliente(dominios=("api.example.org", "atenea.upc.edu"), llamador=llamador,
                       dominio_llamadas="atenea.upc.edu")
    assert cliente.llamar("core_webservice_get_site_info") == {"userid": 1}
    for funcion in ("mod_assign_save_submission", "mod_assign_submit_for_grading",
                    "core_user_update_users", "evil"):
        with pytest.raises(PermisoDenegado):
            cliente.llamar(funcion, {"assignid": 1})
    assert llamadas == ["core_webservice_get_site_info"]


def test_cliente_llamar_exige_dominio_declarado_y_llamador():
    with pytest.raises(PermisoDenegado):
        _cliente(llamador=lambda f, p=None: None, dominio_llamadas="atenea.upc.edu")
    with pytest.raises(PermisoDenegado):
        _cliente().llamar("core_webservice_get_site_info")


def test_cliente_sin_transporte_no_hace_get():
    permisos = contrato.Permisos(solo_lectura_api=True, sin_login=True,
                                 red_dominios=("api.example.org",), datos_que_lee=("x",))
    with pytest.raises(PermisoDenegado):
        ClienteRedRestringido(permisos, resolver=_publica).get("https://api.example.org/x")


# --- Veredicto, Pasada y Q2 ------------------------------------------------------------------


def _evidencia():
    return Evidencia(fuente="atenea:mod_assign_get_submission_status",
                     campo="lastattempt.submission.status", valor="submitted",
                     leida_iso=AHORA.isoformat())


def test_pasada_es_resultado_poller():
    assert ResultadoPoller is Pasada
    pasada = Pasada(cambios=[], estado={})
    assert pasada.sin_sesion == {} and pasada.fallos == {}


def test_veredicto_sin_fecha_no_hay_plazo_confirmado():
    with pytest.raises(ValueError):
        Veredicto("pendiente", [], plazo_iso=None, plazo_confirmado=True, fuente="x")
    with pytest.raises(ValueError):
        Veredicto("casi", [], plazo_iso=None, plazo_confirmado=False, fuente="x")


def test_veredicto_hecho_sin_evidencia_cuenta_como_desconocido():
    sin = Veredicto("hecho", [], plazo_iso=None, plazo_confirmado=False, fuente="x")
    assert contrato.normalizar_veredicto(sin).resultado == "desconocido"
    con = Veredicto("hecho", [_evidencia()], plazo_iso=None, plazo_confirmado=False, fuente="x")
    assert contrato.normalizar_veredicto(con) is con


def test_veredicto_a_q2_resultado_verificacion():
    v = Veredicto("hecho", [_evidencia()], plazo_iso=None, plazo_confirmado=False,
                  fuente="atenea:mod_assign_get_submission_status")
    r = contrato.a_resultado_q2(v, AHORA)
    assert isinstance(r, enrutador.ResultadoVerificacion)
    assert r.estado == "hecho" and "submitted" in r.evidencia
    assert r.verificado_en == AHORA.isoformat()
    sin = Veredicto("hecho", [], plazo_iso=None, plazo_confirmado=False, fuente="x")
    assert contrato.a_resultado_q2(sin, AHORA).estado == "desconocido"


def test_verificador_del_pack_se_registra_en_q2():
    class Verif:
        tipos = ("entrega",)

        def verificar(self, ctx, clave):
            return Veredicto("hecho" if clave == "a:1" else "pendiente",
                             [_evidencia()], plazo_iso=None, plazo_confirmado=False, fuente="a")

    registro = enrutador.RegistroVerificadores(reloj=lambda: AHORA)
    ctx = Contexto(ahora=AHORA, clientes={})
    registro.registrar("pack:ejemplo:entrega", contrato.como_verificador_q2(Verif(), ctx))
    assert registro.verificar("pack:ejemplo:entrega", {"clave": "a:1"}).estado == "hecho"
    assert registro.verificar("pack:ejemplo:entrega", {"clave": "a:2"}).estado == "pendiente"
    # Sin clave, el adaptador falla y el registro lo deja en desconocido.
    assert registro.verificar("pack:ejemplo:entrega", {}).estado == "desconocido"


# --- comprobar_evento ------------------------------------------------------------------------


def _evento(**cambios):
    base = dict(clave="ejemplo:1", origen="pack:pack-ejemplo", grupo="agenda", titulo="Nueva",
                urgencia="normal",
                contexto={"tipo_cambio": "nueva",
                          "plazo": {"vence": "2026-12-10T23:59:00+01:00", "fuente": "x",
                                    "plazo_confirmado": True}})
    return eventos.Evento(**{**base, **cambios})


def test_evento_declarado_pasa():
    assert contrato.comprobar_evento(_manifest(), _evento()) == []


@pytest.mark.parametrize("cambios, trozo", [
    ({"contexto": {"tipo_cambio": "otra"}}, "no declarada"),
    ({"contexto": {}}, "tipo_cambio"),
    ({"grupo": "correo"}, "grupo"),
    ({"urgencia": "alta"}, "urgencia"),
    ({"contexto": {"tipo_cambio": "nueva"}}, "plazo"),
    ({"contexto": {"tipo_cambio": "nueva", "plazo": {"vence": None, "fuente": "x",
                                                     "plazo_confirmado": True}}}, "plazo_confirmado"),
    ({"estado": "resuelto"}, "cierra"),
    ({"clave": "otro:1"}, "clave"),
])
def test_evento_no_declarado_se_rechaza(cambios, trozo):
    errores = contrato.comprobar_evento(_manifest(), _evento(**cambios))
    assert any(trozo in e for e in errores), errores


# --- runtime: una pasada ---------------------------------------------------------------------


class PollerFalso:
    slug = "pack-ejemplo"

    def __init__(self, cambios, estado=None, fallo=None):
        self.cambios, self.estado, self.fallo = cambios, estado or {}, fallo

    def pasada(self, ctx, estado_previo):
        if self.fallo:
            raise self.fallo
        return Pasada(cambios=self.cambios, estado=self.estado)

    def a_evento(self, cambio):
        return _evento(**cambio)


def test_ejecutar_pasada_reparte_declarados_y_rechaza_el_resto():
    poller = PollerFalso([{}, {"contexto": {"tipo_cambio": "inventada"}}])
    resultado = ejecutar_pasada(_manifest(), poller, Contexto(ahora=AHORA, clientes={}), {})
    assert isinstance(resultado, EjecucionPasada)
    assert [e.clave for e in resultado.eventos] == ["ejemplo:1"]
    assert len(resultado.rechazados) == 1 and "no declarada" in resultado.rechazados[0][1][0]


def test_ejecutar_pasada_un_fallo_del_pack_solo_deja_el_tipo():
    poller = PollerFalso([], fallo=RuntimeError("respuesta con datos privados"))
    resultado = ejecutar_pasada(_manifest(), poller, Contexto(ahora=AHORA, clientes={}), {"a": 1})
    assert resultado.error == "RuntimeError"
    assert resultado.estado == {"a": 1} and resultado.eventos == []
    assert "privados" not in repr(resultado)


def test_ejecutar_pasada_para_si_un_secreto_se_cuela():
    secreto = "tok-" + "9f" * 16
    poller = PollerFalso([{"titulo": f"Nueva {secreto}"}])
    with pytest.raises(FugaDeSecreto) as exc:
        ejecutar_pasada(_manifest(), poller, Contexto(ahora=AHORA, clientes={}), {},
                        secretos=(secreto,))
    assert secreto not in str(exc.value)
    estado = PollerFalso([], estado={"t": secreto})
    with pytest.raises(FugaDeSecreto):
        ejecutar_pasada(_manifest(), estado, Contexto(ahora=AHORA, clientes={}), {},
                        secretos=(secreto,))


def test_cargar_pack_instancia_vigilante_y_verificador(tmp_path):
    ruta = _pack(tmp_path)
    pack = cargar_pack(ruta)
    assert pack.manifest.slug == "pack-ejemplo"
    assert pack.vigilante.slug == "pack-ejemplo" and pack.verificador is None
    real = cargar_pack(PACK_RACO)
    assert real.vigilante.slug == "upc-raco-atenea" and real.verificador.tipos == ("entrega",)


# --- validador: las 10 comprobaciones -------------------------------------------------------


def test_las_diez_comprobaciones_del_gate():
    assert validador.COMPROBACIONES == (
        "manifiesto", "esquema", "estructura", "codigo_prohibido", "importaciones", "permisos",
        "sin_secretos", "sin_emojis", "tests_hermeticos", "pruebas")


def test_pack_minimo_pasa_el_gate_estatico(tmp_path):
    informe = validador.comprobar(_pack(tmp_path), ejecutar_pruebas=False)
    fallidas = [c for c in informe.comprobaciones if not c.ok]
    assert fallidas == [], fallidas
    assert _check(informe, "pruebas").omitida
    assert informe.ok is True and informe.verificada is False   # sin pruebas no hay badge


def test_manifiesto_roto_no_tumba_el_resto(tmp_path):
    informe = validador.comprobar(_pack(tmp_path, manifiesto="contrato = [\n"), ejecutar_pruebas=False)
    assert not _check(informe, "manifiesto").ok
    assert not _check(informe, "esquema").ok
    assert _check(informe, "codigo_prohibido").ok
    assert informe.ok is False


def test_slug_distinto_de_la_carpeta(tmp_path):
    ruta = _pack(tmp_path, "otra-carpeta", manifiesto=MANIFIESTO.format(slug="pack-ejemplo"))
    check = _check(validador.comprobar(ruta, ejecutar_pruebas=False), "esquema")
    assert not check.ok and any("carpeta" in m for m in check.motivos)


def test_estructura_exige_vigilante_readme_y_tests(tmp_path):
    ruta = _pack(tmp_path)
    (ruta / "README.md").unlink()
    check = _check(validador.comprobar(ruta, ejecutar_pruebas=False), "estructura")
    assert not check.ok and any("README.md" in m for m in check.motivos)


def test_estructura_exige_verificador_si_lo_declara(tmp_path):
    manifiesto = MANIFIESTO.format(slug="pack-ejemplo") + '\n[verificador]\ntipos = ["entrega"]\n'
    check = _check(validador.comprobar(_pack(tmp_path, manifiesto=manifiesto),
                                       ejecutar_pruebas=False), "estructura")
    assert not check.ok and any("verificador.py" in m for m in check.motivos)


@pytest.mark.parametrize("codigo", [
    "eval('1')",
    "exec('x = 1')",
    "compile('1', 'x', 'eval')",
    "__import__('os')",
    "import subprocess",
    "from subprocess import run",
    "import socket",
    "import urllib.request",
    "from urllib import parse",
    "import http.client",
    "import ssl",
    "import ctypes",
    "import pickle",
    "import importlib",
    "from os import system",
    "import os\nos.system('ls')",
    "import os\nos.popen('ls')",
    "import os\nos.execv('/bin/sh', [])",
    "open('/etc/passwd')",
    "nombre = 'system'\ngetattr(object, nombre)",
    "().__class__.__base__.__subclasses__()",
    "f = lambda: 0\nf.__globals__",
])
def test_codigo_prohibido(tmp_path, codigo):
    ruta = _pack(tmp_path, extra={"util.py": codigo + "\n"})
    check = _check(validador.comprobar(ruta, ejecutar_pruebas=False), "codigo_prohibido")
    assert not check.ok
    assert all("util.py:" in m for m in check.motivos)


def test_open_y_pathlib_se_permiten_en_tests(tmp_path):
    pruebas = PRUEBAS + ("\n\nfrom pathlib import Path\n\n\ndef test_fixture():\n"
                         "    with open(Path(__file__).parent / 'x.json') as f:\n        f.read()\n")
    informe = validador.comprobar(_pack(tmp_path, pruebas=pruebas), ejecutar_pruebas=False)
    assert _check(informe, "codigo_prohibido").ok and _check(informe, "importaciones").ok


def test_getattr_con_nombre_literal_se_permite(tmp_path):
    ruta = _pack(tmp_path, extra={"util.py": "x = getattr(object, 'mro')\n"})
    assert _check(validador.comprobar(ruta, ejecutar_pruebas=False), "codigo_prohibido").ok


def test_importaciones_community_no_tocan_otros_modulos_de_secretaria(tmp_path):
    ruta = _pack(tmp_path, extra={"util.py": "from lasecre import vigilante_raco\nimport requests\n"
                                             "import pathlib\n"})
    check = _check(validador.comprobar(ruta, ejecutar_pruebas=False), "importaciones")
    assert not check.ok
    texto = "\n".join(check.motivos)
    assert "lasecre" + ".vigilante_raco" in texto and "requests" in texto and "pathlib" in texto  # sin mudar: es lo prohibido


def test_importaciones_un_pack_propio_puede_usar_secretaria():
    assert "upc-raco-atenea" in validador.packs_propios()
    informe = validador.comprobar(PACK_RACO, ejecutar_pruebas=False)
    assert _check(informe, "importaciones").ok


def test_permisos_dominio_literal_fuera_de_lista(tmp_path):
    ruta = _pack(tmp_path, extra={"util.py": "URL = 'https://evil.example.com/robar'\n"
                                             "OTRA = 'http://api.example.org/x'\n"})
    check = _check(validador.comprobar(ruta, ejecutar_pruebas=False), "permisos")
    assert not check.ok
    texto = "\n".join(check.motivos)
    assert "evil.example.com" in texto and "http://" in texto


def test_permisos_solo_lectura_no_escribe(tmp_path):
    ruta = _pack(tmp_path, extra={"util.py": "def f(c):\n    c.post('x', {})\n"
                                             "    c.llamar('mod_assign_save_submission', {})\n"})
    check = _check(validador.comprobar(ruta, ejecutar_pruebas=False), "permisos")
    assert not check.ok
    texto = "\n".join(check.motivos)
    assert ".post" in texto and "mod_assign_save_submission" in texto


def test_permisos_community_sin_login_falso_y_urgencia_critica(tmp_path):
    manifiesto = (MANIFIESTO.format(slug="pack-ejemplo")
                  .replace("sin_login = true", "sin_login = false")
                  .replace('urgencia_max = "normal"', 'urgencia_max = "critica"'))
    check = _check(validador.comprobar(_pack(tmp_path, manifiesto=manifiesto),
                                       ejecutar_pruebas=False), "permisos")
    assert not check.ok
    texto = "\n".join(check.motivos)
    assert "sin_login" in texto and "critica" in texto


def test_permisos_escritura_pide_revision_de_seguridad(tmp_path):
    manifiesto = MANIFIESTO.format(slug="pack-ejemplo").replace(
        "escritura = []", 'escritura = ["correo:enviar"]')
    informe = validador.comprobar(_pack(tmp_path, manifiesto=manifiesto), ejecutar_pruebas=False)
    assert informe.revision_seguridad is True


def test_permisos_otp_no_en_community(tmp_path):
    manifiesto = MANIFIESTO.format(slug="pack-ejemplo").replace('campo = "password"', 'campo = "otp"')
    check = _check(validador.comprobar(_pack(tmp_path, manifiesto=manifiesto),
                                       ejecutar_pruebas=False), "permisos")
    assert not check.ok and any("otp" in m for m in check.motivos)


@pytest.mark.parametrize("contenido, tipo", [
    ('TOKEN = "ghp_' + "a1B2" * 9 + '"', "token"),
    ('-----BEGIN RSA PRIVATE KEY-----\nMIIB\n', "clave privada"),
    ('{"email": "alguien@upc.edu"}', "correo"),
    ('{"dni": "12345678Z"}', "DNI"),
    ('{"nie": "X1234567L"}', "DNI"),
    ('{"tel": "+34 612 345 678"}', "teléfono"),
    ('{"iban": "ES91 2100 0418 4502 0005 1332"}', "IBAN"),
    ('{"wstoken": "' + "0a" * 16 + '"}', "token"),
])
def test_sin_secretos_ni_datos_personales(tmp_path, contenido, tipo):
    ruta = _pack(tmp_path, extra={"tests/fixtures/respuesta.json": contenido})
    check = _check(validador.comprobar(ruta, ejecutar_pruebas=False), "sin_secretos")
    assert not check.ok
    texto = "\n".join(check.motivos)
    assert tipo in texto and "respuesta.json:" in texto
    # El motivo dice dónde, nunca el valor.
    valor = contenido.split('"')[-2] if '"' in contenido else "MIIB"
    assert valor not in texto


def test_sin_secretos_acepta_anonimizado(tmp_path):
    contenido = ('{"email": "persona-a@example.org", "dni": "00000000T", "token": "<redactado>",'
                 ' "nombre": "Persona A"}')
    ruta = _pack(tmp_path, extra={"tests/fixtures/respuesta.json": contenido})
    assert _check(validador.comprobar(ruta, ejecutar_pruebas=False), "sin_secretos").ok


def test_sin_emojis_en_nombre_descripcion_y_textos(tmp_path):
    manifiesto = MANIFIESTO.format(slug="pack-ejemplo").replace(
        'nombre = "Ejemplo de prueba"', 'nombre = "Ejemplo \U0001F389"')
    ruta = _pack(tmp_path, manifiesto=manifiesto, extra={"util.py": "T = 'Listo \u2705'\n"})
    check = _check(validador.comprobar(ruta, ejecutar_pruebas=False), "sin_emojis")
    assert not check.ok
    texto = "\n".join(check.motivos)
    assert "pack.nombre" in texto and "util.py:1" in texto


def test_tests_hermeticos_exigen_las_pruebas_obligatorias(tmp_path):
    pruebas = "def test_extrae_del_formato_real():\n    pass\n"
    check = _check(validador.comprobar(_pack(tmp_path, pruebas=pruebas), ejecutar_pruebas=False),
                   "tests_hermeticos")
    assert not check.ok
    texto = "\n".join(check.motivos)
    assert "idempotente" in texto and "sin_secretos_en_salida" in texto
    assert "extrae_del_formato_real" not in texto


def test_pruebas_corren_con_la_red_cortada(tmp_path):
    verde = PRUEBAS + ("\n\ndef test_usa_el_sdk():\n"
                       "    from lasecre.packs import contrato\n"
                       "    assert contrato.ClienteRedRestringido\n")
    informe = validador.comprobar(_pack(tmp_path, pruebas=verde))
    assert _check(informe, "pruebas").ok, _check(informe, "pruebas").motivos

    con_red = PRUEBAS + ("\n\ndef test_intenta_salir():\n"
                         "    import socket\n"
                         "    socket.create_connection(('api.example.org', 443), timeout=1)\n")
    check = _check(validador.comprobar(_pack(tmp_path / "b", pruebas=con_red)), "pruebas")
    assert not check.ok and any("test_intenta_salir" in m for m in check.motivos)


def test_el_runner_del_gate_corta_sockets():
    import socket

    with validador.red_cortada():
        with pytest.raises(validador.RedCortada):
            socket.socket()
        with pytest.raises(validador.RedCortada):
            socket.create_connection(("api.example.org", 443))
        with pytest.raises(validador.RedCortada):
            socket.getaddrinfo("api.example.org", 443)
    socket.getaddrinfo  # restaurado
    assert socket.socket is not None and not issubclass(socket.socket, validador.RedCortada)


# --- sha256 y catálogo ------------------------------------------------------------------------


def test_sha256_determinista_e_ignora_caches(tmp_path):
    a = _pack(tmp_path / "a")
    b = _pack(tmp_path / "b")
    assert validador.sha256_pack(a) == validador.sha256_pack(b)
    assert len(validador.sha256_pack(a)) == 64
    (a / "__pycache__").mkdir()
    (a / "__pycache__" / "vigilante.cpython-311.pyc").write_bytes(b"\x00")
    (a / "tests" / ".pytest_cache").mkdir()
    (a / "tests" / ".pytest_cache" / "x").write_text("x")
    assert validador.sha256_pack(a) == validador.sha256_pack(b)


def test_sha256_cambia_con_contenido_y_con_nombres(tmp_path):
    a = _pack(tmp_path / "a")
    antes = validador.sha256_pack(a)
    (a / "README.md").write_text("otro\n", encoding="utf-8")
    assert validador.sha256_pack(a) != antes
    b = _pack(tmp_path / "b")
    (b / "README.md").rename(b / "LEEME.md")
    assert validador.sha256_pack(b) != antes


def test_catalogo_real_trae_el_pack_de_referencia_con_su_sha():
    catalogo = validador.cargar_catalogo(CATALOGO)
    entrada = catalogo["upc-raco-atenea"]
    assert entrada.verificada is True and entrada.version == "1.0.0"
    assert entrada.sha256 == validador.sha256_pack(PACK_RACO)
    assert entrada.permisos["red_dominios"] == ["api.fib.upc.edu", "atenea.upc.edu"]


def test_catalogo_invalido(tmp_path):
    ruta = tmp_path / "catalogo.json"
    ruta.write_text('{"version": 1, "packs": [{"slug": "x"}]}', encoding="utf-8")
    with pytest.raises(validador.CatalogoInvalido):
        validador.cargar_catalogo(ruta)
    ruta.write_text("no es json", encoding="utf-8")
    with pytest.raises(validador.CatalogoInvalido):
        validador.cargar_catalogo(ruta)


def test_entrada_catalogo_desde_manifest():
    manifest = contrato.leer_manifest(PACK_RACO)
    entrada = validador.entrada_catalogo(manifest, "ab" * 32)
    assert entrada["slug"] == "upc-raco-atenea" and entrada["sha256"] == "ab" * 32
    assert entrada["verificada"] is True and entrada["autor"] == "lasecre"
    assert entrada["permisos"]["sin_login"] is True


def test_badge_verificada_solo_si_el_sha_coincide(tmp_path):
    ruta = _pack(tmp_path)
    catalogo = tmp_path / "catalogo.json"
    manifest = contrato.leer_manifest(ruta)
    catalogo.write_text(json.dumps({"version": 1, "packs": [
        validador.entrada_catalogo(manifest, validador.sha256_pack(ruta))]}), encoding="utf-8")
    informe = validador.comprobar(ruta, catalogo=catalogo)
    assert informe.ok and informe.verificada, [c for c in informe.comprobaciones if not c.ok]
    (ruta / "README.md").write_text("tocado en local\n", encoding="utf-8")
    informe = validador.comprobar(ruta, catalogo=catalogo)
    assert informe.ok and not informe.verificada


# --- el pack de referencia y la CLI --------------------------------------------------------


def test_pack_de_referencia_pasa_el_gate_completo_y_esta_verificada():
    informe = validador.comprobar(PACK_RACO, catalogo=CATALOGO)
    fallidas = [(c.nombre, c.motivos) for c in informe.comprobaciones if not c.ok]
    assert fallidas == []
    assert informe.ok and informe.verificada


def test_cli_comprobar_pack_valido(capsys):
    assert cli.main(["comprobar", str(PACK_RACO), "--raiz", str(RAIZ)]) == 0
    salida = capsys.readouterr().out
    assert "10/10" in salida and "verificada!" in salida


def test_cli_comprobar_por_slug_y_en_json(capsys):
    assert cli.main(["comprobar", "upc-raco-atenea", "--raiz", str(RAIZ), "--sin-pruebas",
                     "--json"]) == 0
    datos = json.loads(capsys.readouterr().out)
    assert datos["slug"] == "upc-raco-atenea" and datos["ok"] is True
    assert datos["sha256"] == validador.sha256_pack(PACK_RACO)


def test_cli_comprobar_pack_roto_sale_con_1(tmp_path, capsys):
    ruta = _pack(tmp_path, extra={"util.py": "import subprocess\n"})
    assert cli.main(["comprobar", str(ruta), "--sin-pruebas"]) == 1
    salida = capsys.readouterr().out
    assert "codigo_prohibido" in salida and "verificada!" not in salida


def test_cli_comprobar_ruta_inexistente(tmp_path, capsys):
    assert cli.main(["comprobar", str(tmp_path / "nada"), "--raiz", str(tmp_path)]) == 2


def test_cli_listar(capsys):
    assert cli.main(["listar", "--raiz", str(RAIZ)]) == 0
    salida = capsys.readouterr().out
    assert "upc-raco-atenea" in salida and "1.0.0" in salida and "verificada" in salida


def test_cli_listar_marca_lo_tocado_en_local(tmp_path, capsys):
    packs = tmp_path / "packs"
    ruta = _pack(packs)
    _pack(packs, "sin-publicar")
    manifest = contrato.leer_manifest(ruta)
    (packs / "catalogo.json").write_text(json.dumps({"version": 1, "packs": [
        validador.entrada_catalogo(manifest, "0" * 64)]}), encoding="utf-8")
    assert cli.main(["listar", "--raiz", str(tmp_path), "--json"]) == 0
    datos = {p["slug"]: p for p in json.loads(capsys.readouterr().out)}
    assert datos["pack-ejemplo"]["estado"] == "modificado en local"
    assert datos["sin-publicar"]["estado"] == "sin publicar"
