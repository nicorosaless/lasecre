"""La página de un aviso: lo que abre tocar la notificación de Bark."""

from datetime import datetime, timedelta, timezone

from lasecre import eventos, pagina_aviso

AHORA = datetime(2026, 11, 28, 10, 0, tzinfo=timezone.utc)
BOT = "secre_prueba_bot"


def registrar(tmp_path, **campos):
    datos = {"clave": "correo:hilo", "origen": "correo", "grupo": "correo",
             "titulo": "Ana te pide la memoria", "resumen": "Antes de las <18:00>.",
             "url_externa": "https://mail.google.com/mail/u/0/#inbox/1a21ded13470dd12"}
    datos.update(campos)
    fila, _ = eventos.Libro(tmp_path).registrar(eventos.Evento.desde_dict(datos), AHORA - timedelta(hours=2))
    return eventos.Libro(tmp_path).buscar(fila.short_id)


def test_la_pagina_lleva_el_aviso_entero_y_los_botones(tmp_path):
    fila = registrar(tmp_path, detalle_md="- **De:** Ana\n- `memoria.pdf`\n> cita")
    html = pagina_aviso.pagina(fila, bot=BOT, ahora=AHORA)
    assert "Ana te pide la memoria" in html and "Antes de las &lt;18:00&gt;." in html
    assert "<li><strong>De:</strong> Ana</li>" in html and "<code>memoria.pdf</code>" in html
    assert "<blockquote>cita</blockquote>" in html
    assert f'href="https://t.me/{BOT}?start=ev_{fila.short_id}">Hablar con la secre' in html
    assert 'href="googlegmail:///cv=1a21ded13470dd12">Abrir en la app de Gmail' in html
    assert ('href="https://mail.google.com/mail/u/0/mu/mp/#cv/All%20Mail/1a21ded13470dd12">'
            "Abrir en Gmail web") in html
    assert "Abrir en Mail" not in html and "hace 2 h" in html


def test_lo_que_no_es_gmail_tiene_un_solo_boton_de_fuente(tmp_path):
    fila = registrar(tmp_path, clave="ci:x", grupo="ci",
                     url_externa="https://github.com/demo/demo/actions")
    html = pagina_aviso.pagina(fila, bot=BOT, ahora=AHORA)
    assert "Abrir en GitHub" in html and "googlegmail" not in html


def test_un_hilo_de_t3_tambien_se_abre_en_la_app_del_mac(tmp_path):
    """El iPhone abre `app.t3.codes/threads/…` en la app (universal link); el
    Mac no: allí solo `t3code://threads/…` abre T3 Code (2026-12-07)."""
    url = "https://app.t3.codes/threads/ent-1/thread%3Adelegated-task%3Acommand%253Amcp"
    fila = registrar(tmp_path, clave="t3:x", grupo="t3", url_externa=url)
    html = pagina_aviso.pagina(fila, bot=BOT, ahora=AHORA)
    assert f'href="{url}">Abrir en T3' in html
    assert ('href="t3code://threads/ent-1/thread%3Adelegated-task%3Acommand%253Amcp">'
            "Abrir en la app del Mac") in html
    otra = registrar(tmp_path, clave="ci:y", grupo="ci", url_externa="https://github.com/d/d")
    assert "t3code:" not in pagina_aviso.pagina(otra, bot=BOT, ahora=AHORA)


def test_el_markdown_no_deja_pasar_html_ni_enlaces_raros(tmp_path):
    md = pagina_aviso.markdown('<script>x</script> [mal](javascript:alert(1)) [bien](https://a.b/c)')
    assert "<script>" not in md and 'href="javascript' not in md
    assert '<a href="https://a.b/c">bien</a>' in md


def test_el_contexto_no_sale_en_la_pagina(tmp_path):
    fila = registrar(tmp_path, contexto={"secreto": "no-debe-salir"})
    assert "no-debe-salir" not in pagina_aviso.pagina(fila, bot=BOT, ahora=AHORA)


