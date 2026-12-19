"""`instancia.toml`: la configuración legible de una instancia (sin secretos)."""

from __future__ import annotations

import stat

import pytest

from lasecre import instancia


def test_sin_fichero_no_hay_instancia_y_los_modulos_son_los_de_siempre(tmp_path):
    assert instancia.leer(tmp_path) is None
    # Sin fichero: la caja de la persona de antes del onboarding, con todo activo.
    assert instancia.modulos_activos(tmp_path) is None


def test_guardar_y_leer_ida_y_vuelta(tmp_path):
    inst = instancia.Instancia(
        nombre="Naru", dueno_login="marta@example.com", dueno_nombre="Marta",
        zona="Europe/Madrid", url="https://caja.tail1234.ts.net:8469",
        modelo_proveedor="openai-codex", modelo="gpt-6.2-sol", razonamiento="low",
        modulos=("upc-raco-atenea",),
    )
    instancia.guardar(tmp_path, inst)
    assert instancia.leer(tmp_path) == inst
    modo = stat.S_IMODE(instancia.ruta(tmp_path).stat().st_mode)
    assert modo == 0o600
    assert instancia.modulos_activos(tmp_path) == frozenset({"upc-raco-atenea"})


def test_un_fichero_con_solo_el_nucleo_activa_cero_modulos(tmp_path):
    instancia.guardar(tmp_path, instancia.Instancia())
    assert instancia.modulos_activos(tmp_path) == frozenset()


def test_cambiar_conserva_lo_demas(tmp_path):
    instancia.guardar(tmp_path, instancia.Instancia(dueno_login="a@b.c"))
    nueva = instancia.cambiar(tmp_path, zona="America/Bogota")
    assert nueva.dueno_login == "a@b.c"
    assert instancia.leer(tmp_path).zona == "America/Bogota"


def test_cambiar_sin_fichero_parte_de_los_valores_por_defecto(tmp_path):
    nueva = instancia.cambiar(tmp_path, dueno_login="x@y.z")
    assert nueva == instancia.Instancia(dueno_login="x@y.z")


def test_comillas_y_barras_sobreviven(tmp_path):
    inst = instancia.Instancia(dueno_nombre='Ana "la" \\ Pérez')
    instancia.guardar(tmp_path, inst)
    assert instancia.leer(tmp_path).dueno_nombre == 'Ana "la" \\ Pérez'


def test_campo_desconocido_falla_al_cambiar(tmp_path):
    with pytest.raises(TypeError):
        instancia.cambiar(tmp_path, clave_api="no")


def test_toml_roto_se_dice(tmp_path):
    instancia.ruta(tmp_path).write_text("[dueno\n", encoding="utf-8")
    with pytest.raises(instancia.InstanciaRota):
        instancia.leer(tmp_path)
