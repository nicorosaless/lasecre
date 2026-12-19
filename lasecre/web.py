"""La web con las sesiones de la persona, desde una pestaña propia por CDP (`web_*`).

- **Perfiles.** Una tabla declarativa dice, por host, a qué navegador va cada
  web, dónde puede estar la pestaña y cómo se entra: los perfiles de los
  módulos (`Modulo.perfiles_web`), al
  Chrome headless de la secre (`secre`, :9337), con sus sesiones; todo
  lo demás, al Helium de Ubuntu (:9222), con las sesiones reales de la persona.
- **Pestaña propia.** Cada navegador tiene una pestaña de la secre, creada en
  segundo plano y registrada por su id. Todo gesto va a esa pestaña, nunca a
  la activa, así que no se pisa la de los hilos de T3 ni hace falta tomar el
  escritorio. `cerrar` la cierra.
- **Gestos con referencia.** `estado` marca cada control visible con su `ref`
  (`data-secre-ref`); `pulsar`, `escribir` y `elegir` actúan sobre una ref. El
  modelo no evalúa JavaScript: no hay `evaluate_script`.
- **Login en proceso con `pw`.** Antes de pedir la contraseña se comprueba que
  la pestaña está en https y en un dominio de la entrada (`url` y `hosts`, que
  `pw` guarda en claro). El valor viaja por stdin al puente, que vuelve a
  comprobar el dominio justo antes de teclearlo. Ni la contraseña ni un código
  vuelven al modelo, a un log o a la memoria. Un código que solo tiene la persona, lo
  rellena `pedir_dato(destino="chrome", pestana="web", selector=SELECTOR_CODIGO)`.
- **La guarda.** Lo que compromete (pagar, enviar, borrar, confirmar, aceptar)
  pasa solo con la petición explícita de la persona o con su sí, atado al dominio y
  al importe que se ven (`guarda_cua.faltan`). En un host sensible (bancos,
  pagos, Stripe, la seguridad de una cuenta), cualquier gesto que no sea
  seguir un enlace pide el sí, y la petición explícita no basta.
- **Ficheros.** `subir` adjunta un fichero de las carpetas de la persona
  (`RAICES_SUBIDA`) a un campo de fichero; sacar datos de la caja pide la
  petición explícita de la persona o su sí, como confirmar. `descargar` pulsa y
  guarda lo que baje (50 MB como mucho cada fichero) en
  `~/Documents/secre/<host>`, o en la carpeta del perfil, con nombre limpio.
- **Capturas.** Solo de páginas que no son un login, un código ni un QR, y en
  memoria. Antes de una tarjeta de aprobación irreversible sale una captura
  como evidencia; tras el gesto aprobado, otra como prueba.

Sin Hermes: el aprobador, la evidencia y el almacén llegan inyectados.
"""

from __future__ import annotations

import base64
import hashlib
import ipaddress
import json
import os
import re
import shutil
import tempfile
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from lasecre.control_web import del_agente
from lasecre.guarda_cua import Veredicto, compromiso_en_pagina, dominio_de, faltan, importe_de
from lasecre.permisos import IRREVERSIBLES, Accion
from lasecre.progreso import es_pagina_web_de_verificacion
from lasecre.pw import CredencialesPw, PwError, host_coincide, host_de
from lasecre.chrome import AccesoError, ChromeLocal, redactar

PUERTOS = {"secre": 9337, "helium": 9222}
SELECTOR_CODIGO = '[data-secre-login="otp"]'
_SELECTOR = '[data-secre-login="{}"]'
LIMITE_TEXTO = 20000
LIMITE_TEXTO_GESTO = 6000
_INTENTOS_LOGIN = 10
_PROHIBIDO_RUTA = re.compile(r"logout|logoff|log-out|signout|sign-out|cerrar-?sesion|"
                             r"tancar-?sessio|desconectar", re.IGNORECASE)
_HOSTS_INTERNOS = (".localhost", ".local", ".internal", ".lan", ".home.arpa", ".ts.net")
# De dónde se puede subir un fichero (facturas, informes), relativo a la casa:
# lo que la persona manda por Telegram y sus carpetas de documentos.
RAICES_SUBIDA = (
    ".hermes/profiles/secretaria-upc/cache/documents",
    ".hermes/profiles/secretaria-upc/cache/images",
    ".hermes/profiles/secretaria-upc/cache/adjuntos",
    "Documents",
    "Documentos",
    "Downloads",
)
CARPETA_DESCARGAS = "Documents/secre"
LIMITE_DESCARGA = 50 * 1024 * 1024


# --- perfiles ---------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Perfil:
    """Cómo se usa una web: navegador, hosts, entrada de `pw` y receta de login.

    `hosts` enruta (un host de la página o un subdominio suyo); `permitidos`
    dice dónde puede estar la pestaña (por defecto, `hosts`; vacíos los dos,
    cualquier web pública en https). `login`: `formulario` (usuario,
    contraseña y TOTP de `pw` en la pestaña propia) o `delegado` (lo completa
    `asegurar(raiz)`, la receta propia de quien declara el perfil; tras ella,
    `destino_tras_login(url)` dice adónde volver y `es_login(url)` qué es aún
    una página de login). `carpeta`: dónde guarda
    `descargar`, relativa a la casa (por defecto `Documents/secre/<host>`).
    `confirma`: botones propios
    de esa web que comprometen a la persona aunque la guarda genérica no los
    conozca; los que además casan con `borra` piden «borrar».
    """

    nombre: str
    navegador: str
    hosts: tuple[str, ...] = ()
    permitidos: tuple[str, ...] = ()
    entrada_pw: str | None = None
    login: str = "formulario"
    carpeta: str | None = None
    confirma: re.Pattern | None = None
    borra: re.Pattern | None = None
    asegurar: Callable[[Path], dict] | None = None
    es_login: Callable[[str], bool] | None = None
    destino_tras_login: Callable[[str], str | None] | None = None

    def compromiso(self, etiqueta: str) -> Accion | None:
        """La acción que pide `etiqueta` según las palabras propias del perfil."""
        if self.confirma is None or not self.confirma.search(etiqueta or ""):
            return None
        return Accion.BORRAR if self.borra is not None and self.borra.search(etiqueta) else Accion.ENVIAR

    def admite(self, host: str) -> bool:
        lista = self.permitidos or self.hosts
        return not lista or any(host_coincide(h, host) for h in lista)


def _perfiles_de_modulos() -> tuple[Perfil, ...]:
    from lasecre import modulo

    return tuple(p for m in modulo.MODULOS.values() if m.perfiles_web is not None for p in m.perfiles_web())


PERFILES: tuple[Perfil, ...] = (
    # Los que traen los módulos (`Modulo.perfiles_web`).
    *_perfiles_de_modulos(),
    # Cualquier otra web, con las sesiones reales de la persona.
    Perfil("helium", "helium"),
)
_POR_NOMBRE = {p.nombre: p for p in PERFILES}
GENERICO = _POR_NOMBRE["helium"]

# Bancos, pagos y la seguridad de las cuentas: cualquier gesto pide el sí.
HOSTS_SENSIBLES: tuple[str, ...] = (
    "bbva.es", "bbva.com", "bancosantander.es", "santander.es", "caixabank.es", "caixabank.com",
    "imaginbank.com", "ing.es", "ingdirect.es", "bancsabadell.com", "sabadell.com",
    "bankinter.com", "openbank.es", "kutxabank.es", "unicajabanco.es", "abanca.com",
    "evobanco.com", "ibercaja.es", "cajamar.es", "myinvestor.es", "revolut.com", "n26.com",
    "wise.com", "traderepublic.com", "paypal.com", "stripe.com", "bizum.es", "redsys.es",
    "adyen.com", "klarna.com", "checkout.com", "myaccount.google.com", "account.apple.com",
    "appleid.apple.com", "account.microsoft.com", "agenciatributaria.gob.es",
    "agenciatributaria.es", "sede.seg-social.gob.es",
)
_RUTA_SENSIBLE = re.compile(
    r"/(settings/(security|billing|payment\w*|keys|tokens)|security|seguridad|seguretat|"
    r"checkout|pago|pagos|pagament|payment|payments|billing|facturacion|wallet|"
    r"two[-_]?factor|2fa|password|contrasena)(/|$|\?)",
    re.IGNORECASE,
)


