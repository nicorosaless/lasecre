"""La app de avisos por APNs: emparejamiento, dispositivos, notificación y cifrado.

El contrato con la app es `docs/plan-avisos-app/contrato-apns.md`. El cifrado
y el JWT viven en `scripts/secre-apns-enviar.py`, que necesita `cryptography`:
en el `.venv` de tests no está, así que esas pruebas corren con el python de
Hermes si existe y se saltan (con el motivo) si no.
"""

from __future__ import annotations

import base64
import importlib.machinery
import importlib.util
import json
import os
import stat
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import pytest

from lasecre import apns

RAIZ = Path(__file__).resolve().parent.parent
SCRIPT = RAIZ / "scripts" / "secre-apns-enviar.py"
PYTHON_HERMES = Path.home() / ".hermes/hermes-agent/venv/bin/python"
AHORA = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)
TOKEN = "ab" * 32
VECTOR = {
    "clave_b64url": "AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8",
    "nonce_hex": "6465666768696a6b6c6d6e6f",
    "aad": "secreavisos/1",
    "claro": "{\"v\":1,\"id\":\"ab12cd34\",\"grupo\":\"ci\",\"titulo\":\"CI rojo\",\"cuerpo\":\"Falla **tests**\",\"urgencia\":\"alta\"}",
    "e_b64": "ZGVmZ2hpamtsbW5vMzmoREPYerxXBn3S+AQIzHChYjm/Tt9QwKPZOJSBn2r3gGLsbmbycIifFx3HYImGOyn3jU9obQqZhMmkn+6HsCrKumK6KhsvoRuIMGX5G8xGVD1B1aLoqLyYV+ZBMS89+hCwA1ONNWmcCW3m8xj4n/vW+3E=",
}


def push(**cambios) -> dict:
    datos = {"title": "CI rojo en main", "subtitle": "CI", "markdown": "Falla **tests**",
             "group": "ci", "icon": "https://x/ci.png", "level": "timeSensitive",
             "id": "s0123456789abcdef0123", "aviso": "ab12cd34", "url": "secreavisos://a/ab12cd34"}
    datos.update(cambios)
    return datos


# --- emparejamiento ------------------------------------------------------------------


def test_el_emparejamiento_se_crea_una_vez_con_0600(tmp_path):
    ruta = tmp_path / "cfg" / "avisos-clave"
    primero = apns.emparejamiento(ruta)
    assert stat.S_IMODE(ruta.stat().st_mode) == 0o600
    assert len(primero.clave) == 32 and len(apns.de_b64url(primero.token)) == 32
    assert apns.emparejamiento(ruta) == primero
    crudo = json.loads(ruta.read_text())
    assert set(crudo) == {"clave", "token"} and "=" not in crudo["clave"]
    assert "clave" not in repr(primero) and primero.token not in repr(primero)


def test_sin_fichero_o_roto_no_hay_emparejamiento(tmp_path):
    assert apns.leer_emparejamiento(tmp_path / "no") is None
    (tmp_path / "roto").write_text("{\"clave\": \"corta\", \"token\": \"x\"}")
    assert apns.leer_emparejamiento(tmp_path / "roto") is None


def test_el_enlace_de_emparejar_lleva_clave_token_y_base(tmp_path, monkeypatch):
    from lasecre import instancia

    monkeypatch.delenv("SECRETARIA_PAGINAS_URL", raising=False)
    instancia.cambiar(tmp_path / "estado", url="https://caja.ejemplo.ts.net:8469")
    monkeypatch.setattr(apns, "_url_instancia", lambda: instancia.url_publica(tmp_path / "estado"))
    emp = apns.emparejamiento(tmp_path / "c")
    enlace = apns.enlace_emparejar(emp)
    assert enlace.startswith("secreavisos://emparejar?clave=" + apns.b64url(emp.clave))
    assert f"&token={emp.token}&" in enlace
    assert enlace.endswith("&base=https%3A%2F%2Fcaja.ejemplo.ts.net%3A8469")


# --- dispositivos --------------------------------------------------------------------


