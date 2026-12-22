"""`lasecre.actualizar`: instalar a prueba, volver atrás solo, canales y firmas.

El sistema es falso (`Falso`): systemd, red, ssh-keygen y las órdenes `secre`
de cada versión se simulan. La prueba de verdad, con systemd y firmas reales,
es `pruebas/limpia/actualizar.sh`.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import subprocess
import tarfile
import time
from pathlib import Path

import pytest

from lasecre import actualizar as act
from lasecre import actualizar_cli
from lasecre import migrar

HERMES = "0957277f2f468bac22bbfcfa7c43029858c9597e"
FUENTE = "http://versiones.prueba/"


def tarball(archivos: dict[str, str]) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as t:
        for nombre, texto in archivos.items():
            datos = texto.encode()
            info = tarfile.TarInfo(nombre)
            info.size = len(datos)
            info.mode = 0o644
            t.addfile(info, io.BytesIO(datos))
    return buf.getvalue()


class Falso(act.Sistema):
    """Una máquina simulada. `sanas[v]`: cómo sale la versión v al arrancar."""

    def __init__(self, raiz: Path) -> None:
        super().__init__(env={"HOME": str(raiz), "PATH": "/usr/bin"})
        self.raiz = raiz
        self.urls: dict[str, bytes] = {}
        self.firma_ok = True
        self.sanas: dict[str, str] = {}    # "ok" | "no_arranca" | "se_cae" | "sin_salud" | "sin_plugin"
        self.migraciones: dict[str, str] = {}  # versión → fichero que escribe su migración
        self.corriendo: str = ""
        self.reinicios = 0
        self.t = 0.0
        self.ordenes: list[list[str]] = []

    def bajar(self, url, tope=act.TOPE_DESCARGA):
        if url not in self.urls:
            raise act.ErrorActualizar(f"no puedo bajar {url} (HTTPError)")
        return self.urls[url]

    def ejecutar(self, orden, *, env=None, entrada=None, cwd=None, timeout=900):
        self.ordenes.append(list(orden))
        if orden[0] == "ssh-keygen":
            return (0 if self.firma_ok else 255), ""
        if orden[:2] == ["git", "-C"] or orden[0].endswith("uv"):
            if orden[0].endswith("uv") and orden[1] == "venv":
                venv = Path(orden[orden.index("venv") + 2])
                (venv / "bin").mkdir(parents=True, exist_ok=True)
                (venv / "bin" / "python").write_text("")
            return 0, ""
        version = Path((env or {}).get("PYTHONPATH", "")).name
        if "-c" in orden:
            return 0, ""
        args = orden[orden.index("lasecre.cli") + 1:] if "lasecre.cli" in orden else []
        if args == ["migrar"]:
            if version in self.migraciones:
                (Path(env["SECRETARIA_RAIZ_ESTADO"]) / self.migraciones[version]).write_text("migrado")
            return 0, '{"ok": true}'
        if args == ["setup", "servicios"]:
            self.corriendo, self.reinicios = version, 0
            return 0, '{"ok": true}'
        if args == ["doctor"]:
            return 0, json.dumps({"ok": True, "chequeos": [{"id": "modelo", "ok": False, "nivel": "error"}]})
        return 0, ""

    def _como(self) -> str:
        return self.sanas.get(self.corriendo, "ok")

    def unidad(self, nombre):
        como = self._como()
        if como == "se_cae" and self.t > 5:
            self.reinicios += 1
        return {"activa": como != "no_arranca", "reinicios": self.reinicios, "pid": 42}

    def cwd(self, pid):
        return str(self.raiz / "lasecre" / "versiones" / self.corriendo)

    def salud(self, puerto, huella=None):
        return self._como() in ("ok", "se_cae", "sin_plugin")

    def plugin(self, raiz, pid):
        """El gateway reiniciado arranca con el plugin, salvo «sin_plugin»."""
        return self._como() != "sin_plugin"

    def esperar(self, segundos):
        self.t += segundos

    def reloj(self):
        return self.t


@pytest.fixture
def maquina(tmp_path):
    base = tmp_path / "lasecre"
    disp = act.Disposicion(base)
    venv = base / "hermes" / HERMES / "venv"
    (venv / "bin").mkdir(parents=True)
    (venv / "bin" / "python").write_text("")
    (base / "hermes" / HERMES / ".listo").touch()
    v1 = disp.vdir("git-111")
    v1.mkdir(parents=True)
    (v1 / "VERSION.json").write_text(json.dumps({"version": "git-111", "origen": "git"}))
    os.symlink(f"../../hermes/{HERMES}/venv", v1 / ".hermes")
    disp.enlazar(disp.actual, "git-111")
    raiz = tmp_path / "estado"
    raiz.mkdir()
    perfil = tmp_path / "perfil"
    perfil.mkdir()
    (perfil / "config.yaml").write_text("modelo: x\n")
    falso = Falso(tmp_path)
    falso.corriendo = "git-111"
    act.cambiar(raiz, fuente=FUENTE, canal="estable")
    a = act.Actualizador(raiz=raiz, perfil=perfil, disp=disp, sistema=falso,
                         opciones=act.Opciones(arranque_s=30, ventana_s=20, paso_s=1, espera_ocupada_s=180))
    return a, falso


def publicar(falso: Falso, version: str, secuencia: int, canal: str = "estable", esquema: int = 0,
             tar: bytes | None = None, sha: str | None = None) -> None:
    tar = tar or tarball({"lasecre/__init__.py": "", "LEEME": version})
    manifiesto = {"version": version, "canal": canal, "secuencia": secuencia, "commit": "c" * 40,
                  "hermes": HERMES, "esquema": esquema,
                  "tarball": {"url": f"{version}.tar.gz", "sha256": sha or hashlib.sha256(tar).hexdigest()}}
    falso.urls[f"{FUENTE}{version}.json"] = json.dumps(manifiesto).encode()
    falso.urls[f"{FUENTE}{version}.json.sig"] = b"firma"
    falso.urls[f"{FUENTE}{version}.tar.gz"] = tar
    falso.urls[f"{FUENTE}canales/{canal}.json"] = json.dumps({"manifiesto": f"../{version}.json"}).encode()


@pytest.fixture(autouse=True)
def firmantes_de_prueba(tmp_path, monkeypatch):
    ruta = tmp_path / "firmantes"
    ruta.write_text('lasecre namespaces="lasecre-version" ssh-ed25519 AAAAprueba\n')
    monkeypatch.setattr(act, "firmantes", lambda env=None: ruta)


def test_actualiza_a_una_version_sana(maquina):
    a, falso = maquina
    publicar(falso, "0.2.0", 2)
    r = a.actualizar()
    assert r["ok"] and r["resultado"] == "hecho", r
    assert a.disp.apunta(a.disp.actual) == "0.2.0"
    assert a.disp.apunta(a.disp.anterior) == "git-111"
    assert falso.corriendo == "0.2.0"
    v2 = a.disp.vdir("0.2.0")
    assert (v2 / "LEEME").read_text() == "0.2.0"
    assert json.loads((v2 / "VERSION.json").read_text())["secuencia"] == 2
    assert os.readlink(v2 / ".hermes") == f"../../hermes/{HERMES}/venv"
    assert not os.access(v2 / "LEEME", os.W_OK)
    assert a.estado().ultimo["resultado"] == "hecho"
    assert a.actualizar()["resultado"] == "al_dia"


@pytest.mark.parametrize("como, motivo", [
    ("no_arranca", "no arranca"),
    ("se_cae", "se reinicia sola"),
    ("sin_salud", "/salud no responde"),
])
def test_si_la_salud_falla_vuelve_atras_y_la_marca(maquina, como, motivo):
    a, falso = maquina
    avisos = []
    a.avisar = avisos.append
    publicar(falso, "0.3.0", 3)
    falso.sanas["0.3.0"] = como
    r = a.actualizar()
    assert not r["ok"] and r["resultado"] == "vuelta_atras"
    assert motivo in r["motivo"]
    assert a.disp.apunta(a.disp.actual) == "git-111"
    assert falso.corriendo == "git-111"
    assert a.estado().malas == ["0.3.0"]
    assert "he vuelto a git-111" in avisos[-1]
    # Antes de arrancar la de antes, se limpia el start-limit-hit que deja la rota.
    reinicio = [o for o in falso.ordenes if o[1:3] == ["--user", "restart"]][-1]
    limpia = [o for o in falso.ordenes if o[1:3] == ["--user", "reset-failed"]][-1]
    assert falso.ordenes.index(limpia) < falso.ordenes.index(reinicio)
    assert a.actualizar()["resultado"] == "al_dia"  # no reintenta la mala


def test_una_version_nueva_tras_una_mala_si_se_instala(maquina):
    a, falso = maquina
    publicar(falso, "0.3.0", 3)
    falso.sanas["0.3.0"] = "no_arranca"
    a.actualizar()
    publicar(falso, "0.3.1", 4)
    assert a.actualizar()["resultado"] == "hecho"
    assert a.disp.apunta(a.disp.anterior) == "git-111"


def test_esquema_nuevo_que_falla_restaura_la_instantanea(maquina):
    a, falso = maquina
    (a.raiz / "datos.json").write_text("antes")
    publicar(falso, "0.4.0", 4, esquema=1)
    falso.migraciones["0.4.0"] = "migrado-0.4.0"
    falso.sanas["0.4.0"] = "no_arranca"
    r = a.actualizar()
    assert r["resultado"] == "vuelta_atras"
    assert not (a.raiz / "migrado-0.4.0").exists()
    assert (a.raiz / "datos.json").read_text() == "antes"
    assert a.estado().malas == ["0.4.0"]  # el estado del actualizador sobrevive a la restauración


def test_esquema_nuevo_sano_migra_y_guarda_la_instantanea(maquina):
    a, falso = maquina
    publicar(falso, "0.4.0", 4, esquema=1)
    falso.migraciones["0.4.0"] = "migrado-0.4.0"
    assert a.actualizar()["resultado"] == "hecho"
    assert (a.raiz / "migrado-0.4.0").exists()
    assert (a.disp.base / "instantaneas" / "git-111" / "perfil" / "config.yaml").exists()


def test_sin_esquema_nuevo_no_hay_instantanea(maquina):
    a, falso = maquina
    publicar(falso, "0.2.0", 2)
    a.actualizar()
    assert not (a.disp.base / "instantaneas").exists()


def test_firma_mala_no_toca_nada(maquina):
    a, falso = maquina
    publicar(falso, "0.2.0", 2)
    falso.firma_ok = False
    r = a.actualizar()
    assert not r["ok"] and "firma" in r["detalle"]
    assert a.disp.apunta(a.disp.actual) == "git-111"
    assert not a.disp.vdir("0.2.0").exists()


def test_hash_del_tarball_distinto(maquina):
    a, falso = maquina
    publicar(falso, "0.2.0", 2, sha="0" * 64)
    r = a.actualizar()
    assert not r["ok"] and "hash" in r["motivo"]
    assert a.disp.apunta(a.disp.actual) == "git-111"
    assert not a.disp.vdir("0.2.0").exists()


def test_no_baja_de_version_al_cambiar_de_canal(maquina):
    a, falso = maquina
    act.cambiar(a.raiz, canal="nightly")
    publicar(falso, "0.5.0-nightly.1", 10, canal="nightly")
    publicar(falso, "0.4.0", 4, canal="estable")
    assert a.actualizar()["version"] == "0.5.0-nightly.1"
    act.cambiar(a.raiz, canal="estable")
    assert a.actualizar()["resultado"] == "al_dia"
    assert a.disp.apunta(a.disp.actual) == "0.5.0-nightly.1"
    publicar(falso, "0.5.0", 11, canal="estable")
    assert a.actualizar()["version"] == "0.5.0"


def test_el_indice_no_puede_mezclar_canales(maquina):
    a, falso = maquina
    publicar(falso, "0.5.0-nightly.1", 10, canal="nightly")
    falso.urls[f"{FUENTE}canales/estable.json"] = falso.urls[f"{FUENTE}canales/nightly.json"]
    r = a.actualizar()
    assert not r["ok"] and "nightly" in r["detalle"]


def test_sin_fuente(maquina):
    a, falso = maquina
    act.cambiar(a.raiz, fuente="")
    r = a.actualizar()
    assert not r["ok"] and "fuente" in r["detalle"]


def test_noche_respeta_automatico_y_ocupada(maquina):
    a, falso = maquina
    publicar(falso, "0.2.0", 2)
    act.cambiar(a.raiz, automatico=False)
    assert a.actualizar(noche=True)["resultado"] == "apagada"
    assert a.actualizar()["resultado"] == "hecho"  # a mano sí

    publicar(falso, "0.2.1", 3)
    act.cambiar(a.raiz, automatico=True)
    (a.raiz / "chat.sqlite3").write_text("")
    r = a.actualizar(noche=True)
    assert r["resultado"] == "aplazada"
    assert falso.t >= 180  # esperó lo configurado antes de rendirse
    assert a.disp.apunta(a.disp.actual) == "0.2.0"
    hace_rato = time.time() - 3600
    os.utime(a.raiz / "chat.sqlite3", (hace_rato, hace_rato))
    assert a.actualizar(noche=True)["resultado"] == "hecho"


def test_poda_versiones_viejas(maquina):
    a, falso = maquina
    for i, v in enumerate(("0.2.0", "0.3.0", "0.4.0"), start=2):
        publicar(falso, v, i)
        assert a.actualizar()["resultado"] == "hecho"
    assert sorted(p.name for p in a.disp.versiones.iterdir()) == ["0.3.0", "0.4.0"]


def test_volver_a_mano(maquina):
    a, falso = maquina
    publicar(falso, "0.2.0", 2)
    a.actualizar()
    r = a.volver()
    assert r["ok"]
    assert a.disp.apunta(a.disp.actual) == "git-111"
    assert a.disp.apunta(a.disp.anterior) == "0.2.0"
    assert falso.corriendo == "git-111"


def test_un_doctor_que_empeora_cuenta_como_fallo(maquina, monkeypatch):
    a, falso = maquina
    publicar(falso, "0.2.0", 2)
    original = a._doctor_errores
    monkeypatch.setattr(a, "_doctor_errores",
                        lambda vdir: {"modelo", "salud"} if vdir.name == "0.2.0" else original(vdir))
    r = a.actualizar()
    assert r["resultado"] == "vuelta_atras" and "salud" in r["motivo"]


def test_manifiesto_mal_formado():
    with pytest.raises(act.ErrorActualizar):
        act.Manifiesto.de_json(b'{"version": "../x"}')
    with pytest.raises(act.ErrorActualizar, match="canal"):
        act.Manifiesto.de_json(json.dumps({
            "version": "1", "canal": "beta", "secuencia": 1, "commit": "c", "hermes": HERMES,
            "tarball": {"url": "x", "sha256": "0" * 64}}).encode())


def test_hermes_id_igual_que_el_instalador(tmp_path):
    a = tmp_path / "0001-a.patch"
    b = tmp_path / "0002-b.patch"
    a.write_text("uno\n")
    b.write_text("dos\n")
    esperado = subprocess.run(["bash", "-c", f"cat {a} {b} | sha256sum | cut -c1-8"],
                              capture_output=True, text=True).stdout.strip()
    assert act.hermes_id(HERMES, [a, b]) == f"{HERMES}-{esperado}"
    assert act.hermes_id(HERMES, []) == HERMES


def test_firmantes_vacio_es_none(tmp_path, monkeypatch):
    monkeypatch.undo()
    vacio = tmp_path / "cfg" / "lasecre" / "firmantes"
    vacio.parent.mkdir(parents=True)
    vacio.write_text("# nada\n")
    monkeypatch.setattr(act, "_FIRMANTES_REPO", tmp_path / "no-existe")
    assert act.firmantes({"XDG_CONFIG_HOME": str(tmp_path / "cfg")}) is None
    vacio.write_text('lasecre namespaces="lasecre-version" ssh-ed25519 AAAA\n')
    assert act.firmantes({"XDG_CONFIG_HOME": str(tmp_path / "cfg")}) == vacio


def test_cli(maquina):
    a, falso = maquina
    assert actualizar_cli.ejecutar(["--canal", "nightly", "--automatico", "no"], a)["canal"] == "nightly"
    est = a.estado()
    assert est.canal == "nightly" and est.automatico is False
    assert actualizar_cli.ejecutar(["--canal", "beta"], a)["ok"] is False
    r = actualizar_cli.ejecutar(["--en-segundo-plano"], a)
    assert r["ok"] and (a.raiz / actualizar_cli.MARCA_AHORA).exists()
    assert ["--user", "start", "--no-block", actualizar_cli.UNIDAD] == falso.ordenes[-1][1:]
    publicar(falso, "0.5.0-nightly.1", 10, canal="nightly")
    r = actualizar_cli.ejecutar(["--noche"], a)  # la marca manda aunque «automático» esté apagado
    assert r["resultado"] == "hecho"
    assert not (a.raiz / actualizar_cli.MARCA_AHORA).exists()


def test_migrar(tmp_path):
    hechas = []
    migs = {1: lambda r: hechas.append(1), 2: lambda r: hechas.append(2)}
    assert migrar.migrar(tmp_path, hasta=2, migraciones=migs)["migraciones"] == [1, 2]
    assert migrar.leido(tmp_path) == 2
    assert migrar.migrar(tmp_path, hasta=2, migraciones=migs)["migraciones"] == []
    assert migrar.migrar(tmp_path, hasta=1, migraciones=migs)["ok"] is False
    assert migrar.migrar(tmp_path / "otra", hasta=1, migraciones={})["ok"] is False


def test_doctor_avisa_sin_fuente_sin_fallar(tmp_path, monkeypatch):
    from lasecre import doctor

    class Ent:
        raiz = tmp_path

    c = doctor._actualizar(Ent())
    assert c["ok"] is False and c["nivel"] == "aviso" and "fuente" in c["detalle"]
    act.cambiar(tmp_path, fuente="http://x/")
    assert doctor._actualizar(Ent())["ok"] is True  # firmantes_de_prueba
    est = act.Estado.leer(tmp_path)
    est.historial.append({"version": "0.3.0", "resultado": "vuelta_atras", "motivo": "no arranca"})
    est.guardar(tmp_path)
    c = doctor._actualizar(Ent())
    assert c["nivel"] == "aviso" and "0.3.0" in c["detalle"] and "no arranca" in c["detalle"]


def test_hermes_instala_las_dependencias_extra_compartidas_con_el_instalador(maquina, tmp_path):
    """Las de config/lasecre/dependencias-extra.txt, como scripts/instalar.sh; antes solo ddgs."""
    a, falso = maquina
    config = tmp_path / "v" / "config" / "lasecre"
    (config / "hermes-parches").mkdir(parents=True)
    (config / "dependencias-extra.txt").write_text("# comentario\nddgs\ntrafilatura  # texto\n\nreadability-lxml\n")
    a.hermes("c" * 40, config / "hermes-parches")
    pips = [o for o in falso.ordenes if "pip" in o]
    assert pips[-1][-3:] == ["ddgs", "trafilatura", "readability-lxml"]
    assert not any("ddgs" in o for o in pips[:-1])
    # Ya preparado y con la misma lista: no se vuelve a instalar nada.
    antes = len(falso.ordenes)
    a.hermes("c" * 40, config / "hermes-parches")
    assert len(falso.ordenes) == antes
    # Una versión con otra lista: se instala en el Hermes que ya estaba.
    (config / "dependencias-extra.txt").write_text("ddgs\notro-paquete\n")
    a.hermes("c" * 40, config / "hermes-parches")
    assert falso.ordenes[-1][-2:] == ["ddgs", "otro-paquete"]


def test_la_lista_del_repo_es_la_que_lee_el_instalador():
    lista = act.dependencias_extra(act._REPO / "config" / "lasecre")
    assert lista == ["ddgs", "trafilatura", "readability-lxml"]
    assert "dependencias-extra.txt" in (act._REPO / "scripts" / "instalar.sh").read_text()
