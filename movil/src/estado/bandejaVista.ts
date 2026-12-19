/**
 * Bandeja v3, dirección B «Primero lo importante» (maqueta `docs/lasecre/maquetas/bandeja-v3.html`,
 * aprobada el martes 15 de diciembre de 2026). Puro, para probarlo en Node.
 *
 * - La secre decide qué es importante (`importante`, `pide_respuesta`, `vigilando`, `vence`); la
 *   app no tiene reglas de urgencia propias. Con un enlace viejo sin esos campos, lo urgente cuenta
 *   como importante.
 * - «Para ti»: una tarjeta por asunto. «El resto»: un grupo con margen. «Por tema»: un bloque por
 *   tema con tres filas y «Ver más».
 * - Pastillas: Sin leer · Piden respuesta · Hoy · los temas con más cosas · Vigilando, más las que
 *   guardas tú. La app no nombra instituciones: los temas y los orígenes de los módulos llegan
 *   en los datos.
 */
import type { AvisoApi } from "../api/tipos";
import { diasEntre, horaCorta, leerFecha, textoPlano } from "./adaptar";

/** Los del núcleo; lo que ponga un módulo es `otro` (con su nombre en `origenNombre`). */
export type Origen = "correo" | "mensajes" | "calendario" | "sistema" | "otro";

export const NOMBRE_ORIGEN: Record<Origen, string> = {
  correo: "Correo",
  mensajes: "Mensajes",
  calendario: "Calendario",
  sistema: "Tu ordenador",
  otro: "Otros",
};

/**
 * La clave de un origen en los filtros: la del núcleo o `otro:<nombre>` para lo de un módulo, así
 * cada módulo tiene su pastilla sin que la app sepa cuáles hay.
 */
export type ClaveOrigen = string;
export const claveOrigen = (e: Pick<Elemento, "origen" | "origenNombre">): ClaveOrigen => (e.origen === "otro" && e.origenNombre ? `otro:${e.origenNombre}` : e.origen);
export const nombreClaveOrigen = (k: ClaveOrigen): string => (k.startsWith("otro:") ? k.slice(5) : (NOMBRE_ORIGEN[k as Origen] ?? k));

/** Lo que pinta la Bandeja de un aviso: la forma de la caja, ya leída una vez. */
export type Elemento = {
  id: string;
  origen: Origen;
  /** cómo se llama el origen: el del núcleo, el nombre de la fuente o lo que mande el módulo */
  origenNombre: string;
  /** quién lo manda o de dónde viene («Laura Sanz», «Racó») */
  quien: string;
  asunto: string;
  /** la línea de apoyo: resumen o lo que hizo la secre */
  detalle: string;
  cuando: Date | null;
  leido: boolean;
  pideRespuesta: boolean;
  vigilando: boolean;
  tema: string | null;
  importante: boolean;
  urgente: boolean;
  /** «Vence hoy · Atenea», «Pide respuesta · Marta Vidal», «Vigilando» */
  motivo: string;
  vence: Date | null;
  resuelto: boolean;
  aviso: AvisoApi;
};

/** Sin tildes ni mayúsculas, con los espacios juntos. */
export const plano = (s: string) =>
  s
    .normalize("NFKD")
    .replace(/[̀-ͯ]/g, "")
    .toLowerCase()
    .replace(/\s+/g, " ")
    .trim();

const ORIGENES: [RegExp, Origen][] = [
  [/calend|agenda/, "calendario"],
  [/whatsapp|telegram|mensaje|imessage|sms/, "mensajes"],
  [/correo|gmail|mail|outlook/, "correo"],
  [/^(caja|ci|t3|sistema)$/, "sistema"],
];

const casaOrigen = (texto: string): Origen | null => {
  const p = plano(texto);
  if (!p) return null;
  for (const [re, o] of ORIGENES) if (re.test(p)) return o;
  return null;
};

/**
 * De dónde viene. `origen` es abierto (lo pone el núcleo o un módulo): si viene y no lo
 * conozco, es `otro`, sin adivinarlo por el grupo. Sin `origen` (un ordenador viejo), se
 * deduce del nombre de la fuente o del grupo.
 */
export function origenAviso(a: AvisoApi): Origen {
  if (typeof a.origen === "string" && a.origen.trim()) return casaOrigen(a.origen) ?? "otro";
  const fuente = a.fuente && typeof a.fuente === "object" ? String((a.fuente as { nombre?: string }).nombre ?? "") : "";
  return casaOrigen(fuente) ?? casaOrigen(a.grupo ?? "") ?? "otro";
}