def test_los_dispositivos_se_registran_actualizan_y_quitan(tmp_path):
    d = apns.Dispositivos(tmp_path)
    d.registrar(TOKEN.upper(), "produccion", nombre="iPhone", ahora=AHORA)
    d.registrar(TOKEN, "sandbox", version="1.0 (2)", ahora=AHORA.replace(hour=13))
    [(token, datos)] = d.todos().items()
    assert token == TOKEN and datos["entorno"] == "sandbox"
    assert datos["alta"] == "2026-11-30T12:00:00Z" and datos["visto"] == "2026-11-30T13:00:00Z"
    assert stat.S_IMODE(d.ruta.stat().st_mode) == 0o600
    assert d.quitar(TOKEN) and d.todos() == {}


@pytest.mark.parametrize("apns_, entorno", [("zz", "produccion"), (TOKEN, "debug"), ("", "sandbox")])
def test_un_dispositivo_que_no_vale_no_se_guarda(tmp_path, apns_, entorno):
    with pytest.raises(ValueError):
        apns.Dispositivos(tmp_path).registrar(apns_, entorno)


# --- la notificación -----------------------------------------------------------------


@pytest.mark.parametrize("nivel, interrupcion, sonido, relevancia, urgencia, prioridad", [
    ("passive", "passive", None, 0.2, "baja", "5"),
    ("active", "active", "default", 0.5, "normal", "10"),
    ("timeSensitive", "time-sensitive", "default", 0.8, "alta", "10"),
    ("critical", "time-sensitive", "critica.caf", 1.0, "critica", "10"),
])
def test_las_urgencias_del_contrato(nivel, interrupcion, sonido, relevancia, urgencia, prioridad):
    envio = apns.envio_alerta(push(level=nivel), ahora=AHORA)
    aps = envio["cuerpo"]["aps"]
    assert aps["interruption-level"] == interrupcion and aps["relevance-score"] == relevancia
    assert aps.get("sound") == sonido
    assert envio["cabeceras"]["apns-priority"] == prioridad
    assert json.loads(envio["claro"])["urgencia"] == urgencia


def test_la_alerta_en_claro_es_generica_y_el_aviso_va_dentro():
    envio = apns.envio_alerta(push(copy="123456", ttl=900), fuente={"nombre": "Gmail"}, ahora=AHORA)
    cuerpo = envio["cuerpo"]
    assert cuerpo == {"aps": {"alert": {"title": "Avisos", "body": "Aviso nuevo"},
                              "mutable-content": 1, "thread-id": "secre", "category": "aviso",
                              "interruption-level": "time-sensitive", "sound": "default",
                              "relevance-score": 0.8}, "v": 1}
    assert "CI rojo" not in json.dumps(cuerpo) and "123456" not in json.dumps(cuerpo)
    assert envio["cabeceras"] == {"apns-topic": "com.nicorosales.secreavisos",
                                  "apns-push-type": "alert", "apns-priority": "10",
                                  "apns-collapse-id": "s0123456789abcdef0123",
                                  "apns-expiration": str(int(AHORA.timestamp()) + 900)}
    claro = json.loads(envio["claro"])
    assert claro == {"v": 1, "id": "ab12cd34", "colapso": "s0123456789abcdef0123", "grupo": "ci",
                     "nombre_grupo": "CI", "titulo": "CI rojo en main", "subtitulo": "CI",
                     "cuerpo": "Falla **tests**", "urgencia": "alta",
                     "url": "secreavisos://a/ab12cd34", "fuente": {"nombre": "Gmail"},
                     "copiar": "123456", "truncado": False, "ts": "2026-11-30T12:00:00Z"}


def test_agrupar_por_grupo_cambia_el_thread_id():
    assert apns.envio_alerta(push(), agrupar="grupo")["cuerpo"]["aps"]["thread-id"] == "secre.ci"
    assert apns.hilo("ci", "todo") == "secre"


def test_un_cuerpo_largo_se_recorta_por_palabra_y_cabe_cifrado():
    largo = " ".join(f"palabra{i}" for i in range(2000))
    envio = apns.envio_alerta(push(markdown=largo), ahora=AHORA)
    claro = json.loads(envio["claro"])
    assert claro["truncado"] is True and claro["cuerpo"].endswith("…")
    assert largo.startswith(claro["cuerpo"][:-1]) and claro["cuerpo"][-2].isdigit()
    # El tamaño real: `e` es base64 de 12 + claro + 16 bytes.
    e = base64.b64encode(b"\0" * (12 + len(envio["claro"].encode()) + 16)).decode()
    final = apns.serializar({**envio["cuerpo"], "e": e}).encode()
    assert len(final) <= apns.TOPE
    assert apns.TOPE - len(final) < 200  # no recorta de más


