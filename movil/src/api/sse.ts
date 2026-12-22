/**
 * SSE del chat (`GET /api/chat/eventos?desde=<seq>`) sobre un `fetch` con streaming.
 *
 * En la app se le pasa el `fetch` de `expo/fetch` (el de React Native no da
 * `response.body` en streaming); en Node, el suyo. Aquí no se importa ninguno, para
 * que el parser y la reconexión se prueben con `node --test`.
 *
 * Lo que hace el enlace (`_eventos`): primero `: ping`, luego lo del diario posterior
 * al cursor con `id:` = `seq`, luego un `snapshot` del turno en curso (el texto parcial
 * entero, no un trozo) y después en vivo. `delta`, `estado` y `secreto` no llevan
 * `id:` porque no se guardan. Al reconectar se pide `desde=<último id>` y el
 * `snapshot` sustituye el parcial que hubiera: así no se duplica ni se pierde texto.
 */
import type { EventoChat } from "./tipos";

export type MensajeSSE = { id: string | null; evento: string; datos: string };

/** Parser de `text/event-stream` según la especificación (líneas CR, LF o CRLF). */
export function crearParserSSE(alMensaje: (m: MensajeSSE) => void, alComentario?: (texto: string) => void) {
  let resto = "";
  let crPendiente = false;
  let id: string | null = null;
  let evento = "";
  let datos: string[] = [];
  let hayDatos = false;

  function linea(l: string) {
    if (l === "") {
      if (hayDatos) alMensaje({ id, evento: evento || "message", datos: datos.join("\n") });
      id = null;
      evento = "";
      datos = [];
      hayDatos = false;
      return;
    }
    if (l.startsWith(":")) {
      alComentario?.(l.slice(1).trimStart());
      return;
    }
    const i = l.indexOf(":");
    const campo = i < 0 ? l : l.slice(0, i);
    let valor = i < 0 ? "" : l.slice(i + 1);
    if (valor.startsWith(" ")) valor = valor.slice(1);
    if (campo === "data") {
      datos.push(valor);
      hayDatos = true;
    } else if (campo === "event") evento = valor;
    else if (campo === "id" && !valor.includes("\0")) id = valor;
  }

  return {
    empujar(trozo: string) {
      let texto = resto + trozo;
      resto = "";
      if (crPendiente && texto.startsWith("\n")) texto = texto.slice(1);
      crPendiente = false;
      let inicio = 0;
      for (let i = 0; i < texto.length; i++) {
        const c = texto[i];
        if (c !== "\n" && c !== "\r") continue;
        linea(texto.slice(inicio, i));
        if (c === "\r") {
          if (i + 1 === texto.length) crPendiente = true;
          else if (texto[i + 1] === "\n") i++;
        }
        inicio = i + 1;
      }
      resto = texto.slice(inicio);
      if (resto.startsWith("﻿")) resto = resto.slice(1);
    },
  };
}

/** UTF-8 en streaming: usa `TextDecoder` si existe y, si no (Hermes viejo), uno propio. */
export function decodificadorUtf8(): { decodificar(b: Uint8Array): string } {
  const TD = (globalThis as { TextDecoder?: new (e?: string) => { decode(b: Uint8Array, o?: { stream: boolean }): string } }).TextDecoder;
  if (TD) {
    const d = new TD("utf-8");
    return { decodificar: (b) => d.decode(b, { stream: true }) };
  }
  let pend: number[] = [];
  return {
    decodificar(b) {
      const bytes = pend.length ? [...pend, ...b] : Array.from(b);
      pend = [];
      let s = "";
      let i = 0;
      while (i < bytes.length) {
        const x = bytes[i] ?? 0;
        const n = x < 0x80 ? 1 : x >= 0xf0 ? 4 : x >= 0xe0 ? 3 : x >= 0xc0 ? 2 : 1;
        if (i + n > bytes.length) {
          pend = bytes.slice(i);
          break;
        }
        let cp = n === 1 ? x : x & (0xff >> (n + 1));
        for (let k = 1; k < n; k++) cp = (cp << 6) | ((bytes[i + k] ?? 0) & 0x3f);
        s += String.fromCodePoint(cp);
        i += n;
      }
      return s;
    },
  };
}

export const ESPERA_MIN_MS = 1000;
export const ESPERA_MAX_MS = 30_000;
/** El enlace manda `: ping` cada 10 s (15 s antes): sin nada en 25 s, la conexión está muerta. */
export const SILENCIO_MAX_MS = 25_000;
/** Hasta las cabeceras: sin esto rige el timeout de 60 s de `URLSession`. */
export const LIMITE_CONEXION_MS = 5_000;
/** Una conexión que vive menos que esto cuenta como fallo: un servidor que acepta y cierra no nos hace girar. */
export const VIDA_MINIMA_MS = 2_000;

