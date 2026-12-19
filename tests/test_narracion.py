"""La narración de la secre (fase E, 2026-12-07): qué frase sale de cada
herramienta, con sus datos, y cómo vive el rastro del turno (se edita con
cada paso y al acabar queda plegado encima de la respuesta)."""
from __future__ import annotations

import logging

import pytest
from tests import privado

from lasecre.narracion import Narrador, frase_de_herramienta, frase_o_nombre, pintar

UPC = "/home/marta/src/upc"


# --- traductor ------------------------------------------------------------

CASOS = [
    # Racó y calendario por la secretaria
    ("mcp__secretaria__navegar_raco", {"url": "https://raco.fib.upc.edu/horari.jsp"}, "miro el Racó"),
    ("mcp__secretaria__navegar_raco", {"url": "https://atenea.upc.edu/course/view.php?id=1"}, "entro en Atenea"),
    ("mcp__secretaria__navegar_raco", {"url": "https://sites.google.com/upc.edu/aprns"}, "miro la web de la asignatura"),
    ("mcp__secretaria__navegar_raco", {"url": "https://apren.upc.edu/ca/assignatures/270420"}, "busco en la biblioteca de la UPC"),
    ("mcp__secretaria__descargar_fichero", {"url": "https://upcommons.upc.edu/bitstreams/x/download"}, "bajo el fichero"),
    ("mcp__secretaria__leer_raco", {}, "miro el Racó"),
    ("mcp__secretaria__asegurar_sesion_raco", {}, "entro en el Racó"),
    ("mcp__secretaria__consultar_calendario", {"persona": "dueno"}, "miro tu calendario"),
    ("mcp__secretaria__consultar_calendario", {"persona": "otra"}, "miro el otro calendario"),
    ("mcp__secretaria__consultar_calendario", {"persona": "ambos"}, "miro vuestros calendarios"),
    # terminal: se lee el comando entero, y del correo, lo que se busca
    ("terminal", {"command": "composio execute GMAIL_FETCH_EMAILS -d '{}'"}, "miro tu correo"),
    ("terminal", {"command": "composio execute GMAIL_FETCH_EMAILS --account google -d "
                             "'{\"max_results\":25,\"query\":\"Bits after:2026/12/01 in:inbox\"}'"},
     'busco en tu correo "Bits" desde el 1 de diciembre'),
    ("terminal", {"command": "composio execute GMAIL_FETCH_EMAILS -d "
                             "'{\"query\":\"from:secretaria@fib.upc.edu newer_than:2d\"}'"},
     "busco en tu correo de secretaria@fib.upc.edu de los últimos 2 días"),
    ("terminal", {"command": "python3 -c 'import subprocess; subprocess.run([\"composio\",\"execute\",\"GMAIL_FETCH_MESSAGE_BY_THREAD_ID\"])'"}, "miro tu correo"),
    ("terminal", {"command": "composio execute GMAIL_CREATE_EMAIL_DRAFT -d '{}'"}, "preparo el correo"),
    ("terminal", {"command": "composio execute GOOGLECALENDAR_CREATE_EVENT -d '{}'"}, "toco tu calendario"),
    ("terminal", {"command": "composio execute GOOGLECALENDAR_EVENTS_LIST -d '{}'"}, "miro tu calendario"),
    ("terminal", {"command": "composio execute TODOIST_GET_ALL_TASKS"}, "miro tu Todoist"),
    ("terminal", {"command": "python3 scripts/atenea.py --curso TVD"}, "entro en Atenea"),
    ("terminal", {"command": "pdftotext Q5/TVD/tema1.pdf -"}, "leo los PDFs"),
    ("terminal", {"command": "git -C /home/marta/src/upc log --oneline -5"}, "miro el repo"),
    ("terminal", {"command": "gh repo view --json owner"}, "miro GitHub"),
    ("terminal", {"command": "linear issue list --team KORA"}, "miro Linear"),
    ("terminal", {"command": "TZ=Europe/Madrid date '+%Y-%m-%d'"}, "uso la terminal (date)"),
    # ficheros
    ("write_file", {"path": f"{UPC}/Q5/APRN/resumen-tema-3.md", "content": "x"}, "guardo resumen-tema-3.md"),
    ("patch", {"path": f"{UPC}/Q5/VO/notas.md"}, "guardo notas.md"),
    ("read_file", {"path": f"{UPC}/Q5/TVD/apuntes.md"}, "busco en tus apuntes"),
    ("search_files", {"pattern": "*", "path": f"{UPC}/Q5/TVD"}, "busco en tus apuntes"),
    ("read_file", {"path": f"{UPC}/Q5/TVD/tema1.pdf"}, "leo los PDFs"),
    ("read_file", {"path": "/home/marta/src/secretaria-upc/README.md"}, "leo README.md"),
    ("search_files", {"pattern": "atenea", "path": "/home/marta/src/secretaria-upc"},
     'busco "atenea" en los ficheros'),
    # T3, web, escritorio, con lo que se busca
    ("mcp__t3__t3_thread_launch", {"title": "secre: algo"}, "lanzo un hilo en T3"),
    ("mcp__t3__t3_thread_read", {"threadId": "x"}, "miro el hilo de T3"),
    ("mcp__t3__t3_project_list", {}, "miro T3"),
    ("web_search", {"query": "horario biblioteca FIB"}, 'busco en internet "horario biblioteca FIB"'),
    ("web_extract", {"urls": ["https://www.fib.upc.edu/ca/estudis"]}, "leo fib.upc.edu"),
    ("mcp__cua__list_windows", {}, "miro el escritorio"),
    ("session_search", {"query": "el seguro"}, 'repaso lo que hablamos de "el seguro"'),
    # lo interno también se cuenta (fase E: de momento se enseña todo)
    ("skill_view", {"name": "calendario"}, "leo la ficha de calendario"),
    ("skills_list", {}, "miro mis fichas"),
    ("todo", {}, "apunto los pasos"),
    ("mcp__secretaria__memoria_buscar", {"consulta": "Irene"}, 'busco en tu memoria "Irene"'),
    ("mcp__secretaria__memoria_leer", {"tema": "MEMORY"}, 'leo tu memoria "MEMORY"'),
    ("mcp__secretaria__memoria_guardar", {}, "guardo en tu memoria"),
    ("mcp__secretaria__solicitar_aprobacion", {}, "te pido permiso"),
    ("mcp__secretaria__pedir_dato", {}, "te pido un dato"),
    ("memory", {"action": "add"}, "apunto en mi memoria"),
    ("memory", {}, "repaso mi memoria"),
    ("clarify", {}, "te pregunto"),
    # la pestaña propia de la secre (`web_*`): sin textos escritos ni refs
    ("mcp__secretaria__web_abrir", {"url": "https://www.github.com/x?token=1"}, "abro github.com"),
    ("mcp__secretaria__web_abrir", {}, "abro una web"),
    ("mcp__secretaria__web_estado", {}, "leo la página"),
    ("mcp__secretaria__web_pulsar", {"ref": 4}, "pulso en la página"),
    ("mcp__secretaria__web_escribir", {"ref": 2, "texto": "hola"}, "escribo en un campo"),
    ("mcp__secretaria__web_escribir", {"ref": 2, "texto": "x", "enter": True}, "escribo en un campo y lo envío"),
    ("mcp__secretaria__web_elegir", {"ref": 1, "opcion": "Q5"}, "elijo una opción"),
    ("mcp__secretaria__web_subir", {"ref": 1, "ruta": "/home/x/Documents/practica.pdf"}, "adjunto practica.pdf"),
    ("mcp__secretaria__web_descargar", {"ref": 1}, "descargo un archivo"),
    ("mcp__secretaria__web_login", {"entrada": "github"}, "inicio sesión"),
    ("mcp__secretaria__web_captura", {"caption": "x"}, "hago una captura de la página"),
    ("mcp__secretaria__web_cerrar", {}, "cierro la pestaña"),
    # lo desconocido no tiene frase: lo resuelve `frase_o_nombre`
    ("una_tool_nueva", {}, None),
    ("mcp__secretaria__algo_nuevo", {}, None),
]


