"""El adaptador de cua-driver. El stub graba lo que recibió y por qué canal."""
from __future__ import annotations

import base64
import json
import os
import stat

import pytest

from lasecre.cua import CuaDriver, CuaError, VentanaNoEncontrada

VENTANAS = {
    "windows": [
        {
            "app_name": "Google-chrome",
            "pid": 4242,
            "window_id": 50331652,
            "title": "Raco — La meva intranet - Google Chrome",
            "is_on_screen": True,
            "z_index": 1,
        },
        {
            "app_name": "Gnome-terminal",
            "pid": 4243,
            "window_id": 48234506,
            "title": "marta@marta-portatil: ~",
            "is_on_screen": False,
            "z_index": 0,
        },
    ]
}

PNG = b"\x89PNG\r\n\x1a\n" + b"cuerpo falso"


def _ventanas_fijas(_tmp_path):
    from lasecre.cua import Ventana

    return (
        Ventana(
            window_id=50331652,
            pid=4242,
            app="Google-chrome",
            titulo="Raco — La meva intranet - Google Chrome",
            en_pantalla=True,
        ),
    )


def escribir_stub(
    tmp_path,
    respuestas: dict[str, object],
    *,
    codigo_salida: int = 0,
    crudo: str | None = None,
):
    """Un `cua-driver mcp` de mentira: registra la llamada y devuelve lo pactado.

    Habla JSON-RPC por stdio como el de verdad: `call` necesita un daemon
    (`cua-driver serve`) que en la caja no corre, y `mcp` no. Registra `argv`
    **y** los argumentos que llegaron por stdin por separado, que es justo lo
    que hay que poder afirmar sobre el traspaso del código 2FA. La captura sale
    como contenido `image`, igual que en `cua-driver 0.24`.
    """
    registro = tmp_path / "llamadas.jsonl"
    stub = tmp_path / "cua-driver-falso"
    stub.write_text(
        "#!/usr/bin/env python3\n"
        "import json, sys, os\n"
        "respuestas = json.loads(os.environ['STUB_RESPUESTAS'])\n"
        "salida = int(os.environ.get('STUB_SALIDA', '0'))\n"
        "if salida:\n"
        "    sys.exit(salida)\n"
        "crudo = os.environ.get('STUB_CRUDO')\n"
        "for linea in sys.stdin:\n"
        "    msg = json.loads(linea)\n"
        "    if msg.get('method') == 'initialize':\n"
        "        print(json.dumps({'jsonrpc': '2.0', 'id': msg['id'], 'result': {}}), flush=True)\n"
        "    elif msg.get('method') == 'tools/call':\n"
        "        tool = msg['params']['name']\n"
        "        args = msg['params'].get('arguments', {})\n"
        "        with open(os.environ['STUB_REGISTRO'], 'a') as fh:\n"
        "            fh.write(json.dumps({'argv': sys.argv[1:], 'stdin': json.dumps(args), 'tool': tool, 'pid_proceso': os.getpid()}) + '\\n')\n"
        "        if crudo:\n"
        "            print(crudo, flush=True)\n"
        "            continue\n"
        "        r = dict(respuestas.get(tool, {}))\n"
        "        contenido = [{'type': 'text', 'text': 'ok'}]\n"
        "        if 'screenshot_png_b64' in r:\n"
        "            contenido.append({'type': 'image', 'mimeType': 'image/png', 'data': r.pop('screenshot_png_b64')})\n"
        "        resultado = {'content': contenido, 'structuredContent': r}\n"
        "        if r.get('_isError'):\n"
        "            resultado = {'content': [{'type': 'text', 'text': r.get('_texto', 'error')}], 'isError': True}\n"
        "        print(json.dumps({'jsonrpc': '2.0', 'id': msg['id'], 'result': resultado}), flush=True)\n",
        encoding="utf-8",
    )
    stub.chmod(stub.stat().st_mode | stat.S_IEXEC)
    entorno = dict(os.environ)
    entorno["STUB_RESPUESTAS"] = json.dumps(respuestas)
    entorno["STUB_REGISTRO"] = str(registro)
    entorno["STUB_SALIDA"] = str(codigo_salida)
    if crudo is not None:
        entorno["STUB_CRUDO"] = crudo
    driver = CuaDriver(binario=stub, entorno=entorno, timeout_s=10)
    return driver, registro


def llamadas(registro):
    if not registro.exists():
        return []
    return [json.loads(l) for l in registro.read_text().splitlines() if l.strip()]


