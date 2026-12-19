"""Issues automáticos (`lasecre.issues`, `lasecre.issues_cli`): borrador sin datos personales,
aprobación antes de publicar con `gh`, y «Abrir en GitHub» como respaldo."""

from __future__ import annotations

import json
from datetime import timedelta
from urllib.parse import parse_qs, urlparse

import pytest

from lasecre import issues, issues_cli
from tests.test_enlace_chat import SIN_AUTH, caja, pedir  # noqa: F401 — fixture

REPO = "lasecre/lasecre"
SEMBRADO = {
    "nombre": "Marta Vidal", "correo": "marta.vidal@gmail.com", "telefono": "+34 612 345 678",
    "ip": "100.64.0.103", "maquina": "portatil-marta.tail1234.ts.net", "casa": "/home/marta/.local/state",
    "token": "ghp_A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8", "iban": "ES91 2100 0418 4502 0005 1332",  # gitleaks:allow (falso)
    "url": "https://raco.fib.upc.edu/avisos?token=abc123&usuario=marta",
}


def contexto_con_todo() -> dict:
    s = SEMBRADO
    return {
        "version": "0.9.3", "canal": "estable", "desde": "0.9.2", "fase": "probando",
        "motivo": f"no arranca en {s['maquina']} ({s['ip']}) por {s['casa']}/enlace.log de {s['nombre']}",
        "chequeos": ["salud", "servicios", "<script>"],
        "excepcion": {"tipo": "KeyError", "frames": [
            {"fichero": f"{s['casa']}/../lasecre/versiones/0.9.3/lasecre/actualizar.py", "linea": 412, "funcion": "probar"},
            {"fichero": "/usr/lib/python3.11/json/decoder.py", "linea": 3, "funcion": "decode"},
        ]},
        "descripcion": (f"Soy {s['nombre']}, escribidme a {s['correo']} o al {s['telefono']}; mi token es "
                        f"{s['token']} y mi cuenta {s['iban']}. Pasa al abrir {s['url']}"),
        "secreto_extra": "no debería salir",
    }


def test_el_borrador_no_lleva_nada_personal(tmp_path):
    b = issues.redactar(tmp_path, "actualizacion", contexto_con_todo(), nombres=["Marta Vidal", "Marta", "Vidal"],
                        repo=REPO)
    texto = b.titulo + "\n" + b.cuerpo
    for clave, valor in SEMBRADO.items():
        assert valor not in texto, clave
    for trozo in ("marta", "Marta", "gmail", "612", "tail1234", "abc123", "ES91", "ghp_", "secreto_extra",
                  "no debería salir", "decoder.py", "<script>"):
        assert trozo not in texto, trozo
    # lo que sí: versión, canal, fase, chequeos, la excepción y su frame dentro de lasecre
    for trozo in ("`0.9.3`", "canal estable", "`0.9.2`", "`probando`", "`salud`", "`servicios`", "`KeyError`",
                  "lasecre/actualizar.py:412 en probar", "[correo]", "[teléfono]", "[token]", "[iban]",
                  "[máquina]", "[ip]", "[nombre]", f"Firma: `{b.firma}`"):
        assert trozo in texto, trozo
    assert b.titulo.startswith("[auto] Una actualización falló y volvió atrás:")


@pytest.mark.parametrize("entrada, sale", [
    ("escribe a ana@example.org", "escribe a [correo]"),
    ("ruta /Users/ana/proyecto/x.py", "ruta ~/proyecto/x.py"),
    ("https://ejemplo.com/a?b=1&c=2#x", "https://ejemplo.com/a?…#x"),
    ("clave sk-ABCDEFGHIJKLMNOPQRST", "clave [token]"),
    ("fe80:0:0:0:200:f8ff:fe21:67cf", "[ip]"),
    ("versión 0.9.3 y puerto 8649", "versión 0.9.3 y puerto 8649"),
])
def test_anonimizar(entrada, sale):
    assert issues.anonimizar(entrada) == sale


