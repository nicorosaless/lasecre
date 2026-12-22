"""`secre`: el escritorio, el computer use y las órdenes de los módulos desde cualquier hilo.

Es el respaldo del MCP global para los harness que no lo cargan (y para Codex y
Cursor con `cua`, cuyo esquema pesa 155 KB). La salida es siempre una línea de
JSON. El dueño de la reserva es el directorio del hilo: un worktree por hilo.

    secre tomar <motivo> | soltar | estado
    secre paso                   # consulta local literal por stdin
    secre cua-paso [json]        # sin argumento, lee el paso por stdin
    secre cua-secuencia          # JSON por stdin: nombre y pasos opcionales
    secre cua-memoria listar | revocar <id>
    secre cua <herramienta> [json]  # una tool de cua-driver en el display :0
    secre setup <paso> [opciones]   # estado, dueno, modelo, composio, apps, modulos, servicios, emparejar, apns
    secre emparejar                 # el QR para el iPhone, en la terminal
    secre doctor [--a-fondo]        # ¿está la instancia sana?
    secre actualizar [--ahora|--volver|--canal …]   # versión nueva, a prueba
    secre lector [--sin-modelo]     # lee el correo y el calendario conectados (su timer)
    secre noche [--dry-run]         # consolida la memoria del día (su timer)
    secre issues [redactar|publicar <id>|descartar <id>]   # informes de fallos para GitHub

`setup` y `doctor` son los del contrato v1 §4 (`docs/onboarding/contrato-v1.md`):
salen con 0 si `ok` y no cargan `servicio` ni `cua`. `--clave-stdin` lee la
clave de la primera línea de stdin; nunca se imprime.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

USO = __doc__.split("\n\n", 2)[2]


def uso() -> str:
    """La ayuda, con las órdenes que traen los módulos instalados (`Modulo.uso`)."""
    from lasecre import modulo

    extra = [f"    {linea}" for m in modulo.MODULOS.values() for linea in m.uso]
    if not extra:
        return USO
    cabeza, _, cola = USO.partition("\n\n")
    return cabeza + "\n" + "\n".join(extra) + "\n\n" + cola


def _orden_de_modulo(servicio, orden: str, resto: list[str]) -> dict | None:
    from lasecre import modulo

    for m in modulo.MODULOS.values():
        if m.ordenes is not None:
            salida = m.ordenes(servicio, orden, resto)
            if salida is not None:
                return salida
    return None


def dueno_por_defecto(cwd: Path) -> str:
    try:
        raiz = subprocess.run(
            ["git", "-C", str(cwd), "rev-parse", "--show-toplevel"],
            capture_output=True, text=True, check=True,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        raiz = str(cwd)
    return f"hilo:{Path(raiz).name}"


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] in {"-h", "--help"}:
        print(uso(), file=sys.stderr)
        return 2
    if args[0] == "setup":
        return _setup(args[1:])
    if args[0] == "doctor":
        return _doctor(args[1:])
    if args[0] == "emparejar":
        return _emparejar(args[1:])
    if args[0] == "actualizar":
        from lasecre import actualizar_cli
        return actualizar_cli.main(args[1:])
    if args[0] == "issues":
        from lasecre import issues_cli
        return issues_cli.main(args[1:])
    if args[0] == "lector":
        from lasecre import lector
        return lector.main(args[1:])
    if args[0] == "noche":
        from lasecre import noche
        return noche.main(args[1:])
    if args[0] == "migrar" and len(args) == 1:
        from lasecre import migrar, setup
        return migrar.main(setup.Entorno.desde_os().raiz)
    # Perezoso: `setup` y `doctor` corren en una máquina limpia, sin lo que trae `servicio`.
    from lasecre.servicio import VAR_DUENO_ESCRITORIO, Servicio

    os.environ.setdefault(VAR_DUENO_ESCRITORIO, dueno_por_defecto(Path.cwd()))
    orden, resto = args[0], args[1:]
    with Servicio() as servicio:
        salida = _orden_de_modulo(servicio, orden, resto)
        if salida is not None:
            pass
        elif orden == "tomar" and resto:
            salida = servicio.escritorio_tomar(" ".join(resto))
        elif orden == "soltar" and not resto:
            salida = servicio.escritorio_soltar()
        elif orden == "estado" and not resto:
            salida = servicio.escritorio_estado()
        elif orden == "paso" and not resto:
            from lasecre.paso_router import analizar
            objetivo = sys.stdin.read(252).removesuffix("\n")
            if analizar(objetivo) is None:
                return _imprimir({"ok": False, "estado": "requiere_revision"})
            salida = servicio.paso_ejecutar(objetivo)
        elif orden == "cua-paso" and len(resto) <= 1:
            try:
                datos = json.loads(resto[0] if resto else sys.stdin.read())
                obligatorios = {"objetivo"}
                permitidos = obligatorios | {"window_id", "app", "leer_linea", "verificar_titulo", "paso", "x", "y"}
                if not isinstance(datos, dict) or not obligatorios <= datos.keys() <= permitidos:
                    raise ValueError
            except ValueError:
                return _imprimir({"ok": False, "estado": "paso_invalido"})
            salida = servicio.cua_actuar(**datos)
        elif orden == "cua-secuencia" and not resto:
            try:
                datos = json.load(sys.stdin)
            except ValueError:
                datos = None
            if not isinstance(datos, dict) or not {"nombre"} <= datos.keys() <= {"nombre", "pasos"}:
                return _imprimir({"ok": False, "estado": "secuencia_invalida"})
            salida = servicio.cua_secuencia(**datos)
        elif orden == "cua-memoria" and (resto == ["listar"] or len(resto) == 2 and resto[0] == "revocar"):
            from lasecre.cua_paso import memoria
            salida = memoria(servicio.rutas.raiz_estado, resto[1] if len(resto) == 2 else None)
        elif orden == "cua" and len(resto) in (1, 2):
            with servicio.escritorio.usar() as ocupado:
                salida = ocupado or _cua(servicio, resto[0], resto[1] if len(resto) == 2 else "{}")
        else:
            print(uso(), file=sys.stderr)
            return 2
    print(json.dumps(salida, ensure_ascii=False))
    return 0 if salida.get("ok", True) else 1


def _entorno():
    from lasecre import setup
    return setup.Entorno.desde_os()


def _imprimir(salida: dict) -> int:
    print(json.dumps(salida, ensure_ascii=False))
    return 0 if salida.get("ok") else 1


def _parser_setup() -> argparse.ArgumentParser:
    raiz = argparse.ArgumentParser(prog="secre setup", exit_on_error=False)
    sub = raiz.add_subparsers(dest="paso", required=True)
    sub.add_parser("estado")
    sub.add_parser("dueno").add_argument("--login")
    m = sub.add_parser("modelo")
    m.add_argument("--proveedor", required=True)
    m.add_argument("--modelo")
    m.add_argument("--razonamiento")
    m.add_argument("--api", help="base OpenAI-compatible (solo con --proveedor custom)")
    m.add_argument("--clave-stdin", action="store_true")
    sub.add_parser("composio").add_argument("--clave-stdin", action="store_true")
    sub.add_parser("apps").add_argument("--conectar")
    mods = sub.add_parser("modulos")
    mods.add_argument("--activar", nargs="+", action="extend", default=[])
    mods.add_argument("--desactivar", nargs="+", action="extend", default=[])
    mods.add_argument("--acepto-riesgo", action="store_true",
                      help="activa también los módulos con aviso de riesgo (WhatsApp, escritorio)")
    sub.add_parser("servicios")
    sub.add_parser("emparejar").add_argument("--nombre")
    ap = sub.add_parser("apns")
    de_donde = ap.add_mutually_exclusive_group(required=True)
    de_donde.add_argument("--p8", help="ruta del fichero AuthKey_<KID>.p8 (nunca su contenido)")
    de_donde.add_argument("--p8-stdin", action="store_true", help="el contenido de la .p8, por la entrada")
    de_donde.add_argument("--desde-pw", nargs="?", const="lasecre-apns-p8", metavar="ENTRADA",
                          help="la entrada de `pw` con el .p8 en base64 (la caja del autor)")
    ap.add_argument("--kid")
    ap.add_argument("--equipo")
    ap.add_argument("--topic")
    ap.add_argument("--borrar-original", action="store_true")
    return raiz


def _clave_stdin() -> str:
    return sys.stdin.readline().strip()


def _setup(args: list[str]) -> int:
    from lasecre import setup
    try:
        a = _parser_setup().parse_args(args)
    except (argparse.ArgumentError, SystemExit) as exc:
        if isinstance(exc, argparse.ArgumentError):
            print(f"secre setup: {exc}", file=sys.stderr)
        return 2
    if a.paso == "apns":
        return _imprimir(_apns(a))
    ent = _entorno()
    if a.paso == "estado":
        return _imprimir(setup.estado(ent))
    if a.paso == "dueno":
        return _imprimir(setup.dueno(ent, login=a.login))
    if a.paso == "modelo":
        clave = _clave_stdin() if a.clave_stdin else None
        return _imprimir(setup.modelo(ent, a.proveedor, modelo=a.modelo, razonamiento=a.razonamiento,
                                      clave=clave, api=a.api))
    if a.paso == "composio":
        return _imprimir(setup.composio(ent, _clave_stdin() if a.clave_stdin else None))
    if a.paso == "apps":
        return _imprimir(setup.apps(ent, conectar=a.conectar))
    if a.paso == "modulos":
        return _imprimir(setup.modulos(ent, activar=a.activar, desactivar=a.desactivar,
                                       acepto_riesgo=a.acepto_riesgo))
    if a.paso == "servicios":
        return _imprimir(setup.servicios(ent))
    return _imprimir(setup.emparejar(ent, nombre=a.nombre))


def _emparejar(args: list[str]) -> int:
    """`secre emparejar`: el QR y el código, para leerlos en la terminal (sin JSON)."""
    from lasecre import setup
    if args:
        print("uso: secre emparejar", file=sys.stderr)
        return 2
    r = setup.emparejar(_entorno())
    if r["estado"] != "hecho":
        print(r["detalle"], file=sys.stderr)
        return 1
    print(r["qr"])
    print(f"  Sin cámara: en la app, «Tengo un código», {r['url']} y {r['codigo_corto']}")
    # Recién instalada, `~/.local/bin` aún no está en el PATH de esa terminal: la ruta entera.
    orden = "secre" if shutil.which("secre", path=os.environ.get("SECRE_PATH_ORIGINAL")) else "~/.local/bin/secre"
    print(f"  Vale 10 minutos y para un iPhone. Para otro QR: {orden} emparejar")
    return 0


def _apns(a: argparse.Namespace) -> dict:
    from lasecre import clave_apns
    raiz = _entorno().raiz
    try:
        if a.desde_pw:
            return clave_apns.instalar_desde_pw(raiz, a.desde_pw, kid=a.kid, equipo=a.equipo, topic=a.topic)
        if a.p8_stdin:   # sin nombre de fichero: el id de la clave es el que trae el repo
            pem = sys.stdin.buffer.read(clave_apns._TOPE_BYTES + 1)
            return clave_apns.guardar(pem, raiz, kid=a.kid or clave_apns.defecto().get("kid") or "",
                                      equipo=a.equipo, topic=a.topic)
        return clave_apns.instalar(a.p8, raiz, kid=a.kid, equipo=a.equipo, topic=a.topic,
                                   borrar_original=a.borrar_original)
    except clave_apns.ClaveInvalida as exc:
        return {"ok": False, "paso": "apns", "detalle": str(exc)}


def _doctor(args: list[str]) -> int:
    from lasecre import doctor
    if args not in ([], ["--a-fondo"]):
        print("uso: secre doctor [--a-fondo]", file=sys.stderr)
        return 2
    return _imprimir(doctor.doctor(_entorno(), a_fondo=bool(args)))


def _cua(servicio, herramienta: str, crudo: str) -> dict:
    """Solo con la reserva en la mano: el display no admite dos manos."""
    from lasecre.cua import CuaError

    estado = servicio.escritorio_estado()
    if estado["estado"] != "tuyo":
        return {"ok": False, "estado": "sin_reserva", "escritorio": estado,
                "pista": "secre tomar <motivo> antes de usar cua"}
    try:
        argumentos = json.loads(crudo)
    except ValueError:
        return {"ok": False, "estado": "json_invalido"}
    driver = servicio.driver
    if not _demonio_vivo(driver):
        _arrancar_demonio(driver)
    try:
        return driver.llamar(herramienta, argumentos)
    except CuaError as exc:
        return {"ok": False, "estado": "cua_error", "error": str(exc)}


def _demonio_vivo(driver) -> bool:
    """`call` necesita `cua-driver serve`; `status` sale con 0 si responde."""
    try:
        return subprocess.run([str(driver.binario), "status"], env=driver.entorno,
                              capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _arrancar_demonio(driver, espera_s: float = 10.0) -> None:
    subprocess.Popen([str(driver.binario), "serve"], env=driver.entorno,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True)
    limite = time.monotonic() + espera_s
    while time.monotonic() < limite and not _demonio_vivo(driver):
        time.sleep(0.3)


if __name__ == "__main__":
    raise SystemExit(main())
