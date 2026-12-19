import type { Instancia } from "../api/tipos";

/**
 * El chat vacío (revisión Naru real §2.2): saludo y 3–4 ideas que se envían al tocarlas.
 * Puro, para probarlo sin React Native.
 */

const SIEMPRE = ["¿Qué tengo hoy?", "¿Qué me ha llegado?", "Recuérdame algo mañana"] as const;
const ENTREGAS = "¿Qué entregas tengo esta semana?";

/** Las entregas solo si la caja tiene el módulo de la universidad (o es la de antes, `legado`). */
export function sugerenciasDe(instancia: Instancia | null): string[] {
  const conEntregas = !!instancia && (instancia.legado === true || instancia.modulos.includes("upc"));
  return conEntregas ? [...SIEMPRE, ENTREGAS] : [...SIEMPRE];
}

/** «Hola, la persona» con el primer nombre que da la instancia; si no da ninguno, «Hola». */
export function saludoDe(instancia: Instancia | null): string {
  const nombre = instancia?.dueno?.trim().split(/\s+/)[0];
  return nombre ? `Hola, ${nombre}` : "Hola";
}
