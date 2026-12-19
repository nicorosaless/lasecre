"""Linter de estilo: reglas medibles sacadas de Instinct (2026-12-05)."""

import json
import sqlite3
import time

from lasecre import linter_estilo
from lasecre.linter_estilo import revisar


def reglas(burbujas, **kw):
    return {f.regla for f in revisar(burbujas, **kw)}


def test_respuestas_de_instinct_pasan_limpias():
    assert reglas(["Me has pillado 😅 Toda la razón.",
                   "Conexión recibida. Dame un rato que miro tu Gmail y tu Calendar."]) == set()
    assert reglas(["Vamos allá. Todo lo abierto, por dueño del siguiente paso:\n\n"
                   "• Bits: confirmar la plaza antes de mañana ~17:00.\n"
                   "• Halo: Discord y créditos, antes del sábado.",
                   "¿Te la recuerdo yo o les escribes tú?"]) == set()


def test_un_emoji_vale_dos_no():
    assert "emojis" not in reglas(["Por los pelos 😅"])
    assert "emojis" in reglas(["Por los pelos 😅", "Bien hecho 🔥"])


def test_emoji_dentro_de_una_lista():
    assert "emoji_en_lista" in reglas(["Hoy:\n• 🎙 clase de APRNS\n• entrega de VO"])


def test_muletillas():
    for texto in ("¡Claro que sí! Te lo miro.", "Hecho. No dudes en escribirme.",
                  "Listo, avísame si necesitas algo.", "¿Necesitas algo más?"):
        assert "muletilla" in reglas([texto]), texto


def test_formato_que_telegram_no_pinta():
    assert "encabezado" in reglas(["## Resumen\nTodo bien."])
    assert "tabla" in reglas(["| a | b |\n|---|---|\n| 1 | 2 |"])
    assert "lista_anidada" in reglas(["Plan:\n• uno\n  - sub"])
    assert "url_suelta" in reglas(["Mira https://ejemplo.com/x"])
    assert "url_suelta" not in reglas(["Mira [el hilo](https://ejemplo.com/x)"])


def test_raya_en_prosa_si_en_lista_no():
    assert "raya" in reglas(["Lo vi ayer — y no era urgente."])
    assert "raya" not in reglas(["Plazos:\n• **29 de noviembre a las 23:59** — APRNS Lab 7"])


def test_burbujas_y_largo():
    assert "burbujas" in reglas(["uno", "dos", "tres", "cuatro", "cinco"])
    assert "burbujas" not in reglas(["uno", "dos", "tres", "cuatro"])
    assert "largo" in reglas(["x" * 601])
    assert "largo" not in reglas(["Lista:\n• " + "x" * 700])


def test_primera_linea_sin_saludo_ni_narracion():
    assert "saludo" in reglas(["¡Hola la persona! Ya está."])
    assert "saludo" not in reglas(["Buenos días. Tres cosas con reloj:"], buenos_dias=True)
    assert "narracion" in reglas(["Voy a revisar tu correo y te digo."])


def test_punto_y_coma():
    # Nota de la persona en la cata (c01): «poco claro, muchos ;».
    assert "punto_y_coma" in reglas(["Lo miré al preguntarme; no lo tenía preparado."])
    assert "punto_y_coma" in reglas(["Plazos:\n• Bits: antes de mañana; coincide con Aina."])
    assert "punto_y_coma" not in reglas(["Corre `a; b` en la caja."])
    assert "punto_y_coma" not in reglas(["Mira [el hilo](https://x.com/a;b)."])


def test_etiqueta_negrita_al_principio_de_linea():
    assert "etiqueta_negrita" in reglas(["**Hoy:** sin clases.\n**Pendiente:** 1 vencida."])
    assert "etiqueta_negrita" in reglas(["**Estudio**: MML de 10 a 12."])
    assert "etiqueta_negrita" not in reglas(["Rota ya las claves de **Firecrawl**."])
    assert "etiqueta_negrita" not in reglas(["Plazos:\n• **29 de noviembre a las 23:59**: APRNS Lab 7"])


