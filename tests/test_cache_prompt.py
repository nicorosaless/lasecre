import json

from lasecre.cache_prompt import instrucciones_al_principio


def _peticion(**otros):
    base = {"model": "gpt-6.2-sol", "instructions": "SOUL", "tools": [{"name": "t"}],
            "input": [{"role": "user", "content": "hola"}], "store": False,
            "prompt_cache_key": "pck_x"}
    base.update(otros)
    return base


def _en_el_cable(peticion):
    """Lo que manda el SDK de OpenAI: `extra_body` fundido sobre el cuerpo."""
    cuerpo = {k: v for k, v in peticion.items() if k != "extra_body"}
    return {**cuerpo, **(peticion.get("extra_body") or {})}


def test_el_soul_va_como_primer_mensaje_developer():
    cable = _en_el_cable(instrucciones_al_principio(_peticion(), "codex_responses"))
    assert cable["instructions"] == ""
    assert cable["input"][0] == {"role": "developer", "content": "SOUL"}
    assert cable["input"][1:] == [{"role": "user", "content": "hola"}]
    assert cable["tools"] == [{"name": "t"}]


def test_input_e_instructions_de_hermes_no_cambian():
    """Hermes revalida `input` (solo user/assistant) antes de llamar."""
    peticion = _peticion()
    nueva = instrucciones_al_principio(peticion, "codex_responses")
    assert nueva["instructions"] == "SOUL" and nueva["input"] == peticion["input"]
    assert peticion == _peticion() and "extra_body" not in peticion


def test_conserva_el_extra_body_que_hubiera():
    nueva = instrucciones_al_principio(_peticion(extra_body={"x": 1}), "codex_responses")
    assert nueva["extra_body"]["x"] == 1


def test_dos_rondas_comparten_prefijo_byte_a_byte():
    """Lo que importa para la caché: la ronda 2 empieza igual que la 1."""
    r1 = _en_el_cable(instrucciones_al_principio(_peticion(), "codex_responses"))
    r2 = _en_el_cable(instrucciones_al_principio(_peticion(input=[
        {"role": "user", "content": "hola"}, {"role": "assistant", "content": "¿qué tal?"},
        {"role": "user", "content": "bien"}]), "codex_responses"))
    j1 = json.dumps(r1["input"], ensure_ascii=False)[:-1]
    assert json.dumps(r2["input"], ensure_ascii=False).startswith(j1)


def test_fuera_de_codex_responses_no_hace_nada():
    assert instrucciones_al_principio(_peticion(), "chat_completions") is None
    assert instrucciones_al_principio(_peticion(), "anthropic_messages") is None


def test_sin_instrucciones_o_sin_input_no_hace_nada():
    assert instrucciones_al_principio(_peticion(instructions=""), "codex_responses") is None
    assert instrucciones_al_principio(_peticion(instructions=None), "codex_responses") is None
    assert instrucciones_al_principio(_peticion(input="texto"), "codex_responses") is None
    assert instrucciones_al_principio(_peticion(extra_body="raro"), "codex_responses") is None
    assert instrucciones_al_principio("no es un dict", "codex_responses") is None


def test_la_clave_de_cache_no_depende_de_la_sesion():
    """Hermes pone una clave por sesión; dos sesiones con el mismo prefijo comparten la nuestra."""
    a = instrucciones_al_principio(_peticion(prompt_cache_key="pck_sesion_a"), "codex_responses")
    b = instrucciones_al_principio(_peticion(prompt_cache_key="pck_sesion_b", input=[
        {"role": "user", "content": "otra cosa"}]), "codex_responses")
    assert a["prompt_cache_key"] == b["prompt_cache_key"]
    assert a["prompt_cache_key"].startswith("pck_secre_") and len(a["prompt_cache_key"]) <= 64
    otro_soul = instrucciones_al_principio(_peticion(instructions="SOUL 2"), "codex_responses")
    assert otro_soul["prompt_cache_key"] != a["prompt_cache_key"]


