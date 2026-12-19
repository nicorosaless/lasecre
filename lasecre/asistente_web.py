"""La web de bienvenida del enlace (contrato v1 §5): `GET /` y `POST /api/setup/<paso>`.

`scripts/secre-enlace-t3` llama a `manejar(...)` antes que a sus rutas; si
devuelve None, la petición no es de aquí y sigue su camino.

Solo entra el dueño:

- por `tailscale serve`, con `Tailscale-User-Login` igual a `dueno_login` de
  `instancia.toml`; si la instancia aún no tiene dueño, el primer login que
  llega la reclama;
- o una petición local directa: IP de loopback y ninguna cabecera de proxy.

Los `POST` piden `Content-Type: application/json` y, si traen `Origin`, que
sea el mismo host: un formulario de otra web no puede mandar JSON sin
preflight, y el enlace no contesta preflights.
"""

from __future__ import annotations

import html
import ipaddress
import json
from urllib.parse import urlsplit

from lasecre import instancia as inst_mod
from lasecre import setup

CABECERAS_PROXY = ("x-forwarded-for", "tailscale-user-login", "forwarded", "x-real-ip", "x-forwarded-host",
                   "x-forwarded-proto")
PREFIJO = "/api/setup/"
MAX_CUERPO = 64 * 1024

TITULOS = {
    "dueno": "Tu cuenta",
    "modelo": "El modelo",
    "composio": "Composio",
    "apps": "Gmail y Calendar",
    "servicios": "Servicios",
    "emparejar": "Tu iPhone",
}
ESTADOS = {"hecho": "Hecho", "pendiente": "Falta", "error": "Error"}

Respuesta = tuple[int, str, bytes]


def _json(estado: int, datos: dict) -> Respuesta:
    return estado, "application/json; charset=utf-8", json.dumps(datos, ensure_ascii=False).encode()


def _texto(estado: int, texto: str) -> Respuesta:
    return estado, "text/plain; charset=utf-8", texto.encode()


def _es_local(cabeceras: dict, ip: str) -> bool:
    if any(c in cabeceras for c in CABECERAS_PROXY):
        return False
    try:
        direccion = ipaddress.ip_address((ip or "").split("%", 1)[0])
    except ValueError:
        return False
    mapeada = getattr(direccion, "ipv4_mapped", None)
    return (mapeada or direccion).is_loopback


def _autorizar(ent: setup.Entorno, cabeceras: dict, ip: str) -> Respuesta | None:
    """None si puede pasar; si no, la respuesta de rechazo."""
    try:
        inst = inst_mod.leer(ent.raiz)
    except inst_mod.InstanciaRota:
        return _texto(500, "instancia.toml está roto: secre doctor")
    if _es_local(cabeceras, ip):
        return None
    login = (cabeceras.get("tailscale-user-login") or "").strip()
    if not login:
        return _texto(403, "Solo el dueño, por Tailscale")
    if inst is None or not inst.dueno_login:
        nombre = (cabeceras.get("tailscale-user-name") or "").strip() or None
        ent.raiz.mkdir(parents=True, exist_ok=True)
        inst_mod.cambiar(ent.raiz, dueno_login=login, dueno_nombre=nombre)
        return None
    if login != inst.dueno_login:
        return _texto(403, "Esta instancia es de otra persona")
    return None


def _mismo_origen(cabeceras: dict) -> bool:
    origen = cabeceras.get("origin")
    if not origen:
        return True
    host = cabeceras.get("x-forwarded-host") or cabeceras.get("host") or ""
    return urlsplit(origen).netloc.lower() == host.lower()


# --- POST /api/setup/<paso> ----------------------------------------------

class _Malo(ValueError):
    pass


def _texto_o_none(datos: dict, clave: str) -> str | None:
    valor = datos.get(clave)
    if valor is None or valor == "":
        return None
    if not isinstance(valor, str):
        raise _Malo(f"{clave} debe ser texto")
    return valor


