/**
 * El navegador de la secre con datos reales (contrato-navegador §2 y §3, fases 2 y 3). Puro, para
 * probarlo sin React Native: el SSE trae `tarea`, `paso` y `fotograma` con las horas en ISO y aquí
 * pasan a los tipos del cliente (`datos/navegador.ts`, horas en ms).
 *
 * El fotograma no trae la imagen: trae una `url` relativa al enlace que caduca a los 60 s. Aquí se
 * hace entera y se le pone la llave de la sesión, que solo vive en memoria; la imagen la pide la
 * vista con `cachePolicy="none"`, así nunca queda en el iPhone (decisión de la persona).
 */
import type { Capacidades, Control, EstadoTarea, Fotograma, IdNavegador, Paso, Tarea } from "../datos/navegador";

export type EstadoNavReal = {
  tareas: Tarea[];
  pasos: Record<string, Paso[]>;
  fotogramas: Record<string, Fotograma | null>;
};

export const NAV_VACIO: EstadoNavReal = { tareas: [], pasos: {}, fotogramas: {} };

export type EventoNav = { tipo: string; datos: unknown; base: string; cabeceras: Record<string, string> };

/** «Volver a intentarlo»: la sesión de la secre ya sabe qué le pediste. */
export const TEXTO_REINTENTAR = "Vuelve a intentar lo que te pedí, por favor.";

const TAREAS_RECORDADAS = 10;
const PASOS_RECORDADOS = 30;
/** Igual que `DIRECTO_MS` de datos/navegador (aquí sin importar sus imágenes). */
const DIRECTO_MS = 5000;

const FASES = {
  abriendo: "Abriendo la página", consulta: "Consultando información", acceso: "La web pide identificación",
  verificacion: "Necesito tu verificación", comprobando: "Comprobando el acceso", trabajando: "Usando la web",
  cerrando: "Cerrando la pestaña", cerrada: "Pestaña cerrada", cierre_pendiente: "Cierre sin confirmar", error: "No se pudo completar el paso",
};

export function estadoWeb(t: Tarea): string {
  if (t.estado === "trabajando" && t.control !== "naru") return t.control === "tu" ? "Tienes el control" : "Control en pausa";
  if (t.faseWeb === "cerrada" || t.faseWeb === "cierre_pendiente") return FASES[t.faseWeb];
  if (t.estado === "parada") return "Tarea detenida";
  if (t.estado === "fallida") return t.motivo || "Tarea interrumpida";
  if (t.estado === "hecha") return t.faseWeb ? "Tarea terminada · Cierre sin confirmar" : "Tarea terminada";
  return t.faseWeb ? FASES[t.faseWeb] : t.paso_actual?.frase || t.titulo;
}

function admiteFoto(t: Tarea) {
  return t.control === "naru" && t.estado === "trabajando" && (!t.faseWeb || t.faseWeb === "consulta" || t.faseWeb === "trabajando");
}

const ESTADOS: readonly EstadoTarea[] = ["en_cola", "trabajando", "esperandote", "hecha", "parada", "no_aprobada", "fallida"];
const CONTROLES: readonly Control[] = ["naru", "tu", "nadie"];
const NAVEGADORES: readonly IdNavegador[] = ["secre", "helium", "escritorio"];
// Un backend anterior a lasecre llamaba `upc` al Chrome propio de la secre.
const ALIAS_NAVEGADOR: Record<string, IdNavegador> = { upc: "secre" };

type Obj = Record<string, unknown>;
const esObj = (x: unknown): x is Obj => typeof x === "object" && x !== null && !Array.isArray(x);
const texto = (x: unknown, defecto = "") => (typeof x === "string" ? x : defecto);
const numero = (x: unknown) => (typeof x === "number" && Number.isFinite(x) ? x : 0);
const ms = (x: unknown, defecto: number) => {
  const t = typeof x === "string" ? Date.parse(x) : NaN;
  return Number.isNaN(t) ? defecto : t;
};

function paso(x: unknown, ahora: number): Paso | null {
  if (!esObj(x) || typeof x.tarea_id !== "string" || typeof x.n !== "number") return null;
  return {
    tarea_id: x.tarea_id,
    n: x.n,
    frase: texto(x.frase, "Trabajando"),
    sitio: texto(x.sitio),
    empezado: ms(x.empezado, ahora),
    segundos: numero(x.segundos),
    resultado: x.resultado === "ok" || x.resultado === "error" ? x.resultado : null,
    agente: texto(x.agente, "naru"),
  };
}

function tarea(x: unknown, ahora: number): Tarea | null {
  if (!esObj(x) || typeof x.id !== "string" || !x.id) return null;
  const estado = ESTADOS.find((e) => e === x.estado);
  if (!estado) return null;
  const cap: Capacidades = esObj(x.capacidades)
    ? { ver_en_directo: x.capacidades.ver_en_directo === true, tomar_control: x.capacidades.tomar_control === true }
    : { ver_en_directo: false, tomar_control: false };
  const plazo = esObj(x.plazo) && typeof x.plazo.fecha === "string" && typeof x.plazo.fuente === "string" ? { fecha: x.plazo.fecha, fuente: x.plazo.fuente, plazo_confirmado: x.plazo.plazo_confirmado === true } : null;
  return {
    id: x.id,
    titulo: texto(x.titulo, "Una tarea en el navegador"),
    sitio: texto(x.sitio),
    navegador: NAVEGADORES.find((n) => n === x.navegador) ?? ALIAS_NAVEGADOR[texto(x.navegador)] ?? "helium",
    estado,
    control: CONTROLES.find((c) => c === x.control) ?? "naru",
    paso_actual: paso(x.paso_actual, ahora),
    faseWeb: (Object.keys(FASES) as (keyof typeof FASES)[]).find(k => k === x.fase_web),
    cajitaId: estado === "esperandote" && x.fase_web === "verificacion" ? texto(x.cajita_id) : undefined,
    necesidad: null,
    capacidades: cap,
    cola: typeof x.cola === "number" ? x.cola : null,
    iniciada: ms(x.iniciada, ahora),
    actualizada: ms(x.actualizada, ahora),
    plazo,
    ...(typeof x.motivo === "string" && x.motivo ? { motivo: x.motivo } : {}),
  };
}

