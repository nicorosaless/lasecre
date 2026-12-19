"""El repartidor único: un evento entra, Bark o Telegram deciden solos (plan-secre-bark).

Todo contra un Bark falso local (`tests/bark_falso.py`): se mira el JSON
descifrado que vería el iPhone.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from lasecre import avisos, bark, eventos, tarjetas
from lasecre.avisos import Ajustes, Repartidor
from lasecre.esperas import Esperas
from lasecre.eventos import Evento
from lasecre.reglas_avisos import Regla
from tests.bark_falso import CLAVE, BarkFalso

# Las diez de la mañana en Madrid; la noche, a las 2.
DIA = datetime(2026, 11, 24, 9, 0, tzinfo=timezone.utc)
NOCHE = datetime(2026, 11, 24, 1, 0, tzinfo=timezone.utc)
BOT = "secre_prueba_bot"


class Reloj:
    def __init__(self, instante=DIA):
        self.instante = instante

    def __call__(self):
        return self.instante


class CanalFalso:
    """La Bot API de mentira: apunta lo que sale por Telegram."""

    tarjetas = True

    def __init__(self, falla=False):
        self.envios, self.ediciones, self.borrados, self.acciones = [], [], [], []
        self.falla = falla
        self.siguiente = 500

    def enviar(self, destino, texto, teclado=None, silencioso=False, html=False):
        if self.falla:
            raise RuntimeError("telegram caído")
        self.siguiente += 1
        self.envios.append({"destino": destino, "texto": texto, "teclado": teclado,
                            "silencioso": silencioso, "html": html, "id": str(self.siguiente)})
        return str(self.siguiente)

    def editar(self, destino, message_id, texto, teclado=None, html=False):
        self.ediciones.append({"id": message_id, "texto": texto, "teclado": teclado})

    def borrar(self, destino, message_id):
        self.borrados.append(message_id)

    def chat(self, destino):
        return "777"

    def escribiendo(self, destino):
        self.acciones.append(("escribiendo", destino))


class Espejo:
    def __init__(self):
        self.notas = []

    def __call__(self, chat, hilo, texto):
        self.notas.append(texto)
        return True


@pytest.fixture
def servidor():
    falso = BarkFalso()
    yield falso
    falso.cerrar()


@pytest.fixture
def reloj():
    return Reloj()


@pytest.fixture
def canal():
    return CanalFalso()


@pytest.fixture
def espejo():
    return Espejo()


def repartidor(tmp_path, servidor, reloj, canal, espejo, clave=CLAVE, reglas=()):
    config = bark.Config(servidor.url, clave)
    return Repartidor(tmp_path, reloj=reloj, bark=bark.Bark(config), telegram=canal,
                      reflejo=espejo, bot=BOT, reglas=list(reglas))


@pytest.fixture
def rep(tmp_path, servidor, reloj, canal, espejo):
    return repartidor(tmp_path, servidor, reloj, canal, espejo)


def ev(**cambios) -> Evento:
    base = {"clave": "ci:demo:main:test", "origen": "ci", "grupo": "ci",
            "titulo": "CI rojo en demo (main)", "resumen": "falla «test» en main",
            "url_externa": "https://github.com/demo/demo/actions/runs/1"}
    base.update(cambios)
    return Evento.desde_dict(base)


# --- grupo, nivel, icono y cuerpo ----------------------------------------------------


# Desde el 2026-12-04 lo `normal` sin precio (dinero, seguridad, plazo) llega
# sin sonar; «CI rojo en demo» no lo tiene (`test_avisos_empuje.py`).
@pytest.mark.parametrize("grupo, urgencia, nivel", [
    ("caja", "baja", "passive"), ("caja", "normal", "passive"), ("caja", "critica", "timeSensitive"),
    ("correo", "normal", "passive"), ("correo", "alta", "timeSensitive"),
    ("agenda", "normal", "passive"), ("agenda", "alta", "timeSensitive"),
    ("equnovo", "baja", "passive"), ("equnovo", "normal", "passive"),
    ("equnovo", "alta", "timeSensitive"),
    ("ci", "normal", "passive"), ("ci", "alta", "active"), ("t3", "normal", "passive"),
    ("cuentas", "normal", "passive"), ("cuentas", "alta", "timeSensitive"),
])
def test_el_nivel_sale_de_la_tabla_del_plan(rep, servidor, grupo, urgencia, nivel):
    assert rep.emitir(ev(clave=f"{grupo}:x", grupo=grupo, urgencia=urgencia)) == "enviado"
    [push] = servidor.descifrados()
    assert push["level"] == nivel and push["group"] == grupo
    assert push["icon"].endswith(f"/iconos/{grupo}.png")


def test_el_cuerpo_va_en_markdown_corto_arriba_y_con_los_dos_enlaces(rep, servidor):
    rep.emitir(ev(detalle_md="- **test-api**: pytest falló"))
    [push] = servidor.descifrados()
    fila = eventos.Libro(rep.raiz).por_clave("ci:demo:main:test")
    md = push["markdown"]
    assert md.splitlines()[0] == "falla «test» en main"
    assert "- **test-api**: pytest falló" in md
    assert "[Abrir en GitHub](https://github.com/demo/demo/actions/runs/1)" in md
    assert f"[Hablar con la secre](https://t.me/{BOT}?start=ev_{fila.short_id})" in md
    assert push["title"] == "CI rojo en demo (main)"
    assert push["id"] == bark.id_de("ci:demo:main:test")
    # Tocar abre la página del aviso: Bark no sabe abrir un aviso concreto.
    assert push["url"] == f"https://caja.ejemplo.ts.net:8469/a/{fila.short_id}"


def test_sin_fuente_tocar_tambien_abre_la_pagina(rep, servidor):
    rep.emitir(ev(url_externa=""))
    [push] = servidor.descifrados()
    fila = eventos.Libro(rep.raiz).por_clave("ci:demo:main:test")
    assert push["url"].endswith(f"/a/{fila.short_id}")
    assert "Abrir en" not in push["markdown"]


def test_un_correo_urgente_abre_su_pagina_y_lleva_los_dos_enlaces(rep, servidor):
    rep.emitir(ev(clave="correo:x", grupo="correo", urgencia="alta",
                  url_externa="https://mail.google.com/mail/u/0/#inbox/abc"))
    [push] = servidor.descifrados()
    assert "/a/" in push["url"]
    assert f"(https://t.me/{BOT}?start=ev_" in push["markdown"]
    assert "[Abrir en Gmail](https://mail.google.com/mail/u/0/#inbox/abc)" in push["markdown"]


def test_el_markdown_del_titulo_y_el_resumen_se_escapa(rep, servidor):
    rep.emitir(ev(url_externa="", resumen="pide *ya* el [informe]"))
    [push] = servidor.descifrados()
    assert push["markdown"].splitlines()[0] == r"pide \*ya\* el \[informe\]"


def test_el_contexto_no_sale_del_ubuntu(rep, servidor):
    rep.emitir(ev(contexto={"repo": "secreto-interno", "nota": "no-sale"}))
    assert "secreto-interno" not in json.dumps(servidor.descifrados())
    assert eventos.Libro(rep.raiz).por_clave("ci:demo:main:test").contexto["repo"] == "secreto-interno"


# --- repetidos, «×N» y borrado -------------------------------------------------------


def test_repetido_por_clave_edita_en_passive_con_xN(rep, servidor, reloj):
    rep.emitir(ev())
    reloj.instante += timedelta(minutes=20)
    assert rep.emitir(ev(resumen="falla otra vez")) == "editado"
    primero, segundo = servidor.descifrados()
    assert primero["id"] == segundo["id"]
    assert segundo["level"] == "passive" and segundo["title"].endswith("×2")


def test_repetido_por_parecido_edita_la_misma_notificacion(rep, servidor, reloj):
    rep.emitir(ev(clave="gmail:h1", titulo="falla CI / test en main #4127", resumen=""))
    reloj.instante += timedelta(minutes=15)
    assert rep.emitir(ev(clave="gmail:h2", titulo="falla CI / test en main #4128", resumen="")) == "editado"
    a, b = servidor.descifrados()
    assert a["id"] == b["id"] == bark.id_de("gmail:h1") and b["title"].endswith("×2")


def test_resuelto_borra_la_notificacion(rep, servidor):
    rep.emitir(ev())
    assert rep.emitir(ev(estado="resuelto")) == "borrado"
    assert servidor.recibidos[-1] == {"id": bark.id_de("ci:demo:main:test"), "delete": "1"}
    assert eventos.Libro(rep.raiz).por_clave("ci:demo:main:test").estado == "resuelto"


def test_resolver_lo_que_nunca_salio_no_manda_nada(rep, servidor):
    assert rep.emitir(ev(estado="resuelto")) == "nada"
    assert servidor.recibidos == []


# --- noche ----------------------------------------------------------------------------


@pytest.mark.parametrize("cambios, nivel", [
    ({"grupo": "t3"}, "passive"),
    ({"grupo": "agenda", "urgencia": "alta"}, "passive"),
    ({"grupo": "equnovo", "urgencia": "alta"}, "passive"),
    ({"grupo": "caja", "urgencia": "critica"}, "timeSensitive"),
    ({"grupo": "correo", "urgencia": "alta"}, "timeSensitive"),
    ({"grupo": "correo"}, "passive"),
    ({"grupo": "cuentas", "urgencia": "alta"}, "timeSensitive"),
    ({"grupo": "cuentas"}, "passive"),
])
def test_de_noche_todo_passive_salvo_lo_critico_y_lo_personal_urgente(rep, servidor, reloj,
                                                                        cambios, nivel):
    reloj.instante = NOCHE
    rep.emitir(ev(**{"clave": "x", **cambios}))
    assert servidor.descifrados()[0]["level"] == nivel


def test_un_login_que_nadie_esperaba_suena_de_noche(rep, servidor, reloj):
    reloj.instante = NOCHE
    rep.emitir(ev(clave="gmail:l1", grupo="correo", origen="correo", urgencia="normal",
                  titulo="nuevo inicio de sesión en tu cuenta de google desde linux", resumen=""))
    assert servidor.descifrados()[0]["level"] == "timeSensitive"


def test_un_login_esperado_no_sale(rep, servidor, reloj):
    Esperas(rep.raiz).abrir("google", reloj())
    assert rep.emitir(ev(clave="gmail:l1", grupo="correo", origen="correo",
                         titulo="nuevo inicio de sesión en tu cuenta de google", resumen="")) \
        == "login-esperado"
    assert servidor.recibidos == []


def test_un_login_de_cuentas_esperado_no_sale_y_uno_normal_no_despierta(rep, servidor, reloj):
    """«YA CUENTA:» es un login que hizo la persona: suena de día, no de noche. Solo
    «YA CUENTA ALERTA:» (urgencia alta) atraviesa la noche."""
    Esperas(rep.raiz).abrir("telnyx", reloj())
    assert rep.emitir(ev(clave="gmail:c1", grupo="cuentas", origen="correo", urgencia="normal",
                         titulo="nuevo inicio de sesión en telnyx", resumen="")) == "login-esperado"
    reloj.instante = NOCHE
    rep.emitir(ev(clave="gmail:c2", grupo="cuentas", origen="correo", urgencia="normal",
                  titulo="nuevo inicio de sesión en eightfold desde linux", resumen=""))
    assert servidor.descifrados()[0]["level"] == "passive"
    assert servidor.descifrados()[0]["subtitle"] == "Cuentas y seguridad"


# --- códigos ---------------------------------------------------------------------------

CODIGO = "el código de verificación de github es 88418944"


def _nada_en_disco(raiz, codigo="88418944"):
    for ruta in raiz.rglob("*"):
        if ruta.is_file():
            assert codigo.encode() not in ruta.read_bytes(), ruta


@pytest.mark.parametrize("texto", [
    "tu suscripción SEE123456 se renueva el lunes",
    "referencia ABC1234567 pendiente",
    "pedido ES12345678 enviado",
    "fichero informe_123456.pdf",
    "lote 123456ABC listo",
])
def test_sin_codigos_deja_las_referencias_alfanumericas(texto):
    assert avisos.sin_codigos(texto) == texto


@pytest.mark.parametrize("texto, codigo", [
    ("123456", "123456"),
    ("tu 12345678.", "12345678"),
    ("entra con (654321) ya", "654321"),
    ("G-123456 para google", "123456"),
    ("Código: 123456", "123456"),
    ("su código es 12345678", "12345678"),
    ("tu código SEE123456", "123456"),  # si habla de códigos, se tacha igual que antes
    ("pin 4821", "4821"),
])
def test_sin_codigos_tacha_los_codigos_de_verdad(texto, codigo):
    assert codigo not in avisos.sin_codigos(texto)
    assert "(código omitido)" in avisos.sin_codigos(texto)


@pytest.mark.parametrize("texto", [
    "El proceso 2252211 ha terminado.",
    "pid 176765 ha muerto",
    "PID: 4021830 sin memoria",
    "Nuevo aviso 123456 del Racó",
    "https://news.ycombinator.com/item?id=42123456",
    "Mira https://github.com/a/b/pull/1234567 cuando puedas",
])
def test_sin_codigos_deja_procesos_avisos_y_enlaces_sin_secretos(texto):
    """Falsos positivos reales de eventos.sqlite3 (revisión de Gemini,
    2026-12-07). Cerrado al fallo: solo se libera lo que se reconoce."""
    assert avisos.sin_codigos(texto) == texto


@pytest.mark.parametrize("texto, codigo", [
    ("https://x.com/verify?code=123456", "123456"),
    ("https://banco.es/ok?token=98765432&u=1", "98765432"),
    ("proceso 2252211, tu código es 654321", "654321"),   # habla de códigos: todo fuera
    ("clau d'accés 4821", "4821"),
    ("codi d'un sol ús: 4821", "4821"),
    ("passcode 4821", "4821"),
    ("one-time 4821", "4821"),
    ("clave de firma 4821", "4821"),
    ("token 4821", "4821"),
])
def test_sin_codigos_sigue_tapando_los_codigos_con_otras_palabras(texto, codigo):
    assert codigo not in avisos.sin_codigos(texto)


def test_un_codigo_sin_espera_va_a_bark_con_copy_ttl_y_sin_archivar(rep, servidor, tmp_path):
    estado = rep.emitir(ev(clave="gmail:c1", grupo="correo", origen="correo", titulo=CODIGO,
                           resumen="", url_externa="", copiar="88418944"))
    assert estado == "enviado"
    [push] = servidor.descifrados()
    assert push["copy"] == "88418944" and push["ttl"] == 900 and push["isArchive"] == "0"
    assert push["level"] == "active" and push["group"] == "correo"
    assert "88418944" not in json.dumps(servidor.recibidos)  # solo dentro del cifrado
    assert eventos.Libro(rep.raiz).por_clave("gmail:c1") is None
    _nada_en_disco(tmp_path)


def test_el_codigo_se_detecta_en_el_texto_aunque_no_venga_en_copiar(rep, servidor, tmp_path):
    rep.emitir(ev(clave="gmail:c1", grupo="correo", origen="correo", titulo=CODIGO, resumen=""))
    [push] = servidor.descifrados()
    assert push["copy"] == "88418944"
    _nada_en_disco(tmp_path)


def test_un_codigo_que_pidio_un_agente_no_se_manda(rep, servidor, reloj, tmp_path):
    Esperas(rep.raiz).abrir("github", reloj())
    assert rep.emitir(ev(clave="gmail:c1", grupo="correo", origen="correo", titulo=CODIGO,
                         resumen="", copiar="88418944")) == "recogido"
    assert servidor.recibidos == []
    _nada_en_disco(tmp_path)


def test_sin_clave_un_codigo_va_por_telegram_como_hoy_y_no_queda_en_ningun_sitio(
        tmp_path, servidor, reloj, canal, espejo):
    rep = repartidor(tmp_path, servidor, reloj, canal, espejo, clave="")
    assert rep.emitir(ev(clave="gmail:c1", grupo="correo", origen="correo", titulo=CODIGO,
                         resumen="", copiar="88418944")) == "telegram"
    [envio] = canal.envios
    assert "88418944" in envio["texto"] and envio["html"] is False
    assert servidor.recibidos == [] and espejo.notas == []
    _nada_en_disco(tmp_path)


# --- sin clave y Bark caído -------------------------------------------------------------


def test_sin_clave_lo_sensible_va_por_telegram_y_lo_demas_no_sale(tmp_path, servidor, reloj,
                                                                  canal, espejo):
    rep = repartidor(tmp_path, servidor, reloj, canal, espejo, clave="")
    assert rep.emitir(ev(clave="gmail:p1", grupo="correo", origen="correo", sensible=True,
                         titulo="laura te escribe")) == "telegram"
    assert rep.emitir(ev()) == "sin-clave"
    assert servidor.recibidos == [] and len(canal.envios) == 1
    # Lo que no salió queda apuntado para la secre.
    assert eventos.Libro(tmp_path).por_clave("ci:demo:main:test") is not None


def test_bark_caido_solo_lo_urgente_cae_a_telegram_y_lo_demas_se_reintenta(rep, servidor,
                                                                          canal, reloj):
    servidor.caido = True
    assert rep.emitir(ev(clave="agenda:1", grupo="agenda", urgencia="alta",
                         titulo="entrega de la práctica hoy a las 23:59")) == "telegram"
    assert rep.emitir(ev()) == "pendiente"
    assert [e["texto"].splitlines()[0] for e in canal.envios] == [
        "Entrega de la práctica hoy a las 23:59"]
    servidor.caido = False
    reloj.instante += timedelta(minutes=2)
    assert rep.reintentar() == 1
    [push] = servidor.descifrados()
    assert push["title"] == "CI rojo en demo (main)"
    assert rep.reintentar() == 0


# --- reglas -------------------------------------------------------------------------------


def test_las_reglas_silencian_bajan_y_suben(tmp_path, servidor, reloj, canal, espejo):
    reglas = [Regla("silenciar", palabras=("dependabot",)), Regla("bajar", grupo="t3"),
              Regla("subir", grupo="equnovo")]
    rep = repartidor(tmp_path, servidor, reloj, canal, espejo, reglas=reglas)
    assert rep.emitir(ev(titulo="dependabot: bump requests")) == "silenciado"
    rep.emitir(ev(clave="t3:1", grupo="t3", titulo="hilo terminado"))
    reloj.instante = NOCHE
    rep.emitir(ev(clave="eq:1", grupo="equnovo", titulo="ticket nuevo de un cliente"))
    niveles = [p["level"] for p in servidor.descifrados()]
    assert niveles == ["passive", "timeSensitive"]
    assert eventos.Libro(tmp_path).por_clave("ci:demo:main:test") is not None


def test_las_reglas_se_leen_del_fichero_de_la_caja(tmp_path, servidor, reloj, canal, espejo,
                                                  monkeypatch):
    ruta = tmp_path / "reglas.toml"
    ruta.write_text('[[regla]]\naccion = "silenciar"\ngrupo = "ci"\n', encoding="utf-8")
    monkeypatch.setenv("SECRETARIA_AVISOS_REGLAS", str(ruta))
    rep = Repartidor(tmp_path, reloj=reloj, bark=bark.Bark(bark.Config(servidor.url, CLAVE)),
                     telegram=canal, reflejo=espejo, bot=BOT)
    assert rep.emitir(ev()) == "silenciado"


# --- tarjetas `necesito`, buenos días y recordatorio ---------------------------------------


def necesito(clave="hilo:mcp:1") -> tarjetas.Tarjeta:
    return tarjetas.Tarjeta("necesito", clave, "migrar tests", ("Te pregunta: ¿A o B?",),
                            botones=((tarjetas.Boton("A", datos="s:responder:abc"),),),
                            estado="pregunta")


def test_una_tarjeta_necesito_sale_por_telegram_con_botones_y_una_linea_en_la_sesion(
        rep, canal, espejo, servidor):
    assert rep.tarjeta(necesito()) == "enviado"
    [envio] = canal.envios
    assert envio["html"] and envio["teclado"]["inline_keyboard"][0][0]["callback_data"] == "s:responder:abc"
    assert envio["silencioso"] is False
    assert len(espejo.notas) == 1 and "migrar tests" in espejo.notas[0]
    assert rep.tarjeta(necesito()) == "igual" and len(canal.envios) == 1
    assert servidor.recibidos == []


def test_una_necesito_sin_respuesta_en_20_minutos_se_recuerda_por_bark_una_vez(
        rep, canal, servidor, reloj):
    rep.tarjeta(necesito())
    reloj.instante += timedelta(minutes=19)
    assert rep.recordar() == 0
    reloj.instante += timedelta(minutes=2)
    assert rep.recordar() == 1 and rep.recordar() == 0
    [push] = servidor.descifrados()
    assert push["level"] == "timeSensitive" and push["group"] == "t3"
    assert push["url"] == f"https://t.me/{BOT}"
    # Resuelta la tarjeta, el recordatorio se borra.
    tarjetas.Libro(rep.raiz).resolver("hilo:mcp:1")
    rep.recordar()
    assert servidor.recibidos[-1] == {"id": push["id"], "delete": "1"}


def test_el_buenos_dias_es_corto_sin_de_anoche_y_queda_en_la_sesion(rep, canal, espejo, reloj):
    rep.tarjeta(necesito())
    reloj.instante = datetime(2026, 11, 24, 7, 0, tzinfo=timezone.utc)
    rep.buenos_dias("**Hoy:** 10:00 · BD\n**Plazos:** entrega de IA mañana")
    envio = canal.envios[-1]
    assert envio["texto"].startswith("Buenos días, martes 24")
    assert "BD" in envio["texto"] and "De anoche" not in envio["texto"]
    assert "1 cosa te espera" in envio["texto"]
    assert "entrega de IA" in espejo.notas[-1]


def test_un_buenos_dias_nuevo_borra_el_anterior(rep, canal, reloj):
    reloj.instante = datetime(2026, 11, 24, 7, 0, tzinfo=timezone.utc)
    rep.buenos_dias("**Hoy:** nada")
    primero = canal.envios[-1]["id"]
    reloj.instante += timedelta(days=1)
    rep.buenos_dias("**Hoy:** BD")
    assert canal.borrados == [primero]



def test_el_buenos_dias_v2_sale_en_burbujas_con_la_marca(rep, canal, espejo, reloj):
    """Buenos días v2 (2026-12-07): el modelo separa las burbujas con
    [[burbuja]]. La primera lleva la cabecera ☀️ y las demás salen solas,
    con pausa. El «✋» va al final. Sin marca, todo sigue en un mensaje."""
    pausas = []
    rep.dormir = pausas.append
    reloj.instante = datetime(2026, 12, 6, 8, 0, tzinfo=timezone.utc)
    rep.tarjeta(necesito())
    reloj.instante += timedelta(minutes=30)
    antes = len(canal.envios)
    rep.buenos_dias("Hoy lo único con hora es MML de 10 a 12.\n[[burbuja]]\n"
                    "Lo de Bending Spoons lleva 20 días vencido. ¿Lo borro?\n[[burbuja]]\n"
                    "Y de paso: te he hecho el plan de la semana. ¿Te lo meto en el calendario?")
    nuevos = canal.envios[antes:]
    assert len(nuevos) == 3 and len(pausas) == 2
    assert nuevos[0]["texto"].startswith("Buenos días, domingo 6")
    assert "MML de 10 a 12" in nuevos[0]["texto"] and "Bending" not in nuevos[0]["texto"]
    assert nuevos[1]["texto"].startswith("Lo de Bending Spoons")
    assert "[[burbuja]]" not in "".join(e["texto"] for e in nuevos)
    assert nuevos[2]["texto"].endswith("1 cosa te espera")
    assert "Bending Spoons" in espejo.notas[-1] and "[[burbuja]]" not in espejo.notas[-1]
    # Al día siguiente se borran las tres.
    reloj.instante += timedelta(days=1)
    rep.buenos_dias("**Hoy:** BD")
    assert sorted(canal.borrados) == sorted(e["id"] for e in nuevos)

def test_entre_burbujas_del_buenos_dias_sale_escribiendo(rep, canal, reloj):
    """Fase E: sin esto, en la pausa entre burbujas no se ve nada."""
    orden = []
    rep.dormir = lambda _s: orden.append("pausa")
    canal_enviar = canal.enviar

    def enviar(*a, **k):
        orden.append("mensaje")
        return canal_enviar(*a, **k)

    canal.enviar = enviar
    canal.escribiendo = lambda destino: orden.append("escribiendo")
    rep.buenos_dias("Hoy MML.\n[[burbuja]]\nY de paso, el plan.")
    assert orden == ["mensaje", "escribiendo", "pausa", "mensaje"]


def test_el_buenos_dias_cuenta_lo_que_hizo_de_noche_sin_avisar(rep, canal, reloj, tmp_path):
    """Fase E: la cita va al final, después de las burbujas, sin sonar, y se
    borra con ellas al día siguiente."""
    from lasecre import pasadas

    rep.dormir = lambda _s: None
    reloj.instante = datetime(2026, 12, 7, 7, 0, tzinfo=timezone.utc)
    for horas, cron in ((5, "correo-importante"), (3, "repaso-cruzado")):
        cuando = reloj.instante - timedelta(hours=horas)
        pasadas.apuntar(tmp_path, cron=cron, inicio=cuando, fin=cuando, pasos=["miro tu correo"],
                        fallos=0, resultado="callado", aviso=False)
    rep.buenos_dias("Hoy MML.\n[[burbuja]]\nY de paso, el plan.")
    mensajes = [e for e in canal.envios if e.get("texto")]
    cita = mensajes[-1]
    assert cita["texto"].startswith("<blockquote expandable>Esta noche he hecho 2 cosas")
    assert cita["html"] is True and cita["silencioso"] is True
    assert mensajes[-2]["texto"].startswith("Y de paso")
    reloj.instante += timedelta(days=1)
    rep.buenos_dias("Hoy BD.")
    assert cita["id"] in canal.borrados


def test_sin_pasadas_calladas_no_hay_cita(rep, canal, reloj):
    rep.dormir = lambda _s: None
    rep.buenos_dias("Hoy MML.")
    assert not any("sin avisarte" in e.get("texto", "") for e in canal.envios)


def test_el_buenos_dias_no_ensena_la_linea_siguiente(rep, canal, espejo, reloj):
    """El SOUL cierra a veces con «SIGUIENTE: A | B». En la conversación el
    plugin la quita, pero el buenos días no pasa por ahí: sin esto, la persona la
    vería tal cual (cata del buenos días, 2026-12-07)."""
    rep.dormir = lambda _s: None
    for texto in ("Hoy MML de 10 a 12.\n[[burbuja]]\n¿Te pongo el plan en el calendario?\n"
                  "SIGUIENTE: Ponlos en el calendario | Ajusta el plan",
                  "Hoy MML de 10 a 12. ¿Te pongo el plan?\nSIGUIENTE: Sí | No"):
        reloj.instante += timedelta(days=1)
        antes = len(canal.envios)
        rep.buenos_dias(texto)
        enviado = "".join(e["texto"] for e in canal.envios[antes:])
        assert "SIGUIENTE" not in enviado and "Ajusta el plan" not in enviado
        assert "MML de 10 a 12" in enviado
        assert "SIGUIENTE" not in espejo.notas[-1]


# --- nunca un código en state.db ------------------------------------------------------------


def test_un_codigo_nunca_llega_a_la_sesion(tmp_path, servidor, reloj, canal, espejo):
    """El arreglo de main (4311043): ningún código en claro llega a state.db.
    Ahora ni siquiera pasa por la sesión: Bark o la Bot API, sin espejo."""
    for clave in (CLAVE, ""):
        rep = repartidor(tmp_path, servidor, reloj, canal, espejo, clave=clave)
        rep.emitir(ev(clave=f"gmail:{clave[:3]}", grupo="correo", origen="correo", titulo=CODIGO,
                      resumen=""))
    assert all("88418944" not in nota for nota in espejo.notas)


def test_con_la_app_del_iphone_tocar_abre_la_app_en_el_aviso(rep, servidor, tmp_path, monkeypatch):
    ajustes = tmp_path / "avisos.toml"
    ajustes.write_text('app_iphone = "secreavisos"\n', encoding="utf-8")
    monkeypatch.setenv("SECRETARIA_AVISOS_TOML", str(ajustes))
    rep.emitir(ev())
    [push] = servidor.descifrados()
    fila = eventos.Libro(rep.raiz).por_clave("ci:demo:main:test")
    assert push["url"] == f"secreavisos://a/{fila.short_id}"
    assert "[Abrir en GitHub](https://github.com/demo/demo/actions/runs/1)" in push["markdown"]


def test_un_esquema_raro_de_app_no_se_usa(tmp_path):
    ajustes = tmp_path / "avisos.toml"
    ajustes.write_text('app_iphone = "javascript:alert(1)//"\n', encoding="utf-8")
    assert Ajustes.leer(ajustes).app_iphone == ""


# --- canal por grupo (plan-avisos-app, contrato-apns) -------------------------------------


def test_ajustes_sin_canal_es_bark_como_siempre(tmp_path):
    ruta = tmp_path / "avisos.toml"
    ruta.write_text('chat = "1"\n')
    ajustes = Ajustes.leer(ruta)
    assert (ajustes.canal, ajustes.canales, ajustes.agrupar) == ("bark", (), "todo")
    assert not ajustes.usa_app and not Ajustes().usa_app


def test_ajustes_lee_canal_canales_y_agrupar(tmp_path):
    ruta = tmp_path / "avisos.toml"
    ruta.write_text('canal = "ambos"\nagrupar = "grupo"\n[canales]\ncaja = "app"\nci = "bark"\n')
    ajustes = Ajustes.leer(ruta)
    assert ajustes.canal == "ambos" and ajustes.agrupar == "grupo"
    assert dict(ajustes.canales) == {"caja": "app", "ci": "bark"} and ajustes.usa_app


def test_ajustes_un_canal_viejo_o_raro_vale_bark(tmp_path):
    ruta = tmp_path / "avisos.toml"
    ruta.write_text('canal = "temas"\nagrupar = 3\n[canales]\nci = "app"\nnoexiste = "app"\n'
                    'caja = "paloma"\n')
    ajustes = Ajustes.leer(ruta)
    assert ajustes.canal == "bark" and ajustes.agrupar == "todo"
    assert dict(ajustes.canales) == {"ci": "app"}
    ruta.write_text('canal = ["app"]\ncanales = "app"\n')
    assert not Ajustes.leer(ruta).usa_app


def test_el_push_lleva_el_short_id_del_aviso(rep, servidor):
    assert rep.emitir(ev()) == "enviado"
    fila = rep.libro.por_clave("ci:demo:main:test")
    assert servidor.descifrados()[-1]["aviso"] == fila.short_id


def test_resolver_lo_cierra_en_local_y_lo_borra_de_bark(rep, servidor):
    rep.emitir(ev())
    fila = rep.libro.por_clave("ci:demo:main:test")
    assert rep.resolver(fila.short_id) == "borrado"
    assert servidor.recibidos[-1] == {"id": bark.id_de("ci:demo:main:test"), "delete": "1"}
    assert rep.libro.buscar(fila.short_id).estado == "resuelto"
    assert rep.resolver(fila.short_id) == "ya-resuelto"
    assert rep.resolver("zzzzzzzz") is None


def test_saludo_naru_persiste_una_vez_y_telegram_respalda(rep, canal, monkeypatch):
    from lasecre import apns, chat_app

    monkeypatch.setattr(apns, "activo_naru", lambda raiz: True)
    monkeypatch.setattr(apns, "avisar_naru", lambda *a, **k: True)
    texto = "Hoy MML.\n[[burbuja]]\nY de paso, el plan."
    assert rep.buenos_dias(texto).startswith("saludo-")
    assert not canal.envios
    monkeypatch.setattr(apns, "avisar_naru", lambda *a, **k: False)
    rep.dormir = lambda _: None
    rep.buenos_dias(texto)
    assert len(canal.envios) == 2
    eventos = chat_app.DiarioChat(rep.raiz).desde(0)
    assert [e["texto"] for e in eventos] == ["Hoy MML.\n\nY de paso, el plan."]