/** Espera antes del intento `n` (0 = el primero tras un corte): 1 s, 2 s, 4 s… hasta 30 s, con ±20 % de jitter y sin pasar de 30 s. */
export function esperaReconexion(n: number, azar: () => number = Math.random): number {
  const base = Math.min(ESPERA_MAX_MS, ESPERA_MIN_MS * 2 ** Math.min(n, 15));
  return Math.min(ESPERA_MAX_MS, Math.round(base * (0.8 + 0.4 * azar())));
}

/** Tras un intento: si la conexión vivió, el reintento es inmediato; si no, backoff desde 1 s. */
export function trasIntento(fallos: number, r: { conecto: boolean; vivioMs: number }, azar: () => number = Math.random): { fallos: number; esperaMs: number } {
  if (r.conecto && r.vivioMs >= VIDA_MINIMA_MS) return { fallos: 0, esperaMs: 0 };
  return { fallos: fallos + 1, esperaMs: esperaReconexion(fallos, azar) };
}

/**
 * Mandos desde fuera del bucle (primer plano, red):
 * - `reconectar`: corta lo abierto (o la espera del backoff) y abre ya, con el backoff a cero;
 * - `sondear(ms)`: si en `ms` no llega ni un byte (ni un `: ping`), `reconectar`;
 * - `pausar`/`reanudar` por motivo (`fondo`, `sin_red`): en pausa no se abren conexiones
 *   nuevas. En segundo plano también se corta la conexión para no simular presencia.
 */
export type ControlEscucha = {
  readonly pausado: boolean;
  pausar(motivo: string): void;
  reanudar(motivo: string): void;
  reconectar(): void;
  sondear(ms: number): void;
  oir(f: (m: { que: "reconectar" } | { que: "pausa" } | { que: "sondear"; ms: number }) => void): () => void;
};

export function crearControlEscucha(): ControlEscucha {
  const pausas = new Set<string>();
  let oyente: Parameters<ControlEscucha["oir"]>[0] | null = null;
  return {
    get pausado() {
      return pausas.size > 0;
    },
    pausar(m) {
      if (pausas.has(m)) return;
      pausas.add(m);
      oyente?.({ que: m === "fondo" ? "reconectar" : "pausa" });
    },
    reanudar(m) {
      if (pausas.delete(m)) oyente?.({ que: "pausa" });
    },
    reconectar: () => oyente?.({ que: "reconectar" }),
    sondear: (ms) => oyente?.({ que: "sondear", ms }),
    oir(f) {
      oyente = f;
      return () => {
        if (oyente === f) oyente = null;
      };
    },
  };
}

/** Lo mínimo de `fetch` que hace falta: vale el de `expo/fetch` y el de Node. */
export type FetchStreaming = (
  url: string,
  init: { headers: Record<string, string>; signal?: AbortSignal },
) => Promise<{
  ok: boolean;
  status: number;
  body: { getReader(): { read(): Promise<{ done: boolean; value?: Uint8Array }>; cancel(): Promise<void> } } | null;
}>;

export type OpcionesEscucha = {
  url: string;
  token: string;
  /** último `seq` que ya tiene la app */
  desde: number;
  fetch: FetchStreaming;
  alEvento: (e: EventoChat) => void;
  /** cada vez que una conexión queda abierta (para vaciar la cola) */
  alConectar?: () => void;
  alDesconectar?: () => void;
  /** un intento que no llegó a abrir; `fallos` = los seguidos */
  alFallo?: (fallos: number) => void;
  /** 401: no se reintenta. 403: se avisa (para comprobar el token) y se reintenta con backoff */
  alNoAutorizado?: (estado: number) => void;
  senal?: AbortSignal;
  control?: ControlEscucha;
  dormir?: (ms: number, senal?: AbortSignal) => Promise<void>;
  azar?: () => number;
  ahora?: () => number;
  silencioMaxMs?: number;
  limiteConexionMs?: number;
};

function dormirReal(ms: number, senal?: AbortSignal): Promise<void> {
  return new Promise((listo) => {
    if (senal?.aborted) return listo();
    const t = setTimeout(listo, ms);
    senal?.addEventListener("abort", () => {
      clearTimeout(t);
      listo();
    });
  });
}

const TIPOS = new Set(["entrada", "final", "tarjeta", "secreto_estado", "aviso", "sistema", "delta", "estado", "secreto", "snapshot", "tarea", "paso", "fotograma", "bandeja", "conexion", "cambio", "actualizacion"]);

