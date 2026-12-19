#!/usr/bin/env python3
"""secre-apns-enviar — cifra y manda los avisos a la app por APNs.

Lo lanza `lasecre.apns.EmisorScript` con el python del venv de la secre,
que tiene `cryptography` (el dominio no). Todo entra por stdin, nunca en
argv:

    {"clave": "<b64url>", "raiz": "<raíz de estado>"?,
     "envios": [{"apns", "entorno", "cabeceras", "cuerpo", "claro": "<JSON en claro>" | null}]}

y sale por stdout `{"resultados": [{"apns", "estado", "razon"}]}`, uno por
envío. Con `claro`, lo cifra con AES-256-GCM (nonce aleatorio, AAD
`secreavisos/1`) y lo pone en `cuerpo.e` como el `combined` de CryptoKit en
base64 (`docs/plan-avisos-app/contrato-apns.md`).

El JWT (ES256) se firma con la clave de la instancia (`lasecre.clave_apns`:
el `.p8` de `~/.config/lasecre/apns/` y el `kid` y el `equipo` de la sección
`[apns]` de `instancia.toml`) y se guarda 50 minutos en `jwt.json` (`0600`) a
su lado: APNs rechaza un token que se refresca más de una vez cada 20 minutos.
Solo si la instancia no tiene clave sirve un respaldo legado: la sección `apns`
de `config/legado-autor.json` (`lasecre.legado`, privado: no sale en el repo
público) o `SECRETARIA_APNS_P8`, `SECRETARIA_APNS_KID` y `SECRETARIA_APPSTORE_ENV`,
y solo si el `.p8` existe.

Sin `h2` en el venv, el HTTP/2 lo hace `curl --http2`, con la configuración
(URL, cabeceras con el JWT y cuerpo) por stdin (`curl -K -`): nada sensible
en argv. Producción o sandbox según el `entorno` de cada dispositivo.

Nada de lo que imprime lleva la clave, el JWT ni el texto del aviso.
"""

from __future__ import annotations

import base64
import json
import os
import re
import secrets
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
VIDA_JWT = 50 * 60
AAD = b"secreavisos/1"
TOPE = 4096
SERVIDORES = {"produccion": "https://api.push.apple.com",
              "sandbox": "https://api.sandbox.push.apple.com"}
# Solo para probar contra un APNs falso (pruebas/limpia/escaner.sh): manda todo ahí.
VAR_SERVIDOR = "LASECRE_APNS_URL"
_CABECERA = re.compile(r"\Aapns-[a-z-]{2,30}\Z")
_TOKEN = re.compile(r"\A[0-9a-f]{32,200}\Z")


class Fallo(Exception):
    """Algo de la caja (clave, equipo, curl). Sin secretos en el texto."""


def _b64url(datos: bytes) -> str:
    return base64.urlsafe_b64encode(datos).rstrip(b"=").decode("ascii")


def _de_b64url(texto: str) -> bytes:
    return base64.urlsafe_b64decode(texto + "=" * (-len(texto) % 4))


# --- cifrado -------------------------------------------------------------------------


def cifrar(clave: bytes, claro: bytes, nonce: bytes | None = None) -> str:
    """`nonce(12) ‖ cifrado ‖ etiqueta(16)` en base64 estándar (CryptoKit `combined`)."""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    if len(clave) != 32:
        raise Fallo("la clave de los avisos no es de 32 bytes")
    nonce = nonce if nonce is not None else secrets.token_bytes(12)
    return base64.b64encode(nonce + AESGCM(clave).encrypt(nonce, claro, AAD)).decode("ascii")


def descifrar(clave: bytes, e_b64: str) -> bytes:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    combinado = base64.b64decode(e_b64)
    return AESGCM(clave).decrypt(combinado[:12], combinado[12:], AAD)


# --- JWT -----------------------------------------------------------------------------


def firmar_jwt(clave_pem: bytes, kid: str, iss: str, iat: int) -> str:
    """El JWT ES256 de APNs: firma P-256 en `r ‖ s` (64 bytes), no DER."""
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature

    privada = serialization.load_pem_private_key(clave_pem, password=None)
    cabecera = _b64url(json.dumps({"alg": "ES256", "kid": kid}, separators=(",", ":")).encode())
    datos = _b64url(json.dumps({"iss": iss, "iat": int(iat)}, separators=(",", ":")).encode())
    firmado = f"{cabecera}.{datos}".encode("ascii")
    r, s = decode_dss_signature(privada.sign(firmado, ec.ECDSA(hashes.SHA256())))
    return f"{cabecera}.{datos}.{_b64url(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}"


