/**
 * `POST /api/bandeja/preguntar`: la pregunta de la búsqueda de la Bandeja, con la respuesta en
 * streaming (`text/event-stream`). Contrato en `docs/lasecre/contratos-app.md` § «Preguntar desde
 * la Bandeja». Sin React Native, para probarlo con `node --test`.
 */
import type { EventoRespuesta } from "../estado/busqueda";
import { crearParserSSE, decodificadorUtf8 } from "./sse";

export type FetchPost = (
  url: string,
  init: { method: "POST"; headers: Record<string, string>; body: string; signal?: AbortSignal },
) => Promise<{
  ok: boolean;
  status: number;
  body: { getReader(): { read(): Promise<{ done: boolean; value?: Uint8Array }>; cancel(): Promise<void> } } | null;
}>;

/** 404: la caja no tiene el endpoint (enlace de antes). Quien llama cae al chat. */
export class SinPreguntar extends Error {}

/** Un mensaje SSE a evento de la respuesta; lo desconocido se ignora. */
export function eventoDeMensaje(evento: string, datos: string): EventoRespuesta | null {
  let d: Record<string, unknown> = {};
  try {
    d = datos ? (JSON.parse(datos) as Record<string, unknown>) : {};
  } catch {
    return null;
  }
  if (evento === "delta" && typeof d.texto === "string") return { tipo: "delta", texto: d.texto };
  if (evento === "fuentes" && Array.isArray(d.ids)) return { tipo: "fuentes", ids: d.ids.filter((x): x is string => typeof x === "string") };
  if (evento === "fin") return { tipo: "fin" };
  if (evento === "error") return { tipo: "error", mensaje: typeof d.mensaje === "string" ? d.mensaje : "La secre no ha podido responder." };
  return null;
}

export async function preguntarBandeja(o: {
  url: string;
  token: string;
  pregunta: string;
  uid: string;
  fetch: FetchPost;
  alEvento: (e: EventoRespuesta) => void;
  senal?: AbortSignal;
}): Promise<void> {
  const r = await o.fetch(`${o.url.replace(/\/+$/, "")}/api/bandeja/preguntar`, {
    method: "POST",
    headers: { Accept: "text/event-stream", "Content-Type": "application/json", Authorization: `Bearer ${o.token}` },
    body: JSON.stringify({ pregunta: o.pregunta, uid: o.uid }),
    signal: o.senal,
  });
  if (r.status === 404) throw new SinPreguntar();
  if (!r.ok || !r.body) throw new Error(`estado ${r.status}`);
  let acabo = false;
  const parser = crearParserSSE((m) => {
    const ev = eventoDeMensaje(m.evento, m.datos);
    if (!ev) return;
    if (ev.tipo === "fin" || ev.tipo === "error") acabo = true;
    o.alEvento(ev);
  });
  const utf8 = decodificadorUtf8();
  const lector = r.body.getReader();
  try {
    for (;;) {
      const { done, value } = await lector.read();
      if (done) break;
      if (value) parser.empujar(utf8.decodificar(value));
      if (acabo) break;
    }
  } finally {
    lector.cancel().catch(() => {});
  }
  if (!acabo && !o.senal?.aborted) o.alEvento({ tipo: "error", mensaje: "Se cortó la respuesta. Vuelve a preguntar." });
}