/** Escucha hasta que `senal` aborte o el servidor diga 401. Devuelve el último `seq`. */
export async function escucharChat(o: OpcionesEscucha): Promise<number> {
  const dormir = o.dormir ?? dormirReal;
  const ahora = o.ahora ?? Date.now;
  const base = o.url.replace(/\/+$/, "");
  let ultimo = o.desde;
  let fallos = 0;
  /* lo que el control puede tocar desde fuera */
  let local: AbortController | null = null;
  let despertador: AbortController | null = null;
  let forzado = false;
  let abierta = false;
  let bytes = 0;
  const sondas = new Set<ReturnType<typeof setTimeout>>();
  const reconectar = () => {
    forzado = true;
    fallos = 0;
    local?.abort();
    despertador?.abort();
  };
  const dejarDeOir = o.control?.oir((m) => {
    if (m.que === "reconectar") reconectar();
    else if (m.que === "pausa") despertador?.abort();
    else if (!abierta) reconectar();
    else {
      const n0 = bytes;
      const t = setTimeout(() => {
        sondas.delete(t);
        if (bytes === n0) reconectar();
      }, m.ms);
      sondas.add(t);
    }
  });
  /** Espera `ms` (o, con null, hasta que la despierten), cortable por el control y por `senal`. */
  const esperar = async (ms: number | null) => {
    despertador = new AbortController();
    const d = despertador;
    const parar = () => d.abort();
    o.senal?.addEventListener("abort", parar);
    try {
      if (ms === null) await new Promise<void>((r) => (d.signal.aborted ? r() : d.signal.addEventListener("abort", () => r())));
      else await dormir(ms, d.signal);
    } finally {
      o.senal?.removeEventListener("abort", parar);
      despertador = null;
    }
  };
  try {
    while (!o.senal?.aborted) {
      if (o.control?.pausado) {
        await esperar(null);
        continue;
      }
      forzado = false;
      const c = new AbortController();
      local = c;
      const cortar = () => c.abort();
      o.senal?.addEventListener("abort", cortar);
      const abortado = new Promise<never>((_, mal) => c.signal.addEventListener("abort", () => mal(new Error("abortado"))));
      abortado.catch(() => {});
      let vigilante: ReturnType<typeof setTimeout> | undefined;
      const armar = (ms: number) => {
        if (vigilante) clearTimeout(vigilante);
        vigilante = setTimeout(cortar, ms);
      };
      let conecto = false;
      let abrio = 0;
      // el límite corre desde antes del fetch: DNS, TLS y cabeceras incluidos
      armar(o.limiteConexionMs ?? LIMITE_CONEXION_MS);
      let lector: { read(): Promise<{ done: boolean; value?: Uint8Array }>; cancel(): Promise<void> } | null = null;
      try {
        const r = await Promise.race([
          o.fetch(`${base}/api/chat/eventos?desde=${ultimo}`, {
            headers: { Authorization: `Bearer ${o.token}`, Accept: "text/event-stream", "Cache-Control": "no-store" },
            signal: c.signal,
          }),
          abortado,
        ]);
        if (r.status === 401) {
          o.alNoAutorizado?.(r.status);
          return ultimo;
        }
        // 403: las rutas del chat lo dan también con el token vigente (la caja se reinicia, una
        // carrera). Quien escucha comprueba el token; mientras, se reintenta con backoff.
        if (r.status === 403) {
          o.alNoAutorizado?.(r.status);
          throw new Error("SSE 403");
        }
        if (!r.ok || !r.body) throw new Error(`SSE ${r.status}`);
        conecto = abierta = true;
        abrio = ahora();
        o.alConectar?.();
        lector = r.body.getReader();
        const dec = decodificadorUtf8();
        const parser = crearParserSSE((m) => {
          if (m.id && /^\d+$/.test(m.id)) ultimo = Math.max(ultimo, Number(m.id));
          if (!TIPOS.has(m.evento)) return;
          let datos: unknown;
          try {
            datos = JSON.parse(m.datos);
          } catch {
            return;
          }
          o.alEvento({ tipo: m.evento, datos } as EventoChat);
        });
        armar(o.silencioMaxMs ?? SILENCIO_MAX_MS);
        for (;;) {
          const { done, value } = await Promise.race([lector.read(), abortado]);
          if (done) break;
          bytes++;
          armar(o.silencioMaxMs ?? SILENCIO_MAX_MS);
          if (value) parser.empujar(dec.decodificar(value));
        }
      } catch {
        // corte de red, límite, silencio, reconexión forzada o abort: se decide abajo
      } finally {
        if (vigilante) clearTimeout(vigilante);
        o.senal?.removeEventListener("abort", cortar);
        lector?.cancel().catch(() => {});
        abierta = false;
        local = null;
      }
      if (conecto) o.alDesconectar?.();
      if (o.senal?.aborted) break;
      if (forzado) continue;
      const t = trasIntento(fallos, { conecto, vivioMs: conecto ? ahora() - abrio : 0 }, o.azar);
      fallos = t.fallos;
      if (!conecto) o.alFallo?.(fallos);
      if (t.esperaMs > 0) await esperar(t.esperaMs);
    }
  } finally {
    dejarDeOir?.();
    for (const t of sondas) clearTimeout(t);
  }
  return ultimo;
}
