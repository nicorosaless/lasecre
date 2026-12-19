import base64
import io
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

# Pillow solo hace falta para pintar las capturas de prueba (dependencia de desarrollo).
Image = pytest.importorskip("PIL.Image")
ImageDraw = pytest.importorskip("PIL.ImageDraw")

from lasecre.cua_paso import actuar


class Ventana:
    def __init__(self):
        self.titulo = "Archivo"
        self.puntos = [100]
        self.clicks = []
        self.correcto = True

    @contextmanager
    def sesion(self):
        yield self

    def llamar(self, herramienta, args):
        if herramienta == "list_windows":
            return {
                "windows": [
                    {
                        "window_id": 7,
                        "pid": 8,
                        "title": self.titulo,
                        "app_name": "Archivo",
                    }
                ]
            }
        if herramienta == "click":
            self.clicks.append((args["x"], args["y"]))
            if self.correcto:
                self.titulo = "Informe"
            return {}
        im = Image.new("RGB", (380, 100), "white")
        for x in self.puntos:
            ImageDraw.Draw(im).rectangle((x - 7, 42, x + 7, 58), fill="red")
        b = io.BytesIO()
        im.save(b, "PNG")
        return {
            "window_title": self.titulo,
            "elements": [],
            "snapshot_id": "s",
            "screenshot_png_b64": base64.b64encode(b.getvalue()).decode(),
        }


def test_aprende_solo_el_clic_verificado_y_se_abstiene_ante_dos(tmp_path):
    v = Ventana()
    svc = SimpleNamespace(
        driver=v,
        rutas=SimpleNamespace(raiz_estado=tmp_path),
        almacen=None,
        propietario=1,
        reloj=lambda: None,
        escritorio_estado=lambda: {"estado": "tuyo"},
    )

    def paso(**coords):
        return actuar(svc, 7, "informe", "INFORME", "Informe", **coords)

    assert paso(x=100, y=50)["ok"]
    v.titulo, v.puntos = "Archivo", [200]
    assert paso()["via"] == "memoria"
    assert v.clicks[-1] == (200, 50)
    v.titulo, v.puntos = "Archivo", [100, 260]
    assert paso()["estado"] == "ambiguo"
    assert len(v.clicks) == 2


def test_un_efecto_sin_confirmar_no_enseña_ni_repite(tmp_path, monkeypatch):
    from lasecre import cua_paso

    monkeypatch.setattr(cua_paso.time, "monotonic", iter([1.0, 4.0]).__next__)
    v = Ventana()
    v.correcto = False
    svc = SimpleNamespace(
        driver=v,
        rutas=SimpleNamespace(raiz_estado=tmp_path),
        almacen=None,
        propietario=1,
        reloj=lambda: None,
        escritorio_estado=lambda: {"estado": "tuyo"},
    )
    resultado = actuar(svc, 7, "informe", "INFORME", "Informe", x=100, y=50)
    assert resultado["estado"] == "efecto_no_verificado"
    assert v.clicks == [(100, 50)]
    assert not list(tmp_path.rglob("*.json"))


def test_reserva_sensible_y_revocacion(tmp_path):
    from lasecre.cua_paso import memoria

    v = Ventana()
    svc = SimpleNamespace(
        driver=v,
        rutas=SimpleNamespace(raiz_estado=tmp_path),
        almacen=None,
        propietario=1,
        reloj=lambda: None,
        escritorio_estado=lambda: {"estado": "ocupado"},
    )

    def paso(**coords):
        return actuar(svc, 7, "informe", "INFORME", "Informe", **coords)

    assert paso()["estado"] == "sin_reserva"
    svc.escritorio_estado = lambda: {"estado": "tuyo"}
    v.titulo = "Login"
    assert paso(x=100, y=50)["estado"] == "pantalla_no_apta"
    assert not v.clicks
    v.titulo = "Archivo"
    assert paso(x=100, y=50)["ok"]
    identificador = memoria(tmp_path)["pasos"][0]["id"]
    assert memoria(tmp_path, identificador)["ok"]
    v.titulo = "Archivo"
    assert paso()["estado"] == "necesita_demostracion"


