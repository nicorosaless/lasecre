"""`scripts/instalar.sh` en macOS: bash 3.2, herramientas BSD, sin sudo ni systemd.

El instalador entero se prueba en un Mac de verdad y en Ubuntu con Docker
(`pruebas/limpia/instalador.sh`); aquí, lo que se puede sin red: la sintaxis,
shellcheck si está, y el camino de macOS hasta bajar el código, con dobles de
`uname`, `git`, `launchctl`, `pmset`, `open` y Tailscale.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
INSTALAR = RAIZ / "scripts" / "instalar.sh"
BASH = shutil.which("bash") or "/bin/bash"


def test_sintaxis_de_bash():
    subprocess.run([BASH, "-n", str(INSTALAR)], check=True)


@pytest.mark.skipif(not shutil.which("shellcheck"), reason="sin shellcheck")
def test_shellcheck():
    r = subprocess.run(["shellcheck", "-s", "bash", "-S", "warning", str(INSTALAR)], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout


def test_nada_que_no_tenga_el_bash_32_de_macos():
    texto = "\n".join(l for l in INSTALAR.read_text().splitlines() if not l.lstrip().startswith("#"))
    for prohibido in (r"\bmapfile\b", r"\breadarray\b", r"declare -A", r"local -A", r"\$\{[^}]*(,,|\^\^)\}",
                      r"readlink -f", r"\bwait -n\b", r"&>>", r"\|&"):
        assert not re.search(prohibido, texto), prohibido
    # Lo de GNU, solo en su rama: `mv -T` en Linux y `sha256sum` si existe.
    assert texto.count("mv -Tf") == 1 and 'mv -fh "$2.tmp.$$" "$2"' in texto
    assert len(re.findall(r"sha256sum", texto)) == 2 and "shasum -a 256" in texto


def _doble(carpeta: Path, nombre: str, cuerpo: str) -> None:
    ruta = carpeta / nombre
    ruta.write_text("#!/bin/sh\n" + cuerpo + "\n")
    ruta.chmod(0o755)


@pytest.fixture
def mac(tmp_path):
    """Un PATH con solo lo justo: dobles de lo de macOS y enlaces a curl, tar, id, awk y cat."""
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    registro = tmp_path / "registro"
    for herramienta in ("curl", "tar", "id", "awk", "cat", "cut", "mkdir", "dirname"):
        destino = shutil.which(herramienta)
        if destino:
            (bin_ / herramienta).symlink_to(destino)
    _doble(bin_, "uname", 'echo Darwin')
    _doble(bin_, "git", f'echo "git $*" >>{registro}; [ "$1" = --version ] && echo "git version 2.50" && exit 0; exit 1')
    _doble(bin_, "launchctl", f'echo "launchctl $*" >>{registro}; exit 0')
    _doble(bin_, "pmset", 'printf " sleep                10\\n displaysleep         5\\n"')
    _doble(bin_, "uv", 'echo "uv 0.9.0"')
    _doble(bin_, "open", f'echo "open $*" >>{registro}')
    for prohibido in ("sudo", "loginctl", "systemctl", "apt-get"):
        _doble(bin_, prohibido, f'echo "PROHIBIDO {prohibido} $*" >>{registro}; exit 1')
    home = tmp_path / "home"
    home.mkdir()
    env = {"PATH": str(bin_), "HOME": str(home), "USER": "marta", "LASECRE_REPO": str(tmp_path / "no-existe.git"), "LASECRE_FUENTE": "",
           "TERM": "dumb"}
    return env, bin_, registro


def _instalar(env: dict) -> subprocess.CompletedProcess:
    return subprocess.run([BASH, str(INSTALAR)], env=env, capture_output=True, text=True, timeout=60,
                          stdin=subprocess.DEVNULL, start_new_session=True)  # sin /dev/tty: sin preguntas


def _registro(ruta: Path) -> str:
    return ruta.read_text() if ruta.exists() else ""


def test_mac_con_tailscale_llega_a_bajar_el_codigo_sin_sudo(mac):
    env, bin_, registro = mac
    _doble(bin_, "ts", f'echo "tailscale $*" >>{registro}; exit 0')
    r = _instalar({**env, "SECRE_TAILSCALE": str(bin_ / "ts")})
    salida = r.stdout + r.stderr
    assert r.returncode == 1
    assert "macOS con launchd: bien" in salida and "~/Library/LaunchAgents" in salida
    assert "se duerme a los 10 min" in salida
    assert f"Tailscale conectado ({bin_ / 'ts'})" in salida
    assert "No he podido bajar lasecre" in salida  # el paso siguiente: aquí no hay repo
    assert "PROHIBIDO" not in _registro(registro)
    assert "launchctl print gui/" in _registro(registro)


def test_mac_sin_tailscale_manda_a_la_app(mac):
    env, _, registro = mac
    r = _instalar(env)
    assert r.returncode == 1
    assert "tailscale.com/download/mac" in r.stdout and "Sin Tailscale" in r.stderr
    assert "PROHIBIDO" not in _registro(registro)


def test_mac_con_tailscale_sin_sesion_abre_la_app(mac):
    env, bin_, registro = mac
    _doble(bin_, "ts", f'echo "tailscale $*" >>{registro}; exit 1')
    r = _instalar({**env, "SECRE_TAILSCALE": str(bin_ / "ts")})
    assert r.returncode == 1 and "sigue sin sesión" in r.stderr
    hecho = _registro(registro)
    assert "open -a Tailscale" in hecho and "tailscale up" in hecho and "PROHIBIDO" not in hecho


def test_mac_sin_herramientas_de_xcode(mac):
    env, bin_, registro = mac
    _doble(bin_, "git", "exit 1")
    _doble(bin_, "xcode-select", f'echo "xcode-select $*" >>{registro}')
    r = _instalar(env)
    assert r.returncode == 1 and "xcode-select --install" in r.stderr
    assert "xcode-select --install" in _registro(registro)


@pytest.mark.skipif(os.uname().sysname != "Linux", reason="la rama de Linux")
def test_otro_sistema_no_se_instala(mac):
    env, bin_, _ = mac
    _doble(bin_, "uname", "echo FreeBSD")
    r = _instalar(env)
    assert r.returncode == 1 and "Linux o macOS" in r.stderr
