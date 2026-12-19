"""La respuesta sale en ráfaga de 1 a 4 burbujas solo en el envío de Telegram.

`callar_ruido` envuelve `TelegramAdapter.send`. Solo se parte la respuesta
final de un turno (`notify` y sin `expect_edits`) en el chat privado de la persona:
ni las entregas de cron, ni los borradores, ni las ediciones, ni otros chats.
Hermes guarda en la sesión el mensaje entero (la ráfaga no pasa por ahí), así
que los evals y la voz no cambian.
"""
from __future__ import annotations

import asyncio

import pytest

from test_plugin import (  # noqa: F401 — fixtures
    DUENO,
    AdapterFalso,
    Evento,
    GatewayVivo,
    clarify,
    entrar_en_bucle,
    modulo,
    secretaria,
    send_result,
)

from lasecre import avisos
from lasecre.rafagas import MARCA

RESPUESTA = (
    "KORA sigue en manos de Ángel y David: Carreras dejó por escrito que comparan datos "
    "en menos de 24 h desde tu aviso del martes a las 18:17.\n\n"
    "Lo de Ferran es otro hilo: la duda del formato ya está aclarada y no bloquea nada.\n\n"
    "Su ventana se cerró ayer. ¿Les escribo un recordatorio corto?"
)


@pytest.fixture
def ajustes(tmp_path, monkeypatch):
    ruta = tmp_path / "avisos.toml"

    def poner(texto="rafaga_pausa = 0\n"):
        ruta.write_text(texto, encoding="utf-8")

    poner()
    monkeypatch.setenv("SECRETARIA_AVISOS_TOML", str(ruta))
    monkeypatch.setenv("TELEGRAM_ALLOWED_USERS", str(DUENO))
    monkeypatch.delenv("SECRETARIA_PROPIETARIO", raising=False)
    return poner


def enviar(modulo, adapter, content, chat=str(DUENO), metadata=None):
    send = modulo.callar_ruido(type(adapter).send)
    return asyncio.run(send(adapter, chat, content,
                            metadata={"notify": True} if metadata is None else metadata))


def textos(adapter):
    return [ll[1] for ll in adapter.llamadas if ll[0] == "send"]


# --- ajustes -----------------------------------------------------------------------------


def test_la_rafaga_viene_encendida_con_una_pausa_de_un_segundo(tmp_path):
    por_defecto = avisos.Ajustes.leer(tmp_path / "no-existe.toml")
    assert por_defecto.rafaga is True and por_defecto.rafaga_pausa == 1.5


@pytest.mark.parametrize("texto, rafaga, pausa", [
    ("rafaga = false\n", False, 1.5),
    ("rafaga_pausa = 1.5\n", True, 1.5),
    ("rafaga_pausa = 0\n", True, 0.0),
    ("rafaga_pausa = 60\n", True, 3.0),       # tope: 3 s
    ("rafaga_pausa = -1\n", True, 0.0),
    ('rafaga_pausa = "mucho"\n', True, 1.5),
    ("rafaga = 1\n", True, 1.5),              # no es booleano: lo de por defecto
])
def test_lee_rafaga_y_pausa(tmp_path, texto, rafaga, pausa):
    ruta = tmp_path / "avisos.toml"
    ruta.write_text(texto, encoding="utf-8")
    leidos = avisos.Ajustes.leer(ruta)
    assert (leidos.rafaga, leidos.rafaga_pausa) == (rafaga, pausa)


# --- el envío ------------------------------------------------------------------------------


def test_la_respuesta_final_sale_en_tres_burbujas(modulo, send_result, ajustes):
    adapter = AdapterFalso(send_result)
    resultado = enviar(modulo, adapter, RESPUESTA)
    burbujas = textos(adapter)
    assert len(burbujas) == 3
    assert burbujas[0].startswith("KORA sigue") and burbujas[2].endswith("recordatorio corto?")
    # Hermes adopta el último mensaje como el de la respuesta.
    assert resultado.success and resultado.message_id == "903"


