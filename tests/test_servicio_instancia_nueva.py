"""El MCP en una instancia nueva (`instancia.toml`): sin Telegram, sin alias
de cuenta en Composio y sin `calendarios.json`.

Sin Telegram, el dueño es la app (`instancia.PROPIETARIO_APP`): las
aprobaciones y los datos se piden con ese propietario y el plugin los lleva a
la app como tarjeta; la cajita de `pedir_secreto` va a la app por el enlace.

En la caja de la persona (sin `instancia.toml`) nada cambia: sin propietario no
arranca, la cuenta por defecto es `google` y el calendario, el de la persona.
"""
from __future__ import annotations

import json
import threading
import time
from datetime import datetime, timezone

import pytest

from lasecre import aprobaciones, borradores, cajita, chat_app, instancia
from lasecre.almacen import Almacen, TipoSolicitud
from lasecre.rutas import Rutas
from lasecre.servicio import PropietarioSinDefinir, SecretariaError, Servicio


class ComposioFalso:
    def __init__(self):
        self.llamadas: list = []

    def ejecutar(self, slug, datos, cuenta=None, timeout_s=None):
        self.llamadas.append((slug, dict(datos), cuenta))
        if slug == 'GMAIL_FETCH_EMAILS':
            return {'messages': [{'messageId': 'm1', 'subject': 'Hola', 'messageText': 'x'}]}
        if slug == 'GMAIL_FETCH_MESSAGE_BY_MESSAGE_ID':
            return {'messageId': 'm1', 'messageText': 'x'}
        if slug == 'GMAIL_CREATE_EMAIL_DRAFT':
            return {'id': 'd1', 'message': {'id': 'm2', 'threadId': 't2'}}
        return {'items': []}


@pytest.fixture
def sin_telegram(monkeypatch):
    for clave in ("SECRETARIA_PROPIETARIO", "TELEGRAM_ALLOWED_USERS", "SECRETARIA_ENV_PERFIL"):
        monkeypatch.delenv(clave, raising=False)


def _servicio(tmp_path, nueva: bool, **kw) -> Servicio:
    estado = tmp_path / "estado"
    if nueva:
        instancia.cambiar(estado, modulos=[])
    rutas = Rutas(raiz_estado=estado)
    return Servicio(rutas, driver=object(), composio=ComposioFalso(), **kw)


def test_una_instancia_nueva_arranca_con_la_app_como_propietario(tmp_path, sin_telegram):
    with _servicio(tmp_path, nueva=True) as servicio:
        assert servicio.propietario == instancia.PROPIETARIO_APP


def test_la_caja_de_dueno_sigue_sin_arrancar_sin_propietario(tmp_path, sin_telegram):
    with pytest.raises(PropietarioSinDefinir):
        _servicio(tmp_path, nueva=False)


def _pendiente(db, tipo, tope_s=5.0):
    """La primera solicitud pendiente de `tipo`, vista desde otra conexión."""
    limite = time.monotonic() + tope_s
    while time.monotonic() < limite:
        with Almacen(db) as almacen:
            for s in almacen.pendientes(datetime.now(timezone.utc)):
                if s.tipo is tipo:
                    return s
        time.sleep(0.02)
    raise AssertionError(f"no apareció ninguna solicitud {tipo}")


def test_la_aprobacion_se_pide_a_la_app_y_el_turno_sigue_con_el_si(tmp_path, sin_telegram):
    """Lo que hace la app con `POST /api/aprobaciones/<id>` (`AprobadorAlmacen`)."""
    with _servicio(tmp_path, nueva=True, intervalo_s=0.02) as servicio:
        salida = {}
        hilo = threading.Thread(target=lambda: salida.update(
            servicio.solicitar_aprobacion("enviar", "un correo a Ana", timeout_s=10)))
        hilo.start()
        s = _pendiente(servicio.rutas.db_estado, TipoSolicitud.APROBACION)
        assert s.propietario == instancia.PROPIETARIO_APP
        with Almacen(servicio.rutas.db_estado) as almacen:
            aprobaciones.Resolutor(almacen)(aprobaciones.APROBAR,
                                            {"solicitud": s.id, "huella": s.huella},
                                            s.propietario, datetime.now(timezone.utc))
        hilo.join(10)
    assert salida["aprobado"] is True and salida["solicitud"] == s.id


def test_pedir_dato_crea_la_solicitud_para_la_app(tmp_path, sin_telegram):
    with _servicio(tmp_path, nueva=True, intervalo_s=0.02) as servicio:
        salida = {}
        hilo = threading.Thread(target=lambda: salida.update(
            servicio.pedir_dato("codigo", "entrar en el banco", destino="fichero", timeout_s=0.15)))
        hilo.start()
        s = _pendiente(servicio.rutas.db_estado, TipoSolicitud.DOSFA)
        hilo.join(10)
    assert s.propietario == instancia.PROPIETARIO_APP
    assert salida["ok"] is False  # nadie contestó: caduca, no falla al momento


def test_lanzar_un_hilo_de_t3_sigue_sin_poder_pedirse_desde_la_app(tmp_path, sin_telegram):
    """T3 es un módulo de la persona: sin Telegram no se lanza nada."""
    with _servicio(tmp_path, nueva=True) as servicio:
        with pytest.raises(SecretariaError, match="Telegram"):
            servicio._exigir_propietario()


class PuenteApp:
    def __init__(self, conectados=1):
        self.conectados = conectados
        self.eventos: list = []

    def __call__(self, tipo, datos):
        self.eventos.append((tipo, json.loads(json.dumps(datos))))
        return {"ok": True, "conectados": self.conectados}


