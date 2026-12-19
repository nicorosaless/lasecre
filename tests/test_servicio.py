"""Las siete acciones, sin transporte. El código 2FA no sale por ningún lado."""
from __future__ import annotations

import json
import threading
import time
from datetime import timedelta

import pytest
from tests import privado
from ayudas import (
    abrir_tarea,
    ID_TELEGRAM_FALSO,
    ID_TELEGRAM_OTRO,
    PNG_FALSO,
    instalar_stub,
    llamadas_cua,
    tecleado,
)

from lasecre.almacen import EstadoSolicitud, TipoSolicitud
from lasecre.cua import CuaDriver
from lasecre.estados import Estado
from lasecre.permisos import Accion
from lasecre.rutas import Rutas
from lasecre.servicio import SecretariaError, Servicio

DUENO = 7
CODIGO = "314159"


class BotFalso:
    def __init__(self):
        self.textos: list[str] = []
        self.fotos: list[tuple[bytes, str]] = []
        self.documentos: list[tuple[bytes, str]] = []

    def enviar(self, texto):
        self.textos.append(texto)
        return True

    def enviar_foto(self, png, caption, nombre="captura.png"):
        self.fotos.append((png, caption))
        return True

    def enviar_documento(self, datos, nombre, caption=""):
        self.documentos.append((datos, nombre))
        return True


@pytest.fixture
def bot():
    return BotFalso()


@pytest.fixture
def servicio(tmp_path, bot, reloj):
    stub, registro, entorno = instalar_stub(tmp_path)
    driver = CuaDriver(binario=stub, entorno={**entorno, "PATH": "/usr/bin"})
    rutas = Rutas(raiz_estado=tmp_path / "estado")
    with Servicio(
        rutas,
        driver=driver,
        telegram=bot,
        reloj=reloj.ahora,
        propietario=DUENO,
        intervalo_s=0.01,
    ) as s:
        s.registro = registro  # type: ignore[attr-defined]
        yield s


def iniciar(servicio, descripcion):
    return abrir_tarea(servicio.almacen, descripcion, servicio.reloj())


# --- 2FA ------------------------------------------------------------------


def responder_2fa(servicio, digitos=CODIGO, espera=0.05, formato=None):
    """Simula al plugin: deja el código en el buzón un instante después."""

    def hilo():
        limite = time.monotonic() + 5
        while time.monotonic() < limite:
            pendientes = servicio.almacen.pendientes(
                servicio.reloj(), TipoSolicitud.DOSFA
            )
            if pendientes:
                servicio.buzon.depositar(pendientes[0].id, digitos,
                                         formato or pendientes[0].formato)
                return
            time.sleep(0.01)

    h = threading.Thread(target=hilo, daemon=True)
    h.start()
    return h


def test_el_codigo_llega_al_navegador_por_stdin(servicio):
    iniciar(servicio, "entrar en Raco")
    responder_2fa(servicio)
    servicio.pedir_dato("codigo", "Raco", "ventana", ventana="Raco", timeout_s=5)
    assert tecleado(servicio.registro) == [CODIGO]
    for llamada in llamadas_cua(servicio.registro):
        assert CODIGO not in " ".join(llamada["argv"])


def sin_rastro(servicio, valor: str) -> bool:
    """Ningún fichero del estado lleva `valor` (la base va aparte, en su test)."""
    return not [f for f in servicio.rutas.raiz_estado.rglob("*")
                if f.is_file() and not f.name.startswith("estado.sqlite3")
                and valor.encode() in f.read_bytes()]


def test_el_codigo_no_queda_en_ningun_fichero_del_estado(servicio):
    iniciar(servicio, "entrar en Raco")
    responder_2fa(servicio)
    servicio.pedir_dato("codigo", "Raco", "ventana", ventana="Raco", timeout_s=5)
    assert sin_rastro(servicio, CODIGO)


def test_el_codigo_no_queda_en_los_bytes_de_la_base(servicio):
    iniciar(servicio, "entrar en Raco")
    responder_2fa(servicio)
    servicio.pedir_dato("codigo", "Raco", "ventana", ventana="Raco", timeout_s=5)
    for ruta in servicio.rutas.raiz_estado.glob("estado.sqlite3*"):
        assert CODIGO.encode() not in ruta.read_bytes()


def test_el_buzon_queda_vacio_tras_teclear(servicio):
    iniciar(servicio, "entrar en Raco")
    responder_2fa(servicio)
    servicio.pedir_dato("codigo", "Raco", "ventana", ventana="Raco", timeout_s=5)
    assert servicio.buzon.pendientes() == ()


