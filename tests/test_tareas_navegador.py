"""`lasecre.tareas_navegador`: la tarea del navegador que ve la app, sus pasos,
su fotograma en memoria y cómo se para (contrato-navegador §2, §3 y §6, fases 2 y 3)."""
from __future__ import annotations

import base64

import pytest

from lasecre import tareas_navegador as tn
from lasecre.tareas_navegador import Fotogramas, TareasNavegador, es_sensible, navegador_de

JPEG = b"\xff\xd8\xff\xe0" + b"x" * 100


class Reloj:
    def __init__(self, t: float = 1_765_000_000.0) -> None:
        self.t = t

    def __call__(self) -> float:
        return self.t


def _registro(**extra):
    eventos: list[tuple[str, dict]] = []
    reloj = Reloj()
    registro = TareasNavegador(publicar=lambda tipo, datos: eventos.append((tipo, datos)),
                               reloj=reloj, **extra)
    return registro, eventos, reloj


# --- qué herramienta es del navegador ------------------------------------------------


@pytest.mark.parametrize("nombre,args,esperado", [
    ("mcp__secretaria__navegar_raco", {"url": "https://raco.fib.upc.edu/"}, "secre"),
    ("mcp__secretaria__web_abrir", {"url": "https://atenea.upc.edu/my"}, "secre"),
    ("mcp__secretaria__web_abrir", {"url": "https://github.com/"}, "helium"),
    ("mcp__secretaria__web_abrir", {"url": "https://x.org", "perfil": "upc"}, "secre"),
    ("mcp__secretaria__web_pulsar", {"ref": 3}, ""),  # sigue en el de la tarea
    ("mcp__cua__click", {"x": 1, "y": 2}, "escritorio"),
    ("mcp__secretaria__escritorio_tomar", {}, "escritorio"),
    ("mcp__cua__list_windows", {}, None),  # solo mira: no es un paso
    ("web_search", {"query": "hola"}, None),  # la búsqueda de Hermes no abre navegador
    ("mcp__secretaria__correo_buscar", {"consulta": "x"}, None),
])
def test_navegador_de(nombre, args, esperado):
    assert navegador_de(nombre, args) == esperado


# --- tarea y pasos --------------------------------------------------------------------


def test_un_turno_sin_navegador_no_emite_nada():
    registro, eventos, _ = _registro()
    registro.abrir_turno("t1", "¿Qué tengo mañana?")
    registro.empezar_paso("t1", "mcp__secretaria__correo_buscar", {"consulta": "x"})
    registro.acabar_paso("t1", "mcp__secretaria__correo_buscar", ok=True)
    registro.cerrar_turno("t1", interrumpido=False)
    assert eventos == []


def test_el_primer_paso_web_crea_la_tarea_y_emite_tarea_y_paso():
    registro, eventos, _ = _registro()
    registro.abrir_turno("t1", "Mira si hay notas nuevas en el Racó")
    registro.empezar_paso("t1", "mcp__secretaria__navegar_raco",
                          {"url": "https://raco.fib.upc.edu/avisos?token=abc"})
    tipos = [t for t, _ in eventos]
    assert tipos == ["tarea", "paso"]
    tarea, paso = eventos[0][1], eventos[1][1]
    assert tarea["estado"] == "trabajando" and tarea["control"] == "naru"
    assert tarea["navegador"] == "secre" and tarea["sitio"] == "raco.fib.upc.edu"
    assert tarea["titulo"] == "Mira si hay notas nuevas en el Racó"
    assert tarea["capacidades"] == {"ver_en_directo": False, "tomar_control": False}
    assert tarea["necesidad"] is None and tarea["cola"] is None and tarea["plazo"] is None
    assert paso["tarea_id"] == tarea["id"] and paso["n"] == 1
    assert paso["resultado"] is None and paso["agente"] == "naru"
    assert paso["frase"] and "token" not in paso["frase"]
    assert tarea["paso_actual"] == paso