def perfil_para(url: str) -> Perfil:
    """El perfil de una URL por su host; si no es de ninguno, el genérico."""
    host = host_de(url)
    for perfil in PERFILES:
        if perfil.hosts and any(host_coincide(h, host) for h in perfil.hosts):
            return perfil
    return GENERICO


def es_sensible(url: str) -> bool:
    """¿Banco, pago o seguridad de una cuenta? Ahí cualquier gesto pide el sí."""
    try:
        partes = urlsplit(url or "")
    except ValueError:
        return True
    host = (partes.hostname or "").lower()
    return any(host_coincide(h, host) for h in HOSTS_SENSIBLES) or bool(
        _RUTA_SENSIBLE.search(partes.path or "/"))


def _host_interno(host: str) -> bool:
    if not host or host == "localhost" or host.endswith(_HOSTS_INTERNOS) or "." not in host:
        return True
    try:
        ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        return False
    return True


def normalizar(url: str, perfil: Perfil) -> str | None:
    """La URL a la que puede ir la pestaña de `perfil`, o None.

    Solo https (http se sube), sin usuario ni contraseña en la URL, nunca la
    propia caja (localhost, IPs, la tailnet) ni cerrar la sesión de la persona.
    """
    if not isinstance(url, str):
        return None
    try:
        partes = urlsplit(url.strip())
        host = (partes.hostname or "").lower().rstrip(".")
    except ValueError:
        return None
    if partes.scheme == "http":
        partes = partes._replace(scheme="https")
    if partes.scheme != "https" or partes.username or partes.password:
        return None
    if _host_interno(host) or not perfil.admite(host) or _PROHIBIDO_RUTA.search(partes.path):
        return None
    return urlunsplit(partes)


def _enlace_permitido(url: str, perfil: Perfil) -> bool:
    """Un enlace de la página que se puede ofrecer y seguir: https, del perfil
    y sin cerrar sesión. `href="#"` sale como `…/pagina#` y también vale."""
    return isinstance(url, str) and url.startswith("https://") and normalizar(url, perfil) is not None


def _navega(enlace: str, actual: str) -> bool:
    """¿El enlace lleva a otra página? `href="#"` o un ancla de la misma
    página suelen ser botones con JavaScript: no cuentan como seguir un enlace."""
    if not enlace:
        return False
    try:
        return urlsplit(enlace)._replace(fragment="") != urlsplit(actual)._replace(fragment="")
    except ValueError:
        return False


def _pagina_valida(url: str, perfil: Perfil) -> bool:
    try:
        partes = urlsplit(url or "")
    except ValueError:
        return False
    host = (partes.hostname or "").lower()
    return partes.scheme == "https" and not _host_interno(host) and perfil.admite(host)


# --- JavaScript de la pestaña ---------------------------------------------------------
# Partes de muchas webs son web
# components con shadow DOM: `innerText` y `querySelectorAll` no entran ahí,
# así que se recorren todas las raíces y el texto se compone siguiendo los slots.

COMUN_JS = r'''const raices=()=>{const out=[document];for(let i=0;i<out.length;i++)for(const x of out[i].querySelectorAll("*"))if(x.shadowRoot)out.push(x.shadowRoot);return out};
const todos=s=>raices().flatMap(r=>[...r.querySelectorAll(s)]);
const buscar=s=>{for(const r of raices()){const e=r.querySelector(s);if(e)return e}return null};
const padre=e=>e.parentElement||(e.parentNode&&e.parentNode.host)||null;
// Hay que componer a mano todo lo que contiene un shadow root y, dentro de
// cada uno, lo que envuelve un <slot>: su innerText no ve lo insertado.
const conSombra=new Set();const marcar=q=>{while(q&&!conSombra.has(q)){conSombra.add(q);q=padre(q)}};
for(const r of raices().slice(1)){marcar(r.host);for(const s of r.querySelectorAll("slot"))marcar(s.parentElement)}
const BLOQUE=/^(block|flex|grid|list-item|table|table-row|flow-root)$/;
const plano=e=>{if(!e)return "";if(!conSombra.has(e))return e.innerText||"";const out=[];let n=0;
const ir=nodo=>{if(n++>30000)return;
if(nodo.nodeType===3){out.push(nodo.data);return}
if(nodo.nodeType===11){for(const h of nodo.childNodes)ir(h);return}
if(nodo.nodeType!==1)return;
const t=nodo.tagName;if(t==="SCRIPT"||t==="STYLE"||t==="TEMPLATE")return;
const st=getComputedStyle(nodo);if(st.display==="none"||st.visibility==="hidden")return;
// Lo que va fuera de pantalla (avisos para lectores de pantalla) no se ve.
if(t!=="SLOT"&&st.display!=="contents"&&!conSombra.has(nodo)&&!nodo.shadowRoot){const b=nodo.getBoundingClientRect();if((b.width<=1&&b.height<=1)||b.right<-50)return}
const bloque=BLOQUE.test(st.display)||t==="BR";if(bloque)out.push("\n");
if(t==="SLOT"){for(const a of nodo.assignedNodes({flatten:true}))ir(a)}
else if(!conSombra.has(nodo)&&!nodo.shadowRoot)out.push(nodo.innerText||"");
else for(const h of (nodo.shadowRoot||nodo).childNodes)ir(h);
if(bloque)out.push("\n")};
ir(e);return out.join("").replace(/[ \t ]+/g," ").replace(/ *\n[\s]*/g,"\n").trim()};
const vis=e=>{const r=e.getBoundingClientRect();if(r.width<=0||r.height<=0)return false;const st=getComputedStyle(e);return st.visibility!=="hidden"&&st.display!=="none"};
const limpio=t=>(t||"").replace(/\s+/g," ").trim().slice(0,100);
const MENU="header,nav,[role=menubar],sca-menu-desktop-item";
const tieneMenu=q=>q.matches(MENU)||!!q.querySelector(MENU);
const rechazarCookies=()=>{const no=document.getElementById("didomi-notice-disagree-button");if(no&&no.offsetParent)no.click()};
const porRef=ref=>buscar('[data-secre-ref="'+ref+'"]');
'''

# El aviso de cookies (Didomi) ocupa el principio de cada página: se rechazan
# las no esenciales y su texto no vuelve al modelo.
LEER_JS = r'''(()=>{''' + COMUN_JS + r'''rechazarCookies();
if(!document.body)return JSON.stringify({url:location.href,texto:"",enlaces:[]});
const aviso=document.getElementById("didomi-host");let t=plano(document.body);if(aviso&&aviso.innerText)t=t.replace(aviso.innerText,"");
return JSON.stringify({url:location.href,titulo:document.title,texto:t.trim(),enlaces:todos("a[href]").map(e=>({texto:limpio(e.innerText),url:e.href}))})})()'''

