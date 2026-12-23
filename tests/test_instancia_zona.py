"""La zona de la instancia (`instancia.zona_local`) y las rutas de estado y config por perfil."""
from __future__ import annotations

from zoneinfo import ZoneInfo

from lasecre import instancia, rutas


def test_zona_de_instancia_toml(tmp_path):
    instancia.guardar(tmp_path, instancia.Instancia(dueno_login="a@example.com", zona="America/Bogota"))
    assert instancia.zona_local(tmp_path) == ZoneInfo("America/Bogota")


def test_sin_fichero_o_zona_rara_la_de_siempre(tmp_path):
    assert instancia.zona_local(tmp_path) == ZoneInfo("Europe/Madrid")
    instancia.guardar(tmp_path, instancia.Instancia(dueno_login="a@example.com", zona="Marte/Olimpo"))
    assert instancia.zona_local(tmp_path) == ZoneInfo("Europe/Madrid")


def test_la_zona_sale_de_la_raiz_del_proceso(tmp_path, monkeypatch):
    instancia.guardar(tmp_path, instancia.Instancia(dueno_login="a@example.com", zona="Asia/Tokyo"))
    monkeypatch.setenv("SECRETARIA_RAIZ_ESTADO", str(tmp_path))
    assert instancia.zona_local() == ZoneInfo("Asia/Tokyo")


def test_config_por_perfil(tmp_path, monkeypatch):
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.delenv("SECRE_PERFIL", raising=False)
    assert rutas.raiz_config_instancia(tmp_path) == tmp_path / ".config" / "secretaria-upc"
    monkeypatch.setenv("SECRE_PERFIL", str(tmp_path / ".hermes" / "profiles" / "lasecre"))
    assert rutas.raiz_config_instancia(tmp_path) == tmp_path / ".config" / "lasecre"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    assert rutas.raiz_config_instancia(tmp_path) == tmp_path / "xdg" / "lasecre"


def test_las_rutas_de_avisos_siguen_al_perfil(tmp_path, monkeypatch):
    from lasecre import apns, avisos, reglas_avisos
    from lasecre.util import fs

    for v in ("XDG_CONFIG_HOME", "SECRETARIA_AVISOS_CLAVE", "SECRETARIA_AVISOS_TOML", "SECRETARIA_AVISOS_REGLAS"):
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setenv("SECRE_PERFIL", str(tmp_path / ".hermes" / "profiles" / "lasecre"))
    monkeypatch.setattr(fs, "casa", lambda: tmp_path)
    config = tmp_path / ".config" / "lasecre"
    assert apns.ruta_clave() == config / "avisos-clave"
    assert avisos.ruta_ajustes() == config / avisos.FICHERO_AJUSTES
    assert reglas_avisos.ruta_reglas() == config / "avisos-reglas.toml"