/** El nombre que se enseña del origen: el del núcleo, el de la fuente o lo que mande el módulo («Notion»). */
export function nombreDeOrigen(a: AvisoApi, origen: Origen): string {
  if (origen !== "otro") return NOMBRE_ORIGEN[origen];
  const fuente = a.fuente && typeof a.fuente === "object" ? String((a.fuente as { nombre?: string }).nombre ?? "").trim() : "";
  if (fuente) return fuente;
  const crudo = (a.origen ?? "").trim().split(/[/:]/).pop() ?? "";
  return crudo ? crudo.charAt(0).toUpperCase() + crudo.slice(1) : "";
}

const esUrgente = (a: AvisoApi) => a.urgencia === "alta" || a.urgencia === "critica";

/**
 * Dónde va la fecha de una fila: la hora o «Ayer» caben al lado del título; una
 * fecha entera («El sábado 12 de diciembre») se comería el título, así que baja
 * a su propia línea.
 */
export function fechaFila(d: Date | null, ahora: Date): { lado: string; debajo: string } {
  if (!d) return { lado: "", debajo: "" };
  const texto = horaCorta(d.toISOString(), ahora);
  return texto.length <= 5 ? { lado: texto, debajo: "" } : { lado: "", debajo: texto };
}

/** «Vence hoy», «Vence mañana», «Vence el jueves». `null` si ya pasó o no hay fecha. */
export function textoVence(vence: Date | null, ahora: Date): string | null {
  if (!vence) return null;
  const n = diasEntre(vence, ahora);
  if (n < 0) return "Venció";
  if (n === 0) return "Vence hoy";
  if (n === 1) return "Vence mañana";
  if (n < 7) return `Vence el ${["domingo", "lunes", "martes", "miércoles", "jueves", "viernes", "sábado"][vence.getDay()]}`;
  return null;
}

export function elementoDeAviso(a: AvisoApi, ahora: Date): Elemento {
  const origen = origenAviso(a);
  // una fecha sin fuente no se pinta (AGENTS.md): sin `vence_fuente`, como si no hubiera
  const fuenteVence = (a.vence_fuente ?? "").trim();
  const vence = a.vence && fuenteVence ? (leerFecha(a.vence)?.d ?? null) : null;
  const pideRespuesta = !!a.pide_respuesta;
  const vigilando = !!a.vigilando;
  const urgente = esUrgente(a);
  const importante = a.importante ?? (urgente || pideRespuesta || vigilando);
  const origenNombre = nombreDeOrigen(a, origen);
  const quien = textoPlano(a.de || "") || origenNombre || NOMBRE_ORIGEN.otro;
  const venceTxt = textoVence(vence, ahora);
  const conFuente = venceTxt ? [venceTxt, fuenteVence, a.plazo_confirmado === true ? "" : "sin confirmar"].filter(Boolean).join(" · ") : "";
  const motivo =
    a.motivo || (conFuente ? conFuente : pideRespuesta ? `Pide respuesta · ${quien}` : vigilando ? "Vigilando" : urgente ? "Urgente" : "");
  return {
    id: a.id,
    origen,
    origenNombre,
    quien,
    asunto: textoPlano(a.titulo_completo || a.titulo) || "Sin título",
    detalle: textoPlano(a.resumen),
    cuando: leerFecha(a.ultima)?.d ?? null,
    // un enlace viejo no sabe qué has leído: no se marca nada como nuevo
    leido: a.leido !== false,
    pideRespuesta,
    vigilando,
    tema: a.tema?.trim() || null,
    importante,
    urgente,
    motivo,
    vence,
    resuelto: a.resuelto,
    aviso: a,
  };
}

/* ---------- pastillas y filtros ---------- */

export type Estado = "sin_leer" | "piden_respuesta" | "vigilando" | "hecho";
export type Cuando = "hoy" | "semana" | "mes";

/** Lo elegido en la hoja de filtros. Dentro de una sección basta una; entre secciones, todas. */
export type Seleccion = { origenes: ClaveOrigen[]; temas: string[]; estados: Estado[]; cuando: Cuando[] };
export const SIN_FILTRO: Seleccion = { origenes: [], temas: [], estados: [], cuando: [] };

