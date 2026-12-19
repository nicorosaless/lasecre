/**
 * Búsqueda local de la Bandeja: mientras escribes, sin red, agrupada y con lo que coincide marcado.
 * Desde el teclado se convierte en pregunta a la secre. Puro, para probarlo en Node.
 */
import type { PlazoApi } from "../api/tipos";
import { leerFecha, textoPlano } from "./adaptar";
import { plano, type Elemento } from "./bandejaVista";

/** Un trozo de texto: `marca` si coincide con la búsqueda. */
export type Trozo = { t: string; marca: boolean };

/**
 * Cada carácter del texto, plano (sin tilde, en minúscula), con su posición en el original. Así se
 * busca sin tildes y se marca en el texto tal cual, con sus tildes.
 */
function mapaPlano(texto: string): { p: string; idx: number[] } {
  let p = "";
  const idx: number[] = [];
  let i = 0;
  for (const c of texto) {
    const base = c.normalize("NFKD").replace(/[̀-ͯ]/g, "").toLowerCase();
    for (const b of base) {
      p += b;
      idx.push(i);
    }
    i += c.length;
  }
  idx.push(texto.length);
  return { p, idx };
}

export function palabras(q: string): string[] {
  return [...new Set(plano(q.replace(/[¿?¡!.,;:«»"“”()]/g, " ")).split(" ").filter((w) => w.length > 0))];
}

/** El texto partido en trozos, con cada palabra de la búsqueda marcada donde aparezca. */
export function marcar(texto: string, q: string): Trozo[] {
  const ws = palabras(q);
  if (!texto) return [];
  if (!ws.length) return [{ t: texto, marca: false }];
  const { p, idx } = mapaPlano(texto);
  const on = new Array<boolean>(texto.length).fill(false);
  for (const w of ws) {
    let desde = 0;
    for (;;) {
      const k = p.indexOf(w, desde);
      if (k < 0) break;
      for (let j = idx[k]!; j < idx[k + w.length]!; j++) on[j] = true;
      desde = k + 1;
    }
  }
  const fuera: Trozo[] = [];
  for (let j = 0; j < texto.length; j++) {
    const ult = fuera[fuera.length - 1];
    if (ult && ult.marca === on[j]) ult.t += texto[j];
    else fuera.push({ t: texto[j]!, marca: on[j]! });
  }
  return fuera;
}

export type Resultado = {
  id: string;
  tipo: "aviso" | "plazo";
  titulo: string;
  meta: string;
  cuando: Date | null;
  /** para la fila: origen del aviso o «atenea»/«raco» del plazo */
  origen: string;
  elemento?: Elemento;
  plazo?: PlazoApi;
};
export type GrupoResultados = { titulo: "Mensajes" | "Plazos" | "Avisos"; resultados: Resultado[] };

/** Todas las palabras tienen que estar; en el título puntúa más. */
function puntua(titulo: string, resto: string, ws: readonly string[]): number {
  const pt = plano(titulo);
  const pr = plano(resto);
  let n = 0;
  for (const w of ws) {
    if (pt.includes(w)) n += pt.split(" ").some((x) => x.startsWith(w)) ? 3 : 2;
    else if (pr.includes(w)) n += 1;
    else return 0;
  }
  return n;
}

const ms = (d: Date | null) => d?.getTime() ?? 0;

/**
 * Lo que coincide, en tres grupos (Mensajes, Plazos y Avisos), lo mejor y más reciente primero.
 * Incluye lo resuelto: buscar es para encontrar, también lo ya hecho.
 */
export function buscar(es: readonly Elemento[], plazos: readonly PlazoApi[], q: string, maxPorGrupo = 8): GrupoResultados[] {
  const ws = palabras(q);
  if (!ws.length) return [];
  const mensajes: [number, Resultado][] = [];
  const avisos: [number, Resultado][] = [];
  for (const e of es) {
    const n = puntua(e.asunto, [e.quien, e.detalle, e.tema ?? "", e.origenNombre].join(" "), ws);
    if (!n) continue;
    const r: Resultado = { id: e.id, tipo: "aviso", titulo: e.asunto, meta: e.quien, cuando: e.cuando, origen: e.origen, elemento: e };
    (e.origen === "correo" || e.origen === "mensajes" ? mensajes : avisos).push([n, r]);
  }
  const dePlazos: [number, Resultado][] = [];
  for (const p of plazos) {
    if (p.oculto) continue;
    const asignatura = p.asignatura_corta || p.asignatura || "";
    const n = puntua(p.titulo, [asignatura, p.asignatura_nombre ?? "", p.fuente_nombre ?? "", p.origen].join(" "), ws);
    if (!n) continue;
    const meta = [p.fuente_nombre || "", asignatura].filter(Boolean).join(" · ");
    dePlazos.push([n, { id: p.id, tipo: "plazo", titulo: textoPlano(p.titulo), meta, cuando: p.fecha ? (leerFecha(p.fecha)?.d ?? null) : null, origen: p.origen, plazo: p }]);
  }
  const orden = (xs: [number, Resultado][]) =>
    xs
      .sort((a, b) => b[0] - a[0] || ms(b[1].cuando) - ms(a[1].cuando))
      .slice(0, maxPorGrupo)
      .map(([, r]) => r);
  const grupos: GrupoResultados[] = [
    { titulo: "Mensajes", resultados: orden(mensajes) },
    { titulo: "Plazos", resultados: orden(dePlazos) },
    { titulo: "Avisos", resultados: orden(avisos) },
  ];
  return grupos.filter((g) => g.resultados.length);
}

const INTERROGATIVAS = /^(que|qué|cual|cuál|cuales|cuáles|cuando|cuándo|donde|dónde|quien|quién|quienes|quiénes|como|cómo|cuanto|cuánto|cuanta|cuánta|cuantos|cuántos|cuantas|cuántas|por que|por qué|hay|tengo|me|puedes|resume|resumeme|resúmeme|dime|explica|busca|haz)\b/i;

/**
 * Si lo escrito es una pregunta o un encargo para la secre y no unas palabras que buscar. Al pulsar
 * «buscar» en el teclado, una pregunta va a la secre; unas palabras solo cierran el teclado.
 */
export function esPregunta(q: string): boolean {
  const t = q.trim();
  if (!t) return false;
  if (/^¿|\?$/.test(t)) return true;
  return INTERROGATIVAS.test(t) && t.split(/\s+/).length >= 3;
}

/** Lo último buscado, sin repetir y como mucho 6; lo nuevo arriba. */
export function recordarBusqueda(recientes: readonly string[], q: string, max = 6): string[] {
  const t = q.trim().replace(/\s+/g, " ");
  if (!t) return [...recientes];
  return [t, ...recientes.filter((x) => plano(x) !== plano(t))].slice(0, max);
}

export function leerRecientes(crudo: string | null): string[] {
  try {
    const d: unknown = crudo ? JSON.parse(crudo) : [];
    return Array.isArray(d) ? d.filter((x): x is string => typeof x === "string").slice(0, 6) : [];
  } catch {
    return [];
  }
}

export const CLAVE_RECIENTES = "lasecre.bandeja.recientes.v1";

/** Preguntas de ejemplo bajo «Pregúntale», según lo que haya. */
export function sugerencias(es: readonly Elemento[]): string[] {
  const fuera = ["¿Qué tengo pendiente hoy?"];
  if (es.some((e) => !e.leido && !e.resuelto)) fuera.push("Resume lo que no he leído");
  const piden = es.find((e) => e.pideRespuesta && !e.resuelto && e.origen !== "sistema");
  if (piden) fuera.push(`¿Qué me ha escrito ${piden.quien.split(" ")[0]} esta semana?`);
  else fuera.push("¿Qué vence esta semana?");
  return fuera;
}

/* ---------- respuesta en streaming ---------- */

export type Respuesta = {
  pregunta: string;
  texto: string;
  fuentes: string[];
  estado: "pensando" | "escribiendo" | "hecha" | "parada" | "error";
  error?: string;
};

export type EventoRespuesta =
  | { tipo: "delta"; texto: string }
  | { tipo: "fuentes"; ids: string[] }
  | { tipo: "fin" }
  | { tipo: "error"; mensaje: string }
  | { tipo: "parar" };

export function nuevaRespuesta(pregunta: string): Respuesta {
  return { pregunta, texto: "", fuentes: [], estado: "pensando" };
}

export function reducirRespuesta(r: Respuesta, ev: EventoRespuesta): Respuesta {
  if (r.estado === "hecha" || r.estado === "parada" || r.estado === "error") return r;
  switch (ev.tipo) {
    case "delta":
      return { ...r, texto: r.texto + ev.texto, estado: "escribiendo" };
    case "fuentes":
      return { ...r, fuentes: [...new Set([...r.fuentes, ...ev.ids])] };
    case "fin":
      return { ...r, estado: "hecha" };
    case "parar":
      return { ...r, estado: "parada" };
    case "error":
      return { ...r, estado: "error", error: ev.mensaje };
  }
}