def test_sin_clave_de_hermes_no_se_inventa_una():
    peticion = _peticion()
    del peticion["prompt_cache_key"]
    assert "prompt_cache_key" not in instrucciones_al_principio(peticion, "codex_responses")


_ESTABLE = "SOUL de la secre\n\nGuía de Hermes"
_SEPARADOR = "═" * 46


def _con_cola(skills="- correo: leer", memoria="La persona usa Linux", fecha="Thursday, December 10, 2026"):
    """Un system como el de Hermes: estable, y detrás la cola volátil
    (índice de skills, MEMORY, USER y la fecha; `agent/system_prompt.py`)."""
    partes = [_ESTABLE, f"## Skills (mandatory)\nLee la skill.\n{skills}",
              f"{_SEPARADOR}\nMEMORY (your personal notes) [3% — 30/2,200 chars]\n{_SEPARADOR}\n{memoria}",
              f"{_SEPARADOR}\nUSER PROFILE (who the user is) [1% — 9/1,375 chars]\n{_SEPARADOR}\nNico",
              f"Conversation started: {fecha}\nModel: gpt-6.2-sol"]
    return "\n\n".join(partes)


def test_la_clave_sale_solo_de_la_parte_estable():
    """Ni el índice de skills, ni MEMORY, ni la fecha cambian la clave: una
    sesión de mañana, o con otra nota guardada, va al mismo cubo que la de hoy."""
    from lasecre.cache_prompt import parte_estable

    hoy = _con_cola()
    assert parte_estable(hoy) == _ESTABLE
    claves = {instrucciones_al_principio(_peticion(instructions=s), "codex_responses")["prompt_cache_key"]
              for s in (hoy, _con_cola(fecha="Friday, December 11, 2026"),
                        _con_cola(memoria="La persona usa Linux\n§\nY un Mac"),
                        _con_cola(skills="- correo: leer\n- t3: delegar"))}
    assert len(claves) == 1
    otro = instrucciones_al_principio(_peticion(instructions=_con_cola().replace("SOUL", "SOUL 2")),
                                      "codex_responses")
    assert otro["prompt_cache_key"] not in claves


def test_sin_cola_conocida_la_clave_cubre_todo_el_system():
    from lasecre.cache_prompt import parte_estable

    assert parte_estable("solo SOUL") == "solo SOUL"
    assert parte_estable("SOUL\n\nConversation started: hoy") == "SOUL"


def test_el_system_que_se_manda_sigue_entero():
    """La clave es solo el enrutado: el modelo ve todo el system, cola incluida."""
    cable = _en_el_cable(instrucciones_al_principio(_peticion(instructions=_con_cola()), "codex_responses"))
    assert cable["input"][0]["content"] == _con_cola()


# --- llama-server (chat_completions): lo variable del system, al mensaje del usuario ----------

from lasecre.cache_prompt import BLOQUES_VOLATILES, volatil_al_usuario  # noqa: E402

MEMORIA = (f"{_SEPARADOR}\nMEMORY (your personal notes) [3% — 30/2,200 chars]\n{_SEPARADOR}\n"
           "Va al gimnasio los martes.\n§\nUna nota\n\ncon una línea en blanco.")
PERFIL = f"{_SEPARADOR}\nUSER PROFILE (who the user is) [1% — 9/1,375 chars]\n{_SEPARADOR}\nAlex"
SISTEMA = ("SOUL estable.\n\nGuía de Hermes.\n\n"
           "Host: Linux (6.17.0)\nUser home directory: /home/a\nCurrent working directory: /tmp/intento-7\n\n"
           f"Más guía estable.\n\n{MEMORIA}\n\n{PERFIL}\n\n"
           "Conversation started: Friday, November 27, 2026\nModel: qwen4\nProvider: custom\n\n"
           "Ficha de herramientas.")