def test_control_accesible_usa_token_sin_capturar(tmp_path):
    class Accesible(Ventana):
        def llamar(self, herramienta, args):
            if herramienta == "get_window_state":
                assert not args["include_screenshot"]
                return {
                    "window_title": self.titulo,
                    "snapshot_id": "s",
                    "elements": [
                        {
                            "element_index": 1,
                            "element_token": "s:1",
                            "role": "push button",
                            "label": "INFORME",
                        }
                    ],
                }
            if herramienta == "click":
                assert args["element_token"] == "s:1"
                self.titulo = "Informe"
                return {}
            return super().llamar(herramienta, args)

    svc = SimpleNamespace(
        driver=Accesible(),
        rutas=SimpleNamespace(raiz_estado=tmp_path),
        almacen=None,
        propietario=1,
        reloj=lambda: None,
        escritorio_estado=lambda: {"estado": "tuyo"},
    )
    assert actuar(svc, 7, "informe", "INFORME", "Informe") == {
        "ok": True,
        "via": "atspi",
        "estado": "verificado",
    }
    assert not list(tmp_path.rglob("*.json"))


def test_checkout_opaco_se_bloquea_antes_del_clic(tmp_path):
    v = Ventana()
    v.titulo = "Checkout"
    svc = SimpleNamespace(
        driver=v,
        rutas=SimpleNamespace(raiz_estado=tmp_path),
        almacen=None,
        propietario=1,
        reloj=lambda: None,
        escritorio_estado=lambda: {"estado": "tuyo"},
    )
    assert not actuar(svc, 7, "catalogo", "INFORME", "Informe", x=100, y=50)["ok"]
    assert v.clicks == []


def test_pestana_sin_titulo_previo_ni_coordenadas(tmp_path):
    class Editor(Ventana):
        def llamar(self, herramienta, args):
            if herramienta == "list_windows":
                respuesta = super().llamar(herramienta, args)
                respuesta["windows"][0]["app_name"] = "gnome-text-editor"
                return respuesta
            if herramienta == "click":
                self.clicks.append((args["x"], args["y"]))
                self.titulo = "Informe (~/) - Text Editor"
                return {}
            im = Image.new("RGB", (380, 200), "white")
            from PIL import ImageFont

            for x in self.puntos:
                ImageDraw.Draw(im).text(
                    (x, 58),
                    "Informe",
                    font=ImageFont.truetype("DejaVuSans.ttf", 16),
                    fill="black",
                )
            ImageDraw.Draw(im).text((10, 125), "Informe", fill="black")
            b = io.BytesIO()
            im.save(b, "PNG")
            return {
                "window_title": self.titulo,
                "snapshot_id": "s",
                "elements": [{"role": "tab list", "frame": {"h": 40.0, "w": 370.0}}],
                "screenshot_png_b64": base64.b64encode(b.getvalue()).decode(),
            }

    v = Editor()
    svc = SimpleNamespace(
        driver=v,
        rutas=SimpleNamespace(raiz_estado=tmp_path),
        almacen=None,
        propietario=1,
        reloj=lambda: None,
        escritorio_estado=lambda: {"estado": "tuyo"},
    )

    def abrir():
        v.titulo = "Inicio (~/) - Text Editor"
        return actuar(svc, 7, "Informe", "Informe", None)

    assert abrir().get("via") == "ocr"
    assert 100 < v.clicks[0][0] < 160 and 55 < v.clicks[0][1] < 80
    v.puntos = [185]
    assert abrir()["via"] == "memoria"
    v.puntos = [20, 200]
    assert abrir()["estado"] == "ambiguo"
    v.puntos = []
    assert not abrir()["ok"]
    assert len(v.clicks) == 2


