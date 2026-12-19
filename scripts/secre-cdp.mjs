// Puente CDP local. Entrada y salida por stdin/stdout; errores sin payloads.
//
// Acciones: abrir, js, capturar, navegar, descargar, clic, clic_descarga,
// teclear, subir y rellenar (un dato de `pedir_dato` en un campo por selector).
// Las de `web_*` (lasecre/web.py): nueva (una pestaña propia en segundo
// plano), cerrar (esa pestaña), senal (¿login, contraseña, código, QR o
// CAPTCHA?) y captura (PNG solo si la página no enseña nada de eso). La de la
// app (lasecre/tareas_navegador.py): fotograma (JPEG reducido, ≤ 640 px de
// ancho, con la misma regla y solo con la página ya cargada).
//
// Quien llama (Python) ya ha comprobado la lista blanca de destinos y vuelve a
// comprobar dónde acabó la pestaña. Aquí solo se habla con un Chrome de
// 127.0.0.1: el puerto sale de `puerto` en la petición, de `--puerto N`, de
// CDP_PORT o, por defecto, 9337 (chrome-raco, headless); 9222 es el Helium
// con las sesiones de la persona. Toda acción va a la pestaña `tab` que nombra la
// petición, nunca a la activa: así no se pisa la de los hilos de T3. Las
// cookies y los tokens de la sesión no salen nunca del navegador.
import process from 'node:process';
import {createInterface} from 'node:readline';
import {inspeccionarMarcos, puntoEnMarco} from './naru-marcos.mjs';
import {formulario, dialogos} from './naru-formulario.mjs';
// La emulación dura exactamente lo que dure la conexión CDP. Solo este
// modo reserva stdin como señal de vida del proceso que controla la pestaña.
const movil = process.argv[2] === '--movil';
const lineas = process.argv[2] === '--formulario' ?
  createInterface({input:process.stdin,crlfDelay:Infinity})[Symbol.asyncIterator]() : null;
let input = '';
if (movil) input = JSON.stringify({action:'movil', puerto:process.argv[3], tab:process.argv[4]});
else if (lineas) input = (await lineas.next()).value;
else for await (const chunk of process.stdin) input += chunk;
let request;
try {request = JSON.parse(input)} catch {process.exit(1)}
const argPuerto = (() => {const i = process.argv.indexOf('--puerto'); return i > 1 ? process.argv[i + 1] : undefined})();
const PUERTO = Number(request.puerto ?? argPuerto ?? process.env.CDP_PORT ?? 9337);
if (!Number.isInteger(PUERTO) || PUERTO < 1024 || PUERTO > 65535) process.exit(1);
const BASE = `http://127.0.0.1:${PUERTO}`;
const WS = `ws://127.0.0.1:${PUERTO}/`;
// Solo en tests: escala las esperas de asentamiento sin cambiar los topes en producción.
const ESCALA_ESPERA = (() => {
  const v = Number(process.env.SECRE_CDP_ESCALA_MS);
  return Number.isFinite(v) && v > 0 && v <= 1 ? v : 1;
})();
const esperaMs = ms => Math.max(20, Math.round(ms * ESCALA_ESPERA));

// ¿La página enseña un login, una contraseña, un código, un QR o un CAPTCHA?
// Lo mira el DOM (también dentro de shadow roots), no el modelo. Con
// contraseña, código o QR no se captura nada.
const SENSIBLE_JS = String.raw`(()=>{const rs=[document];for(let i=0;i<rs.length;i++)for(const x of rs[i].querySelectorAll("*"))if(x.shadowRoot)rs.push(x.shadowRoot);
const todos=s=>rs.flatMap(r=>[...r.querySelectorAll(s)]);
const vis=e=>{const b=e.getBoundingClientRect();if(b.width<=0||b.height<=0)return false;const st=getComputedStyle(e);return st.visibility!=="hidden"&&st.display!=="none"};
const txt=e=>[e.autocomplete,e.name,e.id,e.placeholder,e.getAttribute("aria-label")].join(" ").toLowerCase();
const inputs=todos("input").filter(vis);
const password=inputs.some(e=>e.type==="password");
const pago=inputs.some(e=>/cc-|cvv|cvc|card.?number|iban/i.test(txt(e)));
const otp=inputs.some(e=>e.autocomplete==="one-time-code"||(e.type!=="password"&&e.type!=="hidden"&&/otp|totp|2fa|mfa|one.?time|verification|verificaci|c[oó]digo|\bcodi\b|\bcode\b|\bpin\b|passcode|\bsms\b/.test(txt(e))));
const cuerpo=((document.body&&document.body.innerText)||"").slice(0,20000);
const qr=todos("img,canvas,svg").some(e=>vis(e)&&/(^|[^a-z])qr([^a-z]|$)/i.test([e.getAttribute("alt"),e.getAttribute("aria-label"),e.id,typeof e.className==="string"?e.className:""].join(" ")))||/escane(a|ar|e) (el|este|aquest) (c[oó]digo|codi|qr)|scan (the|this) (qr|code)/i.test(cuerpo);
const captcha=pago||todos("iframe").some(f=>/recaptcha|hcaptcha|turnstile|captcha|arkoselabs|funcaptcha/i.test(f.src||""))||todos(".g-recaptcha,.h-captcha,.cf-turnstile,#captcha").length>0;
return JSON.stringify({url:location.href,documento:performance.timeOrigin,marcos:todos("iframe,frame").length,titulo:document.title,cargada:document.readyState==="complete",password,otp,qr,captcha})})()`;
const timer = setTimeout(() => process.exit(1), ['descargar', 'clic_descarga'].includes(request.action) ? 115000 : 55000);