def _chat(sistema=SISTEMA, usuario="¿Qué tengo mañana?", **otros):
    return {"model": "qwen4", "messages": [{"role": "system", "content": sistema},
                                           {"role": "user", "content": usuario}],
            "tools": [{"type": "function", "function": {"name": "t"}}], **otros}


def test_el_entorno_y_la_fecha_salen_del_system_y_van_delante_del_usuario():
    nueva = volatil_al_usuario(_chat(), "chat_completions")
    sistema, usuario = nueva["messages"][0]["content"], nueva["messages"][1]["content"]
    assert "Current working directory" not in sistema and "Conversation started" not in sistema
    assert sistema == "SOUL estable.\n\nGuía de Hermes.\n\nMás guía estable.\n\nFicha de herramientas."
    assert usuario.endswith("\n\n¿Qué tengo mañana?")
    # La memoria y el perfil (M30), enteros y en su orden, también delante del usuario.
    assert MEMORIA in usuario and PERFIL in usuario
    assert usuario.index("Current working") < usuario.index(MEMORIA) < usuario.index(PERFIL) \
        < usuario.index("Conversation started")
    assert "Current working directory: /tmp/intento-7" in usuario
    assert "Conversation started: Friday, November 27, 2026" in usuario
    assert nueva["tools"] == _chat()["tools"]


def test_dos_sesiones_comparten_el_system_entero():
    a = volatil_al_usuario(_chat(), "chat_completions")
    b = volatil_al_usuario(_chat(SISTEMA.replace("intento-7", "intento-8").replace("27", "28")
                                 .replace("gimnasio los martes", "gimnasio los jueves"),
                                 "Otra cosa"), "chat_completions")
    assert a["messages"][0] == b["messages"][0]


def test_es_estable_dentro_de_la_sesion_y_solo_toca_el_primer_usuario():
    peticion = _chat()
    peticion["messages"] += [{"role": "assistant", "content": "Nada."},
                             {"role": "user", "content": "¿Y pasado?"}]
    una = volatil_al_usuario(peticion, "chat_completions")
    otra = volatil_al_usuario(json.loads(json.dumps(peticion)), "chat_completions")
    assert una == otra
    assert una["messages"][3] == {"role": "user", "content": "¿Y pasado?"}
    assert peticion["messages"][0]["content"] == SISTEMA  # no modifica la entrada


def test_usuario_con_partes_lleva_el_bloque_como_primera_parte():
    partes = [{"type": "text", "text": "mira"}, {"type": "image_url", "image_url": {"url": "x"}}]
    nueva = volatil_al_usuario(_chat(usuario=partes), "chat_completions")
    contenido = nueva["messages"][1]["content"]
    assert contenido[0]["type"] == "text" and "Current working directory" in contenido[0]["text"]
    assert contenido[1:] == partes


def test_sin_nada_que_mover_o_en_otro_transporte_no_toca_nada():
    assert volatil_al_usuario(_chat(sistema="SOUL.\n\nGuía."), "chat_completions") is None
    assert volatil_al_usuario(_chat(), "codex_responses") is None
    assert volatil_al_usuario(_chat(), "anthropic_messages") is None
    assert volatil_al_usuario({"messages": [{"role": "system", "content": SISTEMA}]}, "chat_completions") is None
    assert volatil_al_usuario("no es un dict", "chat_completions") is None


def test_los_bloques_son_los_de_hermes():
    assert BLOQUES_VOLATILES == ("Host: ", "Conversation started: ")
    from lasecre.cache_prompt import CABECERAS_MEMORIA
    assert CABECERAS_MEMORIA == ("MEMORY (your personal notes)", "USER PROFILE (who the user is)")


def test_una_memoria_sin_mas_bloques_detras_llega_hasta_el_final():
    nueva = volatil_al_usuario(_chat(sistema=f"SOUL.\n\n{MEMORIA}"), "chat_completions")
    assert nueva["messages"][0]["content"] == "SOUL."
    assert MEMORIA in nueva["messages"][1]["content"]
