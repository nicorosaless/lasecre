from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from lasecre.rutas import (
    PERFIL,
    FugaDeAislamiento,
    Rutas,
)


def rutas(tmp_path: Path, **kw) -> Rutas:
    return Rutas(home=tmp_path, **kw)


def hermes_falso(tmp_path: Path) -> dict[Path, str]:
    """Un ~/.hermes con datos del agente de health, para probar que no se toca."""
    raiz = tmp_path / ".hermes"
    (raiz / "data").mkdir(parents=True)
    (raiz / "data" / "health.sqlite3").write_bytes(b"pesos y pulsaciones")
    (raiz / "config.toml").write_text("perfil = 'default'\n", encoding="utf-8")
    return {
        p: hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(raiz.rglob("*"))
        if p.is_file()
    }


# --- forma ----------------------------------------------------------------


def test_perfil_por_defecto_y_raices(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("SECRE_PERFIL", raising=False)
    r = rutas(tmp_path)
    assert r.perfil == PERFIL == "secretaria-upc"
    assert r.raiz_estado == tmp_path / ".local" / "state" / "secretaria-upc"
    assert r.evidencia == r.raiz_estado / "evidencia"
    assert r.db_estado == r.raiz_estado / "estado.sqlite3"


def test_secre_perfil_da_el_nombre_del_perfil_de_una_instancia(tmp_path: Path, monkeypatch) -> None:
    """Contrato v1, §1: el perfil es el último segmento de `SECRE_PERFIL`."""
    monkeypatch.setenv("SECRE_PERFIL", str(tmp_path / ".hermes" / "profiles" / "secre"))
    r = rutas(tmp_path)
    assert r.perfil == "secre"
    assert r.raiz_estado == tmp_path / ".local" / "state" / "secre"
    # Ninguna ruta de Rutas cae bajo ~/.hermes por leer la variable.
    assert all(".hermes" not in p.parts for p in r.rutas_conocidas())


def test_secre_perfil_de_dueno_deja_todo_como_estaba(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("SECRE_PERFIL", "/home/x/.hermes/profiles/secretaria-upc/")
    assert rutas(tmp_path).raiz_estado == tmp_path / ".local" / "state" / "secretaria-upc"


def test_secre_perfil_vacio_es_como_sin_variable(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("SECRE_PERFIL", "")
    assert rutas(tmp_path).perfil == PERFIL


def test_un_perfil_explicito_manda_sobre_secre_perfil(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("SECRE_PERFIL", "/p/secre")
    assert rutas(tmp_path, perfil="otro").perfil == "otro"


@pytest.mark.parametrize("valor", ["/", "/p/..", ".", "/p/.hermes"])
def test_secre_perfil_sin_nombre_valido_no_arranca(tmp_path: Path, monkeypatch, valor) -> None:
    monkeypatch.setenv("SECRE_PERFIL", valor)
    with pytest.raises((ValueError, FugaDeAislamiento)):
        rutas(tmp_path)


# --- el gate de la fase 0: aislamiento del perfil default -----------------


def test_ninguna_ruta_cae_bajo_hermes_ni_es_la_db_de_health(tmp_path: Path) -> None:
    hermes_falso(tmp_path)
    r = rutas(tmp_path)
    conocidas = r.rutas_conocidas()
    assert conocidas
    for p in conocidas:
        assert ".hermes" not in p.parts, p
        assert p.name != "health.sqlite3", p


def test_construir_rutas_dentro_de_hermes_es_imposible(tmp_path: Path) -> None:
    with pytest.raises(FugaDeAislamiento):
        Rutas(home=tmp_path / ".hermes")
    with pytest.raises(FugaDeAislamiento):
        Rutas(home=tmp_path, raiz_estado=tmp_path / ".hermes" / "profiles" / PERFIL)


def test_una_raiz_de_estado_llamada_health_es_imposible(tmp_path: Path) -> None:
    with pytest.raises(FugaDeAislamiento):
        Rutas(home=tmp_path, raiz_estado=tmp_path / "data", nombre_db="health.sqlite3")


def test_arrancar_el_perfil_no_lee_ni_altera_los_datos_de_health(tmp_path: Path) -> None:
    """Gate de la fase 0, comprobado sobre el disco de verdad."""
    antes = hermes_falso(tmp_path)
    r = rutas(tmp_path)

    r.preparar()
    (r.raiz_estado / "nota.txt").write_text("", encoding="utf-8")

    despues = {
        p: hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted((tmp_path / ".hermes").rglob("*"))
        if p.is_file()
    }
    assert despues == antes
    assert r.raiz_estado.is_dir()
    assert r.evidencia.is_dir()


def test_preparar_no_crea_nada_fuera_de_sus_raices(tmp_path: Path) -> None:
    r = rutas(tmp_path)
    r.preparar()
    creados = {p for p in tmp_path.rglob("*")}
    for p in creados:
        assert r.raiz_estado in p.parents or p == r.raiz_estado or p in r.raiz_estado.parents


def test_rutas_es_inmutable(tmp_path: Path) -> None:
    r = rutas(tmp_path)
    with pytest.raises(Exception):
        r.perfil = "otro"  # type: ignore[misc]
