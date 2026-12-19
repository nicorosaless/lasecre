"""Higiene del libro de eventos: muestras fuera, caducidad, «Resuelto:» y telemetría."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from lasecre import eventos
from lasecre.eventos import Evento, Libro

AHORA = datetime(2026, 12, 7, 16, 0, tzinfo=timezone.utc)


def ev(clave: str, grupo: str = "caja", titulo: str = "algo", **resto) -> Evento:
    return Evento.desde_dict({"clave": clave, "origen": resto.pop("origen", grupo), "grupo": grupo,
                              "titulo": titulo, **resto})


def apunta(libro: Libro, evento: Evento, hace: timedelta = timedelta(0)):
    fila, _ = libro.registrar(evento, AHORA - hace)
    return fila


# --- muestras y pruebas ----------------------------------------------------------


@pytest.mark.parametrize("clave, titulo", [
    ("muestra:caja:disco", "Disco de datos al 91 %"),
    ("prueba:pagina-aviso", "Prueba: toca para abrir la página del aviso"),
    ("aviso:caja:prueba: los avisos de la caja ya llevan icono", "x"),
    ("aviso:caja:prueba-los-avisos-de-la-caja-ya-llevan-icono",
     "Prueba: los avisos de la caja ya llevan icono"),
    ("t3:hilo-prueba", "arreglar duplicados"),
    ("ci:demo:muestra:CI", "CI rojo"),
    ("aviso:t3:algo", "Muestra: así se ve un hilo"),
])
def test_detecta_muestras_y_pruebas(clave, titulo):
    assert eventos.es_evento_de_prueba(clave, titulo)


@pytest.mark.parametrize("clave, titulo", [
    ("aviso:estudio:prueba-en-frio-de-gaussiana", "Prueba en frío de gaussiana"),
    ("aviso:estudio:pruebas-unitarias-de-la-p3", "Pruebas unitarias de la P3"),
    ("aviso:acme:pruebas-acme", "Pruebas Acme"),
    ("aviso:upc:examen-de-prueba-de-ml", "Examen de prueba de ML"),
    ("gmail:1a2152ecce5e5d06", "prueba gratuita de Vercel: caduca el 9 dic"),
    ("ci:marta/proyecto:main:Vercel Production Deploy", "proyecto: rojo en main"),
    ("aviso:caja:comprueba-el-disco", "Comprueba el disco"),
])
def test_no_confunde_titulos_reales_con_pruebas(clave, titulo):
    assert not eventos.es_evento_de_prueba(clave, titulo)


def test_el_libro_de_produccion_no_guarda_pruebas(tmp_path):
    libro = Libro(tmp_path, permitir_pruebas=False)
    assert libro.registrar(ev("prueba:enlace-t3", "t3", "Prueba del enlace a T3"), AHORA) == (None, None)
    assert libro.registrar(ev("aviso:caja:x", titulo="Prueba: icono"), AHORA) == (None, None)
    fila, _ = libro.registrar(ev("aviso:caja:y", titulo="Prueba en frío de gaussiana"), AHORA)
    assert fila is not None
    assert [f.clave for f in libro.recientes(10)] == ["aviso:caja:y"]


def test_un_libro_de_pruebas_si_las_guarda(tmp_path):
    fila, _ = Libro(tmp_path).registrar(ev("prueba:x", titulo="Prueba"), AHORA)
    assert fila is not None


def test_el_libro_de_produccion_es_el_de_la_raiz_real(tmp_path, monkeypatch):
    monkeypatch.setattr(eventos, "_raiz_real", lambda: tmp_path)
    monkeypatch.delenv("SECRE_PERMITIR_PRUEBAS", raising=False)
    assert Libro(tmp_path).permitir_pruebas is False
    assert Libro(tmp_path / "otra").permitir_pruebas is True
    monkeypatch.setenv("SECRE_PERMITIR_PRUEBAS", "1")
    assert Libro(tmp_path).permitir_pruebas is True


# --- «Resuelto: …» -----------------------------------------------------------------


@pytest.mark.parametrize("titulo, tema", [
    ("Resuelto: Telegram de la secre.", "Telegram de la secre"),
    ("resuelto: disco de /home.", "disco de /home"),
    ("✅ Resuelto: MCP whatsapp", "MCP whatsapp"),
    ("RESUELTA: la voz", "la voz"),
])
def test_es_resolucion(titulo, tema):
    assert eventos.es_resolucion(titulo) == tema


@pytest.mark.parametrize("titulo", ["Telegram de la secre caído", "Resuelto", "Lo he resuelto: x",
                                    "Resuelto:   ", ""])
def test_no_es_resolucion(titulo):
    assert eventos.es_resolucion(titulo) is None


@pytest.mark.parametrize("tema, titulo", [
    ("Telegram de la secre", "El gateway de la secre no está conectado a Telegram (connecting)"),
    ("disco de /home", "/home está al 90 %: libera espacio (ncdu /home)."),
    ("MCP whatsapp", "El MCP whatsapp de la secre no responde (1× en 15 min)"),
    ("secretaria-upc-voz.service", "secretaria-upc-voz.service está caída: mira journalctl"),
])
def test_resuelve_el_fallo_que_nombra(tema, titulo):
    assert eventos.resuelve(tema, titulo)


@pytest.mark.parametrize("tema, titulo", [
    ("Telegram de la secre", "/home está al 90 %: libera espacio"),
    ("MCP whatsapp", "El MCP github de la secre no responde"),
    ("disco de /home", "memguard mató x"),
    ("de la", "El gateway de la secre no está conectado a Telegram"),
])
def test_no_resuelve_lo_que_no_nombra(tema, titulo):
    assert not eventos.resuelve(tema, titulo)


def test_lo_que_resuelve_un_aviso_es_lo_abierto_del_mismo_grupo_y_origen(tmp_path):
    libro = Libro(tmp_path)
    apunta(libro, ev("aviso:caja:gateway", titulo="El gateway de la secre no está conectado a "
                     "Telegram (connecting)"), timedelta(minutes=5))
    apunta(libro, ev("aviso:otro:gateway", titulo="Telegram de la secre caído", origen="otro"))
    apunta(libro, ev("aviso:caja:disco", titulo="/home está al 90 %: libera espacio"))
    apunta(libro, ev("ci:x", "ci", "Telegram de la secre roto", origen="caja"))
    resolucion = ev("aviso:caja:resuelto-telegram", titulo="Resuelto: Telegram de la secre.")
    assert [f.clave for f in libro.lo_que_resuelve(resolucion)] == ["aviso:caja:gateway"]


def test_un_resuelto_por_aviso_no_cuenta_otro_resuelto_abierto(tmp_path):
    libro = Libro(tmp_path)
    apunta(libro, ev("aviso:caja:resuelto-telegram-de-la-secre", titulo="Resuelto: Telegram de la secre."))
    resolucion = ev("aviso:caja:resuelto-telegram-de-la-secre-2", titulo="Resuelto: Telegram de la secre")
    assert libro.lo_que_resuelve(resolucion) == []


# --- telemetría rutinaria de la caja -----------------------------------------------


@pytest.mark.parametrize("grupo, titulo", [
    ("caja", "limpieza"),
    ("caja", "mysql-test 1 reiniciado por memoria"),
    ("caja", "mysql-test 1 creció a 5.2 GiB"),
    ("caja", "memguard mató helium-agent"),
    ("caja", "secre: ssh reparado"),
    ("caja", "secre: 🔧 tailscaled.service estaba caído; lo reinicié y ya está activo."),
    ("equnovo", "Acme 3bde6de desplegado (smoke verde)"),
    ("equnovo", "ci-watch@acme falló"),
])
def test_telemetria_rutinaria(grupo, titulo):
    assert eventos.es_telemetria_rutinaria({"grupo": grupo, "titulo": titulo, "urgencia": "normal"})


@pytest.mark.parametrize("grupo, titulo, urgencia", [
    ("caja", "/home está al 90 %: libera espacio (ncdu /home).", "normal"),
    ("caja", "Disco de datos al 86 %", "baja"),
    ("caja", "El gateway de la secre no está conectado a Telegram (connecting)", "alta"),
    ("caja", "El gateway de la secre no está conectado a Telegram", "normal"),
    ("caja", "secretaria-upc-voz.service está caída: mira journalctl --user -u…", "normal"),
    ("caja", "secretaria-upc-voz.service está en bucle (7 reinicios en 5 min): la paro", "normal"),
    ("caja", "limpieza falló: error crítico en el servicio", "normal"),
    ("caja", "memguard mató x", "critica"),
    ("equnovo", "ci-watch@acme falló: tu PR #42 está roto", "normal"),
    ("correo", "limpieza de primavera: plazo el viernes", "normal"),
    ("caja", "El MCP whatsapp de la secre no responde (1× en 15 min)", "normal"),
])
def test_no_silencia_fallos_reales(grupo, titulo, urgencia):
    assert not eventos.es_telemetria_rutinaria({"grupo": grupo, "titulo": titulo, "urgencia": urgencia})


def test_la_telemetria_se_lee_de_un_evento_o_de_una_fila(tmp_path):
    evento = ev("aviso:caja:limpieza", titulo="limpieza")
    assert eventos.es_telemetria_rutinaria(evento)
    assert eventos.es_telemetria_rutinaria(apunta(Libro(tmp_path), evento))
    assert eventos.es_telemetria_rutinaria({"grupo": "caja", "titulo": "lo que sea",
                                            "contexto": {"telemetria": True}})


def test_como_telemetria_la_deja_pasiva_y_marcada():
    evento = eventos.como_telemetria(ev("aviso:caja:limpieza", titulo="limpieza", contexto={"n": 1}))
    assert evento.urgencia == "baja" and evento.contexto == {"n": 1, "telemetria": True}


# --- caducidad ------------------------------------------------------------------------


def test_caduca_correo_y_agenda_viejos_sin_plazo(tmp_path):
    libro = Libro(tmp_path)
    apunta(libro, ev("gmail:viejo", "correo", "revisa el plan de redes"), timedelta(days=8))
    apunta(libro, ev("gmail:nuevo", "correo", "revisa el plan de redes nuevo"), timedelta(days=6))
    apunta(libro, ev("cron:entrevista", "agenda", "Prepara la entrevista"), timedelta(days=9))
    hecho = libro.caducar_antiguos(AHORA)
    assert hecho["caducados"] == 2 and sorted(hecho["claves"]) == ["cron:entrevista", "gmail:viejo"]
    assert hecho["por_motivo"] == {"viejo": 2}
    assert [f.clave for f in libro.recientes(10)] == ["gmail:nuevo"]
    fila = libro.por_clave("gmail:viejo")
    assert fila.estado == "resuelto" and fila.caducado
    assert fila.contexto["cierre"] == "caducado" and fila.contexto["caducado"] == "viejo"


def test_nunca_caduca_lo_que_tiene_plazo_futuro(tmp_path):
    libro = Libro(tmp_path)
    plazo = {"vence": (AHORA + timedelta(days=3)).isoformat(), "plazo_confirmado": True,
             "texto": "el 10 dic", "fuente": {"fuente": "correo"}}
    apunta(libro, ev("gmail:entrega", "correo", "entrega la P3", contexto={"plazo": plazo}),
           timedelta(days=20))
    apunta(libro, ev("aviso:caja:limpieza", titulo="limpieza", urgencia="baja",
                     contexto={"vence": (AHORA + timedelta(days=1)).isoformat()}), timedelta(days=5))
    assert libro.caducar_antiguos(AHORA)["caducados"] == 0


def test_un_plazo_pasado_no_protege(tmp_path):
    libro = Libro(tmp_path)
    plazo = {"vence": (AHORA - timedelta(days=1)).isoformat(), "plazo_confirmado": True}
    apunta(libro, ev("gmail:entrega", "correo", "entrega la P3", contexto={"plazo": plazo}),
           timedelta(days=8))
    assert libro.caducar_antiguos(AHORA)["claves"] == ["gmail:entrega"]


def test_caduca_lo_pasivo_a_las_72_h_y_lo_informativo_a_las_24(tmp_path):
    libro = Libro(tmp_path)
    apunta(libro, ev("aviso:caja:mysql", titulo="mysql-test 1 reiniciado", urgencia="baja"),
           timedelta(hours=73))
    apunta(libro, ev("aviso:caja:memguard", titulo="memguard mató helium-agent", urgencia="baja"),
           timedelta(hours=70))
    apunta(libro, ev("aviso:caja:tele", titulo="algo raro", contexto={"telemetria": True}),
           timedelta(hours=73))
    apunta(libro, ev("cron:eventos-semana", "equnovo", "Tu selección",
                     contexto={"informativo": True}), timedelta(hours=25))
    apunta(libro, ev("cron:estudio-semana", "agenda", "Plan de estudio de la semana",
                     contexto={"informativo": True}), timedelta(hours=20))
    hecho = libro.caducar_antiguos(AHORA)
    assert sorted(hecho["claves"]) == ["aviso:caja:mysql", "aviso:caja:tele", "cron:eventos-semana"]
    assert hecho["por_motivo"] == {"pasivo": 2, "informativo": 1}


def test_caduca_los_ci_de_correo_a_los_7_dias_y_no_los_de_actions(tmp_path):
    libro = Libro(tmp_path)
    apunta(libro, ev("gmail:1a2152ecce5e5d06", "ci", "revoca Cal.com"), timedelta(days=8))
    apunta(libro, ev("gmail:1a2434c6b613226c", "ci", "consumo de vercel"), timedelta(days=2))
    apunta(libro, ev("ci:kora:main:Deploy", "ci", "kora en rojo"), timedelta(days=8))
    assert libro.caducar_antiguos(AHORA)["claves"] == ["gmail:1a2152ecce5e5d06"]


def test_no_caduca_lo_normal_de_caja_ni_ci_de_actions(tmp_path):
    libro = Libro(tmp_path)
    apunta(libro, ev("aviso:caja:disco", titulo="/home está al 90 %"), timedelta(days=30))
    assert libro.caducar_antiguos(AHORA)["caducados"] == 0


def test_caducar_es_idempotente_y_respeta_los_parametros(tmp_path):
    libro = Libro(tmp_path)
    apunta(libro, ev("gmail:a", "correo", "a"), timedelta(days=4))
    assert libro.caducar_antiguos(AHORA)["caducados"] == 0
    assert libro.caducar_antiguos(AHORA, dias_fresco=3)["caducados"] == 1
    assert libro.caducar_antiguos(AHORA, dias_fresco=3)["caducados"] == 0


def test_un_caducado_que_vuelve_se_reabre(tmp_path):
    libro = Libro(tmp_path)
    apunta(libro, ev("gmail:a", "correo", "revisa a"), timedelta(days=8))
    libro.caducar_antiguos(AHORA)
    fila = apunta(libro, ev("gmail:a", "correo", "revisa a otra vez"))
    assert fila.estado == "abierto" and fila.veces == 1


# --- resolver por hilo de Gmail ----------------------------------------------------------


def test_resolver_por_hilo(tmp_path):
    libro = Libro(tmp_path)
    apunta(libro, ev("gmail:1a22beddd4c680ea", "correo", "nat propone cambiar el orden"))
    apunta(libro, ev("lazo:6", "agenda", "Sin respuesta: Cambridge",
                     contexto={"gmail_hilo": "1a23c2c98a9ea845"}))
    apunta(libro, ev("gmail:otro", "correo", "otro hilo"))
    assert libro.resolver_por_hilo("1a22beddd4c680ea", ahora=AHORA) == 1
    assert libro.resolver_por_hilo("1a23c2c98a9ea845", motivo="archivado", ahora=AHORA) == 1
    assert libro.resolver_por_hilo("1a23c2c98a9ea845", ahora=AHORA) == 0
    assert libro.resolver_por_hilo("", ahora=AHORA) == 0
    assert libro.por_clave("gmail:1a22beddd4c680ea").contexto["cierre"] == "respondido"
    assert libro.por_clave("lazo:6").contexto["cierre"] == "archivado"
    assert [f.clave for f in libro.recientes(10)] == ["gmail:otro"]


# --- el plan de limpieza (lo que usa scripts/secre-limpiar-eventos.py) -------------------


def test_plan_de_limpieza_completo(tmp_path):
    libro = Libro(tmp_path)
    apunta(libro, ev("muestra:caja:disco", titulo="Disco al 91 %"), timedelta(days=12))
    apunta(libro, ev("aviso:caja:gateway", titulo="El gateway de la secre no está conectado a "
                     "Telegram (connecting)", urgencia="alta"), timedelta(days=2, minutes=5))
    apunta(libro, ev("aviso:caja:resuelto-telegram", titulo="Resuelto: Telegram de la secre.",
                     urgencia="baja"), timedelta(days=2))
    apunta(libro, ev("aviso:caja:resuelto-mcp", titulo="Resuelto: MCP github.", urgencia="baja"))
    apunta(libro, ev("aviso:caja:limpieza", titulo="limpieza", urgencia="baja"))
    apunta(libro, ev("aviso:caja:disco", titulo="/home está al 90 %: libera espacio"))
    apunta(libro, ev("gmail:1a2152ecce5e5d06", "ci", "revoca Cal.com"), timedelta(days=9))
    plan = libro.plan_limpieza(AHORA)
    motivos = {fila.clave: motivo for fila, motivo in plan}
    assert motivos == {
        "muestra:caja:disco": "muestra",
        "aviso:caja:gateway": "resuelto-por-aviso",
        "aviso:caja:resuelto-telegram": "resuelto-huerfano",
        "aviso:caja:resuelto-mcp": "resuelto-huerfano",
        "aviso:caja:limpieza": "telemetria",
        "gmail:1a2152ecce5e5d06": "ci-correo",
    }
    assert libro.aplicar_cierres(plan, AHORA) == 6
    assert libro.plan_limpieza(AHORA) == []
    assert [f.clave for f in libro.recientes(10)] == ["aviso:caja:disco"]
