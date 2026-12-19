"""Un PDF mínimo escrito a mano, para probar la rama de `pdftotext` de verdad.

No hay fixture binario en el repo: el PDF se construye aquí, con su xref y sus
desplazamientos correctos, para que `pdftotext -layout` lo lea como leería
cualquier enunciado de Raco.
"""

from __future__ import annotations


def pdf_minimo(lineas: list[str]) -> bytes:
    contenido = (
        "BT\n/F1 12 Tf\n72 720 Td\n14 TL\n"
        + "".join(f"({linea}) Tj\nT*\n" for linea in lineas)
        + "ET\n"
    )
    flujo = contenido.encode("latin-1")
    objetos = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
        b"<< /Length " + str(len(flujo)).encode() + b" >>\nstream\n" + flujo + b"endstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    salida = bytearray(b"%PDF-1.4\n")
    desplazamientos: list[int] = []
    for numero, cuerpo in enumerate(objetos, start=1):
        desplazamientos.append(len(salida))
        salida += b"%d 0 obj\n" % numero + cuerpo + b"\nendobj\n"
    inicio_xref = len(salida)
    salida += b"xref\n0 %d\n" % (len(objetos) + 1)
    salida += b"0000000000 65535 f \n"
    for desplazamiento in desplazamientos:
        salida += b"%010d 00000 n \n" % desplazamiento
    salida += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objetos) + 1,
        inicio_xref,
    )
    return bytes(salida)
