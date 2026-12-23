/**
 * Bandeja v4 (martes 22 de diciembre de 2026). Puro, para probarlo en Node.
 *
 * - «Te toca»: solo lo que espera algo de ti y sigue vivo. Lo vencido, lo urgente de hace días y lo
 *   que está esperando a otro no salen ahí.
 * - Lo demás, por días. Lo que se repite de un mismo sitio (tu ordenador, un proyecto, los correos
 *   que esperan contestación) ocupa una sola fila, un montón que se abre aparte.
 * - Con un filtro puesto, la lista es plana: lo que coincide, por días.
 * - Qué es importante y qué pide respuesta lo decide la secre (`importante`, `pide_respuesta`,
 *   `vigilando`, `vence`). La app no nombra instituciones: los orígenes de los módulos llegan en los datos.
 */
import type { AvisoApi } from "../api/tipos";
import { diasEntre, fechaLarga, hora, leerFecha, textoPlano } from "./adaptar";
import { marcaDe, type Marca } from "./conexiones";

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
  /** por qué te toca: «Vence hoy a las 23:59 · Campus virtual». Lo que solo pide respuesta no lleva nada: ya está en «Te toca» */
  motivo: string;
  vence: Date | null;
  /** avisaba de un plazo que ya pasó: no se enseña, pero se puede buscar */
  caducado: boolean;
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

const mayus = (t: string) => t.charAt(0).toUpperCase() + t.slice(1);
const DOMINIO = /^[\w-]+(\.[\w-]+)+$/;

/**
 * El nombre que se enseña del origen: el del núcleo, el de la fuente («Campus virtual») o el del
 * grupo («Proyectos»). Un dominio suelto o el nombre del correo no dicen de dónde viene.
 */
export function nombreDeOrigen(a: AvisoApi, origen: Origen): string {
  if (origen !== "otro") return NOMBRE_ORIGEN[origen];
  const fuente = a.fuente && typeof a.fuente === "object" ? String((a.fuente as { nombre?: string }).nombre ?? "").trim() : "";
  if (fuente && !DOMINIO.test(fuente) && !casaOrigen(fuente)) return mayus(fuente);
  if (a.grupo_nombre?.trim()) return a.grupo_nombre.trim();
  return mayus((a.origen ?? "").trim().split(/[/:]/).pop() ?? "");
}

const SIN_NOMBRE = /no[-_. ]?reply|no respon|notification/i;

