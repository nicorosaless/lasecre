"""Ajustes de avisos por grupo y silencio nocturno (pantalla de Ajustes de la app).

`avisos.toml` gana `[niveles]` (grupo → nivel) y `[silencio]`; sin esas
claves todo sale como antes. `guardar_ajustes` los cambia sin pisar el resto
del fichero.
"""

from __future__ import annotations

import itertools
import stat
import tomllib
from datetime import datetime, timezone

import pytest

from lasecre import avisos, bark, eventos
from lasecre.avisos import (ACTIVO, NIVELES, ORDEN_GRUPOS, PASIVO, URGENTE, Ajustes,
                               AjustesInvalidos, Repartidor, guardar_ajustes, nivel, sin_push)
from lasecre.eventos import Evento
from tests.bark_falso import CLAVE, BarkFalso

# 10:00 y 02:00 en Madrid (noviembre: UTC+1); 22:00 en Madrid.
DIA = datetime(2026, 11, 24, 9, 0, tzinfo=timezone.utc)
NOCHE = datetime(2026, 11, 24, 1, 0, tzinfo=timezone.utc)
A_LAS_22 = datetime(2026, 11, 24, 21, 0, tzinfo=timezone.utc)


def ev(**cambios) -> Evento:
    base = {"clave": "x:1", "origen": "ci", "grupo": "ci", "titulo": "algo", "resumen": ""}
    base.update(cambios)
    return Evento.desde_dict(base)


def con(**niveles) -> Ajustes:
    return Ajustes(niveles=tuple(sorted(niveles.items())))


# --- constantes para la UI ----------------------------------------------------------


def test_los_grupos_de_la_ui_son_los_de_eventos():
    assert sorted(ORDEN_GRUPOS) == sorted(eventos.GRUPOS) and len(ORDEN_GRUPOS) == 7
    assert set(avisos.AUTO) == set(ORDEN_GRUPOS)
    assert set(avisos.NOMBRES_NIVEL) == set(NIVELES)
    assert all(isinstance(n, str) and isinstance(e, str) and n and e
               for n, e in avisos.NOMBRES_NIVEL.values())


# --- leer ---------------------------------------------------------------------------


def test_sin_claves_nuevas_los_ajustes_son_los_de_siempre(tmp_path):
    ruta = tmp_path / "avisos.toml"
    ruta.write_text('chat = "1"\n')
    ajustes = Ajustes.leer(ruta)
    assert ajustes.niveles == () and ajustes.silencio_activo
    assert (ajustes.silencio_inicio, ajustes.silencio_fin) == (23, 8)
    assert ajustes.nivel_de("ci") == "auto"


def test_lee_niveles_y_silencio_validos(tmp_path):
    ruta = tmp_path / "avisos.toml"
    ruta.write_text('[niveles]\nci = "urgente"\ncorreo = "silencioso"\nt3 = "auto"\n'
                    '[silencio]\nactivo = false\ninicio = 22\nfin = 7\n')
    ajustes = Ajustes.leer(ruta)
    assert ajustes.niveles == (("ci", "urgente"), ("correo", "silencioso"))
    assert ajustes.nivel_de("ci") == "urgente" and ajustes.nivel_de("t3") == "auto"
    assert (ajustes.silencio_activo, ajustes.silencio_inicio, ajustes.silencio_fin) == (False, 22, 7)


@pytest.mark.parametrize("texto", [
    '[niveles]\nnoexiste = "urgente"\nci = "muchisimo"\ncaja = 3\n[silencio]\nactivo = "no"\n'
    'inicio = 24\nfin = -1\n',
    'niveles = "urgente"\nsilencio = 3\n',
    '[silencio]\ninicio = true\nfin = 7.5\n',
])
def test_valores_raros_valen_lo_de_por_defecto(tmp_path, texto):
    ruta = tmp_path / "avisos.toml"
    ruta.write_text(texto)
    ajustes = Ajustes.leer(ruta)
    assert ajustes.niveles == () and ajustes.silencio_activo
    assert (ajustes.silencio_inicio, ajustes.silencio_fin) == (23, 8)