def test_acabar_paso_y_cerrar_turno():
    registro, eventos, reloj = _registro()
    registro.abrir_turno("t1", "Entra en GitHub")
    registro.empezar_paso("t1", "mcp__secretaria__web_abrir", {"url": "https://github.com/x"})
    reloj.t += 3
    registro.acabar_paso("t1", "mcp__secretaria__web_abrir", ok=False)
    tipo, paso = eventos[-1]
    assert tipo == "paso" and paso["resultado"] == "error" and paso["segundos"] == 3
    registro.empezar_paso("t1", "mcp__secretaria__web_pulsar", {"ref": 2})
    assert eventos[-1][1]["n"] == 2 and eventos[-1][1]["sitio"] == "github.com"
    registro.cerrar_turno("t1", interrumpido=False)
    tipo, tarea = eventos[-1]
    assert tipo == "tarea" and tarea["estado"] == "hecha" and tarea["paso_actual"]["n"] == 2
    assert registro.activa() is None


def test_un_solo_navegador_a_la_vez_un_turno_nuevo_cierra_la_tarea_vieja():
    registro, eventos, _ = _registro()
    registro.abrir_turno("t1", "uno")
    registro.empezar_paso("t1", "mcp__secretaria__web_abrir", {"url": "https://a.org"})
    registro.abrir_turno("t2", "dos")
    registro.empezar_paso("t2", "mcp__secretaria__web_abrir", {"url": "https://b.org"})
    tareas = [d for t, d in eventos if t == "tarea"]
    assert [t["estado"] for t in tareas] == ["trabajando", "hecha", "trabajando"]
    assert tareas[0]["id"] != tareas[2]["id"]


def test_parar_deja_la_tarea_parada_y_el_cierre_interrumpido_no_la_pisa():
    registro, eventos, _ = _registro()
    registro.abrir_turno("t1", "Entrega la práctica")
    registro.empezar_paso("t1", "mcp__secretaria__web_abrir", {"url": "https://atenea.upc.edu"})
    tarea_id = registro.activa()["id"]
    assert registro.parar() == tarea_id
    assert eventos[-1][0] == "tarea" and eventos[-1][1]["estado"] == "parada"
    n = len(eventos)
    registro.cerrar_turno("t1", interrumpido=True)
    registro.acabar_paso("t1", "mcp__secretaria__web_abrir", ok=False)
    assert len(eventos) == n  # nada más de una tarea parada
    assert registro.parar() is None


def test_un_corte_sin_parar_es_fallida_con_motivo():
    registro, eventos, _ = _registro()
    registro.abrir_turno("t1", "x")
    registro.empezar_paso("t1", "mcp__cua__click", {"x": 1, "y": 1})
    registro.cerrar_turno("t1", interrumpido=True)
    tarea = eventos[-1][1]
    assert tarea["estado"] == "fallida" and tarea["motivo"]
    assert tarea["navegador"] == "escritorio"


def test_el_titulo_no_lleva_codigos_ni_es_largo():
    registro, eventos, _ = _registro()
    registro.abrir_turno("t1", "Entra con el código 482913 en " + "x" * 300)
    registro.empezar_paso("t1", "mcp__secretaria__web_abrir", {"url": "https://a.org"})
    titulo = eventos[0][1]["titulo"]
    assert "482913" not in titulo and len(titulo) <= 80


def test_tras_un_paso_web_se_pide_el_fotograma_y_no_en_el_escritorio():
    pedidas = []
    registro, eventos, _ = _registro(capturar=lambda nav: pedidas.append(nav) or None,
                                     lanzar=lambda f: f())
    registro.abrir_turno("t1", "x")
    registro.empezar_paso("t1", "mcp__secretaria__web_abrir", {"url": "https://a.org"})
    registro.acabar_paso("t1", "mcp__secretaria__web_abrir", ok=True)
    registro.empezar_paso("t1", "mcp__cua__click", {})
    registro.acabar_paso("t1", "mcp__cua__click", ok=True)
    assert pedidas == ["helium"]