def test_la_lista_enlaza_cada_aviso(tmp_path):
    a = registrar(tmp_path)
    b = registrar(tmp_path, clave="caja:disco", grupo="caja", titulo="Disco al 91 %", url_externa="")
    html = pagina_aviso.lista(eventos.Libro(tmp_path).recientes(limite=10, activos=False), ahora=AHORA)
    assert f"/a/{a.short_id}" in html and f"/a/{b.short_id}" in html and "Disco al 91 %" in html


def test_gmail_app_solo_con_un_hilo_de_gmail():
    assert pagina_aviso.gmail_app("https://github.com/x") == ""
    assert pagina_aviso.gmail_app("https://mail.google.com/mail/u/0/") == ""


def test_la_api_da_los_avisos_para_la_app_sin_contexto(tmp_path):
    a = registrar(tmp_path, contexto={"secreto": "no-debe-salir"}, detalle_md="- **De:** Ana")
    datos = pagina_aviso.api(eventos.Libro(tmp_path).recientes(limite=10, activos=False), bot=BOT)
    assert "no-debe-salir" not in repr(datos)
    assert datos["grupos"]["correo"] == {"nombre": "Correo", "icono": pagina_aviso.pushes.icono("correo")}
    aviso, = datos["avisos"]
    assert aviso["id"] == a.short_id and aviso["grupo"] == "correo"
    assert aviso["titulo"] == "Ana te pide la memoria" and aviso["detalle"] == "- **De:** Ana"
    assert aviso["secre"] == f"https://t.me/{BOT}?start=ev_{a.short_id}"
    assert aviso["fuente"] == {
        "nombre": "Gmail", "url": a.url_externa, "app": "googlegmail:///cv=1a21ded13470dd12",
        "web_movil": "https://mail.google.com/mail/u/0/mu/mp/#cv/All%20Mail/1a21ded13470dd12"}
    assert aviso["respuestas"] == []
    assert aviso["ultima"] == "2026-11-28T08:00:00+00:00" and aviso["veces"] == 1
    assert aviso["resuelto"] is False


def test_la_api_sin_fuente_ni_bot(tmp_path):
    registrar(tmp_path, url_externa="")
    aviso, = pagina_aviso.api(eventos.Libro(tmp_path).recientes(limite=10, activos=False), bot="")["avisos"]
    assert aviso["fuente"] is None and aviso["secre"] == ""


def test_la_fuente_de_un_correo_con_cuenta_y_message_id(tmp_path):
    fila = registrar(tmp_path, contexto={
        "cuenta": "upc", "cuenta_email": "marta@uni.example", "gmail_hilo": "19a0b1c2d3e4f5a6",
        "gmail_mensaje": "19a0b1c2d3e4f5a7", "rfc822_message_id": "CAF+x/1@mail.gmail.com"})
    assert pagina_aviso.fuente_de(fila) == {
        "nombre": "Gmail", "url": fila.url_externa, "app": "googlegmail:///cv=19a0b1c2d3e4f5a6",
        "mail": "message://%3CCAF%2Bx%2F1@mail.gmail.com%3E",
        "web_movil": "https://mail.google.com/mail/u/marta@uni.example/mu/mp/"
                     "#cv/All%20Mail/19a0b1c2d3e4f5a6"}
    html = pagina_aviso.pagina(fila, bot="", ahora=AHORA)
    assert 'href="message://%3CCAF%2Bx%2F1@mail.gmail.com%3E">Abrir en Mail' in html
    datos = pagina_aviso.api([fila], bot="")
    assert "gmail_mensaje" not in repr(datos) and "cuenta" not in datos["avisos"][0]


def test_la_fuente_sin_contexto_ni_url_de_hilo(tmp_path):
    fila = registrar(tmp_path, url_externa="https://mail.google.com/mail/u/0/",
                     contexto={"rfc822_message_id": "<a@b>"})
    assert pagina_aviso.fuente_de(fila) == {"nombre": "Gmail", "url": fila.url_externa, "app": "",
                                           "mail": "message://%3Ca@b%3E"}
    assert pagina_aviso.fuente_de(registrar(tmp_path, clave="caja:x", grupo="caja", titulo="Disco",
                                            url_externa="")) is None