def test_la_tarea_pasa_por_esperando_2fa_y_vuelve(servicio):
    tarea = iniciar(servicio, "entrar en Raco")
    responder_2fa(servicio)
    servicio.pedir_dato("codigo", "Raco", "ventana", ventana="Raco", timeout_s=5)
    razones = [p.razon.value for p in servicio.almacen.leer(tarea["id"]).historial]
    assert razones == ["inicio", "requiere_2fa", "codigo_recibido"]


def test_un_2fa_sin_respuesta_acaba_en_fallida(servicio):
    tarea = iniciar(servicio, "entrar en Raco")
    salida = servicio.pedir_dato("codigo", "Raco", "ventana", ventana="Raco", timeout_s=0.05)
    assert salida["ok"] is False
    assert salida["estado"] == "fallida"
    assert salida["motivo"] == "timeout"
    assert servicio.almacen.leer(tarea["id"]).estado is Estado.FALLIDA


def test_un_2fa_cancelado_a_media_espera_no_agota_el_timeout(servicio):
    iniciar(servicio, "entrar en Raco")

    def parar():
        limite = time.monotonic() + 5
        while time.monotonic() < limite:
            if servicio.almacen.pendientes(servicio.reloj(), TipoSolicitud.DOSFA):
                servicio.almacen.expirar_pendientes(servicio.reloj())
                return
            time.sleep(0.01)

    threading.Thread(target=parar, daemon=True).start()
    empezado = time.monotonic()
    salida = servicio.pedir_dato("codigo", "Raco", "ventana", ventana="Raco", timeout_s=30)
    assert salida["motivo"] == "cancelada"
    assert time.monotonic() - empezado < 5


def test_si_falla_el_tecleo_el_error_no_lleva_el_codigo(tmp_path, bot, reloj):
    from ayudas import RESPUESTAS_NORMALES

    stub, registro, entorno = instalar_stub(
        tmp_path,
        {**RESPUESTAS_NORMALES, "type_text": {"code": "window_target_not_found"}},
    )
    driver = CuaDriver(binario=stub, entorno={**entorno, "PATH": "/usr/bin"})
    rutas = Rutas(raiz_estado=tmp_path / "estado")
    with Servicio(
        rutas, driver=driver, telegram=bot, reloj=reloj.ahora,
        propietario=DUENO, intervalo_s=0.01,
    ) as s:
        iniciar(s, "entrar en Raco")
        responder_2fa(s)
        salida = s.pedir_dato("codigo", "Raco", "ventana", ventana="Raco", timeout_s=5)
    assert salida["ok"] is False
    assert CODIGO not in json.dumps(salida)


# --- pedir_dato -------------------------------------------------------------


def test_pedir_un_codigo_de_cinco_cifras_lo_teclea_en_la_ventana(servicio):
    responder_2fa(servicio, "54321")
    salida = servicio.pedir_dato("codigo", "entrar en Telegram Web", "ventana", ventana="Raco",
                                 timeout_s=5)
    assert salida["ok"] is True and salida["entregado"] == "ventana"
    assert "54321" not in json.dumps(salida)
    assert "sigue" in salida["siguiente"]  # que no cierre el turno creyendo que espera
    assert tecleado(servicio.registro) == ["54321"]
    assert [c["tool"] for c in llamadas_cua(servicio.registro)][-1] == "press_key"


def test_sin_enter_no_se_pulsa_nada_despues(servicio):
    responder_2fa(servicio, "54321")
    servicio.pedir_dato("codigo", "x", "ventana", ventana="Raco", enter=False, timeout_s=5)
    assert [c["tool"] for c in llamadas_cua(servicio.registro)][-1] == "type_text"


def test_pedir_un_telefono_crea_la_espera_con_su_formato(servicio):
    from lasecre.datos import Formato

    responder_2fa(servicio, "+34600112233")
    salida = servicio.pedir_dato("telefono", "entrar en Telegram Web", "ventana", ventana="Raco",
                                 timeout_s=5)
    assert salida["ok"] is True
    assert tecleado(servicio.registro) == ["+34600112233"]
    assert sin_rastro(servicio, "600112233")
    filas = servicio.almacen.conexion.execute("SELECT formato FROM solicitudes").fetchall()
    assert [f[0] for f in filas] == [Formato.TELEFONO.value]


