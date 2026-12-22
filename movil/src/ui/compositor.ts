/**
 * Medidas del campo de escribir del chat, sin React Native (se prueba en Node).
 *
 * Muse deja su compositor vacío en 44 pt; la persona lo quería «un pelín más alto» que los
 * 42 pt de antes: el campo pasa de 36 a 42 y, con 3 pt de margen arriba y abajo, el
 * cristal queda en 48. Crece con el texto hasta 6 líneas y a partir de ahí hace scroll
 * por dentro. La altura la mide el propio campo (sin `onContentSizeChange`, que no salta
 * cuando el texto llega de fuera, como el dictado): aquí solo los topes.
 */
const LINEA = 22;
const RELLENO = 10;
const LINEAS_MAX = 6;

export const CAMPO = {
  /** alto de una línea de texto (F.cuerpo) */
  linea: LINEA,
  /** relleno arriba y abajo del texto dentro del campo */
  relleno: RELLENO,
  min: LINEA + 2 * RELLENO,
  max: LINEA * LINEAS_MAX + 2 * RELLENO,
  /** «+», micro y enviar */
  boton: 36,
  /** entre el campo y el borde del cristal */
  margen: 3,
} as const;

/** Cuántas líneas se ven con el campo a `alto` (para VoiceOver y los tests). */
export function lineasCampo(alto: number): number {
  return Math.max(1, Math.min(LINEAS_MAX, Math.round((alto - 2 * RELLENO) / LINEA)));
}

export type BotonCompositor = "parar" | "pararTarea" | "enviar" | "dictar" | "hueco";

/**
 * Los botones a la derecha del campo, en orden. Mientras la secre contesta se puede escribir
 * y mandar otro mensaje (la caja lo deja en cola y lo contesta después): con algo que mandar,
 * Enviar se ve y Parar se queda al lado.
 */
export function botonesCompositor(o: { ocupado: boolean; hay: boolean; dictar: boolean; pararTarea?: boolean }): BotonCompositor[] {
  const fuera: BotonCompositor[] = [];
  if (o.ocupado) fuera.push("parar");
  else if (o.pararTarea) fuera.push("pararTarea");
  if (o.hay) fuera.push("enviar");
  else if (o.dictar) fuera.push("dictar");
  else if (!o.ocupado) fuera.push("hueco");
  return fuera;
}