/** Quién lo manda, sin la dirección: «Laura Sanz». Un «no-reply» se llama como su dominio. */
export function nombreDeRemitente(de: string): string {
  const correo = /<?([^\s<>"]+)@([^\s<>"]+)>?\s*$/.exec(de);
  const nombre = textoPlano(de.replace(/<[^>]*>?\s*$/, "")).replace(/^["']+|["']+$/g, "").trim();
  if (nombre && !nombre.includes("@") && !SIN_NOMBRE.test(nombre)) return nombre;
  if (!correo) return nombre;
  return SIN_NOMBRE.test(correo[1]!) || SIN_NOMBRE.test(nombre) ? correo[2]! : correo[1]!;
}

const esUrgente = (a: AvisoApi) => a.urgencia === "alta" || a.urgencia === "critica";

const DIAS = ["domingo", "lunes", "martes", "miércoles", "jueves", "viernes", "sábado"];

/** La fecha al lado del nombre: «9:34» hoy, «Ayer», «Viernes» esta semana y «12 de diciembre» antes. `bajoSuDia`: en la lista, debajo de «Ayer», la hora. */
export function fechaFila(d: Date | null, ahora: Date, bajoSuDia = false): string {
  if (!d) return "";
  const n = diasEntre(d, ahora);
  if (n === 0 || (n === -1 && bajoSuDia)) return hora(d);
  if (n === -1) return "Ayer";
  if (n < 0 && n > -7) return mayus(DIAS[d.getDay()]!);
  return fechaLarga(d, ahora).replace(/^\S+ /, "");
}

/** «Vence hoy a las 23:59», «Vence mañana», «Vence el jueves», «Vence el lunes 11 de enero». */
export function textoVence(vence: Date | null, ahora: Date): string | null {
  if (!vence) return null;
  const n = diasEntre(vence, ahora);
  if (vence < ahora) return n === 0 ? "Ha vencido hoy" : n === -1 ? "Venció ayer" : `Venció el ${fechaLarga(vence, ahora)}`;
  if (n === 0) return `Vence hoy a las ${hora(vence)}`;
  if (n === 1) return `Vence mañana a las ${hora(vence)}`;
  if (n < 7) return `Vence el ${DIAS[vence.getDay()]}`;
  return `Vence el ${fechaLarga(vence, ahora)}`;
}

/** «Laura Sanz te pide…» o «Laura Sanz: la memoria», con el nombre ya encima, se queda en «Te pide…» y «La memoria». */
export function sinElNombre(asunto: string, quien: string): string {
  for (const n of [quien, quien.split(" ")[0] ?? ""]) {
    if (n.length < 3 || plano(asunto.slice(0, n.length)) !== plano(n)) continue;
    const resto = asunto.slice(n.length);
    // detrás tiene que venir «:» o un verbo: «Google Calendar» no es Google haciendo algo
    if (/^:\s*\S/.test(resto) || /^ \p{Ll}/u.test(resto)) return mayus(resto.replace(/^:?\s*/, ""));
  }
  return asunto;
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
  const quien = nombreDeRemitente(a.de || "") || (origen === "sistema" && a.grupo !== "caja" ? a.grupo_nombre : "") || origenNombre || NOMBRE_ORIGEN.otro;
  const venceTxt = textoVence(vence, ahora);
  const motivo = venceTxt
    ? [venceTxt, mayus(fuenteVence), a.plazo_confirmado === true ? "" : "Sin confirmar"].filter(Boolean).join(" · ")
    : a.motivo && !urgente && !pideRespuesta
      ? a.motivo
      : "";
  return {
    id: a.id,
    origen,
    origenNombre,
    quien,
    asunto: sinElNombre(textoPlano(a.asunto || a.titulo_completo || a.titulo), quien) || "Sin título",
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
    caducado: !!vence && vence < ahora && a.cierre === "info",
    resuelto: a.resuelto,
    aviso: a,
  };
}

const BUZON_DE_MARCA = /no.?reply|notif|news|team|hello|info|support|alert|update/i;

/** Lo que va a la izquierda: el logo si es una marca conocida, la inicial si es alguien, y una ilustración para lo demás. */
export function marcaDeElemento(e: Elemento): Marca {
  const fuente = e.aviso.fuente && typeof e.aviso.fuente === "object" ? plano(String((e.aviso.fuente as { nombre?: string }).nombre ?? "")) : "";
  if (e.origen === "sistema") return fuente === "github" ? marcaDe("github", "GitHub") : { tipo: "ilus", n: e.aviso.grupo === "t3" ? "portatil" : "servidor" };
  if (e.aviso.productor === "lazos" || e.vigilando) return { tipo: "ilus", n: "reloj-arena" };
  if (e.origen === "correo" || e.origen === "mensajes") {
    const [, buzon = "", dominio = ""] = /([^\s<>"]*)@([^\s<>"]+)/.exec(e.aviso.de ?? "") ?? [];
    const nombre = plano(e.quien.replace(/\(.*\)/, ""));
    const casa = dominio.toLowerCase().split(".").at(-2) ?? "";
    // el logo es de la marca cuando escribe la marca, no una persona con correo de esa casa
    const esLaMarca = casa.length > 2 && (nombre.includes(casa) || BUZON_DE_MARCA.test(buzon));
    for (const slug of [esLaMarca ? casa : "", nombre]) {
      const m = slug ? marcaDe(slug, e.quien) : null;
      if (m?.tipo === "logo") return m;
    }
    return marcaDe("", e.quien);
  }
  if (e.origen === "calendario") return { tipo: "ilus", n: "agenda" };
  if (e.vence) return { tipo: "ilus", n: "entrega" };
  return { tipo: "ilus", n: e.aviso.grupo === "agenda" ? "agenda" : e.origenNombre === "Proyectos" ? "grupo" : "bustia" };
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
  return es.filter((e) => !e.caducado && casaSeleccion(e, sel, ahora));
}

export const vacia = (sel: Seleccion) => SECCIONES.every((s) => sel[s].length === 0);

export function mismaSeleccion(a: Seleccion, b: Seleccion): boolean {
  const igual = (x: readonly string[], y: readonly string[]) => x.length === y.length && x.every((v) => y.includes(v));
  return SECCIONES.every((s) => igual(a[s], b[s]));
}

export type ChipPastilla = { id: string; nombre: string; propia: boolean; sel: Seleccion };

/** Los del núcleo en su orden y los de los módulos detrás, por nombre: así no bailan al archivar. */
function ordenOrigenes(claves: Iterable<ClaveOrigen>): ClaveOrigen[] {
  const nucleo: string[] = (Object.keys(NOMBRE_ORIGEN) as Origen[]).filter((o) => o !== "otro");
  const hay = new Set(claves);
  return [...nucleo.filter((o) => hay.has(o)), ...[...hay].filter((k) => !nucleo.includes(k)).sort((a, b) => nombreClaveOrigen(a).localeCompare(nombreClaveOrigen(b), "es"))];
}

/** Los filtros rápidos: un origen por pastilla y, al final, los que guardas tú. */
export function pastillasVisibles(es: readonly Elemento[], propias: readonly Pastilla[], ahora: Date): ChipPastilla[] {
  const claves = ordenOrigenes(filtrar(es, SIN_FILTRO, ahora).map(claveOrigen));
  return [
    // con un solo origen no hay nada que elegir
    ...(claves.length > 1 ? claves : []).map((k) => ({ id: `origen:${k}`, nombre: nombreClaveOrigen(k), propia: false, sel: { ...SIN_FILTRO, origenes: [k] } })),
    ...propias.map((p) => ({ id: p.id, nombre: p.nombre, propia: true, sel: p.sel })),
  ];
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
  const cuenta = (s: Seccion, casa: (e: Elemento) => boolean) => es.filter((e) => !e.caducado && casaSeleccion(e, sel, ahora, s) && casa(e)).length;
  // lo que no tiene nada no se enseña, salvo que esté puesto
  const conAlgo = <K extends string>(ops: OpcionHoja<K>[]) => ops.filter((o) => o.cuenta || o.on);
  const orden = ordenOrigenes([...es.map(claveOrigen), ...sel.origenes]);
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
  return { origenes: conAlgo(origenes), temas: conAlgo(temas), estados: conAlgo(estados), cuando: conAlgo(cuando), total, resumen: resumenSeleccion(sel, total) };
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
  return n ? n.charAt(0).toUpperCase() + n.slice(1) : "Mi filtro";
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
        origenes: textos(p.sel.origenes).filter((o) => ORIGEN_OK.has(o) || o.startsWith("otro:")),
        temas: textos(p.sel.temas),
        estados: textos(p.sel.estados, ESTADO_OK) as Estado[],
        cuando: textos(p.sel.cuando, CUANDO_OK) as Cuando[],
      },
    }));
}