def test_lo_corto_no_se_recorta():
    claro = json.loads(apns.envio_alerta(push(markdown="ñ" * 100), ahora=AHORA)["claro"])
    assert claro["truncado"] is False and claro["cuerpo"] == "ñ" * 100


def test_borrar_es_un_push_de_fondo():
    envio = apns.envio_borrar(["s1"])
    assert envio == {"cabeceras": {"apns-topic": "com.nicorosales.secreavisos",
                                   "apns-push-type": "background", "apns-priority": "5"},
                     "cuerpo": {"aps": {"content-available": 1}, "v": 1, "borrar": ["s1"]},
                     "claro": None}


# --- el cuerpo sin las coletillas de Bark --------------------------------------------


def _correo(**cambios):
    from lasecre import eventos

    datos = dict(clave="gmail:hilo1", origen="correo", grupo="correo", titulo="Factura de luz",
                 resumen="Te llega la factura de noviembre",
                 url_externa="https://mail.google.com/mail/u/0/#inbox/hilo1")
    datos.update(cambios)
    return eventos.Evento(**datos)


def test_el_cuerpo_de_la_app_no_lleva_abrir_en_ni_hablar_con_la_secre():
    from lasecre import pushes

    bark = pushes.push(_correo(), id_="s1", nivel="active", bot="secre_bot", short_id="ab12cd34",
                       app="secreavisos")
    # Bark sigue llevando la línea de enlaces.
    assert "[Abrir en Gmail](" in bark["markdown"]
    assert "[Hablar con la secre](https://t.me/secre_bot?start=ev_ab12cd34)" in bark["markdown"]
    claro = apns.envio_alerta(bark, ahora=AHORA)["claro"]
    assert "Abrir en" not in claro and "Hablar con la secre" not in claro and "t.me" not in claro
    assert json.loads(claro)["cuerpo"] == "Te llega la factura de noviembre"


def test_los_enlaces_del_detalle_se_quedan():
    from lasecre import pushes

    detalle = "Mira [Abrir en GitHub](https://github.com/x/y/pull/1) y la [factura](https://x.es/f)"
    bark = pushes.push(_correo(detalle_md=detalle), id_="s1", nivel="active", bot="secre_bot",
                       short_id="ab12cd34")
    cuerpo = json.loads(apns.envio_alerta(bark, ahora=AHORA)["claro"])["cuerpo"]
    assert cuerpo == "Te llega la factura de noviembre\n\n" + detalle
    # Un último párrafo que no son solo los enlaces de `markdown()` no se toca.
    solo = "[Abrir en GitHub](https://github.com/x) · [otra cosa](https://x.es)"
    assert pushes.sin_enlaces("Hola\n\n" + solo) == "Hola\n\n" + solo
    assert pushes.sin_enlaces("[Hablar con la secre](https://t.me/b)") == ""


def test_sin_enlaces_es_lo_que_markdown_hace_sin_ellos():
    from lasecre import pushes

    for evento in (_correo(), _correo(resumen="", detalle_md="**Ojo** (a) [b](https://c.es/d)"),
                   _correo(url_externa="https://x.es/a_(b)", resumen="")):
        con = pushes.markdown(evento, secre="https://t.me/secre_bot?start=ev_ab12cd34")
        sin = pushes.markdown(evento, secre="https://t.me/b", enlaces=False)
        assert "Abrir en" in con and "Abrir en" not in sin
        assert (pushes.sin_enlaces(con) or pushes.escapar(evento.titulo)) == sin


def test_un_cuerpo_que_solo_eran_enlaces_vale_el_titulo():
    from lasecre import pushes

    bark = pushes.push(_correo(resumen="", titulo="Factura *luz*"), id_="s1", nivel="active",
                       bot="secre_bot", short_id="ab12cd34")
    assert bark["markdown"].startswith("[Abrir en Gmail]")
    assert json.loads(apns.envio_alerta(bark, ahora=AHORA)["claro"])["cuerpo"] == "Factura \\*luz\\*"


# --- el emisor -----------------------------------------------------------------------


class EmisorFalso:
    def __init__(self, estado=200, razon=""):
        self.llamadas = []
        self.estado, self.razon = estado, razon

    def enviar(self, clave, envios):
        self.llamadas.append((clave, envios))
        return [{"apns": e["apns"], "estado": self.estado, "razon": self.razon} for e in envios]