def test_indefinido_para_lo_de_hoy():
    # Nota de la persona (c20): «lo he mirado», no «lo miré», en España.
    for texto in ("Lo miré justo cuando me preguntaste.", "Ya está, puse el bloque a las 10.",
                  "Te avisé hoy de lo de Multica.", "Vi el correo y no era urgente."):
        assert "indefinido_hoy" in reglas([texto]), texto
    for texto in ("Lo vi ayer y no era urgente.", "Lo miré el jueves en el hilo.",
                  "Te lo mandé anoche.", "Lo revisé la semana pasada.",
                  "Lo he mirado ahora mismo.", "El 1 de diciembre te avisé del banco.",
                  "Hace tres días lo comprobé.", "APRNS Lab 2 (PI/VI) hecho."):
        assert "indefinido_hoy" not in reglas([texto]), texto


def test_dias_de_la_semana_enteros():
    # la persona, 2026-12-07: «¿por qué acorta los días de la semana?»
    assert "dia_abreviado" in reglas(["La semana que viene haría 3 h el lun y 4 h el mar."])
    assert "dia_abreviado" in reglas(["Te queda el examen del mié 10."])
    assert "dia_abreviado" in reglas(["Vence el dom 13 a las 23:59."])
    assert "dia_abreviado" in reglas(["Sáb. 12: Chinchilla y MFU."])
    assert "dia_abreviado" not in reglas(["El lunes 3 h y el martes 4 h para derivaciones."])
    assert "dia_abreviado" not in reglas(["Este finde me voy al mar con Aina."])


def test_meses_enteros():
    # la persona, 2026-12-08: «10 ene, gilipollez, 10 de enero cojones».
    for texto in ("El examen es el 10 ene.", "Vence el 23 nov, 23:59.", "Del 11 al 13 dic.",
                  "Entrega el 2 Sept. por la tarde.", "Cierra el 10 mar."):
        assert "mes_abreviado" in reglas([texto]), texto
    for texto in ("El lunes 10 de enero a las 9.", "El 23 de noviembre a las 23:59.",
                  "Del 11 al 13 de diciembre.", "Me voy 3 días al mar.", "Llevo 2 años en esto.",
                  "Son 10 euros.", "Lo tienes en `23 nov`."):
        assert "mes_abreviado" not in reglas([texto]), texto


# --- fase C (plan del 2026-12-07) ----------------------------------------------------


def test_largo_total_de_la_respuesta():
    # c10 de la cata del 2026-12-05: 1698 caracteres en 4 burbujas, y pasaba limpia.
    prosa = ["x" * 350, "y" * 348]                  # 350 + 2 + 348 = 700
    assert "largo_total" not in reglas(prosa)
    assert "largo_total" in reglas(["x" * 350, "y" * 349])
    lista = ["Plan:\n• " + "x" * 590, "• " + "y" * 594]   # 598 + 2 + 596 = 1196
    assert "largo_total" not in reglas(lista)
    assert "largo_total" in reglas(lista + ["Vale."])


def test_etiqueta_sin_negrita_al_abrir_linea():
    for texto in ("Hoy: sin clases.", "Pendiente: 1 vencida", "Estudio: MML de 10 a 12",
                  "Con reloj: SBC a las 23:59", "Próxima semana: lunes 15 a 19",
                  "Buenos días.\nHoy: dos cosas"):
        assert "etiqueta" in reglas([texto]), texto
    # Un título de lista no es un formulario, ni una frase que empieza igual.
    for texto in ("Hoy:\n• clase de APRNS\n• entrega de VO", "Hoy no tienes clases.",
                  "Plazos:\n• Bits: antes de mañana", "• Hoy: entrega de VO",
                  "Lo de hoy: nada urgente."):
        assert "etiqueta" not in reglas([texto]), texto


def test_formulario_clave_negrita_y_dato():
    # la persona, c10: «formato feo».
    assert "formulario" in reglas(["Plazos:\n• **29 de noviembre a las 23:59** — APRNS Lab 7"])
    assert "formulario" in reglas(["• **Plazo**: 11 de diciembre\n• **Hecho** — la memoria"])
    assert "formulario" in reglas(["- **Bits** - confirmar la plaza"])
    assert "formulario" not in reglas(["• Bits: confirmar la plaza antes de mañana."])
    assert "formulario" not in reglas(["• Rota ya las claves de **Firecrawl**."])


def test_marcas_fugadas():
    assert "marca_fugada" in reglas(["Hecho.\nSIGUIENTE: ¿lo apunto?"])
    assert "marca_fugada" in reglas(["Hecho. [[burbuja]] Y otra cosa."])
    assert "marca_fugada" not in reglas(["Lo siguiente: mirar el correo."])


