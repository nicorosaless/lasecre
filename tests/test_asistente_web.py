"""La web de bienvenida (`GET /` y `POST /api/setup/<paso>` del enlace): solo el dueño."""

from __future__ import annotations

import json

import pytest

from lasecre import asistente_web, instancia, setup
from tests.test_setup import CLAVE_COMPOSIO, CLAVE_MODELO, ent  # noqa: F401  (fixture)

DUENO = {"tailscale-user-login": "marta@example.com", "tailscale-user-name": "Marta Pérez"}
JSON = {"content-type": "application/json"}


def pedir(ent, metodo="GET", ruta="/", cabeceras=None, cuerpo=b"", ip="100.64.0.7"):
    return asistente_web.manejar(metodo, ruta, cabeceras or {}, cuerpo, ip, entorno=ent)


def local(ent, metodo="GET", ruta="/", cabeceras=None, cuerpo=b""):
    return pedir(ent, metodo, ruta, cabeceras, cuerpo, ip="127.0.0.1")


def post(ent, paso, datos, cabeceras=None, ip="127.0.0.1"):
    return pedir(ent, "POST", f"/api/setup/{paso}", {**JSON, **(cabeceras or {})},
                 json.dumps(datos).encode(), ip=ip)


def cuerpo_json(respuesta):
    return json.loads(respuesta[2])


@pytest.mark.parametrize("metodo,ruta", [("GET", "/salud"), ("POST", "/api/emparejar"), ("GET", "/api/setup/x"),
                                         ("POST", "/"), ("GET", "/api/instancia")])
def test_lo_que_no_es_suyo_lo_deja_pasar(ent, metodo, ruta):  # noqa: F811
    assert local(ent, metodo, ruta) is None


def test_peticion_local_directa_ve_la_web(ent):  # noqa: F811
    estado, tipo, html = local(ent)
    assert estado == 200 and tipo.startswith("text/html")
    texto = html.decode()
    assert "La secre" in texto and "Naru" not in texto and "prefers-color-scheme" in texto and "<script src" not in texto
    for paso in setup.PASOS:
        assert f'id="paso-{paso}"' in texto


def test_la_query_no_cambia_la_ruta(ent):  # noqa: F811
    assert local(ent, ruta="/?x=1")[0] == 200


@pytest.mark.parametrize("ip", ["127.0.0.1", "::1", "::ffff:127.0.0.1"])
def test_loopback_en_todas_sus_formas(ent, ip):  # noqa: F811
    assert pedir(ent, ip=ip)[0] == 200


@pytest.mark.parametrize("cabecera", ["x-forwarded-for", "forwarded", "x-real-ip", "x-forwarded-host",
                                      "x-forwarded-proto"])
def test_local_con_cabeceras_de_proxy_no_cuenta_como_local(ent, cabecera):  # noqa: F811
    assert local(ent, cabeceras={cabecera: "1.2.3.4"})[0] == 403


def test_de_fuera_sin_login_no_entra(ent):  # noqa: F811
    assert pedir(ent)[0] == 403


def test_el_primer_login_reclama_la_instancia(ent):  # noqa: F811
    assert pedir(ent, cabeceras=DUENO)[0] == 200
    inst = instancia.leer(ent.raiz)
    assert (inst.dueno_login, inst.dueno_nombre) == ("marta@example.com", "Marta Pérez")
    assert pedir(ent, cabeceras={"tailscale-user-login": "otro@example.com"})[0] == 403
    assert pedir(ent, cabeceras=DUENO)[0] == 200


def test_el_dueno_entra_y_otro_no(ent):  # noqa: F811
    instancia.cambiar(ent.raiz, dueno_login="marta@example.com")
    assert pedir(ent, cabeceras=DUENO)[0] == 200
    assert pedir(ent, cabeceras={"tailscale-user-login": "otro@example.com"})[0] == 403
    assert post(ent, "estado", {}, {"tailscale-user-login": "otro@example.com"}, ip="100.64.0.7")[0] == 403


def test_todo_va_escapado(ent):  # noqa: F811
    instancia.cambiar(ent.raiz, dueno_login="x@y.z", dueno_nombre="<script>alert(1)</script>")
    html = local(ent)[2].decode()
    assert "<script>alert(1)" not in html and "&lt;script&gt;alert(1)" in html


def test_post_composio_guarda_la_clave_sin_devolverla(ent):  # noqa: F811
    estado, tipo, cuerpo = post(ent, "composio", {"clave": CLAVE_COMPOSIO})
    assert estado == 200 and tipo.startswith("application/json")
    datos = json.loads(cuerpo)
    assert datos["paso"] == "composio" and datos["estado"] == "hecho"
    assert CLAVE_COMPOSIO not in cuerpo.decode()
    assert setup.leer_env(ent.env)["COMPOSIO_API_KEY"] == CLAVE_COMPOSIO


