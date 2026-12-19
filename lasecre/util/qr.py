"""Códigos QR en biblioteca estándar: modo byte, corrección M, versiones 1–40.

Sigue el algoritmo de referencia de Project Nayuki, «QR Code generator
library» (https://www.nayuki.io/page/qr-code-generator-library, licencia MIT,
Copyright (c) Project Nayuki): las mismas tablas, el mismo Reed-Solomon, el
mismo orden de los módulos y la misma penalización para elegir máscara. Solo
lo que hace falta para el enlace de emparejamiento (contrato v1, §3).

    matriz(datos)          -> filas de módulos (True = oscuro), sin zona tranquila
    texto_terminal(datos)  -> el QR en bloques Unicode, dos filas por línea
    svg(datos)             -> el QR en SVG, para la web de bienvenida
"""

from __future__ import annotations

# Por versión (índice 0 sin uso), con corrección M: bytes de corrección por
# bloque y número de bloques (ISO/IEC 18004, tabla 9).
_ECC_POR_BLOQUE = (-1, 10, 16, 26, 18, 24, 16, 18, 22, 22, 26, 30, 22, 22, 24, 24, 28, 28, 26,
                   26, 26, 26, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28,
                   28, 28, 28)
_BLOQUES = (-1, 1, 1, 1, 2, 2, 4, 4, 4, 5, 5, 5, 8, 9, 9, 10, 10, 11, 13, 14, 16, 17, 17, 18, 20,
            21, 23, 25, 26, 28, 29, 31, 33, 35, 37, 38, 40, 43, 45, 47, 49)
