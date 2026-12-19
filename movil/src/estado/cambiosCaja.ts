/**
 * Lo que cambia en tu ordenador fuera de esta pantalla (Naru desde el chat, otro dispositivo):
 * llega por el evento `bandeja` del chat y lo escucha quien lo pinta. Puro, sin React Native.
 */
type Oyente = (que: string) => void;
const oyentes = new Set<Oyente>();

export function avisarCambioCaja(que: string): void {
  for (const o of [...oyentes]) o(que);
}

/** Devuelve cómo dejar de escuchar (para `useEffect`). */
export function alCambiarCaja(o: Oyente): () => void {
  oyentes.add(o);
  return () => {
    oyentes.delete(o);
  };
}