def _lista(datos: dict, clave: str) -> list[str]:
    valor = datos.get(clave) or []
    if not isinstance(valor, list) or not all(isinstance(v, str) for v in valor):
        raise _Malo(f"{clave} debe ser una lista de nombres")
    return valor


def _ejecutar_paso(ent: setup.Entorno, paso: str, datos: dict) -> dict | None:
    t = lambda c: _texto_o_none(datos, c)  # noqa: E731
    if paso == "estado":
        return setup.estado(ent)
    if paso == "dueno":
        return setup.dueno(ent, login=t("login"))
    if paso == "modelo":
        proveedor = t("proveedor")
        if not proveedor:
            raise _Malo("falta proveedor")
        return setup.modelo(ent, proveedor, modelo=t("modelo"), razonamiento=t("razonamiento"),
                            clave=t("clave"), api=t("api"))
    if paso == "modelos":  # las sugerencias del proveedor con esa clave (o la guardada)
        proveedor = t("proveedor")
        if not proveedor:
            raise _Malo("falta proveedor")
        return setup.modelos_disponibles(ent, proveedor, clave=t("clave"), api=t("api"))
    if paso == "composio":
        return setup.composio(ent, t("clave"))
    if paso == "apps":
        return setup.apps(ent, conectar=t("conectar"))
    if paso == "modulos":
        return setup.modulos(ent, activar=_lista(datos, "activar"), desactivar=_lista(datos, "desactivar"),
                             acepto_riesgo=datos.get("acepto_riesgo") is True)
    if paso == "servicios":
        return setup.servicios(ent)
    if paso == "emparejar":
        r = setup.emparejar(ent, nombre=t("nombre"))
        if r.get("enlace"):
            r["qr_svg"] = ent._qr_svg(r["enlace"])
        return r
    return None


def _post(ent: setup.Entorno, paso: str, cabeceras: dict, cuerpo: bytes) -> Respuesta:
    if not _mismo_origen(cabeceras):
        return _json(403, {"ok": False, "error": "otro origen"})
    if (cabeceras.get("content-type") or "").split(";")[0].strip().lower() != "application/json":
        return _json(415, {"ok": False, "error": "manda JSON"})
    if len(cuerpo or b"") > MAX_CUERPO:
        return _json(413, {"ok": False, "error": "demasiado grande"})
    try:
        datos = json.loads(cuerpo or b"{}")
    except ValueError:
        return _json(400, {"ok": False, "error": "JSON roto"})
    if not isinstance(datos, dict):
        return _json(400, {"ok": False, "error": "se espera un objeto"})
    try:
        r = _ejecutar_paso(ent, paso, datos)
    except _Malo as exc:
        return _json(400, {"ok": False, "error": str(exc)})
    if r is None:
        return _json(404, {"ok": False, "error": f"no hay paso «{paso}»"})
    return _json(200, r)


# --- GET / ---------------------------------------------------------------

e = html.escape

