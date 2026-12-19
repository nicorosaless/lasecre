"""Cómo se pinta una tarjeta en Telegram (plan-secre-una, 2.1; plan-secre-bark).

Solo quedan `necesito`, `caso` y el buenos días. HTML de la Bot API, una
cabecera fija por clase, como mucho 6 líneas visibles, el resto plegado, y
los enlaces como botones de URL.
"""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from lasecre import render
from lasecre.tarjetas import Boton, Tarjeta


def tarjeta(clase: str, cabecera: str, cuerpo=(), detalle: str = "", botones=(), origen: str = "",
            etiqueta: str = "") -> Tarjeta:
    return Tarjeta(clase=clase, clave=f"{clase}:prueba", cabecera=cabecera, cuerpo=tuple(cuerpo),
                   detalle=detalle, botones=tuple(botones), origen=origen, etiqueta=etiqueta)


# --- un texto de referencia por clase -------------------------------------------------


def test_necesito():
    html, _ = render.pintar(tarjeta("necesito", "enviar correo a secretaria@ejemplo.test",
                                    ["**Asunto:** cambio de grupo"], detalle="Hola, …"))
    assert html == ("enviar correo a secretaria@ejemplo.test\n"
                    "<b>Asunto:</b> cambio de grupo\n"
                    "<blockquote expandable>Hola, …</blockquote>")


def test_el_buenos_dias():
    buenos, teclado = render.pintar(tarjeta("informe", "sábado 21", ["Hoy: clase 10:00 (aula 1)"],
                                            etiqueta="Buenos días"))
    assert buenos == "Buenos días, sábado 21\nHoy: clase 10:00 (aula 1)"
    assert teclado is None


def test_entregar_sirve_tambien_para_editar():
    """`entregar` no sabe si manda o edita: el plano vale para las dos."""
    ediciones = []

    def editar(texto, teclado, html):
        ediciones.append(html)
        if html:
            raise Rechazo("editMessageText: HTTP 400: Bad Request: can't parse entities")

    render.entregar(tarjeta("necesito", "x"), editar)
    assert ediciones == [True, False]


def test_una_clase_desconocida_no_se_pinta():
    with pytest.raises(ValueError):
        render.pintar(tarjeta("chisme", "x"))


# --- escape y negrita -----------------------------------------------------------------------


def test_escapa_el_html_en_todas_partes():
    html, _ = render.pintar(tarjeta("necesito", "a <b>&</b> c", ["x < y && z > w"],
                                    detalle="<script>alert(1)</script>", origen="<yo>"))
    assert html == ("a &lt;b&gt;&amp;&lt;/b&gt; c\n"
                    "x &lt; y &amp;&amp; z &gt; w\n"
                    "<blockquote expandable>&lt;script&gt;alert(1)&lt;/script&gt;</blockquote>")


def test_negrita_solo_una_clave_por_linea_y_nunca_en_el_detalle():
    html, _ = render.pintar(tarjeta("necesito", "**gritando** cabecera",
                                    ["**una** y **otra**"], detalle="**no** en el detalle"))
    assert html == ("gritando cabecera\n"
                    "<b>una</b> y otra\n"
                    "<blockquote expandable>no en el detalle</blockquote>")


def test_la_cabecera_es_una_sola_linea():
    html, _ = render.pintar(tarjeta("necesito", "  dos\nlíneas  "))
    assert html == "dos líneas"


# --- seis líneas visibles ----------------------------------------------------------------


def test_mas_de_seis_lineas_se_pliegan_con_el_detalle():
    cuerpo = [f"línea {i}" for i in range(1, 9)]
    html, _ = render.pintar(tarjeta("necesito", "muchas", cuerpo, detalle="lo de abajo"))
    visible, _, plegado = html.partition("<blockquote expandable>")
    assert visible.splitlines() == ["muchas"] + [f"línea {i}" for i in range(1, 6)]
    assert plegado == "línea 6\nlínea 7\nlínea 8\n\nlo de abajo</blockquote>"


def test_seis_justas_no_se_pliegan():
    html, _ = render.pintar(tarjeta("necesito", "justas", [f"l{i}" for i in range(5)]))
    assert "blockquote" not in html and len(html.splitlines()) == 6


def test_las_lineas_vacias_del_cuerpo_no_cuentan():
    html, _ = render.pintar(tarjeta("necesito", "x", ["a", "", "  ", "b"]))
    assert html == "x\na\nb"


def test_nunca_pasa_del_limite_de_telegram():
    html, _ = render.pintar(tarjeta("necesito", "largo", ["x"], detalle="&" * 9000))
    assert len(render.a_texto(html)) <= render.LIMITE
    assert html.endswith("…</blockquote>")


# --- enlaces como botones ------------------------------------------------------------------


def test_las_urls_del_texto_pasan_a_botones():
    html, teclado = render.pintar(tarjeta(
        "necesito", "build listo en https://ci.ejemplo.test/r/9",
        ["Mira [el informe](https://informe.ejemplo.test/a?b=1&c=2) y https://github.com/x/y"],
        origen="kora"))
    assert "http" not in html
    assert html == "build listo en\nMira el informe y"
    assert teclado == {"inline_keyboard": [[
        {"text": "Abrir", "url": "https://ci.ejemplo.test/r/9"},
        {"text": "el informe", "url": "https://informe.ejemplo.test/a?b=1&c=2"},
        {"text": "Abrir en GitHub", "url": "https://github.com/x/y"}]]}


