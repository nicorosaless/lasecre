"""La clave APNs de la instancia: guardarla, cambiarla y decir si está.

Todas las instalaciones llevan la misma clave `.p8` del equipo que firma la app: Key ID
`FSZQ684VML`, Team ID `WBTW48ZU96`, solo producción y solo el topic `com.nicorosales.naru`
(`config/lasecre/apns.json`; `docs/lasecre/plan-instalar.md` §4). Llega de dos formas, y su
contenido nunca pasa por argv, el entorno, stdout ni un log:

- a los amigos, como **fichero** por un canal privado: `secre setup apns --p8 <ruta>` (el
  instalador pregunta la ruta por /dev/tty);
- en la caja del autor, desde `pw`: `secre setup apns --desde-pw lasecre-apns-p8` (base64).

En los dos casos se valida (PEM PKCS#8 con una clave EC P-256) y se escribe **directamente** en
`<config>/apns/AuthKey_<kid>.p8` con 0600 (carpeta 0700), sin ningún fichero intermedio. En
`instancia.toml` (sección `[apns]`) solo va lo que no es secreto: `kid`, `equipo` y `topic`.
Sirve igual para cambiarla: la nueva sustituye a la vieja sin reinstalar.

La validación es estructural y solo usa la biblioteca estándar; la firma de verdad la hace el
emisor de APNs. Ningún mensaje de error lleva bytes de la clave.
"""

from __future__ import annotations

import base64
import json
import os
import re
import subprocess
from pathlib import Path

ENTORNO = "produccion"
ENTRADA_PW = "lasecre-apns-p8"
_KID = re.compile(r"\A[A-Z0-9]{10}\Z")
_EQUIPO = re.compile(r"\A[A-Z0-9]{10}\Z")
_TOPIC = re.compile(r"\A[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+\Z")
_NOMBRE = re.compile(r"AuthKey_([A-Z0-9]{10})\.p8\Z")
# OID 1.2.840.10045.2.1 (ecPublicKey) y 1.2.840.10045.3.1.7 (prime256v1), en DER.
_OID_EC = bytes.fromhex("06072a8648ce3d0201")
_OID_P256 = bytes.fromhex("06082a8648ce3d030107")
_TOPE_BYTES = 4096
# Lo que el repo trae por defecto (no secreto): `config/lasecre/apns.json`.
_DEFECTO = Path(__file__).resolve().parent.parent / "config" / "lasecre" / "apns.json"


class ClaveInvalida(ValueError):
    """La clave no sirve. El mensaje nunca lleva su contenido."""


def carpeta(env: dict | None = None) -> Path:
    env = os.environ if env is None else env
    base = env.get("XDG_CONFIG_HOME") or str(Path(env.get("HOME") or Path.home()) / ".config")
    return Path(base) / "lasecre" / "apns"


def defecto(ruta: Path = _DEFECTO) -> dict:
    try:
        datos = json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return datos if isinstance(datos, dict) else {}


def _der(pem: bytes) -> bytes:
    if len(pem) > _TOPE_BYTES:
        raise ClaveInvalida("el fichero es demasiado grande para ser una clave .p8")
    try:
        texto = pem.decode("ascii")
    except UnicodeDecodeError:
        raise ClaveInvalida("el fichero no es texto PEM") from None
    inicio, fin = "-----BEGIN PRIVATE KEY-----", "-----END PRIVATE KEY-----"
    if inicio not in texto or fin not in texto:
        raise ClaveInvalida("no es una clave .p8 (falta la cabecera BEGIN PRIVATE KEY)")
    cuerpo = texto.split(inicio, 1)[1].split(fin, 1)[0]
    try:
        return base64.b64decode("".join(cuerpo.split()), validate=True)
    except ValueError:
        raise ClaveInvalida("el cuerpo PEM no es base64 válido") from None


def validar(pem: bytes) -> None:
    """PKCS#8 con una clave EC P-256, la única que acepta APNs."""
    der = _der(pem)
    if len(der) < 64 or der[0] != 0x30:
        raise ClaveInvalida("el contenido no es una clave PKCS#8")
    if _OID_EC not in der:
        raise ClaveInvalida("no es una clave de curva elíptica (APNs usa ES256)")
    if _OID_P256 not in der:
        raise ClaveInvalida("la curva no es P-256")


def kid_de(origen: Path) -> str | None:
    m = _NOMBRE.search(origen.name)
    return m.group(1) if m else None