@pytest.mark.parametrize(("nombre", "args", "esperado"), CASOS)
def test_frase_de_herramienta(nombre, args, esperado):
    assert frase_de_herramienta(nombre, args) == esperado


def test_ninguna_frase_lleva_el_nombre_de_la_herramienta():
    for nombre, args, esperado in CASOS:
        if esperado:
            assert "mcp__" not in esperado and "_" not in esperado.replace("resumen-tema-3", "")


def test_argumentos_raros_no_rompen_el_traductor():
    for nombre in ("terminal", "write_file", "read_file", "web_search", "web_extract",
                   "mcp__secretaria__memoria_buscar", "skill_view", "session_search"):
        assert isinstance(frase_de_herramienta(nombre, {"command": 3, "path": None, "query": [],
                                                       "urls": "x", "consulta": {}}), str)
        assert isinstance(frase_de_herramienta(nombre, None), str)


def test_lo_que_se_busca_se_recorta():
    frase = frase_de_herramienta("web_search", {"query": "x" * 200})
    assert len(frase) < 80 and frase.endswith('…"')


def test_sin_frase_sale_el_nombre_y_un_aviso_en_el_log(caplog):
    with caplog.at_level(logging.WARNING, logger="lasecre.narracion"):
        assert frase_o_nombre("una_tool_nueva", {}) == "una_tool_nueva"
    assert "una_tool_nueva" in caplog.text