def test_una_url_del_detalle_tambien_es_boton_y_no_se_repite():
    boton = Boton("Ver", "https://ejemplo.test/a")
    html, teclado = render.pintar(tarjeta("necesito", "x", detalle="ver https://ejemplo.test/a",
                                          botones=[boton]))
    assert "http" not in html
    assert teclado == {"inline_keyboard": [[{"text": "Ver", "url": "https://ejemplo.test/a"}]]}


def test_un_boton_con_url_rara_se_descarta():
    _, teclado = render.pintar(tarjeta("necesito", "x", botones=[
        Boton("malo", "javascript:alert(1)"), Boton("bueno", "https://ejemplo.test")]))
    assert teclado == {"inline_keyboard": [[{"text": "bueno", "url": "https://ejemplo.test"}]]}


def test_los_botones_van_en_filas_de_tres_como_mucho():
    botones = [Boton(f"b{i}", f"https://ejemplo.test/{i}") for i in range(5)]
    _, teclado = render.pintar(tarjeta("necesito", "x", botones=botones))
    assert [len(fila) for fila in teclado["inline_keyboard"]] == [3, 2]


def test_filas_explicitas_se_respetan():
    filas = ((Boton("a", "https://e.test/a"), Boton("b", "https://e.test/b")),
             (Boton("c", "https://e.test/c"),))
    _, teclado = render.pintar(tarjeta("necesito", "x", botones=filas))
    assert [[b["text"] for b in fila] for fila in teclado["inline_keyboard"]] == [["a", "b"], ["c"]]


# --- horas ---------------------------------------------------------------------------------


def test_las_horas_en_madrid_y_sin_segundos():
    assert render.hora(datetime(2026, 11, 21, 17, 47, 33, tzinfo=timezone.utc)) == "18:47"
    html, _ = render.pintar(tarjeta("necesito", "falla a las 18:47:33", ["otra a las 9:05:01"]))
    assert html == "falla a las 18:47\notra a las 9:05"


# --- texto plano si el formato falla -------------------------------------------------------


def test_el_texto_plano_no_lleva_etiquetas_ni_escapes():
    t = tarjeta("necesito", "a < b", [f"l{i}" for i in range(7)] + ["**clave** valor"],
                detalle="detalle & más", botones=[Boton("Ver", "https://ejemplo.test")])
    texto, teclado = render.pintar_plano(t)
    assert texto == ("a < b\nl0\nl1\nl2\nl3\nl4\nl5\nl6\nclave valor\n\n"
                     "detalle & más")
    assert teclado == render.pintar(t)[1]


class Rechazo(Exception):
    pass


def test_si_telegram_rechaza_el_html_se_reenvia_en_plano():
    llamadas = []

    def enviar(texto, teclado, html):
        llamadas.append((texto, html))
        if html:
            raise Rechazo("sendMessage: Bad Request: can't parse entities: unsupported start tag")
        return 77

    t = tarjeta("necesito", "x < y", ["cuerpo"])
    assert render.entregar(t, enviar) == 77
    assert llamadas == [("x &lt; y\ncuerpo", True),
                        ("x < y\ncuerpo", False)]


def test_otro_error_no_se_disfraza_de_formato():
    def enviar(texto, teclado, html):
        raise Rechazo("sendMessage: HTTP 502")

    with pytest.raises(Rechazo):
        render.entregar(tarjeta("necesito", "x"), enviar)


# --- fase 3 ---------------------------------------------------------------------------


def test_el_emoji_del_productor_no_se_repite_tras_el_de_la_clase():
    """«⏰ Entrega…» repetía dos emojis (pendiente de la fase 2)."""
    from lasecre.tarjetas import Tarjeta

    for asunto in ("⏰ Entrega de la práctica mañana", "⚙️ Entrega de la práctica mañana",
                   "👩‍💻 Entrega de la práctica mañana"):
        html, _ = render.pintar(Tarjeta("necesito", "k", asunto))
        assert html == "Entrega de la práctica mañana"
    html, _ = render.pintar(Tarjeta("necesito", "k", "¿Borro la cola?"))
    assert html == "¿Borro la cola?"


def test_un_boton_de_accion_sale_con_callback_data():
    """Fase 4: botones de acción («s:<acción>:<ficha>») junto a los de URL."""
    tarjeta = Tarjeta("necesito", "hilo:1", "migrar tests", ("Te pregunta: ¿borro?",),
                      botones=((Boton("Sí", datos="s:responder:AAAAAAAAAA"),
                                Boton("No", datos="s:responder:BBBBBBBBBB")),
                               (Boton("Abrir en T3", "https://app.t3.codes/threads/e/mcp%3A1"),)))
    _, teclado = render.pintar(tarjeta)
    assert teclado == {"inline_keyboard": [
        [{"text": "Sí", "callback_data": "s:responder:AAAAAAAAAA"},
         {"text": "No", "callback_data": "s:responder:BBBBBBBBBB"}],
        [{"text": "Abrir en T3", "url": "https://app.t3.codes/threads/e/mcp%3A1"}]]}


def test_un_callback_de_mas_de_64_bytes_no_sale():
    tarjeta = Tarjeta("necesito", "hilo:1", "x", botones=(Boton("Sí", datos="s:" + "x" * 70),))
    assert render.pintar(tarjeta)[1] is None