def test_post_modelo_con_clave(ent):  # noqa: F811
    datos = cuerpo_json(post(ent, "modelo", {"proveedor": "anthropic", "modelo": "claude-opus-5-5",
                                             "clave": CLAVE_MODELO}))
    assert datos["estado"] == "hecho"
    assert setup.leer_env(ent.env)["ANTHROPIC_API_KEY"] == CLAVE_MODELO


def test_post_apps_devuelve_el_enlace(ent):  # noqa: F811
    setup.composio(ent, CLAVE_COMPOSIO)
    datos = cuerpo_json(post(ent, "apps", {"conectar": "gmail"}))
    assert datos["accion_humana"]["url"].startswith("https://connect.composio.dev/")


def test_post_estado(ent):  # noqa: F811
    datos = cuerpo_json(post(ent, "estado", {}))
    assert [p["paso"] for p in datos["pasos"]] == list(setup.PASOS)


def test_post_sin_json_es_415_y_cuerpo_roto_400(ent):  # noqa: F811
    r = local(ent, "POST", "/api/setup/estado", {"content-type": "text/plain"}, b"{}")
    assert r[0] == 415
    assert local(ent, "POST", "/api/setup/estado", JSON, b"{no")[0] == 400
    assert post(ent, "modulos", {"activar": "upc"})[0] == 400
    assert post(ent, "modelo", {"proveedor": 3})[0] == 400


def test_post_desde_otro_origen_no_entra(ent):  # noqa: F811
    r = post(ent, "estado", {}, {"origin": "https://malo.example", "host": "caja.tail1234.ts.net:8469"})
    assert r[0] == 403
    r = post(ent, "estado", {}, {"origin": "https://caja.tail1234.ts.net:8469", "host": "caja.tail1234.ts.net:8469"})
    assert r[0] == 200


def test_paso_desconocido_es_404(ent):  # noqa: F811
    assert post(ent, "borrar-todo", {})[0] == 404


def _servicios_hechos(ent):
    setup.dueno(ent)
    setup.modelo(ent, "anthropic", modelo="claude-opus-5-5", clave=CLAVE_MODELO)
    setup.servicios(ent)
    ent.ejecutar.respuestas[("systemctl", "--user", "is-active")] = setup.Resultado(0, "active\nactive\n", "")
    ent.qr_svg = lambda datos: f'<svg data-qr="{len(datos)}"></svg>'


def test_con_servicios_hechos_ensena_qr_enlace_y_codigo(ent):  # noqa: F811
    _servicios_hechos(ent)
    html = local(ent)[2].decode()
    assert "<svg data-qr=" in html and "ABCD-EFGH" in html
    assert "secre://emparejar?u=https://caja.tail1234.ts.net:8469&amp;c=" in html
    assert "https://caja.tail1234.ts.net:8469" in html


def test_post_emparejar_trae_el_svg(ent):  # noqa: F811
    _servicios_hechos(ent)
    datos = cuerpo_json(post(ent, "emparejar", {"nombre": "iPhone"}))
    assert datos["codigo_corto"] == "ABCD-EFGH" and datos["qr_svg"].startswith("<svg")


def test_instancia_rota_no_deja_entrar_a_nadie_de_fuera(ent):  # noqa: F811
    ent.raiz.mkdir(parents=True)
    instancia.ruta(ent.raiz).write_text("[dueno\n")
    assert pedir(ent, cabeceras=DUENO)[0] == 500


def test_post_modelos_sugiere_los_del_proveedor_sin_devolver_la_clave(ent):  # noqa: F811
    ent.http.modelos["https://api.anthropic.com/v1/models?limit=1000"] = (200, {"data": [{"id": "claude-opus-5-5"}]})
    datos = cuerpo_json(post(ent, "modelos", {"proveedor": "anthropic", "clave": CLAVE_MODELO}))
    assert datos["modelos"] == ["claude-opus-5-5"] and datos["clave"] == "valida"
    assert CLAVE_MODELO not in json.dumps(datos)
    assert post(ent, "modelos", {})[0] == 400


def test_con_el_codigo_de_chatgpt_en_pantalla_siguen_los_demas_proveedores(ent, monkeypatch):  # noqa: F811
    instancia.guardar(ent.raiz, instancia.Instancia(modelo_proveedor="openai-codex", modelo="gpt-6.2-sol"))
    monkeypatch.setattr(setup, "_login_en_curso", lambda e: setup._accion_codigo("https://auth.openai.com/codex/device",
                                                                                 "ABCD-1234"))
    html = local(ent)[2].decode()
    assert "ABCD-1234" in html
    assert 'name="clave"' in html and "anthropic" in html


def test_con_el_modelo_elegido_se_puede_cambiar(ent):  # noqa: F811
    setup.modelo(ent, "anthropic", modelo="claude-opus-5-5", clave=CLAVE_MODELO)
    html = local(ent)[2].decode()
    assert "Cambiar de modelo o de clave" in html and "Entrar con ChatGPT" in html
    assert 'list="modelos-sugeridos"' in html and '<option value="anthropic" selected>' in html