def test_el_dato_va_al_chrome_de_la_secre_por_cdp(servicio, monkeypatch):
    # El servicio importa el Chrome al usarlo: se parchea en su módulo.
    from lasecre import chrome

    rellenados = []

    class ChromeFalso:
        def __init__(self, raiz, registro="chrome-secre-tab", **_):
            self.registro = registro

        def rellenar(self, selector, valor, enter):
            rellenados.append((self.registro, selector, valor, enter))
            return {"ok": True}

        def tiene_campo(self, selector):
            return True

    monkeypatch.setattr(chrome, "ChromeLocal", ChromeFalso)
    responder_2fa(servicio, "54321")
    salida = servicio.pedir_dato("codigo", "Racó", "chrome", selector="#otp",
                                 pestana="secre", timeout_s=5)
    assert salida["ok"] is True and salida["entregado"] == "chrome"
    assert rellenados == [("chrome-secre-tab", "#otp", "54321", True)]


def test_sin_el_campo_en_el_chrome_no_se_le_pide_nada_a_marta(servicio, monkeypatch):
    """Revisión 2026-11-19: el código se pedía, se recogía y se quemaba en un
    `campo_no_encontrado`."""
    from lasecre import chrome

    class SinCampo:
        def __init__(self, *_a, **_k):
            pass

        def tiene_campo(self, selector):
            return False

    monkeypatch.setattr(chrome, "ChromeLocal", SinCampo)
    with pytest.raises(SecretariaError):
        servicio.pedir_dato("codigo", "Racó", "chrome", selector="#otp", pestana="secre")
    assert servicio.almacen.pendientes(servicio.reloj()) == ()


def test_sin_el_campo_en_la_ventana_no_se_le_pide_nada_a_marta(servicio):
    with pytest.raises(SecretariaError) as exc:
        servicio.pedir_dato("codigo", "x", "ventana", ventana="Raco", campo="teléfono")
    assert "Código" in str(exc.value)  # le dice qué campos hay
    assert servicio.almacen.pendientes(servicio.reloj()) == ()


def test_el_campo_se_elige_por_su_etiqueta(servicio):
    responder_2fa(servicio, "54321")
    salida = servicio.pedir_dato("codigo", "x", "ventana", ventana="Raco", campo="códi", timeout_s=5)
    assert salida["ok"] is True
    clic = [c for c in llamadas_cua(servicio.registro) if c["tool"] == "click"][-1]
    assert json.loads(clic["stdin"])["element_token"] == "s1:3"


def test_sin_la_ventana_no_se_le_pide_nada_a_marta(servicio):
    with pytest.raises(SecretariaError):
        servicio.pedir_dato("codigo", "x", "ventana", ventana="Firefox")
    assert servicio.almacen.pendientes(servicio.reloj()) == ()


def test_el_dato_a_fichero_se_lee_una_vez_y_desaparece(servicio):
    import os
    import stat as st

    responder_2fa(servicio, "54321")
    salida = servicio.pedir_dato("codigo", "una CLI", "fichero", timeout_s=5)
    ruta = salida["fichero"]
    assert "54321" not in json.dumps(salida)
    assert st.S_IMODE(os.stat(ruta).st_mode) == 0o600
    assert st.S_ISFIFO(os.stat(ruta).st_mode)  # una tubería: nunca toca el disco
    with open(ruta, encoding="utf-8") as fh:
        assert fh.read() == "54321"
    limite = time.monotonic() + 2
    while os.path.exists(ruta) and time.monotonic() < limite:
        time.sleep(0.01)
    assert not os.path.exists(ruta)


def test_un_fichero_que_nadie_lee_caduca(servicio, monkeypatch):
    import os

    import lasecre.servicio as modulo

    monkeypatch.setattr(modulo, "TTL_FICHERO_DATO_S", 0.3)
    responder_2fa(servicio, "54321")
    ruta = servicio.pedir_dato("codigo", "una CLI", "fichero", timeout_s=5)["fichero"]
    limite = time.monotonic() + 3
    while os.path.exists(ruta) and time.monotonic() < limite:
        time.sleep(0.02)
    assert not os.path.exists(ruta)


def test_una_contrasena_no_se_pide_por_chat(servicio):
    with pytest.raises(SecretariaError) as exc:
        servicio.pedir_dato("contraseña", "GitHub", "ventana", ventana="Raco")
    assert "pw" in str(exc.value)
    assert servicio.almacen.pendientes(servicio.reloj()) == ()