def test_como_dict_trae_los_siete_grupos_y_el_silencio():
    datos = con(ci="urgente").como_dict()
    assert list(datos["niveles"]) == list(ORDEN_GRUPOS)
    assert datos["niveles"]["ci"] == "urgente" and datos["niveles"]["correo"] == "auto"
    assert datos["silencio"] == {"activo": True, "inicio": 23, "fin": 8}
    assert (datos["agrupar"], datos["canal"], datos["usa_app"]) == ("todo", "bark", False)


# --- noche ----------------------------------------------------------------------------


def test_en_silencio_por_defecto_es_el_de_siempre():
    for hora in range(24):
        ahora = datetime(2026, 11, 24, hora, 0, tzinfo=avisos.ZONA)
        assert avisos.en_silencio(ahora) == (hora >= 23 or hora < 8)
        assert Ajustes().en_silencio(ahora) == avisos.en_silencio(ahora)


def test_noche_configurable():
    assert not avisos.en_silencio(NOCHE, activo=False)
    assert not Ajustes(silencio_activo=False).en_silencio(NOCHE)
    # Otra ventana que cruza la medianoche, y una que no.
    assert Ajustes(silencio_inicio=22, silencio_fin=7).en_silencio(A_LAS_22)
    assert not Ajustes().en_silencio(A_LAS_22)
    assert avisos.en_silencio(DIA, inicio=9, fin=12)
    assert not avisos.en_silencio(NOCHE, inicio=9, fin=12)
    # inicio == fin: nunca.
    assert not any(avisos.en_silencio(datetime(2026, 11, 24, h, tzinfo=avisos.ZONA), 5, 5)
                   for h in range(24))


# --- nivel ----------------------------------------------------------------------------


def _nivel_de_antes(evento, ahora, veces=1, regla="", login_raro=False):
    """Copia literal del `nivel` de antes de los ajustes por grupo, con el
    filtro de empuje del 2026-12-04: lo `normal` sin precio no suena (el
    `titulo` de `ev()` no lo tiene)."""
    if regla == "subir":
        return URGENTE
    if regla == "bajar" or evento.urgencia == "baja":
        return PASIVO
    if evento.copiar:
        base = ACTIVO
    elif login_raro or evento.urgencia == "critica" or (evento.contexto or {}).get("recordatorio"):
        base = URGENTE
    elif evento.urgencia == "alta" and evento.grupo in ("correo", "agenda", "equnovo", "cuentas"):
        base = URGENTE
    elif evento.urgencia == "alta":
        base = ACTIVO
    else:
        return PASIVO
    if veces > 1 and evento.urgencia != "critica":
        return PASIVO
    hora = ahora.astimezone(avisos.ZONA).hour
    if hora >= 23 or hora < 8:
        de_noche = evento.urgencia == "critica" or login_raro or (
            evento.grupo in ("correo", "cuentas") and evento.urgencia == "alta")
        if not de_noche:
            return PASIVO
    return base


_CASOS = list(itertools.product(eventos.GRUPOS, eventos.URGENCIAS, (None, "123456"), (False, True),
                                (False, True), (1, 3), ("", "subir", "bajar", "silenciar"),
                                (DIA, NOCHE)))


@pytest.mark.parametrize("grupo, urgencia, copiar, recordatorio, login_raro, veces, regla, ahora",
                         _CASOS)
def test_sin_ajustes_el_nivel_es_identico_al_de_antes(grupo, urgencia, copiar, recordatorio,
                                                      login_raro, veces, regla, ahora):
    evento = ev(grupo=grupo, urgencia=urgencia, copiar=copiar,
                contexto={"recordatorio": True} if recordatorio else {})
    esperado = _nivel_de_antes(evento, ahora, veces, regla, login_raro)
    assert nivel(evento, ahora, veces, regla, login_raro) == esperado
    assert nivel(evento, ahora, veces, regla, login_raro, ajustes=Ajustes()) == esperado
    # «auto» puesto a mano y «solo_app» (lo que llega a `nivel`) siguen la tabla.
    assert nivel(evento, ahora, veces, regla, login_raro, ajustes=con(**{grupo: "solo_app"})) \
        == esperado