def test_app_unica_y_lectura_tras_el_efecto(tmp_path):
    class Editor(Ventana):
        visibles = 1
        texto = "Primera\nSegunda"

        def llamar(self, herramienta, args):
            if herramienta == "list_windows":
                v = {
                    "window_id": 7,
                    "pid": 8,
                    "title": self.titulo,
                    "app_name": "gnome-text-editor",
                    "is_on_screen": True,
                }
                return {"windows": [v] * self.visibles + [dict(v, is_on_screen=False)]}
            if herramienta == "click":
                self.clicks.append(args["element_token"])
                self.titulo = "Informe (~/) - Text Editor"
                return {}
            assert not args["include_screenshot"]
            return {
                "window_title": self.titulo,
                "snapshot_id": "s",
                "tree_markdown": '- tab panel = "Notas"\n  - [2] text box "Otra"\n- tab panel = "Informe"\n  - [4] text box "Primera"',
                "elements": [
                    {"role": "text box", "label": "Otra", "element_index": 2},
                    {"role": "button", "label": "Informe", "element_token": "s:1"},
                    {
                        "role": "text box",
                        "element_index": 4,
                        "label": self.texto if self.clicks else "Inicio",
                    },
                ],
            }

    v = Editor()
    svc = SimpleNamespace(
        driver=v,
        rutas=SimpleNamespace(raiz_estado=tmp_path),
        almacen=None,
        propietario=1,
        reloj=lambda: None,
        escritorio_estado=lambda: {"estado": "tuyo"},
    )

    def abrir(wid=None, **args):
        v.titulo = "Inicio (~/) - Text Editor"
        return actuar(
            svc,
            wid,
            "Informe",
            "Informe",
            None,
            app_nombre="GNOME-text-editor",
            leer_linea=True,
            **args,
        )

    assert abrir(99)["estado"] == "contexto_cambiado"
    assert abrir(x=10, y=15)["estado"] == "destino_invalido"
    v.visibles = 0
    assert abrir()["estado"] == "ventana_ausente"
    v.visibles = 2
    assert abrir()["estado"] == "ventana_ambigua"
    assert not v.clicks
    v.visibles = 1
    assert abrir()["primera_linea"] == "Primera"
    assert abrir(7)["primera_linea"] == "Primera"
    v.texto = "Contraseña de ejemplo"
    assert abrir() == {"ok": True, "estado": "verificado", "via": "atspi"}
    assert len(v.clicks) == 3


def test_lectura_descarta_otra_ventana_y_campos_ambiguos():
    from lasecre.cua_paso import _primera_linea

    campo = {"role": "text box", "label": "texto", "element_index": 1}
    datos = {
        "window_title": "Otro",
        "elements": [campo],
        "tree_markdown": '- tab panel = "Otro"\n  - [1] text box "texto"',
    }
    assert _primera_linea(datos, "Otro") == "texto"
    assert _primera_linea(datos, "Informe") is None
    datos["elements"].append(campo)
    assert _primera_linea(datos, "Otro") is None
    datos["elements"] = [campo, {"role": "password text"}]
    assert _primera_linea(datos, "Otro") is None