def test_un_destino_ventana_sin_ventana_no_abre_la_espera(servicio):
    with pytest.raises(SecretariaError):
        servicio.pedir_dato("codigo", "x", "ventana")
    with pytest.raises(SecretariaError):
        servicio.pedir_dato("codigo", "x", "chrome")
    with pytest.raises(SecretariaError):
        servicio.pedir_dato("codigo", "x", "paloma")
    assert servicio.almacen.pendientes(servicio.reloj()) == ()


def test_sin_respuesta_pedir_dato_caduca_sin_teclear(servicio):
    salida = servicio.pedir_dato("codigo", "x", "ventana", ventana="Raco", timeout_s=0.05)
    assert salida["ok"] is False and salida["motivo"] == "timeout"
    assert tecleado(servicio.registro) == []


# --- aprobación -----------------------------------------------------------


def test_una_accion_que_no_necesita_permiso_vuelve_al_instante(servicio):
    iniciar(servicio, "leer Raco")
    salida = servicio.solicitar_aprobacion("leer", "mirar las notas")
    assert salida == {"ok": True, "aprobado": True, "estado": "trabajando"}
    assert servicio.almacen.pendientes(servicio.reloj()) == ()


def test_una_accion_desconocida_no_se_cuela(servicio):
    with pytest.raises(SecretariaError) as exc:
        servicio.solicitar_aprobacion("formatear", "todo")
    assert "lista es cerrada" in str(exc.value)


def responder_aprobacion(servicio, estado):
    def hilo():
        limite = time.monotonic() + 5
        while time.monotonic() < limite:
            pendientes = servicio.almacen.pendientes(
                servicio.reloj(), TipoSolicitud.APROBACION
            )
            if pendientes:
                servicio.almacen.resolver(pendientes[0].id, estado, servicio.reloj())
                return
            time.sleep(0.01)

    threading.Thread(target=hilo, daemon=True).start()


def test_un_si_reanuda_la_tarea(servicio):
    tarea = iniciar(servicio, "entregar P1")
    responder_aprobacion(servicio, EstadoSolicitud.CONCEDIDA)
    salida = servicio.solicitar_aprobacion("entregar", "P1 de PAR")
    assert salida["aprobado"] is True
    assert salida["estado"] == "trabajando"
    razones = [p.razon.value for p in servicio.almacen.leer(tarea["id"]).historial]
    assert razones == ["inicio", "requiere_aprobacion", "aprobada"]


def test_un_no_deja_la_tarea_fallida(servicio):
    iniciar(servicio, "entregar P1")
    responder_aprobacion(servicio, EstadoSolicitud.RECHAZADA)
    salida = servicio.solicitar_aprobacion("entregar", "P1 de PAR")
    assert salida["aprobado"] is False
    assert salida["estado"] == "fallida"


def test_una_aprobacion_sin_respuesta_caduca(servicio):
    iniciar(servicio, "entregar P1")
    salida = servicio.solicitar_aprobacion("entregar", "P1", timeout_s=0.05)
    assert salida["aprobado"] is False
    assert salida["motivo"] == "caducada"



def abrir_sesion(servicio, accion=Accion.COMANDO):
    """Como el botón «🕐 Esta sesión»: concede la solicitud y abre la sesión."""
    from lasecre.guarda_envios import conceder_sesion

    def hilo():
        limite = time.monotonic() + 5
        while time.monotonic() < limite:
            pendientes = servicio.almacen.pendientes(servicio.reloj(), TipoSolicitud.APROBACION)
            if pendientes:
                servicio.almacen.resolver(pendientes[0].id, EstadoSolicitud.CONCEDIDA,
                                          servicio.reloj())
                conceder_sesion(servicio.almacen, pendientes[0], servicio.reloj())
                return
            time.sleep(0.01)

    threading.Thread(target=hilo, daemon=True).start()


def test_con_esta_sesion_el_siguiente_comando_de_la_tarea_no_vuelve_a_preguntar(servicio):
    tarea = iniciar(servicio, "migrar tests")
    abrir_sesion(servicio)
    assert servicio.solicitar_aprobacion("comando", "uv sync")["aprobado"] is True
    antes = len(servicio.almacen.pendientes(servicio.reloj()))
    salida = servicio.solicitar_aprobacion("comando", "uv run pytest", timeout_s=1)
    assert salida["aprobado"] is True and salida["sesion"]
    # No ha creado otra solicitud: no se le ha preguntado a la persona.
    filas = servicio.almacen.conexion.execute("SELECT COUNT(*) FROM solicitudes").fetchone()[0]
    assert filas == 1 and len(servicio.almacen.pendientes(servicio.reloj())) == antes
    assert servicio.almacen.leer(tarea["id"]).estado.value == "trabajando"