def test_no_repite_ni_pasa_del_tope(tmp_path):
    ctx = {"version": "0.9.3", "motivo": "no arranca: lasecre-enlace.service"}
    assert issues.redactar(tmp_path, "actualizacion", ctx, repo=REPO) is not None
    assert issues.redactar(tmp_path, "actualizacion", ctx, repo=REPO) is None  # misma firma y versión
    assert issues.redactar(tmp_path, "actualizacion", {**ctx, "version": "0.9.4"}, repo=REPO) is not None
    assert issues.redactar(tmp_path, "doctor", {"version": "0.9.4", "chequeos": ["salud"]}, repo=REPO) is not None
    assert issues.redactar(tmp_path, "usuario", {"version": "0.9.4", "descripcion": "x"}, repo=REPO) is None  # 3 al día
    mañana = issues._ahora() + timedelta(days=1, minutes=1)
    assert issues.redactar(tmp_path, "usuario", {"version": "0.9.4", "descripcion": "x"}, repo=REPO,
                           ahora=mañana) is not None


def test_abrir_en_github(tmp_path):
    b = issues.redactar(tmp_path, "usuario", {"version": "0.9.3", "descripcion": "el chat no carga"}, repo=REPO)
    url = issues.url_nuevo(REPO, b)
    q = parse_qs(urlparse(url).query)
    assert url.startswith(f"https://github.com/{REPO}/issues/new?")
    assert q["title"] == [b.titulo] and q["body"] == [b.cuerpo]
    largo = issues.Borrador(**{**b.__dict__, "cuerpo": "x" * 20000})
    assert len(issues.url_nuevo(REPO, largo)) <= issues.MAX_URL + 200
    assert issues.url_nuevo("", b) == "" and issues.url_nuevo("mal repo", b) == ""


class GhFalso:
    def __init__(self, sesion=True, abierto=None):
        self.sesion, self.abierto, self.llamadas = sesion, abierto, []

    def __call__(self, args, entrada=None):
        self.llamadas.append((args, entrada))
        if args[:2] == ["auth", "status"]:
            return (0, "Logged in") if self.sesion else (1, "not logged")
        if args[:2] == ["issue", "list"]:
            return 0, json.dumps([{"number": self.abierto}] if self.abierto else [])
        if args[:2] == ["issue", "create"]:
            return 0, f"https://github.com/{REPO}/issues/42\n"
        if args[:2] == ["issue", "comment"]:
            return 0, f"https://github.com/{REPO}/issues/{self.abierto}#issuecomment-1\n"
        return 1, "?"

    def publicaciones(self):
        return [a for a, _ in self.llamadas if a[:2] in (["issue", "create"], ["issue", "comment"])]


def _borrador(tmp_path):
    return issues.redactar(tmp_path, "actualizacion", {"version": "0.9.3", "motivo": "no arranca"}, repo=REPO)


def test_sin_aprobacion_no_se_publica(tmp_path):
    b, gh, pedidas = _borrador(tmp_path), GhFalso(), []
    r = issues.publicar(tmp_path, b.id, aprobar=lambda t: pedidas.append(t) or False, gh=gh)
    assert r["ok"] is False and r["estado"] == "borrador"
    assert gh.publicaciones() == []
    assert pedidas and b.cuerpo in pedidas[0] and REPO in pedidas[0]  # el texto exacto


def test_con_aprobacion_se_publica_una_vez(tmp_path):
    b, gh = _borrador(tmp_path), GhFalso()
    r = issues.publicar(tmp_path, b.id, aprobar=lambda t: True, gh=gh)
    assert r == {"ok": True, "estado": "publicado", "url": f"https://github.com/{REPO}/issues/42"}
    (args, cuerpo), = [(a, e) for a, e in gh.llamadas if a[:2] == ["issue", "create"]]
    assert args[args.index("--title") + 1] == b.titulo and cuerpo == b.cuerpo
    assert issues.publicar(tmp_path, b.id, aprobar=lambda t: True, gh=gh)["estado"] == "publicado"
    assert len(gh.publicaciones()) == 1


def test_si_ya_hay_uno_igual_propone_comentar(tmp_path):
    b, gh, pedidas = _borrador(tmp_path), GhFalso(abierto=7), []
    r = issues.publicar(tmp_path, b.id, aprobar=lambda t: pedidas.append(t) or True, gh=gh)
    assert r["estado"] == "publicado" and "#issuecomment" in r["url"]
    assert gh.publicaciones() == [["issue", "comment", "7", "--repo", REPO, "--body-file", "-"]]
    assert "un comentario en el issue lasecre/lasecre#7" in pedidas[0]


