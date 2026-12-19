/**
 * Identidad estable para lo que va a un contexto o a `memo`: si la lista nueva tiene los mismos
 * elementos (por identidad y en el mismo orden) que la anterior, se devuelve la anterior y nadie
 * se repinta. Un `delta` del chat solo cambia el mensaje provisional; las aprobaciones, no.
 */
export function mismaLista<T>(previa: readonly T[] | null, nueva: readonly T[]): readonly T[] {
  if (!previa || previa.length !== nueva.length) return nueva;
  for (let i = 0; i < nueva.length; i++) if (previa[i] !== nueva[i]) return nueva;
  return previa;
}
