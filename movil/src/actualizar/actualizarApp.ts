/**
 * Las actualizaciones de la app por EAS Update, con la lógica de T3 Code
 * (`apps/mobile/src/features/updates/app-updates.ts`; docs/lasecre/plan-instalar.md §1):
 *
 * - comprueba al abrir y al volver tras 15 min o más en segundo plano;
 * - descarga y no reinicia en caliente: instala la próxima vez que la app pasa a segundo plano,
 *   después de guardar lo pendiente;
 * - si la app sigue en primer plano 30 min con la descarga lista, pregunta «¿Instalar ahora?»;
 * - una directiva de vuelta atrás (`rollBackToEmbedded`) se aplica sin preguntar.
 *
 * Aquí no se importa ni `expo-updates` ni `react-native`: el cliente y el entorno se inyectan
 * (`actualizarAppExpo.ts` pone los de verdad), así la lógica corre en `node --test`.
 */

export type EstadoActualizacionApp = "parada" | "buscando" | "bajando" | "lista" | "reiniciando" | "al_dia";

export interface ClienteActualizacion {
  readonly isEnabled: boolean;
  readonly checkForUpdateAsync: () => Promise<{ readonly isAvailable: boolean; readonly isRollBackToEmbedded: boolean }>;
  readonly fetchUpdateAsync: () => Promise<{ readonly isNew: boolean; readonly isRollBackToEmbedded: boolean }>;
  readonly reloadAsync: () => Promise<void>;
}

/** Lo que el flujo tiene que coordinar con el resto de la app antes de tirar el runtime de JS. */
export interface EntornoActualizacion {
  /** Pregunta si instalar ya la descarga; `false` la deja para el próximo segundo plano. */
  readonly confirmarAhora: () => Promise<boolean>;
  /** Deja en el disco lo pendiente (cola de salida, chat). Rechaza si una escritura falló. */
  readonly guardarPendiente: () => Promise<void>;
  /** Si se puede reiniciar ahora: la app sigue en segundo plano. */
  readonly sePuedeReiniciar: () => Promise<boolean>;
  /** Corre `aplicar` la próxima vez que la app pase a segundo plano (`incluirActual`: también si ya lo está). */
  readonly alSiguienteFondo: (aplicar: () => void, incluirActual: boolean) => void;
  /** Corre `aplicar` cuando la app lleva 30 min seguidos en primer plano. */
  readonly alQuedarseDelante: (aplicar: () => void) => void;
}

export interface Aplazada {
  pendiente: boolean;
  /** La reclama la primera secuencia de reinicio que empieza, para no reiniciar dos veces. */
  instalando: boolean;
}

export function crearAplazada(): Aplazada {
  return { pendiente: false, instalando: false };
}

export type ModoInstalar = "en_fondo" | "ya";

export interface OpcionesComprobar {
  /** `en_fondo` (por defecto) instala al pasar a segundo plano; `ya` reinicia al acabar de bajar (la pidió el usuario). */
  readonly modo?: ModoInstalar;
  readonly cliente: ClienteActualizacion;
  readonly entorno: EntornoActualizacion;
  readonly aplazada: Aplazada;
  readonly alFallar?: (mensaje: string) => void;
  readonly alCambiar?: (estado: EstadoActualizacionApp) => void;
  /** `__DEV__`: en desarrollo, Expo dice que está activado pero sus llamadas fallan. */
  readonly desarrollo?: boolean;
}

const CODIGOS_NO_DISPONIBLE = new Set(["ERR_NOT_AVAILABLE_IN_DEV_CLIENT", "ERR_UPDATES_DISABLED"]);
export const TOQUES_OCULTOS = 5;
export const PREGUNTAR_TRAS_MS = 30 * 60 * 1000;
export const VOLVER_A_MIRAR_TRAS_MS = 15 * 60 * 1000;

export function disponible(cliente: Pick<ClienteActualizacion, "isEnabled">, desarrollo = false): boolean {
  return cliente.isEnabled && !desarrollo;
}

/** El botón escondido: cinco toques seguidos en la versión buscan una actualización a mano. */
export function toqueOculto(cuenta: number): { siguiente: number; buscar: boolean } {
  const siguiente = cuenta + 1;
  return siguiente >= TOQUES_OCULTOS ? { siguiente: 0, buscar: true } : { siguiente, buscar: false };
}

/** Al volver a primer plano: solo si estuvo fuera 15 min o más y no hay una descarga esperando. */
export function volverAMirar(fondoDesdeMs: number | null, ahoraMs: number, pendiente: boolean): boolean {
  if (pendiente || fondoDesdeMs === null) return false;
  return ahoraMs - fondoDesdeMs >= VOLVER_A_MIRAR_TRAS_MS;
}

function mensaje(error: unknown, porDefecto: string): string | null {
  const codigo = typeof error === "object" && error !== null && "code" in error ? (error as { code: unknown }).code : null;
  if (typeof codigo === "string" && CODIGOS_NO_DISPONIBLE.has(codigo)) return null;
  return error instanceof Error && error.message ? error.message : porDefecto;
}

async function intentar<T>(f: () => Promise<T>): Promise<{ ok: true; valor: T } | { ok: false; error: unknown }> {
  try {
    return { ok: true, valor: await f() };
  } catch (error) {
    return { ok: false, error };
  }
}

