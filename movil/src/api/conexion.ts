/**
 * Qué hacer con el SSE cuando la app cambia de estado o de red. Puro: lo cablea
 * `estado/real.tsx` con `AppState` y `expo-network`, y lo ejecuta el control de `sse.ts`.
 *
 * - Solo `background` es «fuera». `inactive` (Centro de Control, Face ID, el selector
 *   de apps) no corta nada: el socket sigue y no hay nada que reconectar.
 * - Al volver tras menos de `FUERA_LARGO_MS`, el socket suele seguir vivo: se sondea
 *   (`SONDA_MS` para que llegue algo) y, si no llega nada, se reconecta. Tras más rato,
 *   iOS ya lo ha matado casi seguro: se reconecta al momento, sin sonda ni espera.
 * - En segundo plano o sin red no se abren conexiones nuevas (la que hay se deja).
 *
 * Como en T3 Code Mobile (`app-state-wakeups.ts` y `supervisor.ts`).
 */

export const FUERA_LARGO_MS = 10_000;
export const SONDA_MS = 1500;

export type AccionApp = "nada" | "pausar" | "sondear" | "reconectar";

/** `fueraDesde`: ms en que pasó a `background` (o null si está delante). */
export function alCambiarApp(fueraDesde: number | null, estado: string, ahora: number): { fueraDesde: number | null; accion: AccionApp } {
  if (estado === "background") return { fueraDesde: fueraDesde ?? ahora, accion: fueraDesde === null ? "pausar" : "nada" };
  if (estado === "active" && fueraDesde !== null) {
    return { fueraDesde: null, accion: ahora - fueraDesde < FUERA_LARGO_MS ? "sondear" : "reconectar" };
  }
  return { fueraDesde, accion: "nada" };
}

/** Lo que importa del estado de red de `expo-network`; null = no se sabe. */
export type Red = { conectada: boolean | null; tipo: string | null };

/** Sin red: pausar. Al volver la red o cambiar de wifi a datos (o al revés): reconectar ya. */
export function alCambiarRed(antes: Red | null, ahora: Red): "nada" | "pausar" | "reconectar" {
  if (ahora.conectada === false) return antes?.conectada === false ? "nada" : "pausar";
  if (ahora.conectada !== true || !antes) return "nada";
  if (antes.conectada === false) return "reconectar";
  if (antes.tipo && ahora.tipo && antes.tipo !== ahora.tipo) return "reconectar";
  return "nada";
}

/** De `expo-network`: solo `NONE` es «sin red»; `UNKNOWN` (o nada) no se sabe, y no pausa. */
export function redDe(e: { type?: string | null; isConnected?: boolean | null }): Red {
  const tipo = e.type ?? null;
  return { conectada: tipo === "NONE" ? false : e.isConnected === true ? true : null, tipo };
}