def test_el_fotograma_va_al_puente_con_su_jpeg_y_la_sensible_sin_el():
    capturas = iter([
        {"url": "https://a.org/", "titulo": "A", "cargada": True, "jpeg": base64.b64encode(JPEG).decode(),
         "ancho": 640, "alto": 400},
        {"url": "https://a.org/login", "titulo": "Entrar", "cargada": True, "password": True,
         "sensible": True},
    ])
    registro, eventos, _ = _registro(capturar=lambda nav: next(capturas), lanzar=lambda f: f())
    registro.abrir_turno("t1", "x")
    for _ in range(2):
        registro.empezar_paso("t1", "mcp__secretaria__web_abrir", {"url": "https://a.org"})
        registro.acabar_paso("t1", "mcp__secretaria__web_abrir", ok=True)
    fotos = [d for t, d in eventos if t == "fotograma"]
    assert fotos[0]["sensible"] is False and fotos[0]["jpeg"] == base64.b64encode(JPEG).decode()
    assert fotos[0]["ancho"] == 640 and fotos[0]["tarea_id"] == registro.activa()["id"]
    assert fotos[1]["sensible"] is True and "jpeg" not in fotos[1]


# --- sensible ---------------------------------------------------------------------------


@pytest.mark.parametrize("senal,url,esperado", [
    ({"cargada": True}, "https://github.com/x", False),
    ({"cargada": False}, "https://github.com/x", True),  # navegación en curso
    (None, "https://github.com/x", True),  # sin DOM comprobado
    ({"cargada": True, "password": True}, "https://github.com/x", True),
    ({"cargada": True, "otp": True}, "https://github.com/x", True),
    ({"cargada": True, "qr": True}, "https://github.com/x", True),
    ({"cargada": True}, "https://www.bbva.es/cuentas", True),  # banco
    ({"cargada": True}, "https://github.com/settings/security", True),
    ({"cargada": True, "titulo": "Iniciar sesión"}, "https://github.com/x", True),
])
def test_es_sensible(senal, url, esperado):
    if senal is not None and "titulo" not in senal:
        senal = {**senal, "titulo": "Una página"}
    assert es_sensible(senal, url) is esperado


# --- fotogramas en memoria --------------------------------------------------------------


def test_el_fotograma_se_sirve_una_vez_puesto_y_caduca_a_los_60_s():
    reloj = Reloj(100.0)
    fotos = Fotogramas(reloj=reloj)
    evento = fotos.poner({"tarea_id": "nav-1", "jpeg": base64.b64encode(JPEG).decode(),
                          "ancho": 640, "alto": 400, "sensible": False,
                          "tomado": "2026-12-11T10:00:00+00:00"})
    assert "jpeg" not in evento and evento["url"].startswith("/api/tareas/nav-1/fotograma?f=")
    assert evento["cursor"] is None and evento["id"]
    assert fotos.leer("nav-1", evento["id"]) == JPEG
    assert fotos.leer("nav-1", "otro") is None
    assert fotos.leer("nav-1", "ñandú") is None  # un id raro no revienta la comparación
    reloj.t += tn.CADUCA_FOTOGRAMA_S + 0.1
    assert fotos.leer("nav-1", evento["id"]) is None


def test_un_fotograma_sensible_no_guarda_nada_y_sale_sin_url():
    fotos = Fotogramas(reloj=Reloj())
    evento = fotos.poner({"tarea_id": "nav-1", "jpeg": base64.b64encode(JPEG).decode(),
                          "sensible": True, "tomado": "2026-12-11T10:00:00+00:00"})
    assert evento["url"] is None and evento["sensible"] is True
    assert fotos.leer("nav-1", evento["id"]) is None


def test_el_fotograma_nuevo_sustituye_al_viejo():
    fotos = Fotogramas(reloj=Reloj())
    viejo = fotos.poner({"tarea_id": "nav-1", "jpeg": base64.b64encode(JPEG).decode(),
                         "sensible": False, "tomado": "t"})
    nuevo = fotos.poner({"tarea_id": "nav-1", "jpeg": base64.b64encode(JPEG + b"2").decode(),
                         "sensible": False, "tomado": "t"})
    assert fotos.leer("nav-1", viejo["id"]) is None
    assert fotos.leer("nav-1", nuevo["id"]) == JPEG + b"2"