// El Chrome de la secre es headless y su UA dice «HeadlessChrome». Algunos
// sitios de la UPC (UPCommons, con go-away) y Google lo bloquean. Se anuncia
// el mismo navegador sin la marca de headless.
const sinHeadless = ua => ua.replace(/HeadlessChrome/g, 'Chrome');

// `principal`: el id de la pestaña, que en Chrome es también el de su marco
// principal. Con él, los eventos `Page.frame*` de iframes (anuncios, CAPTCHA,
// analítica) no cuentan como cargas de la página.
function sesion(url, principal) {
  const ws = new WebSocket(url);
  let siguiente = 0;
  const pendientes = new Map();
  const oyentes = [];
  // Los topes de `esperar` que nadie ha resuelto: al cerrar se cancelan. Si
  // no, Node no termina hasta que vence el último (hasta 20 s de más tras
  // haber respondido; `web_abrir` tardaba ~21 s en vez de ~4).
  const topes = new Set();
  // Los eventos que han llegado: `esperar(…, desde)` da por bueno uno que
  // llegó después de `desde` aunque nadie lo escuchara aún (el navegador
  // puede mandar la respuesta y la carga en el mismo trozo).
  const vistos = [];
  const delPrincipal = msg => !principal || !msg.params || !('frameId' in msg.params) || msg.params.frameId === principal;
  ws.onmessage = event => {
    const msg = JSON.parse(event.data);
    if (msg.method && vistos.length < 5000) vistos.push({method:msg.method, params:{frameId:msg.params?.frameId}});
    if (msg.id && pendientes.has(msg.id)) {
      const {resolve, reject} = pendientes.get(msg.id);
      pendientes.delete(msg.id);
      if (msg.error) reject(Error()); else resolve(msg.result);
    } else if (msg.method) {
      for (const o of oyentes) o(msg);
    }
  };
  const abierta = new Promise((resolve, reject) => {ws.onopen = resolve; ws.onerror = reject});
  return {
    abierta,
    enviar(method, params = {}, sessionId) {
      const id = ++siguiente;
      return new Promise((resolve, reject) => {
        pendientes.set(id, {resolve, reject});
        ws.send(JSON.stringify({id, method, params, sessionId}));
      });
    },
    alEvento(method, fn) {
      oyentes.push(msg => {if (msg.method === method) fn(msg)});
    },
    // Uno de los eventos `method` (o una lista) del marco principal. La
    // promesa lleva `marca`: cuántos eventos se habían visto, para encadenar.
    esperar(method, ms, desde) {
      const metodos = [].concat(method);
      const vale = msg => metodos.includes(msg.method) && delPrincipal(msg);
      const marca = vistos.length;
      if (desde !== undefined && vistos.slice(desde).some(vale))
        return Object.assign(Promise.resolve(true), {marca});
      return Object.assign(new Promise(resolve => {
        const t = setTimeout(() => {topes.delete(t); resolve(false)}, ms);
        topes.add(t);
        oyentes.push(msg => {if (vale(msg)) {clearTimeout(t); topes.delete(t); resolve(true)}});
      }), {marca});
    },
    cerrar() {for (const t of topes) clearTimeout(t); topes.clear(); ws.close()},
  };
}

async function anunciarSinHeadless(s) {
  const version = await (await fetch(BASE + '/json/version')).json();
  const ua = version['User-Agent'] || '';
  // Un navegador con ventana (Helium) ya dice quién es: no se toca su UA.
  if (!/HeadlessChrome/.test(ua)) return;
  await s.enviar('Network.enable');
  await s.enviar('Network.setUserAgentOverride', {userAgent:sinHeadless(ua)});
}

// La sesión del navegador entero, para crear y cerrar pestañas.
async function navegador() {
  const v = await (await fetch(BASE + '/json/version')).json();
  if (!String(v.webSocketDebuggerUrl || '').startsWith(WS)) throw Error();
  const nav = sesion(v.webSocketDebuggerUrl);
  await nav.abierta;
  return nav;
}