# --- pintar ---------------------------------------------------------------


def test_el_rastro_plegado_lleva_cabecera_pasos_y_linea_del_modelo():
    pasos = [("busco en tu correo \"Bits\" desde el 1 de diciembre", 1.2, None),
             ("miro el Racó", 3.0, "timeout <de red>")]
    html, plano = pintar(pasos, cerrado=True, total_s=14.2,
                         cierre="gpt-6.2-sol · 9,1 s de modelo · 12.345 tokens · sin reintentos")
    assert html == (
        "2 pasos · 14 s\n<blockquote expandable>"
        "Busco en tu correo &quot;Bits&quot; desde el 1 de diciembre · 1,2 s\n"
        "Miro el Racó · 3,0 s · ha fallado: timeout &lt;de red&gt;\n"
        "gpt-6.2-sol · 9,1 s de modelo · 12.345 tokens · sin reintentos</blockquote>")
    assert plano.startswith("2 pasos · 14 s\nBusco en tu correo \"Bits\"")
    assert "<" not in plano.replace("<de red>", "")


def test_el_rastro_en_curso_acaba_en_puntos_suspensivos():
    html, _ = pintar([("miro tu correo", 0.4, None), ("leo los PDFs", None, None)],
                     cerrado=False)
    assert html == "Miro tu correo · 0,4 s\nLeo los PDFs…"


def test_el_rastro_no_pasa_de_4096_caracteres():
    pasos = [(f"leo el fichero {i} " + "x" * 60, 1.0, None) for i in range(200)]
    html, plano = pintar(pasos, cerrado=True, total_s=300, cierre="m · 1 s de modelo")
    from lasecre.render import a_texto
    assert len(a_texto(html)) <= 4096 and len(plano) <= 4096
    assert html.startswith("200 pasos · 5 min")
    assert "pasos más arriba" in html and "leo el fichero 199".capitalize() in html


def test_los_codigos_no_salen_en_el_rastro():
    html, plano = pintar([("leo el correo: tu código de verificación es 482913", 1.0, None)],
                         cerrado=False)
    assert "482913" not in html and "482913" not in plano


# --- el mensaje del turno -------------------------------------------------