# Marca cada elemento visible que se puede usar con `data-secre-ref=N`. Además
# de los controles, cuenta lo que tiene cursor de mano: las tarjetas y huecos
# de cita de Angular son divs con un (click). Nunca un campo de contraseña.
ELEMENTOS_JS = r'''(()=>{''' + COMUN_JS + r'''rechazarCookies();
const aviso=document.getElementById("didomi-host");
for(const e of todos("[data-secre-ref]"))e.removeAttribute("data-secre-ref");
const sel='a[href],button,input,select,textarea,[role=button],[role=link],[role=option],[role=tab],[role=checkbox],[role=radio],[role=combobox],[role=menuitem],[role=switch],ion-item[button],ion-select,ion-radio,ion-checkbox,ion-segment-button,[onclick]';
const vistos=new Set(),lista=[];
const meter=e=>{if(vistos.has(e)||(aviso&&aviso.contains(e))||!vis(e))return;vistos.add(e);lista.push(e)};
for(const e of todos(sel))meter(e);
// Controles hechos como web component sin rol ni cursor: <ui-select-...>.
const CONTROL=/(^|-)(select|button|btn|check|checkbox|radio|input|toggle|switch|dropdown|picker|option|chip|datepicker|upload|file)(-|$)/i;
for(const e of todos("*"))if(e.tagName.includes("-")&&!e.tagName.startsWith("ION-")&&CONTROL.test(e.tagName)&&!e.querySelector(sel)&&!(e.shadowRoot&&e.shadowRoot.querySelector(sel)))meter(e);
for(const e of todos("div,span,li,section,article,ion-card,ion-item,img,p,h2,h3,h4")){
if(lista.length>400)break;
if(getComputedStyle(e).cursor!=="pointer")continue;
const arriba=padre(e);if(arriba&&getComputedStyle(arriba).cursor==="pointer")continue;
if(e.querySelector(sel)||e.closest(sel))continue;
meter(e)}
const salida=[];let n=0;
for(const e of lista){
if(e.type==="password"||salida.length>=250)continue;
n+=1;e.setAttribute("data-secre-ref",String(n));
const raiz=e.getRootNode();const porId=i=>(raiz.getElementById?raiz:document).getElementById(i);
const img=e.querySelector&&e.querySelector("img[alt]");
const por=(e.getAttribute("aria-labelledby")||"").split(/\s+/).map(i=>i&&porId(i)).filter(Boolean).map(x=>x.innerText).join(" ");
const etiqueta=limpio(e.getAttribute("aria-label")||por||(e.labels&&e.labels[0]&&e.labels[0].innerText)||e.placeholder||plano(e)||e.getAttribute("title")||(img&&img.alt)||(e.tagName==="INPUT"&&["submit","button"].includes(e.type)?e.value:""));
const d={ref:n,tipo:e.tagName.toLowerCase()+(e.type&&e.tagName!=="BUTTON"&&e.tagName!=="SELECT"?":"+e.type:"")+(e.getAttribute("role")?"["+e.getAttribute("role")+"]":""),texto:etiqueta};
if(e.matches("input:not([type=checkbox]):not([type=radio]):not([type=file]),textarea"))d.valor=limpio(e.value);
if(e.matches("input[type=checkbox],input[type=radio]"))d.marcado=e.checked;
if(e.tagName==="SELECT"){d.opciones=[...e.options].slice(0,40).map(o=>limpio(o.text));const o=e.options[e.selectedIndex];if(o)d.valor=limpio(o.text)}
if(e.tagName==="A")d.url=e.href;
if(etiqueta&&etiqueta.length<30){
// La tarjeta del elemento: el antepasado más grande en el que su texto sale
// una sola vez («Pedir cita» de un médico, no de la lista entera).
const veces=t=>(t||"").replace(/\s+/g," ").split(etiqueta).length-1;let p=null;
for(let q=padre(e);q&&q!==document.body&&!tieneMenu(q)&&veces(plano(q))<=1;q=padre(q))p=q;
const texto=p?plano(p):"",largo=texto.replace(/\s+/g," ").trim().length;
if(p&&largo>etiqueta.length+15&&largo<600){const c=limpio(texto.split("\n").filter(l=>l.trim()).slice(0,3).join(" · "));if(c&&c!==etiqueta)d.contexto=c.slice(0,120)}}
if(e.disabled||e.getAttribute("aria-disabled")==="true")d.deshabilitado=true;
// Un hueco de cita elegido solo cambia de clase: que se vea.
if(["aria-selected","aria-pressed","aria-checked"].some(a=>e.getAttribute(a)==="true")||/(^|[\s_-])(selected|active|checked|seleccionad[oa])($|[\s_-])/i.test(typeof e.className==="string"?e.className:""))d.seleccionado=true;
salida.push(d)}
return JSON.stringify({url:location.href,titulo:document.title,elementos:salida})})()'''

DESCRIBIR_JS = r'''(ref=>{''' + COMUN_JS + r'''const e=porRef(ref);
if(!e)return JSON.stringify({existe:false,url:location.href});
const f=e.closest("form");
// Lo que se confirma: el bloque más grande que contiene el botón una sola vez,
// sin el menú. En el resumen de una cita: médico, centro, día y hora.
const propio=plano(e).replace(/\s+/g," ").trim();
const veces=t=>propio?(t||"").replace(/\s+/g," ").split(propio).length-1:0;let p=null;
for(let q=padre(e);q&&q!==document.body&&!tieneMenu(q)&&veces(plano(q))<=1;q=padre(q))p=q;
const botones=new Set(p?[...p.querySelectorAll("button,a,[role=button],[role=tab]")].map(b=>(b.innerText||"").replace(/\s+/g," ").trim()):[]);
const lineas=p?plano(p).split("\n").map(l=>l.trim()).filter(l=>l&&l!==propio&&!botones.has(l)&&!/^\d+$/.test(l)&&!/^(keyboard_arrow|arrow_|check|close)/.test(l)):[];
return JSON.stringify({existe:true,url:location.href,titulo:document.title,resumen:lineas.slice(0,16).join(" · ").slice(0,450),
etiqueta:limpio(e.getAttribute("aria-label")||propio||e.value||e.getAttribute("title")),
password:e.type==="password",fichero:e.type==="file",select:e.tagName==="SELECT",
login:e.hasAttribute("data-secre-login"),
enlace:e.tagName==="A"&&e.href?e.href:"",
botones_formulario:f?[...f.querySelectorAll("button,input[type=submit]")].map(b=>limpio(b.innerText||b.value)):[]})})'''

ELEGIR_JS = r'''((ref,opcion)=>{''' + COMUN_JS + r'''const e=porRef(ref);
if(!e||e.tagName!=="SELECT")return JSON.stringify({ok:false,estado:"elemento_no_encontrado"});
const o=[...e.options].find(o=>o.text.replace(/\s+/g," ").trim()===opcion);
if(!o)return JSON.stringify({ok:false,estado:"opcion_no_encontrada"});
e.value=o.value;e.dispatchEvent(new Event("input",{bubbles:true}));e.dispatchEvent(new Event("change",{bubbles:true}));
return JSON.stringify({ok:true})})'''

# Los campos de un login, marcados con `data-secre-login` (como `pw fill`):
# el puente rellena por ese selector y el valor nunca entra en el JavaScript.
CAMPOS_LOGIN_JS = r'''(()=>{''' + COMUN_JS + r'''
for(const e of todos("[data-secre-login]"))e.removeAttribute("data-secre-login");
const txt=e=>[e.autocomplete,e.name,e.id,e.placeholder,e.getAttribute("aria-label")].join(" ").toLowerCase();
const inputs=todos("input").filter(e=>vis(e)&&!e.disabled&&!e.readOnly);
const password=inputs.find(e=>e.type==="password");
const otp=inputs.find(e=>e.autocomplete==="one-time-code")||inputs.find(e=>e.type!=="password"&&e.type!=="hidden"&&/otp|totp|2fa|mfa|one.?time|verification|verificaci|c[oó]digo|\bcodi\b|\bcode\b|\bpin\b|passcode|\bsms\b/.test(txt(e)));
const usuario=inputs.find(e=>/\b(username|email)\b/.test(e.autocomplete||""))||inputs.find(e=>["email","text","tel"].includes(e.type)&&e!==otp&&/user|email|e-mail|login|account|identifier|correo|usuari|dni|nif|nie|documento/.test(txt(e)));
if(usuario)usuario.setAttribute("data-secre-login","usuario");
if(password)password.setAttribute("data-secre-login","password");
if(otp)otp.setAttribute("data-secre-login","otp");
const error=todos("[role=alert],.alert-error,.alert-danger,.error-message,#input-error,.kc-feedback-text,.pf-m-danger").some(e=>vis(e)&&(e.innerText||"").trim());
return JSON.stringify({url:location.href,titulo:document.title,cargada:document.readyState==="complete",usuario:!!usuario,password:!!password,otp:!!otp,error})})()'''


