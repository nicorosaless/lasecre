#!/usr/bin/env python3
"""Deja una build de Naru en TestFlight para la persona (API de App Store Connect).

Uso: testflight.py <número de build>          espera y la da al grupo «La persona»
     testflight.py estado <número de build>   estado, sin cambiar nada
     testflight.py preparar-revision <nombre> <apellido> <correo> [teléfono]
                                              contacto de la revisión beta (una vez); sin
                                              teléfono se conserva el que ya tenga Apple
     testflight.py amigos <número de build> [novedades]
                                              la da al grupo externo «Amigos» (enlace
                                              público) y la manda a la revisión beta; si
                                              falta el contacto, la deja en el grupo sin
                                              mandarla y sale con 4

El grupo interno es «La persona» salvo que `LASECRE_TF_GRUPO` diga otro.

Espera a que Apple procese la build (hasta 45 min), crea si no está el grupo
interno «La persona» con acceso a todas las builds, mete en él al titular de la
cuenta y comprueba que la build está en el grupo. Los grupos internos no pasan
revisión: la build llega a TestFlight sola.

Copiado de ios/Avisos/testflight.py, con el bundle de Naru.
Credenciales, en `LASECRE_ASC_CONF` (como `publicar.sh`): appstore.env (ASC_KEY_ID,
ASC_ISSUER_ID) y appstore/AuthKey_<ASC_KEY_ID>.p8. Nunca se imprimen.
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import jwt  # PyJWT, en el python3 del sistema

BUNDLE = "com.nicorosales.naru"
GRUPO = os.environ.get("LASECRE_TF_GRUPO", "").strip() or "La persona"
API = "https://api.appstoreconnect.apple.com/v1"


def _conf() -> Path:
    """`LASECRE_ASC_CONF`, la `asc_conf` del legado de la instancia o `~/.config/lasecre`."""
    if os.environ.get("LASECRE_ASC_CONF"):
        return Path(os.environ["LASECRE_ASC_CONF"]).expanduser()
    try:
        legado = json.loads((Path(__file__).resolve().parents[2] / "config" / "legado-autor.json").read_text())
        if legado.get("asc_conf"):
            return Path(legado["asc_conf"]).expanduser()
    except (OSError, ValueError, AttributeError):
        pass
    return Path.home() / ".config" / "lasecre"


CONF = _conf()


def credenciales() -> tuple[str, str, str]:
    env = {}
    for linea in (CONF / "appstore.env").read_text().splitlines():
        if "=" in linea and not linea.lstrip().startswith("#"):
            k, v = linea.split("=", 1)
            env[k.strip().removeprefix("export ").strip()] = v.strip().strip('"')
    clave = (CONF / "appstore" / f"AuthKey_{env['ASC_KEY_ID']}.p8").read_text()
    return env["ASC_KEY_ID"], env["ASC_ISSUER_ID"], clave


def ficha() -> str:
    kid, iss, clave = credenciales()
    ahora = int(time.time())
    return jwt.encode({"iss": iss, "iat": ahora, "exp": ahora + 1100, "aud": "appstoreconnect-v1"},
                      clave, algorithm="ES256", headers={"kid": kid, "typ": "JWT"})


class ErrorApi(SystemExit):
    def __init__(self, codigo: int, mensaje: str):
        super().__init__(mensaje)
        self.codigo = codigo


def api(metodo: str, ruta: str, cuerpo: dict | None = None) -> dict:
    datos = json.dumps(cuerpo).encode() if cuerpo is not None else None
    peticion = urllib.request.Request(f"{API}{ruta}", data=datos, method=metodo, headers={
        "Authorization": f"Bearer {ficha()}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(peticion, timeout=60) as r:
            texto = r.read()
    except urllib.error.HTTPError as e:
        detalle = e.read().decode(errors="replace")[:600]
        raise ErrorApi(e.code, f"App Store Connect {metodo} {ruta.split('?')[0]}: {e.code} {detalle}")
    return json.loads(texto) if texto else {}


def app_id() -> str:
    apps = api("GET", f"/apps?filter[bundleId]={BUNDLE}")["data"]
    if not apps:
        raise SystemExit(f"No hay app con {BUNDLE} en App Store Connect: créala primero.")
    return apps[0]["id"]


def build_de(app: str, numero: str) -> dict | None:
    builds = api("GET", f"/builds?filter[app]={app}&filter[version]={numero}&include=buildBetaDetail")
    if not builds["data"]:
        return None
    b = builds["data"][0]
    detalle = next((i for i in builds.get("included", []) if i["type"] == "buildBetaDetails"), None)
    b["interno"] = detalle["attributes"].get("internalBuildState") if detalle else None
    return b


def grupo_interno(app: str) -> dict:
    grupos = api("GET", f"/betaGroups?filter[app]={app}&filter[isInternalGroup]=true")["data"]
    grupo = next((g for g in grupos if g["attributes"]["name"] == GRUPO), None)
    if grupo is None:
        grupo = api("POST", "/betaGroups", {"data": {
            "type": "betaGroups",
            "attributes": {"name": GRUPO, "isInternalGroup": True, "hasAccessToAllBuilds": True},
            "relationships": {"app": {"data": {"type": "apps", "id": app}}}}})["data"]
        print(f"  grupo interno «{GRUPO}» creado")
    return grupo


def asegurar_titular(grupo: dict) -> str:
    titular = next(u for u in api("GET", "/users?limit=50")["data"]
                   if "ACCOUNT_HOLDER" in u["attributes"]["roles"])
    correo = titular["attributes"]["username"]
    ya = api("GET", f"/betaGroups/{grupo['id']}/betaTesters?limit=200")["data"]
    if any(t["attributes"].get("email", "").lower() == correo.lower() for t in ya):
        return "ya estaba"
    # POST /betaTesters con el grupo, aunque el tester ya exista (p. ej. en
    # Avisos). En un grupo interno, POST …/relationships/betaTesters devuelve
    # 409 «Tester(s) cannot be assigned» (comprobado el 9-12-2026).
    api("POST", "/betaTesters", {"data": {
        "type": "betaTesters",
        "attributes": {"email": correo, "firstName": titular["attributes"].get("firstName", ""),
                       "lastName": titular["attributes"].get("lastName", "")},
        "relationships": {"betaGroups": {"data": [{"type": "betaGroups", "id": grupo["id"]}]}}}})
    return "añadido"


def en_grupo(grupo: dict, build_id: str) -> bool:
    return any(b["id"] == build_id for b in api("GET", f"/betaGroups/{grupo['id']}/builds?limit=200")["data"])


def estado(numero: str) -> None:
    app = app_id()
    b = build_de(app, numero)
    if b is None:
        print(f"build {numero}: aún no aparece en App Store Connect")
        return
    grupos = api("GET", f"/betaGroups?filter[app]={app}&filter[isInternalGroup]=true")["data"]
    interno = next((g for g in grupos if g["attributes"]["name"] == GRUPO), None)
    testers = api("GET", f"/betaGroups/{interno['id']}/betaTesters?limit=200")["data"] if interno else []
    invitaciones = ", ".join(t["attributes"].get("state") or "?" for t in testers) or "nadie"
    print(f"build {numero}: processingState={b['attributes']['processingState']}"
          f" internalBuildState={b['interno']} expira={b['attributes'].get('expirationDate')}")
    print(f"grupo «{GRUPO}»: {'no existe' if interno is None else ('con la build' if en_grupo(interno, b['id']) else 'SIN la build')}"
          f"; testers: {invitaciones}")


# --- el grupo externo de los amigos (enlace público; pasa la revisión beta de Apple) ------------

AMIGOS = "Amigos"
DESCRIPCION_BETA = (
    "La secre es una asistente personal que vive en tu ordenador: lee tu correo y tu calendario, "
    "te avisa de lo que importa y te pide permiso antes de enviar, entregar o borrar nada.")
NOTA_REVISION = (
    "The app is the iPhone client of an assistant that runs on the user's own computer (Linux or "
    "macOS). The phone reaches that computer over the user's private Tailscale network after "
    "pairing with a QR code shown by the computer. There is no shared server and no account to "
    "log in with, so we cannot provide demo credentials. To review it without a computer: on the "
    "welcome screens tap «Saltar», then «Tengo un código»; on the «Empareja tu iPhone» screen, "
    "long-press the title «Empareja tu iPhone». The whole app then runs with built-in demo data "
    "(Bandeja, Plazos, Chat, Configuración). Nothing is sent anywhere in demo mode.")
QUE_PROBAR = (
    "Primera versión para amigos. Necesitas tener la secre instalada en tu ordenador y Tailscale "
    "en el ordenador y en el iPhone. Empareja escaneando el QR que te enseña el ordenador. Prueba "
    "el chat, la Bandeja, los Plazos y las aprobaciones (nada se envía, entrega ni borra sin que "
    "lo apruebes tú). Si algo falla, cuéntalo con una captura desde TestFlight.")


def preparar_revision(nombre: str, apellido: str, correo: str, telefono: str | None = None) -> None:
    """Contacto de la revisión beta y la descripción en español: Apple los pide para el grupo externo.

    Apple exige el teléfono en cada PATCH del contacto. Sin teléfono se reutiliza el guardado; si
    no hay ninguno, guarda solo la descripción y sale con 4.
    """
    app = app_id()
    locales = api("GET", f"/apps/{app}/betaAppLocalizations")["data"]
    es = next((l for l in locales if l["attributes"]["locale"].startswith("es")), None)
    atributos = {"description": DESCRIPCION_BETA, "feedbackEmail": correo}
    if es is None:
        api("POST", "/betaAppLocalizations", {"data": {
            "type": "betaAppLocalizations", "attributes": {"locale": "es-ES", **atributos},
            "relationships": {"app": {"data": {"type": "apps", "id": app}}}}})
    else:
        api("PATCH", f"/betaAppLocalizations/{es['id']}", {"data": {
            "type": "betaAppLocalizations", "id": es["id"], "attributes": atributos}})
    print("Descripción beta guardada.")
    detalle = api("GET", f"/apps/{app}/betaAppReviewDetail")["data"]
    telefono = telefono or detalle["attributes"].get("contactPhone")
    if not telefono:
        print("Falta el teléfono de contacto: no guardo el contacto de revisión (Apple lo exige).")
        raise SystemExit(4)
    api("PATCH", f"/betaAppReviewDetails/{detalle['id']}", {"data": {
        "type": "betaAppReviewDetails", "id": detalle["id"],
        "attributes": {"contactFirstName": nombre, "contactLastName": apellido, "contactEmail": correo,
                       "contactPhone": telefono, "demoAccountRequired": False, "notes": NOTA_REVISION}}})
    print("Contacto de revisión guardado.")


def grupo_amigos(app: str) -> dict:
    grupos = api("GET", f"/betaGroups?filter[app]={app}&filter[isInternalGroup]=false")["data"]
    grupo = next((g for g in grupos if g["attributes"]["name"] == AMIGOS), None)
    if grupo is None:
        grupo = api("POST", "/betaGroups", {"data": {
            "type": "betaGroups",
            "attributes": {"name": AMIGOS, "publicLinkEnabled": True, "feedbackEnabled": True},
            "relationships": {"app": {"data": {"type": "apps", "id": app}}}}})["data"]
        print(f"  grupo externo «{AMIGOS}» creado, con enlace público")
    return grupo


def amigos(numero: str, novedades: str) -> None:
    """Da una build ya procesada al grupo externo y la manda a la revisión beta de Apple."""
    app = app_id()
    b = build_de(app, numero)
    if b is None or b["attributes"]["processingState"] != "VALID":
        raise SystemExit(f"La build {numero} aún no está procesada: testflight.py {numero} primero.")
    locales = api("GET", f"/builds/{b['id']}/betaBuildLocalizations")["data"]
    es = next((l for l in locales if l["attributes"]["locale"].startswith("es")), None)
    if es is None:
        api("POST", "/betaBuildLocalizations", {"data": {
            "type": "betaBuildLocalizations", "attributes": {"locale": "es-ES", "whatsNew": novedades},
            "relationships": {"build": {"data": {"type": "builds", "id": b["id"]}}}}})
    else:
        api("PATCH", f"/betaBuildLocalizations/{es['id']}", {"data": {
            "type": "betaBuildLocalizations", "id": es["id"], "attributes": {"whatsNew": novedades}}})
    grupo = grupo_amigos(app)
    if not en_grupo(grupo, b["id"]):
        api("POST", f"/betaGroups/{grupo['id']}/relationships/builds",
            {"data": [{"type": "builds", "id": b["id"]}]})
    print(f"  build {numero} en el grupo «{AMIGOS}»")
    detalle = api("GET", f"/apps/{app}/betaAppReviewDetail")["data"]["attributes"]
    faltan = [k for k in ("contactFirstName", "contactLastName", "contactEmail", "contactPhone") if not detalle.get(k)]
    if faltan:
        print("No la mando a la revisión beta: falta el contacto (" + ", ".join(faltan) + "). "
              "testflight.py preparar-revision <nombre> <apellido> <correo> <teléfono> y repite.")
        grupo = api("GET", f"/betaGroups/{grupo['id']}")["data"]
        print(f"Enlace de TestFlight para los amigos: {grupo['attributes'].get('publicLink') or '(aún sin enlace)'}")
        raise SystemExit(4)
    try:
        api("POST", "/betaAppReviewSubmissions", {"data": {
            "type": "betaAppReviewSubmissions",
            "relationships": {"build": {"data": {"type": "builds", "id": b["id"]}}}}})
        print(f"  build {numero} enviada a la revisión beta de Apple")
    except ErrorApi as e:
        if e.codigo != 409:
            raise
        print(f"  build {numero}: ya estaba en revisión o aprobada")
    grupo = api("GET", f"/betaGroups/{grupo['id']}")["data"]
    print(f"Enlace de TestFlight para los amigos: {grupo['attributes'].get('publicLink') or '(Apple lo da al aprobar)'}")


def main() -> None:
    if len(sys.argv) == 3 and sys.argv[1] == "estado":
        return estado(sys.argv[2])
    if len(sys.argv) in (5, 6) and sys.argv[1] == "preparar-revision":
        return preparar_revision(*sys.argv[2:6])
    if len(sys.argv) in (3, 4) and sys.argv[1] == "amigos":
        return amigos(sys.argv[2], sys.argv[3] if len(sys.argv) == 4 else QUE_PROBAR)
    if len(sys.argv) != 2 or not sys.argv[1].isdigit():
        raise SystemExit(__doc__)
    numero = sys.argv[1]
    app = app_id()

    print(f"Esperando a que Apple procese la build {numero}…", flush=True)
    for _ in range(90):  # hasta 45 min
        b = build_de(app, numero)
        actual = b["attributes"]["processingState"] if b else "SIN_LLEGAR"
        if actual == "VALID":
            break
        if actual in ("FAILED", "INVALID"):
            raise SystemExit(f"Apple rechazó la build {numero}: {actual}")
        time.sleep(30)
    else:
        raise SystemExit("La build no terminó de procesarse en 45 min.")

    grupo = grupo_interno(app)
    print(f"  titular de la cuenta en «{GRUPO}»: {asegurar_titular(grupo)}")
    # El grupo tiene «acceso a todas las builds»: Apple mete la build sola, unos
    # minutos después de VALID (antes, añadirla a mano da 404 «no resource of
    # type 'builds'»; comprobado el 9-12-2026).
    for _ in range(40):  # hasta 20 min
        if en_grupo(grupo, b["id"]):
            break
        time.sleep(30)
    else:
        estado(numero)
        raise SystemExit(f"La build {numero} está VALID pero no aparece en «{GRUPO}» tras 20 min.")
    estado(numero)
    print(f"Build {numero} lista en TestFlight (grupo interno «{GRUPO}»).")


if __name__ == "__main__":
    main()