export type Pastilla = { id: string; nombre: string; sel: Seleccion; propia?: boolean };

export const NOMBRE_ESTADO: Record<Estado, string> = { sin_leer: "Sin leer", piden_respuesta: "Piden respuesta", vigilando: "Vigilando", hecho: "Hecho" };
export const NOMBRE_CUANDO: Record<Cuando, string> = { hoy: "Hoy", semana: "Esta semana", mes: "Este mes" };

/** Las de siempre, en el orden de la maqueta. Entre «Hoy» y «Vigilando» van los temas (ver `pastillasVisibles`). */
export const PASTILLAS_FIJAS: Pastilla[] = [
  { id: "sin_leer", nombre: "Sin leer", sel: { ...SIN_FILTRO, estados: ["sin_leer"] } },
  { id: "piden_respuesta", nombre: "Piden respuesta", sel: { ...SIN_FILTRO, estados: ["piden_respuesta"] } },
  { id: "hoy", nombre: "Hoy", sel: { ...SIN_FILTRO, cuando: ["hoy"] } },
  { id: "vigilando", nombre: "Vigilando", sel: { ...SIN_FILTRO, estados: ["vigilando"] } },
];

/** Cuántos temas salen como pastilla: los que más cosas abiertas tienen. */
export const TEMAS_EN_PASTILLA = 2;

/** Lunes = 0. */
const diaSemana = (d: Date) => (d.getDay() + 6) % 7;

function casaCuando(e: Elemento, c: Cuando, ahora: Date): boolean {
  if (!e.cuando) return false;
  const n = diasEntre(e.cuando, ahora);
  if (n > 0) return false;
  if (c === "hoy") return n === 0;
  if (c === "semana") return -n <= diaSemana(ahora);
  return e.cuando.getMonth() === ahora.getMonth() && e.cuando.getFullYear() === ahora.getFullYear();
}

function casaEstado(e: Elemento, s: Estado): boolean {
  if (s === "hecho") return e.resuelto;
  if (e.resuelto) return false;
  if (s === "sin_leer") return !e.leido;
  if (s === "piden_respuesta") return e.pideRespuesta;
  return e.vigilando;
}

/** El tema de un elemento para filtrar: el que le pone la secre; la app no adivina ninguno. */
export function temaDe(e: Elemento): string | null {
  return e.tema;
}

type Seccion = keyof Seleccion;

function casaSeccion(e: Elemento, sel: Seleccion, s: Seccion, ahora: Date): boolean {
  if (s === "origenes") return !sel.origenes.length || sel.origenes.includes(claveOrigen(e));
  if (s === "temas") {
    const t = temaDe(e);
    return !sel.temas.length || (t !== null && sel.temas.some((x) => plano(x) === plano(t)));
  }
  if (s === "estados") return sel.estados.length ? sel.estados.some((x) => casaEstado(e, x)) : !e.resuelto;
  return !sel.cuando.length || sel.cuando.some((c) => casaCuando(e, c, ahora));
}

const SECCIONES: Seccion[] = ["origenes", "temas", "estados", "cuando"];

/** Lo resuelto solo sale si se pide «Hecho». */
export function casaSeleccion(e: Elemento, sel: Seleccion, ahora: Date, salvo?: Seccion): boolean {
  return SECCIONES.every((s) => s === salvo || casaSeccion(e, sel, s, ahora));
}

export function filtrar(es: readonly Elemento[], sel: Seleccion, ahora: Date): Elemento[] {
  return es.filter((e) => casaSeleccion(e, sel, ahora));
}

export const vacia = (sel: Seleccion) => SECCIONES.every((s) => sel[s].length === 0);

export function mismaSeleccion(a: Seleccion, b: Seleccion): boolean {
  const igual = (x: readonly string[], y: readonly string[]) => x.length === y.length && x.every((v) => y.includes(v));
  return SECCIONES.every((s) => igual(a[s], b[s]));
}

export type ChipPastilla = { id: string; nombre: string; cuenta: number; propia: boolean; sel: Seleccion };