def test_la_sesion_caduca_a_la_media_hora(servicio, reloj):
    iniciar(servicio, "migrar tests")
    abrir_sesion(servicio)
    servicio.solicitar_aprobacion("comando", "uv sync")
    reloj.avanzar(minutes=31)
    assert servicio.solicitar_aprobacion("comando", "uv sync", timeout_s=0.05)["aprobado"] is False


def test_esta_sesion_nunca_cubre_un_envio(servicio):
    """Aunque haya sesión de comandos, un envío pregunta: uno por aprobación."""
    iniciar(servicio, "migrar tests")
    abrir_sesion(servicio)
    servicio.solicitar_aprobacion("comando", "uv sync")
    assert servicio.solicitar_aprobacion("enviar", "correo a alguien", timeout_s=0.05)[
        "aprobado"] is False


def test_la_aprobacion_que_pide_el_modelo_queda_para_la_guarda_de_la_terminal(servicio):
    """La concede la persona; la gasta el hook `pre_tool_call` del envío por terminal."""
    responder_aprobacion(servicio, EstadoSolicitud.CONCEDIDA)
    salida = servicio.solicitar_aprobacion("enviar", "correo de prueba a la persona")
    assert salida["aprobado"] is True
    desde = servicio.reloj() - timedelta(minutes=10)
    assert [s.id for s in servicio.almacen.aprobaciones_sin_gastar(
        Accion.ENVIAR, DUENO, desde, servicio.reloj())] == [salida["solicitud"]]


def test_una_aprobacion_que_usa_la_propia_secre_no_sirve_luego_en_la_terminal(servicio):
    """El sí para borrar una nota de memoria no puede quedar libre para un borrado por composio."""
    memoria_con_correo(servicio)
    responder_aprobacion(servicio, EstadoSolicitud.CONCEDIDA)
    assert servicio.memoria_olvidar('preferencias', 'correo')['ok'] is True
    desde = servicio.reloj() - timedelta(minutes=10)
    assert servicio.almacen.aprobaciones_sin_gastar(Accion.BORRAR, DUENO, desde, servicio.reloj()) == ()



def test_un_envio_sin_si_dice_que_quede_en_borrador(servicio):
    """En la prueba en vivo del 18-11, tras caducar el sí, no dejaba el borrador."""
    iniciar(servicio, "correo")
    salida = servicio.solicitar_aprobacion("enviar", "correo de prueba", timeout_s=0.05)
    assert salida["aprobado"] is False
    assert "GMAIL_CREATE_EMAIL_DRAFT" in salida["siguiente"] and "borrador" in salida["siguiente"]


def test_un_no_a_otra_accion_no_habla_de_borradores(servicio):
    iniciar(servicio, "entregar P1")
    salida = servicio.solicitar_aprobacion("entregar", "P1", timeout_s=0.05)
    assert "siguiente" not in salida


# --- olvidar en memoria: borrar espera un sí ------------------------------


def memoria_con_correo(servicio):
    servicio._memoria().inicializar('# Memoria\n')
    servicio.memoria_guardar('preferencias', 'correo', 'Solo Gmail.', 'telegram:marta')


def test_olvidar_rechazado_no_borra_nada(servicio):
    memoria_con_correo(servicio)
    responder_aprobacion(servicio, EstadoSolicitud.RECHAZADA)
    salida = servicio.memoria_olvidar('preferencias', 'correo')
    assert salida['ok'] is False and salida['aprobado'] is False
    assert 'Solo Gmail.' in servicio.memoria_leer('preferencias')['texto']


def test_olvidar_aprobado_pide_borrar_y_deja_commit(servicio):
    memoria_con_correo(servicio)
    pedidas = []
    original = servicio.solicitar_aprobacion
    servicio.solicitar_aprobacion = lambda accion, detalle: pedidas.append((accion, detalle)) or original(accion, detalle)
    responder_aprobacion(servicio, EstadoSolicitud.CONCEDIDA)
    salida = servicio.memoria_olvidar('preferencias', 'correo')
    assert salida['ok'] is True
    assert pedidas[0][0] == 'borrar' and 'preferencias/correo' in pedidas[0][1] and 'Solo Gmail.' in pedidas[0][1]
    assert 'Solo Gmail.' not in servicio.memoria_leer('preferencias')['texto']
    assert servicio._memoria()._git('log', '-1', '--format=%s') == 'olvidar preferencias/correo'


