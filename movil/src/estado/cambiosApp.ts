/**
 * Lo que la secre cambia de la app (un aviso, un filtro, un plazo, el silencio…) y llega por el SSE
 * como `cambio`: se ve al momento y sale un aviso con «Deshacer» mientras quepa. También el evento
 * `conexion` del onboarding. Contrato: `docs/lasecre/contratos-app.md` § 2.4 y § 3. Puro, sin React
 * Native.
 */
import type { Nodo } from "./onboarding";
import { leerNodo } from "./onboarding";

export type QueCambia = "avisos" | "plazos" | "filtros" | "pastillas" | "silencio" | "ajustes";
const QUE = new Set<string>(["avisos", "plazos", "filtros", "pastillas", "silencio", "ajustes"]);

export type CambioApp = { id: string; que: QueCambia; texto: string; deshacer: boolean; caduca: number };

/** Por defecto, «Deshacer» dura 10 s. */
export const DESHACER_MS = 10_000;

/** El `data:` de un `cambio`; `null` si no sirve. Un `que` desconocido se trata como «avisos». */
export function leerCambio(d: Record<string, unknown>, ahora: number): CambioApp | null {
  if (typeof d.id !== "string" || !d.id || typeof d.texto !== "string" || !d.texto.trim()) return null;
  const que = typeof d.que === "string" && QUE.has(d.que) ? (d.que as QueCambia) : "avisos";
  const hasta = typeof d.caduca === "string" ? Date.parse(d.caduca) : NaN;
  return { id: d.id, que, texto: d.texto.trim(), deshacer: d.deshacer === true, caduca: Number.isFinite(hasta) ? hasta : ahora + DESHACER_MS };
}

/** Lo que hay que volver a pedir a la caja para que el cambio se vea sin recargar. */
export function recursosDe(que: QueCambia): ("avisos" | "plazos")[] {
  if (que === "avisos" || que === "filtros" || que === "pastillas") return ["avisos"];
  if (que === "plazos") return ["plazos"];
  return [];
}

/** Cuánto queda con «Deshacer»; 0 si ya no cabe. Nunca menos de 4 s a la vista si se puede. */
export function msDeshacer(c: CambioApp, ahora: number): number {
  if (!c.deshacer) return 0;
  return Math.max(0, c.caduca - ahora);
}

/* ---------- quién escucha ---------- */

type Oyente<T> = (x: T) => void;
function canal<T>() {
  const oyentes = new Set<Oyente<T>>();
  return {
    avisar(x: T) {
      for (const o of [...oyentes]) o(x);
    },
    escuchar(o: Oyente<T>): () => void {
      oyentes.add(o);
      return () => {
        oyentes.delete(o);
      };
    },
  };
}

const cambios = canal<CambioApp>();
const conexiones = canal<Nodo>();
const deshechos = canal<string>();
const actualizaciones = canal<Record<string, unknown>>();
/** El SSE `actualizacion` (§6.5): la fase en directo para la pantalla «Actualizar». */
export const avisarActualizacion = actualizaciones.avisar;
export const alActualizacion = actualizaciones.escuchar;

export const avisarCambioApp = cambios.avisar;
export const alCambioApp = cambios.escuchar;
export const alConexion = conexiones.escuchar;
/** En la demo no hay ordenador: «Deshacer» lo cuenta aquí y lo deshace quien hizo el cambio. */
export const avisarDeshecho = deshechos.avisar;
export const alDeshecho = deshechos.escuchar;

/** El `data:` de `conexion`: `{nodo: {...}}`. Lo que no sirve se ignora. */
export function avisarConexion(d: { nodo?: unknown }): void {
  const n = leerNodo(d.nodo);
  if (n) conexiones.avisar(n);
}
