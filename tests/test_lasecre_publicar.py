"""`scripts/lasecre-publicar` contra la verificación de `lasecre.actualizar`, con ssh-keygen de verdad."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from lasecre import actualizar as act

RAIZ = Path(__file__).resolve().parent.parent
PUBLICAR = RAIZ / "scripts" / "lasecre-publicar"
HERMES = "0957277f2f468bac22bbfcfa7c43029858c9597e"

pytestmark = pytest.mark.skipif(shutil.which("ssh-keygen") is None, reason="sin ssh-keygen")


def _clave(tmp_path: Path, nombre: str) -> Path:
    ruta = tmp_path / nombre
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", nombre, "-f", str(ruta)], check=True)
    return ruta


@pytest.fixture
def arbol(tmp_path):
    a = tmp_path / "arbol"
    (a / "config" / "lasecre").mkdir(parents=True)
    (a / "lasecre").mkdir()
    (a / "config" / "lasecre" / "hermes.commit").write_text(HERMES + "\n")
    (a / "lasecre" / "migrar.py").write_text("ESQUEMA = 3\n")
    (a / "pyproject.toml").write_text('[project]\nname = "lasecre"\nversion = "0.9.0"\n')
    return a


def _publicar(*args: str) -> dict:
    r = subprocess.run([sys.executable, str(PUBLICAR), *args], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_publicar_y_verificar(tmp_path, arbol, monkeypatch):
    clave = _clave(tmp_path, "buena")
    salida = tmp_path / "versiones"
    r = _publicar("--canal", "nightly", "--clave", str(clave), "--salida", str(salida), "--arbol", str(arbol),
                  "--secuencia", "7")
    assert r["esquema"] == 3 and r["version"].startswith("0.9.0-nightly.")
    firmantes = tmp_path / "firmantes"
    firmantes.write_text(subprocess.run([sys.executable, str(PUBLICAR), "firmante", f"{clave}.pub"],
                                        capture_output=True, text=True, check=True).stdout)
    monkeypatch.setattr(act, "firmantes", lambda env=None: firmantes)
    indice = json.loads((salida / "canales" / "nightly.json").read_text())
    manifiesto = (salida / "canales" / indice["manifiesto"]).resolve()
    datos, firma = manifiesto.read_bytes(), Path(f"{manifiesto}.sig").read_bytes()
    a = act.Actualizador(raiz=tmp_path / "e", perfil=tmp_path / "p", disp=act.Disposicion(tmp_path / "d"))
    a.verificar(datos, firma)  # buena: no lanza
    m = act.Manifiesto.de_json(datos, base=manifiesto.as_uri())
    assert m.hermes == HERMES and m.secuencia == 7 and m.canal == "nightly"
    assert (salida / f"{m.version}.tar.gz").exists()
    with pytest.raises(act.ErrorActualizar, match="firma"):
        a.verificar(datos.replace(b'"secuencia": 7', b'"secuencia": 9'), firma)

    intrusa = _clave(tmp_path, "intrusa")
    _publicar("--canal", "nightly", "--clave", str(intrusa), "--salida", str(tmp_path / "otra"),
              "--arbol", str(arbol), "--version", "0.9.9")
    with pytest.raises(act.ErrorActualizar, match="firma"):
        a.verificar((tmp_path / "otra" / "0.9.9.json").read_bytes(),
                    (tmp_path / "otra" / "0.9.9.json.sig").read_bytes())


@pytest.mark.skipif(not Path("/dev/shm").is_dir() or shutil.which("shred") is None, reason="sin /dev/shm o shred")
def test_clave_desde_pw_en_memoria_y_borrada(tmp_path, arbol, monkeypatch):
    import base64
    import os

    clave = _clave(tmp_path, "de-pw")
    privada = clave.read_bytes()
    pw = tmp_path / "pw"
    pw.write_text("#!/bin/sh\n"
                  f"[ \"$1 $2 $3\" = 'get lasecre-firma-versiones --stdout' ] || exit 1\n"
                  f"echo '{base64.b64encode(privada).decode()}'\n")
    pw.chmod(0o755)
    antes = set(os.listdir("/dev/shm"))
    salida = tmp_path / "versiones"
    r = subprocess.run([sys.executable, str(PUBLICAR), "--canal", "estable", "--clave-pw", "--salida", str(salida),
                        "--arbol", str(arbol), "--version", "1.0.0", "--secuencia", "3"],
                       capture_output=True, text=True, env={**os.environ, "LASECRE_PW": str(pw)})
    assert r.returncode == 0, r.stderr
    trozo = privada.decode().splitlines()[2][:20]
    assert trozo not in r.stdout + r.stderr
    assert not [f for f in set(os.listdir("/dev/shm")) - antes if f.startswith("lasecre-firma-")]
    firmantes = tmp_path / "firmantes"
    firmantes.write_text(subprocess.run([sys.executable, str(PUBLICAR), "firmante", f"{clave}.pub"],
                                        capture_output=True, text=True, check=True).stdout)
    monkeypatch.setattr(act, "firmantes", lambda env=None: firmantes)
    a = act.Actualizador(raiz=tmp_path / "e", perfil=tmp_path / "p", disp=act.Disposicion(tmp_path / "d"))
    a.verificar((salida / "1.0.0.json").read_bytes(), (salida / "1.0.0.json.sig").read_bytes())

    r = subprocess.run([sys.executable, str(PUBLICAR), "--canal", "estable", "--clave-pw", "otra-entrada",
                        "--salida", str(tmp_path / "x"), "--arbol", str(arbol)],
                       capture_output=True, text=True, env={**os.environ, "LASECRE_PW": str(pw)})
    assert r.returncode == 1 and "otra-entrada" in r.stderr


def test_firmantes_del_repo_tienen_la_clave_del_autor():
    texto = (RAIZ / "config" / "lasecre" / "firmantes").read_text()
    lineas = [l for l in texto.splitlines() if l.strip() and not l.startswith("#")]
    assert lineas == ['lasecre namespaces="lasecre-version" ssh-ed25519 '
                      'AAAAC3NzaC1lZDI1NTE5AAAAIDDP8Ze1IOnFVsEEbgu0D7L56YH+wLehEX0tl9UAcXTJ']
    instalador = (RAIZ / "scripts" / "instalar.sh").read_text()
    assert f"FIRMANTES_DEFECTO='{lineas[0]}'" in instalador


def test_el_instalador_baja_por_defecto_las_versiones_firmadas_del_repo_publico():
    """Sin LASECRE_FUENTE, un amigo instala la última estable firmada y queda con
    actualizaciones; `LASECRE_FUENTE=` (vacía) vuelve a instalar desde git."""
    instalador = (RAIZ / "scripts" / "instalar.sh").read_text()
    assert ('LASECRE_FUENTE="${LASECRE_FUENTE-https://raw.githubusercontent.com/'
            'nicorosaless/lasecre/versiones/}"') in instalador
