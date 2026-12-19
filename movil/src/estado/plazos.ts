/**
 * Plazos en modo real (revisión Naru real §1.6 y §2.5). Puro, para probarlo en Node.
 *
 * - Lo vencido no sale, por diseño (La persona, 2026-12-10); lo entregado tampoco.
 * - Secciones: Hoy, Esta semana (hasta el domingo), Más adelante y, si hay, Sin fecha.
 * - La fuente se nombra como la conoce la persona («Atenea», «El Racó»), nunca con su id.
 * - Si el enlace es viejo y no manda los campos nuevos, se sacan de lo que haya; no se inventa.
 *
 * Cómo se clasifica (lo decide el enlace, `plazos()` en `scripts/secre-enlace-t3`):
 * - categoría = de dónde sale: Racó/Atenea → Universidad; Todoist → Tareas; Calendar → Agenda; un correo → Correo.
 * - tipo = qué hay que hacer: entrega, examen, tarea, invitación, esperar respuesta o un plazo escrito en un mensaje.
 * Los chips son las categorías; la asignatura solo filtra dentro de Universidad.
 */
import type { AccionPlazo, CategoriaPlazo, PlazoApi, TipoPlazo } from "../api/tipos";
import type { Ilustracion } from "../ui/ilustraciones";
import { diasEntre, fechaPlazo, leerFecha } from "./adaptar";

const DIA_MS = 86_400_000;
const FUENTES: Record<string, string> = { lazo: "La secre" };

const SIGLA = /^[A-ZÀ-Ý0-9][A-ZÀ-Ý0-9·.\-]{0,11}$/;
const PARENTESIS = /^(.+?)\s*\(([^()]{1,12})\)\s*$/;
const ROMANO = /^(?=[IVX])X{0,3}(?:IX|IV|V?I{0,3})$/;

const esSigla = (s: string) => !s.includes(" ") && SIGLA.test(s);

function cajaNormal(s: string): string {
  return s
    .trim()
    .split(/\s+/)
    .map((p, i) => {
      if (ROMANO.test(p)) return p;
      const baja = p.toLowerCase();
      return i === 0 ? baja.charAt(0).toUpperCase() + baja.slice(1) : baja;
    })
    .join(" ");
}

export type NombreAsignatura = { clave: string; corta: string; nombre: string };

/** Sigla y nombre en caja normal. `clave` agrupa el filtro: la sigla o, sin ella, el nombre. */
export function nombreAsignatura(p: PlazoApi): NombreAsignatura {
  let corta = p.asignatura_corta;
  let nombre = p.asignatura_nombre;
  if (corta === undefined || nombre === undefined) {
    const s = (p.asignatura ?? "").trim();
    const par = PARENTESIS.exec(s);
    if (!s) [corta, nombre] = ["", ""];
    else if (esSigla(s)) [corta, nombre] = [s, ""];
    else if (par?.[1] && par[2] && esSigla(par[2].trim())) [corta, nombre] = [par[2].trim(), cajaNormal(par[1])];
    else [corta, nombre] = ["", cajaNormal(s)];
  }
  return { clave: corta || nombre, corta, nombre };
}

/** «Atenea», «El Racó», «Naru»; vacío si no sabemos decirlo en humano. */
export function nombreFuente(p: PlazoApi): string {
  return p.fuente_nombre || FUENTES[p.origen] || "";
}

function vencido(p: PlazoApi, ahora: Date): boolean {
  if (p.vencido !== undefined) return p.vencido;
  const f = p.fecha ? leerFecha(p.fecha) : null;
  if (!f) return false;
  return f.conHora ? f.d.getTime() < ahora.getTime() : diasEntre(f.d, ahora) < 0;
}

/** Lo que se enseña: ni vencido ni entregado. */
export function filtrarPlazos(plazos: readonly PlazoApi[], ahora: Date): PlazoApi[] {
  return plazos.filter((p) => p.estado_entrega !== "entregada" && !vencido(p, ahora));
}

export type ChipAsignatura = { clave: string; etiqueta: string; cuenta: number };

export function asignaturasDe(plazos: readonly PlazoApi[]): ChipAsignatura[] {
  const cuentas = new Map<string, number>();
  for (const p of plazos) {
    const { clave } = nombreAsignatura(p);
    if (clave) cuentas.set(clave, (cuentas.get(clave) ?? 0) + 1);
  }
  return [...cuentas]
    .sort(([a], [b]) => a.localeCompare(b, "es"))
    .map(([clave, cuenta]) => ({ clave, etiqueta: clave, cuenta }));
}

const CATEGORIAS: { clave: CategoriaPlazo; etiqueta: string }[] = [
  { clave: "universidad", etiqueta: "Universidad" },
  { clave: "tareas", etiqueta: "Tareas" },
  { clave: "agenda", etiqueta: "Agenda" },
  { clave: "correo", etiqueta: "Correo" },
  { clave: "otros", etiqueta: "Otros" },
];

export function categoriaPlazo(p: PlazoApi): CategoriaPlazo {
  if (p.categoria) return p.categoria;
  return p.origen === "raco" || p.origen === "atenea" ? "universidad" : "otros";
}

function tipoPlazo(p: PlazoApi): TipoPlazo {
  if (p.tipo) return p.tipo;
  if (categoriaPlazo(p) === "universidad") return /examen|parcial|final/i.test(p.titulo) ? "examen" : "entrega";
  return p.origen === "lazo" ? "respuesta" : "plazo_escrito";
}