/** Las pastillas de tema: los temas que pone la secre con más cosas abiertas, sin «Otros». */
export function pastillasDeTema(es: readonly Elemento[], ahora: Date): Pastilla[] {
  const cuenta = new Map<string, number>();
  for (const e of filtrar(es, SIN_FILTRO, ahora)) {
    const t = temaDe(e);
    if (t && plano(t) !== "otros") cuenta.set(t, (cuenta.get(t) ?? 0) + 1);
  }
  return [...cuenta.entries()]
    .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0], "es"))
    .slice(0, TEMAS_EN_PASTILLA)
    .map(([t]) => ({ id: `tema:${plano(t)}`, nombre: t, sel: { ...SIN_FILTRO, temas: [t] } }));
}

/** Las pastillas que se ven: las fijas con algo (Sin leer y Piden respuesta siempre), los temas y las tuyas. */
export function pastillasVisibles(es: readonly Elemento[], propias: readonly Pastilla[], ahora: Date): ChipPastilla[] {
  const fuera: ChipPastilla[] = [];
  const [sinLeer, piden, hoy, vigilando] = PASTILLAS_FIJAS;
  for (const p of [sinLeer!, piden!, hoy!, ...pastillasDeTema(es, ahora), vigilando!, ...propias]) {
    const cuenta = filtrar(es, p.sel, ahora).length;
    const siempre = p.id === "sin_leer" || p.id === "piden_respuesta" || !!p.propia;
    if (cuenta || siempre) fuera.push({ id: p.id, nombre: p.nombre, cuenta, propia: !!p.propia, sel: p.sel });
  }
  return fuera;
}

export type OpcionHoja<K extends string> = { clave: K; nombre: string; cuenta: number; on: boolean };
export type HojaFiltros = {
  origenes: OpcionHoja<ClaveOrigen>[];
  temas: OpcionHoja<string>[];
  estados: OpcionHoja<Estado>[];
  cuando: OpcionHoja<Cuando>[];
  total: number;
  resumen: string;
};

function alternar<T>(xs: readonly T[], x: T): T[] {
  return xs.includes(x) ? xs.filter((y) => y !== x) : [...xs, x];
}

export function alternarEn<S extends Seccion>(sel: Seleccion, s: S, valor: Seleccion[S][number]): Seleccion {
  return { ...sel, [s]: alternar(sel[s] as readonly string[], valor as string) };
}

/**
 * La hoja de filtros. Cada pastilla dice cuántas coinciden si la eliges, con lo que ya está elegido
 * en las otras secciones (dentro de la suya, basta una).
 */
export function hojaFiltros(es: readonly Elemento[], sel: Seleccion, ahora: Date): HojaFiltros {
  const cuenta = (s: Seccion, casa: (e: Elemento) => boolean) => es.filter((e) => casaSeleccion(e, sel, ahora, s) && casa(e)).length;
  // los del núcleo en su orden; los de los módulos detrás, por nombre. Como en Tema y Estado, una
  // opción que existe pero no casa con lo demás se queda (apagada, a 0)
  const nucleo: string[] = (Object.keys(NOMBRE_ORIGEN) as Origen[]).filter((o) => o !== "otro");
  const claves = new Set(es.map(claveOrigen));
  for (const k of sel.origenes) claves.add(k);
  const orden = [...nucleo.filter((o) => claves.has(o)), ...[...claves].filter((k) => !nucleo.includes(k)).sort((a, b) => nombreClaveOrigen(a).localeCompare(nombreClaveOrigen(b), "es"))];
  const origenes = orden.map((k) => ({ clave: k, nombre: nombreClaveOrigen(k), cuenta: cuenta("origenes", (e) => claveOrigen(e) === k), on: sel.origenes.includes(k) }));
  const nombresTema = [...new Set(es.map(temaDe).filter((t): t is string => !!t))];
  const temas = nombresTema
    .map((t) => ({ clave: t, nombre: t, cuenta: cuenta("temas", (e) => temaDe(e) !== null && plano(temaDe(e)!) === plano(t)), on: sel.temas.some((x) => plano(x) === plano(t)) }))
    .sort((a, b) => b.cuenta - a.cuenta || a.nombre.localeCompare(b.nombre, "es"));
  const estados = (Object.keys(NOMBRE_ESTADO) as Estado[]).map((s) => ({
    clave: s,
    nombre: NOMBRE_ESTADO[s],
    cuenta: cuenta("estados", (e) => casaEstado(e, s)),
    on: sel.estados.includes(s),
  }));
  const cuando = (Object.keys(NOMBRE_CUANDO) as Cuando[]).map((c) => ({
    clave: c,
    nombre: NOMBRE_CUANDO[c],
    cuenta: cuenta("cuando", (e) => casaCuando(e, c, ahora)),
    on: sel.cuando.includes(c),
  }));
  const total = filtrar(es, sel, ahora).length;
  return { origenes, temas, estados, cuando, total, resumen: resumenSeleccion(sel, total) };
}

