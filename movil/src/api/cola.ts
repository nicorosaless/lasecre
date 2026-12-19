/**
 * Cola offline de los mensajes que escribe el usuario. Persiste en AsyncStorage (o lo
 * que se le pase con la misma forma) y cada mensaje lleva su `uid`: el servidor es
 * idempotente por él, así que reintentar nunca duplica.
 *
 * Un secreto nunca entra aquí: `enviarSecreto` va directo y sin cola. Esta cola solo
 * tiene `poner(texto, adjuntos)` para mensajes del chat. Los adjuntos ya están en la caja
 * (subidos antes): aquí solo van sus fichas (id, nombre, tipo, tamaño y la `uri` del fichero
 * en el iPhone para la miniatura; una imagen pegada en `data:` no, que son megas).
 */
import { NoAutorizado, Servidor, SinRed } from "./errores";
import type { AdjuntoMensaje } from "./tipos";

export type Almacen = {
  getItem(clave: string): Promise<string | null>;
  setItem(clave: string, valor: string): Promise<void>;
};

export type EntradaCola = { uid: string; texto: string; creado: number; intentos: number; adjuntos?: AdjuntoMensaje[] };

export type ResultadoVaciado = {
  enviados: string[];
  /** rechazados por el servidor (400): no tiene sentido reintentarlos */
  descartados: string[];
  parada: null | "sin_red" | "servidor" | "no_autorizado";
};

export const CLAVE_COLA = "naru.cola.v1";

/** UUID v4 con `crypto.getRandomValues` si lo hay; si no, `Math.random` (basta para un uid). */
export function uuidV4(): string {
  const b = new Uint8Array(16);
  const c = (globalThis as { crypto?: { getRandomValues?: (a: Uint8Array) => Uint8Array } }).crypto;
  if (c?.getRandomValues) c.getRandomValues(b);
  else for (let i = 0; i < 16; i++) b[i] = Math.floor(Math.random() * 256);
  b[6] = ((b[6] ?? 0) & 0x0f) | 0x40;
  b[8] = ((b[8] ?? 0) & 0x3f) | 0x80;
  const h = Array.from(b, (x) => x.toString(16).padStart(2, "0")).join("");
  return `${h.slice(0, 8)}-${h.slice(8, 12)}-${h.slice(12, 16)}-${h.slice(16, 20)}-${h.slice(20)}`;
}

export function crearCola(almacen: Almacen, { reloj = Date.now, clave = CLAVE_COLA } = {}) {
  let enCurso: Promise<ResultadoVaciado> | null = null;

  async function leer(): Promise<EntradaCola[]> {
    try {
      const crudo = await almacen.getItem(clave);
      const lista: unknown = crudo ? JSON.parse(crudo) : [];
      return Array.isArray(lista) ? (lista as EntradaCola[]) : [];
    } catch {
      return [];
    }
  }
  const escribir = (lista: EntradaCola[]) => almacen.setItem(clave, JSON.stringify(lista));

  async function vaciarYa(enviar: (e: EntradaCola) => Promise<unknown>): Promise<ResultadoVaciado> {
    const r: ResultadoVaciado = { enviados: [], descartados: [], parada: null };
    for (const e of await leer()) {
      try {
        await enviar(e);
        r.enviados.push(e.uid);
      } catch (fallo) {
        if (fallo instanceof Servidor && fallo.estado >= 400 && fallo.estado < 500 && fallo.estado !== 408 && fallo.estado !== 429) {
          r.descartados.push(e.uid);
        } else {
          r.parada = fallo instanceof NoAutorizado ? "no_autorizado" : fallo instanceof SinRed ? "sin_red" : "servidor";
          const lista = await leer();
          await escribir(lista.map((x) => (x.uid === e.uid ? { ...x, intentos: x.intentos + 1 } : x)));
          break;
        }
      }
      const fuera = new Set([...r.enviados, ...r.descartados]);
      await escribir((await leer()).filter((x) => !fuera.has(x.uid)));
    }
    return r;
  }

  return {
    pendientes: leer,
    async poner(texto: string, adjuntos: AdjuntoMensaje[] = []): Promise<EntradaCola> {
      const limpio = texto.trim();
      if (!limpio && !adjuntos.length) throw new Error("mensaje vacío");
      const e: EntradaCola = { uid: uuidV4(), texto: limpio, creado: reloj(), intentos: 0 };
      if (adjuntos.length) e.adjuntos = adjuntos.map((a) => (a.uri?.startsWith("data:") ? { id: a.id, nombre: a.nombre, tipo: a.tipo, bytes: a.bytes } : a));
      await escribir([...(await leer()), e]);
      return e;
    },
    async quitar(uid: string) {
      await escribir((await leer()).filter((x) => x.uid !== uid));
    },
    /** Manda en orden. Una sola pasada a la vez: la segunda llamada espera a la primera. */
    vaciar(enviar: (e: EntradaCola) => Promise<unknown>): Promise<ResultadoVaciado> {
      if (enCurso) return enCurso;
      enCurso = vaciarYa(enviar).finally(() => {
        enCurso = null;
      });
      return enCurso;
    },
  };
}

export type Cola = ReturnType<typeof crearCola>;