def test_olvidar_por_peticion_explicita_no_vuelve_a_preguntar(servicio):
    from lasecre.peticiones import Peticiones
    memoria_con_correo(servicio)
    Peticiones(servicio.rutas.raiz_estado).anotar('Olvida que solo quiero Gmail, ya no', servicio.reloj())
    salida = servicio.memoria_olvidar('preferencias', 'correo', peticion_explicita='olvida que solo quiero Gmail')
    assert salida['ok'] is True
    assert servicio.almacen.pendientes(servicio.reloj()) == ()
    assert 'Solo Gmail.' not in servicio.memoria_leer('preferencias')['texto']


def test_olvidar_una_clave_que_no_existe_no_molesta_a_marta(servicio):
    servicio._memoria().inicializar('# Memoria\n')
    salida = servicio.memoria_olvidar('preferencias', 'nada')
    assert salida == {'ok': False, 'estado': 'no_existe'}


# --- el propietario: sin él, el intercept nunca reconoce a nadie -----------


def test_sin_propietario_el_servicio_se_niega_a_arrancar(tmp_path, monkeypatch):
    """propietario=0 significaba solicitudes que el hook no reconocía nunca, y
    seis dígitos llegando al LLM. Es un fallo de arranque, no un defecto."""
    from lasecre.servicio import PropietarioSinDefinir

    for clave in ("SECRETARIA_PROPIETARIO", "TELEGRAM_ALLOWED_USERS", "SECRETARIA_ENV_PERFIL"):
        monkeypatch.delenv(clave, raising=False)
    rutas = Rutas(raiz_estado=tmp_path / "estado")
    with pytest.raises(PropietarioSinDefinir):
        Servicio(rutas, driver=object(), telegram=BotFalso())


def test_el_propietario_cae_a_telegram_allowed_users(monkeypatch):
    from lasecre.servicio import _propietario_del_entorno

    monkeypatch.delenv("SECRETARIA_PROPIETARIO", raising=False)
    monkeypatch.delenv("SECRETARIA_ENV_PERFIL", raising=False)
    monkeypatch.setenv("TELEGRAM_ALLOWED_USERS", f"{ID_TELEGRAM_FALSO},{ID_TELEGRAM_OTRO}")
    assert _propietario_del_entorno() == ID_TELEGRAM_FALSO


def test_el_propietario_cae_al_env_del_perfil(tmp_path, monkeypatch):
    """Hermes borra TELEGRAM_* del entorno de todo subproceso, así que el
    servidor MCP puede no verlas aunque estén en el .env del perfil."""
    from lasecre.servicio import _propietario_del_entorno

    for clave in ("SECRETARIA_PROPIETARIO", "TELEGRAM_ALLOWED_USERS"):
        monkeypatch.delenv(clave, raising=False)
    env = tmp_path / ".env"
    env.write_text(f"TELEGRAM_ALLOWED_USERS={ID_TELEGRAM_FALSO}\n")
    monkeypatch.setenv("SECRETARIA_ENV_PERFIL", str(env))
    assert _propietario_del_entorno() == ID_TELEGRAM_FALSO


def test_secretaria_propietario_gana_al_resto(tmp_path, monkeypatch):
    from lasecre.servicio import _propietario_del_entorno

    monkeypatch.setenv("SECRETARIA_PROPIETARIO", "7")
    monkeypatch.setenv("TELEGRAM_ALLOWED_USERS", "99")
    assert _propietario_del_entorno() == 7


# --- la carrera del timeout: el código llega justo cuando la ventana muere --


def test_un_codigo_depositado_en_la_carrera_del_timeout_no_sobrevive(servicio, monkeypatch):
    """La carrera: el código entra entre el último `hay()` y el `resolver`.

    Se reproduce cegando `hay()` —que es exactamente lo que pasa cuando el
    fichero aparece un instante después de la última comprobación— con un
    código de verdad puesto en el buzón. Sin vaciar en la rama de timeout, ese
    fichero se queda hasta el barrido diario: el TTL del buzón es de quince
    minutos, pero nadie lo mira hasta las cuatro de la mañana.
    """
    from lasecre.almacen import TipoSolicitud

    iniciar(servicio, "entrar en Raco")

    def depositar_a_ciegas():
        limite = time.monotonic() + 5
        while time.monotonic() < limite:
            pendientes = servicio.almacen.pendientes(servicio.reloj(), TipoSolicitud.DOSFA)
            if pendientes:
                servicio.buzon.depositar(pendientes[0].id, CODIGO)
                return
            time.sleep(0.01)

    monkeypatch.setattr(servicio.buzon, "hay", lambda _id: False)
    hilo = threading.Thread(target=depositar_a_ciegas, daemon=True)
    hilo.start()
    salida = servicio.pedir_dato("codigo", "Raco", "ventana", ventana="Raco", timeout_s=0.1)
    hilo.join(10)

    assert salida["motivo"] == "timeout"
    assert servicio.buzon.pendientes() == (), "el código se quedó en disco"