def test_mandar_va_a_cada_dispositivo_y_quita_los_muertos(tmp_path):
    d = apns.Dispositivos(tmp_path)
    d.registrar(TOKEN, "produccion")
    d.registrar("cd" * 32, "sandbox")
    emp = apns.emparejamiento(tmp_path / "c")
    emisor = EmisorFalso(410, "Unregistered")
    resultados = apns.mandar(apns.envio_borrar(["s1"]), emisor=emisor, emp=emp, dispositivos=d)
    [(clave, envios)] = emisor.llamadas
    assert clave == emp.clave and {e["entorno"] for e in envios} == {"produccion", "sandbox"}
    assert len(resultados) == 2 and d.todos() == {}


def test_el_emisor_por_defecto_pasa_todo_por_stdin(tmp_path):
    falso = tmp_path / "enviar.py"
    falso.write_text("import json, sys\nentrada = json.load(sys.stdin)\n"
                     "print(json.dumps({'resultados': [{'apns': e['apns'], 'estado': 200, "
                     "'razon': '', 'argv': sys.argv[1:]} for e in entrada['envios']]}))\n")
    emisor = apns.EmisorScript(python=os.environ.get("PYTHON", "python3"), script=falso)
    [resultado] = emisor.enviar(b"k" * 32, [{"apns": TOKEN, "entorno": "sandbox"}])
    assert resultado["estado"] == 200 and resultado["argv"] == []


def test_el_emisor_que_falla_no_deja_ver_la_clave(tmp_path):
    falso = tmp_path / "enviar.py"
    falso.write_text("import sys\nsys.stdin.read()\nprint('{\"error\": \"sin p8\"}')\nsys.exit(2)\n")
    emisor = apns.EmisorScript(python="python3", script=falso)
    with pytest.raises(apns.ApnsError) as error:
        emisor.enviar(b"k" * 32, [])
    assert "sin p8" in str(error.value) and apns.b64url(b"k" * 32) not in str(error.value)


# --- el script: cifrado, JWT y curl ----------------------------------------------------


def cargar_script():
    cargador = importlib.machinery.SourceFileLoader("secre_apns_enviar", str(SCRIPT))
    spec = importlib.util.spec_from_loader("secre_apns_enviar", cargador)
    modulo = importlib.util.module_from_spec(spec)
    cargador.exec_module(modulo)
    return modulo


def test_la_config_de_curl_no_va_en_argv_y_escapa_comillas():
    s = cargar_script()
    config = s.config_curl("https://api.sandbox.push.apple.com/3/device/" + TOKEN,
                           {"apns-topic": "com.nicorosales.secreavisos"}, '{"a":"b\\"c"}', "JWT.X.Y")
    assert 'header = "authorization: bearer JWT.X.Y"' in config
    assert 'data-binary = "{\\"a\\":\\"b\\\\\\"c\\"}"' in config and "http2" in config
    with pytest.raises(s.Fallo):
        s.config_curl("u", {"apns-topic": "x\r\ninyectada: 1"}, "{}", "j")


def test_el_script_manda_cada_envio_y_lee_la_razon():
    s = cargar_script()
    vistos = []

    def transporte(config):
        vistos.append(config)
        return (410, '{"reason":"Unregistered"}') if "sandbox" in config else (200, "")

    resultados = s.enviar({"clave": VECTOR["clave_b64url"], "envios": [
        {"apns": TOKEN, "entorno": "produccion", "cabeceras": {}, "cuerpo": {"v": 1}, "claro": None},
        {"apns": "cd" * 32, "entorno": "sandbox", "cabeceras": {}, "cuerpo": {"v": 1}, "claro": None},
        {"apns": "no", "entorno": "sandbox"},
    ]}, transporte=transporte, token_jwt="j")
    assert [r["estado"] for r in resultados] == [200, 410, 0]
    assert resultados[1]["razon"] == "Unregistered" and resultados[2]["razon"] == "DispositivoNoValido"
    assert "https://api.push.apple.com/3/device/" + TOKEN in vistos[0]