def test_urgente_sube_lo_normal_a_time_sensitive():
    ajustes = con(ci="urgente")
    assert nivel(ev(), DIA) == PASIVO   # auto: lo normal sin precio no suena
    assert nivel(ev(), DIA, ajustes=ajustes) == URGENTE
    assert nivel(ev(urgencia="baja"), DIA, ajustes=ajustes) == ACTIVO
    # Otro grupo no se entera.
    assert nivel(ev(grupo="t3"), DIA, ajustes=ajustes) == PASIVO


def test_urgente_no_se_salta_la_noche_ni_los_repetidos():
    ajustes = con(ci="urgente")
    assert nivel(ev(), NOCHE, ajustes=ajustes) == PASIVO
    assert nivel(ev(), DIA, veces=2, ajustes=ajustes) == PASIVO
    sin_noche = Ajustes(niveles=(("ci", "urgente"),), silencio_activo=False)
    assert nivel(ev(), NOCHE, ajustes=sin_noche) == URGENTE


def test_silencioso_baja_a_passive_salvo_lo_critico_y_cuentas_alta():
    assert nivel(ev(grupo="correo", urgencia="alta"), DIA, ajustes=con(correo="silencioso")) == PASIVO
    assert nivel(ev(grupo="ci"), DIA, ajustes=con(ci="silencioso")) == PASIVO
    assert nivel(ev(urgencia="critica"), DIA, ajustes=con(ci="silencioso")) == URGENTE
    assert nivel(ev(grupo="cuentas", urgencia="alta"), DIA,
                 ajustes=con(cuentas="silencioso")) == URGENTE
    assert nivel(ev(grupo="correo"), DIA, login_raro=True,
                 ajustes=con(correo="silencioso")) == URGENTE
    # De noche, cuentas alta sigue pasando, como hoy.
    assert nivel(ev(grupo="cuentas", urgencia="alta"), NOCHE,
                 ajustes=con(cuentas="silencioso")) == URGENTE


def test_normal_respeta_lo_alto_en_cualquier_grupo():
    ajustes = con(ci="normal", correo="normal")
    assert nivel(ev(urgencia="alta"), DIA) == ACTIVO  # auto: alta en ci no sube
    assert nivel(ev(urgencia="alta"), DIA, ajustes=ajustes) == URGENTE
    assert nivel(ev(), DIA, ajustes=ajustes) == ACTIVO
    assert nivel(ev(urgencia="baja"), DIA, ajustes=ajustes) == PASIVO
    assert nivel(ev(contexto={"recordatorio": True}), DIA, ajustes=ajustes) == URGENTE
    assert nivel(ev(grupo="correo", urgencia="alta"), DIA, ajustes=ajustes) == URGENTE


def test_las_reglas_dictadas_ganan_al_nivel_del_grupo():
    assert nivel(ev(), DIA, regla="subir", ajustes=con(ci="silencioso")) == URGENTE
    assert nivel(ev(urgencia="critica"), DIA, regla="bajar", ajustes=con(ci="urgente")) == PASIVO


def test_un_codigo_no_mira_el_nivel_del_grupo():
    codigo = ev(grupo="correo", copiar="123456")
    assert nivel(codigo, DIA, ajustes=con(correo="silencioso")) == ACTIVO
    assert nivel(codigo, DIA, ajustes=con(correo="urgente")) == ACTIVO


def test_la_noche_de_los_ajustes_manda():
    # Un aviso que suena de día (`alta` en ci), para ver qué hace la noche.
    alto = ev(urgencia="alta")
    assert nivel(alto, NOCHE, ajustes=Ajustes(silencio_activo=False)) == ACTIVO
    assert nivel(alto, A_LAS_22, ajustes=Ajustes(silencio_inicio=22, silencio_fin=7)) == PASIVO
    assert nivel(alto, NOCHE, ajustes=Ajustes(silencio_inicio=3, silencio_fin=3)) == ACTIVO


# --- solo en la app ---------------------------------------------------------------------