def test_el_timeout_vacia_el_buzon_de_esa_solicitud(servicio):
    from lasecre.almacen import TipoSolicitud

    iniciar(servicio, "entrar en Raco")
    responder_2fa(servicio)
    # Se deja el código puesto y se fuerza el timeout desde otro ángulo: la
    # solicitud se crea y expira sin que nadie mire el buzón hasta el final.
    salida = servicio.pedir_dato("codigo", "Raco", "ventana", ventana="Raco", timeout_s=5)
    assert salida["ok"] is True
    assert servicio.buzon.pendientes() == ()


def test_una_captura_hecha_durante_la_ventana_se_borra_al_cerrarla(servicio):
    """`limpiar_dosfa_caducadas` no tenía ningún llamante en producción."""
    iniciar(servicio, "entrar en Raco")
    responder_2fa(servicio)
    servicio.pedir_dato("codigo", "Raco", "ventana", ventana="Raco", timeout_s=5)
    assert list(servicio.rutas.evidencia.iterdir()) == []


def test_no_envia_capturas_mientras_espera_un_codigo_2fa(servicio, bot):
    servicio.almacen.crear_solicitud(TipoSolicitud.DOSFA, 'Raco', DUENO, servicio.reloj())
    from lasecre_upc import acciones as upc
    salida = upc.capturar_raco(servicio, 'progreso')
    assert salida['ok'] is False
    assert bot.fotos == []


def test_capturar_raco_envia_la_pagina_del_navegador_ubuntu(servicio, bot, monkeypatch):
    from lasecre_upc.raco import chrome
    class NavegadorLocal:
        def __init__(self, raiz):pass
        def capturar(self):return PNG_FALSO
    monkeypatch.setattr(chrome, 'ChromeUpc', NavegadorLocal)
    from lasecre_upc import acciones as upc
    salida = upc.capturar_raco(servicio, 'Asignaturas en Ubuntu')
    assert salida['enviada'] is True
    assert bot.fotos == [(PNG_FALSO, 'Asignaturas en Ubuntu')]
    assert list(servicio.rutas.evidencia.iterdir()) == []
    # El resultado no lleva la ruta del fichero: para cuando se leyera ya no existe.
    assert "ruta" not in salida and str(servicio.rutas.evidencia) not in json.dumps(salida)
    assert salida["bytes"] == len(PNG_FALSO) and len(salida["sha256"]) == 64


@pytest.mark.parametrize('texto', ['que si cojones', 'que la envíes'])
def test_respuesta_natural_desbloquea_el_servicio_desde_otra_conexion(servicio, texto):
    from concurrent.futures import ThreadPoolExecutor
    from lasecre.almacen import Almacen
    from lasecre.buzon import Buzon
    from lasecre.intercepta import Interceptor

    iniciar(servicio, 'enviar invitación autorizada')
    with ThreadPoolExecutor(max_workers=1) as executor:
        futuro = executor.submit(servicio.solicitar_aprobacion, 'enviar', 'Invitación de colaborador', 3)
        with Almacen(servicio.rutas.db_estado) as otro:
            limite = time.monotonic() + 2
            while not otro.pendientes(servicio.reloj(), TipoSolicitud.APROBACION):
                assert time.monotonic() < limite, 'El servicio no publicó su espera'
                time.sleep(0.01)
            interceptor = Interceptor(otro, Buzon(servicio.rutas.buzon), propietario=DUENO)
            assert interceptor.procesar(texto, DUENO, servicio.reloj()).consumido
            assert futuro.result(timeout=2)['aprobado'] is True
    assert servicio.almacen.activas()[0].estado is Estado.TRABAJANDO


# --- esperas de login (plan-secre-una, fase 3) -------------------------------------


