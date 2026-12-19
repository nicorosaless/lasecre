/**
 * Qué enseña la cabecera sobre la conexión con la caja (como `connection/presentation.ts`
 * y `WorkspaceConnectionTitle.tsx` de T3 Code Mobile):
 *
 * - `conectado`: nada.
 * - `reconectando`: el SSE no está abierto. Los primeros `AVISO_MS` no se enseña nada (volver
 *   a la app y reconectar suele tardar menos); después, «Reconectando…» en la píldora.
 * - `sin_conexion`: tras `SIN_CONEXION_MS`, `FALLOS_SIN_CONEXION` intentos fallidos seguidos
 *   o sin red en el iPhone (pasado el margen igualmente).
 *
 * El aviso vive solo en la cabecera: no mete nada en el hilo ni mueve el contenido.
 */

export type FaseConexion = "conectado" | "reconectando" | "sin_conexion";

/** Lo que llega a la cabecera: null mientras no haya nada que enseñar. */
export type AvisoConexion = Exclude<FaseConexion, "conectado"> | null;

export const AVISO_MS = 800;
export const SIN_CONEXION_MS = 9_000;
export const FALLOS_SIN_CONEXION = 3;

export type LineaConexion = {
  conectado: boolean;
  /** ms desde los que no hay SSE abierto (null si lo hay) */
  caidaDesde: number | null;
  /** intentos fallidos seguidos */
  fallos: number;
  /** de `expo-network`; null = no se sabe */
  hayRed: boolean | null;
};

export type EventoLinea =
  | { tipo: "conectar" }
  | { tipo: "desconectar" }
  | { tipo: "fallo"; fallos: number }
  /** de vuelta a primer plano */
  | { tipo: "volver" }
  | { tipo: "red"; hayRed: boolean | null };

export function lineaInicial(ahora: number): LineaConexion {
  return { conectado: false, caidaDesde: ahora, fallos: 0, hayRed: null };
}

export function pasoLinea(l: LineaConexion, e: EventoLinea, ahora: number): LineaConexion {
  switch (e.tipo) {
    case "conectar":
      return { ...l, conectado: true, caidaDesde: null, fallos: 0 };
    case "desconectar":
      return { ...l, conectado: false, caidaDesde: ahora, fallos: 0 };
    case "fallo":
      return { ...l, conectado: false, caidaDesde: l.caidaDesde ?? ahora, fallos: e.fallos };
    case "volver":
      // lo que pasó en segundo plano no cuenta: el reloj empieza al volver
      return l.conectado ? l : { ...l, caidaDesde: ahora, fallos: 0 };
    case "red":
      return l.hayRed === e.hayRed ? l : { ...l, hayRed: e.hayRed };
  }
}

/** `proximoMs`: cuándo puede cambiar la fase sin que pase nada más (para un solo temporizador). */
export function faseConexion(l: LineaConexion, ahora: number): { fase: FaseConexion; visible: boolean; proximoMs: number | null } {
  if (l.conectado) return { fase: "conectado", visible: false, proximoMs: null };
  const t = Math.max(0, ahora - (l.caidaDesde ?? ahora));
  if (t < AVISO_MS) return { fase: "reconectando", visible: false, proximoMs: AVISO_MS - t };
  if (l.hayRed === false || l.fallos >= FALLOS_SIN_CONEXION || t >= SIN_CONEXION_MS) return { fase: "sin_conexion", visible: true, proximoMs: null };
  return { fase: "reconectando", visible: true, proximoMs: SIN_CONEXION_MS - t };
}

export function textoConexion(f: FaseConexion): string | null {
  return f === "reconectando" ? "Reconectando…" : f === "sin_conexion" ? "Sin conexión con tu ordenador" : null;
}