def equipo(ruta: Path) -> str:
    """`ASC_TEAM_ID` del env de App Store, sin ejecutarlo ni imprimirlo."""
    try:
        lineas = ruta.read_text(encoding="utf-8").splitlines()
    except OSError:
        raise Fallo("no puedo leer appstore.env") from None
    for linea in lineas:
        nombre, igual, valor = linea.strip().removeprefix("export ").partition("=")
        if igual and nombre.strip() == "ASC_TEAM_ID":
            valor = valor.strip().strip("'\"")
            if re.fullmatch(r"[A-Z0-9]{10}", valor):
                return valor
    raise Fallo("appstore.env sin un ASC_TEAM_ID válido")


def _escribir_0600(ruta: Path, texto: str) -> None:
    """Escritura atómica con un temporal de nombre aleatorio, creado en
    exclusiva (`O_EXCL`, sin seguir enlaces) y `0600`."""
    ruta.parent.mkdir(parents=True, exist_ok=True)
    temporal = ruta.with_name(f".{ruta.name}.{os.getpid()}.{secrets.token_hex(4)}")
    descriptor = os.open(temporal, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as fichero:
            fichero.write(texto)
        os.replace(temporal, ruta)
    finally:
        temporal.unlink(missing_ok=True)


def jwt(ahora: float | None = None, *, cache: Path, clave_p8: Path, kid: str, iss: str,
        nuevo: bool = False) -> str:
    """El JWT de la cache si tiene menos de 50 minutos; si no, uno nuevo."""
    ahora = time.time() if ahora is None else ahora
    if not nuevo:
        try:
            guardado = json.loads(cache.read_text(encoding="utf-8"))
            if (guardado.get("kid") == kid and guardado.get("iss") == iss
                    and 0 <= ahora - float(guardado["iat"]) < VIDA_JWT):
                return str(guardado["jwt"])
        except (OSError, ValueError, KeyError, TypeError):
            pass
    try:
        pem = clave_p8.read_bytes()
    except OSError:
        raise Fallo("no puedo leer la clave APNs (.p8)") from None
    try:
        token = firmar_jwt(pem, kid, iss, int(ahora))
    except (ValueError, TypeError):
        raise Fallo("la clave APNs (.p8) no es una clave EC válida") from None
    _escribir_0600(cache, json.dumps({"jwt": token, "iat": int(ahora), "kid": kid, "iss": iss}))
    return token


# --- de dónde sale la clave -------------------------------------------------------------


_KID_EN_NOMBRE = re.compile(r"(?:AuthKey|APNs)_([A-Z0-9]{10})\.p8\Z")


def _legado(raiz: Path) -> dict | None:
    """La sección `apns` del legado del autor: {"p8", "kid"?, "equipo"? | "appstore_env", "jwt"?}."""
    from lasecre import legado

    datos = legado.valor("apns", {})
    datos = datos if isinstance(datos, dict) else {}
    p8 = os.environ.get("SECRETARIA_APNS_P8") or datos.get("p8")
    if not p8 or not Path(p8).expanduser().is_file():
        return None
    p8 = Path(p8).expanduser()
    m = _KID_EN_NOMBRE.search(p8.name)
    kid = os.environ.get("SECRETARIA_APNS_KID") or datos.get("kid") or (m.group(1) if m else "")
    iss = datos.get("equipo")
    if not iss:
        env = os.environ.get("SECRETARIA_APPSTORE_ENV") or datos.get("appstore_env")
        if not env:
            return None
        iss = equipo(Path(env).expanduser())
    cache = os.environ.get("SECRETARIA_APNS_JWT") or datos.get("jwt") or raiz / "apns-jwt"
    return {"p8": p8, "kid": str(kid), "equipo": str(iss), "cache": Path(cache).expanduser()}


def _importable() -> None:
    if str(REPO) not in sys.path:
        sys.path.insert(0, str(REPO))


def credencial(raiz: str | None = None) -> dict:
    """`{p8, kid, equipo, cache}`: la clave de la instancia (`clave_apns.estado`) y, solo
    si no tiene, el respaldo legado. Nunca el contenido de la clave."""
    _importable()
    from lasecre import clave_apns, rutas

    raiz_ = Path(raiz) if raiz else rutas.raiz_del_entorno()
    estado = clave_apns.estado(raiz_)
    if estado.get("ok"):
        ruta = Path(estado["ruta"])
        return {"p8": ruta, "kid": estado["kid"], "equipo": estado["equipo"], "cache": ruta.parent / "jwt.json"}
    legado = _legado(raiz_)
    if legado is not None:
        return legado
    raise Fallo(f"{estado.get('detalle') or 'sin clave APNs'}. Arréglalo con: "
                f"{estado.get('arreglo') or 'secre setup apns --p8 <ruta>'}")


# --- envío ---------------------------------------------------------------------------


def _citar(texto: str) -> str:
    """Un valor entre comillas para la configuración de curl."""
    return '"' + texto.replace("\\", "\\\\").replace('"', '\\"') + '"'


def config_curl(url: str, cabeceras: dict[str, str], cuerpo: str, token_jwt: str) -> str:
    lineas = ["http2", "silent", "show-error", "max-time = 20", f"url = {_citar(url)}",
              'request = "POST"', f"header = {_citar('authorization: bearer ' + token_jwt)}",
              'header = "content-type: application/json"']
    for nombre, valor in cabeceras.items():
        if not _CABECERA.match(nombre) or re.search(r"[\r\n]", str(valor)):
            raise Fallo("cabecera APNs no válida")
        lineas.append(f"header = {_citar(f'{nombre}: {valor}')}")
    lineas += [f"data-binary = {_citar(cuerpo)}", 'write-out = "\\n%{http_code}"']
    return "\n".join(lineas) + "\n"


def curl(config: str) -> tuple[int, str]:
    """`(código HTTP, cuerpo)`. El código 0 es que no hubo respuesta."""
    try:
        proceso = subprocess.run(["curl", "-K", "-"], input=config, capture_output=True,
                                 text=True, timeout=30, check=False)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise Fallo(f"curl no respondió ({type(error).__name__})") from None
    cuerpo, _, codigo = proceso.stdout.rpartition("\n")
    try:
        return int(codigo), cuerpo
    except ValueError:
        return 0, ""


def enviar_uno(envio: dict, clave: bytes, token_jwt: str, transporte=curl) -> dict:
    apns = str(envio.get("apns") or "")
    resultado = {"apns": apns, "estado": 0, "razon": ""}
    servidor = SERVIDORES.get(str(envio.get("entorno") or ""))
    if servidor is not None and os.environ.get(VAR_SERVIDOR):
        servidor = os.environ[VAR_SERVIDOR].rstrip("/")
    if not _TOKEN.match(apns) or servidor is None:
        return {**resultado, "razon": "DispositivoNoValido"}
    cuerpo = dict(envio.get("cuerpo") or {})
    if envio.get("claro") is not None:
        cuerpo["e"] = cifrar(clave, str(envio["claro"]).encode("utf-8"))
    texto = json.dumps(cuerpo, ensure_ascii=False, separators=(",", ":"))
    if len(texto.encode("utf-8")) > TOPE:
        return {**resultado, "razon": "PayloadTooLarge"}
    estado, respuesta = transporte(config_curl(f"{servidor}/3/device/{apns}",
                                               dict(envio.get("cabeceras") or {}), texto, token_jwt))
    razon = ""
    if estado != 200:
        try:
            razon = str(json.loads(respuesta).get("reason") or "")[:60]
        except (ValueError, AttributeError):
            razon = "SinRespuesta" if estado == 0 else ""
    return {**resultado, "estado": estado, "razon": razon}


def enviar(entrada: dict, transporte=curl, token_jwt=None) -> list[dict]:
    clave = _de_b64url(str(entrada.get("clave") or ""))
    envios = entrada.get("envios") or []
    if not isinstance(envios, list):
        raise Fallo("«envios» es una lista")
    cred = None

    def nuevo_jwt(nuevo: bool = False) -> str:
        nonlocal cred
        cred = cred or credencial(entrada.get("raiz") or None)
        return jwt(cache=cred["cache"], clave_p8=cred["p8"], kid=cred["kid"], iss=cred["equipo"], nuevo=nuevo)

    token_jwt = token_jwt or nuevo_jwt()
    renovado = False
    resultados = []
    for envio in envios:
        envio = envio if isinstance(envio, dict) else {}
        resultado = enviar_uno(envio, clave, token_jwt, transporte)
        if resultado["razon"] == "ExpiredProviderToken" and not renovado:
            # Una sola vez por pasada: APNs castiga refrescar a menudo.
            token_jwt, renovado = nuevo_jwt(nuevo=True), True
            resultado = enviar_uno(envio, clave, token_jwt, transporte)
        resultados.append(resultado)
    return resultados


def main() -> int:
    try:
        entrada = json.loads(sys.stdin.read() or "{}")
        if not isinstance(entrada, dict):
            raise Fallo("la entrada es un objeto JSON")
        resultados = enviar(entrada)
    except Fallo as fallo:
        print(json.dumps({"error": str(fallo)}))
        return 2
    except (ValueError, ImportError) as error:
        print(json.dumps({"error": f"entrada o entorno no válidos ({type(error).__name__})"}))
        return 2
    print(json.dumps({"resultados": resultados}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