function fotograma(x: unknown, base: string, cabeceras: Record<string, string>, ahora: number): Fotograma | null {
  if (!esObj(x) || typeof x.tarea_id !== "string" || typeof x.id !== "string") return null;
  let url: string | null = null;
  if (typeof x.url === "string") {
    // Solo una ruta del propio enlace: nunca una imagen de fuera con la llave puesta.
    if (!x.url.startsWith("/api/tareas/")) return null;
    url = base.replace(/\/+$/, "") + x.url;
  }
  const sensible = x.sensible !== false || url === null;
  return {
    tarea_id: x.tarea_id,
    id: x.id,
    url: sensible ? null : url,
    ancho: numero(x.ancho) || 640,
    alto: numero(x.alto) || 400,
    tomado: ms(x.tomado, ahora),
    sensible,
    cursor: null,
    ...(sensible ? {} : { cabeceras }),
  };
}

export function reducirNavegador(s: EstadoNavReal, e: EventoNav, ahora = Date.now()): EstadoNavReal {
  switch (e.tipo) {
    case "tarea": {
      const t = tarea(e.datos, ahora);
      if (!t) return s;
      const i = s.tareas.findIndex((x) => x.id === t.id);
      const previa = s.tareas[i];
      if (previa && (previa.actualizada > t.actualizada || (["parada", "hecha", "fallida", "no_aprobada"].includes(previa.estado) && previa.estado !== t.estado))) return s;
      const tareas = i >= 0 ? s.tareas.map((x, j) => (j === i ? t : x)) : [...s.tareas, t].slice(-TAREAS_RECORDADAS);
      const vivas = new Set(tareas.map((x) => x.id));
      const pasos = Object.fromEntries(Object.entries(s.pasos).filter(([k]) => vivas.has(k)));
      const fotogramas = Object.fromEntries(Object.entries(s.fotogramas).filter(([k]) => vivas.has(k)));
      if (!admiteFoto(t) || previa?.sitio !== t.sitio || previa?.paso_actual?.n !== t.paso_actual?.n) delete fotogramas[t.id];
      return { tareas, pasos, fotogramas };
    }
    case "paso": {
      const p = paso(e.datos, ahora);
      if (!p) return s;
      const lista = s.pasos[p.tarea_id] ?? [];
      const anterior = lista.find(x => x.n === p.n);
      if (anterior?.resultado && !p.resultado) return s;
      const nueva = [...lista.filter(x => x.n !== p.n), p].sort((a, b) => a.n - b.n).slice(-PASOS_RECORDADOS);
      const tareas = s.tareas.map((t) => (t.id === p.tarea_id && (!t.paso_actual || t.paso_actual.n <= p.n) ? { ...t, paso_actual: p } : t));
      return { ...s, tareas, pasos: { ...s.pasos, [p.tarea_id]: nueva } };
    }
    case "fotograma": {
      const f = fotograma(e.datos, e.base, e.cabeceras, ahora);
      if (!f || !s.tareas.some(t => t.id === f.tarea_id && admiteFoto(t))) return s;
      return { ...s, fotogramas: { ...s.fotogramas, [f.tarea_id]: f } };
    }
    default:
      return s;
  }
}

/**
 * Las tarjetas de las tareas en su sitio del hilo: tras el último elemento con hora anterior al
 * inicio de la tarea, y nunca detrás de «escribiendo».
 */
export function colocarTareas<T>(
  items: readonly T[],
  horaDe: (x: T) => number | null,
  esFinal: (x: T) => boolean,
  tareas: readonly { id: string; iniciada: number }[],
  hacer: (t: { id: string; iniciada: number }) => T,
): T[] {
  const fuera = [...items];
  for (const t of [...tareas].sort((a, b) => a.iniciada - b.iniciada)) {
    let donde = fuera.length;
    while (donde > 0 && esFinal(fuera[donde - 1] as T)) donde--;
    for (let i = donde - 1; i >= 0; i--) {
      const h = horaDe(fuera[i] as T);
      if (h !== null && h > t.iniciada) donde = i;
      else if (h !== null) break;
    }
    fuera.splice(donde, 0, hacer(t));
  }
  return fuera;
}

/** «Hace 12 s» del último fotograma; «En directo» solo con el directo encendido (fase 4). */
export function frescuraReal(f: { tomado: number }, ahora: number, enVivo: boolean): { directo: boolean; texto: string } {
  const edad = Math.max(0, ahora - f.tomado);
  if (enVivo && edad < DIRECTO_MS) return { directo: true, texto: "En directo" };
  const s = Math.round(edad / 1000);
  if (s < 1) return { directo: false, texto: "Ahora mismo" };
  return { directo: false, texto: s < 60 ? `Hace ${s} s` : `Hace ${Math.round(s / 60)} min` };
}
