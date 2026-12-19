"""Las imágenes salen por CLIProxyAPI, con la misma cuenta que responde.

Caso real (2026-11-18): `image_gen` usaba el pool `openai-codex` de Hermes,
con un token caducado desde el 6-11 (`refresh_token_reused`). El proxy sí
genera con gpt-image-2 y cambia solo de una cuenta a la siguiente.
"""

from __future__ import annotations

import json

import pytest

from lasecre import imagenes


class Http:
    def __init__(self, respuesta: dict | Exception):
        self.respuesta = respuesta
        self.peticiones: list[tuple[str, dict, dict]] = []

    def __call__(self, url: str, cuerpo: bytes, cabeceras: dict, timeout: int) -> bytes:
        self.peticiones.append((url, json.loads(cuerpo), cabeceras))
        if isinstance(self.respuesta, Exception):
            raise self.respuesta
        return json.dumps(self.respuesta).encode()


def test_pide_gpt_image_2_al_proxy_con_su_clave_y_devuelve_la_imagen():
    http = Http({"data": [{"b64_json": "QUJD", "revised_prompt": "un gato"}]})
    r = imagenes.generar("un gato", "landscape", "medium", clave="k", http=http)
    url, cuerpo, cabeceras = http.peticiones[0]
    assert url == "http://127.0.0.1:8317/v1/images/generations"
    assert cuerpo == {"model": "gpt-image-2", "prompt": "un gato", "size": "1536x1024",
                      "quality": "medium", "n": 1}
    assert cabeceras["Authorization"] == "Bearer k"
    assert r == {"b64": "QUJD", "revised_prompt": "un gato"}


def test_sin_imagen_en_la_respuesta_es_un_error_claro():
    with pytest.raises(imagenes.ErrorImagen, match="sin imagen"):
        imagenes.generar("x", "square", "medium", clave="k", http=Http({"data": []}))


def test_un_fallo_del_proxy_es_un_error_claro():
    with pytest.raises(imagenes.ErrorImagen, match="proxy"):
        imagenes.generar("x", "square", "medium", clave="k", http=Http(OSError("caído")))


def test_un_formato_desconocido_va_a_cuadrado():
    http = Http({"data": [{"b64_json": "QUJD"}]})
    imagenes.generar("x", "raro", "high", clave="k", http=http)
    assert http.peticiones[0][1]["size"] == "1024x1024"


class HttpCrudo(Http):
    def __call__(self, url, cuerpo, cabeceras, timeout):
        self.peticiones.append((url, cuerpo, cabeceras))
        return json.dumps(self.respuesta).encode()


def test_editar_manda_las_fotos_en_multipart_a_images_edits():
    http = HttpCrudo({"data": [{"b64_json": "QUJD"}]})
    r = imagenes.editar("ponle un sombrero", [(b"\x89PNG-uno", "foto.png"), (b"\x89PNG-dos", "otra.jpg")],
                        "portrait", "medium", clave="k", http=http)
    url, cuerpo, cabeceras = http.peticiones[0]
    assert url == "http://127.0.0.1:8317/v1/images/edits"
    assert cabeceras["Content-Type"].startswith("multipart/form-data; boundary=")
    assert b'name="model"\r\n\r\ngpt-image-2' in cuerpo
    assert b'name="size"\r\n\r\n1024x1536' in cuerpo
    assert cuerpo.count(b'name="image[]"') == 2 and b"\x89PNG-dos" in cuerpo
    assert b'filename="otra.jpg"' in cuerpo and b"Content-Type: image/jpeg" in cuerpo
    assert r["b64"] == "QUJD"


def test_leer_foto_local(tmp_path):
    foto = tmp_path / "foto.png"
    foto.write_bytes(b"png")
    assert imagenes.leer_foto(str(foto)) == (b"png", "foto.png")