def test_sin_gh_o_sin_repo(tmp_path):
    b = _borrador(tmp_path)
    with pytest.raises(issues.ErrorIssue, match="Abrir en GitHub"):
        issues.publicar(tmp_path, b.id, aprobar=lambda t: True, gh=GhFalso(sesion=False))
    sin = issues.redactar(tmp_path, "doctor", {"version": "1", "chequeos": ["x"]}, repo="")
    with pytest.raises(issues.ErrorIssue, match="repo"):
        issues.publicar(tmp_path, sin.id, aprobar=lambda t: True, gh=GhFalso())


def test_descartar(tmp_path):
    b = _borrador(tmp_path)
    assert issues.descartar(tmp_path, b.id)["estado"] == "descartado"
    with pytest.raises(issues.ErrorIssue):
        issues.publicar(tmp_path, b.id, aprobar=lambda t: True, gh=GhFalso())
    with pytest.raises(issues.ErrorIssue):
        issues.Borradores(tmp_path).leer("../../etc")


def test_la_vuelta_atras_de_una_actualizacion_deja_borrador(tmp_path, monkeypatch):
    from lasecre import actualizar as act
    from tests.test_actualizar import publicar as publicar_version

    ruta = tmp_path / "firmantes"
    ruta.write_text('lasecre namespaces="lasecre-version" ssh-ed25519 AAAA\n')
    monkeypatch.setattr(act, "firmantes", lambda env=None: ruta)
    a, falso = _montar(tmp_path)
    informes = []
    a.informar = informes.append
    publicar_version(falso, "0.3.0", 3)
    falso.sanas["0.3.0"] = "no_arranca"
    a.actualizar()
    assert informes and informes[0]["version"] == "0.3.0" and informes[0]["desde"] == "git-111"
    assert "no arranca" in informes[0]["motivo"]


def _montar(tmp_path):
    import os

    from lasecre import actualizar as act
    from tests import test_actualizar as ta

    base = tmp_path / "lasecre"
    disp = act.Disposicion(base)
    venv = base / "hermes" / ta.HERMES / "venv"
    (venv / "bin").mkdir(parents=True)
    (venv / "bin" / "python").write_text("")
    (base / "hermes" / ta.HERMES / ".listo").touch()
    v1 = disp.vdir("git-111")
    v1.mkdir(parents=True)
    (v1 / "VERSION.json").write_text(json.dumps({"version": "git-111"}))
    os.symlink(f"../../hermes/{ta.HERMES}/venv", v1 / ".hermes")
    disp.enlazar(disp.actual, "git-111")
    raiz = tmp_path / "estado"
    raiz.mkdir()
    falso = ta.Falso(tmp_path)
    falso.corriendo = "git-111"
    act.cambiar(raiz, fuente=ta.FUENTE)
    return act.Actualizador(raiz=raiz, perfil=tmp_path / "perfil", disp=disp, sistema=falso,
                            opciones=act.Opciones(arranque_s=5, ventana_s=3, paso_s=1)), falso


# --- la API ------------------------------------------------------------------------------------


def test_api(tmp_path, monkeypatch):
    monkeypatch.setattr(issues, "repo_defecto", lambda ruta=None: REPO)
    monkeypatch.setattr(issues, "gh_con_sesion", lambda gh=None: True)
    b = _borrador(tmp_path)
    codigo, datos = issues_cli.manejar("GET", "/api/issues", tmp_path)
    assert codigo == 200 and datos["gh"] is True and datos["repo"] == REPO
    (uno,) = datos["borradores"]
    assert uno["id"] == b.id and uno["abrir_en_github"].startswith(f"https://github.com/{REPO}/issues/new?")
    lanzadas = []
    codigo, datos = issues_cli.manejar("POST", f"/api/issues/{b.id}/publicar", tmp_path,
                                       lanzar=lambda id_: lanzadas.append(id_) or (0, ""))
    assert codigo == 202 and lanzadas == [b.id] and "sí" in datos["detalle"]
    monkeypatch.setattr(issues, "gh_con_sesion", lambda gh=None: False)
    assert issues_cli.manejar("POST", f"/api/issues/{b.id}/publicar", tmp_path, lanzar=lambda i: (0, ""))[0] == 409
    assert issues_cli.manejar("POST", f"/api/issues/{b.id}/descartar", tmp_path)[1]["estado"] == "descartado"
    assert issues_cli.manejar("GET", "/api/issues", tmp_path)[1]["borradores"] == []
    assert issues_cli.manejar("GET", "/api/issues/nada", tmp_path)[0] == 404


