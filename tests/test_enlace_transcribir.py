"""El dictado de la app: `POST /api/transcribir` en `secre-enlace-t3` pasa por
`nano-transcribe.sh` (Cohere Transcribe 2 Nano: GPU por la voz y, si no, CPU).

El script es un doble en bash (`SECRE_NANO_TRANSCRIBE` o `script=`): apunta lo
que ve y contesta lo guionado. Solo biblioteca estándar.
"""

from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import os
import stat
import threading
import time
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from lasecre import apns

RUTA_ENLACE = Path(__file__).resolve().parent.parent / "scripts" / "secre-enlace-t3"
AUDIO = b"\x00\x00\x00\x18ftypM4A audio de prueba"

# El doble: `$1` entrada, `$2` salida; `NANO_VIA` dice por dónde fue. Lo guionado
# llega por ficheros junto al script (`texto`, `codigo`, `via`, `espera`).
DOBLE = r"""#!/usr/bin/env bash
aqui=$(dirname "$0")
stat -c %a "$1" > "$aqui/visto-modo"
cp "$1" "$aqui/visto-audio"
echo "$1" > "$aqui/visto-ruta"
[[ -f $aqui/espera ]] && sleep "$(cat "$aqui/espera")"
codigo=$(cat "$aqui/codigo" 2>/dev/null || echo 0)
if [[ $codigo == 0 ]]; then cat "$aqui/texto" > "$2"; else : > "$2"; fi
[[ -n ${NANO_VIA:-} ]] && cat "$aqui/via" > "$NANO_VIA"
exit "$codigo"
"""


def cargar_enlace():
    cargador = importlib.machinery.SourceFileLoader("secre_enlace_t3_dictado", str(RUTA_ENLACE))
    spec = importlib.util.spec_from_loader("secre_enlace_t3_dictado", cargador)
    modulo = importlib.util.module_from_spec(spec)
    cargador.exec_module(modulo)
    return modulo


@pytest.fixture
def enlace():
    return cargar_enlace()


class Doble:
    def __init__(self, carpeta: Path):
        self.carpeta = carpeta
        self.ruta = carpeta / "nano-falso.sh"
        self.ruta.write_text(DOBLE)
        self.ruta.chmod(0o700)
        self.guion(texto="Mira en el Racó si hay notas.", codigo=0, via="gpu")

    def guion(self, **campos):
        for nombre, valor in campos.items():
            (self.carpeta / nombre).write_text(str(valor))

    def visto(self, nombre: str) -> str:
        return (self.carpeta / f"visto-{nombre}").read_text().strip()


@pytest.fixture
def doble(tmp_path):
    carpeta = tmp_path / "nano"
    carpeta.mkdir()
    return Doble(carpeta)


def sin_duracion(_ruta):
    return 12.0


def test_transcribe_por_el_script_y_dice_por_donde(enlace, doble):
    codigo, datos = enlace.transcribir(AUDIO, "audio/m4a", script=doble.ruta, duracion=sin_duracion)
    assert codigo == 200
    assert datos["ok"] is True and datos["texto"] == "Mira en el Racó si hay notas."
    assert datos["via"] == "gpu" and datos["modelo"] == "cohere-transcribe-2.0-nano"
    assert isinstance(datos["ms"], int) and datos["ms"] >= 0


def test_por_cpu_si_la_gpu_no_responde(enlace, doble):
    doble.guion(via="cpu")
    codigo, datos = enlace.transcribir(AUDIO, "audio/m4a", script=doble.ruta, duracion=sin_duracion)
    assert codigo == 200 and datos["via"] == "cpu"


def test_el_temporal_es_0600_tiene_el_audio_y_se_borra(enlace, doble):
    enlace.transcribir(AUDIO, "audio/m4a", script=doble.ruta, duracion=sin_duracion)
    assert doble.visto("modo") == "600"
    assert (doble.carpeta / "visto-audio").read_bytes() == AUDIO
    ruta = Path(doble.visto("ruta"))
    assert ruta.suffix == ".m4a"
    assert not ruta.exists() and not ruta.parent.exists()


def test_sin_voz_es_422(enlace, doble):
    doble.guion(codigo=1)
    codigo, datos = enlace.transcribir(AUDIO, "audio/m4a", script=doble.ruta, duracion=sin_duracion)
    assert (codigo, datos) == (422, {"ok": False, "error": "No se oye voz"})


def test_otro_fallo_del_script_es_503(enlace, doble):
    doble.guion(codigo=3)
    codigo, datos = enlace.transcribir(AUDIO, "audio/m4a", script=doble.ruta, duracion=sin_duracion)
    assert codigo == 503 and datos["error"] == "Tu ordenador no puede transcribir ahora"