const minus = (s: string) => s.charAt(0).toLowerCase() + s.slice(1);

function unir(xs: readonly string[], y = "o"): string {
  if (xs.length <= 1) return xs.join("");
  return `${xs.slice(0, -1).join(", ")} ${y} ${xs[xs.length - 1]}`;
}

/** «Coinciden 3: sin leer, de Correo o Mensajes, del tema Trabajo.» */
export function resumenSeleccion(sel: Seleccion, total: number): string {
  if (vacia(sel)) return `Sin filtros: ${total === 1 ? "1 abierta" : `${total} abiertas`}.`;
  const partes = [
    sel.estados.length ? unir(sel.estados.map((s) => minus(NOMBRE_ESTADO[s]))) : "",
    sel.origenes.length ? `de ${unir(sel.origenes.map(nombreClaveOrigen))}` : "",
    sel.temas.length ? `del tema ${unir(sel.temas)}` : "",
    sel.cuando.length ? unir(sel.cuando.map((c) => minus(NOMBRE_CUANDO[c]))) : "",
  ].filter(Boolean);
  const cuantas = total === 0 ? "No coincide ninguna" : total === 1 ? "Coincide 1" : `Coinciden ${total}`;
  return `${cuantas}: ${partes.join(", ")}.`;
}

/** El nombre que se propone al guardar la selección como pastilla: «Trabajo sin leer». */
export function nombrePastilla(sel: Seleccion): string {
  const partes = [
    ...sel.temas,
    ...sel.origenes.map(nombreClaveOrigen),
    ...sel.estados.map((s, i) => (i === 0 && (sel.temas.length || sel.origenes.length) ? minus(NOMBRE_ESTADO[s]) : NOMBRE_ESTADO[s])),
    ...sel.cuando.map((c) => minus(NOMBRE_CUANDO[c])),
  ];
  const n = partes.join(" ").trim();
  return n ? n.charAt(0).toUpperCase() + n.slice(1) : "Mi pastilla";
}

export function nuevaPastilla(sel: Seleccion, existentes: readonly Pastilla[], azar: () => number = Math.random): Pastilla {
  const ids = new Set(existentes.map((p) => p.id));
  let id = "";
  do id = `p_${Math.floor(azar() * 0xffffff).toString(16).padStart(6, "0")}`;
  while (ids.has(id));
  return { id, nombre: nombrePastilla(sel), sel, propia: true };
}

export const CLAVE_PASTILLAS = "lasecre.bandeja.pastillas.v1";

const ORIGEN_OK = new Set(Object.keys(NOMBRE_ORIGEN));
const ESTADO_OK = new Set(Object.keys(NOMBRE_ESTADO));
const CUANDO_OK = new Set(Object.keys(NOMBRE_CUANDO));

/** Lo guardado en el teléfono, tolerante con lo roto o lo de otra versión. */
export function leerPastillas(crudo: string | null): Pastilla[] {
  let d: unknown;
  try {
    d = crudo ? JSON.parse(crudo) : [];
  } catch {
    return [];
  }
  if (!Array.isArray(d)) return [];
  const textos = (x: unknown, ok?: Set<string>) => (Array.isArray(x) ? x.filter((y): y is string => typeof y === "string" && (!ok || ok.has(y))) : []);
  return d
    .filter((p): p is { id: string; nombre: string; sel: Record<string, unknown> } => !!p && typeof p.id === "string" && typeof p.nombre === "string" && !!p.sel)
    .map((p) => ({
      id: p.id,
      nombre: p.nombre,
      propia: true,
      sel: {
        origenes: textos(p.sel.origenes, ORIGEN_OK) as Origen[],
        temas: textos(p.sel.temas),
        estados: textos(p.sel.estados, ESTADO_OK) as Estado[],
        cuando: textos(p.sel.cuando, CUANDO_OK) as Cuando[],
      },
    }));
}

/* ---------- vista «Importancia» ---------- */

const ms = (d: Date | null) => d?.getTime() ?? 0;