def test_sin_push():
    solo = con(ci="solo_app", cuentas="solo_app", correo="solo_app")
    assert sin_push(ev(), solo)
    assert not sin_push(ev(), None) and not sin_push(ev(grupo="t3"), solo)
    assert not sin_push(ev(urgencia="critica"), solo)
    assert sin_push(ev(grupo="cuentas", urgencia="alta"), solo)
    assert not sin_push(ev(grupo="correo", copiar="123456"), solo)


@pytest.fixture
def servidor():
    falso = BarkFalso()
    yield falso
    falso.cerrar()


def test_emitir_en_solo_app_queda_en_el_libro_sin_salir(tmp_path, servidor):
    rep = Repartidor(tmp_path, reloj=lambda: DIA, bark=bark.Bark(bark.Config(servidor.url, CLAVE)),
                     telegram=None, reflejo=lambda *a: True, bot="bot", reglas=[],
                     ajustes=con(ci="solo_app"))
    assert rep.emitir(ev(clave="ci:a")) == "solo-app"
    assert servidor.recibidos == []
    fila = rep.libro.por_clave("ci:a")
    assert fila is not None and not fila.enviado
    # Lo crítico sí sale, y otro grupo también.
    assert rep.emitir(ev(clave="ci:b", urgencia="critica")) == "enviado"
    assert rep.emitir(ev(clave="t3:a", grupo="t3")) == "enviado"
    assert len(servidor.recibidos) == 2


def test_emitir_usa_el_nivel_del_grupo(tmp_path, servidor):
    rep = Repartidor(tmp_path, reloj=lambda: DIA, bark=bark.Bark(bark.Config(servidor.url, CLAVE)),
                     reflejo=lambda *a: True, bot="bot", reglas=[], ajustes=con(ci="urgente"))
    assert rep.emitir(ev(clave="ci:a")) == "enviado"
    [push] = servidor.descifrados()
    assert push["level"] == URGENTE


# --- guardar ----------------------------------------------------------------------------

FICHERO = """un_chat = true
chat = "123"
# App del iPhone
app_iphone = "secreavisos"

# Canal de los avisos
canal = "app"
[canales]
caja = "bark"
"""


@pytest.fixture
def toml(tmp_path):
    ruta = tmp_path / "conf" / "avisos.toml"
    ruta.parent.mkdir()
    ruta.write_text(FICHERO, encoding="utf-8")
    return ruta


def test_guardar_preserva_lo_demas_y_queda_0600(toml):
    ajustes = guardar_ajustes({"niveles": {"ci": "urgente", "correo": "silencioso"},
                               "silencio": {"activo": False, "inicio": 22},
                               "agrupar": "grupo"}, toml)
    texto = toml.read_text(encoding="utf-8")
    assert stat.S_IMODE(toml.stat().st_mode) == 0o600
    for linea in FICHERO.splitlines():
        assert linea in texto
    datos = tomllib.loads(texto)
    assert (datos["un_chat"], datos["chat"], datos["app_iphone"], datos["canal"]) == \
        (True, "123", "secreavisos", "app")
    assert datos["canales"] == {"caja": "bark"}
    assert datos["agrupar"] == "grupo"
    assert datos["niveles"] == {"ci": "urgente", "correo": "silencioso"}
    assert datos["silencio"] == {"activo": False, "inicio": 22, "fin": 8}
    assert ajustes == Ajustes.leer(toml)
    assert ajustes.nivel_de("ci") == "urgente" and ajustes.agrupar == "grupo"
    assert (ajustes.silencio_activo, ajustes.silencio_inicio) == (False, 22)
    assert ajustes.chat == "123" and ajustes.app_iphone == "secreavisos"
    assert not list(toml.parent.glob("*.tmp")) and not list(toml.parent.glob(".*.tmp"))


