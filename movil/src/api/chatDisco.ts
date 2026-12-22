/**
 * El último trozo del chat en el disco, para pintar al instante al abrir la app (como
 * `environment-cache-store.ts` de T3 Code Mobile): versión de esquema, la caja a la que
 * pertenece y, si algo no cuadra, se descarta entero.
 *
 * Qué se guarda: los últimos `MAX_GUARDADOS` elementos con `seq` (ya reducidos), el
 * cursor (`ultimoSeq`) y los `seq` vistos desde el primero guardado. Qué no:
 * - el token de las cajitas de secreto (se guarda la tarjeta con `token: null`) ni los
 *   huérfanos: los tokens solo viven en memoria;
 * - lo que aún se escribe (`provisional`) y el turno en curso: el `snapshot` del SSE los repone;
 * - lo mío sin `seq` (en cola o fallido): la cola tiene su propio disco.
 *
 * Dónde: AsyncStorage, como la cola y las cachés de plazos y conexiones. En iOS son
 * ficheros en Application Support con la protección de datos por defecto de la app
 * (cifrados hasta el primer desbloqueo); `expo-file-system` no daría más sin tocar la
 * configuración nativa. Al desemparejar u olvidar la caja, se borra.
 */
import type { EstadoChat, ItemChat } from "./chat";

export const VERSION_CHAT_DISCO = 1;
export const CLAVE_CHAT_DISCO = "naru.cache.chat";
export const MAX_GUARDADOS = 50;
export const GUARDAR_TRAS_MS = 500;

type Guardado = { v: number; url: string; ultimoSeq: number; vistos: number[]; items: ItemChat[] };

function limpio(i: ItemChat): ItemChat | null {
  if (i.seq === null) return null;
  if (i.clase === "mensaje" && i.provisional) return null;
  if (i.clase === "secreto") return { ...i, token: null, error: undefined };
  // Una imagen pegada va en `data:` (megas en base64): no al disco; la burbuja enseña su ficha.
  if (i.clase === "mensaje" && i.adjuntos?.some((a) => a.uri?.startsWith("data:")))
    return { ...i, adjuntos: i.adjuntos.map((a) => (a.uri?.startsWith("data:") ? { ...a, uri: undefined } : a)) };
  return i;
}

export function serializar(e: EstadoChat, url: string): string {
  const items = Object.values(e.items)
    .map(limpio)
    .filter((i): i is ItemChat => i !== null)
    .sort((a, b) => (a.seq ?? 0) - (b.seq ?? 0))
    .slice(-MAX_GUARDADOS);
  const primero = items[0]?.seq ?? e.ultimoSeq + 1;
  const vistos = Object.keys(e.vistos)
    .map(Number)
    .filter((s) => s >= primero)
    .sort((a, b) => a - b);
  const g: Guardado = { v: VERSION_CHAT_DISCO, url, ultimoSeq: e.ultimoSeq, vistos, items };
  return JSON.stringify(g);
}

const entero = (v: unknown): v is number => typeof v === "number" && Number.isInteger(v) && v >= 0;
const CLASES = new Set(["mensaje", "aprobacion", "secreto", "opciones", "nota"]);

/** Lo guardado como estado del chat, o null si no hay, es de otra caja, de otra versión o está roto. */
export function deserializar(texto: string | null, url: string): EstadoChat | null {
  if (!texto) return null;
  let g: Partial<Guardado>;
  try {
    g = JSON.parse(texto) as Partial<Guardado>;
  } catch {
    return null;
  }
  if (!g || g.v !== VERSION_CHAT_DISCO || g.url !== url || !entero(g.ultimoSeq) || !Array.isArray(g.items) || !Array.isArray(g.vistos)) return null;
  const items: Record<string, ItemChat> = {};
  const vistos: Record<number, true> = {};
  let primerSeq: number | null = null;
  let orden = 0;
  for (const i of g.items as unknown[]) {
    const x = i as Partial<ItemChat> | null;
    if (!x || typeof x.clave !== "string" || !entero(x.seq) || !CLASES.has(String(x.clase))) return null;
    items[x.clave] = { ...(x as ItemChat), orden: ++orden };
    vistos[x.seq] = true;
    primerSeq = primerSeq === null ? x.seq : Math.min(primerSeq, x.seq);
  }
  for (const s of g.vistos) if (entero(s)) vistos[s] = true;
  return { items, vistos, ultimoSeq: g.ultimoSeq, primerSeq, turno: null, huerfanos: {}, contador: orden };
}

/**
 * Al llegar el historial (la última página): si la caja va por detrás de lo guardado, su diario
 * empezó de cero; si su primer `seq` queda más allá de lo guardado, falta un trozo en medio que
 * nadie volvería a pedir. En los dos casos se tira lo guardado y manda el historial.
 */
export function reconciliar(ultimoGuardado: number, ultimoHistorial: number, primeroHistorial: number | null = null): "fusionar" | "descartar" {
  if (ultimoHistorial < ultimoGuardado) return "descartar";
  return primeroHistorial !== null && primeroHistorial > ultimoGuardado + 1 ? "descartar" : "fusionar";
}
