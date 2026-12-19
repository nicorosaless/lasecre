/**
 * La píldora bajo Miga: cada etiqueta se queda al menos `SOSTENER_MS`, para que
 * un paso rápido («Leyendo un archivo» durante 50 ms) no parpadee. Puro.
 */

export const SOSTENER_MS = 800;

/** `esperar`: ms hasta poder cambiar a la etiqueta pedida (0 si ya se enseña). */
export type Sostenida = { texto: string | null; desde: number; esperar: number };

export function sostener(actual: Sostenida | null, nueva: string | null, ahora: number, minimo = SOSTENER_MS): Sostenida {
  if (!actual || actual.texto === null) return { texto: nueva, desde: ahora, esperar: 0 };
  if (actual.texto === nueva) return { texto: actual.texto, desde: actual.desde, esperar: 0 };
  const queda = actual.desde + minimo - ahora;
  if (queda > 0) return { texto: actual.texto, desde: actual.desde, esperar: queda };
  return { texto: nueva, desde: ahora, esperar: 0 };
}
