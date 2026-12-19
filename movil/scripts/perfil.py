"""Perfiles de distribución de Naru y sus extensiones. El llavero se comparte solo entre ellas."""
import base64
import plistlib
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import testflight as t


def bundle_id(ident, nombre):
    existentes = t.api("GET", f"/bundleIds?filter[identifier]={ident}")["data"]
    for b in existentes:
        if b["attributes"]["identifier"] == ident:
            return b["id"]
    return t.api("POST", "/bundleIds", {"data": {"type": "bundleIds", "attributes": {
        "identifier": ident, "name": nombre, "platform": "IOS"}}})["data"]["id"]


def perfil(ident, nombre, cert):
    bundle = bundle_id(ident, nombre)
    if ident == t.BUNDLE:
        caps = t.api("GET", f"/bundleIds/{bundle}/bundleIdCapabilities")["data"]
        if not any(c["attributes"]["capabilityType"] == "USERNOTIFICATIONS_TIMESENSITIVE" for c in caps):
            raise SystemExit("Activa Time Sensitive Notifications para Naru en Apple Developer.")
        if not any(c["attributes"]["capabilityType"] == "PUSH_NOTIFICATIONS" for c in caps):
            t.api("POST", "/bundleIdCapabilities", {"data": {
                "type": "bundleIdCapabilities", "attributes": {"capabilityType": "PUSH_NOTIFICATIONS"},
                "relationships": {"bundleId": {"data": {"type": "bundleIds", "id": bundle}}}}})
    for p in t.api("GET", f"/bundleIds/{bundle}/profiles?limit=50")["data"]:
        a = p["attributes"]
        if a["profileType"] != "IOS_APP_STORE" or a["profileState"] != "ACTIVE":
            continue
        datos = base64.b64decode(a["profileContent"])
        ent = plistlib.loads(datos[datos.index(b"<?xml"):datos.index(b"</plist>")+8])["Entitlements"]
        if ident == t.BUNDLE and (ent.get("aps-environment") != "production" or
                                  not ent.get("com.apple.developer.usernotifications.time-sensitive")):
            continue
        if any(c["id"] == cert for c in t.api("GET", f"/profiles/{p['id']}/certificates")["data"]):
            return datos
    nuevo = t.api("POST", "/profiles", {"data": {
        "type": "profiles", "attributes": {"name": f"{nombre} App Store {datetime.now():%Y-%m-%d %H%M}",
                                           "profileType": "IOS_APP_STORE"},
        "relationships": {"bundleId": {"data": {"type": "bundleIds", "id": bundle}},
                          "certificates": {"data": [{"type": "certificates", "id": cert}]}}}})
    return base64.b64decode(nuevo["data"]["attributes"]["profileContent"])


def main():
    cer, salida = map(Path, sys.argv[1:])
    serie = subprocess.check_output(["openssl", "x509", "-inform", "DER", "-in", str(cer), "-noout",
                                     "-serial"], text=True).split("=")[1].strip().upper()
    certs = t.api("GET", "/certificates?filter[certificateType]=IOS_DISTRIBUTION,DISTRIBUTION&limit=50")["data"]
    cert = next(c["id"] for c in certs if c["attributes"]["serialNumber"].upper().lstrip("0") == serie.lstrip("0"))
    for extension, nombre in [("", "Naru"), ("extension", "Naru Avisos"), ("compartir", "Naru Compartir"),
                              ("widgets", "Naru Widgets")]:
        ident = t.BUNDLE + ("." + extension if extension else "")
        ruta = salida.with_name(extension + ".mobileprovision") if extension else salida
        ruta.write_bytes(perfil(ident, nombre, cert))
        print("Perfil listo", ident)


if __name__ == "__main__":
    main()
