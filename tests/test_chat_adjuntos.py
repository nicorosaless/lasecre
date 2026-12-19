"""Adjuntos del chat de la app: `lasecre.chat_adjuntos` y sus rutas del enlace."""

from __future__ import annotations

import http.client
import json
import stat
from datetime import datetime, timedelta, timezone

import pytest

from lasecre import chat_adjuntos, chat_app
from test_enlace_chat import UID, caja, pedir  # noqa: F401 — fixtures

PDF = b"%PDF-1.4 apuntes"


def modo(ruta) -> int:
    return stat.S_IMODE(ruta.stat().st_mode)


def test_guarda_0700_0600_con_nombre_saneado(tmp_path):
    a = chat_adjuntos.Adjuntos(tmp_path)
    ficha = a.guardar("../../etc/Práctica 3.pdf", "application/pdf", PDF)
    assert ficha["nombre"] == "Práctica 3.pdf" and ficha["tipo"] == "application/pdf"
    assert ficha["bytes"] == len(PDF) and len(ficha["id"]) == 16
    r = a.resolver(ficha["id"])
    assert r["ruta"].read_bytes() == PDF
    assert r["ruta"].parent.parent == tmp_path / "chat-adjuntos"
    assert modo(r["ruta"]) == 0o600 and modo(r["ruta"].parent) == 0o700
    assert modo(tmp_path / "chat-adjuntos") == 0o700


@pytest.mark.parametrize("nombre,esperado", [
    (None, "adjunto"), ("", "adjunto"), ("..", "adjunto"), ("a\x00b/c:d.txt", "c_d.txt"),
    ("x" * 300 + ".pdf", "x" * 116 + ".pdf"),
])
def test_nombre_seguro(nombre, esperado):
    assert chat_adjuntos.nombre_seguro(nombre) == esperado


def test_tipo_raro_es_octet_stream(tmp_path):
    ficha = chat_adjuntos.Adjuntos(tmp_path).guardar("x", "texto; rm -rf", b"1")
    assert ficha["tipo"] == "application/octet-stream"


@pytest.mark.parametrize("id_", ["../x", "", "zzzzzzzzzzzzzzzz", "0123456789abcdef", None])
def test_resolver_un_id_malo_o_que_no_esta_es_none(tmp_path, id_):
    assert chat_adjuntos.Adjuntos(tmp_path).resolver(id_) is None


def test_vacio_o_demasiado_grande_es_invalido(tmp_path, monkeypatch):
    a = chat_adjuntos.Adjuntos(tmp_path)
    with pytest.raises(chat_adjuntos.Invalido):
        a.guardar("x", "text/plain", b"")
    monkeypatch.setattr(chat_adjuntos, "TOPE_BYTES", 3)
    with pytest.raises(chat_adjuntos.Invalido):
        a.guardar("x", "text/plain", b"1234")


def test_limpiar_borra_los_de_mas_de_30_dias(tmp_path):
    a = chat_adjuntos.Adjuntos(tmp_path)
    ahora = datetime(2026, 12, 10, tzinfo=timezone.utc)
    viejo = a.guardar("v.txt", "text/plain", b"1", ahora=ahora - timedelta(days=31))
    nuevo = a.guardar("n.txt", "text/plain", b"1", ahora=ahora - timedelta(days=2))
    assert a.limpiar(ahora) == 1
    assert a.resolver(viejo["id"]) is None and a.resolver(nuevo["id"]) is not None


def test_clase_de():
    assert [chat_adjuntos.clase_de(t) for t in ("image/png", "audio/m4a", "application/pdf")] \
        == ["imagen", "audio", "documento"]


# --- por el enlace -----------------------------------------------------------------------

def subir(c, cuerpo: bytes, nombre="Práctica 3.pdf", tipo="application/pdf", cabeceras=None,
          largo=None):
    from urllib.parse import quote

    conexion = http.client.HTTPConnection("127.0.0.1", c.puerto, timeout=10)
    cab = dict(cabeceras if cabeceras is not None else c.auth)
    cab["Content-Type"] = tipo
    cab["Content-Length"] = str(len(cuerpo) if largo is None else largo)
    ruta = "/api/chat/adjuntos" + (f"?nombre={quote(nombre)}" if nombre is not None else "")
    conexion.request("POST", ruta, body=cuerpo if largo is None else b"", headers=cab)
    r = conexion.getresponse()
    datos = json.loads(r.read() or b"{}")
    conexion.close()
    return r.status, datos


def test_http_sube_un_adjunto(caja):
    codigo, datos = subir(caja, PDF)
    assert codigo == 201
    assert datos == {"ok": True, "id": datos["id"], "nombre": "Práctica 3.pdf",
                     "tipo": "application/pdf", "bytes": len(PDF)}
    r = chat_adjuntos.Adjuntos(caja.raiz).resolver(datos["id"])
    assert r["ruta"].read_bytes() == PDF


def test_http_sin_las_dos_llaves_es_403(caja):
    from test_enlace_chat import TAILNET

    assert subir(caja, PDF, cabeceras=TAILNET)[0] == 403
    assert not (caja.raiz / "chat-adjuntos").exists()


def test_http_mas_de_25_mb_es_413_sin_leer(caja):
    assert subir(caja, b"", largo=chat_adjuntos.TOPE_BYTES + 1)[0] == 413


def test_http_vacio_es_400_y_sin_nombre_vale(caja):
    assert subir(caja, b"")[0] == 400
    codigo, datos = subir(caja, b"hola", nombre=None, tipo="text/plain")
    assert codigo == 201 and datos["nombre"] == "adjunto"


def test_http_mensaje_con_adjunto_y_sin_texto(caja):
    _, ficha = subir(caja, PDF)
    codigo, datos, _ = pedir(caja, "POST", "/api/chat/mensajes",
                             {"uid": UID, "texto": "", "adjuntos": [{"id": ficha["id"]}]})
    assert codigo == 202, datos
    [entrada] = chat_app.DiarioChat(caja.raiz).historial()
    assert entrada["adjuntos"] == [{"id": ficha["id"], "nombre": "Práctica 3.pdf",
                                    "tipo": "application/pdf", "bytes": len(PDF)}]


@pytest.mark.parametrize("adjunto", [{"id": "0123456789abcdef"}, {"id": "../../etc"},
                                     {"ruta": "/etc/passwd"}, {}])
def test_http_un_adjunto_que_no_es_nuestro_es_400(caja, adjunto):
    codigo, datos, _ = pedir(caja, "POST", "/api/chat/mensajes",
                             {"uid": UID, "texto": "mira", "adjuntos": [adjunto]})
    assert codigo == 400, datos
    assert chat_app.DiarioChat(caja.raiz).historial() == []


def test_http_sin_texto_ni_adjuntos_sigue_vacio(caja):
    codigo, _, _ = pedir(caja, "POST", "/api/chat/mensajes", {"uid": UID, "texto": ""})
    assert codigo == 400