_NIVEL_M = 0  # los dos bits del nivel M en la información de formato
_MASCARAS = (
    lambda x, y: (x + y) % 2 == 0,
    lambda x, y: y % 2 == 0,
    lambda x, y: x % 3 == 0,
    lambda x, y: (x + y) % 3 == 0,
    lambda x, y: (x // 3 + y // 2) % 2 == 0,
    lambda x, y: x * y % 2 + x * y % 3 == 0,
    lambda x, y: (x * y % 2 + x * y % 3) % 2 == 0,
    lambda x, y: ((x + y) % 2 + x * y % 3) % 2 == 0,
)
_N1, _N2, _N3, _N4 = 3, 3, 40, 10
ZONA = 4


def _bit(valor: int, i: int) -> bool:
    return (valor >> i) & 1 != 0


def _modulos_de_datos(version: int) -> int:
    """Módulos para datos y corrección (sin los patrones fijos)."""
    resultado = (16 * version + 128) * version + 64
    if version >= 2:
        alineaciones = version // 7 + 2
        resultado -= (25 * alineaciones - 10) * alineaciones - 55
        if version >= 7:
            resultado -= 36
    return resultado


def _bytes_de_datos(version: int) -> int:
    return _modulos_de_datos(version) // 8 - _ECC_POR_BLOQUE[version] * _BLOQUES[version]


# --- Reed-Solomon sobre GF(2^8/0x11D) --------------------------------------------------


def _rs_mul(x: int, y: int) -> int:
    z = 0
    for i in reversed(range(8)):
        z = (z << 1) ^ ((z >> 7) * 0x11D)
        z ^= ((y >> i) & 1) * x
    return z


def _rs_divisor(grado: int) -> list[int]:
    resultado = [0] * (grado - 1) + [1]
    raiz = 1
    for _ in range(grado):
        for j in range(grado):
            resultado[j] = _rs_mul(resultado[j], raiz)
            if j + 1 < grado:
                resultado[j] ^= resultado[j + 1]
        raiz = _rs_mul(raiz, 0x02)
    return resultado


def _rs_resto(datos: list[int], divisor: list[int]) -> list[int]:
    resultado = [0] * len(divisor)
    for b in datos:
        factor = b ^ resultado.pop(0)
        resultado.append(0)
        for i, coef in enumerate(divisor):
            resultado[i] ^= _rs_mul(coef, factor)
    return resultado


# --- codificación --------------------------------------------------------------------


def _version_para(n_bytes: int) -> int:
    for version in range(1, 41):
        bits_cuenta = 8 if version <= 9 else 16
        if 4 + bits_cuenta + 8 * n_bytes <= _bytes_de_datos(version) * 8:
            return version
    raise ValueError(f"demasiados datos para un QR con corrección M ({n_bytes} bytes)")


def _codewords(datos: bytes, version: int) -> list[int]:
    """Los bytes de datos con relleno, más la corrección, intercalados por bloques."""
    bits: list[int] = []

    def poner(valor: int, n: int) -> None:
        bits.extend((valor >> i) & 1 for i in reversed(range(n)))

    poner(0b0100, 4)  # modo byte
    poner(len(datos), 8 if version <= 9 else 16)
    for b in datos:
        poner(b, 8)
    capacidad = _bytes_de_datos(version) * 8
    poner(0, min(4, capacidad - len(bits)))
    poner(0, -len(bits) % 8)
    relleno = 0xEC
    while len(bits) < capacidad:
        poner(relleno, 8)
        relleno ^= 0xEC ^ 0x11
    datos_cw = [int("".join(map(str, bits[i:i + 8])), 2) for i in range(0, len(bits), 8)]

    n_bloques, ecc = _BLOQUES[version], _ECC_POR_BLOQUE[version]
    crudos = _modulos_de_datos(version) // 8
    cortos = n_bloques - crudos % n_bloques
    largo_corto = crudos // n_bloques
    divisor = _rs_divisor(ecc)
    bloques = []
    k = 0
    for i in range(n_bloques):
        trozo = datos_cw[k:k + largo_corto - ecc + (0 if i < cortos else 1)]
        k += len(trozo)
        correccion = _rs_resto(trozo, divisor)
        if i < cortos:
            trozo.append(0)
        bloques.append(trozo + correccion)
    resultado = []
    for i in range(len(bloques[0])):
        for j, bloque in enumerate(bloques):
            if i != largo_corto - ecc or j >= cortos:  # el hueco de los bloques cortos
                resultado.append(bloque[i])
    return resultado


class _Lienzo:
    def __init__(self, version: int) -> None:
        self.version = version
        self.n = version * 4 + 17
        self.modulos = [[False] * self.n for _ in range(self.n)]
        self.fijo = [[False] * self.n for _ in range(self.n)]

    def poner_fijo(self, x: int, y: int, oscuro: bool) -> None:
        self.modulos[y][x] = oscuro
        self.fijo[y][x] = True

    def patrones(self) -> None:
        n = self.n
        for i in range(n):
            self.poner_fijo(6, i, i % 2 == 0)
            self.poner_fijo(i, 6, i % 2 == 0)
        for cx, cy in ((3, 3), (n - 4, 3), (3, n - 4)):
            for dy in range(-4, 5):
                for dx in range(-4, 5):
                    x, y = cx + dx, cy + dy
                    if 0 <= x < n and 0 <= y < n:
                        self.poner_fijo(x, y, max(abs(dx), abs(dy)) not in (2, 4))
        posiciones = self._alineaciones()
        ultimo = len(posiciones) - 1
        for i, px in enumerate(posiciones):
            for j, py in enumerate(posiciones):
                if (i, j) in ((0, 0), (0, ultimo), (ultimo, 0)):
                    continue  # bajo un finder
                for dy in range(-2, 3):
                    for dx in range(-2, 3):
                        self.poner_fijo(px + dx, py + dy, max(abs(dx), abs(dy)) != 1)
        self.formato(0)  # de momento, para marcarlos como fijos
        self._informacion_de_version()

    def _alineaciones(self) -> list[int]:
        if self.version == 1:
            return []
        cuantas = self.version // 7 + 2
        paso = (self.version * 8 + cuantas * 3 + 5) // (cuantas * 4 - 4) * 2
        return [6] + list(reversed([self.n - 7 - i * paso for i in range(cuantas - 1)]))

    def formato(self, mascara: int) -> None:
        datos = _NIVEL_M << 3 | mascara
        resto = datos
        for _ in range(10):
            resto = (resto << 1) ^ ((resto >> 9) * 0x537)
        bits = (datos << 10 | resto) ^ 0x5412
        n = self.n
        for i in range(6):
            self.poner_fijo(8, i, _bit(bits, i))
        self.poner_fijo(8, 7, _bit(bits, 6))
        self.poner_fijo(8, 8, _bit(bits, 7))
        self.poner_fijo(7, 8, _bit(bits, 8))
        for i in range(9, 15):
            self.poner_fijo(14 - i, 8, _bit(bits, i))
        for i in range(8):
            self.poner_fijo(n - 1 - i, 8, _bit(bits, i))
        for i in range(8, 15):
            self.poner_fijo(8, n - 15 + i, _bit(bits, i))
        self.poner_fijo(8, n - 8, True)  # el módulo oscuro

    def _informacion_de_version(self) -> None:
        if self.version < 7:
            return
        resto = self.version
        for _ in range(12):
            resto = (resto << 1) ^ ((resto >> 11) * 0x1F25)
        bits = self.version << 12 | resto
        for i in range(18):
            a, b = self.n - 11 + i % 3, i // 3
            self.poner_fijo(a, b, _bit(bits, i))
            self.poner_fijo(b, a, _bit(bits, i))

    def codewords(self, datos: list[int]) -> None:
        """En zigzag de dos columnas, de abajo a la derecha, saltando lo fijo."""
        n, i, total = self.n, 0, len(datos) * 8
        for derecha in range(n - 1, 0, -2):
            if derecha <= 6:
                derecha -= 1  # la columna de temporización
            for vert in range(n):
                for j in range(2):
                    x = derecha - j
                    y = n - 1 - vert if (derecha + 1) & 2 == 0 else vert
                    if not self.fijo[y][x] and i < total:
                        self.modulos[y][x] = _bit(datos[i >> 3], 7 - (i & 7))
                        i += 1

    def enmascarar(self, mascara: int) -> None:
        regla = _MASCARAS[mascara]
        for y in range(self.n):
            for x in range(self.n):
                if not self.fijo[y][x] and regla(x, y):
                    self.modulos[y][x] = not self.modulos[y][x]


def _matriz(datos: str, mascara: int) -> list[list[bool]]:
    """La matriz con una máscara fija (0–7)."""
    crudo = datos.encode("utf-8")
    version = _version_para(len(crudo))
    lienzo = _Lienzo(version)
    lienzo.patrones()
    lienzo.codewords(_codewords(crudo, version))
    lienzo.enmascarar(mascara)
    lienzo.formato(mascara)
    return lienzo.modulos


# --- penalización (elección de máscara) ------------------------------------------------


def _penalizacion(m: list[list[bool]]) -> int:
    n = len(m)
    resultado = 0

    def anadir_historia(largo: int, historia: list[int]) -> None:
        if historia[0] == 0:
            largo += n  # el borde claro de fuera cuenta en la primera racha
        historia.pop()
        historia.insert(0, largo)

    def patrones(historia: list[int]) -> int:
        k = historia[1]
        nucleo = k > 0 and historia[2] == historia[4] == historia[5] == k and historia[3] == k * 3
        return (int(nucleo and historia[0] >= k * 4 and historia[6] >= k)
                + int(nucleo and historia[6] >= k * 4 and historia[0] >= k))

    def linea(celdas: list[bool]) -> int:
        puntos = 0
        color, racha, historia = False, 0, [0] * 7
        for c in celdas:
            if c == color:
                racha += 1
                if racha == 5:
                    puntos += _N1
                elif racha > 5:
                    puntos += 1
            else:
                anadir_historia(racha, historia)
                if not color:
                    puntos += patrones(historia) * _N3
                color, racha = c, 1
        if color:
            anadir_historia(racha, historia)
            racha = 0
        anadir_historia(racha + n, historia)
        return puntos + patrones(historia) * _N3

    for y in range(n):
        resultado += linea(m[y])
    for x in range(n):
        resultado += linea([m[y][x] for y in range(n)])
    for y in range(n - 1):
        for x in range(n - 1):
            if m[y][x] == m[y][x + 1] == m[y + 1][x] == m[y + 1][x + 1]:
                resultado += _N2
    oscuros = sum(sum(fila) for fila in m)
    total = n * n
    k = (abs(oscuros * 20 - total * 10) + total - 1) // total - 1
    return resultado + k * _N4


# --- API -----------------------------------------------------------------------------


def matriz(datos: str) -> list[list[bool]]:
    """Filas de módulos (True = oscuro) sin zona tranquila, con la mejor máscara."""
    candidatas = [_matriz(datos, mascara) for mascara in range(8)]
    penas = [_penalizacion(c) for c in candidatas]
    return candidatas[penas.index(min(penas))]


def texto_terminal(datos: str) -> str:
    """El QR en bloques Unicode, dos filas por carácter y 4 módulos de zona
    tranquila. Como `qrencode -t UTF8`: lo claro es bloque, para que en una
    terminal oscura se vea oscuro sobre claro. Lo que cae fuera es fondo."""
    m = matriz(datos)
    lado = len(m) + 2 * ZONA

    def claro(x: int, y: int) -> bool | None:
        if y >= lado:
            return None  # fuera: el fondo de la terminal
        xx, yy = x - ZONA, y - ZONA
        return not (0 <= xx < len(m) and 0 <= yy < len(m) and m[yy][xx])

    lineas = []
    for y in range(0, lado, 2):
        caracteres = []
        for x in range(lado):
            arriba, abajo = claro(x, y), bool(claro(x, y + 1))
            caracteres.append({(True, True): "█", (True, False): "▀",
                               (False, True): "▄", (False, False): " "}[(arriba, abajo)])
        lineas.append("".join(caracteres))
    return "\n".join(lineas) + "\n"


def svg(datos: str, modulo_px: int = 6) -> str:
    """El QR en SVG: fondo blanco con zona tranquila y un `path` con los oscuros."""
    m = matriz(datos)
    lado = (len(m) + 2 * ZONA) * modulo_px
    p = modulo_px
    trazos = "".join(f"M{(x + ZONA) * p},{(y + ZONA) * p}h{p}v{p}h-{p}z"
                     for y, fila in enumerate(m) for x, oscuro in enumerate(fila) if oscuro)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {lado} {lado}" '
            f'width="{lado}" height="{lado}" shape-rendering="crispEdges">'
            f'<rect width="{lado}" height="{lado}" fill="#fff"/>'
            f'<path fill="#000" d="{trazos}"/></svg>\n')