def test_el_equipo_sale_del_env_sin_ejecutarlo(tmp_path):
    s = cargar_script()
    env = tmp_path / "appstore.env"
    env.write_text("ASC_KEY_ID=X\nexport ASC_TEAM_ID='ABCDE12345'\n")
    assert s.equipo(env) == "ABCDE12345"
    env.write_text("ASC_TEAM_ID=$(rm -rf /)\n")
    with pytest.raises(s.Fallo):
        s.equipo(env)


_PRUEBA_CRIPTO = r"""
import base64, importlib.machinery, importlib.util, json, sys, time
from pathlib import Path
cargador = importlib.machinery.SourceFileLoader("s", sys.argv[1])
spec = importlib.util.spec_from_loader("s", cargador)
s = importlib.util.module_from_spec(spec); cargador.exec_module(s)
v = json.loads(sys.argv[2])
clave = s._de_b64url(v["clave_b64url"])
assert s.descifrar(clave, v["e_b64"]).decode() == v["claro"]
assert s.cifrar(clave, v["claro"].encode(), bytes.fromhex(v["nonce_hex"])) == v["e_b64"]
e = s.cifrar(clave, b"hola")
assert s.descifrar(clave, e) == b"hola" and base64.b64decode(e)[:12] != bytes.fromhex(v["nonce_hex"])
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
privada = ec.generate_private_key(ec.SECP256R1())
pem = privada.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                            serialization.NoEncryption())
p8 = Path(sys.argv[3]) / "k.p8"; p8.write_bytes(pem)
cache = Path(sys.argv[3]) / "jwt"
t1 = s.jwt(1000.0, cache=cache, clave_p8=p8, kid="KID1234567", iss="TEAM123456")
assert s.jwt(1000.0 + 49 * 60, cache=cache, clave_p8=p8, kid="KID1234567", iss="TEAM123456") == t1
t2 = s.jwt(1000.0 + 51 * 60, cache=cache, clave_p8=p8, kid="KID1234567", iss="TEAM123456")
assert t2 != t1 and (cache.stat().st_mode & 0o777) == 0o600
cab, datos, firma = t1.split(".")
assert json.loads(s._de_b64url(cab)) == {"alg": "ES256", "kid": "KID1234567"}
assert json.loads(s._de_b64url(datos)) == {"iss": "TEAM123456", "iat": 1000}
crudo = s._de_b64url(firma); assert len(crudo) == 64
der = encode_dss_signature(int.from_bytes(crudo[:32], "big"), int.from_bytes(crudo[32:], "big"))
privada.public_key().verify(der, f"{cab}.{datos}".encode(), ec.ECDSA(hashes.SHA256()))
print("ok")
"""


def test_el_cifrado_y_el_jwt_del_script_con_cryptography(tmp_path):
    """El vector del contrato, ida y vuelta, y un JWT ES256 verificable."""
    try:
        import cryptography  # noqa: F401

        python = os.sys.executable
    except ImportError:
        if not PYTHON_HERMES.exists():
            pytest.skip("sin `cryptography` en el .venv ni el python de Hermes: no se prueba el cifrado")
        python = str(PYTHON_HERMES)
    proceso = subprocess.run([python, "-I", "-c", _PRUEBA_CRIPTO, str(SCRIPT), json.dumps(VECTOR),
                              str(tmp_path)], capture_output=True, text=True, timeout=60)
    assert proceso.returncode == 0, proceso.stderr[-800:]
    assert proceso.stdout.strip() == "ok"


def test_el_vector_cabe_en_el_calculo_de_tamano():
    # `largo_cifrado` cuadra con el `e` del contrato.
    assert apns.largo_cifrado(VECTOR["claro"]) == len(VECTOR["e_b64"])


_REGISTRAR = r"""
import sys
from lasecre import apns
d = apns.Dispositivos(ruta=sys.argv[1])
for i in range(int(sys.argv[3])):
    d.registrar(f"{int(sys.argv[2]):02x}{i:02x}" + "ab" * 30, "sandbox")
"""


def test_registrar_desde_varios_procesos_no_pierde_dispositivos(tmp_path):
    ruta = tmp_path / "dispositivos-avisos.json"
    procesos = [subprocess.Popen([os.sys.executable, "-c", _REGISTRAR, str(ruta), str(n), "6"],
                                 cwd=RAIZ) for n in range(6)]
    assert all(p.wait(timeout=60) == 0 for p in procesos)
    assert len(apns.Dispositivos(ruta=ruta).todos()) == 36
    assert stat.S_IMODE(ruta.with_suffix(".lock").stat().st_mode) == 0o600