def test_codigo_omitido_fuera_de_contexto():
    assert "codigo_omitido" in reglas(["El proceso (código omitido) ha terminado."])
    assert "codigo_omitido" in reglas(["Tienes (código omitido) tareas vencidas."])
    assert "codigo_omitido" not in reglas(["Tu código de verificación: (código omitido)"])
    assert "codigo_omitido" not in reglas(["Google te pide el 2FA: (código omitido)"])
    assert "codigo_omitido" not in reglas(["La clave de firma es (código omitido)."])


def test_emoji_al_principio_solo_en_avisos():
    assert "emoji_aviso" in reglas(["✋ Te necesito · enviar correo"], aviso=True)
    assert "emoji_aviso" in reglas(["  ☀️ Buenos días · lunes 7"], aviso=True)
    assert "emoji_aviso" not in reglas(["Te necesito para el correo ✋"], aviso=True)
    # En la conversación vale la regla de Instinct: como mucho uno.
    assert "emoji_aviso" not in reglas(["😅 Me has pillado."])


def test_cabecera_de_ficha_en_avisos():
    """«Te necesito · …» es una ficha: un aviso empieza con una frase."""
    for texto in ("Te necesito · enviar correo a Laura", "Caso · CI en rojo\nEn revisión.",
                  "Aprendido · ficha «correo»", "  Buenos días · lunes 7"):
        assert "cabecera_ficha" in reglas([texto], aviso=True), texto
    assert "cabecera_ficha" in reglas(["Hecho.", "Te necesito · x"], aviso=True)
    for texto in ("El hilo «x» te pregunta: ¿sigo?", "Buenos días, lunes 7",
                  "Hoy he dejado listo el correo · ya", "Jobs 2026-W50 · preparación",
                  "Hecho.\nCodex · cuenta-a"):
        assert "cabecera_ficha" not in reglas([texto], aviso=True), texto
    # En la conversación no se mira.
    assert "cabecera_ficha" not in reglas(["Te necesito · enviar correo"])


def test_nombres_internos():
    for texto in ("Te necesito · lanzar_hilo secre: verificar entrega",
                  "Lo tienes en ev_3f2a.", "Te lo pongo en los frentes abiertos.",
                  "Conecta Gmail con composio link gmail.", "Lo saco con raco_api.",
                  "He mirado t3_panorama."):
        assert "nombre_interno" in reglas([texto]), texto
    for texto in ("Lo tienes en la app de estudio.", "Te abro un hilo en T3.", "Está en el Racó.",
                  "Frente al mar, el lunes.", "Te lo apunto en Todoist.", "Mira [el aviso](https://x.es/ev_12)."):
        assert "nombre_interno" not in reglas([texto]), texto


def test_separador_medio_dentro_de_un_aviso():
    """«Para x · enviado 02/12 · cuenta google» es una ficha aunque no abra el aviso
    (juez de plantillas del 2026-12-07)."""
    for texto in ("Sin respuesta en «x»\nPara soporte@x.org · enviado 02/12 · cuenta google",
                  "Ha terminado «x»\nEn 14 min · Opus 5.5 high · aprns-practicas",
                  "Ahora mismo:\n• revisar entrega · en marcha"):
        assert "separador_medio" in reglas([texto], aviso=True), texto
    for texto in ("Ha fallado el CI.\n\n[Abrir en GitHub](https://github.com/x) · [Hablar con la secre](https://t.me/x)",
                  "Lanza `a · b` si quieres.", "Hecho.\nCodex al 18 %, vuelve a las 13:15."):
        assert "separador_medio" not in reglas([texto], aviso=True), texto
    # En la conversación no se mira.
    assert "separador_medio" not in reglas(["Para x · enviado 02/12 · cuenta google"])


def test_excepcion_de_python_en_el_texto():
    for texto in ("Errores: casos: OSError", "el proxy no responde (URLError)",
                  "Ha petado con un KeyboardInterrupt y un ValueError.", "Traceback (most recent call last)"):
        assert "excepcion" in reglas([texto]), texto
    for texto in ("No he podido leer Claude porque el proxy no responde.", "Ha dado un error.",
                  "El log dice `URLError`, míralo.", "Error 503 en el correo."):
        assert "excepcion" not in reglas([texto]), texto