CSS = """
:root{color-scheme:light dark;--fondo:#f4f7f2;--carta:#fff;--texto:#1d2a22;--suave:#5d6b62;--verde:#2f7a4f;
--verde-suave:#e3f1e8;--rojo:#b3261e;--borde:#dfe6e0}
@media (prefers-color-scheme:dark){:root{--fondo:#0f1512;--carta:#18211c;--texto:#e6efe9;--suave:#9aaba1;
--verde:#6fcf97;--verde-suave:#1f3428;--rojo:#f2b8b5;--borde:#2a3530}}
*{box-sizing:border-box}body{margin:0;font:16px/1.45 system-ui,-apple-system,sans-serif;background:var(--fondo);
color:var(--texto)}main{max-width:34rem;margin:0 auto;padding:1.25rem 1rem 3rem}h1{font-size:1.6rem;margin:.2rem 0}
.sub{color:var(--suave);margin:0 0 1.2rem}section{background:var(--carta);border:1px solid var(--borde);
border-radius:14px;padding:1rem;margin:0 0 .8rem}h2{font-size:1.05rem;margin:0;display:flex;
justify-content:space-between;gap:.5rem}.marca{font-size:.8rem;font-weight:600;padding:.1rem .55rem;
border-radius:99px;background:var(--verde-suave);color:var(--verde)}.pendiente .marca{background:transparent;
border:1px solid var(--borde);color:var(--suave)}.error .marca{color:var(--rojo);background:transparent;
border:1px solid var(--rojo)}.detalle{color:var(--suave);margin:.35rem 0 0;overflow-wrap:anywhere}
a.boton,button{display:inline-block;margin:.6rem .4rem 0 0;padding:.6rem 1rem;border-radius:10px;border:0;
background:var(--verde);color:#fff;font:inherit;font-weight:600;text-decoration:none;cursor:pointer}
@media (prefers-color-scheme:dark){a.boton,button{color:#0f1512}}
input,select{width:100%;margin:.5rem 0 0;padding:.6rem;border-radius:10px;border:1px solid var(--borde);
background:var(--fondo);color:var(--texto);font:inherit}code{font-family:ui-monospace,monospace;
background:var(--verde-suave);padding:.1rem .35rem;border-radius:6px;overflow-wrap:anywhere}
.codigo{font-size:1.5rem;letter-spacing:.08em}.qr{background:#fff;padding:.8rem;border-radius:12px;
max-width:16rem;margin:.6rem auto}.qr svg{display:block;width:100%;height:auto}.resultado{margin:.5rem 0 0}
summary{cursor:pointer;color:var(--verde);font-weight:600;margin:.6rem 0 0}[hidden]{display:none}
"""

JS = """
function sugerir(f){var p=f.querySelector('[name=proveedor]');if(!p||p.tagName!=='SELECT')return;
var datos={proveedor:p.value};['clave','api'].forEach(function(k){var i=f.querySelector('[name='+k+']');
if(i&&i.value)datos[k]=i.value});var api=f.querySelector('.solo-custom');if(api)api.hidden=p.value!=='custom';
var lista=document.getElementById(f.querySelector('[name=modelo]').getAttribute('list'));
var nota=f.querySelector('.sugerencias');nota.textContent='Buscando los modelos de '+p.value+'…';
fetch('/api/setup/modelos',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(datos)})
.then(function(r){return r.json()}).then(function(r){lista.textContent='';(r.modelos||[]).forEach(function(m){
var o=document.createElement('option');o.value=m;lista.appendChild(o)});nota.textContent=r.detalle||''})
.catch(function(){nota.textContent=''})}
document.querySelectorAll('form[data-paso=modelo]').forEach(function(f){
['proveedor','clave','api'].forEach(function(k){var i=f.querySelector('[name='+k+']');
if(i)i.addEventListener('change',function(){sugerir(f)})});sugerir(f)});
document.querySelectorAll('form[data-paso]').forEach(function(f){f.addEventListener('submit',function(ev){
ev.preventDefault();var datos={};new FormData(f).forEach(function(v,k){if(v!=='')datos[k]=v});
var sal=f.querySelector('.resultado');sal.textContent='Un momento…';
fetch('/api/setup/'+f.dataset.paso,{method:'POST',headers:{'Content-Type':'application/json'},
body:JSON.stringify(datos)}).then(function(r){return r.json()}).then(function(r){var a=r.accion_humana;
if(a&&a.url){sal.textContent='';var l=document.createElement('a');l.className='boton';l.href=a.url;
l.target='_blank';l.rel='noopener';l.textContent=a.texto||'Abrir';sal.appendChild(l);
if(a.codigo){var c=document.createElement('p');c.innerHTML='Código: ';var k=document.createElement('code');
k.className='codigo';k.textContent=a.codigo;c.appendChild(k);sal.appendChild(c)}}
else if(a&&a.orden){sal.textContent='En la terminal: '+a.orden}
else if(r.ok===false||r.estado==='error'){sal.textContent=r.detalle||r.error||'No ha ido bien'}
else{sal.textContent=r.detalle||'Hecho';setTimeout(function(){location.reload()},
(r.detalle||'').indexOf('ojo:')>=0?5000:400)}}).catch(function(){sal.textContent='No he podido hablar con la máquina'})})});
"""


