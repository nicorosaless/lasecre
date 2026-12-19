"""Notas ligeras por persona: fuente obligatoria, alias, canales y sin inventar."""
from __future__ import annotations

import stat
from datetime import date, datetime, timedelta

import pytest

from lasecre import frentes as fr
from lasecre.personas import Agenda, PersonaError

HOY = date(2026, 12, 4)
MARTES = datetime(2026, 12, 1, 10, 0, tzinfo=fr.ZONA)


@pytest.fixture
def agenda(tmp_path):
    return Agenda(tmp_path / "estado", hoy=lambda: HOY)


def test_una_nota_lleva_fuente_y_fecha(agenda):
    p = agenda.anotar("Ángel", "Lleva la comparación de datos de KORA", "correo:upc:kora")
    (n,) = p.notas
    assert n.fuente == "correo:upc:kora" and n.actualizado == "2026-12-04"
    with pytest.raises(PersonaError):
        agenda.anotar("Ángel", "sin fuente", "")


def test_la_misma_nota_no_se_duplica_solo_renueva_fecha(tmp_path):
    a = Agenda(tmp_path, hoy=lambda: date(2026, 11, 1))
    a.anotar("Marc", "Prefiere WhatsApp", "chat")
    b = Agenda(tmp_path, hoy=lambda: HOY)
    b.personas = a.personas
    p = b.anotar("marc", "prefiere whatsapp", "chat:2")
    assert len(p.notas) == 1 and p.notas[0].actualizado == "2026-12-04"


def test_no_se_guardan_secretos(agenda):
    with pytest.raises(PersonaError):
        agenda.anotar("Banco", "el código es 123456", "sms")
    with pytest.raises(PersonaError):
        agenda.anotar("Banco", "password: hunter2", "chat")


def test_la_relacion_no_se_deduce(agenda):
    agenda.anotar("Nat", "Pide ideas para Acme", "correo:google:acme")
    assert "relación: no consta" in agenda.buscar("Nat").ficha()
    agenda.fijar_relacion("Nat", "hermana de la persona", "marta:telegram:2026-12-04")
    ficha = agenda.buscar("nat").ficha()
    assert "relación: hermana de la persona" in ficha
    assert agenda.fichas(["Nat", "Desconocido"])[1] == "Desconocido · en mis notas no consta"


def test_se_encuentra_por_alias_correo_o_telefono(agenda):
    agenda.asegurar("Natalia Vidal", "nat@example.com", alias=["Nat"])
    agenda.asegurar("Natalia Vidal", "+34 600 111 222")
    assert agenda.buscar("Nat").id == "natalia-vidal"
    assert agenda.buscar("NAT@example.com").id == "natalia-vidal"
    assert agenda.buscar("600111222").id == "natalia-vidal"
    assert len(agenda.personas) == 1


def test_observar_frentes_apunta_proyectos_y_canal_preferido_sin_inflar(agenda):
    estado = fr.Estado()
    senales = [
        fr.Senal("correo", "c1", "correo:google:kora", MARTES, "otro", titulo="KORA", texto="¿Lo miras?",
                 quien="Ángel", contacto="angel@kora.dev"),
        fr.Senal("whatsapp", "w1", "whatsapp:346@s", MARTES + timedelta(hours=1), "otro", titulo="Ángel",
                 texto="¿Hablamos?", quien="Ángel", contacto="34600111222"),
        fr.Senal("whatsapp", "w2", "whatsapp:999@s", MARTES, "otro", titulo="Ángel", texto="¿Hablamos?",
                 quien="Ángel"),
    ]

    class F:
        nombre = "x"

        def novedades(self, desde):
            return senales

    fr.pasada(estado, [F()], MARTES + timedelta(hours=2))
    assert agenda.observar_frentes(estado.frentes.values()) == 1
    p = agenda.buscar("angel@kora.dev")
    assert set(p.proyectos) == {"KORA", "Ángel"} and p.proyectos["KORA"] == "2026-12-01"
    assert agenda.buscar("34600111222") is p
    antes = dict(p.canales)
    agenda.observar_frentes(estado.frentes.values())
    assert p.canales == antes          # la misma observación no suma dos veces
    assert p.canal_preferido in ("correo", "whatsapp")


def test_sin_contacto_un_nombre_suelto_no_crea_persona(agenda):
    f = fr.Frente("calendar:1", "calendar", "Reunión", "otro", MARTES, MARTES, quien="Marc, Aina")
    g = fr.Frente("calendar:2", "calendar", "Comida", "dueno", MARTES, MARTES, quien="Pepe")
    assert agenda.observar_frentes([f, g]) == 0 and agenda.personas == {}


def test_puntero_a_memoria_sin_copiarla(agenda):
    p = agenda.enlazar_memoria("Nat", "personal#hermana")
    assert "más en memoria: personal#hermana" in p.ficha()
    with pytest.raises(PersonaError):
        agenda.enlazar_memoria("Nat", "rm -rf /")


def test_persiste_en_un_fichero_privado(agenda, tmp_path):
    agenda.anotar("Aina", "Lleva Halo", "correo:google:halo")
    agenda.guardar()
    ruta = tmp_path / "estado" / "personas.json"
    assert stat.S_IMODE(ruta.stat().st_mode) == 0o600
    otra = Agenda(tmp_path / "estado", hoy=lambda: HOY)
    assert otra.buscar("aina").notas[0].texto == "Lleva Halo"
    assert otra.olvidar("Aina") and otra.buscar("Aina") is None