@pytest.fixture
def driver(tmp_path):
    d, registro = escribir_stub(
        tmp_path,
        {
            "list_windows": VENTANAS,
            "bring_to_front": {"platform": "linux", "window_id": 50331652},
            "type_text": {"delivery": {"mode": "background"}, "effect": "unverifiable"},
            "press_key": {"delivery": {"mode": "background"}, "effect": "unverifiable"},
            "get_window_state": {
                "screenshot_png_b64": base64.b64encode(PNG).decode(),
                "screenshot_mime_type": "image/png",
                "screenshot_width": 630,
                "screenshot_height": 440,
            },
        },
    )
    d.registro = registro  # type: ignore[attr-defined]
    return d


def test_ventanas_se_leen_del_json_del_driver(driver):
    ventanas = driver.ventanas()
    assert [v.titulo for v in ventanas][0].startswith("Raco")
    assert ventanas[0].pid == 4242
    assert ventanas[0].window_id == 50331652


def test_buscar_encuentra_por_subcadena_sin_distinguir_mayusculas(driver):
    assert driver.buscar("raco").pid == 4242


def test_buscar_prefiere_la_ventana_en_pantalla(driver):
    # 'marta-portatil' aparece en la del terminal, que no está en pantalla;
    # sin candidata visible se devuelve igualmente, pero se avisa en el objeto.
    assert driver.buscar("marta-portatil").en_pantalla is False


def test_buscar_lo_que_no_hay_falla_con_nombre_propio(driver):
    with pytest.raises(VentanaNoEncontrada):
        driver.buscar("Firefox")


def test_teclear_pasa_el_texto_por_stdin_y_nunca_por_argv(driver):
    driver.teclear(driver.buscar("raco"), "314159")
    ultima = llamadas(driver.registro)[-1]
    assert ultima["tool"] == "type_text"
    assert "314159" not in " ".join(ultima["argv"])
    assert json.loads(ultima["stdin"])["text"] == "314159"


def test_teclear_escala_a_foreground_si_el_fondo_no_esta_disponible(tmp_path):
    d, registro = escribir_stub(
        tmp_path,
        {
            "list_windows": VENTANAS,
            "type_text": {
                "code": "background_unavailable",
                "escalation": {"recommended": "foreground"},
            },
        },
    )
    with pytest.raises(CuaError):
        d.teclear(d.buscar("raco"), "314159")
    modos = [json.loads(c["stdin"]).get("delivery_mode") for c in llamadas(registro)[1:]]
    assert modos == ["background", "foreground"]


def test_un_fallo_al_teclear_no_repite_el_texto(tmp_path):
    d, _registro = escribir_stub(
        tmp_path,
        {"list_windows": VENTANAS, "type_text": {"code": "window_target_not_found"}},
    )
    with pytest.raises(CuaError) as exc:
        d.teclear(d.buscar("raco"), "314159")
    assert "314159" not in str(exc.value)
    assert "314159" not in repr(exc.value)


def test_una_salida_ilegible_no_repite_el_texto(tmp_path):
    # El driver contesta en texto plano ("foreground_unavailable: ...") y ese
    # texto puede arrastrar el eco de lo recién tecleado. No se cita nunca.
    d, _registro = escribir_stub(
        tmp_path, {}, crudo="foreground_unavailable: no se envió 314159"
    )
    ventana = list(_ventanas_fijas(tmp_path))[0]
    with pytest.raises(CuaError) as exc:
        d.teclear(ventana, "314159")
    assert "314159" not in str(exc.value)


def test_pulsar_manda_la_tecla(driver):
    driver.pulsar(driver.buscar("raco"), "Return")
    ultima = llamadas(driver.registro)[-1]
    assert ultima["tool"] == "press_key"
    assert json.loads(ultima["stdin"])["key"] == "Return"


def test_enfocar_usa_bring_to_front_con_pid_y_window_id(driver):
    driver.enfocar(driver.buscar("raco"))
    ultima = llamadas(driver.registro)[-1]
    assert ultima["tool"] == "bring_to_front"
    assert json.loads(ultima["stdin"]) == {"pid": 4242, "window_id": 50331652}


def test_el_driver_se_llama_en_modo_mcp_sin_daemon(driver):
    driver.ventanas()
    assert llamadas(driver.registro)[-1]["argv"] == ["mcp"]


def test_estado_trae_la_captura_y_los_elementos(tmp_path):
    d, _registro = escribir_stub(tmp_path, {"get_window_state": {
        "screenshot_png_b64": base64.b64encode(PNG).decode(),
        "elements": [{"role": "password text", "label": "Contraseña"}],
        "tree_markdown": "- [0] password text \"Contraseña\"",
    }})
    estado = d.estado(list(_ventanas_fijas(tmp_path))[0])
    assert estado.png == PNG
    assert estado.elementos[0]["role"] == "password text"
    assert "Contraseña" in estado.arbol