def _accion(a: dict | None) -> str:
    if not a:
        return ""
    texto = e(a.get("texto") or "Abrir")
    if a.get("tipo") == "orden":
        return f'<p class="detalle">{texto}. En la terminal: <code>{e(a.get("orden", ""))}</code></p>'
    partes = []
    if a.get("url"):
        partes.append(f'<a class="boton" href="{e(a["url"])}" target="_blank" rel="noopener">{texto}</a>')
    if a.get("codigo"):
        partes.append(f'<p>Código: <code class="codigo">{e(a["codigo"])}</code></p>')
    return "".join(partes)


def _form(paso: str, campos: str, boton: str) -> str:
    return (f'<form data-paso="{e(paso)}">{campos}<button type="submit">{e(boton)}</button>'
            '<div class="resultado" aria-live="polite"></div></form>')


def _form_modelo(con_chatgpt: bool, actual: str | None = None) -> str:
    """ChatGPT y, siempre al lado, la clave de otro proveedor: un login de ChatGPT
    a medias no esconde las demás opciones. El modelo se escribe o se elige de la
    lista que da el proveedor con tu clave (`POST /api/setup/modelos`); sin clave
    nueva vale la que ya está guardada."""
    proveedores = [*sorted(setup.PROVEEDORES_CLAVE), setup.CUSTOM]
    opciones = "".join(f'<option value="{e(n)}"{" selected" if n == actual else ""}>{e(n)}</option>'
                       for n in proveedores)
    chatgpt = (_form("modelo", f'<input type="hidden" name="proveedor" value="{e(setup.CODEX)}">',
                     "Entrar con ChatGPT") + '<p class="detalle">O usa la clave de otro proveedor:</p>'
               if con_chatgpt else "")
    return chatgpt + _form(
        "modelo", f'<select name="proveedor" aria-label="Proveedor">{opciones}</select>'
        '<input name="clave" type="password" placeholder="Clave de API (vacía: la que ya guardaste)"'
        ' aria-label="Clave de API" autocomplete="off">'
        '<input name="api" class="solo-custom" hidden placeholder="URL OpenAI-compatible (…/v1)" aria-label="URL">'
        '<input name="modelo" list="modelos-sugeridos" placeholder="Modelo" aria-label="Modelo" required'
        ' autocomplete="off"><datalist id="modelos-sugeridos"></datalist>'
        '<p class="detalle sugerencias" aria-live="polite"></p>', "Guardar")


def _formularios(p: dict, pasos: dict, actual: str | None = None) -> str:
    paso, hecho = p["paso"], p["estado"] == "hecho"
    if paso == "modelo":
        if hecho:
            return ('<details><summary>Cambiar de modelo o de clave</summary>'
                    f'{_form_modelo(con_chatgpt=True, actual=actual)}</details>')
        # Con el código de ChatGPT en pantalla, el botón sobra; el resto de proveedores, no.
        return _form_modelo(con_chatgpt=not p.get("accion_humana"))
    if paso == "composio" and not hecho:
        return _form("composio", '<input name="clave" type="password" placeholder="Clave de API de Composio"'
                     ' aria-label="Clave de API de Composio" autocomplete="off" required>', "Guardar")
    if paso == "apps" and not hecho and pasos.get("composio", {}).get("estado") == "hecho":
        faltan = [app for app, estado in (p.get("apps") or {}).items() if estado != "conectado"]
        return "".join(_form("apps", f'<input type="hidden" name="conectar" value="{e(app)}">',
                             f"Conectar {setup.APPS[app]}") for app in faltan if app in setup.APPS)
    if paso == "servicios" and not hecho:
        return _form("servicios", "", "Instalar y arrancar")
    return ""