/* ---------- la lista ---------- */

const ms = (d: Date | null) => d?.getTime() ?? 0;
const HORA_MS = 3_600_000;

/** Lo que vence se enseña con una semana; lo que pide respuesta, dos semanas; lo urgente sin fecha, dos días. */
const VENCE_EN = 7 * 24 * HORA_MS;
const PIDE_DURA = 14 * 24 * HORA_MS;
const URGENTE_DURA = 48 * HORA_MS;

/** «Confirma hoy», «mañana a las 10», «antes de las 8»: pasado ese día, ya no toca. */
function eraParaOtroDia(e: Elemento, ahora: Date): boolean {
  if (!e.cuando) return false;
  const dias = -diasEntre(e.cuando, ahora);
  if (/\b(hoy|esta (tarde|noche|mañana)|antes de las? \d)/i.test(e.asunto)) return dias > 0;
  return /\bmañana\b/i.test(e.asunto) && dias > 1;
}

export function teToca(e: Elemento, ahora: Date): boolean {
  if (e.resuelto || e.caducado || !e.importante || esperaAOtro(e)) return false;
  if (e.vence) return e.vence >= ahora && ms(e.vence) - ahora.getTime() <= VENCE_EN;
  if (eraParaOtroDia(e, ahora)) return false;
  return ahora.getTime() - ms(e.cuando) <= (e.pideRespuesta ? PIDE_DURA : URGENTE_DURA);
}

/** Un seguimiento o algo que la secre vigila: la pelota no está en tu tejado. */
const esperaAOtro = (e: Elemento) => e.vigilando || (e.aviso.productor === "lazos" && e.origen !== "sistema");

export type Monton = { clave: string; nombre: string; marca: Marca; elementos: Elemento[] };
export type FilaBandeja = { tipo: "uno"; clave: string; e: Elemento } | { tipo: "monton"; clave: string; m: Monton };
export type SeccionBandeja = { titulo: string; filas: FilaBandeja[] };
export type VistaBandeja = { teToca: Elemento[]; secciones: SeccionBandeja[]; antes: number };

/** A partir de cuántas cosas del mismo sitio se juntan en un montón. */
export const MIN_MONTON = 3;
/** Cuántas filas de «Antes» salen sin pedir más. */
export const FILAS_ANTES = 5;

