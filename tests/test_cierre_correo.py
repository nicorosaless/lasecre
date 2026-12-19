"""El aviso de un correo se cierra solo al contestarlo o archivarlo (plan-avisos-app, fase 0)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from lasecre import avisos, bark, cierre_correo, eventos, productores
from tests.bark_falso import CLAVE, BarkFalso

AHORA = datetime(2026, 11, 29, 9, 0, tzinfo=timezone.utc)


@pytest.fixture
def servidor():
    falso = BarkFalso()
    yield falso
    falso.cerrar()


@pytest.fixture
def rep(tmp_path, servidor):
    return avisos.Repartidor(tmp_path, reloj=lambda: AHORA, bot="secre_bot", reglas=[],
                             bark=bark.Bark(bark.Config(servidor.url, CLAVE)), telegram=object())


def mensaje(*etiquetas: str, cuando: str = "2026-11-29T08:00:00Z") -> dict:
    return {"messageId": "m", "labelIds": list(etiquetas), "messageTimestamp": cuando}


class Gmail:
    """El doble de Gmail: hilo → mensajes (solo metadatos)."""

    def __init__(self, hilos: dict, falla: bool = False, cuentas: dict | None = None):
        self.hilos, self.falla, self.pedidos = hilos, falla, []
        self.cuentas = cuentas or {}  # hilo → la única cuenta donde existe
        self.en = []

    def __call__(self, hilo: str, cuenta: str = "google") -> list[dict]:
        self.pedidos.append(hilo)
        self.en.append((hilo, cuenta))
        if self.falla:
            raise RuntimeError("composio: sin red")
        if self.cuentas.get(hilo, "google") != cuenta:
            return []
        return self.hilos.get(hilo, [])


def abrir(rep, linea: str) -> eventos.Fila:
    [evento] = productores.eventos_de_respuesta(linea)
    assert rep.emitir(evento) == "enviado"
    return rep.libro.por_clave(evento.clave)


@pytest.mark.parametrize("mensajes, esperado", [
    ([mensaje("INBOX", "UNREAD")], "bandeja"),
    ([mensaje("UNREAD")], "archivado"),
    ([mensaje("INBOX"), mensaje("SENT", cuando="2026-11-29T08:30:00Z")], "contestado"),
    # la persona contestó y luego le volvieron a escribir: sigue en la bandeja.
    ([mensaje("SENT"), mensaje("INBOX", cuando="2026-11-29T08:30:00Z")], "bandeja"),
    ([], ""),
])
def test_estado_del_hilo(mensajes, esperado):
    assert cierre_correo.estado_hilo(mensajes) == esperado


def test_contestado_o_archivado_cierra_y_borra_la_notificacion(rep, servidor):
    contestado = abrir(rep, "YA: contesta a ana [hilo:h1]")
    archivado = abrir(rep, "YA CUENTA: login en telnyx [hilo:h2]")
    abrir(rep, "YA: sigue ahí [hilo:h3]")
    gmail = Gmail({"h1": [mensaje("INBOX"), mensaje("SENT", cuando="2026-11-29T08:59:00Z")],
                   "h2": [mensaje("UNREAD")], "h3": [mensaje("INBOX")]})
    hechos = cierre_correo.sondear(rep, AHORA + timedelta(minutes=1), gmail)
    assert sorted(hechos) == ["gmail:h1", "gmail:h2"]
    libro = eventos.Libro(rep.raiz)
    assert libro.por_clave("gmail:h1").estado == "resuelto"
    assert libro.por_clave("gmail:h1").contexto["cierre"] == "contestado"
    assert libro.por_clave("gmail:h2").contexto["cierre"] == "archivado"
    assert libro.por_clave("gmail:h3").estado == "abierto"
    # El cierre no cambia la urgencia ni lo sensible del aviso.
    assert libro.por_clave("gmail:h2").sensible and libro.por_clave("gmail:h2").grupo == "cuentas"
    borrados = [r for r in servidor.recibidos if r.get("delete")]
    assert {r["id"] for r in borrados} == {bark.id_de(contestado.clave), bark.id_de(archivado.clave)}


def test_un_correo_tecnico_con_hilo_tambien_se_mira(rep):
    """Los «YA TÉCNICO:» con hilo (11 correos de seguridad viejos están en `ci`)."""
    abrir(rep, "YA TÉCNICO: migra heygen [hilo:h9]")
    gmail = Gmail({"h9": [mensaje()]})
    assert cierre_correo.sondear(rep, AHORA, gmail) == ["gmail:h9"]


def test_sin_hilo_o_un_ci_de_actions_no_se_mira(rep):
    abrir(rep, "YA: sin hilo")
    rep.emitir(productores.evento_de_actions("[o/r] Run failed: CI - main",
                                             "GitHub <notifications@github.com>"))
    gmail = Gmail({})
    assert cierre_correo.sondear(rep, AHORA, gmail) == []
    assert gmail.pedidos == []


def test_como_mucho_cada_15_minutos_y_10_hilos(rep):
    asuntos = ("matrícula", "beca erasmus", "factura de luz", "entrevista", "práctica de redes",
               "cita médica", "alquiler", "banco", "envío de amazon", "reunión de equipo",
               "seguro del coche", "tutoría")
    for n, asunto in enumerate(asuntos):
        abrir(rep, f"YA: {asunto} [hilo:h{n}]")
    gmail = Gmail({})
    cierre_correo.sondear(rep, AHORA, gmail)
    assert len(gmail.pedidos) == 10
    cierre_correo.sondear(rep, AHORA + timedelta(minutes=14), gmail)
    assert len(gmail.pedidos) == 10
    cierre_correo.sondear(rep, AHORA + timedelta(minutes=16), gmail)
    # La vuelta siguiente empieza por los que no se miraron.
    todos = {f"h{n}" for n in range(12)}
    assert set(gmail.pedidos[10:12]) == todos - set(gmail.pedidos[:10])


def test_sin_acceso_a_gmail_no_cierra_nada(rep):
    abrir(rep, "YA: contesta a ana [hilo:h1]")
    assert cierre_correo.sondear(rep, AHORA, Gmail({}, falla=True)) == []
    assert eventos.Libro(rep.raiz).por_clave("gmail:h1").estado == "abierto"


def test_el_lector_real_solo_devuelve_metadatos_y_borra_la_copia_de_composio(tmp_path):
    import json

    guardado = tmp_path / "salida.json"
    guardado.write_text(json.dumps({"successful": True, "data": {"messages": [
        {"messageId": "a", "labelIds": ["INBOX"], "messageTimestamp": "t",
         "messageText": "cuerpo secreto", "payload": {"x": 1}, "preview": {"body": "hola"}}]}}))

    def ejecutar(argumentos):
        assert argumentos[:2] == ["execute", "GMAIL_FETCH_MESSAGE_BY_THREAD_ID"]
        assert json.loads(argumentos[-1]) == {"thread_id": "h1"}
        return json.dumps({"storedInFile": True, "outputFilePath": str(guardado)})

    assert cierre_correo.gmail("h1", ejecutar) == [
        {"messageId": "a", "labelIds": ["INBOX"], "messageTimestamp": "t"}]
    assert not guardado.exists()



def test_cada_hilo_se_mira_en_su_cuenta(tmp_path, rep):
    """Un correo de la UPC se cierra mirándolo en la cuenta `upc`, no en la personal."""
    import json

    (tmp_path / productores.FICHERO_HILOS).write_text(json.dumps({"hilos": {
        "hu": {"de": "secretaria@upc", "asunto": "Matrícula", "mensaje": "mu",
               "cuenta": "upc", "visto": AHORA.isoformat()}}}))
    hilos = productores.leer_hilos(tmp_path)
    [evento] = productores.eventos_de_respuesta("YA: la matrícula [hilo:hu]", hilos=hilos)
    rep.emitir(evento)
    abrir(rep, "YA: personal [hilo:hp]")
    gmail = Gmail({"hu": [mensaje("UNREAD")], "hp": [mensaje("INBOX")]}, cuentas={"hu": "upc"})
    assert cierre_correo.sondear(rep, AHORA + timedelta(minutes=1), gmail) == ["gmail:hu"]
    assert sorted(gmail.en) == [("hp", "google"), ("hu", "upc")]
    fila = rep.libro.por_clave("gmail:hu")
    assert cierre_correo.cuenta_de(fila) == "upc"
    assert cierre_correo.lector_de(fila, gmail)("hu") == [mensaje("UNREAD")]


def test_el_lector_real_pide_la_cuenta_y_no_acepta_otras():
    import json

    pedidas = []

    def ejecutar(argumentos):
        pedidas.append(argumentos[argumentos.index("--account") + 1])
        return json.dumps({"successful": True, "data": {"messages": []}})

    cierre_correo.gmail("h1", ejecutar, cuenta="upc")
    cierre_correo.gmail("h1", ejecutar)
    assert pedidas == ["upc", "google"]
    with pytest.raises(ValueError):
        cierre_correo.gmail("h1", ejecutar, cuenta="otra; rm")

# --- los informativos caducan a las 24 h --------------------------------------------------


def test_un_informativo_se_cierra_solo_a_las_24_horas(rep, servidor):
    from lasecre import informativos

    rep.emitir(eventos.Evento.desde_dict({
        "clave": "t3:hilo-1", "origen": "t3", "grupo": "t3", "titulo": "hilo ✅",
        "contexto": {"threadId": "hilo-1", "informativo": True}}))
    rep.emitir(eventos.Evento.desde_dict({
        "clave": "t3:hilo-2", "origen": "t3", "grupo": "t3", "titulo": "otro hilo ⚠️ falló",
        "contexto": {"threadId": "hilo-2"}}))
    assert informativos.caducar(rep, AHORA + timedelta(hours=23)) == []
    assert informativos.caducar(rep, AHORA + timedelta(hours=25)) == ["t3:hilo-1"]
    libro = eventos.Libro(rep.raiz)
    assert libro.por_clave("t3:hilo-1").estado == "resuelto"
    assert libro.por_clave("t3:hilo-2").estado == "abierto"
    assert servidor.recibidos[-1] == {"id": bark.id_de("t3:hilo-1"), "delete": "1"}