def test_jerga_de_codigo_nueva():
    for texto in ("Está en correo/SKILL.md, sección «Borradores».", "Propuesta prop-2026w49-1.",
                  "Resuelto: MCP de T3.", "Lo manda jobops.", "Vigilancias:\n· pid:482193 pytest"):
        assert "nombre_interno" in reglas([texto]), texto
    for texto in ("Renuévala con `t3-mcp-login --renovar 7`.", "Vigilando pytest (proceso 482193).",
                  "Lo manda el agente de ofertas."):
        assert "nombre_interno" not in reglas([texto]), texto


def test_lista_anidada_no_confunde_lineas_en_blanco():
    assert "lista_anidada" not in reglas(["Tienes 2 correos\n\n\n• uno\n• dos"])
    assert "lista_anidada" in reglas(["Plan:\n• uno\n\t- sub"])


def test_concordancia_con_uno():
    for texto in ("Tienes 1 tareas vencidas.", "Quedan 1 esperas.", "Hay 1 códigos nuevos.",
                  "(1 notas)", "1 casos por revisar", "1 vigilancias activas"):
        assert "concordancia" in reglas([texto]), texto
    for texto in ("Tienes 1 tarea vencida.", "Tienes 11 tareas.", "Quedan 21 esperas.", "2,1 notas"):
        assert "concordancia" not in reglas([texto]), texto


def test_indefinido_ampliado_con_cuidado():
    for texto in ("Me equivoqué con la hora.", "Reinicié el servicio y ya va.", "Arreglé el enlace.",
                  "Renové el token de Gmail.", "Fijé la reunión a las 10.", "Paré el proceso.",
                  "No pude entrar en el Racó.", "Aprendí que lo prefieres corto.",
                  "Lancé el hilo en T3.", "Cerré la tarjeta.", "Subí el PDF.", "Cancelé la cita.",
                  "Como pediste, va primero SBC.", "Cuando me preguntaste, no lo tenía.",
                  "La sesión caducó a las 21:19.", "El servicio se reinició solo."):
        assert "indefinido_hoy" in reglas([texto]), texto
    for texto in ("Ayer no pude entrar en el Racó.", "Como pediste el jueves, va primero SBC.",
                  "La sesión caducó anoche.", "Lancé el hilo el 3 de diciembre.",
                  "He reiniciado el servicio.", "Has pedido lo mismo dos veces.",
                  "Pidió la baja.", "El curso se reinicia en enero."):
        assert "indefinido_hoy" not in reglas([texto]), texto


def test_meses_abreviados_ya_no_valen():
    # Antes valían (fase C, 2026-12-07); la persona lo corrigió el 2026-12-08.
    assert reglas(["Vence el 23 nov a las 23:59."]) == {"mes_abreviado"}
    assert reglas(["Vence el 23 de noviembre a las 23:59."]) == set()


# --- la CLI sobre lo real -------------------------------------------------------------

AHORA = time.time()


def _state_db(ruta, filas):
    con = sqlite3.connect(ruta)
    con.executescript("create table sessions (id text primary key, source text);"
                      "create table messages (id integer primary key, session_id text, role text, "
                      "content text, tool_calls text, timestamp real);")
    for sid, fuente, contenido in filas:
        con.execute("insert or ignore into sessions values (?, ?)", (sid, fuente))
        con.execute("insert into messages (session_id, role, content, tool_calls, timestamp) "
                    "values (?, 'assistant', ?, null, ?)", (sid, contenido, AHORA - 60))
    con.commit()
    con.close()


def _eventos_db(ruta, filas):
    con = sqlite3.connect(ruta)
    con.execute("create table eventos (short_id text primary key, titulo text, resumen text, "
                "detalle_md text, sensible integer, ultima text)")
    for i, (titulo, resumen, detalle) in enumerate(filas):
        con.execute("insert into eventos values (?, ?, ?, ?, 0, ?)",
                    (f"e{i}", titulo, resumen, detalle, "2099-01-01T00:00:00+00:00"))
    con.commit()
    con.close()


def _tarjetas_db(ruta, textos):
    con = sqlite3.connect(ruta)
    con.execute("create table tarjetas (clave text primary key, clase text, texto text, actualizada text)")
    for i, texto in enumerate(textos):
        con.execute("insert into tarjetas values (?, 'necesito', ?, ?)",
                    (f"t{i}", texto, "2099-01-01T00:00:00+00:00"))
    con.commit()
    con.close()