/** De qué montón es: tu ordenador, lo que espera a otro, un módulo o un mismo remitente. */
function montonDe(e: Elemento): { clave: string; nombre: string } {
  if (e.origen === "sistema") return { clave: "ordenador", nombre: NOMBRE_ORIGEN.sistema };
  if (esperaAOtro(e)) return { clave: "esperando", nombre: "Esperando respuesta" };
  if (e.origen === "correo" || e.origen === "mensajes") return { clave: `de:${plano(e.quien)}`, nombre: e.quien };
  return { clave: claveOrigen(e), nombre: e.origenNombre || NOMBRE_ORIGEN.otro };
}

function tramo(d: Date | null, ahora: Date): string {
  const n = d ? diasEntre(d, ahora) : -999;
  return n >= 0 ? "Hoy" : n === -1 ? "Ayer" : n > -7 ? "Últimos 7 días" : "Antes";
}

const cuandoFila = (f: FilaBandeja) => (f.tipo === "uno" ? f.e.cuando : f.m.elementos[0]!.cuando);

/** Por días, lo último arriba. */
export function porDias(filas: readonly FilaBandeja[], ahora: Date): SeccionBandeja[] {
  const orden = [...filas].sort((a, b) => ms(cuandoFila(b)) - ms(cuandoFila(a)));
  const fuera: SeccionBandeja[] = [];
  for (const f of orden) {
    const titulo = tramo(cuandoFila(f), ahora);
    const ult = fuera[fuera.length - 1];
    if (ult?.titulo === titulo) ult.filas.push(f);
    else fuera.push({ titulo, filas: [f] });
  }
  return fuera;
}

export const enFilas = (es: readonly Elemento[]): FilaBandeja[] => es.map((e) => ({ tipo: "uno", clave: e.id, e }));

/** Lo que vence antes, arriba; después lo que pide respuesta y lo urgente; dentro, lo último primero. */
const ordenTeToca = (a: Elemento, b: Elemento) =>
  Number(!a.vence) - Number(!b.vence) || (a.vence && b.vence ? ms(a.vence) - ms(b.vence) : 0) || Number(b.pideRespuesta) - Number(a.pideRespuesta) || ms(b.cuando) - ms(a.cuando);

function montones(abiertos: readonly Elemento[], ahora: Date): Monton[] {
  const grupos = new Map<string, Monton>();
  for (const e of [...abiertos].sort((a, b) => ms(b.cuando) - ms(a.cuando))) {
    if (teToca(e, ahora)) continue;
    const { clave, nombre } = montonDe(e);
    const g = grupos.get(clave);
    if (g) g.elementos.push(e);
    else grupos.set(clave, { clave, nombre, marca: clave === "ordenador" ? { tipo: "ilus", n: "servidor" } : marcaDeElemento(e), elementos: [e] });
  }
  return [...grupos.values()];
}

/** El montón abierto, aunque ya le queden menos de tres. `null` cuando se vacía. */
export function montonPorClave(es: readonly Elemento[], clave: string | null, ahora: Date): Monton | null {
  if (!clave) return null;
  return montones(es.filter((e) => !e.resuelto && !e.caducado), ahora).find((m) => m.clave === clave) ?? null;
}

/** `sinAgrupar`: con un filtro puesto, una lista plana. `todoAntes`: «Antes» entero. */
export function vistaBandeja(es: readonly Elemento[], ahora: Date, { sinAgrupar = false, todoAntes = false } = {}): VistaBandeja {
  if (sinAgrupar) return { teToca: [], secciones: porDias(enFilas(es), ahora), antes: 0 };
  const abiertos = es.filter((e) => !e.resuelto && !e.caducado);
  const mias = abiertos.filter((e) => teToca(e, ahora)).sort(ordenTeToca);
  const filas: FilaBandeja[] = [];
  for (const m of montones(abiertos, ahora)) {
    if (m.elementos.length < MIN_MONTON) filas.push(...enFilas(m.elementos));
    else filas.push({ tipo: "monton", clave: m.clave, m });
  }
  const secciones = porDias(filas, ahora);
  const ult = secciones[secciones.length - 1];
  let antes = 0;
  if (!todoAntes && ult?.titulo === "Antes" && ult.filas.length > FILAS_ANTES) {
    antes = ult.filas.length - FILAS_ANTES;
    ult.filas = ult.filas.slice(0, FILAS_ANTES);
  }
  return { teToca: mias, secciones, antes };
}

/** Lo que ha llegado desde la última vez que miraste la Bandeja y no has abierto: el punto. */
export function esNuevo(a: Pick<AvisoApi, "leido" | "resuelto" | "ultima">, visto: number): boolean {
  return !a.resuelto && a.leido === false && ms(leerFecha(a.ultima)?.d ?? null) > visto;
}