@pytest.mark.parametrize("datos", [
    {"tarea_id": "../x", "jpeg": "", "sensible": False},
    {"tarea_id": "nav-1", "jpeg": "no es base64!!", "sensible": False},
    {"tarea_id": "nav-1", "jpeg": base64.b64encode(b"PNG...").decode(), "sensible": False},
])
def test_un_fotograma_mal_formado_se_rechaza(datos):
    with pytest.raises(ValueError):
        Fotogramas(reloj=Reloj()).poner({"tomado": "t", **datos})


@pytest.mark.parametrize("nombre,args,esperado", [
    ("mcp__secretaria__navegar_raco", {"url": "https://raco.fib.upc.edu/"}, "chrome-secre"),
    ("mcp__secretaria__web_abrir", {"url": "https://atenea.upc.edu/"}, "secre"),
    ("mcp__secretaria__web_abrir", {"url": "https://github.com/"}, "helium"),
    ("mcp__secretaria__web_pulsar", {"ref": 1}, ""),
    ("mcp__cua__click", {}, None),
])
def test_pestana_de(nombre, args, esperado):
    assert tn.pestana_de(nombre, args) == esperado


def test_tras_navegar_raco_se_fotografia_la_pestana_del_raco():
    pedidas = []
    registro, _, _ = _registro(capturar=lambda p: pedidas.append(p) or None, lanzar=lambda f: f())
    registro.abrir_turno("t1", "x")
    registro.empezar_paso("t1", "mcp__secretaria__navegar_raco", {"url": "https://raco.fib.upc.edu"})
    registro.acabar_paso("t1", "mcp__secretaria__navegar_raco", ok=True)
    assert pedidas == ["chrome-secre"]


def test_la_vista_de_la_tarea_no_lleva_campos_internos():
    registro, eventos, _ = _registro()
    registro.abrir_turno("t1", "x")
    registro.empezar_paso("t1", "mcp__secretaria__web_abrir", {"url": "https://a.org"})
    for tipo, datos in eventos:
        assert not [k for k in datos if k.startswith("_")]
        if tipo == "tarea" and datos["paso_actual"]:
            assert not [k for k in datos["paso_actual"] if k.startswith("_")]


def test_consulta_login_verificacion_y_cierre_de_la_misma_pestana():
    r, eventos, reloj = _registro()
    r.abrir_turno("t", "Consulta mi cuenta")
    def paso(nombre, datos):
        nombre = "mcp__secretaria__web_" + nombre
        r.empezar_paso("t", nombre, {"url": "https://example.com"} if nombre.endswith("abrir") else {})
        r.acabar_paso("t", nombre, ok=True, resultado=datos)
        return r.activa()["fase_web"]

    assert paso("abrir", '{"ok":true,"url":"https://login.example.com/?clave=privada","verificacion":true}') == "acceso"
    ident = r.activa()["id"]
    dato = "mcp__secretaria__pedir_dato"
    r.empezar_paso("t", dato, {"destino": "chrome", "pestana": "web"})
    r.pedir_verificacion("otra", "Verifica (otro.com)")
    assert "cajita_id" not in r.activa()
    r.pedir_verificacion("caja", "Verifica (login.example.com)")
    assert r.activa()["estado"] == "esperandote" and r.activa()["cajita_id"] == "caja"
    r.acabar_paso("t", dato, ok=True)
    assert "cajita_id" not in r.activa()
    assert paso("estado", {"ok": True, "verificacion": False, "texto": "privada"}) == "consulta"
    assert paso("cerrar", {"ok": True, "estado": "cerrada"}) == "cerrada"
    r.cerrar_turno("t", interrumpido=False)
    assert eventos[-1][1]["id"] == ident and eventos[-1][1]["estado"] == "hecha"
    assert "privada" not in str(eventos)


def test_cierre_fallido_y_parar_otra_tarea():
    r, eventos, _ = _registro()
    nombre = "mcp__secretaria__web_cerrar"
    r.empezar_paso("t", nombre, {})
    assert r.parar("nav-otra") is None
    r.acabar_paso("t", nombre, ok=True, resultado={"ok": False})
    r.cerrar_turno("t", interrumpido=False)
    assert eventos[-1][1]["estado"] == "fallida"
    assert eventos[-1][1]["fase_web"] == "cierre_pendiente"
