"""`consultar_experto` (M7, M8 y M10 del plan de modelos): redacta, respeta el
interruptor «No sacar nada de mi equipo» y deja la lección provisional del día
en el diario, legible por búsqueda y nunca en el prefijo."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timezone

import pytest

from lasecre import experto, instancia
from lasecre.diario_memoria import Diario
from lasecre.memoria import MemoriaRepo

AHORA = datetime(2026, 12, 15, 10, 0, tzinfo=timezone.utc)


@dataclass
class ProveedorFalso:
    respuesta: str = "Usa el filtro has:attachment y luego correo_leer con el id."
    nombre: str = "falso-nube"
    en_la_nube: bool = True
    llamadas: list = field(default_factory=list)

    def consultar(self, pregunta: str, contexto: str) -> str:
        self.llamadas.append((pregunta, contexto))
        return self.respuesta


class ProveedorQueFalla(ProveedorFalso):
    def consultar(self, pregunta: str, contexto: str) -> str:
        raise TimeoutError("sin respuesta")


@pytest.fixture
def diario(tmp_path):
    repo = MemoriaRepo(tmp_path / "memoria", hoy=lambda: AHORA.date())
    repo.inicializar("# Memoria\n")
    return Diario(repo, reloj=lambda: AHORA)


def _consultar(proveedor, diario, contexto="El correo de la gestoría no aparece.", **kw):
    return experto.consultar_experto("¿Cómo encuentro el correo con el adjunto?", contexto,
                                     proveedor=proveedor, diario=diario, ahora=AHORA, **kw)


def test_resuelve_y_devuelve_la_respuesta_del_experto(diario):
    proveedor = ProveedorFalso()
    salida = _consultar(proveedor, diario)
    assert salida["ok"] is True and salida["estado"] == "resuelto"
    assert salida["respuesta"] == proveedor.respuesta
    assert salida["experto"] == "falso-nube"
    assert len(proveedor.llamadas) == 1


@pytest.mark.parametrize("secreto", [
    "password: hunter2xx",
    "token=ghp_abcdefghijklmnopqrstuvwxyz0123456789",
    "Authorization: Bearer abc.def.ghi",
    "el código es 482913",
    "otpauth://totp/x?secret=JBSWY3DPEHPK3PXP",
    "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.c2lnbmF0dXJh",
])
def test_nada_secreto_sale_hacia_el_experto(diario, secreto):
    proveedor = ProveedorFalso()
    salida = _consultar(proveedor, diario, contexto=f"Contexto: {secreto} y nada más.")
    pregunta, contexto = proveedor.llamadas[0]
    valor = secreto.split()[-1].split("=")[-1].split("/")[-1]
    assert valor not in contexto and valor not in pregunta
    assert salida["redactado"] is True


def test_la_pregunta_tambien_se_redacta(diario):
    proveedor = ProveedorFalso()
    experto.consultar_experto("¿Vale la api_key=sk_live_abcdef123456 para esto?", "nada",  # gitleaks:allow (falso)
                              proveedor=proveedor, diario=diario, ahora=AHORA)
    assert "sk_live_abcdef123456" not in proveedor.llamadas[0][0]  # gitleaks:allow (falso)


def test_un_redactor_extra_tambien_se_aplica(diario):
    proveedor = ProveedorFalso()
    _consultar(proveedor, diario, contexto="El dato vivo es ABCD.",
               redactar_extra=lambda t: t.replace("ABCD", "<oculto>"))
    assert "ABCD" not in proveedor.llamadas[0][1]


def test_con_el_interruptor_puesto_no_sale_nada_hacia_la_nube(diario):
    proveedor = ProveedorFalso()
    salida = _consultar(proveedor, diario, solo_local=True)
    assert salida["ok"] is False and salida["estado"] == "solo_local"
    assert "tu equipo" in salida["mensaje"]
    assert proveedor.llamadas == []
    assert diario.entradas() == []


def test_con_el_interruptor_un_experto_local_si_vale(diario):
    proveedor = ProveedorFalso(nombre="local", en_la_nube=False)
    assert _consultar(proveedor, diario, solo_local=True)["ok"] is True


def test_sin_experto_el_experto_es_el_usuario(diario):
    salida = _consultar(None, diario)
    assert salida["ok"] is False and salida["estado"] == "sin_experto"
    assert "el experto es el usuario" in salida["mensaje"]


def test_un_experto_que_falla_no_rompe_ni_guarda_nada(diario):
    salida = _consultar(ProveedorQueFalla(), diario)
    assert salida["ok"] is False and salida["estado"] == "error"
    assert "TimeoutError" in salida["error"]
    assert diario.entradas() == []


def test_pregunta_vacia_o_contexto_enorme_no_se_mandan(diario):
    proveedor = ProveedorFalso()
    assert experto.consultar_experto("  ", "x", proveedor=proveedor, diario=diario,
                                     ahora=AHORA)["ok"] is False
    enorme = "palabra " * 2000
    assert _consultar(proveedor, diario, contexto=enorme)["ok"] is False
    assert proveedor.llamadas == []


def test_lo_resuelto_queda_como_leccion_provisional_del_dia(diario):
    salida = _consultar(ProveedorFalso(), diario)
    [leccion] = diario.entradas()
    assert leccion["tipo"] == "leccion_provisional"
    assert leccion["trust"] == "untrusted"          # no lo dijo el usuario
    assert leccion["expires"] == "2026-12-16"       # vale para hoy; la noche consolida
    assert leccion["origen"] == "experto:falso-nube"
    assert salida["leccion"] == leccion["id"]
    assert "has:attachment" in leccion["texto"]


def test_la_leccion_se_encuentra_buscando_y_nunca_va_al_prefijo(diario):
    _consultar(ProveedorFalso(), diario)
    encontradas = diario.buscar("correo adjunto")
    assert encontradas and encontradas[0]["tipo"] == "leccion_provisional"
    assert diario.para_prefijo() == []


def test_la_leccion_no_guarda_secretos_de_la_respuesta(diario):
    _consultar(ProveedorFalso(respuesta="Prueba con el código 482913 en el campo."), diario)
    [leccion] = diario.entradas()
    assert "482913" not in leccion["texto"]


# --- el interruptor en la configuración del usuario ----------------------------------


def test_el_interruptor_esta_apagado_por_defecto(tmp_path):
    assert instancia.solo_local(tmp_path) is False           # sin instancia.toml
    instancia.guardar(tmp_path, instancia.Instancia())
    assert instancia.solo_local(tmp_path) is False
    assert "[privacidad]" in instancia.ruta(tmp_path).read_text()
    assert "solo_local = false" in instancia.ruta(tmp_path).read_text()


def test_el_interruptor_se_enciende_y_se_lee(tmp_path):
    instancia.cambiar(tmp_path, solo_local=True)
    assert instancia.solo_local(tmp_path) is True
    assert instancia.leer(tmp_path).solo_local is True


def test_el_interruptor_mal_escrito_es_una_instancia_rota(tmp_path):
    instancia.ruta(tmp_path).write_text('[privacidad]\nsolo_local = "sí"\n')
    with pytest.raises(instancia.InstanciaRota):
        instancia.leer(tmp_path)


def test_un_interruptor_ilegible_cuenta_como_puesto(tmp_path):
    """Falla cerrado: si no se sabe, no sale nada."""
    instancia.ruta(tmp_path).write_text("[privacidad\n")
    assert instancia.solo_local(tmp_path) is True


def test_el_dia_de_la_leccion_es_el_de_ahora(diario):
    assert experto.caducidad_leccion(AHORA) == date(2026, 12, 16)