const NOMBRE_TIPO: Record<TipoPlazo, string> = {
  entrega: "Entrega",
  examen: "Examen",
  tarea: "Tarea",
  invitacion: "Invitación",
  respuesta: "Esperas respuesta",
  plazo_escrito: "Plazo",
};

/** «Todo» y cada categoría que tiene algo. `""` es «Todo». */
export function chipsCategorias(plazos: readonly PlazoApi[]): { clave: "" | CategoriaPlazo; etiqueta: string; cuenta: number }[] {
  const fuera: { clave: "" | CategoriaPlazo; etiqueta: string; cuenta: number }[] = [{ clave: "", etiqueta: "Todo", cuenta: plazos.length }];
  for (const c of CATEGORIAS) {
    const n = plazos.filter((p) => categoriaPlazo(p) === c.clave).length;
    if (n) fuera.push({ ...c, cuenta: n });
  }
  return fuera;
}

export type FilaPlazo = {
  id: string;
  titulo: string;
  /** «PROP · El lunes 14 de diciembre a las 9:00» */
  sub: string;
  /** la etiqueta pequeña: «Atenea», «El Racó» */
  fuente: string;
  /** vacía = la fila no abre nada */
  url: string;
  ilus: Ilustracion;
  urgente: boolean;
  /** una línea más si hace falta: horas que quedan, o que espera a la fuente */
  nota: string;
  /** el texto del mensaje del que sale el plazo, entre comillas; vacío si no viene de un mensaje */
  cita: string;
  /** lo que se puede hacer sin entrar (lo decide tu ordenador): abrir, ocultar o, si es tuyo, borrar */
  acciones: AccionPlazo[];
};

export type GruposPlazos = Record<"hoy" | "semana" | "despues" | "sinFecha", FilaPlazo[]>;

function ilus(p: PlazoApi): Ilustracion {
  switch (tipoPlazo(p)) {
    case "examen":
      return "examen";
    case "tarea":
      return "nota";
    case "invitacion":
      return "agenda";
    case "respuesta":
      return "mensajes";
    case "plazo_escrito":
      return categoriaPlazo(p) === "correo" ? "correo" : "reloj-arena";
    default:
      return /lab|pr[aà]ctica/i.test(p.titulo) ? "laboratorio" : "entrega";
  }
}

function fila(p: PlazoApi, ahora: Date): FilaPlazo {
  const asig = nombreAsignatura(p);
  const fuente = nombreFuente(p);
  const f = p.plazo_confirmado && p.fecha ? leerFecha(p.fecha) : null;
  const cuando = f && p.fecha ? fechaPlazo(p.fecha, ahora) : null;
  const tipo = tipoPlazo(p);
  const uni = categoriaPlazo(p) === "universidad";
  const etiqueta = uni && tipo === "entrega" ? null : NOMBRE_TIPO[tipo];
  const sub = [asig.corta || asig.nombre, etiqueta, cuando ?? "Sin fecha confirmada"].filter(Boolean).join(" · ");
  const ms = f?.conHora ? f.d.getTime() - ahora.getTime() : Infinity;
  const urgente = ms < DIA_MS;
  let nota = "";
  if (p.estado_entrega === "declarada") nota = `La marcaste como entregada. Espero a que ${fuente || "la fuente"} lo confirme.`;
  else if (urgente) nota = ms < 3600_000 ? "Queda menos de 1 h" : `Quedan ${Math.floor(ms / 3600_000)} h`;
  const cita = p.cita?.trim() ? `«${p.cita.trim()}»` : "";
  const acciones: AccionPlazo[] = p.acciones ?? (p.url ? ["abrir"] : []);
  return { id: p.id, titulo: p.titulo || `${NOMBRE_TIPO[tipo]} sin título`, sub, fuente, url: p.url, ilus: ilus(p), urgente, nota, cita, acciones };
}

/** «Ver ocultos»: lo que la persona ocultó, por fecha (los sin fecha, al final), para volver a mostrarlo. */
export function filasOcultas(plazos: readonly PlazoApi[], ahora: Date): FilaPlazo[] {
  const clave = (p: PlazoApi) => (p.fecha ? leerFecha(p.fecha)?.d.getTime() ?? Infinity : Infinity);
  return [...plazos].sort((a, b) => clave(a) - clave(b)).map((p) => fila(p, ahora));
}

/** Domingo = fin de la semana. */
const diasHastaDomingo = (d: Date) => (7 - d.getDay()) % 7;

export function agruparPlazos(plazos: readonly PlazoApi[], ahora: Date, asignatura: string | null, categoria: CategoriaPlazo | null = null): GruposPlazos {
  const g: GruposPlazos = { hoy: [], semana: [], despues: [], sinFecha: [] };
  const orden = filtrarPlazos(plazos, ahora)
    .filter((p) => !categoria || categoriaPlazo(p) === categoria)
    .filter((p) => !asignatura || nombreAsignatura(p).clave === asignatura)
    .sort((a, b) => (a.fecha ?? "￿").localeCompare(b.fecha ?? "￿"));
  for (const p of orden) {
    const f = p.plazo_confirmado && p.fecha ? leerFecha(p.fecha) : null;
    const n = f ? diasEntre(f.d, ahora) : null;
    const dest = n === null ? g.sinFecha : n === 0 ? g.hoy : n <= diasHastaDomingo(ahora) ? g.semana : g.despues;
    dest.push(fila(p, ahora));
  }
  return g;
}