def test_pedir_secreto_manda_la_cajita_a_la_app_con_el_token_solo_por_el_bus(
        tmp_path, sin_telegram):
    with _servicio(tmp_path, nueva=True) as servicio:
        servicio.publicar_en_app = puente = PuenteApp()
        salida = servicio.pedir_secreto("contraseña de la biblioteca", "para guardarla",
                                        destino="archivo", esperar=False)
        crudo = b"".join(p.read_bytes()
                         for p in servicio.rutas.raiz_estado.glob("chat.sqlite3*"))
    assert salida["ok"] is True and salida["estado"] == "pendiente"
    [(t1, tarjeta), (t2, secreto)] = puente.eventos
    assert (t1, t2) == ("tarjeta", "secreto")
    assert tarjeta["payload"]["clase"] == "necesito"
    assert tarjeta["payload"]["cajita_id"] == secreto["cajita_id"] == salida["id"]
    assert isinstance(tarjeta["seq"], int)
    token = secreto["token"]
    # La app necesita el nombre de cada campo para mandar `valores`.
    assert [c["nombre"] for c in secreto["campos"]] == ["valor"]
    assert secreto["campos"][0]["secreto"] is True
    assert token and token not in json.dumps(tarjeta)
    assert token.encode() not in crudo
    [visto] = chat_app.DiarioChat(tmp_path / "estado").historial()
    assert visto["tipo"] == "tarjeta"


def test_sin_la_app_conectada_la_cajita_no_se_queda_esperando(tmp_path, sin_telegram):
    with _servicio(tmp_path, nueva=True) as servicio:
        servicio.publicar_en_app = PuenteApp(conectados=0)
        salida = servicio.pedir_secreto("contraseña de la biblioteca", "para guardarla",
                                        destino="archivo", esperar=False)
    assert salida["ok"] is False and salida["estado"] == "sin_app"


def test_en_la_caja_de_dueno_la_cajita_tambien_va_a_la_secre_y_no_a_telegram(
        tmp_path, sin_telegram, monkeypatch):
    """19-12-2026: todos los avisos por La secre, también con Telegram."""
    monkeypatch.setenv(cajita.VAR_URL, "off")
    with _servicio(tmp_path, nueva=False, propietario=7) as servicio:
        servicio.publicar_en_app = puente = PuenteApp()
        salida = servicio.pedir_secreto("contraseña de la biblioteca", "para guardarla",
                                        destino="archivo", esperar=False)
    assert [tipo for tipo, _ in puente.eventos] == ["tarjeta", "secreto"]
    assert salida["ok"] and salida["estado"] == "pendiente"


def test_sin_nadie_en_la_secre_ni_clave_para_recuperarla_la_cajita_se_cierra(
        tmp_path, sin_telegram, monkeypatch):
    monkeypatch.setenv(cajita.VAR_URL, "off")
    with _servicio(tmp_path, nueva=False, propietario=7) as servicio:
        servicio.publicar_en_app = PuenteApp(conectados=0)
        salida = servicio.pedir_secreto("contraseña de la biblioteca", "para guardarla",
                                        destino="archivo", esperar=False)
    assert not salida["ok"] and salida["estado"] == "sin_app"


def test_en_una_instancia_nueva_el_calendario_es_primary_de_la_unica_cuenta(tmp_path,
                                                                            sin_telegram):
    with _servicio(tmp_path, nueva=True) as servicio:
        servicio.calendario_buscar("2026-12-10", "2026-12-11")
        [(slug, datos, cuenta)] = servicio.composio.llamadas
    assert slug == 'GOOGLECALENDAR_EVENTS_LIST'
    assert datos['calendarId'] == 'primary' and cuenta is None


def test_en_una_instancia_nueva_el_correo_va_a_la_unica_cuenta(tmp_path, sin_telegram):
    with _servicio(tmp_path, nueva=True) as servicio:
        buscado = servicio.correo_buscar("hola", incluir_cuerpo=0)
        servicio.correo_leer("m1")
        borrador = servicio.correo_borrador("ana@example.com", "Hola", asunto="Cena")
        cuentas = [c for _s, _d, c in servicio.composio.llamadas]
    assert buscado['correos'][0]['asunto'] == 'Hola'
    assert cuentas == [None, None, None]
    assert borrador['ok'] and borrador['cuenta'] is None
    assert '@' not in borrador['nota']   # sin correo de nadie metido a mano


def test_en_la_caja_de_dueno_la_cuenta_por_defecto_sigue_siendo_google(tmp_path, sin_telegram):
    (tmp_path / "estado").mkdir()
    (tmp_path / "estado" / "calendarios.json").write_text('{"dueno": "marta@example.com"}')
    with _servicio(tmp_path, nueva=False, propietario=7) as servicio:
        servicio.calendario_buscar("2026-12-10", "2026-12-11")
        servicio.correo_leer("m1")
        [(_s, datos, cal), (_s2, _d2, correo)] = servicio.composio.llamadas
    assert datos['calendarId'] == 'marta@example.com'
    assert cal == 'google' and correo == 'google'


def test_en_la_caja_de_dueno_sin_calendarios_json_sigue_fallando(tmp_path, sin_telegram):
    with _servicio(tmp_path, nueva=False, propietario=7) as servicio:
        with pytest.raises(SecretariaError, match="calendarios.json"):
            servicio.calendario_buscar("2026-12-10", "2026-12-11")