// Las redirecciones de SSO y los retos anti-bots (meta-refresh) encadenan
// cargas. La sesión, y con ella el UA, sigue viva hasta que la pestaña pasa un
// rato sin empezar otra carga, con un tope total.
//
// Una carga acaba con `loadEventFired` o, en una SPA que cambia de ruta sin
// recargar (`navigatedWithinDocument`), con `frameStoppedLoading` del marco
// principal: el login de una SPA esperaba 20 s una carga que no llega.
const FIN_CARGA = ['Page.loadEventFired', 'Page.frameStoppedLoading'];
async function asentar(s, primera) {
  // Cuenta la carga desde que se empezó a esperar la primera: una página
  // rápida dispara `loadEventFired` justo detrás de `Page.navigate`.
  let carga = s.esperar(FIN_CARGA, 20000, primera.marca);
  if (!await primera) return true;
  const tope = Date.now() + 30000;
  let ok = false;
  while (Date.now() < tope) {
    ok = await carga;
    const otra = s.esperar('Page.frameStartedLoading', esperaMs(2500));
    carga = s.esperar(FIN_CARGA, 20000, otra.marca);
    if (!await otra) break;
  }
  return ok;
}

try {
  const base = BASE;
  let tabs = await (await fetch(base + '/json/list')).json();
  let tab = tabs.find(t => t.id === request.tab && t.type === 'page');
  const inicio = request.url || 'https://raco.fib.upc.edu';
  if (request.action === 'ventanas') {
    const nav = await navegador();
    try {
      const {targetInfos} = await nav.enviar('Target.getTargets');
      const hijas = targetInfos.filter(t => t.type === 'page' && (t.openerId === request.tab || t.targetId === request.propia))
        .map(t => ({id:t.targetId, url:t.url}));
      process.stdout.write(JSON.stringify({hijas}));
    } finally { nav.cerrar(); }
  } else if (request.action === 'nueva') {
    // Pestaña propia de una tarea: no cambia la pestaña activa de nadie ni le
    // quita el foco. Nace en blanco; quien llama navega después. En un
    // navegador con ventana (Helium) va en una ventana propia que no se
    // activa: una pestaña de fondo está «hidden» y no recibe los clics de
    // Input.dispatchMouseEvent (probado el 2026-12-05). En el headless no hay
    // foco que robar: una pestaña normal.
    const v = await (await fetch(base + '/json/version')).json();
    const headless = /HeadlessChrome/.test(v['User-Agent'] || '');
    const nav = await navegador();
    const r = await nav.enviar('Target.createTarget', headless ? {url:'about:blank'} : {url:'about:blank', newWindow:true, background:true});
    nav.cerrar();
    process.stdout.write(JSON.stringify({tab:r.targetId}));
  } else if (request.action === 'cerrar') {
    // Solo la pestaña que se nombra, y solo si sigue existiendo.
    if (tab) {
      const nav = await navegador();
      try {
        const r = await nav.enviar('Target.closeTarget', {targetId:tab.id});
        if (!r.success) throw Error();
        const hasta = Date.now() + 2000;
        while ((await (await fetch(base + '/json/list')).json()).some(t => t.id === tab.id)) {
          if (Date.now() >= hasta) throw Error();
          await new Promise(resolve => setTimeout(resolve, 50));
        }
      } finally { nav.cerrar(); }
    }
    process.stdout.write(JSON.stringify({ok:true, estado: tab ? 'cerrada' : 'ya_cerrada'}));
  } else if (request.action === 'abrir' && !tab) {
    tab = await (await fetch(base + '/json/new?' + encodeURIComponent(inicio), {method:'PUT'})).json();
    process.stdout.write(JSON.stringify({tab:tab.id}));
  } else {
    if (!tab || !tab.webSocketDebuggerUrl.startsWith(WS)) throw Error();
    const s = sesion(tab.webSocketDebuggerUrl, tab.id);
    await s.abierta;
    let salida;
    if (movil) {
      await s.enviar('Emulation.setDeviceMetricsOverride', {
        width:390, height:552, screenWidth:390, screenHeight:844, mobile:true, deviceScaleFactor:1,
      });
      await s.enviar('Emulation.setTouchEmulationEnabled', {enabled:true});
      const {product} = await s.enviar('Browser.getVersion');
      const version = product.split('/')[1];
      await s.enviar('Emulation.setUserAgentOverride', {
        userAgent:'Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/' + version + ' Mobile Safari/537.36',
        platform:'Linux armv8l',
        userAgentMetadata:{mobile:true, platform:'Android', platformVersion:'10.0.0', architecture:'', model:''},
      });
      clearTimeout(timer);
      process.stdout.write('ok\n');
      setTimeout(() => process.exit(0), 900000).unref();
      for await (const _ of process.stdin) break;
      s.cerrar();
      process.exit(0);
    } else if (request.action === 'abrir') {
      await s.enviar('Page.navigate', {url:inicio});
      salida = {tab:tab.id};
    } else if (request.action === 'capturar') {
      const marcos = await inspeccionarMarcos(s,SENSIBLE_JS);
      if (marcos.privado) throw Error();
      const r = await s.enviar('Page.captureScreenshot', {format:'png',captureBeyondViewport:false});
      const fin = await inspeccionarMarcos(s,SENSIBLE_JS);
      if (fin.privado || fin.firma !== marcos.firma) throw Error();
      salida = {png:r.data};
    } else if (['senal', 'captura'].includes(request.action)) {
      // `captura`: primero el DOM; con contraseña, código o QR no hay PNG
      // (ni siquiera sale del navegador). Va en base64 por stdout, sin disco.
      const r = await s.enviar('Runtime.evaluate', {expression:SENSIBLE_JS, returnByValue:true});
      if (r.exceptionDetails || typeof r.result?.value !== 'string') throw Error();
      const senal = JSON.parse(r.result.value);
      const marcos = request.action === 'captura' ? await inspeccionarMarcos(s,SENSIBLE_JS,senal) : {};
      const sensible = !!(senal.password || senal.otp || senal.qr || senal.captcha || marcos.privado);
      salida = {...senal, sensible};
      if (request.action === 'captura' && !sensible) {
        const c = await s.enviar('Page.captureScreenshot', {format:'png', captureBeyondViewport:false});
        const comprobacion = await s.enviar('Runtime.evaluate',{expression:SENSIBLE_JS,returnByValue:true});
        const despues = JSON.parse(comprobacion.result.value);
        const fin = await inspeccionarMarcos(s,SENSIBLE_JS,despues);
        if (!fin.privado && fin.firma === marcos.firma && despues.url === senal.url &&
            despues.documento === senal.documento && !(despues.password || despues.otp || despues.qr || despues.captcha))
          salida.png = c.data;
        else salida.sensible = true;
      }
    } else if (request.action === 'aplicar') {
      if (lineas) await dialogos(s, lineas, request.vista);
      const resultado = await formulario(s, request, SENSIBLE_JS);
      if (resultado?.aplicado) await new Promise(resolve => setTimeout(resolve, 180));
      salida = {ok:!!resultado?.aplicado};
    } else if (request.action === 'control') {
      // La imagen se liga al documento y al desplazamiento. Nunca se despacha
      // un clic en coordenadas ciegas: Python comprueba el enlace antes de ir.
      const punto = await puntoEnMarco(s,request,SENSIBLE_JS);
      if (!punto) throw Error();
      const r = {result:await punto.evaluar(`(()=>{
        const vista = JSON.stringify([location.href,performance.timeOrigin,scrollX,scrollY,innerWidth,innerHeight]);
        if (vista !== ${JSON.stringify(punto.vista)}) return {ok:false};
        const url=location.href;
        if (${request.tipo === 'desplazar'}) {
          scrollBy({top:(${Number(request.y)} * 2 - 1) * innerHeight, behavior:"instant"});
          return {ok:true,url};
        }
        const el=document.elementFromPoint(${Number(punto.x)}*innerWidth,${Number(punto.y)}*innerHeight);
        // Un buscador GET se reconstruye únicamente con la consulta escrita
        // por la persona. Nunca se copian campos ocultos ni se envía el formulario.
        const form=el?.form;
        if (el?.matches('input[type=search],input[name=q],input[name=search]') &&
            ["search","text"].includes(el.type) && form?.method === "get" &&
            ["q","s","search","query","term"].includes(el.name) &&
            !form.querySelector('input[type=password],input[autocomplete=one-time-code]')) {
          return {ok:true,url,buscar:form.action,campo:el.name};
        }
        const a=el?.closest("a[href]:not([download])");
        return {ok:true,url,enlace:a?.href || "",nueva:a?.target === "_blank",titulo:document.title,
          etiqueta:(a?.innerText || a?.getAttribute("aria-label") || "").slice(0,200)};
      })()`)};
      salida = r.result?.value || {ok:false};
      if (punto.frameId !== tab.id) {
        salida.url = JSON.parse(request.vista)[0];
        if (salida.enlace) salida.nueva = true;
        delete salida.buscar;
      }
      if (salida.ok && request.tipo === 'toque' && !salida.enlace && !salida.buscar) {
        salida.formulario = await formulario(s, request, SENSIBLE_JS, punto);
      }
    } else if (request.action === 'fotograma') {
      // El fotograma de la tarjeta de la app: la misma regla de sensibles y,
      // además, nada mientras la página carga (el DOM no se ha comprobado).
      // JPEG reducido en memoria y por stdout; nunca a disco.
      const r = await s.enviar('Runtime.evaluate', {expression:SENSIBLE_JS, returnByValue:true});
      if (r.exceptionDetails || typeof r.result?.value !== 'string') throw Error();
      const senal = JSON.parse(r.result.value);
      const marcos = await inspeccionarMarcos(s,SENSIBLE_JS,senal);
      const sensible = !!(senal.password || senal.otp || senal.qr || senal.captcha || marcos.privado) || !senal.cargada;
      salida = {...senal, sensible, marcoPrivado:!!marcos.privado};
      if (request.control && marcos.acceso) salida.accesoMarco = marcos.acceso;
      if (!sensible) {
        const m = await s.enviar('Page.getLayoutMetrics');
        const vista = m.cssVisualViewport || m.visualViewport || {};
        const ancho = Math.max(1, Math.round(vista.clientWidth || 1280));
        const alto = Math.max(1, Math.round(vista.clientHeight || 800));
        const escala = Math.min(1, (request.control ? 1200 : 640) / ancho);
        const posicion = async () => (await s.enviar('Runtime.evaluate', {returnByValue:true,
          expression:'JSON.stringify([location.href,performance.timeOrigin,scrollX,scrollY,innerWidth,innerHeight])'})).result?.value;
        const antes = request.control ? await posicion() : null;
        const c = await s.enviar('Page.captureScreenshot', {format:'jpeg', quality:55, captureBeyondViewport:false,
          clip:{x:vista.pageX || 0, y:vista.pageY || 0, width:ancho, height:alto, scale:escala}});
        // Entre mirar el DOM y capturar pudo salir un login o cambiar la
        // página: se vuelve a mirar y, si no es la misma y limpia, el JPEG se tira.
        const d = await s.enviar('Runtime.evaluate', {expression:SENSIBLE_JS, returnByValue:true});
        const despues = !d.exceptionDetails && typeof d.result?.value === 'string' ? JSON.parse(d.result.value) : null;
        const fin = await inspeccionarMarcos(s,SENSIBLE_JS,despues);
        const limpia = !fin.privado && fin.firma === marcos.firma && despues && despues.url === senal.url && despues.cargada
          && !(despues.password || despues.otp || despues.qr || despues.captcha);
        if (limpia && (!request.control || (antes && antes === await posicion()))) {
          if (request.control) salida.vista = antes;
          salida.jpeg = c.data;
          salida.ancho = Math.round(ancho * escala);
          salida.alto = Math.round(alto * escala);
        } else {
          salida = {...(despues || senal), sensible:true};
        }
      }
    } else if (request.action === 'navegar') {
      // Navega a `url`, o ejecuta `javascript` (un clic, un submit) que puede
      // provocar navegación, y espera a que la pestaña se asiente.
      if (!request.movil) await anunciarSinHeadless(s);
      await s.enviar('Page.enable');
      let resultado, error;
      const primera = s.esperar('Page.frameStartedLoading', request.url ? 20000 : 4000);
      if (request.url) {
        const r = await s.enviar('Page.navigate', {url:request.url});
        if (r.errorText) error = 'navegacion_fallida';
      } else {
        const r = await s.enviar('Runtime.evaluate', {expression:request.javascript,returnByValue:true,awaitPromise:true});
        if (r.exceptionDetails || typeof r.result?.value !== 'string') throw Error();
        resultado = JSON.parse(r.result.value);
      }
      const ok = error ? false : await asentar(s, primera);
      salida = {ok, error, resultado};
    } else if (request.action === 'clic_descarga') {
      // Clic que descarga (PDF generado, zip): Chrome guarda cada fichero con
      // su guid en `request.carpeta`. `Browser.setDownloadBehavior` es de todo
      // el navegador (en Helium, también de la persona y de otros agentes), así que
      // se acota: solo cuentan las descargas que nacen tras el clic en los
      // marcos de esta pestaña; en cuanto empiezan, se restaura el
      // comportamiento (la ruta se decide al empezar) y se vuelve a restaurar
      // al acabar pase lo que pase. Lo ajeno que cayera en la ventana se
      // devuelve en `ajenas` para que quien llama lo deje en ~/Downloads. Lo
      // que pasa de `limite` se cancela mientras baja; lo que no acaba antes
      // de `tope_ms`, también.
      const limite = Number(request.limite) > 0 ? Number(request.limite) : 50 * 1024 * 1024;
      const esperaInicio = Number(request.espera_inicio_ms) > 0 ? Number(request.espera_inicio_ms) : 45000;
      const topeMs = Number(request.tope_ms) > 0 ? Number(request.tope_ms) : 100000;
      const v = await (await fetch(base + '/json/version')).json();
      const nav = sesion(v.webSocketDebuggerUrl);
      await nav.abierta;
      await s.enviar('Page.enable');
      const marcos = new Set([tab.id]);
      try {
        const {frameTree} = await s.enviar('Page.getFrameTree');
        const recorrer = n => {if (!n) return; marcos.add(n.frame.id); (n.childFrames || []).forEach(recorrer)};
        recorrer(frameTree);
      } catch {}
      const nuestras = new Map(), ajenas = new Map(), estados = new Map(), grandes = new Set();
      let clicado = false, ultimo = Date.now();
      let restaurado = false;
      // Al empezar la nuestra se restaura, pero con los eventos encendidos: sin
      // `eventsEnabled` Chrome deja de mandar Browser.download* y el final de
      // la descarga solo llegaría por la pestaña (medido en Helium, Chrome 155).
      const restaurar = async () => {
        if (restaurado) return;
        restaurado = true;
        await nav.enviar('Browser.setDownloadBehavior', {behavior:'default', eventsEnabled:true}).catch(() => {});
      };
      const cancelar = guid => nav.enviar('Browser.cancelDownload', {guid}).catch(() => {});
      // Cada evento llega dos veces: por la pestaña (Page.*, solo los suyos) y
      // por el navegador (Browser.*, de todas). Lo que nace tras el clic en un
      // marco de la pestaña es nuestro; lo demás que nace en la ventana, ajeno.
      const nace = p => {
        if (clicado && marcos.has(p.frameId)) {
          if (!nuestras.has(p.guid)) {nuestras.set(p.guid, p.suggestedFilename); restaurar()}
        } else if (!nuestras.has(p.guid)) ajenas.set(p.guid, p.suggestedFilename);
        ultimo = Date.now();
      };
      const avanza = p => {
        if (p.state !== 'inProgress') estados.set(p.guid, p.state);
        else if (nuestras.has(p.guid) && !grandes.has(p.guid)
                 && (Number(p.receivedBytes) > limite || Number(p.totalBytes) > limite)) {
          grandes.add(p.guid);
          cancelar(p.guid);
        }
        ultimo = Date.now();
      };
      nav.alEvento('Browser.downloadWillBegin', m => nace(m.params));
      nav.alEvento('Browser.downloadProgress', m => avanza(m.params));
      s.alEvento('Page.downloadWillBegin', m => nace(m.params));
      s.alEvento('Page.downloadProgress', m => avanza(m.params));
      // Las APIs de documentos rechazan el UA «HeadlessChrome» (403).
      await anunciarSinHeadless(s);
      try {
        await nav.enviar('Browser.setDownloadBehavior', {behavior:'allowAndName', downloadPath:request.carpeta, eventsEnabled:true});
        const selector = JSON.stringify('[data-secre-ref="' + String(request.ref).replace(/[^0-9]/g, '') + '"]');
        const buscar = `(s=>{const rs=[document];for(let i=0;i<rs.length;i++){const e=rs[i].querySelector(s);if(e)return e;for(const x of rs[i].querySelectorAll("*"))if(x.shadowRoot)rs.push(x.shadowRoot)}return null})(${selector})`;
        const r = await s.enviar('Runtime.evaluate', {returnByValue:true, expression:`(()=>{const e=${buscar};if(!e)return null;e.scrollIntoView({block:"center",inline:"center"});const b=e.getBoundingClientRect();return {x:b.left+b.width/2,y:b.top+b.height/2}})()`});
        const punto = r.result?.value;
        if (!punto) salida = {ok:false, estado:'elemento_no_encontrado'};
        else {
          clicado = true;
          for (const type of ['mouseMoved', 'mousePressed', 'mouseReleased'])
            await s.enviar('Input.dispatchMouseEvent', {type, x:punto.x, y:punto.y, button:'left', clickCount:1});
          // Algunas generan el fichero en el servidor (un zip): tarda en empezar.
          const inicio = Date.now(), tope = inicio + topeMs;
          const pendientes = () => [...nuestras.keys()].filter(g => !estados.has(g));
          while (Date.now() < tope) {
            await new Promise(r => setTimeout(r, 100));
            if (!nuestras.size && Date.now() - inicio > esperaInicio) break;
            if (nuestras.size && !pendientes().length && Date.now() - ultimo > 300) break;
          }
          for (const g of pendientes()) {await cancelar(g); estados.set(g, 'canceled')}
          const ficheros = [...nuestras].filter(([g]) => estados.get(g) === 'completed' && !grandes.has(g))
            .map(([guid, nombre]) => ({guid, nombre}));
          if (ficheros.length) salida = {ok:true, ficheros};
          else if (grandes.size) salida = {ok:false, estado:'descarga_demasiado_grande'};
          else if (nuestras.size) salida = {ok:false, estado:'descarga_fallida'};
          else salida = {ok:false, estado:'sin_descarga',
                         siguiente:'No empezó ninguna descarga: recarga la página con web_abrir, pide web_estado y vuelve a pulsar.'};
        }
      } finally {
        // Otra vez al acabar, aunque ya se hubiera restaurado al empezar la descarga.
        await nav.enviar('Browser.setDownloadBehavior', {behavior:'default'}).catch(() => {});
        nav.cerrar();
      }
      salida.ajenas = [...ajenas].map(([guid, nombre]) => ({guid, nombre, estado: estados.get(guid) || 'inProgress'}));
    } else if (['clic', 'teclear', 'subir'].includes(request.action)) {
      // Gestos de verdad sobre el elemento `[data-secre-ref=N]` que marcó la
      // lectura de elementos: ratón en su centro, texto por el teclado o
      // fichero en un input. Los frameworks (Angular, Ionic) los ven como de
      // una persona. Espera a que la pestaña se asiente.
      await anunciarSinHeadless(s);
      await s.enviar('Page.enable');
      // El elemento puede vivir dentro de un shadow root (web components).
      const selector = JSON.stringify('[data-secre-ref="' + String(request.ref).replace(/[^0-9]/g, '') + '"]');
      const buscar = `(s=>{const rs=[document];for(let i=0;i<rs.length;i++){const e=rs[i].querySelector(s);if(e)return e;for(const x of rs[i].querySelectorAll("*"))if(x.shadowRoot)rs.push(x.shadowRoot)}return null})(${selector})`;
      const r = await s.enviar('Runtime.evaluate', {returnByValue:true, expression:`(()=>{const e=${buscar};if(!e)return null;e.scrollIntoView({block:"center",inline:"center"});const b=e.getBoundingClientRect();return {x:b.left+b.width/2,y:b.top+b.height/2}})()`});
      const punto = r.result?.value;
      // `subir` con `hosts`: el fichero solo entra si la pestaña sigue en https
      // y en ese dominio justo antes de ponerlo (como `rellenar`).
      let fuera = false;
      if (request.action === 'subir' && Array.isArray(request.hosts) && request.hosts.length) {
        const d = await s.enviar('Runtime.evaluate', {returnByValue:true, expression:'JSON.stringify([location.protocol,location.hostname])'});
        const [protocolo, host] = JSON.parse(d.result?.value || '["",""]');
        fuera = protocolo !== 'https:' || !request.hosts.some(h => host === h || host.endsWith('.' + h));
      }
      if (fuera) {salida = {ok:false, estado:'host_no_coincide'}}
      else if (!punto) {salida = {ok:false, estado:'elemento_no_encontrado'}}
      else {
        const primera = s.esperar('Page.frameStartedLoading', esperaMs(3000));
        if (request.action === 'subir') {
          const {result} = await s.enviar('Runtime.evaluate', {expression:`${buscar}`});
          await s.enviar('DOM.setFileInputFiles', {files:[request.fichero], objectId:result.objectId});
        } else {
          if (request.action === 'teclear') {
            await s.enviar('Runtime.evaluate', {expression:`(()=>{const e=${buscar};e.focus();if("value" in e&&e.select)e.select()})()`});
            if (request.texto) await s.enviar('Input.insertText', {text:request.texto});
          } else {
            for (const type of ['mouseMoved', 'mousePressed', 'mouseReleased'])
              await s.enviar('Input.dispatchMouseEvent', {type, x:punto.x, y:punto.y, button:'left', clickCount:1});
          }
          if (request.enter) for (const type of ['keyDown', 'keyUp'])
            await s.enviar('Input.dispatchKeyEvent', {type, key:'Enter', code:'Enter', windowsVirtualKeyCode:13, nativeVirtualKeyCode:13, text: type === 'keyDown' ? '\r' : undefined});
        }
        // Teclear o subir sin Enter no navega: no hay carga que esperar
        // (antes eran 3 s de tope más el respiro en cada campo).
        if (request.action === 'clic' || request.enter) {
          await asentar(s, primera);
          // Las SPA pintan después de la carga (o sin carga): un respiro corto.
          await new Promise(r => setTimeout(r, esperaMs(1200)));
        } else await new Promise(r => setTimeout(r, esperaMs(150)));
        salida = {ok:true};
      }
    } else if (request.action === 'rellenar') {
      // `pedir_dato`: el campo se busca por su selector CSS (también dentro de
      // shadow roots) y el valor entra por el teclado con Input.insertText.
      // Nunca va dentro del JavaScript que se evalúa ni sale en la respuesta.
      await s.enviar('Page.enable');
      // Con `hosts` (login de `pw`), el valor solo entra si la pestaña sigue
      // en https y en uno de esos dominios justo antes de teclear.
      let fuera = false;
      if (Array.isArray(request.hosts) && request.hosts.length) {
        const d = await s.enviar('Runtime.evaluate', {returnByValue:true, expression:'JSON.stringify([location.protocol,location.hostname])'});
        const [protocolo, host] = JSON.parse(d.result?.value || '["",""]');
        fuera = protocolo !== 'https:' || !request.hosts.some(h => host === h || host.endsWith('.' + h));
      }
      // Una aprobación del iPhone solo vale para el origen HTTPS mostrado,
      // aunque la cuenta de pw esté asociada también a otros dominios.
      if (request.origenAcceso) {
        const d = await s.enviar('Runtime.evaluate', {returnByValue:true,expression:'location.origin'});
        fuera ||= d.result?.value !== 'https://' + request.origenAcceso;
      }
      const selector = JSON.stringify(String(request.selector || ''));
      const buscar = `(s=>{const rs=[document];for(let i=0;i<rs.length;i++){const e=rs[i].querySelector(s);if(e)return e;for(const x of rs[i].querySelectorAll("*"))if(x.shadowRoot)rs.push(x.shadowRoot)}return null})(${selector})`;
      const r = fuera ? null : await s.enviar('Runtime.evaluate', {returnByValue:true, expression:`(()=>{const e=${buscar};if(!e)return false;if(${!!request.origenAcceso} && e.form && new URL(e.form.action).origin!==location.origin)return false;e.scrollIntoView({block:"center"});e.focus();if("value" in e&&e.select)e.select();return e.getRootNode().activeElement===e||e.contains(e.getRootNode().activeElement)})()`});
      if (fuera) {salida = {ok:false, estado:'host_no_coincide'}}
      else if (!r.result?.value) {salida = {ok:false, estado:'campo_no_encontrado'}}
      else {
        const primera = s.esperar('Page.frameStartedLoading', esperaMs(3000));
        await s.enviar('Input.insertText', {text:String(request.texto ?? '')});
        if (request.enter) for (const type of ['keyDown', 'keyUp'])
          await s.enviar('Input.dispatchKeyEvent', {type, key:'Enter', code:'Enter', windowsVirtualKeyCode:13, nativeVirtualKeyCode:13, text: type === 'keyDown' ? '\r' : undefined});
        if (request.enter) await asentar(s, primera);
        salida = {ok:true};
      }
    } else if (request.action === 'descargar') {
      // Navega a `url` con la sesión del navegador y se queda el cuerpo del
      // primer documento que no sea HTML (PDF, zip...). La petición se aborta
      // después de leerla: ni visor ni carpeta de descargas de Chrome. Los
      // documentos de hosts fuera de la lista blanca no llegan a pedirse.
      const {exactos = [], sufijos = []} = request.permitidos || {};
      const permitido = u => {
        try {
          const d = new URL(u);
          if (d.protocol !== 'https:' || d.username || d.password) return false;
          return exactos.includes(d.hostname) || sufijos.some(x => d.hostname.endsWith(x));
        } catch {return false}
      };
      await anunciarSinHeadless(s);
      await s.enviar('Page.enable');
      const arbol = await s.enviar('Page.getFrameTree');
      const principal = arbol.frameTree.frame.id;
      let fin;
      const terminado = new Promise(resolve => {fin = resolve});
      s.alEvento('Fetch.requestPaused', async msg => {
        const p = msg.params;
        try {
          if (p.frameId !== principal) {await s.enviar('Fetch.continueRequest', {requestId:p.requestId}); return}
          if (!permitido(p.request.url)) {
            await s.enviar('Fetch.failRequest', {requestId:p.requestId, errorReason:'BlockedByClient'});
            fin({ok:false, estado:'destino_no_autorizado'});
            return;
          }
          if (p.responseStatusCode === undefined) {await s.enviar('Fetch.continueRequest', {requestId:p.requestId}); return}
          const cabeceras = Object.fromEntries((p.responseHeaders || []).map(h => [h.name.toLowerCase(), h.value]));
          const tipo = (cabeceras['content-type'] || '').split(';')[0].trim().toLowerCase();
          const adjunto = /attachment/i.test(cabeceras['content-disposition'] || '');
          const esHtml = tipo === 'text/html' || tipo === 'application/xhtml+xml';
          if (p.responseStatusCode < 200 || p.responseStatusCode >= 300 || (esHtml && !adjunto)) {
            await s.enviar('Fetch.continueRequest', {requestId:p.requestId});
            return;
          }
          const cuerpo = await s.enviar('Fetch.getResponseBody', {requestId:p.requestId});
          await s.enviar('Fetch.failRequest', {requestId:p.requestId, errorReason:'Aborted'});
          fin({
            ok:true,
            url:p.request.url,
            tipo,
            disposicion:cabeceras['content-disposition'] || '',
            datos:cuerpo.base64Encoded ? cuerpo.body : Buffer.from(cuerpo.body).toString('base64'),
          });
        } catch {
          fin({ok:false, estado:'descarga_fallida'});
        }
      });
      await s.enviar('Fetch.enable', {patterns:[
        {urlPattern:'*', resourceType:'Document', requestStage:'Request'},
        {urlPattern:'*', resourceType:'Document', requestStage:'Response'},
      ]});
      const primera = s.esperar('Page.frameStartedLoading', 20000);
      s.enviar('Page.navigate', {url:request.url}).catch(() => {});
      const asentada = asentar(s, primera).then(() => ({ok:false, estado:'no_es_un_fichero'}));
      salida = await Promise.race([terminado, asentada]);
      if (!salida.ok) {
        const ubicacion = await s.enviar('Runtime.evaluate', {expression:'location.origin+location.pathname', returnByValue:true});
        salida.url = ubicacion.result?.value;
      }
      await s.enviar('Fetch.disable').catch(() => {});
    } else {
      const r = await s.enviar('Runtime.evaluate', {expression:request.javascript,returnByValue:true,awaitPromise:true});
      if (r.exceptionDetails || typeof r.result?.value !== 'string') throw Error();
      salida = JSON.parse(r.result.value);
    }
    s.cerrar();
    process.stdout.write(JSON.stringify(salida) + (lineas ? '\n' : ''));
  }
  clearTimeout(timer);
} catch {
  clearTimeout(timer);process.stderr.write('Navegador local no disponible\n');process.exitCode=1;
}
