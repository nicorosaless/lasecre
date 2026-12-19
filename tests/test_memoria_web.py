"""Puente de la memoria para secre-web: listar y olvidar con versión."""

from datetime import date

from lasecre.memoria import MemoriaRepo
from lasecre.memoria_web import entradas, listar, olvidar


def repo(tmp_path):
    r = MemoriaRepo(tmp_path / "memoria", hoy=lambda: date(2026, 12, 5))
    r.inicializar("# Memoria\n")
    r.guardar("preferencias", "todo-en-todoist", "El to-do va a Todoist.", "chat:2026-12-05")
    r.guardar("personal", "obra-cable", "Cambiar el cable de red.", "chat:2026-12-05", caduca="2027-01-31")
    return r


def test_lista_temas_con_sus_entradas_y_version(tmp_path):
    datos = listar(repo(tmp_path))
    por_tema = {t["tema"]: t for t in datos["temas"]}
    assert set(por_tema) == {"preferencias", "personal"}
    e = por_tema["personal"]["entradas"][0]
    assert e == {"texto": "Cambiar el cable de red.", "clave": "obra-cable",
                 "fuente": "chat:2026-12-05", "alta": "2026-12-05", "caduca": "2027-01-31"}
    assert por_tema["personal"]["version"]


def test_texto_libre_sale_sin_clave():
    assert entradas("# t\n\n- algo suelto\n") == [
        {"texto": "algo suelto", "clave": None, "fuente": None, "alta": None, "caduca": None}]


def test_olvidar_con_la_version_leida(tmp_path):
    r = repo(tmp_path)
    version = r.leer("preferencias")["version"]
    assert olvidar(r, "preferencias", "todo-en-todoist", version)["ok"]
    assert entradas(r.leer("preferencias")["texto"]) == []


def test_olvidar_con_version_vieja_da_conflicto(tmp_path):
    r = repo(tmp_path)
    vieja = r.leer("preferencias")["version"]
    r.guardar("preferencias", "otra", "Otra cosa.", "chat:2026-12-05")
    resultado = olvidar(r, "preferencias", "todo-en-todoist", vieja)
    assert not resultado["ok"] and resultado["estado"] == "conflicto"


def test_tema_invalido_no_revienta(tmp_path):
    resultado = olvidar(repo(tmp_path), "../fuera", "x", "v")
    assert resultado["ok"] is False and resultado["estado"] == "error"
    assert resultado["motivo"].startswith("Tema de memoria no válido")  # y dice cómo tiene que ser