let enCurso: Promise<void> | null = null;

/** Comprueba, baja y deja lista (o instala) la actualización. Dos llamadas a la vez comparten la misma. */
export async function comprobar(o: OpcionesComprobar): Promise<void> {
  if (!disponible(o.cliente, o.desarrollo)) return;
  if (enCurso) {
    await enCurso;
    // Una comprobación en segundo plano pudo dejar aplazada la que ahora se pide a mano.
    if (o.modo === "ya" && o.aplazada.pendiente) await instalarPendiente(o);
    return;
  }
  enCurso = hacer(o);
  try {
    await enCurso;
  } finally {
    enCurso = null;
  }
}

async function hacer(o: OpcionesComprobar): Promise<void> {
  const estado = o.alCambiar ?? (() => {});
  if (o.modo === "ya" && o.aplazada.pendiente) {
    await instalarPendiente(o);
    return;
  }
  estado("buscando");
  const mira = await intentar(() => o.cliente.checkForUpdateAsync());
  if (!mira.ok) {
    const m = mensaje(mira.error, "No he podido mirar si hay versión nueva de la app.");
    if (m) o.alFallar?.(m);
    estado("parada");
    return;
  }
  if (!mira.valor.isAvailable && !mira.valor.isRollBackToEmbedded) {
    estado("al_dia");
    return;
  }
  estado("bajando");
  const baja = await intentar(() => o.cliente.fetchUpdateAsync());
  if (!baja.ok) {
    const m = mensaje(baja.error, "No he podido bajar la versión nueva de la app.");
    if (m) o.alFallar?.(m);
    estado("parada");
    return;
  }
  // `isNew` siempre es false en una vuelta atrás: no puede ser la única condición.
  if (!baja.valor.isNew && !baja.valor.isRollBackToEmbedded) {
    estado("al_dia");
    return;
  }
  // Una vuelta atrás existe para retirar un JS roto: ni pregunta ni espera.
  if (o.modo === "ya" || baja.valor.isRollBackToEmbedded) {
    const r = await instalar(o, o.modo === "ya");
    if (r === "sin_guardar") {
      estado("lista");
      armar(o);
    }
    return;
  }
  estado("lista");
  armar(o);
}

type Resultado = "instalada" | "sin_guardar" | "sin_reiniciar";

/**
 * Reiniciar con pantallas nativas montadas es el momento más frágil de expo-updates: antes se
 * guarda lo pendiente. Solo un reinicio que pidió el usuario sigue aunque guardar falle; uno
 * automático se aborta («sin_guardar») para no perder nada sin avisar.
 */
async function instalar(o: OpcionesComprobar, pedidaPorUsuario: boolean): Promise<Resultado> {
  if (o.aplazada.instalando) return "instalada";
  o.aplazada.instalando = true;
  o.alCambiar?.("reiniciando");
  const guardado = await intentar(() => o.entorno.guardarPendiente());
  if (!guardado.ok && !pedidaPorUsuario) {
    o.aplazada.instalando = false;
    return "sin_guardar";
  }
  const recarga = await intentar(() => o.cliente.reloadAsync());
  if (!recarga.ok) {
    o.alFallar?.("La he bajado, pero no he podido reiniciar la app.");
    o.alCambiar?.("parada");
    o.aplazada.instalando = false;
    return "sin_reiniciar";
  }
  return "instalada";
}

async function instalarPendiente(o: OpcionesComprobar): Promise<void> {
  const r = await instalar(o, true);
  // La descarga se aplica igualmente en el próximo arranque en frío.
  if (r === "sin_reiniciar") o.aplazada.pendiente = false;
}

function armar(o: OpcionesComprobar): void {
  if (o.aplazada.pendiente) return;
  o.aplazada.pendiente = true;
  programarFondo(o, true);
  o.entorno.alQuedarseDelante(() => void preguntar(o));
}

async function preguntar(o: OpcionesComprobar): Promise<void> {
  if (!o.aplazada.pendiente || o.aplazada.instalando) return;
  const si = await intentar(() => o.entorno.confirmarAhora());
  if (!si.ok || !si.valor) return;
  // Si mientras estaba la pregunta la app pasó a segundo plano, ya se está instalando.
  if (!o.aplazada.pendiente || o.aplazada.instalando) return;
  await instalarPendiente(o);
}

function programarFondo(o: OpcionesComprobar, incluirActual: boolean): void {
  o.entorno.alSiguienteFondo(() => void aplicarEnFondo(o), incluirActual);
}

async function aplicarEnFondo(o: OpcionesComprobar): Promise<void> {
  if (!o.aplazada.pendiente || o.aplazada.instalando) return;
  o.aplazada.instalando = true;
  const guardado = await intentar(() => o.entorno.guardarPendiente());
  const seguro = await intentar(() => o.entorno.sePuedeReiniciar());
  if (!guardado.ok || !seguro.ok || !seguro.valor) {
    o.aplazada.instalando = false;
    // Este intento ya fue en este segundo plano: el siguiente, en el próximo.
    programarFondo(o, false);
    return;
  }
  const recarga = await intentar(() => o.cliente.reloadAsync());
  if (!recarga.ok) {
    o.aplazada.instalando = false;
    o.aplazada.pendiente = false;
  }
}