def test_la_cache_del_jwt_no_sigue_un_enlace_ni_deja_temporales(tmp_path):
    s = cargar_script()
    victima = tmp_path / "victima"
    victima.write_text("intacta")
    cache = tmp_path / "apns-jwt"
    # El temporal de antes tenía nombre fijo: un enlace ahí escribía en otro fichero.
    (tmp_path / f".apns-jwt.{os.getpid()}.tmp").symlink_to(victima)
    s._escribir_0600(cache, "jwt")
    assert victima.read_text() == "intacta" and cache.read_text() == "jwt"
    assert stat.S_IMODE(cache.stat().st_mode) == 0o600
    assert sorted(p.name for p in tmp_path.iterdir()) == [f".apns-jwt.{os.getpid()}.tmp",
                                                          "apns-jwt", "victima"]


def test_naru_reemplaza_token_y_cifra_por_dispositivo(tmp_path, monkeypatch):
    monkeypatch.setattr(apns.Dispositivos, "destinos", apns.Dispositivos.todos)
    d = apns.Dispositivos(tmp_path)
    emp = apns.Emparejamiento(b"c"*32, "t"*43)
    d.registrar("a"*64, "produccion", app=apns.TOPIC)
    for token in ("b"*64, "c"*64):
        d.registrar(token, "produccion", app=apns.NARU, dispositivo="d_12345678")
    assert set(d.todos()) == {"a"*64, "c"*64}
    llamadas = []

    class Emisor:
        def enviar(self, clave, envios):
            [e] = envios
            llamadas.append((clave, e["cabeceras"]["apns-topic"]))
            return [{"estado": 410 if e["apns"].startswith("c") else 200, "apns": e["apns"]}]

    envio = apns.envio_alerta({"title": "Ensayo", "id": "ensayo"})
    apns.mandar(envio, emisor=Emisor(), emp=emp, dispositivos=d)
    assert llamadas == [(apns.clave_naru(emp, "d_12345678"), apns.NARU)]
    assert llamadas[0][0] != emp.clave
    assert envio["cabeceras"]["apns-topic"] == apns.TOPIC
    assert list(d.todos()) == ["a"*64]


def test_naru_un_solo_destino_y_baja(tmp_path, monkeypatch):
    monkeypatch.setattr(apns.Dispositivos, "destinos", apns.Dispositivos.todos)
    d = apns.Dispositivos(tmp_path)
    d.registrar("a"*64, "produccion", app=apns.TOPIC)
    d.registrar("b"*64, "produccion", app=apns.NARU, dispositivo="d_12345678")
    class Emisor:
        def enviar(self, clave, envios):
            assert [e["apns"] for e in envios] == ["b"*64]
            return [{"estado": 200}]
    apns.mandar(apns.envio_alerta({"title":"Ensayo"}), emisor=Emisor(),
                emp=apns.Emparejamiento(b"c"*32, "t"*43), dispositivos=d)
    d.desvincular("d_12345678")
    assert list(d.todos()) == ["a"*64]


@pytest.mark.parametrize("nivel", ["active", "timeSensitive", "critical"])
@pytest.mark.parametrize("version,estado", [
    ("", 200), ("202612121042", 200), ("202612121144", 200), ("202612121145", 410),
    ("invalida", 200), ("202612151050", 500),
])
def test_las_alertas_solo_van_a_la_secre_nunca_a_avisos(tmp_path, monkeypatch, nivel, version,
                                                        estado):
    """19-12-2026: todos los avisos por La secre. Avisos no recibe
    ninguna alerta, ni de respaldo, aunque Naru falle o sea una build antigua."""
    monkeypatch.setattr(apns.Dispositivos, "destinos", apns.Dispositivos.todos)
    d = apns.Dispositivos(tmp_path)
    d.registrar("a"*64, "produccion", app=apns.TOPIC)
    d.registrar("b"*64, "produccion", app=apns.NARU, version=version, dispositivo="d_12345678")
    temas = []
    class Emisor:
        def enviar(self, clave, envios):
            temas.extend(e["cabeceras"]["apns-topic"] for e in envios)
            return [{"estado": estado, "apns": e["apns"]} for e in envios]
    apns.mandar(apns.envio_alerta(push(level=nivel)), emisor=Emisor(),
                emp=apns.Emparejamiento(b"c"*32, "t"*43), dispositivos=d)
    assert temas == [apns.NARU]