/** Lo que vence antes y lo urgente arriba; después lo que pide respuesta; después lo vigilado. */
function pesoParaTi(e: Elemento): number {
  if (e.vence || e.urgente) return 0;
  if (e.pideRespuesta) return 1;
  if (e.vigilando) return 3;
  return 2;
}

export type VistaImportancia = { paraTi: Elemento[]; resto: Elemento[]; subtitulo: string; restoSinLeer: number };

/** `conHechos`: con el filtro «Hecho», lo resuelto también sale (en «El resto», nunca en «Para ti»). */
export function vistaImportancia(es: readonly Elemento[], ahora: Date, conHechos = false): VistaImportancia {
  const abiertos = conHechos ? [...es] : es.filter((e) => !e.resuelto);
  const paraTi = abiertos
    .filter((e) => e.importante && !e.resuelto)
    .sort((a, b) => pesoParaTi(a) - pesoParaTi(b) || (a.vence && b.vence ? ms(a.vence) - ms(b.vence) : 0) || ms(b.cuando) - ms(a.cuando));
  const resto = abiertos.filter((e) => !e.importante || e.resuelto).sort((a, b) => ms(b.cuando) - ms(a.cuando));
  return { paraTi, resto, subtitulo: subtituloParaTi(paraTi, abiertos.length, ahora), restoSinLeer: resto.filter((e) => !e.leido).length };
}

/** «4 de 14. Una entrega cierra hoy.» */
export function subtituloParaTi(paraTi: readonly Elemento[], total: number, ahora: Date): string {
  if (!total) return "Estás al día.";
  if (!paraTi.length) return "Nada importante ahora mismo.";
  const hoy = paraTi.filter((e) => e.vence && diasEntre(e.vence, ahora) === 0).length;
  const piden = paraTi.filter((e) => e.pideRespuesta).length;
  const extra = hoy
    ? hoy === 1
      ? "Una entrega cierra hoy."
      : `${hoy} entregas cierran hoy.`
    : piden
      ? piden === 1
        ? "Una pide respuesta."
        : `${piden} piden respuesta.`
      : "";
  return `${paraTi.length} de ${total}.${extra ? ` ${extra}` : ""}`;
}

/* ---------- vista «Por tema» ---------- */

export const FILAS_TEMA = 3;
export type BloqueTema = { tema: string; meta: string; caliente: boolean; filas: Elemento[]; mas: number };

/** Un bloque por tema con novedades. Lo que no tiene tema va a «Otros», al final. */
export function vistaTemas(es: readonly Elemento[], ahora: Date, abiertos: ReadonlySet<string> = new Set(), conHechos = false): BloqueTema[] {
  const grupos = new Map<string, Elemento[]>();
  for (const e of es) {
    if (e.resuelto && !conHechos) continue;
    const t = temaDe(e) ?? "Otros";
    grupos.set(t, [...(grupos.get(t) ?? []), e]);
  }
  const bloques = [...grupos.entries()].map(([tema, xs]) => {
    const orden = [...xs].sort((a, b) => Number(a.leido) - Number(b.leido) || pesoParaTi(a) - pesoParaTi(b) || ms(b.cuando) - ms(a.cuando));
    const hoy = xs.some((e) => e.vence && diasEntre(e.vence, ahora) === 0);
    const piden = xs.filter((e) => e.pideRespuesta).length;
    const meta = hoy ? "Vence hoy" : piden ? (piden === 1 ? "1 pide respuesta" : `${piden} piden respuesta`) : "";
    const ver = abiertos.has(tema) ? orden.length : FILAS_TEMA;
    return { tema, meta, caliente: hoy, filas: orden.slice(0, ver), mas: Math.max(0, orden.length - ver), reciente: Math.max(...xs.map((e) => ms(e.cuando))) };
  });
  bloques.sort((a, b) => Number(b.caliente) - Number(a.caliente) || Number(a.tema === "Otros") - Number(b.tema === "Otros") || b.reciente - a.reciente);
  return bloques.map(({ reciente: _r, ...b }) => b);
}

export function subtituloTemas(bloques: readonly BloqueTema[], filtrando = false): string {
  const n = bloques.filter((b) => b.tema !== "Otros").length;
  if (!n) return filtrando ? "Nada con este filtro." : "Aún no hay temas. La secre los crea al leer.";
  const cuantos = `${n === 1 ? "1 tema" : `${n} temas`} con novedades.`;
  return filtrando ? cuantos : `${cuantos} Para renombrarlos, díselo a la secre.`;
}