def llamada(funcion: str, *argumentos) -> str:
    return funcion + "(" + ",".join(json.dumps(a, ensure_ascii=False) for a in argumentos) + ")"


# --- el puente ---------------------------------------------------------------------------


class PestanaCdp(ChromeLocal):
    """La pestaña propia de la secre en un navegador por CDP (`secre-cdp.mjs`).

    Nace en segundo plano (`nueva`), su id queda en `web-<navegador>-tab` y
    cada llamada nombra ese id: el puente nunca usa la pestaña activa.
    """

    def __init__(self, raiz, navegador: str) -> None:
        if navegador not in PUERTOS:
            raise ValueError(f"navegador desconocido {navegador!r}")
        super().__init__(raiz, registro=f"web-{navegador}-tab", inicio="about:blank")
        self.navegador = navegador
        self.puerto = PUERTOS[navegador]
        self.origen_acceso = None

    def _llamar(self, action, timeout=60, **datos):
        return super()._llamar(action, timeout, puerto=self.puerto, **datos)

    def abrir(self):
        r = self._llamar("nueva")
        tab = r.get("tab")
        if not isinstance(tab, str) or not tab:
            raise AccesoError("El navegador no abrió la pestaña")
        self.tab = tab
        self.raiz.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = os.open(self.registro, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(tab)

    def _sin_pestana(self):
        if self.tab is None:
            raise AccesoError("No hay pestaña propia abierta")

    def senal(self) -> dict:
        self._sin_pestana()
        return self._llamar("senal")

    def captura(self) -> dict:
        """La señal de la página y, si no es sensible, su PNG en memoria."""
        self._sin_pestana()
        r = self._llamar("captura")
        if r.get("png"):
            try:
                r["png"] = base64.b64decode(r["png"], validate=True)
            except (ValueError, TypeError):
                raise AccesoError("El navegador no devolvió una captura válida") from None
        return r

    def rellenar(self, selector, texto, enter=False, hosts=None):
        if self.tab is None:
            return {"ok": False, "estado": "sin_pestana"}
        datos = {"selector": selector, "texto": texto, "enter": bool(enter)}
        if hosts:
            datos["hosts"] = list(hosts)
        if self.origen_acceso:
            datos["origenAcceso"] = self.origen_acceso
        return self._llamar("rellenar", **datos)

    def cerrar(self) -> dict:
        if self.tab is None:
            return {"ok": True}
        if self._llamar("cerrar").get("ok") is not True:
            raise AccesoError("Cierre sin confirmar")
        try:
            if self.registro.read_text().strip() == self.tab:
                self.registro.unlink()
        except FileNotFoundError:
            pass
        self.tab = None
        return {"ok": True}


class PestanaWeb:
    """Las lecturas y los gestos sobre la pestaña de un `PestanaCdp`/`ChromeLocal`."""

    def __init__(self, chrome) -> None:
        self.chrome = chrome

    @property
    def abierta(self) -> bool:
        return getattr(self.chrome, "tab", None) is not None

    def ir(self, url: str) -> None:
        self.chrome.ir(url)

    def senal(self) -> dict:
        return self.chrome.senal()

    def campos_login(self) -> dict:
        return self.chrome.js(CAMPOS_LOGIN_JS)

    def leer(self) -> dict:
        return self.chrome.js(LEER_JS)

    def elementos(self) -> dict:
        return self.chrome.js(ELEMENTOS_JS)

    def describir(self, ref: int) -> dict:
        return self.chrome.js(llamada(DESCRIBIR_JS, str(ref)))

    def clic(self, ref: int) -> dict:
        return self.chrome.gesto("clic", ref=ref)

    def teclear(self, ref: int, texto: str, enter: bool) -> dict:
        return self.chrome.gesto("teclear", ref=ref, texto=texto, enter=enter)

    def subir(self, ref: int, fichero: str, hosts=None) -> dict:
        # Con `hosts`, el puente comprueba justo antes de subir que la pestaña
        # sigue en https y en ese dominio (como `rellenar`).
        return self.chrome.gesto("subir", ref=ref, fichero=fichero, hosts=list(hosts or ()))

    def elegir(self, ref: int, opcion: str) -> dict:
        return self.chrome.js(llamada(ELEGIR_JS, str(ref), opcion))

    def descargar(self, ref: int, carpeta: str) -> dict:
        return self.chrome.gesto("clic_descarga", ref=ref, carpeta=carpeta, limite=LIMITE_DESCARGA)

    def rellenar(self, selector: str, texto: str, enter: bool = False, hosts=None) -> dict:
        return self.chrome.rellenar(selector, texto, enter, hosts=hosts)

    def tiene_campo(self, selector: str) -> bool:
        return self.chrome.tiene_campo(selector)

    def captura(self) -> dict:
        return self.chrome.captura()

    def png(self) -> bytes:
        return self.chrome.png()

    def cerrar(self) -> dict:
        return self.chrome.cerrar()


# --- el driver -----------------------------------------------------------------------------


def _sin_aprobador(accion: str, detalle: str) -> dict:
    return {"ok": False, "aprobado": False, "estado": "sin_aprobacion"}


class Web:
    """`web_abrir`, `web_estado`, `web_pulsar`, `web_escribir`, `web_elegir`,
    `web_login`, `web_captura` y `web_cerrar` sobre la pestaña propia."""

    REGISTRO_PERFIL = "web-perfil"

    def __init__(
        self,
        raiz: Path | str,
        *,
        pestana_de: Callable[[str], object] | None = None,
        credenciales_de: Callable[[str], object] = CredencialesPw,
        entradas_pw: Callable[[], dict[str, tuple[str, ...]]] | None = None,
        aprobar: Callable[[str, str], dict] | None = None,
        respalda: Callable[[str | None], bool] | None = None,
        gastar: Callable[[Accion, Callable[[object], bool], str], str | None] | None = None,
        evidencia: Callable[[bytes, str], None] | None = None,
        asegurar: dict[str, Callable[[], dict]] | None = None,
        pausa: Callable[[], None] | None = None,
        casa: Path | str | None = None,
        contaminado: Callable[[], bool] | None = None,
    ) -> None:
        self.raiz = Path(raiz)
        self.casa = Path(casa) if casa is not None else Path.home()
        # ¿Ha leído el turno contenido de fuera (`guarda_envios`)? Sin quien lo
        # diga, se da por contaminado: subir pide siempre el sí.
        self.contaminado = contaminado or (lambda: True)
        self._pestana_de = pestana_de or (lambda nav: PestanaWeb(PestanaCdp(self.raiz, nav)))
        self.credenciales_de = credenciales_de
        self.entradas_pw = entradas_pw or entradas_de_pw
        self.aprobar = aprobar or _sin_aprobador
        # respalda(peticion_explicita) -> ¿cita a la persona de verdad? (`peticiones`).
        self.respalda = respalda or (lambda _peticion: False)
        self.gastar = gastar or (lambda accion, coincide, uso: None)
        self.evidencia = evidencia
        # La receta de login de cada perfil delegado, por nombre de perfil.
        self.asegurar = {p.nombre: (lambda p=p: p.asegurar(self.raiz))
                         for p in PERFILES if p.asegurar is not None} | (asegurar or {})
        self.pausa = pausa or (lambda: time.sleep(1))
        self._pestanas: dict[str, object] = {}
        self._cerrojo = threading.RLock()

    # --- estado propio ----------------------------------------------------------------------

    def _pestana(self, navegador: str):
        if navegador not in self._pestanas:
            self._pestanas[navegador] = self._pestana_de(navegador)
        return self._pestanas[navegador]

    @property
    def perfil(self) -> Perfil | None:
        try:
            nombre = (self.raiz / self.REGISTRO_PERFIL).read_text(encoding="utf-8").strip()
        except OSError:
            return None
        return _POR_NOMBRE.get(nombre)

    def _guardar_perfil(self, perfil: Perfil | None) -> None:
        ruta = self.raiz / self.REGISTRO_PERFIL
        if perfil is None:
            try:
                ruta.unlink()
            except OSError:
                pass
            return
        self.raiz.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = os.open(ruta, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(perfil.nombre)

    def pestana_dato(self):
        """La pestaña a la que `pedir_dato(pestana="web")` lleva el dato."""
        from lasecre.control_web import REFRESCAR, reserva
        if reserva(self.raiz) or (self.raiz / REFRESCAR).exists():
            return None
        perfil = self.perfil
        return None if perfil is None else self._pestana(perfil.navegador)

    # --- operaciones ---------------------------------------------------------------------------

    @del_agente
    def abrir(self, url: str, perfil: str | None = None) -> dict:
        with self._cerrojo:
            if perfil is not None and perfil not in _POR_NOMBRE:
                return {"ok": False, "estado": "perfil_desconocido", "perfiles": sorted(_POR_NOMBRE)}
            elegido = _POR_NOMBRE[perfil] if perfil else perfil_para(url if isinstance(url, str) else "")
            destino = normalizar(url, elegido)
            if destino is None:
                return {"ok": False, "estado": "destino_no_autorizado"}
            try:
                self._pestana(elegido.navegador).ir(destino)
            except AccesoError:
                return {"ok": False, "estado": "navegador_no_disponible", "navegador": elegido.navegador}
            self._guardar_perfil(elegido)
            return self.estado()

    @del_agente
    def estado(self, texto: bool = True, limite: int = LIMITE_TEXTO) -> dict:
        with self._cerrojo:
            perfil = self.perfil
            if perfil is None:
                return {"ok": False, "estado": "sin_pestana", "siguiente": "web_abrir(url)"}
            pestana = self._pestana(perfil.navegador)
            try:
                senal = pestana.senal()
                url = senal.get("url") or ""
                if not _pagina_valida(url, perfil):
                    return {"ok": False, "estado": "pagina_no_permitida", "perfil": perfil.nombre}
                lista = pestana.elementos().get("elementos") or []
                verificacion = es_pagina_web_de_verificacion(url, senal.get("titulo") or "", senal)
                campos = pestana.campos_login() if verificacion else {}
                lectura = pestana.leer() if texto and not verificacion else {}
            except AccesoError:
                return {"ok": False, "estado": "navegador_no_disponible", "perfil": perfil.nombre}
            salida = {
                "ok": True, "perfil": perfil.nombre, "url": redactar(url),
                "titulo": senal.get("titulo") or "", "verificacion": verificacion,
                "sensible": es_sensible(url), "captcha": bool(senal.get("captcha")),
                "elementos": self._elementos(lista, perfil, verificacion),
            }
            if verificacion:
                # Ni el texto ni lo que hay en los campos: puede ser un correo,
                # un teléfono o un código.
                cl = {k: bool(campos.get(k)) for k in ("usuario", "password", "otp")}
                salida["campos_login"] = cl
                if cl["password"] or cl["usuario"]:
                    prefijo = (
                        "Hay campos de login (los input de contraseña se ocultan de elementos por "
                        "seguridad): llama ya a web_login() para rellenarlos con pw; no escribas "
                        "tú ninguna clave."
                    )
                else:
                    prefijo = "Es un login o una verificación: web_login() lo rellena con pw."
                salida["siguiente"] = (
                    f"{prefijo} Si pide un código que solo tiene la persona: pedir_dato("
                    f"tipo=\"codigo\", destino=\"chrome\", pestana=\"web\", "
                    f"selector='{SELECTOR_CODIGO}'). Si pide aprobar en el móvil "
                    "o escanear un QR, díselo a la persona.")
            elif texto:
                cuerpo = lectura.get("texto") or ""
                salida["texto"] = cuerpo[:limite]
                if len(cuerpo) > limite:
                    salida["truncado"] = True
            if salida["captcha"]:
                salida["aviso"] = "Hay un CAPTCHA: no lo resuelvas tú; avisa a la persona."
            return salida

    def pulsar(self, ref, peticion_explicita: str | None = None) -> dict:
        def gesto(pestana, perfil, ref, d):
            fallo, accion, que = _decision_de_clic(perfil, d)
            if fallo:
                return fallo, None
            if accion is not None:
                fallo = self._permiso(accion, d, que, peticion_explicita)
                if fallo:
                    return fallo, None
                if pestana.describir(ref) != d:
                    return {"ok": False, "estado": "pagina_cambiada",
                            "aviso": "Revisa la oferta y la acción antes de continuar."}, None
            return pestana.clic(ref), (accion, que)
        return self._gesto(ref, gesto)

    def escribir(self, ref, texto: str, enter: bool = False,
                 peticion_explicita: str | None = None) -> dict:
        if not isinstance(texto, str) or len(texto) > 2000:
            return {"ok": False, "estado": "texto_no_valido"}

        def gesto(pestana, perfil, ref, d):
            if d.get("password") or d.get("login"):
                return {"ok": False, "estado": "campo_de_contrasena",
                        "siguiente": "Las credenciales las pone web_login; un código, pedir_dato."}, None
            accion, que = None, d.get("etiqueta") or ""
            if enter:
                pagina = f"{d.get('titulo') or ''} {d.get('url') or ''}"
                for boton in d.get("botones_formulario") or []:
                    accion = compromiso_en_pagina(boton, pagina) or perfil.compromiso(boton)
                    if accion is not None:
                        que = boton
                        break
            if accion is None and es_sensible(d.get("url") or ""):
                accion = Accion.COMANDO
            if accion is not None:
                fallo = self._permiso(accion, d, que, peticion_explicita)
                if fallo:
                    return fallo, None
                if pestana.describir(ref) != d:
                    return {"ok": False, "estado": "pagina_cambiada",
                            "aviso": "Revisa la oferta y la acción antes de continuar."}, None
            return pestana.teclear(ref, texto, bool(enter)), (accion, que)
        return self._gesto(ref, gesto)

    def elegir(self, ref, opcion: str) -> dict:
        def gesto(pestana, perfil, ref, d):
            if not d.get("select"):
                return {"ok": False, "estado": "no_es_un_desplegable",
                        "aviso": "Si es un desplegable de la web, púlsalo y pulsa la opción."}, None
            accion = Accion.COMANDO if es_sensible(d.get("url") or "") else None
            if accion is not None:
                fallo = self._permiso(accion, d, f"{d.get('etiqueta') or ''}: {opcion}", None)
                if fallo:
                    return fallo, None
            return pestana.elegir(ref, opcion), None
        return self._gesto(ref, gesto)

    def subir(self, ref, ruta: str, peticion_explicita: str | None = None) -> dict:
        """Adjunta un fichero de las carpetas de la persona al campo de fichero `ref`.

        Es sacar datos de la caja. Sin tarjeta solo si la cita de la persona
        (`peticion_explicita`, respaldada por `peticiones`) nombra el fichero
        y el turno no ha leído nada de fuera; si no, su sí por Telegram, con
        la ruta y el dominio. Tras el sí se vuelve a mirar el fichero y la
        página, y el puente comprueba el host justo antes de subir."""
        fichero, fallo = self._fichero_de_subida(ruta)
        if fallo:
            return fallo

        def gesto(pestana, perfil, ref, d):
            if not d.get("fichero"):
                return {"ok": False, "estado": "no_es_un_campo_de_fichero"}, None
            que = f"subir {self._ruta_visible(fichero)}"
            cita = peticion_explicita if (_nombra_fichero(peticion_explicita, fichero)
                                          and not self.contaminado()) else None
            fallo = self._permiso(Accion.ENVIAR, d, que, cita)
            if fallo:
                return fallo, None
            # Mientras la persona decidía, el fichero o la página han podido cambiar.
            otra_vez, fallo = self._fichero_de_subida(ruta)
            if fallo or otra_vez != fichero:
                return fallo or {"ok": False, "estado": "fichero_no_permitido"}, None
            host = host_de(d.get("url") or "")
            ahora = pestana.senal().get("url") or ""
            if not host or host_de(ahora) != host or not _pagina_valida(ahora, perfil):
                return {"ok": False, "estado": "pagina_cambiada",
                        "siguiente": "La página cambió: web_estado y vuelve a pedirlo."}, None
            return pestana.subir(ref, str(fichero), hosts=(host,)), (Accion.ENVIAR, que)
        return self._gesto(ref, gesto)

    def _fichero_de_subida(self, ruta) -> tuple[Path | None, dict | None]:
        """El fichero, ya resuelto, si existe y está bajo `RAICES_SUBIDA`."""
        try:
            fichero = Path(ruta).expanduser().resolve(strict=True)
        except (OSError, RuntimeError, TypeError, ValueError):
            return None, {"ok": False, "estado": "fichero_no_encontrado"}
        raices = [(self.casa / r).resolve() for r in RAICES_SUBIDA if (self.casa / r).exists()]
        if not fichero.is_file() or not any(fichero.is_relative_to(r) for r in raices):
            return None, {"ok": False, "estado": "fichero_no_permitido",
                          "aviso": "Solo ficheros que la persona mandó por Telegram o de ~/Documents, "
                                   "~/Documentos y ~/Downloads."}
        return fichero, None

    def _ruta_visible(self, fichero: Path) -> str:
        try:
            return "~/" + str(fichero.relative_to(self.casa.resolve()))
        except ValueError:
            return str(fichero)

    def descargar(self, ref) -> dict:
        """Pulsa la descarga `ref` (con las guardas de `pulsar`) y guarda lo
        que baje en la carpeta del perfil o en `~/Documents/secre/<host>`."""
        def gesto(pestana, perfil, ref, d):
            fallo, accion, que = _decision_de_clic(perfil, d)
            if fallo:
                return fallo, None
            if accion is not None:
                fallo = self._permiso(accion, d, que, None)
                if fallo:
                    return fallo, None
            host = host_de(d.get("url") or "") or "web"
            destino = self.casa / (perfil.carpeta or f"{CARPETA_DESCARGAS}/{host}")
            try:
                destino.mkdir(mode=0o700, parents=True, exist_ok=True)
                destino.chmod(0o700)
                if not perfil.carpeta:  # ~/Documents/secre, como la carpeta de cada host
                    (self.casa / CARPETA_DESCARGAS).chmod(0o700)
                temporal = Path(tempfile.mkdtemp(prefix=".bajando-", dir=destino))
            except OSError:
                return {"ok": False, "estado": "descarga_no_guardada"}, None
            try:
                respuesta = pestana.descargar(ref, str(temporal))
                salida = self._recoger_descarga(respuesta, temporal, destino)
            finally:
                # Una descarga ajena que sigue en curso no se corta: su carpeta se queda.
                if not any(temporal.iterdir()):
                    shutil.rmtree(temporal, ignore_errors=True)
            return salida, (accion, que) if accion and salida.get("ok") else None
        return self._gesto(ref, gesto)

    def _recoger_descarga(self, respuesta: dict, temporal: Path, destino: Path) -> dict:
        """Lo bajado, con nombre limpio en `destino`. Lo que bajó otra pestaña
        en la misma ventana (`ajenas`) va a ~/Downloads, que es donde iba."""
        for f in respuesta.get("ajenas") or []:
            origen = temporal / Path(str(f.get("guid") or "")).name
            if origen.is_file() and f.get("estado") == "completed":
                _guardar_descarga(origen, str(f.get("nombre") or ""), self.casa / "Downloads",
                                  privado=False)
        if not respuesta.get("ok"):
            return {k: v for k, v in respuesta.items() if k != "ajenas"}
        ficheros, grandes, rotos = [], 0, 0
        for f in respuesta.get("ficheros") or []:
            origen = temporal / Path(str(f.get("guid") or "")).name
            if not origen.is_file():
                continue
            if origen.stat().st_size > LIMITE_DESCARGA:
                grandes += 1
                origen.unlink(missing_ok=True)
                continue
            guardado = _guardar_descarga(origen, str(f.get("nombre") or ""), destino)
            if guardado is None:
                rotos += 1
                origen.unlink(missing_ok=True)
            else:
                ficheros.append(guardado)
        if not ficheros:
            estado = ("descarga_no_guardada" if rotos else
                      "descarga_demasiado_grande" if grandes else "descarga_fallida")
            return {"ok": False, "estado": estado}
        return {"ok": True, "ficheros": ficheros}

    @del_agente
    def login(self, entrada: str | None = None, peticion_explicita: str | None = None) -> dict:
        with self._cerrojo:
            perfil = self.perfil
            if perfil is None:
                return {"ok": False, "estado": "sin_pestana", "siguiente": "web_abrir(url de login)"}
            pestana = self._pestana(perfil.navegador)
            try:
                if perfil.login == "delegado":
                    return self._login_delegado(perfil, pestana)
                return self._login_formulario(perfil, pestana, entrada)
            except AccesoError:
                return {"ok": False, "estado": "navegador_no_disponible"}

    @del_agente
    def captura(self) -> dict:
        """`{"ok": True, "png": bytes}` de una página que se puede enseñar."""
        with self._cerrojo:
            perfil = self.perfil
            if perfil is None:
                return {"ok": False, "estado": "sin_pestana"}
            try:
                r = self._pestana(perfil.navegador).captura()
            except AccesoError:
                return {"ok": False, "estado": "navegador_no_disponible"}
            url, titulo = r.get("url") or "", r.get("titulo") or ""
            if not _pagina_valida(url, perfil):
                return {"ok": False, "estado": "pagina_no_permitida"}
            if es_pagina_web_de_verificacion(url, titulo, r) or not r.get("png"):
                return {"ok": False, "estado": "pagina_de_verificacion"}
            return {"ok": True, "png": r["png"], "url": redactar(url), "titulo": titulo}

    @del_agente
    def cerrar(self) -> dict:
        with self._cerrojo:
            cerradas, pendientes = [], []
            for navegador in PUERTOS:
                pestana = self._pestana(navegador)
                if getattr(pestana, "abierta", True):
                    try:
                        if pestana.cerrar().get("ok") is not True:
                            pendientes.append(navegador)
                        else:
                            cerradas.append(navegador)
                    except (AccesoError, OSError):
                        pendientes.append(navegador)
            if pendientes:
                return {"ok": False, "estado": "cierre_pendiente",
                        "navegadores": cerradas, "pendientes": pendientes}
            self._guardar_perfil(None)
            return {"ok": True, "estado": "cerrada", "navegadores": cerradas}

    # --- interno -------------------------------------------------------------------------------

    def _elementos(self, lista, perfil: Perfil, verificacion: bool) -> list[dict]:
        salida = []
        for e in lista:
            if not isinstance(e, dict):
                continue
            if "url" in e:
                if not _enlace_permitido(e["url"], perfil):
                    continue
                e = {**e, "url": redactar(e["url"])}
            if verificacion:
                e = {k: v for k, v in e.items() if k not in ("valor", "contexto")}
            salida.append(e)
        return salida

    @del_agente
    def _gesto(self, ref, hacer) -> dict:
        try:
            ref = int(ref)
        except (TypeError, ValueError):
            return {"ok": False, "estado": "ref_no_valida"}
        with self._cerrojo:
            perfil = self.perfil
            if perfil is None:
                return {"ok": False, "estado": "sin_pestana", "siguiente": "web_abrir(url)"}
            pestana = self._pestana(perfil.navegador)
            try:
                d = pestana.describir(ref)
                if not _pagina_valida(d.get("url") or "", perfil):
                    return {"ok": False, "estado": "pagina_no_permitida"}
                if not d.get("existe"):
                    return {"ok": False, "estado": "elemento_no_encontrado",
                            "aviso": "Las ref cambian con la página: pide web_estado otra vez."}
                resultado, comprometido = hacer(pestana, perfil, ref, d)
                if not resultado.get("ok"):
                    return resultado
            except AccesoError:
                return {"ok": False, "estado": "navegador_no_disponible"}
            if comprometido and comprometido[0] in IRREVERSIBLES:
                self._enviar_evidencia(pestana, f"Hecho: «{comprometido[1]}» en {dominio_de(d.get('url') or '')}")
            salida = self.estado(limite=LIMITE_TEXTO_GESTO)
            if "ficheros" in resultado:
                salida = {**salida, "ficheros": resultado["ficheros"]}
            return salida

    def _permiso(self, accion: Accion, d: dict, que: str, peticion_explicita: str | None) -> dict | None:
        url = d.get("url") or ""
        sensible = es_sensible(url)
        if not sensible and peticion_explicita and self.respalda(peticion_explicita):
            return None
        dominio = dominio_de(url)
        resumen = d.get("resumen") or ""
        importe = importe_de(que, resumen)
        veredicto = Veredicto(accion, f"«{que}»", d.get("titulo") or dominio, importe, dominio=dominio, resumen=resumen)
        try:
            if self.gastar(accion, lambda s: not faltan(s, veredicto), f"web: {que}"[:200]):
                return None
        except Exception:  # noqa: BLE001 — sin poder comprobar el sí, se pregunta
            pass
        detalle = f"{dominio}: «{que}»" + (f" por {importe}" if importe else "")
        if resumen:
            detalle += f" — {resumen}"
        detalle = detalle[:500]
        if accion in IRREVERSIBLES:
            pestana = self._pestana(self.perfil.navegador) if self.perfil else None
            if pestana is not None:
                self._enviar_evidencia(pestana, f"Antes de aprobar: {detalle}"[:900])
        aprobacion = self.aprobar(accion.value, detalle)
        if aprobacion.get("aprobado"):
            return None
        return {**aprobacion, "ok": False, "aprobado": False}

    def _enviar_evidencia(self, pestana, pie: str) -> None:
        if self.evidencia is None:
            return
        try:
            r = pestana.captura()
            if r.get("png") and not es_pagina_web_de_verificacion(r.get("url") or "",
                                                                 r.get("titulo") or "", r):
                self.evidencia(r["png"], pie)
        except Exception:  # noqa: BLE001 — sin evidencia, el gesto sigue su curso
            pass

    def _login_delegado(self, perfil: Perfil, pestana) -> dict:
        senal = pestana.senal()
        volver = senal.get("url") or ""
        resultado = self.asegurar[perfil.nombre]() if perfil.nombre in self.asegurar else {
            "ok": False, "estado": "sin_receta_de_login"}
        if not resultado.get("ok"):
            return {"ok": False, "estado": resultado.get("estado") or "acceso_sin_confirmar"}
        # No repetir la URL transitoria del proveedor con su estado anterior:
        # adónde se vuelve lo dice el perfil (p. ej. un salto CAS).
        es_login = perfil.es_login or (lambda _url: False)
        destino = normalizar(volver, perfil)
        if destino and perfil.destino_tras_login is not None:
            destino = perfil.destino_tras_login(destino)
        if not destino:
            return {"ok": False, "estado": "acceso_sin_confirmar"}
        pestana.ir(destino)
        final = pestana.senal()
        url = final.get("url") or ""
        if (not _pagina_valida(url, perfil) or es_login(url)
                or host_de(url) != host_de(destino) or not final.get("cargada")
                or any(final.get(k) for k in ("password", "otp", "qr", "captcha"))):
            return {"ok": False, "estado": "acceso_sin_confirmar"}
        return {"ok": True, "estado": "autenticado", "perfil": perfil.nombre}

    def _entrada_para(self, perfil: Perfil, host: str, entrada: str | None) -> tuple[str | None, dict | None]:
        nombre = entrada or perfil.entrada_pw
        if nombre:
            return nombre, None
        try:
            todas = self.entradas_pw()
        except Exception:  # noqa: BLE001
            todas = {}
        candidatas = sorted(n for n, hs in todas.items() if any(host_coincide(h, host) for h in hs))
        if not candidatas:
            return None, {"ok": False, "estado": "sin_credenciales",
                          "siguiente": f"pw no tiene entrada para {host}: pide a la persona que la añada "
                                       "o que entre él; no pidas la contraseña por chat."}
        if len(candidatas) > 1:
            host_norm = (host or "").strip().lower().rstrip(".")
            exactas = [
                n for n in candidatas
                if any((h or "").strip().lower().rstrip(".") == host_norm for h in todas.get(n, ()))
            ]
            if len(exactas) == 1:
                return exactas[0], None
            return None, {"ok": False, "estado": "varias_entradas", "entradas": candidatas,
                          "siguiente": "Repite web_login(entrada=…) con la que toca."}
        return candidatas[0], None

    def _login_formulario(self, perfil: Perfil, pestana, entrada: str | None) -> dict:
        campos = pestana.campos_login()
        url = campos.get("url") or ""
        nombrada = entrada or perfil.entrada_pw
        if nombrada:
            # Con la entrada nombrada, el dominio se mira antes que los campos:
            # en una web ajena la respuesta es «no es su dominio», no «sin login».
            try:
                hosts = tuple(self.credenciales_de(nombrada).hosts())
            except PwError:
                return {"ok": False, "estado": "sin_credenciales", "entrada": nombrada}
            if not url.startswith("https://") or not any(host_coincide(h, host_de(url)) for h in hosts):
                return {"ok": False, "estado": "host_no_coincide", "entrada": nombrada,
                        "siguiente": "La página no es de un dominio de esa entrada de pw: no se rellena."}
        if not any(campos.get(k) for k in ("usuario", "password", "otp")):
            if es_pagina_web_de_verificacion(url, campos.get("titulo") or "", campos):
                # Un login sin campos a la vista: «elige cuenta», un botón
                # «Entrar»… No hay sesión todavía.
                return {"ok": False, "estado": "login_sin_campos",
                        "siguiente": "Es un login sin campos a la vista (elegir cuenta, un botón "
                                     "«Entrar»): web_estado, pulsa el paso que toca y repite web_login."}
            return {"ok": True, "estado": "sin_login",
                    "aviso": "No hay campos de login en la página: ya hay sesión o el login "
                             "está en otra página."}
        host = host_de(url)
        nombre, fallo = self._entrada_para(perfil, host, entrada)
        if fallo:
            return fallo
        credencial = self.credenciales_de(nombre)
        try:
            hosts = tuple(credencial.hosts())
        except PwError:
            return {"ok": False, "estado": "sin_credenciales", "entrada": nombre}
        if not url.startswith("https://") or not any(host_coincide(h, host) for h in hosts):
            return {"ok": False, "estado": "host_no_coincide", "entrada": nombre,
                    "siguiente": "La página no es de un dominio de esa entrada de pw: no se rellena."}
        if es_sensible(url):
            fallo = self._permiso(Accion.COMANDO, {"url": url, "titulo": campos.get("titulo")},
                                  f"Iniciar sesión con la entrada {nombre} de pw", None)
            if fallo:
                return fallo
        enviados = {"usuario": False, "password": False, "otp": False}
        esperas = 0
        cargadas = None
        for _ in range(_INTENTOS_LOGIN):
            if not campos.get("cargada", True):
                self.pausa()
                campos = pestana.campos_login()
                continue
            url = campos.get("url") or ""
            if not _pagina_valida(url, perfil):
                return {"ok": False, "estado": "redirigido_fuera", "entrada": nombre}
            en_dominio = any(host_coincide(h, host_de(url)) for h in hosts)
            hay = {k: bool(campos.get(k)) for k in enviados}
            if not any(hay.values()):
                if campos.get("error"):
                    return {"ok": False, "estado": "login_rechazado", "entrada": nombre}
                if any(enviados.values()):
                    return {"ok": True, "estado": "autenticado", "entrada": nombre,
                            "perfil": perfil.nombre}
                return {"ok": True, "estado": "sin_login"}
            if not en_dominio:
                # El login siguió a otro dominio (SSO) que la entrada no nombra.
                return {"ok": False, "estado": "host_no_coincide", "entrada": nombre,
                        "siguiente": "Si es legítimo, la persona puede añadirlo con `pw also`."}
            if hay["password"] and enviados["password"]:
                if campos.get("error") or esperas >= 2:
                    return {"ok": False, "estado": "login_rechazado", "entrada": nombre}
                esperas += 1
            elif hay["password"]:
                cargadas = cargadas or self._cargar(credencial)
                if cargadas is None:
                    return {"ok": False, "estado": "sin_credenciales", "entrada": nombre}
                if hay["usuario"] and not enviados["usuario"]:
                    self._rellenar(pestana, "usuario", cargadas.usuario, False, hosts)
                    enviados["usuario"] = True
                self._rellenar(pestana, "password", cargadas.password.revelar(), True, hosts)
                enviados["password"] = True
                esperas = 0
            elif hay["otp"] and enviados["otp"]:
                if campos.get("error") or esperas >= 2:
                    return {"ok": False, "estado": "codigo_rechazado", "entrada": nombre}
                esperas += 1
            elif hay["otp"]:
                try:
                    codigo = credencial.totp()
                except PwError:
                    return {"ok": False, "estado": "requiere_2fa", "entrada": nombre,
                            "selector": SELECTOR_CODIGO,
                            "siguiente": ("La web pide un código que pw no genera. pedir_dato("
                                          "tipo=\"codigo\", para_que=\"<qué web>\", destino=\"chrome\", "
                                          f"pestana=\"web\", selector='{SELECTOR_CODIGO}') y luego "
                                          "web_estado.")}
                self._rellenar(pestana, "otp", codigo.revelar(), True, hosts)
                enviados["otp"] = True
                esperas = 0
            elif hay["usuario"] and enviados["usuario"]:
                if esperas >= 2:
                    return {"ok": False, "estado": "acceso_sin_confirmar", "entrada": nombre}
                esperas += 1
            else:
                cargadas = cargadas or self._cargar(credencial)
                if cargadas is None:
                    return {"ok": False, "estado": "sin_credenciales", "entrada": nombre}
                self._rellenar(pestana, "usuario", cargadas.usuario, True, hosts)
                enviados["usuario"] = True
                esperas = 0
            self.pausa()
            campos = pestana.campos_login()
        return {"ok": False, "estado": "acceso_sin_confirmar", "entrada": nombre}

    @staticmethod
    def _cargar(credencial):
        try:
            return credencial.cargar()
        except PwError:
            return None

    @staticmethod
    def _rellenar(pestana, campo: str, valor: str, enter: bool, hosts) -> None:
        r = pestana.rellenar(_SELECTOR.format(campo), valor, enter, hosts=hosts)
        if not r.get("ok"):
            # Sin el valor en el mensaje: el estado lo pone el puente.
            raise AccesoError(f"no se pudo rellenar {campo}: {r.get('estado') or 'fallo'}")


# Controles bidi (U+202A–U+202E, U+2066–U+2069): «factura‮gpj.exe» se lee al revés.
_NOMBRE_RARO = re.compile("[\x00-\x1f\x7f/\\\\:*?\"<>|\u202a-\u202e\u2066-\u2069]+")
MAX_NOMBRE = 180


def _nombre_limpio(nombre: str) -> str:
    """Sin rutas, controles ni bidi, y en 180 bytes como mucho con su extensión."""
    limpio = _NOMBRE_RARO.sub("_", Path(nombre.replace("\\", "/")).name).strip(" .") or "documento"
    base, extension = os.path.splitext(limpio)
    if len(extension.encode()) > 16:
        base, extension = limpio, ""
    while len((base + extension).encode()) > MAX_NOMBRE:
        base = base[:-1]
    return (base.rstrip(" .") or "documento") + extension


def _guardar_descarga(origen: Path, nombre: str, destino: Path, privado: bool = True) -> dict | None:
    """Mueve `origen` a `destino` con un nombre limpio, sin pisar nada (0600 si
    es privado). None si no se pudo: nunca deja escapar un OSError."""
    try:
        destino.mkdir(parents=True, exist_ok=True)
        limpio = _nombre_limpio(nombre)
        base, extension = os.path.splitext(limpio)
        ruta = destino / limpio
        n = 2
        while ruta.exists():
            ruta = destino / f"{base} ({n}){extension}"
            n += 1
        shutil.move(str(origen), ruta)
        if privado:
            ruta.chmod(0o600)
        h, tam = hashlib.sha256(), 0
        with ruta.open("rb") as fh:
            while bloque := fh.read(1 << 20):
                h.update(bloque)
                tam += len(bloque)
    except OSError:
        return None
    return {"ruta": str(ruta), "nombre": ruta.name, "bytes": tam, "sha256": h.hexdigest()}


def _decision_de_clic(perfil: Perfil, d: dict) -> tuple[dict | None, Accion | None, str]:
    """Lo que piden `pulsar` y `descargar` antes de un clic de verdad:
    `(fallo, acción que pide el sí o None, etiqueta)`. Un enlace fuera del
    perfil, sin https, a la caja o a cerrar sesión no se sigue; un botón que
    compromete (guarda genérica o palabras del perfil) o cualquier botón en
    un host sensible pide el sí."""
    enlace = d.get("enlace") or ""
    if enlace and not _enlace_permitido(enlace, perfil):
        return {"ok": False, "estado": "destino_no_autorizado"}, None, ""
    que = d.get("etiqueta") or ""
    url = d.get("url") or ""
    navega = _navega(enlace, url)
    accion = compromiso_en_pagina(que, f"{d.get('titulo') or ''} {url}")
    if accion is None and not navega:
        accion = perfil.compromiso(que)
    if accion is None and es_sensible(url) and not navega:
        accion = Accion.COMANDO
    return None, accion, que


def _normal(texto: str) -> str:
    import unicodedata

    sin = unicodedata.normalize("NFKD", texto or "")
    return "".join(c for c in sin if not unicodedata.combining(c)).lower()


def _nombra_fichero(cita: str | None, fichero: Path) -> bool:
    """¿La cita de la persona nombra el fichero? Su nombre, o la raíz del nombre
    (sin extensión; `_`, `-` y `.` cuentan como espacios)."""
    if not cita:
        return False
    texto = " " + re.sub(r"[\s_.-]+", " ", _normal(cita)) + " "
    nombre = _normal(fichero.name)
    raiz = re.sub(r"[\s_.-]+", " ", _normal(fichero.stem)).strip()
    return bool(nombre and nombre in _normal(cita)) or bool(raiz and f" {raiz} " in texto)


def entradas_de_pw(almacen: Path | str | None = None) -> dict[str, tuple[str, ...]]:
    """Cada entrada de `pw` con sus dominios, leídos en claro sin descifrar."""
    from lasecre.pw import ALMACEN

    raiz = Path(almacen or ALMACEN)
    salida = {}
    for ruta in sorted(raiz.glob("*.sops.json")):
        nombre = ruta.name.removesuffix(".sops.json")
        try:
            salida[nombre] = CredencialesPw(nombre, almacen=raiz).hosts()
        except PwError:
            continue
    return salida


def captura_pestana_propia(raiz: Path | str) -> dict | None:
    """Lo que enseña ahora la pestaña propia del último perfil (`PestanaCdp.captura`),
    o None si no hay. Para el capturador del progreso, desde otro proceso."""
    perfil = Web(raiz).perfil
    if perfil is None:
        return None
    pestana = PestanaCdp(raiz, perfil.navegador)
    if pestana.tab is None:
        return None
    try:
        return pestana.captura()
    except AccesoError:
        return None
