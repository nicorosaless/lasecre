// Prueba el cliente de la app contra una instancia real, desde Node y sin simulador.
// Usa los mismos módulos puros que la app (cliente, cola, SSE, reductor del chat)
// con el `fetch` de Node, que también hace streaming.
//
//   cd movil
//   NARU_URL=https://tu-maquina.ts.net:8469 NARU_CODIGO=ABCD-EFGH \
//     node --import ./scripts/resolver-ts.mjs scripts/probar-cliente.mjs
//
// Variables:
//   NARU_URL       dirección de la instancia (o va dentro de NARU_CODIGO si es un enlace)
//   NARU_CODIGO    código corto, código largo o el enlace secre://emparejar?u=…&c=…
//   NARU_TOKEN     en vez de emparejar, un token ya emitido (el código es de un solo uso)
//   NARU_TOKEN_FICHERO  si se pone, guarda ahí el token nuevo (0600); nunca se imprime
//   NARU_MENSAJE   lo que se manda (por defecto, un «hola» con la hora)
//   NARU_SEGUNDOS  cuánto escuchar el SSE como mucho (60); para antes con el primer `final`
//   NARU_NOMBRE    nombre del dispositivo (por defecto «probar-cliente»)
import { writeFileSync } from "node:fs";

import { estadoInicial, reducir, vista } from "../src/api/chat.ts";
import { crearCliente, emparejar } from "../src/api/cliente.ts";
import { crearCola } from "../src/api/cola.ts";
import { analizarEnlace, normalizarCodigoCorto, normalizarUrl } from "../src/api/enlace.ts";
import { escucharChat } from "../src/api/sse.ts";

const env = process.env;
const log = (...a) => console.log(new Date().toISOString().slice(11, 23), ...a);

function fallar(texto) {
  console.error(`✖ ${texto}`);
  process.exit(1);
}

let url = normalizarUrl(env.NARU_URL ?? "");
let token = env.NARU_TOKEN ?? "";

if (!token) {
  const crudo = (env.NARU_CODIGO ?? "").trim();
  if (!crudo) fallar("falta NARU_CODIGO (o NARU_TOKEN)");
  const oferta = analizarEnlace(crudo);
  let codigo;
  if (oferta) ({ url, codigo } = oferta);
  else codigo = /^[A-Za-z0-9_-]{43}$/.test(crudo) ? crudo : normalizarCodigoCorto(crudo);
  if (!url) fallar("falta NARU_URL o no es válida");
  if (!codigo) fallar("NARU_CODIGO no es un código ni un enlace válido");

  const salud = await fetch(`${url}/salud`).then((r) => r.json()).catch((e) => fallar(`/salud no responde: ${e.message}`));
  log("salud", JSON.stringify(salud));

  try {
    const r = await emparejar({ url, codigo, nombre: env.NARU_NOMBRE ?? "probar-cliente", plataforma: "node" });
    token = r.token;
    log("emparejado", JSON.stringify({ dispositivo: r.dispositivo, instancia: r.instancia }));
    if (env.NARU_TOKEN_FICHERO) {
      writeFileSync(env.NARU_TOKEN_FICHERO, token, { mode: 0o600 });
      log(`token guardado en ${env.NARU_TOKEN_FICHERO}`);
    }
  } catch (e) {
    fallar(`emparejar: ${e.name} ${e.motivo ?? ""} ${e.message}`);
  }
}
if (!url) fallar("falta NARU_URL");

const cliente = crearCliente({ url, token, alRevocar: () => log("401: el token ya no vale") });

try {
  log("instancia", JSON.stringify(await cliente.instancia()));
} catch (e) {
  log(`instancia: ${e.name} ${e.message}`);
}

let estado = estadoInicial();
const h = await cliente.historial({ limite: 20 }).catch((e) => fallar(`historial: ${e.name} ${e.message}`));
estado = reducir(estado, { tipo: "historial", eventos: h.eventos, ultimoSeq: h.ultimo_seq });
log(`historial: ${h.eventos.length} eventos, ultimo_seq=${h.ultimo_seq}`);

const memoria = new Map();
const cola = crearCola({ getItem: async (k) => memoria.get(k) ?? null, setItem: async (k, v) => void memoria.set(k, v) });
const corte = new AbortController();
const tope = setTimeout(() => corte.abort(), Number(env.NARU_SEGUNDOS ?? 60) * 1000);
let enviado = false;

const tapar = (ev) => (ev.tipo === "secreto" ? { ...ev, datos: { ...ev.datos, token: "<oculto>" } } : ev);

await escucharChat({
  url,
  token,
  desde: h.ultimo_seq,
  fetch: (u, init) => fetch(u, init),
  senal: corte.signal,
  alConectar: async () => {
    log("SSE conectado");
    estado = reducir(estado, { tipo: "conectado" });
    if (enviado) return;
    enviado = true;
    const e = await cola.poner(env.NARU_MENSAJE ?? `hola desde probar-cliente (${new Date().toLocaleTimeString("es-ES")})`);
    estado = reducir(estado, { tipo: "local", uid: e.uid, texto: e.texto, ahora: Date.now() });
    const r = await cola.vaciar(async (x) => {
      const resp = await cliente.enviarMensaje({ uid: x.uid, texto: x.texto });
      log("POST /api/chat/mensajes", JSON.stringify(resp));
      estado = reducir(estado, { tipo: "enviado", uid: x.uid, seq: resp.seq });
    });
    log("cola", JSON.stringify(r));
  },
  alDesconectar: () => log("SSE desconectado; reintento con desde=…"),
  alNoAutorizado: (s) => {
    log(`SSE ${s}: no autorizado`);
    corte.abort();
  },
  alEvento: (ev) => {
    log(`← ${ev.tipo}`, JSON.stringify(tapar(ev).datos).slice(0, 300));
    estado = reducir(estado, { tipo: "sse", evento: ev });
    if (ev.tipo === "final" && enviado) corte.abort();
  },
});
clearTimeout(tope);

const v = vista(estado);
log(`vista: ${v.items.length} elementos; escribiendo=${v.escribiendo} esperando=${v.esperando}`);
for (const i of v.items.slice(-6)) {
  if (i.clase === "mensaje") log(`  ${i.quien}${i.provisional ? " (…)" : ""} [${i.envio}] ${i.texto.slice(0, 120)}`);
  else log(`  ${i.clase} ${i.id ?? ""} ${i.st ?? ""}`);
}
