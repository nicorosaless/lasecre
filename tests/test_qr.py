"""`lasecre.util.qr`: QR en biblioteca estándar (modo byte, corrección M).

Además de las comprobaciones propias (patrones fijos, información de formato,
versión por longitud), se compara módulo a módulo con la biblioteca `qrcode`
de npm si hay `node` y el paquete en la máquina (`SECRE_QRCODE_JS` o el de un
checkout conocido); si no, ese test se salta.
"""
from __future__ import annotations

import glob
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from lasecre.util import qr

ENLACE = "secre://emparejar?u=https%3A%2F%2Fcaja.tail1234.ts.net%3A8469&c=" + "Ab_-" * 11
# Capacidad en bytes con corrección M, de la tabla de la norma (ISO/IEC 18004).
CAPACIDAD_M = {1: 14, 2: 26, 3: 42, 4: 62, 5: 84, 6: 106, 7: 122, 8: 152, 9: 180, 10: 213}


def _version(m):
    return (len(m) - 17) // 4


@pytest.mark.parametrize("version,capacidad", CAPACIDAD_M.items())
def test_la_version_minima_por_longitud(version, capacidad):
    assert _version(qr.matriz("a" * capacidad)) == version
    assert _version(qr.matriz("a" * (capacidad + 1))) == version + 1


def test_texto_utf8_cuenta_en_bytes():
    assert _version(qr.matriz("ñ" * 7)) == 1    # 14 bytes
    assert _version(qr.matriz("ñ" * 7 + "a")) == 2


def test_demasiado_largo():
    with pytest.raises(ValueError):
        qr.matriz("a" * 2332)


def _finder_ok(m, x0, y0):
    for dy in range(7):
        for dx in range(7):
            borde = max(abs(dx - 3), abs(dy - 3))
            assert m[y0 + dy][x0 + dx] == (borde != 2), (x0, y0, dx, dy)


@pytest.mark.parametrize("datos", ["hola", ENLACE, "x" * 200])
def test_patrones_fijos(datos):
    m = qr.matriz(datos)
    n = len(m)
    assert all(len(fila) == n for fila in m)
    for x0, y0 in ((0, 0), (n - 7, 0), (0, n - 7)):
        _finder_ok(m, x0, y0)
    for i in range(8, n - 8):  # temporización
        assert m[6][i] == (i % 2 == 0) and m[i][6] == (i % 2 == 0)
    assert m[n - 8][8] is True  # el módulo oscuro
    # separadores claros
    assert not any(m[7][x] for x in range(8)) and not any(m[y][7] for y in range(8))


def _formato(m):
    """Los 15 bits de formato de las dos copias (sin la máscara 0x5412)."""
    n = len(m)
    copia1 = [m[i][8] for i in range(6)] + [m[7][8], m[8][8], m[8][7]] \
        + [m[8][14 - i] for i in range(9, 15)]
    copia2 = [m[8][n - 1 - i] for i in range(8)] + [m[n - 15 + i][8] for i in range(8, 15)]
    a = sum(int(b) << i for i, b in enumerate(copia1)) ^ 0x5412
    b = sum(int(b) << i for i, b in enumerate(copia2)) ^ 0x5412
    return a, b


@pytest.mark.parametrize("datos", ["hola", ENLACE])
def test_informacion_de_formato_es_m_y_bch_valido(datos):
    a, b = _formato(qr.matriz(datos))
    assert a == b
    datos5 = a >> 10
    assert datos5 >> 3 == 0  # nivel M
    resto = datos5
    for _ in range(10):
        resto = (resto << 1) ^ ((resto >> 9) * 0x537)
    assert (datos5 << 10 | resto) == a


def test_version_7_lleva_informacion_de_version():
    m = qr.matriz("a" * 110)
    n = len(m)
    assert _version(m) == 7
    bits = [m[i // 3][n - 11 + i % 3] for i in range(18)]
    traspuesta = [m[n - 11 + i % 3][i // 3] for i in range(18)]
    assert bits == traspuesta
    assert sum(int(b) << i for i, b in enumerate(bits)) >> 12 == 7


def test_la_mascara_elegida_es_la_de_menor_penalizacion():
    for datos in ("hola", ENLACE):
        candidatas = [qr._matriz(datos, mascara) for mascara in range(8)]
        penas = [qr._penalizacion(c) for c in candidatas]
        assert qr.matriz(datos) == candidatas[penas.index(min(penas))]


def test_texto_terminal_con_zona_tranquila():
    m = qr.matriz("hola")
    texto = qr.texto_terminal("hola")
    lineas = texto.splitlines()
    ancho = len(m) + 8
    assert len(lineas) == (ancho + 1) // 2
    assert all(len(linea) == ancho for linea in lineas)
    assert set(texto) <= set(" ▀▄█\n")
    # Como `qrencode -t UTF8`: lo claro es bloque (para una terminal oscura).
    # Las dos primeras líneas son zona tranquila entera (4 módulos).
    assert lineas[0] == "█" * ancho and lineas[1] == "█" * ancho
    # Filas 4 y 5: el borde del finder de arriba a la izquierda (oscuro, y oscuro
    # solo en sus extremos) tras 4 módulos de zona tranquila.
    assert lineas[2][:12] == "████ ▄▄▄▄▄ █"
    assert lineas[-1] == "▀" * ancho  # la última media línea cae fuera: clara


def test_svg():
    m = qr.matriz("hola")
    dibujo = qr.svg("hola", modulo_px=5)
    lado = (len(m) + 8) * 5
    assert dibujo.startswith("<svg") and dibujo.rstrip().endswith("</svg>")
    assert f'viewBox="0 0 {lado} {lado}"' in dibujo
    oscuros = sum(sum(fila) for fila in m)
    assert dibujo.count("h5v5h-5z") == oscuros


# --- contra una implementación de referencia -----------------------------------------


def _qrcode_js() -> str | None:
    candidatos = [os.environ.get("SECRE_QRCODE_JS", "")]
    candidatos += glob.glob(str(Path.home() / "srv/*/src/node_modules/.pnpm/qrcode@*/node_modules/qrcode"))
    for candidato in candidatos:
        if candidato and (Path(candidato) / "lib/core/qrcode.js").is_file():
            return candidato
    return None


_NODE = """
const QR = require(process.argv[1] + "/lib/core/qrcode");
const datos = JSON.parse(process.argv[2]);
const salida = [];
for (const texto of datos) for (let m = 0; m < 8; m++) {
  const q = QR.create([{data: texto, mode: "byte"}], {errorCorrectionLevel: "M", maskPattern: m});
  salida.push({size: q.modules.size, bits: Array.from(q.modules.data).join("")});
}
console.log(JSON.stringify(salida));
"""


def test_igual_que_qrcode_de_npm_con_cada_mascara():
    referencia = _qrcode_js()
    if referencia is None or shutil.which("node") is None:
        pytest.skip("sin node ni el paquete qrcode de npm")
    textos = ["hola", "ñandú → 漢字", ENLACE, "x" * 100, "y" * 213, "z" * 300]
    salida = subprocess.run(["node", "-e", _NODE, referencia, json.dumps(textos)],
                            capture_output=True, text=True, timeout=60, check=True).stdout
    esperadas = iter(json.loads(salida))
    for texto in textos:
        for mascara in range(8):
            esperada = next(esperadas)
            m = qr._matriz(texto, mascara)
            assert len(m) == esperada["size"], texto
            bits = "".join("1" if c else "0" for fila in m for c in fila)
            assert bits == esperada["bits"], (texto, mascara)
