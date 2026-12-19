"""Acceso al Racó y al resto de webs académicas desde una pestaña propia.

La pestaña es la del Chrome de la secre (`chrome.ChromeUpc`) o, en el camino
antiguo, del Helium del Mac. La lista de destinos vive en `destinos`; el login
de la UPC y el de Google con la cuenta de la UPC los teclea `AccesoRaco`, sin
que la contraseña ni el TOTP salgan de este proceso.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import os
from pathlib import Path
import subprocess
import time
from urllib.parse import urlsplit

from lasecre.chrome import AccesoError
from lasecre_upc.raco import destinos
from lasecre_upc.raco.descargas import DescargaError, guardar, nombre_de, url_de_descarga
from lasecre_upc.totp_local import AutenticadorError, AutenticadorLocal, CredencialesLocales

# La cuenta de Google de la universidad con la que se entra en sus Sites y Drive.
CUENTA_GOOGLE_UPC = ""
ATENEA_CAS = "https://atenea.upc.edu/login/index.php?authCAS=CAS"
LIMITE_TEXTO = 60000




def host_mac():
    """El host SSH del Mac con Helium (`SECRE_MAC_SSH`, o el de la caja del autor)."""
    from lasecre import legado

    return os.environ.get("SECRE_MAC_SSH") or str(legado.valor("mac_ssh") or "")


def ejecutar_mac(script):
    fallo = False
    if not host_mac():
        raise AccesoError("No hay Mac configurado (SECRE_MAC_SSH)")
    try:
        proceso = subprocess.run(
            ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", host_mac(), "osascript"],
            input=script, capture_output=True, text=True, timeout=30,
        )
        fallo = proceso.returncode != 0
    except (OSError, subprocess.SubprocessError, UnicodeError):
        fallo = True
    if fallo:
        raise AccesoError("Helium no está disponible en el Mac")
    return proceso.stdout.strip()


class HeliumMac:
    def __init__(self, raiz=None):
        self.raiz = Path(raiz or Path.home() / ".local/state/secretaria-upc")
        self.registro = self.raiz / "helium-raco-tab"
        self.tab = None
        if self.registro.exists():
            valor = self.registro.read_text().strip()
            if valor.isdigit():
                self.tab = int(valor)

    def abrir(self):
        if self.registro.exists():
            valor = self.registro.read_text().strip()
            if valor.isdigit():
                self.tab = int(valor)
                try:
                    self.estado()
                except AccesoError:
                    self.tab = None
        if self.tab is None:
            respuesta = ejecutar_mac('''tell application "Helium"
set t to make new tab at end of tabs of front window
return id of t
end tell''')
            if not respuesta.isdigit():
                raise AccesoError("No se pudo abrir la pestaña del Racó")
            self.tab = int(respuesta)
            self.raiz.mkdir(mode=0o700, parents=True, exist_ok=True)
            descriptor = os.open(self.registro, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(descriptor, "w") as fichero:
                fichero.write(str(self.tab))
        time.sleep(0.5)
        self.js('location.href="https://raco.fib.upc.edu";JSON.stringify({ok:true})')
        time.sleep(1)

    def js(self, javascript):
        if self.tab is None:
            raise AccesoError("No hay pestaña del Racó")
        script = f'''tell application "Helium"
repeat with w in windows
repeat with i from 1 to count of tabs of w
if (id of tab i of w as string) is "{self.tab}" then
set wid to id of w
set index of window id wid to 1
set active tab index of window id wid to i
delay 0.3
return execute active tab of front window javascript {json.dumps(javascript, ensure_ascii=False)}
end if
end repeat
end repeat
error "Pestaña cerrada"
end tell'''
        texto = ejecutar_mac(script)
        fallo = False
        try:
            resultado = json.loads(texto)
            fallo = not isinstance(resultado, dict)
        except (ValueError, TypeError):
            fallo = True
        if fallo:
            raise AccesoError("Helium no devolvió un estado válido")
        return resultado

    def estado(self):
        return self.js('JSON.stringify({url:location.href.split(/[?#]/)[0],password:!!document.getElementById("password"),otp:!!document.getElementById("otp"),cargada:document.readyState==="complete",error:!!document.getElementById("input-error"),google_cuenta:location.origin==="https://accounts.google.com"&&!!document.getElementById("identifierId"),google_confirmar:location.origin==="https://accounts.google.com"&&location.pathname.startsWith("/speedbump/samlconfirmaccount"),titulo:document.title})')

    def introducir_login(self, credenciales):
        valores = json.dumps({"username": credenciales.usuario, "password": credenciales.password.revelar()}, ensure_ascii=False)
        respuesta = self.accionar('''(()=>{
if(location.origin!=="https://login.upc.edu"||!location.pathname.startsWith("/realms/upc/"))return JSON.stringify({ok:false});
const datos=''' + valores + ''';
const p=document.getElementById("password"),u=document.getElementById("username"),b=document.getElementById("kc-login");
if(!p||p.type!=="password"||!b)return JSON.stringify({ok:false});
const set=(e,v)=>{Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,"value").set.call(e,v);e.dispatchEvent(new Event("input",{bubbles:true}));e.dispatchEvent(new Event("change",{bubbles:true}))};
if(u)set(u,datos.username);set(p,datos.password);p.form.requestSubmit(b);return JSON.stringify({ok:true})})()''')
        if not respuesta.get("ok"):
            raise AccesoError("La página no permite introducir el login UPC")

    def introducir_otp(self, codigo):
        respuesta = self.accionar('''(()=>{
if(location.origin!=="https://login.upc.edu"||!location.pathname.startsWith("/realms/upc/"))return JSON.stringify({ok:false});
const p=document.getElementById("otp"),b=document.getElementById("kc-login");
if(!p||!b)return JSON.stringify({ok:false});
const opciones=[...document.querySelectorAll('input[name="credentialId"],input[name="selectedCredentialId"],select[name="credentialId"] option,select[name="selectedCredentialId"] option')];
const etiqueta=e=>e.tagName==="OPTION"?e.textContent:(document.querySelector('label[for="'+CSS.escape(e.id)+'"]')||e.closest("label")||e.parentElement).textContent;
const secre=opciones.find(e=>(etiqueta(e)||"").trim()==="secre");
if(opciones.length>1&&!secre)return JSON.stringify({ok:false});
if(secre){if(secre.tagName==="OPTION"&&!secre.selected){secre.parentElement.value=secre.value;secre.parentElement.dispatchEvent(new Event("change",{bubbles:true}));return JSON.stringify({ok:false,cambio:true})}else if(secre.tagName!=="OPTION"&&!secre.checked){secre.click();return JSON.stringify({ok:false,cambio:true})}}
Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,"value").set.call(p,''' + json.dumps(codigo.revelar()) + ''');p.dispatchEvent(new Event("input",{bubbles:true}));p.form.requestSubmit(b);return JSON.stringify({ok:true})})()''')
        if respuesta.get("cambio"):
            return False
        if not respuesta.get("ok"):
            raise AccesoError("Hay que seleccionar el autenticador secre antes de introducir el código")
        return True

    def accionar(self, javascript):
        """Ejecuta un gesto (clic, submit) que puede navegar. En Helium es js."""
        return self.js(javascript)

    def ir(self, url):
        self.js('location.href=' + json.dumps(url) + ';JSON.stringify({ok:true})')
        time.sleep(1)

    def introducir_cuenta_google(self, correo):
        respuesta = self.accionar('''(()=>{
if(location.origin!=="https://accounts.google.com")return JSON.stringify({ok:false});
const i=document.getElementById("identifierId");
const b=document.querySelector("#identifierNext button")||document.getElementById("identifierNext");
if(!i||!b)return JSON.stringify({ok:false});
i.focus();Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,"value").set.call(i,''' + json.dumps(correo) + ''');
i.dispatchEvent(new Event("input",{bubbles:true}));i.dispatchEvent(new Event("change",{bubbles:true}));
b.click();return JSON.stringify({ok:true})})()''')
        if not respuesta.get("ok"):
            raise AccesoError("La página de Google no permite introducir la cuenta")

    def confirmar_cuenta_google(self):
        """«Demuestra que eres tú»: Google confirma la cuenta antes de ir al SSO de la UPC."""
        respuesta = self.accionar('''(()=>{
if(location.origin!=="https://accounts.google.com"||!location.pathname.startsWith("/speedbump/samlconfirmaccount"))return JSON.stringify({ok:false});
const b=[...document.querySelectorAll("button")].find(e=>/^(continuar|continue|continua)$/i.test(e.innerText.trim()));
if(!b)return JSON.stringify({ok:false});b.click();return JSON.stringify({ok:true})})()''')
        if not respuesta.get("ok"):
            raise AccesoError("Google no ofrece confirmar la cuenta")

    def leer(self):
        """Texto y enlaces de la pestaña, si está en un destino permitido y no es un login."""
        respuesta = self.js('''(()=>{if(!document.body)return JSON.stringify({ok:false});return JSON.stringify({ok:true,url:location.href,titulo:document.title,tipo:document.contentType,texto:document.body.innerText,enlaces:[...document.querySelectorAll("a[href]")].map(e=>({texto:e.innerText,url:e.href}))})})()''')
        url = respuesta.get("url") or ""
        if not respuesta.get("ok") or not destinos.permitido(url):
            return {"ok": False, "estado": "pagina_no_permitida"}
        if destinos.es_login(url):
            return {"ok": False, "estado": "requiere_login", "url": destinos.redactar(url.split("#")[0])}
        texto = respuesta.get("texto") or ""
        resultado = {
            "ok": True,
            "url": destinos.redactar(url),
            "titulo": respuesta.get("titulo", ""),
            "texto": texto[:LIMITE_TEXTO],
            "enlaces": [
                {"texto": (e.get("texto") or "").strip(), "url": destinos.redactar(e.get("url") or "")}
                for e in respuesta.get("enlaces") or []
                if isinstance(e, dict)
            ],
        }
        if len(texto) > LIMITE_TEXTO:
            resultado["truncado"] = True
        tipo = respuesta.get("tipo") or ""
        if tipo and tipo != "text/html":
            resultado["tipo"] = tipo
            resultado["aviso"] = "Es un fichero, no una página: bájalo con descargar_fichero."
        return resultado

    def navegar(self, url):
        destino = destinos.normalizar(url)
        if destino is None:
            return {"ok": False, "estado": "destino_no_autorizado"}
        self.ir(destino)
        return self.leer()


class AccesoRaco:
    def __init__(self, navegador=None, credenciales=None, autenticador=None, pausa=None, cuenta_google=None):
        if navegador is None:
            from lasecre_upc.raco.chrome import ChromeUbuntu
            navegador = ChromeUbuntu()
        self.navegador = navegador
        self.credenciales = credenciales or CredencialesLocales()
        self.autenticador = autenticador or AutenticadorLocal()
        self.pausa = pausa or (lambda: time.sleep(1))
        self.cuenta_google = cuenta_google or os.environ.get("SECRETARIA_CUENTA_GOOGLE") or CUENTA_GOOGLE_UPC

    def asegurar(self):
        try:
            return self._asegurar()
        except (AccesoError, AutenticadorError):
            return {"ok": False, "estado": "acceso_no_disponible"}

    def _asegurar(self):
        credenciales = self.credenciales.cargar()
        self.navegador.abrir()
        login_enviado = False
        otp_enviado = False
        for _ in range(8):
            estado = self.navegador.estado()
            if estado.get("url") in ("about:blank", "chrome://newtab/"):
                self.pausa()
                continue
            url = urlsplit(estado.get("url", ""))
            if url.scheme != "https" or url.hostname not in ("raco.fib.upc.edu", "login.upc.edu"):
                return {"ok": False, "estado": "dominio_no_autorizado"}
            if url.hostname == "raco.fib.upc.edu" and url.path == "/home/portada/" + credenciales.usuario:
                if not estado.get("cargada", True):
                    self.pausa()
                    continue
                return {"ok": True, "estado": "autenticado", "navegador": getattr(self.navegador, "nombre", "Helium"), "host": getattr(self.navegador, "host", host_mac())}
            if estado.get("error"):
                return {"ok": False, "estado": "login_rechazado"}
            if url.hostname == "login.upc.edu" and url.path.startswith("/realms/upc/"):
                if estado.get("password") and not login_enviado:
                    self.navegador.introducir_login(credenciales)
                    login_enviado = True
                elif estado.get("otp") and not otp_enviado:
                    try:
                        codigo = self.autenticador.codigo()
                    except AutenticadorError:
                        return {"ok": False, "estado": "requiere_2fa"}
                    otp_enviado = self.navegador.introducir_otp(codigo) is not False
            self.pausa()
        return {"ok": False, "estado": "acceso_sin_confirmar"}

    # --- navegar y descargar por cualquier destino académico ---------------

    def navegar(self, url):
        """Abre `url`, completa el login que salga por el camino y lee la página."""
        destino = destinos.normalizar(url)
        if destino is None:
            return {"ok": False, "estado": "destino_no_autorizado"}
        try:
            self.navegador.ir(destino)
            fallo = self._superar_login(destino)
            return fallo or self.navegador.leer()
        except (AccesoError, AutenticadorError):
            return {"ok": False, "estado": "acceso_no_disponible"}

    def descargar(self, url, raiz_upc, carpeta=None):
        """Baja `url` con la sesión del navegador a `~/src/upc/<carpeta>`.

        Si el servidor devuelve una página de login en vez del fichero, inicia
        sesión como `navegar` y lo vuelve a pedir una vez.
        """
        destino = destinos.normalizar(url)
        if destino is None:
            return {"ok": False, "estado": "destino_no_autorizado"}
        destino = url_de_descarga(destino)
        try:
            respuesta = self.navegador.descargar(destino, destinos.permitidos())
            if not respuesta.get("ok") and destinos.es_login(respuesta.get("url") or ""):
                self.navegador.ir(destino)
                fallo = self._superar_login(destino, volver=False)
                if fallo:
                    return fallo
                respuesta = self.navegador.descargar(destino, destinos.permitidos())
        except (AccesoError, AutenticadorError):
            return {"ok": False, "estado": "acceso_no_disponible"}
        if not respuesta.get("ok"):
            resultado = {"ok": False, "estado": respuesta.get("estado") or "descarga_fallida"}
            if respuesta.get("url") and destinos.permitido(respuesta["url"]):
                resultado["url"] = destinos.redactar(respuesta["url"])
            return resultado
        try:
            datos = base64.b64decode(respuesta.get("datos") or "", validate=True)
        except (binascii.Error, ValueError):
            return {"ok": False, "estado": "descarga_fallida"}
        origen = respuesta.get("url") or destino
        tipo = respuesta.get("tipo") or ""
        nombre = nombre_de(respuesta.get("disposicion") or "", origen, tipo)
        carpeta = carpeta or f"_descargas/{urlsplit(destino).hostname}"
        try:
            ruta = guardar(datos, nombre, Path(raiz_upc), carpeta)
        except DescargaError as exc:
            return {"ok": False, "estado": "carpeta_no_valida", "detalle": str(exc)}
        return {
            "ok": True,
            "ruta": str(ruta.relative_to(Path(raiz_upc).resolve())),
            "nombre": ruta.name,
            "bytes": len(datos),
            "sha256": hashlib.sha256(datos).hexdigest(),
            "tipo": tipo,
            "origen": destinos.redactar(destino),
        }

    def _superar_login(self, destino, volver=True):
        """Recorre las pantallas de login hasta salir de ellas.

        Devuelve None si la pestaña acaba en un destino permitido fuera de un
        login, o el resultado de fallo que hay que dar. Las credenciales se
        cargan solo si aparece un formulario de la UPC.
        """
        credenciales = None
        hechos = set()
        for _ in range(12):
            estado = self.navegador.estado()
            url = estado.get("url") or ""
            if url in ("about:blank", "chrome://newtab/") or not estado.get("cargada", True):
                self.pausa()
                continue
            partes = urlsplit(url)
            if not destinos.permitido(url):
                return {"ok": False, "estado": "redirigido_fuera_de_la_lista", "host": partes.hostname or ""}
            if estado.get("error"):
                return {"ok": False, "estado": "login_rechazado"}
            host, ruta = partes.hostname, partes.path
            if host == "login.upc.edu" and ruta.startswith("/realms/upc/"):
                if estado.get("password") and "login" not in hechos:
                    credenciales = credenciales or self.credenciales.cargar()
                    self.navegador.introducir_login(credenciales)
                    hechos.add("login")
                elif estado.get("otp") and "otp" not in hechos:
                    try:
                        codigo = self.autenticador.codigo()
                    except AutenticadorError:
                        return {"ok": False, "estado": "requiere_2fa"}
                    if self.navegador.introducir_otp(codigo) is not False:
                        hechos.add("otp")
                self.pausa()
                continue
            if host == "login.upc.edu":
                self.pausa()
                continue
            if host == "accounts.google.com":
                if estado.get("google_cuenta") and "google" not in hechos:
                    self.navegador.introducir_cuenta_google(self.cuenta_google)
                    hechos.add("google")
                elif estado.get("google_confirmar") and "confirmar" not in hechos:
                    self.navegador.confirmar_cuenta_google()
                    hechos.add("confirmar")
                else:
                    # Contraseña de Google, captcha, aprobar en el móvil...:
                    # nada de eso lo puede hacer la secre.
                    return {
                        "ok": False,
                        "estado": "google_requiere_intervencion",
                        "paso": ruta,
                        "titulo": estado.get("titulo") or "",
                    }
                self.pausa()
                continue
            if host == "atenea.upc.edu" and ruta.startswith("/login/"):
                if "atenea" in hechos:
                    return {"ok": False, "estado": "acceso_sin_confirmar"}
                self.navegador.ir(ATENEA_CAS)
                hechos.add("atenea")
                continue
            if hechos and volver and _sin_query(url) != _sin_query(destino) and "vuelta" not in hechos:
                # Tras un login algunos sitios dejan en su portada: se vuelve
                # una vez al destino pedido.
                hechos.add("vuelta")
                self.navegador.ir(destino)
                continue
            return None
        return {"ok": False, "estado": "acceso_sin_confirmar"}


def _sin_query(url):
    partes = urlsplit(url)
    return (partes.hostname, partes.path.rstrip("/"))