def test_si_la_secre_falla_avisos_no_recibe_la_alerta_y_el_error_sube(tmp_path, monkeypatch):
    monkeypatch.setattr(apns.Dispositivos, "destinos", apns.Dispositivos.todos)
    d = apns.Dispositivos(tmp_path)
    d.registrar("a"*64, "produccion", app=apns.TOPIC)
    d.registrar("b"*64, "produccion", app=apns.NARU, dispositivo="d_12345678")
    temas = []
    class Emisor:
        def enviar(self, clave, envios):
            temas.extend(e["cabeceras"]["apns-topic"] for e in envios)
            raise apns.ApnsError("sin red")
    with pytest.raises(apns.ApnsError):
        apns.mandar(apns.envio_alerta(push()), emisor=Emisor(),
                    emp=apns.Emparejamiento(b"c"*32, "t"*43), dispositivos=d)
    assert temas == [apns.NARU]


def test_solo_avisos_emparejado_no_recibe_alertas(tmp_path):
    d = apns.Dispositivos(tmp_path)
    d.registrar("a"*64, "produccion", app=apns.TOPIC)
    class Emisor:
        def enviar(self, clave, envios):
            raise AssertionError("ninguna alerta a Avisos")
    assert apns.mandar(apns.envio_alerta(push()), emisor=Emisor(),
                       emp=apns.Emparejamiento(b"c"*32, "t"*43), dispositivos=d) == []


def test_borrar_sigue_limpiando_avisos_antiguos(tmp_path, monkeypatch):
    """El push de fondo sin contenido que retira notificaciones viejas de Avisos
    es inofensivo: sigue saliendo para que no queden avisos resueltos en pantalla."""
    monkeypatch.setattr(apns.Dispositivos, "destinos", apns.Dispositivos.todos)
    d = apns.Dispositivos(tmp_path)
    emp = apns.Emparejamiento(b"c"*32, "t"*43)
    d.registrar("a"*64, "produccion", app=apns.TOPIC)
    d.registrar("b"*64, "produccion", app=apns.NARU, dispositivo="d_12345678")
    llamadas = []
    class Emisor:
        def enviar(self, clave, envios):
            llamadas.extend((clave, e["cabeceras"]["apns-topic"], e["claro"]) for e in envios)
            return [{"estado": 200} for _ in envios]
    apns.mandar(apns.envio_borrar(["x"]), emisor=Emisor(), emp=emp, dispositivos=d)
    assert llamadas == [(apns.clave_naru(emp, "d_12345678"), apns.NARU, None),
                        (emp.clave, apns.TOPIC, None)]


# --- de dónde salen el python, la clave, el kid y el equipo (instalación de un amigo) -------


def test_el_emisor_usa_el_python_del_propio_venv(tmp_path, monkeypatch):
    """Sin `~/.hermes`: el python que corre la secre (su venv trae `cryptography`)."""
    import sys

    monkeypatch.delenv("SECRE_HERMES", raising=False)
    assert apns.EmisorScript().python == Path(sys.executable)
    venv = tmp_path / "venv"
    (venv / "bin").mkdir(parents=True)
    (venv / "bin" / "python").write_text("")
    monkeypatch.setenv("SECRE_HERMES", str(venv))
    assert apns.EmisorScript().python == venv / "bin" / "python"
    monkeypatch.setenv("SECRE_HERMES", str(tmp_path / "no-existe"))
    assert apns.EmisorScript().python == Path(sys.executable)


def test_el_emisor_le_dice_al_script_su_raiz(tmp_path):
    falso = tmp_path / "enviar.py"
    falso.write_text("import json, sys\nentrada = json.load(sys.stdin)\n"
                     "print(json.dumps({'resultados': [{'apns': '', 'estado': 200, 'razon': entrada.get('raiz')}]}))\n")
    [r] = apns.EmisorScript(python="python3", script=falso, raiz=tmp_path / "estado").enviar(b"k" * 32, [])
    assert r["razon"] == str(tmp_path / "estado")


def _instancia_con_clave(tmp_path, monkeypatch):
    from lasecre import clave_apns
    from tests.test_clave_apns import pem_ec

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    raiz = tmp_path / "estado"
    raiz.mkdir()
    origen = tmp_path / "AuthKey_ABCDE12345.p8"
    origen.write_bytes(pem_ec())
    clave_apns.instalar(origen, raiz, equipo="TEAM123456", topic="com.ejemplo.app")
    return raiz