def _emparejar(ent: setup.Entorno) -> str:
    o = setup.oferta(ent)
    if not o:
        return ""
    try:
        qr = ent._qr_svg(o["enlace"])  # SVG nuestro (util/qr.py), sin datos de fuera sin escapar
    except Exception:  # noqa: BLE001 - sin QR, el enlace y el código siguen valiendo
        qr = ""
    return (f'<div class="qr">{qr}</div>'
            '<p>Escanéalo con la cámara del iPhone, o abre el enlace en el iPhone:</p>'
            f'<p><a class="boton" href="{e(o["enlace"])}">Abrir en La secre</a></p>'
            f'<p>O escribe en la app La secre este código: <code class="codigo">{e(o["codigo_corto"])}</code><br>'
            f'y esta dirección: <code>{e(o["url"])}</code></p>'
            f'<p class="detalle">Caduca a los 10 minutos ({e(o["caduca"])}). Recarga para otro.</p>')


def pagina(ent: setup.Entorno) -> str:
    r = setup.estado(ent)
    pasos = {p["paso"]: p for p in r["pasos"]}
    inst = inst_mod.leer(ent.raiz)
    saludo = f"Hola, {inst.dueno_nombre}" if inst and inst.dueno_nombre else "Hola"
    trozos = []
    for p in r["pasos"]:
        cuerpo = _accion(p.get("accion_humana")) + _formularios(p, pasos, inst.modelo_proveedor if inst else None)
        if p["paso"] == "emparejar" and pasos.get("servicios", {}).get("estado") == "hecho":
            cuerpo += _emparejar(ent)
        trozos.append(
            f'<section id="paso-{e(p["paso"])}" class="{e(p["estado"])}">'
            f'<h2>{e(TITULOS.get(p["paso"], p["paso"]))}<span class="marca">{e(ESTADOS.get(p["estado"], p["estado"]))}'
            f'</span></h2><p class="detalle">{e(p.get("detalle") or "")}</p>{cuerpo}</section>')
    lista = "Todo listo. Ya puedes hablar con la secre desde el iPhone." if r["listo"] else \
        "Unos pasos y la secre estará en tu iPhone."
    return ("<!doctype html><html lang=\"es\"><head><meta charset=\"utf-8\">"
            "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
            f"<title>La secre</title><style>{CSS}</style></head><body><main>"
            f"<h1>{e(saludo)}</h1><p class=\"sub\">{e(lista)}</p>{''.join(trozos)}</main>"
            f"<script>{JS}</script></body></html>")


def manejar(metodo: str, ruta: str, cabeceras: dict, cuerpo: bytes, ip: str, *,
            entorno: setup.Entorno | None = None) -> Respuesta | None:
    """(estado, content-type, cuerpo) si la petición es de la web de bienvenida; None si no."""
    camino = urlsplit(ruta).path
    es_web = metodo == "GET" and camino == "/"
    es_api = metodo == "POST" and camino.startswith(PREFIJO) and len(camino) > len(PREFIJO)
    if not (es_web or es_api):
        return None
    cabeceras = {k.lower(): v for k, v in (cabeceras or {}).items()}
    ent = entorno or setup.Entorno.desde_os()
    rechazo = _autorizar(ent, cabeceras, ip)
    if rechazo:
        return rechazo
    try:
        if es_web:
            return 200, "text/html; charset=utf-8", pagina(ent).encode()
        return _post(ent, camino[len(PREFIJO):], cabeceras, cuerpo)
    except inst_mod.InstanciaRota:
        return _texto(500, "instancia.toml está roto: secre doctor")
