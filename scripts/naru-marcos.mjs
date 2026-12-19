// Cada documento tiene su propio contexto. Chromium puede separar en otro
// proceso un iframe de distinto sitio. Solo seguimos marcos del DOM de la tarea.
async function mundo(s, frameId, sesion) {
  const enviar = (metodo, params) => s.enviar(metodo, params, sesion);
  const {executionContextId:contextId} = await enviar('Page.createIsolatedWorld',
    {frameId, worldName:'NaruForm'});
  const evaluar = async (expression, returnByValue = true) => {
    const r = await enviar('Runtime.evaluate',{contextId,expression,returnByValue});
    if (r.exceptionDetails) throw Error();
    return r.result;
  };
  return {enviar,evaluar,sesion,frameId};
}

async function hijo(s, padre, objectId) {
  const {node} = await padre.enviar('DOM.describeNode',{objectId,depth:0});
  const frameId = node.frameId;
  if (!frameId) throw Error();
  try { return await mundo(s,frameId,padre.sesion); }
  catch {
    const {sessionId} = await s.enviar('Target.attachToTarget',{targetId:frameId,flatten:true});
    return mundo(s,frameId,sessionId);
  }
}

async function principal(s) {
  const {frameTree} = await s.enviar('Page.getFrameTree');
  return mundo(s,frameTree.frame.id);
}

// Si no podemos inspeccionar algún marco, no hay captura. Al segundo pase
// también se comprueba que no haya cambiado de documento entre medias.
export async function inspeccionarMarcos(s, sensible, raiz) {
  if (raiz?.marcos === 0) return {firma:'[]'};
  const vistos = [];
  try {
    async function recorrer(m, profundidad) {
      if (profundidad > 6 || vistos.length >= 40) throw Error();
      const lista = await m.evaluar(`(()=>{const raices=[document];
        for(const r of raices)for(const e of r.querySelectorAll('*'))if(e.shadowRoot)raices.push(e.shadowRoot);
        return raices.flatMap(r=>[...r.querySelectorAll('iframe,frame')])})()`,false);
      const {result} = await m.enviar('Runtime.getProperties',{objectId:lista.objectId,ownProperties:true});
      for (const prop of result.filter(p=>p.enumerable)) {
        const marco = await hijo(s,m,prop.value.objectId);
        const info = JSON.parse((await marco.evaluar(sensible)).value);
        vistos.push([marco.frameId,info.url,(await marco.evaluar('performance.timeOrigin')).value]);
        if (info.password || info.otp || info.qr || info.captcha || !info.cargada) {
          return {privado:true, acceso:info.password && !info.captcha && !info.otp ? info.url : null};
        }
        const privado = await recorrer(marco,profundidad+1);
        if (privado) return privado;
      }
    }
    return await recorrer(await principal(s),0) || {firma:JSON.stringify(vistos)};
  } catch { return {privado:true}; }
}

export async function puntoEnMarco(s, request, sensible) {
  let m = await principal(s);
  let {x,y} = request;
  const ruta = [];
  for (let nivel=0; nivel<=6; nivel++) {
    const estado = (await m.evaluar('JSON.stringify([location.href,performance.timeOrigin,scrollX,scrollY,innerWidth,innerHeight])')).value;
    if (!nivel && estado !== request.vista) return null;
    const info = JSON.parse((await m.evaluar(sensible)).value);
    if (!info.cargada || info.password || info.otp || info.qr || info.captcha) return null;
    ruta.push([m.frameId,estado,x,y]);
    const el = await m.evaluar('document.elementFromPoint('+Number(x)+'*innerWidth,'+Number(y)+'*innerHeight)',false);
    if (el.subtype !== 'node') return null;
    const {result} = await m.enviar('Runtime.callFunctionOn',{objectId:el.objectId,
      functionDeclaration:`function(x,y) {
        if (!this.matches('iframe,frame')) return null;
        const b=this.getBoundingClientRect();
        return [(x*innerWidth-b.left)*this.offsetWidth/b.width-this.clientLeft,
          (y*innerHeight-b.top)*this.offsetHeight/b.height-this.clientTop,this.clientWidth,this.clientHeight];
      }`,arguments:[{value:x},{value:y}],returnByValue:true});
    if (!result.value) return {...m,x,y,vista:estado,url:info.url,ruta:JSON.stringify(ruta)};
    const [px,py,w,h] = result.value;
    x=px/w; y=py/h;
    if (!(x>=0 && x<1 && y>=0 && y<1)) return null;
    m=await hijo(s,m,el.objectId);
  }
  return null;
}