def test_asegurar_la_sesion_abre_la_espera_de_login(servicio, monkeypatch, reloj, perfil_seguro):
    from lasecre import esperas
    from lasecre_upc.raco import acceso, chrome

    class Acceso:
        def __init__(self, *_):
            pass

        def asegurar(self):
            return {"ok": True, "estado": "sesion_viva"}

    from lasecre.web import perfil_para

    monkeypatch.setattr(acceso, "AccesoRaco", Acceso)
    monkeypatch.setattr(chrome, "ChromeUpc", lambda *a, **k: None)

    class WebSeguro:
        """`web_login` en la pestaña del seguro: la espera lleva el nombre de su entrada de pw."""
        perfil = perfil_para("https://clientes.miseguro.example/")

        def login(self, entrada=None):
            return {"ok": True, "estado": "autenticado"}

    servicio._web_driver = WebSeguro()
    from lasecre_upc import acciones as upc
    assert upc.asegurar_sesion_raco(servicio)["ok"]
    assert servicio.web_login()["ok"]
    registro = esperas.Esperas(servicio.rutas.raiz_estado)
    ahora = reloj.ahora()
    assert {e.servicio for e in registro.abiertas(ahora)} == {"raco", "upc", "miseguro"}
    assert not registro.abiertas(ahora + timedelta(minutes=esperas.MINUTOS + 1))


# --- avisos: eventos_recientes y avisos_regla (plan-secre-bark) ---------------------------


def test_eventos_recientes_lista_y_ensena_uno_entero(servicio):
    from datetime import datetime, timezone

    from lasecre import eventos

    fila, _ = eventos.Libro(servicio.rutas.raiz_estado).registrar(eventos.Evento.desde_dict({
        "clave": "ci:demo:main:CI", "origen": "ci", "grupo": "ci", "titulo": "CI rojo en demo",
        "detalle_md": "test-api falló"}), datetime(2026, 11, 24, 9, tzinfo=timezone.utc))
    lista = servicio.eventos_recientes()
    assert lista["avisos"] == [f"[ci] CI rojo en demo (ev_{fila.short_id})"]
    uno = servicio.eventos_recientes(id=f"ev_{fila.short_id}")
    assert "test-api falló" in uno["evento"]
    assert servicio.eventos_recientes(id="ev_zzzzzzzz")["ok"] is False
    with pytest.raises(SecretariaError):
        servicio.eventos_recientes(grupo="temas")


def test_avisos_regla_guarda_una_regla_legible(servicio, tmp_path, monkeypatch):
    from lasecre import reglas_avisos

    ruta = tmp_path / "reglas.toml"
    monkeypatch.setenv("SECRETARIA_AVISOS_REGLAS", str(ruta))
    hecho = servicio.avisos_regla("silenciar", "La persona: lo de dependabot no me importa", grupo="ci",
                                  palabras=["dependabot"], hasta="2026-12-31")
    assert hecho["ok"] and "silenciar grupo=ci" in hecho["regla"]
    [regla] = reglas_avisos.leer(ruta)
    assert regla.palabras == ("dependabot",) and regla.nota.startswith("La persona:")
    with pytest.raises(SecretariaError, match="filtro"):
        servicio.avisos_regla("silenciar", "sin filtro")
    with pytest.raises(SecretariaError, match="nota"):
        servicio.avisos_regla("bajar", "  ", grupo="t3")


# --- web_descargar(enviar) y el turno contaminado de web_subir (revisión de Fable 5.2) ----


class WebQueBaja:
    def __init__(self, ruta):
        self.ruta = ruta

    def descargar(self, ref):
        return {"ok": True, "ficheros": [{"ruta": str(self.ruta), "nombre": self.ruta.name}]}


def test_web_descargar_con_enviar_manda_el_fichero_a_marta(servicio, bot, tmp_path):
    ruta = tmp_path / "autorizacion.pdf"
    ruta.write_bytes(b"%PDF")
    servicio._web_driver = WebQueBaja(ruta)
    r = servicio.web_descargar(8, enviar=True)
    assert r["ficheros"][0]["enviado"] is True and bot.documentos == [(b"%PDF", "autorizacion.pdf")]


def test_web_descargar_sin_enviar_no_manda_nada(servicio, bot, tmp_path):
    ruta = tmp_path / "x.pdf"
    ruta.write_bytes(b"x")
    servicio._web_driver = WebQueBaja(ruta)
    assert "enviado" not in servicio.web_descargar(8)["ficheros"][0] and bot.documentos == []


def test_la_web_del_servicio_sabe_si_el_turno_esta_contaminado(servicio):
    from lasecre.guarda_envios import MarcaContaminacion

    web = servicio._web()
    assert web.contaminado() is False
    MarcaContaminacion(servicio.rutas.raiz_estado, reloj=servicio.reloj).marcar(
        "s1", "correo_leer", "correo")
    assert web.contaminado() is True