def _escribir_directo(ruta: Path, datos: bytes) -> None:
    """Al sitio final, 0600 desde el primer byte, sin temporal ni enlace simbólico por medio."""
    fd = os.open(ruta, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        os.fchmod(fd, 0o600)
        vista = memoryview(datos)
        while vista:
            vista = vista[os.write(fd, vista):]
        os.fsync(fd)
    finally:
        os.close(fd)


def guardar(pem: bytes, raiz: Path, *, kid: str, equipo: str | None = None, topic: str | None = None,
            destino: Path | None = None) -> dict:
    """Valida y guarda la clave; sustituye a la que hubiera. Devuelve `estado()`."""
    from lasecre import instancia

    destino = destino or carpeta()
    base = defecto()
    kid = (kid or "").strip().upper()
    equipo = (equipo if equipo is not None else base.get("equipo", "")).strip().upper()
    topic = (topic or base.get("topic") or "").strip()
    if not _KID.match(kid):
        raise ClaveInvalida("falta el id de la clave: llama al fichero AuthKey_<KID>.p8 o pasa --kid")
    if equipo and not _EQUIPO.match(equipo):
        raise ClaveInvalida("el id del equipo de Apple son 10 letras o cifras")
    if not _TOPIC.match(topic):
        raise ClaveInvalida("falta el topic de la app (el bundle id)")
    validar(pem)
    destino.mkdir(parents=True, exist_ok=True)
    os.chmod(destino, 0o700)
    nueva = destino / f"AuthKey_{kid}.p8"
    _escribir_directo(nueva, pem)
    for vieja in destino.glob("AuthKey_*.p8"):
        if vieja != nueva:
            vieja.unlink(missing_ok=True)
    (destino / "jwt.json").unlink(missing_ok=True)  # un JWT de la clave anterior ya no vale
    instancia.cambiar(Path(raiz), apns_kid=kid, apns_equipo=equipo or None, apns_topic=topic)
    return estado(raiz, destino)


def instalar(origen: Path | str, raiz: Path, *, kid: str | None = None, equipo: str | None = None,
             topic: str | None = None, destino: Path | None = None, borrar_original: bool = False) -> dict:
    """Desde un fichero (los amigos)."""
    origen = Path(origen).expanduser()
    try:
        if not origen.is_file():
            raise ClaveInvalida(f"no encuentro el fichero {origen}")
        pem = origen.read_bytes()
    except OSError:
        raise ClaveInvalida(f"no puedo leer {origen}") from None
    salida = guardar(pem, raiz, kid=kid or kid_de(origen) or "", equipo=equipo, topic=topic, destino=destino)
    del pem
    destino = destino or carpeta()
    if borrar_original and origen.resolve() != (destino / f"AuthKey_{salida['kid']}.p8").resolve():
        origen.unlink(missing_ok=True)
    return salida


def instalar_desde_pw(raiz: Path, entrada: str = ENTRADA_PW, *, kid: str | None = None, equipo: str | None = None,
                      topic: str | None = None, destino: Path | None = None) -> dict:
    """Desde `pw` (la caja del autor): la entrada lleva el .p8 en base64."""
    pw = os.environ.get("LASECRE_PW") or "pw"
    try:
        r = subprocess.run([pw, "get", entrada, "--stdout"], capture_output=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        raise ClaveInvalida(f"no puedo ejecutar `{pw}`") from None
    if r.returncode != 0:
        raise ClaveInvalida(f"`pw` no me da la entrada {entrada}")
    try:
        pem = base64.b64decode(b"".join(r.stdout.split()), validate=True)
    except ValueError:
        raise ClaveInvalida(f"la entrada {entrada} no es base64") from None
    finally:
        del r
    try:
        return guardar(pem, raiz, kid=kid or defecto().get("kid") or "", equipo=equipo, topic=topic, destino=destino)
    finally:
        del pem


def estado(raiz: Path, destino: Path | None = None) -> dict:
    """`{ok, kid, equipo, topic, entorno, ruta, detalle}`; nunca bytes de la clave."""
    from lasecre import instancia

    destino = destino or carpeta()
    try:
        inst = instancia.leer(Path(raiz))
    except instancia.InstanciaRota:
        inst = None
    if inst is None or not inst.apns_kid:
        return {"ok": False, "detalle": "No hay clave APNs: los avisos llegan solo con la app abierta",
                "arreglo": "secre setup apns --p8 <ruta de AuthKey_XXXXXXXXXX.p8>"}
    kid = inst.apns_kid
    ruta = destino / f"AuthKey_{kid}.p8"
    salida = {"kid": kid, "equipo": inst.apns_equipo or "", "topic": inst.apns_topic or "", "entorno": ENTORNO,
              "ruta": str(ruta)}
    try:
        modo = ruta.stat().st_mode & 0o777
        validar(ruta.read_bytes())
    except (OSError, ClaveInvalida) as exc:
        motivo = str(exc) if isinstance(exc, ClaveInvalida) else "no está el fichero"
        return {**salida, "ok": False, "detalle": f"Clave APNs {kid}: {motivo}",
                "arreglo": "secre setup apns --p8 <ruta de la clave nueva>"}
    if modo & 0o077:
        return {**salida, "ok": False, "detalle": f"La clave APNs tiene permisos {oct(modo)}",
                "arreglo": f"chmod 600 {ruta}"}
    if not salida["equipo"]:
        return {**salida, "ok": False, "detalle": f"Clave APNs {kid} sin id de equipo",
                "arreglo": "secre setup apns --p8 <ruta> --equipo <TEAMID>"}
    return {**salida, "ok": True, "detalle": f"Clave APNs {kid}, {salida['topic']}, producción"}