def test_guardar_es_idempotente(toml):
    cambios = {"niveles": {"ci": "urgente"}, "silencio": {"fin": 7}, "agrupar": "grupo"}
    guardar_ajustes(cambios, toml)
    primero = toml.read_text(encoding="utf-8")
    guardar_ajustes(cambios, toml)
    assert toml.read_text(encoding="utf-8") == primero
    guardar_ajustes({"niveles": {"t3": "normal"}}, toml)
    guardar_ajustes({"niveles": {"t3": "normal"}}, toml)
    assert Ajustes.leer(toml).niveles == (("ci", "urgente"), ("t3", "normal"))


def test_agrupar_queda_arriba_y_no_dentro_de_canales(toml):
    guardar_ajustes({"agrupar": "grupo"}, toml)
    datos = tomllib.loads(toml.read_text(encoding="utf-8"))
    assert datos["agrupar"] == "grupo" and datos["canales"] == {"caja": "bark"}


def test_auto_quita_el_grupo(toml):
    guardar_ajustes({"niveles": {"ci": "urgente", "t3": "silencioso"}}, toml)
    guardar_ajustes({"niveles": {"ci": "auto"}}, toml)
    assert Ajustes.leer(toml).niveles == (("t3", "silencioso"),)
    guardar_ajustes({"niveles": {"t3": "auto"}}, toml)
    assert "[niveles]" not in toml.read_text(encoding="utf-8")
    assert Ajustes.leer(toml).niveles == ()


@pytest.mark.parametrize("cambios", [
    {"otra": 1},
    {"niveles": {"noexiste": "urgente"}},
    {"niveles": {"ci": "muchisimo"}},
    {"niveles": ["ci"]},
    {"silencio": {"inicio": True}},
    {"silencio": {"inicio": 24}},
    {"silencio": {"fin": -1}},
    {"silencio": {"inicio": 7, "fin": 7}},
    {"silencio": {"inicio": 8}},  # el fin de siempre es 8: quedarían iguales
    {"silencio": {"activo": "no"}},
    {"silencio": {"duracion": 3}},
    {"agrupar": "mucho"},
    "niveles",
])
def test_guardar_rechaza_lo_malo_sin_tocar_el_fichero(toml, cambios):
    antes = toml.read_bytes()
    with pytest.raises(AjustesInvalidos):
        guardar_ajustes(cambios, toml)
    assert toml.read_bytes() == antes


def test_guardar_no_pisa_un_fichero_que_no_es_toml(toml):
    toml.write_text("esto = no es toml [\n", encoding="utf-8")
    antes = toml.read_bytes()
    with pytest.raises(AjustesInvalidos):
        guardar_ajustes({"agrupar": "grupo"}, toml)
    assert toml.read_bytes() == antes


def test_guardar_sin_fichero_lo_crea(tmp_path):
    ruta = tmp_path / "nuevo" / "avisos.toml"
    ajustes = guardar_ajustes({"niveles": {"caja": "solo_app"}, "agrupar": "grupo"}, ruta)
    assert ajustes.nivel_de("caja") == "solo_app" and ajustes.agrupar == "grupo"
    assert stat.S_IMODE(ruta.stat().st_mode) == 0o600


def test_guardar_reescribe_las_tablas_que_ya_habia(tmp_path):
    ruta = tmp_path / "avisos.toml"
    ruta.write_text('agrupar = "todo"  # cómo se agrupan\n# niveles\n[niveles]\nci = "urgente"\n'
                    '# sobra\nnoexiste = "x"\n\n# lo de los canales\n[canales]\nci = "app"\n'
                    '[silencio]\nactivo = true\n[[extra]]\nnombre = """\n[niveles]\n"""\n',
                    encoding="utf-8")
    guardar_ajustes({"niveles": {"correo": "normal"}, "silencio": {"activo": False},
                     "agrupar": "grupo"}, ruta)
    texto = ruta.read_text(encoding="utf-8")
    datos = tomllib.loads(texto)
    assert datos["niveles"] == {"ci": "urgente", "correo": "normal"}
    assert datos["silencio"] == {"activo": False, "inicio": 23, "fin": 8}
    assert datos["canales"] == {"ci": "app"} and datos["extra"] == [{"nombre": "[niveles]\n"}]
    assert datos["agrupar"] == "grupo" and "# cómo se agrupan" in texto
    assert "# lo de los canales" in texto
