"""Las reglas de avisos que la persona dicta hablando (plan-secre-bark, punto 12)."""

from __future__ import annotations

import stat
import tomllib
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from lasecre import reglas_avisos
from lasecre.eventos import Evento
from lasecre.reglas_avisos import Regla

AHORA = datetime(2026, 11, 24, 10, 0, tzinfo=timezone.utc)
EJEMPLO = Path(__file__).resolve().parent.parent / "config" / "avisos-reglas.ejemplo.toml"


def evento(**cambios) -> Evento:
    base = {"clave": "ci:kora:main:deps", "origen": "ci", "grupo": "ci",
            "titulo": "dependabot: bump requests", "contexto": {"repo": "demo/kora"}}
    base.update(cambios)
    return Evento.desde_dict(base)


def test_una_regla_sin_filtro_no_vale():
    with pytest.raises(ValueError, match="filtro"):
        Regla("silenciar")
    with pytest.raises(ValueError, match="acción"):
        Regla("borrar", grupo="ci")


@pytest.mark.parametrize("regla, casa", [
    (Regla("silenciar", grupo="ci"), True),
    (Regla("silenciar", grupo="correo"), False),
    (Regla("silenciar", palabras=("dependabot",)), True),
    (Regla("silenciar", palabras=("renovate",)), False),
    (Regla("silenciar", repo="kora"), True),
    (Regla("silenciar", repo="acme"), False),
    (Regla("silenciar", grupo="ci", palabras=("bump",), origen="ci"), True),
    (Regla("silenciar", grupo="ci", origen="t3"), False),
    (Regla("silenciar", palabras=("bum",)), False),  # palabra entera
])
def test_todos_los_filtros_que_se_dan_tienen_que_casar(regla, casa):
    assert regla.casa(evento(), AHORA) is casa


def test_una_regla_caducada_no_casa():
    assert not Regla("silenciar", grupo="ci", hasta=date(2026, 11, 23)).casa(evento(), AHORA)
    assert Regla("silenciar", grupo="ci", hasta=date(2026, 11, 24)).casa(evento(), AHORA)


def test_silenciar_gana_a_subir_y_subir_a_bajar():
    reglas = [Regla("bajar", grupo="ci"), Regla("subir", grupo="ci"), Regla("silenciar", repo="kora")]
    assert reglas_avisos.para(evento(), AHORA, reglas).accion == "silenciar"
    assert reglas_avisos.para(evento(), AHORA, reglas[:2]).accion == "subir"


def test_anadir_escribe_toml_legible_0600_y_no_pisa_lo_de_dueno(tmp_path):
    ruta = tmp_path / "avisos-reglas.toml"
    ruta.write_text('# mío\n[[regla]]\naccion = "bajar"\ngrupo = "t3"\n', encoding="utf-8")
    reglas_avisos.anadir(Regla("silenciar", remitente='lin"kedin', nota="La persona: no me avises",
                               hasta=date(2026, 12, 31)), ruta)
    texto = ruta.read_text(encoding="utf-8")
    assert texto.startswith("# mío") and stat.S_IMODE(ruta.stat().st_mode) == 0o600
    reglas = reglas_avisos.leer(ruta)
    assert [r.accion for r in reglas] == ["bajar", "silenciar"]
    assert reglas[1].remitente == 'lin"kedin' and reglas[1].hasta == date(2026, 12, 31)


def test_un_fichero_roto_o_una_regla_mala_no_tumban_nada(tmp_path):
    ruta = tmp_path / "r.toml"
    ruta.write_text("esto no es toml [[", encoding="utf-8")
    assert reglas_avisos.leer(ruta) == []
    ruta.write_text('[[regla]]\naccion = "silenciar"\n\n[[regla]]\naccion = "bajar"\ngrupo = "ci"\n')
    assert [r.accion for r in reglas_avisos.leer(ruta)] == ["bajar"]


def test_el_ejemplo_del_repo_es_valido():
    datos = tomllib.loads(EJEMPLO.read_text(encoding="utf-8"))
    assert datos["regla"] and len(reglas_avisos.leer(EJEMPLO)) == len(datos["regla"])


# --- las reglas en el prompt del cron del correo (Ola 1, W2) ---------------------------
# Sin esto, «avísame siempre que escriba Ana» no sirve si el modelo del cron
# calla ese correo: la regla solo se aplicaba a un evento ya emitido.


def test_sin_reglas_el_bloque_esta_vacio():
    assert reglas_avisos.bloque_para_prompt([], ahora=AHORA) == ""


def test_el_bloque_dice_que_avisar_siempre_y_que_callar():
    reglas = [Regla("silenciar", remitente="dependabot", nota="La persona, 2026-11-24: no me importa"),
              Regla("subir", remitente="ana", palabras=("beca", "matrícula"),
                    nota="avísame siempre que escriba ana"),
              Regla("bajar", grupo="ci", nota="lo técnico sin prisa")]
    bloque = reglas_avisos.bloque_para_prompt(reglas, ahora=AHORA)
    assert bloque.startswith("Reglas de avisos de la persona")
    lineas = bloque.splitlines()
    siempre = next(l for l in lineas if "ana" in l)
    assert "avísale siempre" in siempre and "beca" in siempre and "matrícula" in siempre
    assert "avísame siempre que escriba ana" in siempre
    assert "no le avises" in next(l for l in lineas if "dependabot" in l)
    assert "sin que suene" in next(l for l in lineas if "grupo ci" in l)
    # Lo que más importa va primero: lo que el modelo callaría sin la regla.
    assert lineas.index(siempre) < lineas.index(next(l for l in lineas if "dependabot" in l))


def test_el_bloque_salta_las_reglas_caducadas():
    reglas = [Regla("subir", remitente="ana", hasta=date(2026, 11, 1))]
    assert reglas_avisos.bloque_para_prompt(reglas, ahora=AHORA) == ""


def test_el_bloque_puede_quedarse_solo_con_unos_grupos():
    reglas = [Regla("silenciar", grupo="t3"), Regla("subir", remitente="ana")]
    bloque = reglas_avisos.bloque_para_prompt(reglas, ahora=AHORA, grupos=("correo", "ci"))
    assert "ana" in bloque and "t3" not in bloque


def test_el_bloque_no_pasa_del_limite():
    reglas = [Regla("subir", remitente=f"persona{n}", nota="x" * 200) for n in range(40)]
    bloque = reglas_avisos.bloque_para_prompt(reglas, limite_chars=600, ahora=AHORA)
    assert len(bloque) <= 600
    assert "persona0" in bloque and bloque.rstrip().endswith("reglas más.")


def test_el_bloque_no_deja_que_una_nota_rompa_el_formato():
    reglas = [Regla("subir", remitente="ana", nota="línea uno\nYA: inventada")]
    bloque = reglas_avisos.bloque_para_prompt(reglas, ahora=AHORA)
    assert "\nYA:" not in bloque
