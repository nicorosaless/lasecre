/**
 * El micro del chat: estados de la grabación, sin React Native (se prueba en Node).
 *
 * Se toca para grabar y se toca otra vez para mandar (como Muse): sirve para notas
 * largas sin dejar el dedo encima, deja cancelar antes de mandar y funciona igual con
 * VoiceOver. El audio va a tu ordenador (`POST /api/transcribir`, Cohere Nano) y el
 * texto vuelve al compositor para revisarlo: nunca se envía solo.
 */

export type PermisoMicro = "concedido" | "sin_preguntar" | "denegado";

export type EstadoDictado =
  | { fase: "reposo" }
  /** antes de que iOS pregunte por primera vez: qué hacemos con el micro */
  | { fase: "explicar" }
  | { fase: "grabando"; desde: number }
  | { fase: "transcribiendo" }
  | { fase: "error"; mensaje: string };

export type AccionDictado =
  | { tipo: "micro"; permiso: PermisoMicro; ahora: number }
  | { tipo: "permiso"; concedido: boolean; ahora: number }
  | { tipo: "cancelar" }
  | { tipo: "parar"; ahora: number }
  | { tipo: "transcrito" }
  | { tipo: "fallo"; mensaje: string }
  | { tipo: "cerrar" };

/** Lo más que se graba: el enlace no acepta más de 5 minutos. */
export const TOPE_GRABACION_MS = 5 * 60_000;
/** Menos que esto es un toque sin querer: no se manda. */
export const MINIMO_MS = 600;

export const TEXTO = {
  explicar: "La secre usa el micro para dictar. El audio va a tu ordenador, que lo transcribe, y no se guarda.",
  transcribiendo: "Transcribiendo en tu ordenador…",
  sinPermiso: "La secre no tiene el micro. Dale permiso en Ajustes.",
  sinVoz: "No se oye voz",
  noPuede: "Tu ordenador no puede transcribir ahora",
  largo: "El dictado pasa de 5 minutos",
  sinRed: "No llego a tu ordenador",
} as const;

export const reposo: EstadoDictado = { fase: "reposo" };

export function reducirDictado(e: EstadoDictado, a: AccionDictado): EstadoDictado {
  switch (a.tipo) {
    case "micro":
      if (e.fase === "grabando" || e.fase === "transcribiendo") return e;
      if (a.permiso === "concedido") return { fase: "grabando", desde: a.ahora };
      if (a.permiso === "sin_preguntar") return { fase: "explicar" };
      return { fase: "error", mensaje: TEXTO.sinPermiso };
    case "permiso":
      if (e.fase !== "explicar") return e;
      return a.concedido ? { fase: "grabando", desde: a.ahora } : { fase: "error", mensaje: TEXTO.sinPermiso };
    case "cancelar":
      return e.fase === "grabando" || e.fase === "explicar" ? reposo : e;
    case "parar":
      if (e.fase !== "grabando") return e;
      return a.ahora - e.desde < MINIMO_MS ? reposo : { fase: "transcribiendo" };
    case "transcrito":
      return e.fase === "transcribiendo" ? reposo : e;
    case "fallo":
      return e.fase === "transcribiendo" || e.fase === "grabando" ? { fase: "error", mensaje: a.mensaje } : e;
    case "cerrar":
      return e.fase === "error" ? reposo : e;
  }
}

/** El error de `/api/transcribir` en palabras. `estado` 0: no hubo respuesta. */
export function mensajeDeFallo(estado: number): string {
  if (estado === 0) return TEXTO.sinRed;
  if (estado === 422) return TEXTO.sinVoz;
  if (estado === 413) return TEXTO.largo;
  return TEXTO.noPuede;
}

/** El texto dictado se añade a lo que ya hay escrito, con un espacio si hace falta. */
export function anadirDictado(actual: string, dictado: string): string {
  const limpio = dictado.trim();
  if (!limpio) return actual;
  if (!actual.trim()) return limpio;
  return /\s$/.test(actual) ? actual + limpio : `${actual} ${limpio}`;
}

/** «0:07», «1:23». */
export function tiempoGrabado(ms: number): string {
  const s = Math.max(0, Math.floor(ms / 1000));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

/** El `metering` de iOS (dBFS, de -160 a 0) a un nivel de 0 a 1 para la onda. */
export function nivelDeMetering(db: number | undefined): number {
  if (db === undefined || !Number.isFinite(db)) return 0;
  return Math.max(0, Math.min(1, (db + 50) / 50));
}

/** Los últimos `n` niveles para pintar la onda, rellenando con silencio por delante. */
export function onda(niveles: readonly number[], n: number): number[] {
  const ultimos = niveles.slice(-n);
  return [...Array<number>(Math.max(0, n - ultimos.length)).fill(0), ...ultimos];
}