def test_un_error_de_herramienta_no_cita_su_texto(tmp_path):
    d, _registro = escribir_stub(tmp_path, {"type_text": {"_isError": True, "_texto": "eco 314159"}})
    with pytest.raises(CuaError) as exc:
        d.teclear(list(_ventanas_fijas(tmp_path))[0], "314159")
    assert "314159" not in str(exc.value)


def test_una_salida_no_json_es_un_error_nombrado(tmp_path):
    d, _registro = escribir_stub(tmp_path, {}, crudo="daemon is not running")
    with pytest.raises(CuaError):
        d.ventanas()


def test_un_codigo_de_salida_distinto_de_cero_es_un_error(tmp_path):
    d, _registro = escribir_stub(tmp_path, {"list_windows": VENTANAS}, codigo_salida=3)
    with pytest.raises(CuaError):
        d.ventanas()


def test_el_display_y_el_xauthority_llegan_al_proceso(tmp_path):
    entorno = {k: v for k, v in os.environ.items() if k not in ("DISPLAY", "XAUTHORITY")}
    d = CuaDriver(binario="/bin/true", entorno=entorno)
    assert d.entorno["DISPLAY"] == ":0"
    assert d.entorno["XAUTHORITY"].endswith("Xauthority")


def test_teclear_y_entrar_es_teclear_mas_return(driver):
    driver.teclear_y_entrar(driver.buscar("raco"), "314159")
    tools = [c["tool"] for c in llamadas(driver.registro)]
    assert tools[-3:] == ["bring_to_front", "type_text", "press_key"]


def test_una_escalada_a_primer_plano_se_reintenta_en_primer_plano(tmp_path):
    """Revisión 2026-11-19: sin `code`, el driver pedía primer plano con
    `escalation.target` y no se reintentaba. En primer plano, la misma
    respuesta llega aunque haya tecleado (medido en `:0`): no es un fallo."""
    d, registro = escribir_stub(tmp_path, {"type_text": {
        "effect": "unverifiable", "escalation": {"reason": "delivery_failed", "target": "foreground"}}})
    d.teclear(list(_ventanas_fijas(tmp_path))[0], "314159")
    modos = [json.loads(c["stdin"]).get("delivery_mode") for c in llamadas(registro)]
    assert modos == ["background", "foreground"]


# --- rellenar un campo por su etiqueta (pedir_dato) --------------------------------


CAMPOS = {"elements": [
    {"role": "entry", "label": "Address and search bar", "element_token": "s1:18"},
    {"role": "entry", "label": "Phone number", "element_token": "s1:56", "in_web_content": True},
]}


def test_rellenar_un_campo_lo_enfoca_por_su_token_en_la_misma_sesion(tmp_path):
    """2026-11-19 en `:0`: teclear sin enfocar no llegaba al campo, `set_value`
    no vale en Chrome y los tokens solo valen en el proceso que los leyó."""
    d, registro = escribir_stub(tmp_path, {"get_window_state": CAMPOS})
    d.rellenar_campo(list(_ventanas_fijas(tmp_path))[0], "phone", "+34611223344", enter=True)
    hechas = llamadas(registro)
    assert [c["tool"] for c in hechas] == ["get_window_state", "click", "type_text", "press_key"]
    assert json.loads(hechas[1]["stdin"])["element_token"] == "s1:56"
    assert len({c["pid_proceso"] for c in hechas}) == 1  # un solo proceso
    assert "+34611223344" not in " ".join(" ".join(c["argv"]) for c in hechas)


def test_sin_etiqueta_vale_el_unico_campo_de_la_pagina(tmp_path):
    d, registro = escribir_stub(tmp_path, {"get_window_state": CAMPOS})
    d.rellenar_campo(list(_ventanas_fijas(tmp_path))[0], "", "54321", enter=False)
    assert [c["tool"] for c in llamadas(registro)] == ["get_window_state", "click", "type_text"]


def test_un_campo_que_no_esta_falla_sin_teclear(tmp_path):
    d, registro = escribir_stub(tmp_path, {"get_window_state": CAMPOS})
    with pytest.raises(CuaError) as exc:
        d.rellenar_campo(list(_ventanas_fijas(tmp_path))[0], "código", "54321")
    assert "54321" not in str(exc.value)
    assert "type_text" not in [c["tool"] for c in llamadas(registro)]


def test_campos_lista_las_etiquetas_sin_valores(tmp_path):
    d, _registro = escribir_stub(tmp_path, {"get_window_state": CAMPOS})
    assert d.campos(list(_ventanas_fijas(tmp_path))[0]) == ["Phone number"]
