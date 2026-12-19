import {puntoEnMarco} from './naru-marcos.mjs';
// Se ejecuta en un mundo aislado de la pestaña. Los valores existentes nunca
// salen del DOM. El cliente recibe etiquetas y opciones, no selectores ni HTML.
function localizar(x, y) {
  const bajo = document.elementFromPoint(x * innerWidth, y * innerHeight);
  return bajo?.closest('input,textarea,select,button,[role=button],summary') ||
    bajo?.closest('label')?.control || null;
}

async function operar(args) {
  const {x,y,vista,esperada,valor} = args;
  const el = this;
  const tipo = el.matches('select') ? 'select' : el.matches('textarea') ? 'textarea' :
    el.matches('button,input') ? el.type : 'button';
  const tipos = ['text','email','tel','url','number','date','time','search','textarea',
    'select','checkbox','radio','button','submit','file'];
  const form = el.form;
  if (!tipos.includes(tipo) || (el.multiple && tipo !== "file") || el.webkitdirectory || el.readOnly || el.matches(':disabled,[aria-disabled=true]') ||
      el.closest('[inert],a[href]') || (form && form.elements.length > 300)) return null;
  const boton = tipo === 'button' || tipo === 'submit';
  const limpiar = s => (s || '').replace(/[\u0000-\u001f\u202a-\u202e\u2066-\u2069]/g,' ').trim().slice(0,120);
  const etiqueta = limpiar(el.getAttribute('aria-label') || el.labels?.[0]?.innerText ||
    (boton && (el.innerText || el.value)) || el.placeholder || el.name || el.title);
  if (boton && !etiqueta) return null;
  const privado = e => /password|one-time-code|cc-|cvv|cvc|iban|captcha|passcode|contrase|tarjeta|card.?number|\b(pin|code|otp|totp|sms|2fa|mfa|c[oó]digo)\b/i
    .test([e.type,e.autocomplete,e.name,e.id,e.placeholder,e.getAttribute('aria-label'),e.labels?.[0]?.innerText].join(' '));
  if (privado(el) || (form && [...form.elements].some(e =>
      e.type !== 'hidden' && privado(e)))) return null;
  const destino = el.hasAttribute('formaction') ? el.formAction : form?.action;
  if (destino && new URL(destino).origin !== location.origin) return null;
  const campo = {tipo, etiqueta:etiqueta || 'Campo de la página', maximo:Math.min(2000,el.maxLength >= 0 ? el.maxLength : 2000)};
  if (tipo === 'file') campo.acepta = limpiar(el.accept);
  if (tipo === 'select') {
    if (el.options.length > 300) return null;
    campo.opciones = [...el.options].map(o => limpiar(o.label));
    campo.deshabilitadas = [...el.options].filter(o => o.matches(':disabled')).map(o => o.index);
    campo.indice = el.selectedIndex;
  }
  if (['checkbox','radio'].includes(tipo)) campo.marcado = el.checked;
  const estado = () => JSON.stringify([location.href,performance.timeOrigin,scrollX,scrollY,innerWidth,innerHeight]);
  const huella = () => JSON.stringify([estado(),el.outerHTML,form?.action,form?.method,form?.target,
    [...(form?.elements || [el])].map(e => [e.name,e.type,e.value,e.checked,e.selectedIndex,e.disabled,e.files && [...e.files].map(f=>[f.name,f.size,f.lastModified])])]);
  const antes = huella();
  const firma = Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',new TextEncoder().encode(antes)))).join('.');
  const punto = document.elementFromPoint(x * innerWidth,y * innerHeight);
  if (vista !== estado() || !el.isConnected || antes !== huella() ||
      !(el.contains(punto) || punto?.closest('label')?.control === el)) return null;
  if (!esperada) return {firma,campo,destino};
  if (esperada !== firma) return null;
  if (boton || ['checkbox','radio'].includes(tipo)) {
    if (valor !== '') return null;
    el.click();
  } else {
    if (tipo === 'file') {
      const f = args.archivo;
      if (!f || valor !== '') return null;
      const acepta = el.accept.toLowerCase().split(',').map(a=>a.trim()).filter(Boolean);
      if (acepta.length && !acepta.some(a => a.startsWith('.') ? f.nombre.toLowerCase().endsWith(a) :
          a.endsWith('/*') ? f.mime.startsWith(a.slice(0,-1)) : f.mime === a)) return null;
      const datos = Uint8Array.fromBase64(f.base64);
      const dt = new DataTransfer();
      dt.items.add(new File([datos],f.nombre,{type:f.mime}));
      el.files = dt.files;
    } else if (tipo === 'select') {
      const i = Number(valor);
      if (String(i) !== valor || !el.options[i] || el.options[i].matches(':disabled')) return null;
      el.selectedIndex = i;
    } else {
      if (valor.length > campo.maximo) return null;
      const prueba = el.cloneNode();
      prueba.value = valor;
      if (valor && !prueba.value) return null;
      el.value = valor;
    }
    el.dispatchEvent(new Event('input',{bubbles:true,composed:true}));
    el.dispatchEvent(new Event('change',{bubbles:true}));
  }
  return {aplicado:true};
}