def test_solo_la_primera_burbuja_responde_al_mensaje_de_dueno(modulo, send_result, ajustes):
    adapter = AdapterFalso(send_result)
    enviar(modulo, adapter, RESPUESTA,
           metadata={"notify": True, "telegram_reply_to_message_id": "77",
                     "reply_to_message_id": "77"})
    metas = [ll[2] for ll in adapter.llamadas if ll[0] == "send"]
    assert metas[0].get("telegram_reply_to_message_id") == "77"
    assert all("telegram_reply_to_message_id" not in m and "reply_to_message_id" not in m
               for m in metas[1:])
    assert all(m.get("notify") for m in metas)


def test_en_un_tema_privado_todas_las_burbujas_conservan_el_ancla(modulo, send_result, ajustes):
    """Sin el ancla, el adapter de Telegram no manda a un tema de un chat privado."""
    adapter = AdapterFalso(send_result)
    meta = {"notify": True, "direct_messages_topic_id": "5",
            "telegram_dm_topic_reply_fallback": True, "telegram_reply_to_message_id": "77"}
    enviar(modulo, adapter, RESPUESTA, metadata=meta)
    metas = [ll[2] for ll in adapter.llamadas if ll[0] == "send"]
    assert len(metas) == 3
    assert all(m.get("telegram_reply_to_message_id") == "77" for m in metas)


def test_entre_burbujas_sale_escribiendo(modulo, send_result, ajustes, monkeypatch):
    class ConEscribiendo(AdapterFalso):
        async def send_typing(self, chat_id, metadata=None):
            self.llamadas.append(("typing", str(chat_id)))

    async def dormir(segundos):
        return None

    monkeypatch.setattr(modulo.asyncio, "sleep", dormir)
    ajustes("rafaga_pausa = 1\n")
    adapter = ConEscribiendo(send_result)
    enviar(modulo, adapter, RESPUESTA)
    assert [ll[0] for ll in adapter.llamadas] == ["send", "typing", "send", "typing", "send"]


def test_la_pausa_entre_burbujas_es_la_de_los_ajustes(modulo, send_result, ajustes, monkeypatch):
    esperas = []

    async def dormir(segundos):
        esperas.append(segundos)

    monkeypatch.setattr(modulo.asyncio, "sleep", dormir)
    ajustes("rafaga_pausa = 1.2\n")
    enviar(modulo, AdapterFalso(send_result), RESPUESTA)
    assert esperas == [1.2, 1.2]


def test_con_pausa_cero_no_espera(modulo, send_result, ajustes, monkeypatch):
    esperas = []

    async def dormir(segundos):
        esperas.append(segundos)

    monkeypatch.setattr(modulo.asyncio, "sleep", dormir)
    enviar(modulo, AdapterFalso(send_result), RESPUESTA)
    assert esperas == []


def test_sin_rafaga_sale_un_solo_mensaje_y_sin_marca(modulo, send_result, ajustes):
    ajustes("rafaga = false\n")
    adapter = AdapterFalso(send_result)
    enviar(modulo, adapter, f"Hecho: borrador en Gmail.\n{MARCA}\nVa desde la cuenta de la UPC.")
    assert textos(adapter) == ["Hecho: borrador en Gmail.\n\nVa desde la cuenta de la UPC."]


def test_una_respuesta_corta_sale_tal_cual(modulo, send_result, ajustes):
    adapter = AdapterFalso(send_result)
    enviar(modulo, adapter, "Apuntado comprar pilas en Pruebas para el viernes.")
    assert textos(adapter) == ["Apuntado comprar pilas en Pruebas para el viernes."]


@pytest.mark.parametrize("metadata", [
    {"job_id": "correo-importante"},                 # una entrega de cron (un aviso)
    {"job_id": "buenos-dias", "notify": True},
    {"expect_edits": True},                          # el streaming por edición
    {"notify": True, "expect_edits": True},
    {"thread_id": "11"},                             # pasos o estado, sin notify
])
def test_ni_crons_ni_mensajes_que_se_editan_se_parten(modulo, send_result, ajustes, metadata):
    adapter = AdapterFalso(send_result)
    enviar(modulo, adapter, RESPUESTA, metadata=metadata)
    assert textos(adapter) == [RESPUESTA]