def test_el_script_toma_la_clave_de_la_instancia(tmp_path, monkeypatch):
    s = cargar_script()
    monkeypatch.setenv("SECRETARIA_LEGADO", str(tmp_path / "no-hay-legado.json"))
    raiz = _instancia_con_clave(tmp_path, monkeypatch)
    c = s.credencial(str(raiz))
    carpeta = tmp_path / "config" / "lasecre" / "apns"
    assert c == {"p8": carpeta / "AuthKey_ABCDE12345.p8", "kid": "ABCDE12345", "equipo": "TEAM123456",
                 "cache": carpeta / "jwt.json"}


def test_sin_clave_ni_legado_el_script_dice_como_ponerla(tmp_path, monkeypatch):
    s = cargar_script()
    monkeypatch.setenv("SECRETARIA_LEGADO", str(tmp_path / "no-hay-legado.json"))
    for var in ("SECRETARIA_APNS_P8", "SECRETARIA_APPSTORE_ENV", "SECRETARIA_APNS_KID"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    (tmp_path / "estado").mkdir()
    with pytest.raises(s.Fallo) as fallo:
        s.credencial(str(tmp_path / "estado"))
    assert "secre setup apns" in str(fallo.value)


def test_el_respaldo_legado_solo_si_existe(tmp_path, monkeypatch):
    """La caja del autor antes de `secre setup apns`: `config/legado-autor.json` (no sale al público)."""
    from tests.test_clave_apns import pem_ec

    s = cargar_script()
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    for var in ("SECRETARIA_APNS_P8", "SECRETARIA_APPSTORE_ENV", "SECRETARIA_APNS_KID"):
        monkeypatch.delenv(var, raising=False)
    (tmp_path / "estado").mkdir()
    p8 = tmp_path / "APNs_KID9876543.p8"
    p8.write_bytes(pem_ec())
    env = tmp_path / "appstore.env"
    env.write_text("ASC_TEAM_ID=EQUIPO9876\n")
    legado = tmp_path / "legado.json"
    legado.write_text(json.dumps({"apns": {"p8": str(p8), "appstore_env": str(env), "jwt": str(tmp_path / "jwt")}}))
    monkeypatch.setenv("SECRETARIA_LEGADO", str(legado))
    assert s.credencial(str(tmp_path / "estado")) == {"p8": p8, "kid": "KID9876543", "equipo": "EQUIPO9876",
                                                      "cache": tmp_path / "jwt"}
    p8.unlink()  # el json sin el .p8 no sirve: vuelve el error de siempre
    with pytest.raises(s.Fallo):
        s.credencial(str(tmp_path / "estado"))


def test_la_instancia_gana_al_legado(tmp_path, monkeypatch):
    s = cargar_script()
    raiz = _instancia_con_clave(tmp_path, monkeypatch)
    legado = tmp_path / "legado.json"
    legado.write_text(json.dumps({"apns": {"p8": str(tmp_path / "AuthKey_ABCDE12345.p8"), "appstore_env": "/x"}}))
    monkeypatch.setenv("SECRETARIA_LEGADO", str(legado))
    assert s.credencial(str(raiz))["kid"] == "ABCDE12345"


def test_el_script_no_lleva_rutas_ni_ids_del_autor():
    texto = SCRIPT.read_text(encoding="utf-8")
    for trozo in (".config/" + "agents", "/asc/", "secretaria" + "-upc", ".hermes"):
        assert trozo not in texto
    import re as _re
    assert not _re.search(r'KID = "[A-Z0-9]{10}"', texto)


def test_el_servidor_de_apns_se_puede_cambiar_para_probar(monkeypatch):
    s = cargar_script()
    vistos = []
    monkeypatch.setenv("LASECRE_APNS_URL", "http://127.0.0.1:9")
    s.enviar({"clave": VECTOR["clave_b64url"], "envios": [
        {"apns": TOKEN, "entorno": "produccion", "cabeceras": {}, "cuerpo": {"v": 1}, "claro": None}]},
        transporte=lambda c: vistos.append(c) or (200, ""), token_jwt="j")
    assert 'url = "http://127.0.0.1:9/3/device/' + TOKEN in vistos[0]