class Reloj:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t

    def pasa(self, segundos: float) -> None:
        self.t += segundos


class BotFalso:
    def __init__(self) -> None:
        self.llamadas: list[tuple] = []
        self.siguiente_id = 500
        self.falla: set[str] = set()

    def enviar_estado(self, texto, html=False):
        self.llamadas.append(("enviar", texto, html))
        if "enviar" in self.falla:
            raise RuntimeError("sin red")
        self.siguiente_id += 1
        return self.siguiente_id

    def editar_estado(self, message_id, texto, html=False):
        self.llamadas.append(("editar", message_id, texto, html))
        if "editar" in self.falla:
            raise RuntimeError("sin red")
        if "html" in self.falla and html:
            raise RuntimeError("editMessageText: Bad Request: can't parse entities")

    def escribiendo(self):
        self.llamadas.append(("escribiendo",))

    def borrar_estado(self, message_id):
        self.llamadas.append(("borrar", message_id))


@pytest.fixture
def reloj():
    return Reloj()


@pytest.fixture
def bot():
    return BotFalso()


@pytest.fixture
def narrador(bot, reloj):
    return Narrador(bot, reloj=reloj)


def _textos(bot):
    return [c for c in bot.llamadas if c[0] in ("enviar", "editar")]


def test_un_paso_crea_el_mensaje_y_relanza_escribiendo(narrador, bot, reloj):
    narrador.abrir("t1")
    narrador.empezar("t1", "c1", "miro tu correo")
    narrador.tick()
    assert bot.llamadas == [("enviar", "Miro tu correo…", True), ("escribiendo",)]


def test_cada_paso_edita_el_mensaje_con_su_tiempo_y_su_fallo(narrador, bot, reloj):
    narrador.abrir("t1")
    narrador.empezar("t1", "c1", "miro tu correo")
    narrador.tick()
    reloj.pasa(2)
    narrador.acabar("t1", "c1", "miro tu correo", 1200, "")
    narrador.empezar("t1", "c2", "miro el Racó")
    narrador.acabar("t1", "c2", "miro el Racó", 3000, "timeout")
    narrador.tick()
    assert bot.llamadas[-1] == (
        "editar", 501, "Miro tu correo · 1,2 s\nMiro el Racó · 3,0 s · ha fallado: timeout", True)


def test_las_ediciones_se_espacian(narrador, bot, reloj):
    narrador.abrir("t1")
    narrador.empezar("t1", "c1", "miro tu correo")
    narrador.tick()
    reloj.pasa(0.5)
    narrador.acabar("t1", "c1", "miro tu correo", 400, "")
    narrador.tick()
    assert len(_textos(bot)) == 1
    reloj.pasa(1.5)
    narrador.tick()
    assert _textos(bot)[-1][2] == "Miro tu correo · 0,4 s"


def test_al_acabar_queda_plegado_y_no_se_borra(narrador, bot, reloj):
    narrador.abrir("t1")
    narrador.empezar("t1", "c1", "miro tu correo")
    narrador.tick()
    narrador.acabar("t1", "c1", "miro tu correo", 1000, "")
    narrador.modelo("t1", "gpt-6.2-sol", {"total_tokens": 1200}, 2.0)
    narrador.modelo("t1", "gpt-6.2-sol", {"total_tokens": 11000}, 3.5)
    narrador.reintento("t1")
    reloj.pasa(14)
    narrador.cerrar("t1")
    narrador.tick()
    assert bot.llamadas[-1] == (
        "editar", 501, "1 paso · 14 s\n<blockquote expandable>Miro tu correo · 1,0 s\n"
        "gpt-6.2-sol · 5,5 s de modelo · 12.200 tokens · 1 reintento</blockquote>", True)
    assert not [c for c in bot.llamadas if c[0] == "borrar"]
    narrador.tick()
    assert narrador._turnos == {}