def test_la_api_lleva_las_respuestas_que_le_dan(tmp_path):
    a = registrar(tmp_path)
    libro = eventos.Libro(tmp_path)
    libro.responder(a.short_id, uid="aaaaaaaa-1", accion="responder", texto="Vale",
                    cuando="2026-11-30T12:00:00Z")
    historial = libro.respuestas_de([a.short_id])
    aviso, = pagina_aviso.api([a], bot="", respuestas=lambda sid: historial.get(sid, []))["avisos"]
    assert aviso["respuestas"] == [{"accion": "responder", "texto": "Vale",
                                    "cuando": "2026-11-30T12:00:00+00:00", "origen": "app"}]


def test_la_api_da_un_titulo_humano_y_sin_resumen_de_relleno(tmp_path):
    registrar(tmp_path, clave="caja:proxy", grupo="caja", url_externa="", resumen="",
              titulo="**Proxy** de modelos caído: `systemctl --user restart proxy`")
    aviso, = pagina_aviso.api(eventos.Libro(tmp_path).recientes(limite=10, activos=False), bot="")["avisos"]
    assert aviso["titulo"] == "Proxy de modelos caído"
    assert aviso["resumen"] == ""
    assert "systemctl --user restart proxy" in aviso["detalle"]
    assert aviso["grupo_nombre"] == "Caja"


def test_el_resumen_sale_del_detalle_sin_markdown(tmp_path):
    registrar(tmp_path, resumen="", detalle_md="## Qué pasa\n- **Gateway** devuelve 503")
    aviso, = pagina_aviso.api(eventos.Libro(tmp_path).recientes(limite=10, activos=False), bot="")["avisos"]
    assert aviso["resumen"] == "Qué pasa"


def test_el_resumen_no_repite_el_titulo_cortado(tmp_path):
    largo = "El gateway de la secre no está conectado a Telegram (retrying): reinícialo"
    registrar(tmp_path, resumen="", titulo=largo[:40] + "…", detalle_md=largo)
    aviso, = pagina_aviso.api(eventos.Libro(tmp_path).recientes(limite=10, activos=False), bot="")["avisos"]
    assert aviso["resumen"] == ""


def test_una_resolucion_apuntada_nace_resuelta(tmp_path):
    registrar(tmp_path, clave="caja:r", grupo="caja", url_externa="",
              titulo="Ya está resuelto lo de «disco-home».")
    aviso, = pagina_aviso.api(eventos.Libro(tmp_path).recientes(limite=10, activos=False), bot="")["avisos"]
    assert aviso["resuelto"] is True


def test_la_api_filtra_por_estado_y_limite(tmp_path):
    registrar(tmp_path, clave="a:1", titulo="Uno")
    registrar(tmp_path, clave="a:2", titulo="Dos distinto")
    registrar(tmp_path, clave="a:3", titulo="Resuelto: algo")
    filas = eventos.Libro(tmp_path).recientes(limite=10, activos=False)
    assert len(pagina_aviso.api(filas, bot="", estado="abiertos")["avisos"]) == 2
    assert [a["titulo"] for a in pagina_aviso.api(filas, bot="", estado="resueltos")["avisos"]] == ["Resuelto: algo"]
    assert len(pagina_aviso.api(filas, bot="", limite=1)["avisos"]) == 1


def test_filtros_de_la_consulta():
    assert pagina_aviso.filtros({}) == ("todos", None)
    assert pagina_aviso.filtros({"estado": ["abiertos"], "limite": ["20"]}) == ("abiertos", 20)
    for malo in ({"estado": ["raro"]}, {"limite": ["x"]}, {"limite": ["0"]}):
        try:
            pagina_aviso.filtros(malo)
        except ValueError:
            continue
        raise AssertionError(malo)

