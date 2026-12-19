import type { ConexionApi, Instancia } from "../api/tipos";
import { claveGrupo } from "./conexiones";

/**
 * Qué enseña la app en cada modo (revisión Naru real §1.9 y §2.8). En modo real no queda ni un
 * dato de maqueta ni un botón que no haga nada; en la demo, todo como en el hilo de diseño.
 * Puro, para probarlo sin React Native.
 */

export type Pestana = "chat" | "bandeja" | "plazos" | "ideas" | "espacios";
export const PESTANAS: Pestana[] = ["chat", "bandeja", "plazos", "ideas", "espacios"];

/** Espacios e Ideas no tienen backend todavía: en real se ocultan (La persona, 2026-12-10). */
const REALES: Pestana[] = ["chat", "bandeja", "plazos"];

export function pestanasVisibles(demo: boolean): Pestana[] {
  return demo ? [...PESTANAS] : [...REALES];
}

export type CapacidadesUI = {
  pestanas: Pestana[];
  /** sección «Chats paralelos» del cajón */
  chatsParalelos: boolean;
  /** «Buscar» en los chats, abajo del cajón */
  buscar: boolean;
  chatNuevo: boolean;
  /** el teléfono de la cabecera */
  llamada: boolean;
  /** «+» del compositor */
  adjuntar: boolean;
  /** micro del compositor */
  dictar: boolean;
  /** listas de la hoja de Actividad (tareas, sesiones y aprobaciones de ejemplo) */
  actividadDemo: boolean;
  /** la tarjeta del navegador en el chat y su pantalla: en real, con las tareas de la secre (fases 2 y 3) */
  navegador: boolean;
};

export function capacidadesUI(demo: boolean): CapacidadesUI {
  return {
    pestanas: pestanasVisibles(demo),
    chatsParalelos: demo,
    buscar: demo,
    chatNuevo: demo,
    llamada: demo,
    adjuntar: demo,
    dictar: demo,
    actividadDemo: demo,
    navegador: true,
  };
}

/**
 * ¿Sale el teléfono de la cabecera? En la demo, siempre; en real, solo con el módulo nativo y si
 * el ordenador anuncia la voz (`GET /api/instancia` → `capacidades.voz`). Sin voz, llamar siempre falla.
 */
export function vozDisponible(o: { demo: boolean; telefono: boolean; instancia: Pick<Instancia, "capacidades"> | null | undefined }): boolean {
  if (o.demo) return true;
  return o.telefono && o.instancia?.capacidades?.voz === true;
}

/** Fallos que arreglas tú (volver a entrar, dar permiso). Red, límites y fallos nuestros, no. */
const TUYOS = new Set(["auth_caducada", "falta_permiso"]);

/**
 * Lo que cuenta el cajón junto a Conexiones: las filas que te necesitan (El Racó por API y por
 * web cuentan una). Con el enlace de R8 manda `necesita_accion`; con uno viejo, la clase del
 * fallo. `null` = no enseñar cuenta: sin datos, o caídas sin clase (no sabemos si te toca a ti).
 */
export function conexionesPorArreglar(conexiones: readonly ConexionApi[] | null): number | null {
  if (!conexiones) return null;
  const tuyas = new Set<string>();
  for (const c of conexiones) {
    if (typeof c.necesita_accion === "boolean") {
      if (c.necesita_accion) tuyas.add(claveGrupo(c));
      continue;
    }
    if (c.ok) continue;
    if (!c.clase_error) return null;
    if (TUYOS.has(c.clase_error)) tuyas.add(claveGrupo(c));
  }
  return tuyas.size;
}