def test_si_telegram_rechaza_el_html_va_en_texto_plano(narrador, bot, reloj):
    narrador.abrir("t1")
    narrador.empezar("t1", "c1", "miro tu correo")
    narrador.tick()
    bot.falla.add("html")
    narrador.acabar("t1", "c1", "miro tu correo", 1000, "")
    narrador.cerrar("t1")
    narrador.tick()
    assert bot.llamadas[-1][3] is False and "<blockquote" not in bot.llamadas[-1][2]


def test_adopta_el_acuse_en_vez_de_mandar_otro_mensaje(bot, reloj):
    narrador = Narrador(bot, reloj=reloj, adoptar=lambda: 77)
    narrador.abrir("t1")
    narrador.empezar("t1", "c1", "miro tu correo")
    narrador.tick()
    assert bot.llamadas == [("editar", 77, "Miro tu correo…", True)]


def test_sin_pasos_no_hay_rastro(narrador, bot, reloj):
    narrador.abrir("t1")
    narrador.modelo("t1", "gpt-6.2-sol", {"total_tokens": 10}, 1.0)
    narrador.cerrar("t1")
    narrador.tick()
    assert bot.llamadas == []
    assert narrador._turnos == {}


def test_un_paso_que_no_acaba_queda_sin_acabar(narrador, bot, reloj):
    narrador.abrir("t1")
    narrador.empezar("t1", "c1", "miro tu correo")
    narrador.tick()
    narrador.cerrar("t1")
    narrador.tick()
    assert "Miro tu correo · sin acabar" in bot.llamadas[-1][2]


def test_un_turno_que_no_se_abrio_no_narra(narrador, bot):
    narrador.empezar("otro", "c1", "miro tu correo")
    narrador.tick()
    assert bot.llamadas == []


def test_un_turno_nuevo_cierra_el_huerfano_del_anterior(narrador, bot, reloj):
    narrador.abrir("t1")
    narrador.empezar("t1", "c1", "miro tu correo")
    narrador.tick()
    reloj.pasa(5)
    narrador.abrir("t2")
    narrador.tick()
    assert "<blockquote expandable>" in bot.llamadas[-1][2]


def test_si_no_sale_el_mensaje_el_turno_sigue_y_se_olvida_al_cerrar(narrador, bot, reloj):
    bot.falla.add("enviar")
    narrador.abrir("t1")
    narrador.empezar("t1", "c1", "miro tu correo")
    narrador.tick()
    reloj.pasa(2)
    narrador.tick()
    narrador.cerrar("t1")
    narrador.tick()
    assert len(_textos(bot)) <= 2
    assert narrador._turnos == {}


def test_si_el_plegado_no_sale_se_reintenta_poco(narrador, bot, reloj):
    narrador.abrir("t1")
    narrador.empezar("t1", "c1", "miro tu correo")
    narrador.tick()
    bot.falla.add("editar")
    narrador.cerrar("t1")
    for _ in range(10):
        reloj.pasa(2)
        narrador.tick()
    assert len([c for c in bot.llamadas if c[0] == "editar"]) == 3
    assert narrador._turnos == {}


def test_el_hilo_de_fondo_hace_el_ciclo_sin_que_nadie_llame_a_tick(bot):
    import time

    def espera(condicion):
        limite = time.monotonic() + 5
        while time.monotonic() < limite and not condicion():
            time.sleep(0.02)
        return condicion()

    narrador = Narrador(bot)
    narrador.arrancar()
    try:
        narrador.abrir("t1")
        narrador.empezar("t1", "c1", "miro tu correo")
        assert espera(lambda: ("enviar", "Miro tu correo…", True) in bot.llamadas)
        narrador.cerrar("t1")
        assert espera(lambda: any("blockquote" in str(c) for c in bot.llamadas))
    finally:
        narrador.parar()