def test_sin_script_es_503(enlace, tmp_path):
    codigo, _ = enlace.transcribir(AUDIO, "audio/m4a", script=tmp_path / "no-esta.sh",
                                   duracion=sin_duracion)
    assert codigo == 503


def test_si_tarda_demasiado_lo_corta_con_503_y_borra(enlace, doble):
    doble.guion(espera=5)
    inicio = time.monotonic()
    codigo, _ = enlace.transcribir(AUDIO, "audio/m4a", script=doble.ruta, timeout=0.5,
                                   duracion=sin_duracion)
    assert codigo == 503 and time.monotonic() - inicio < 4
    assert not Path(doble.visto("ruta")).exists()


def test_mas_de_5_minutos_es_413_sin_llamar_al_script(enlace, doble):
    codigo, datos = enlace.transcribir(AUDIO, "audio/m4a", script=doble.ruta,
                                       duracion=lambda _r: enlace.TOPE_DICTADO_S + 1)
    assert codigo == 413 and "5 minutos" in datos["error"]
    assert not (doble.carpeta / "visto-ruta").exists()


def test_un_dictado_a_la_vez(enlace, doble):
    doble.guion(espera=1)
    cerrojo = threading.BoundedSemaphore(1)
    resultados = []

    def uno():
        resultados.append(enlace.transcribir(AUDIO, "audio/m4a", script=doble.ruta,
                                             duracion=sin_duracion, cerrojo=cerrojo, espera=0.1)[0])

    hilos = [threading.Thread(target=uno) for _ in range(2)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()
    assert sorted(resultados) == [200, 503]


def test_nada_del_audio_ni_del_texto_al_log(enlace, doble, capsys):
    enlace.transcribir(AUDIO, "audio/m4a", script=doble.ruta, duracion=sin_duracion)
    doble.guion(codigo=3)
    enlace.transcribir(AUDIO, "audio/m4a", script=doble.ruta, duracion=sin_duracion)
    salida = capsys.readouterr()
    for texto in (salida.out, salida.err):
        assert "Racó" not in texto and "audio de prueba" not in texto


def test_el_script_por_defecto_es_el_de_nano_y_se_cambia_por_entorno(enlace, monkeypatch, doble):
    assert enlace.NANO.name == "nano-transcribe.sh"
    monkeypatch.setenv("SECRE_NANO_TRANSCRIBE", str(doble.ruta))
    assert cargar_enlace().NANO == doble.ruta


# --- por HTTP ----------------------------------------------------------------------------

@pytest.fixture
def puente(enlace, doble, tmp_path, monkeypatch):
    monkeypatch.setenv("SECRETARIA_AVISOS_CLAVE", str(tmp_path / "avisos-clave"))
    emp = apns.emparejamiento()
    monkeypatch.setattr(enlace, "NANO", doble.ruta)
    monkeypatch.setattr(enlace, "duracion_audio", sin_duracion)
    http = ThreadingHTTPServer(("127.0.0.1", 0), enlace.Puente)
    threading.Thread(target=http.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{http.server_address[1]}/api/transcribir", emp.token
    http.shutdown()
    http.server_close()


def _post(url, cuerpo: bytes, token: str | None, tipo="audio/m4a"):
    cabeceras = {"Content-Type": tipo}
    if token:
        cabeceras["Authorization"] = f"Bearer {token}"
    peticion = urllib.request.Request(url, data=cuerpo, method="POST", headers=cabeceras)
    try:
        with urllib.request.urlopen(peticion, timeout=10) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def test_http_con_token_transcribe(puente):
    url, token = puente
    codigo, datos = _post(url, AUDIO, token)
    assert codigo == 200 and datos["texto"] == "Mira en el Racó si hay notas."
    assert datos["via"] == "gpu"


def test_http_sin_token_401_y_no_llama_al_script(puente, doble):
    url, _ = puente
    assert _post(url, AUDIO, None)[0] == 401
    assert _post(url, AUDIO, "otro-token")[0] == 401
    assert not (doble.carpeta / "visto-ruta").exists()


@pytest.mark.parametrize("cuerpo,tipo,esperado", [
    (b"", "audio/m4a", 400),
    (b"{}", "application/json", 415),
])
def test_http_rechaza_vacio_y_tipo(puente, cuerpo, tipo, esperado):
    url, token = puente
    assert _post(url, cuerpo, token, tipo)[0] == esperado


def test_http_sin_voz_422(puente, doble):
    url, token = puente
    doble.guion(codigo=1)
    assert _post(url, AUDIO, token) == (422, {"ok": False, "error": "No se oye voz"})


def test_duracion_con_ffprobe_o_none(enlace, tmp_path):
    basura = tmp_path / "x.m4a"
    basura.write_bytes(b"no es audio")
    assert enlace.duracion_audio(basura) is None
    assert stat.S_IMODE(os.stat(tmp_path).st_mode)  # la carpeta sigue ahí
