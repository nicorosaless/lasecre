"""lazos 2.0: el vencimiento de un lazo de correo sale del plazo escrito, no de
la espera por defecto, y siempre con su fuente y `plazo_confirmado`."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from lasecre import frentes as fr
from lasecre import lazos

AHORA = datetime(2026, 12, 1, 9, 30, tzinfo=timezone.utc)   # martes
MADRID = ZoneInfo("Europe/Madrid")


def _msg(hilo, mid, cuando, texto, etiquetas=("SENT",), asunto="Presupuesto"):
    return {"threadId": hilo, "messageId": mid, "labelIds": list(etiquetas),
            "messageTimestamp": cuando.isoformat().replace("+00:00", "Z"),
            "subject": asunto, "to": "taller@x.es", "sender": "marta@x.es", "messageText": texto}


class Fuente:
    def __init__(self, enviado):
        self.enviado = enviado

    def enviados(self, cuenta, dias):
        return [self.enviado]

    def hilo(self, cuenta, hilo):
        return [self.enviado]


def test_un_plazo_escrito_en_el_correo_manda_sobre_la_espera_por_defecto():
    enviado_en = AHORA - timedelta(hours=2)
    enviado = _msg("h1", "m1", enviado_en, "¿Me pasáis el presupuesto antes del jueves 12:00?")
    [d] = lazos.planificar_correos([], Fuente(enviado), AHORA, cuentas=("google",)).abrir
    assert d.vence_en == datetime(2026, 12, 3, 12, 0, tzinfo=MADRID)
    assert d.contexto["plazo_confirmado"] is True
    assert d.contexto["plazo_fuente"] == {"fuente": "correo", "id": "google:m1",
                                          "fecha": enviado_en.isoformat()}
    assert "jueves" in d.contexto["plazo"]
    # El cuerpo sigue sin guardarse: solo la cita del plazo.
    assert "presupuesto antes" not in str(d.contexto).lower()


def test_sin_plazo_escrito_la_espera_por_defecto_no_es_un_plazo_confirmado():
    enviado_en = AHORA - timedelta(days=1)
    [d] = lazos.planificar_correos([], Fuente(_msg("h1", "m1", enviado_en, "¿Me lo confirmas?")),
                                   AHORA, cuentas=("google",)).abrir
    assert d.vence_en == enviado_en + lazos.ESPERA_CORREO
    assert d.contexto["plazo_confirmado"] is False


def test_el_frente_hereda_el_plazo_confirmado_del_lazo():
    enviado = _msg("h1", "m1", AHORA - timedelta(hours=2), "¿Me pasáis el presupuesto antes del jueves 12:00?")
    [d] = lazos.planificar_correos([], Fuente(enviado), AHORA, cuentas=("google",)).abrir
    lazo = lazos.Lazo(id=1, tipo="correo", clave=d.clave, titulo=d.titulo, detalle=d.detalle,
                      vence_en=d.vence_en, estado="abierto", contexto=d.contexto, creado=AHORA,
                      ultimo_aviso=None)
    estado = fr.Estado()
    fr.pasada(estado, [fr.AdaptadorLazos(lambda: [lazo])], AHORA)
    f = estado.frentes["correo:google:h1"]
    assert f.cubo() == "otros" and f.vence() == d.vence_en


def test_fuente_gmail_pide_el_texto_y_si_falta_usa_el_extracto():
    """Con `verbose: False` Composio devuelve `messageText` vacío: la pregunta
    del cuerpo no se veía. Se pide `verbose: True` y, si aun así no hay texto,
    vale el extracto `preview.body`."""
    pedidos = []

    class Composio:
        def ejecutar(self, slug, datos, cuenta):
            pedidos.append(datos)
            return {"messages": []}

    lazos.FuenteGmail(Composio()).enviados("google", 7)
    assert pedidos[0]["verbose"] is True
    enviado = {**_msg("h1", "m1", AHORA - timedelta(hours=2), ""), "subject": "Presupuesto",
               "preview": {"subject": "Presupuesto", "body": "Hola, ¿me lo pasáis antes del jueves 12:00?"}}
    [d] = lazos.planificar_correos([], Fuente(enviado), AHORA, cuentas=("google",)).abrir
    assert d.contexto["plazo_confirmado"] is True


def test_el_frente_de_correo_usa_el_extracto_si_no_hay_texto():
    m = {"threadId": "t", "messageId": "m", "messageTimestamp": "2026-12-01T08:00:00Z", "labelIds": ["INBOX"],
         "sender": "Ana <ana@x.com>", "subject": "Factura", "messageText": "",
         "preview": {"subject": "Factura", "body": "¿Me la reenvías?"}}
    assert fr.senal_de_correo(m, "google").texto == "¿Me la reenvías?"