def test_state_db_sin_repetidos_ni_resumenes_de_contexto(tmp_path):
    db = tmp_path / "state.db"
    _state_db(db, [("s1", "telegram", "Lo miré justo ahora."),
                   ("s1", "telegram", "Lo miré justo ahora."),      # repetido en la sesión
                   ("s2", "telegram", "Lo miré justo ahora."),      # otra sesión: cuenta
                   ("s1", "telegram", "[CONTEXT COMPACTION — REFERENCE ONLY] Hoy: x — y"),
                   ("s1", "telegram", "[PRIOR CONTEXT] ... CONTEXT SUMMARY ..."),
                   ("s3", "cron", "Buenos días.\n**Hoy:** sin clases."),
                   ("s4", "cli", "Hecho; listo.")])
    tg = linter_estilo.respuestas_state_db(str(db), AHORA - 3600, ("telegram",))
    assert [t for _, _, t in tg] == ["Lo miré justo ahora.", "Lo miré justo ahora."]
    cron = linter_estilo.respuestas_state_db(str(db), AHORA - 3600, ("cron",))
    assert [(f, t) for f, _, t in cron] == [("cron", "Buenos días.\n**Hoy:** sin clases.")]


def test_cli_con_fuentes_y_por_regla(tmp_path, capsys):
    db, ev, ta = tmp_path / "state.db", tmp_path / "eventos.sqlite3", tmp_path / "tarjetas.sqlite3"
    _state_db(db, [("s1", "telegram", "Hecho, SBC primero."),
                   ("s2", "cron", "Buenos días.\n**Hoy:** sin clases.\nSIGUIENTE: ¿lo apunto?")])
    # El detalle es la página del aviso: no cuenta para el largo ni las burbujas.
    _eventos_db(ev, [("✅ Terminado: lanzar_hilo", "", ""),
                     ("Gmail caducado", "Renuévalo hoy.", "Pasos:\n• " + "x" * 3000)])
    _tarjetas_db(ta, ["✋ <b>Te necesito</b> · enviar correo"])
    salida = linter_estilo.main(["--state-db", str(db), "--eventos-db", str(ev), "--tarjetas-db", str(ta),
                                 "--fuentes", "telegram,cron,eventos,tarjetas", "--dias", "1", "--json"])
    assert salida == 0
    informe = json.loads(capsys.readouterr().out)
    assert informe["respuestas"] == 5 and informe["con_fallo"] == 3
    assert informe["por_fuente"] == {"telegram": {"respuestas": 1, "con_fallo": 0},
                                     "cron": {"respuestas": 1, "con_fallo": 1},
                                     "eventos": {"respuestas": 2, "con_fallo": 1},
                                     "tarjetas": {"respuestas": 1, "con_fallo": 1}}
    # El SIGUIENTE del cron lo consume el buenos días: no es una marca fugada.
    # «✋ Te necesito · enviar correo»: el emoji tapa la cabecera de ficha, pero el «·» se ve.
    assert informe["por_regla"] == {"etiqueta_negrita": 1, "emoji_aviso": 2, "nombre_interno": 1,
                                    "separador_medio": 1}


def test_cli_sobre_un_jsonl_de_muestras(tmp_path, capsys):
    ruta = tmp_path / "muestras.jsonl"
    filas = [{"tipo": "conv_consulta", "canal": "telegram", "burbujas": ["😅 Me has pillado."]},
             {"tipo": "tarjeta_aprobacion", "canal": "telegram", "burbujas": ["✋ Te necesito"]},
             {"tipo": "tarjeta_aprobacion", "canal": "telegram", "burbujas": ["Te necesito"]}]
    ruta.write_text("\n".join(json.dumps(f, ensure_ascii=False) for f in filas), encoding="utf-8")
    assert linter_estilo.main(["--jsonl", str(ruta), "--json"]) == 0
    informe = json.loads(capsys.readouterr().out)
    assert informe["respuestas"] == 3 and informe["por_regla"] == {"emoji_aviso": 1}
    assert informe["por_tipo"] == {"tarjeta_aprobacion": {"respuestas": 2, "con_fallo": 1},
                                   "conv_consulta": {"respuestas": 1, "con_fallo": 0}}