# Herramientas reales de los últimos 30 días (state.db, 2026-12-07) que se
# quedaban sin frase: el 30 % de las llamadas. La persona lo quiere ver todo.
@pytest.mark.parametrize("nombre, args, frase", [
    ("mcp__secretaria__correo_buscar", {"consulta": "Bits after:2026/12/01"}, 'busco en tu correo "Bits after:2026/12/01"'),
    ("mcp__secretaria__correo_leer", {"mensaje_id": "1a1a", "cuenta": "upc"}, "leo un correo"),
    ("mcp__secretaria__correo_leer", {"mensaje_id": "1a1a", "cuenta": "google"}, "leo un correo"),
    ("mcp__secretaria__raco_api", {"ruta": "jo/practiques"}, "consulto el Racó (jo/practiques)"),
    ("mcp__secretaria__atenea_api", {"funcion": "core_course_get_contents"}, "consulto Atenea"),
    ("mcp__secretaria__escritorio_tomar", {"motivo": "bajar la práctica"}, "cojo el escritorio para bajar la práctica"),
    ("mcp__secretaria__escritorio_soltar", {}, "suelto el escritorio"),
    ("mcp__secretaria__todoist_crear", {"contenido": "Llamar a Fabián"}, 'apunto en Todoist "Llamar a Fabián"'),
    ("mcp__secretaria__todoist_tareas", {"filtro": "overdue"}, "miro tu Todoist"),
    ("mcp__secretaria__calendario_modificar", {"evento_id": "x"}, "cambio un evento del calendario"),
    ("mcp__secretaria__calendario_crear", {"titulo": "Enviar propuesta"}, 'pongo en el calendario "Enviar propuesta"'),
    ("mcp__secretaria__calendario_buscar", {"consulta": "Estudio"}, 'busco en tu calendario "Estudio"'),
    ("mcp__secretaria__t3_hilos", {"texto": "entrevista"}, 'busco hilos de T3 "entrevista"'),
    ("mcp__secretaria__t3_resumen_hilo", {"threadId": "x"}, "leo un hilo de T3"),
    ("mcp__secretaria__t3_proyectos", {}, "miro los proyectos de T3"),
    ("mcp__secretaria__auditar_sesiones", {}, "reviso tus sesiones abiertas"),
    ("mcp__whatsapp__list_messages", {"chat_jid": "1@g.us"}, "leo un chat de WhatsApp"),
    ("mcp__whatsapp__list_chats", {"query": "Javi"}, 'busco en WhatsApp "Javi"'),
    ("mcp__whatsapp__download_media", {}, "bajo un adjunto de WhatsApp"),
    ("mcp__whatsapp__get_group_info", {}, "miro un grupo de WhatsApp"),
    ("mcp__whatsapp__search_contacts", {"query": "Latorre"}, 'busco un contacto "Latorre"'),
    ("tool_call", {"name": "mcp__whatsapp__list_chats", "arguments": {"query": "Javi"}}, 'busco en WhatsApp "Javi"'),
    ("tool_describe", {"name": "mcp__whatsapp__list_chats"}, "miro cómo se usa una herramienta"),
    ("execute_code", {"code": "print(1)"}, "hago una cuenta con código"),
])
def test_las_herramientas_reales_tienen_frase(nombre, args, frase):
    if "t3" in nombre or "lanzar_hilo" in nombre:
        privado.saltar_sin_modulo("lasecre_t3")
    assert frase_de_herramienta(nombre, args) == frase


@pytest.mark.parametrize("comando, frase", [
    ("curl -s https://x.y/api?token=abc", "uso la terminal (curl)"),
    ("cd ~/src/upc && TOKEN=secreto python3 scripts/x.py --rapido", "uso la terminal (python3)"),
    ("sudo -n systemctl --user status hermes", "uso la terminal (systemctl)"),
    ("   ", "uso la terminal"),
])
def test_la_terminal_dice_el_programa_pero_no_el_comando(comando, frase):
    """La persona lo quiere ver todo, pero un comando puede llevar claves: solo el
    programa (2026-12-07)."""
    assert frase_de_herramienta("terminal", {"command": comando}) == frase