def test_lanzar_publicar_es_una_unidad_transitoria():
    ordenes = []
    issues_cli.lanzar_publicar("abcdef123456", ejecutar=lambda o: ordenes.append(o) or (0, ""))
    (o,) = ordenes
    assert o[:4] == ["systemd-run", "--user", "--collect", "--unit=lasecre-issue-abcdef123456"]
    assert o[-4:] == ["lasecre.cli", "issues", "publicar", "abcdef123456"]


@pytest.mark.parametrize("metodo, ruta", [("GET", "/api/issues"), ("POST", "/api/issues/abcdef123456/publicar"),
                                          ("POST", "/api/issues/abcdef123456/descartar")])
@pytest.mark.parametrize("cabeceras", range(len(SIN_AUTH)))
def test_api_sin_las_dos_llaves_es_403(caja, metodo, ruta, cabeceras):
    lanzadas = []
    caja.puente.lanzar_issue = {"lanzar": lambda id_: lanzadas.append(id_) or (0, "")}
    codigo, _, _ = pedir(caja, metodo, ruta, {} if metodo == "POST" else None, dict(SIN_AUTH[cabeceras]))
    assert codigo == 403 and lanzadas == []


def test_api_por_http(caja, monkeypatch):
    monkeypatch.setattr(issues, "repo_defecto", lambda ruta=None: REPO)
    monkeypatch.setattr(issues, "gh_con_sesion", lambda gh=None: True)
    b = issues.redactar(caja.raiz, "usuario", {"version": "1", "descripcion": "falla"}, repo=REPO)
    lanzadas = []
    caja.puente.lanzar_issue = {"lanzar": lambda id_: lanzadas.append(id_) or (0, "")}
    assert pedir(caja, "GET", "/api/issues")[1]["borradores"][0]["id"] == b.id
    codigo, datos, _ = pedir(caja, "POST", f"/api/issues/{b.id}/publicar", {})
    assert codigo == 202 and lanzadas == [b.id]


def test_repo_por_defecto(tmp_path):
    f = tmp_path / "issues.json"
    f.write_text('{"cuenta": "", "repo": ""}')
    assert issues.repo_defecto(f) == ""
    f.write_text('{"cuenta": "ana", "repo": ""}')
    assert issues.repo_defecto(f) == "ana/lasecre"
    f.write_text('{"cuenta": "ana", "repo": "otra/cosa"}')
    assert issues.repo_defecto(f) == "otra/cosa"


def test_esto_fallo_deja_un_borrador_sin_nada_personal(tmp_path, monkeypatch):
    monkeypatch.setattr(issues, "repo_defecto", lambda *a, **k: REPO)
    b = issues_cli.redactar_de_fallo(tmp_path, "no me lee el correo de marta@ejemplo.com", "0.9.3")
    assert b is not None and b.tipo == "usuario" and b.repo == REPO
    assert "marta@ejemplo.com" not in b.cuerpo and "[correo]" in b.cuerpo
    # el mismo motivo en la misma versión no se repite; otro motivo sí es otro borrador
    assert issues_cli.redactar_de_fallo(tmp_path, "no me lee el correo de marta@ejemplo.com", "0.9.3") is None
    assert issues_cli.redactar_de_fallo(tmp_path, "la bandeja sale vacía", "0.9.3") is not None
    assert issues_cli.redactar_de_fallo(tmp_path, None, "0.9.3") is not None


def test_url_del_aviso_cabe_en_2000(tmp_path):
    b = issues.redactar(tmp_path, "usuario", {"version": "1", "descripcion": "la bandeja falla " * 85}, repo=REPO)
    assert len(issues.url_nuevo(REPO, b)) > 2000
    corta = issues.url_nuevo(REPO, b, maximo=issues_cli.MAX_URL_AVISO)
    assert len(corta) <= issues_cli.MAX_URL_AVISO
    assert "(recortado)" in parse_qs(urlparse(corta).query)["body"][0]