def test_en_otro_chat_no_se_parte(modulo, send_result, ajustes):
    adapter = AdapterFalso(send_result)
    enviar(modulo, adapter, RESPUESTA, chat="-100123")
    assert textos(adapter) == [RESPUESTA]


def test_una_respuesta_con_voz_no_se_parte(modulo, send_result, ajustes):
    texto = RESPUESTA + "\n\n[[audio_as_voice]]\nMEDIA:/tmp/respuesta.ogg"
    adapter = AdapterFalso(send_result)
    enviar(modulo, adapter, texto)
    assert textos(adapter) == [texto]


def test_la_marca_no_se_ve_en_el_borrador_ni_en_la_edicion(modulo, send_result, ajustes):
    vistos = []

    async def borrador(self, chat_id, draft_id, content, *args, **kwargs):
        vistos.append(content)

    async def editar(self, chat_id, message_id, content, *args, finalize=False, **kwargs):
        vistos.append(content)
        return send_result(True, str(message_id))

    texto = f"Primero esto.\n{MARCA}\nY luego esto."
    asyncio.run(modulo.siguientes_en_borrador(borrador)(None, DUENO, 1, texto))
    asyncio.run(modulo.siguientes_en_edicion(editar)(None, DUENO, 5, texto, finalize=True))
    assert vistos == ["Primero esto.\n\nY luego esto."] * 2


def test_los_botones_de_siguiente_van_en_la_ultima_burbuja(modulo, send_result, ajustes,
                                                           monkeypatch):
    puestos = []

    async def botones(chat, mensaje, opciones):
        puestos.append((mensaje, opciones))

    monkeypatch.setattr(modulo, "_botones_de_siguiente", botones)
    adapter = AdapterFalso(send_result)
    enviar(modulo, adapter, RESPUESTA + "\nSIGUIENTE: Escríbeles | Espera a mañana")
    burbujas = textos(adapter)
    assert len(burbujas) == 3 and "SIGUIENTE" not in burbujas[-1]
    assert puestos == [("903", ["Escríbeles", "Espera a mañana"])]


def test_si_falla_una_burbuja_el_resto_sale_junto(modulo, send_result, ajustes):
    class FallaLaSegunda(AdapterFalso):
        async def send(self, chat_id, content, reply_to=None, metadata=None):
            self.siguiente += 1
            self.llamadas.append(("send", content, dict(metadata or {})))
            return self.resultado(self.siguiente != 902, str(self.siguiente))

    adapter = FallaLaSegunda(send_result)
    resultado = enviar(modulo, adapter, RESPUESTA)
    burbujas = textos(adapter)
    # La 2.ª falla; la 2.ª y la 3.ª salen juntas en un último intento.
    assert len(burbujas) == 3
    assert burbujas[2].startswith("Lo de Ferran") and burbujas[2].endswith("recordatorio corto?")
    assert resultado.success and resultado.message_id == "903"


def test_la_respuesta_en_rafaga_borra_el_acuse_al_final(modulo, secretaria, send_result, ajustes):
    from lasecre.acuse import Acuses
    modulo._ACUSES = Acuses()
    adapter = AdapterFalso(send_result)
    evento = Evento("¿cómo va KORA?")
    evento.source.chat_id = str(DUENO)
    entrar_en_bucle(secretaria, evento, GatewayVivo(adapter))
    enviar(modulo, adapter, RESPUESTA)
    tipos = [ll[0] for ll in adapter.llamadas]
    # acuse, tres burbujas y, al final, el acuse fuera.
    assert tipos == ["send", "send", "send", "send", "delete"]
    assert adapter.llamadas[-1] == ("delete", "901")