def test_secuencia_verifica_inicio_parada_y_revocacion(tmp_path, monkeypatch):
    from lasecre import cua_paso

    v = Ventana()
    v.titulo = "beta.png"
    svc = SimpleNamespace(
        driver=v,
        rutas=SimpleNamespace(raiz_estado=tmp_path),
        escritorio_estado=lambda: {"estado": "tuyo"},
    )

    def listar(tool, args):
        assert tool == "list_windows"
        return {
            "windows": [
                {
                    "window_id": 7,
                    "pid": 8,
                    "title": v.titulo,
                    "app_name": "Eog",
                    "is_on_screen": True,
                }
            ]
        }

    v.llamar = listar

    def pulsar(servicio, sesion, ventana, paso, objetivo, titulo, *args):
        v.clicks.append(objetivo)
        if not v.correcto:
            return cua_paso.fallo("ambiguo")
        v.titulo = titulo
        return {"ok": True, "via": "atspi"}

    monkeypatch.setattr(cua_paso, "_pulsar", pulsar)
    pasos = [
        {"app": "Eog", "objetivo": "Back", "verificar_titulo": "alpha.png"},
        {"app": "Eog", "objetivo": "Forward", "verificar_titulo": "beta.png"},
    ]

    def hacer(plan=None):
        return cua_paso.secuencia(svc, "fotos", plan)

    assert hacer()["estado"] == "secuencia_desconocida"
    for invalido in [
        {"objetivo": "Delete"},
        {"x": 7},
        {"leer_linea": True},
        {"app": "otra"},
    ]:
        assert hacer([pasos[0], pasos[1] | invalido])["estado"] == "secuencia_invalida"
    assert not v.clicks
    v.correcto = False
    assert hacer(pasos)["estado"] == "ambiguo"
    assert v.clicks == ["Back"] and not cua_paso.memoria(tmp_path)["pasos"]
    v.correcto = True
    assert hacer(pasos)["estado"] == "aprendida"
    assert hacer()["estado"] == "reutilizada"
    assert hacer(pasos[::-1])["estado"] == "nombre_ocupado"
    v.titulo = "otra.png"
    assert hacer()["estado"] == "inicio_distinto"
    assert len(v.clicks) == 5
    v.titulo = "beta.png"
    assert cua_paso.secuencia(svc, "galería", pasos)["estado"] == "reutilizada"
    assert cua_paso.secuencia(svc, "GALERÍA")["ok"]
    (ficha,) = cua_paso.memoria(tmp_path)["pasos"]
    assert ficha["alias"] == ["galería"]
    assert cua_paso.memoria(tmp_path, ficha["id"])["ok"]
    assert cua_paso.secuencia(svc, "galería")["estado"] == "secuencia_desconocida"
    assert hacer()["estado"] == "secuencia_desconocida"


def test_reanuda_solo_en_el_contexto_del_prefijo_confirmado(tmp_path, monkeypatch):
    from lasecre import cua_paso

    v = Ventana()
    svc = SimpleNamespace(
        driver=v,
        rutas=SimpleNamespace(raiz_estado=tmp_path),
        escritorio_estado=lambda: {"estado": "tuyo", "dueno": "prueba"},
    )
    ventana = {
        "window_id": 7,
        "pid": 8,
        "title": "c.png",
        "app_name": "Eog",
        "is_on_screen": True,
    }
    v.llamar = lambda tool, args: {"windows": [ventana]}

    def pulsar(servicio, sesion, actual, paso, objetivo, titulo, *args):
        if not v.correcto and titulo == "a.png":
            return cua_paso.fallo("ambiguo")
        v.clicks.append(titulo)
        ventana["title"] = titulo
        return {"ok": True, "via": "atspi"}

    monkeypatch.setattr(cua_paso, "_pulsar", pulsar)
    pasos = [
        {"app": "Eog", "objetivo": "Back", "verificar_titulo": t}
        for t in ("b.png", "a.png")
    ]
    for primera in (True, False):
        ventana["title"] = "c.png"
        v.correcto = False
        v.clicks.clear()
        plan = pasos if primera else None
        assert cua_paso.secuencia(svc, "viaje", plan)["estado"] == "ambiguo"
        v.correcto = True
        ventana["pid"] = 10
        ventana["title"] = "c.png"
        assert not cua_paso.secuencia(svc, "viaje")["ok"]
        ventana["pid"] = 8
        ventana["title"] = "b.png"
        resultado = cua_paso.secuencia(svc, "viaje")
        assert resultado["ok"] and resultado["reanudada_desde"] == 1
        assert v.clicks == ["b.png", "a.png"]


def test_ocr_reune_extension_solo_en_la_misma_linea_y_sin_salto():
    from lasecre.cua_ocr import palabras

    filas = [
        ("informe.", 20, 10, 95, 13),
        ("pdf", 96, 11, 25, 14),
        ("otro.", 200, 10, 70, 13),
        ("txt", 310, 10, 22, 14),
        ("foto.", 20, 60, 55, 14),
        ("jpg", 76, 80, 20, 13),
    ]
    assert [p[0] for p in palabras(filas)] == [
        "informe.pdf",
        "otro.",
        "txt",
        "foto.",
        "jpg",
    ]