export async function formulario(s, request, sensible, punto) {
  const m = punto || await puntoEnMarco(s,request,sensible);
  if (!m) return null;
  const {x,y,vista,enviar} = m;
  const {edicion,valor,archivo} = request;
  if (edicion && edicion.ruta !== m.ruta) return null;
  const result = await m.evaluar('(' + localizar.toString() + ')(' + Number(x) + ',' + Number(y) + ')',false);
  if (result.subtype !== 'node') return null;
  const {objectId} = result;
  const {node} = await enviar('DOM.describeNode',{objectId,depth:0});
  if (edicion && edicion.nodo !== node.backendNodeId) return null;
  const r = await enviar('Runtime.callFunctionOn',{objectId,functionDeclaration:operar.toString(),
    arguments:[{value:{x,y,vista,esperada:edicion?.firma,valor,archivo}}], awaitPromise:true,
    userGesture:!!edicion,returnByValue:true});
  if (r.exceptionDetails || !r.result.value) return null;
  return {nodo:node.backendNodeId,ruta:m.ruta,url:m.url,...r.result.value};
}

// El click queda bloqueado por Chrome mientras está abierto un diálogo JS.
// Solo la respuesta de esta tubería puede desbloquearlo, y EOF equivale a cancelar.
export async function dialogos(s, lineas, vista) {
  const origen = new URL(JSON.parse(vista)[0]).origin;
  let cancelado = false;
  let cantidad = 0;
  s.alEvento('Page.javascriptDialogOpening', async ({params:p}) => {
    let accept = false, promptText = '';
    try {
      const texto = p.message.replace(/[\u0000-\u001f\u202a-\u202e\u2066-\u2069]/g, ' ').trim();
      const privado = /password|contrase|secret|c[oó]digo|\botp\b|\bpin\b|verification|passcode|\d{4,}|tarjeta|cvv/i;
      if (!cancelado && ++cantidad <= 4 && ['alert','confirm','prompt'].includes(p.type) &&
          new URL(p.url).origin === origen && texto && texto.length <= 280 && !privado.test(texto)) {
        const tipo = p.type === 'prompt' ? 'text' : 'button';
        process.stdout.write(JSON.stringify({dialogo:{tipo,etiqueta:texto,maximo:500}}) + '\n');
        const respuesta = await lineas.next();
        if (!respuesta.done) {
          const d = JSON.parse(respuesta.value);
          accept = d.aceptar === true && typeof d.valor === 'string' && d.valor.length <= 500;
          if (accept && tipo === 'text') promptText = d.valor;
        }
      }
    } catch { accept = false; }
    cancelado = !accept;
    await s.enviar('Page.handleJavaScriptDialog',{accept,promptText}).catch(() => {});
  });
  await s.enviar('Page.enable');
}
