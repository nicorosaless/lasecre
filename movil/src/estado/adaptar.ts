/**
 * Del backend a la forma que ya pintan las pantallas de la demo. Puro: sin React Native,
 * para probarlo en Node. Las fechas van enteras («el lunes 10 de enero»), nunca «lun» ni
 * «10 ene», y siempre con su fuente: aquí no se inventa ni una fecha ni una hora.
 */
import type { EstadoEnvio, ItemAprobacion, ItemSecreto, VistaChat } from "../api/chat";
import type { AdjuntoMensaje, AvisoApi } from "../api/tipos";
import type { Aprobacion, EntradaBandeja } from "../datos/demo";
import type { Ilustracion } from "../ui/ilustraciones";
import type { FichaAprobacion } from "./chat";
import { seqMarcable } from "./fallos";

const DIAS = ["domingo", "lunes", "martes", "miércoles", "jueves", "viernes", "sábado"];
const MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre"];
const DIA_MS = 86_400_000;

const capitalizar = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

/** «9:00», «23:59» */
export function hora(d: Date): string {
  return `${d.getHours()}:${String(d.getMinutes()).padStart(2, "0")}`;
}

/** Días de calendario entre `hoy` y `d` (0 = hoy, 1 = mañana, -1 = ayer). */
export function diasEntre(d: Date, hoy: Date): number {
  const a = new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  const b = new Date(hoy.getFullYear(), hoy.getMonth(), hoy.getDate()).getTime();
  return Math.round((a - b) / DIA_MS);
}

/** «lunes 14 de diciembre», con el año solo si no es el de `hoy`. */
export function fechaLarga(d: Date, hoy: Date): string {
  const anio = d.getFullYear() === hoy.getFullYear() ? "" : ` de ${d.getFullYear()}`;
  return `${DIAS[d.getDay()]} ${d.getDate()} de ${MESES[d.getMonth()]}${anio}`;
}

/** Una fecha del backend. `AAAA-MM-DD` es un día sin hora (en hora local, no a medianoche UTC). */
export function leerFecha(s: string): { d: Date; conHora: boolean } | null {
  const solo = /^(\d{4})-(\d{2})-(\d{2})$/.exec(s);
  if (solo) return { d: new Date(Number(solo[1]), Number(solo[2]) - 1, Number(solo[3])), conHora: false };
  const d = new Date(s);
  return Number.isNaN(d.getTime()) ? null : { d, conHora: true };
}

/** «Hoy, miércoles 9 de diciembre, a las 23:59», «El lunes 14 de diciembre a las 9:00» o, sin hora, «El lunes 14 de diciembre». */
export function fechaPlazo(s: string, ahora: Date): string | null {
  const f = leerFecha(s);
  if (!f) return null;
  const n = diasEntre(f.d, ahora);
  const cerca = n === 0 ? "hoy" : n === 1 ? "mañana" : n === -1 ? "ayer" : null;
  const dia = cerca ? `${cerca}, ${fechaLarga(f.d, ahora)}` : `el ${fechaLarga(f.d, ahora)}`;
  if (!f.conHora) return capitalizar(dia);
  return capitalizar(cerca ? `${dia}, a las ${hora(f.d)}` : `${dia} a las ${hora(f.d)}`);
}

/** Separador del hilo: «Hoy a las 18:31», «Ayer a las 9:05», «El lunes 7 de diciembre a las 21:14». */
export function etiquetaDia(ms: number, ahora: Date): string {
  const d = new Date(ms);
  const n = diasEntre(d, ahora);
  const dia = n === 0 ? "Hoy" : n === -1 ? "Ayer" : `El ${fechaLarga(d, ahora)}`;
  return `${dia} a las ${hora(d)}`;
}

/** La hora de una fila: «18:12» si es de hoy, «Ayer» o «El lunes 7 de diciembre». */
export function horaCorta(s: string, ahora: Date): string {
  const f = leerFecha(s);
  if (!f) return "";
  const n = diasEntre(f.d, ahora);
  return n === 0 ? hora(f.d) : n === -1 ? "Ayer" : `El ${fechaLarga(f.d, ahora)}`;
}

/** «hace 3 min», «hace 2 h» o «el lunes 7 de diciembre». */
export function hace(s: string, ahora: Date): string {
  const f = leerFecha(s);
  if (!f) return "";
  const min = Math.max(0, Math.round((ahora.getTime() - f.d.getTime()) / 60_000));
  if (min < 1) return "ahora mismo";
  if (min < 60) return `hace ${min} min`;
  if (min < 24 * 60) return `hace ${Math.floor(min / 60)} h`;
  return `el ${fechaLarga(f.d, ahora)}`;
}

/* ---------- aprobaciones: la misma forma que las de la demo ---------- */

/** El texto de la tarjeta: la primera línea es el título; lo demás, el subtítulo. */
export function aprobacionDeItem(i: ItemAprobacion): Aprobacion {
  const [primera = "", ...resto] = i.texto.trim().split("\n");
  const titulo = primera.trim() || "Aprobación";
  const sub = resto.join(" ").trim() || (i.irreversible ? "Al aprobar tendrás 10 s para deshacerlo" : "Esperando tu aprobación");
  return {
    icono: "hand",
    titulo,
    fila: titulo,
    sub,
    irreversible: i.irreversible,
    si: "Aprobar",
    no: "Rechazar",
    u1: "Se hace",
    u2: titulo,
    ok: `Aprobado: ${titulo}`,
    ko: `Rechazado: ${titulo}`,
  };
}

export function fichaDeItem(i: ItemAprobacion): FichaAprobacion {
  return { st: i.st, texto: "", editada: false, hasta: i.hasta, nota: i.error ?? i.nota };
}

/* ---------- el hilo ---------- */

export type PiezaHilo =
  | { k: "dia"; t: string }
  /** `vivo`: Naru aún lo escribe (la burbuja lo revela con suavidad) */
  /** `seq`: el del diario, solo en una respuesta de la secre ya cerrada («Esto falló») */
  | { k: "b"; id: string; yo: boolean; t: string; vivo?: boolean; adj?: AdjuntoMensaje[]; seq?: number }
  | { k: "envio"; id: string; envio: Extract<EstadoEnvio, "en_cola" | "error"> }
  | { k: "aprobacion"; id: string }
  | { k: "secreto"; item: ItemSecreto }
  | { k: "opciones"; id: string; opciones: string[] }
  | { k: "nota"; id: string; tipo: string; texto: string }
  /** mi último mensaje lleva más de `ESPERA_MS` sin respuesta: «No he recibido respuesta» y reintentar */
  | { k: "sin_respuesta"; id: string; texto: string; adj?: AdjuntoMensaje[] }
  | { k: "escribiendo" };

/** Un hueco de una hora en el mismo día también lleva separador. */
const HUECO_MS = 3600_000;
/** «Pensando» solo tras un mensaje mío reciente: si el turno se perdió, no se queda pensando para siempre. */
const ESPERA_MS = 120_000;

const msDe = (creado: string | undefined, ahora: number) => {
  const t = creado ? Date.parse(creado) : NaN;
  return Number.isNaN(t) ? ahora : t;
};

export function hayEspera(v: VistaChat, ahora: number): boolean {
  if (!v.esperando) return false;
  const yo = [...v.items].reverse().find((i) => i.clase === "mensaje" && i.quien === "yo");
  return !!yo && ahora - msDe(yo.creado, ahora) < ESPERA_MS;
}

/**
 * El turno, para el compositor: `ocupado` (Parar) mientras la secre trabaja, escribe o se la
 * espera; `sin_respuesta` si la espera caducó sin que llegara nada (el turno murió sin `final`):
 * entonces no hay nada que parar y el hilo lo dice.
 */
export function estadoTurno(v: VistaChat, ahora: number): "libre" | "ocupado" | "sin_respuesta" {
  if (v.estado || v.escribiendo || hayEspera(v, ahora)) return "ocupado";
  return v.esperando ? "sin_respuesta" : "libre";
}

/** La píldora de la cabecera: el paso en curso, «Escribiendo» mientras llega texto o «Pensando». */
export function etiquetaEstado(v: VistaChat, ahora: number): string | null {
  return v.estado ?? (v.escribiendo ? "Escribiendo" : hayEspera(v, ahora) ? "Pensando" : null);
}

export function hiloReal(v: VistaChat, ahora: number): PiezaHilo[] {
  const fuera: PiezaHilo[] = [];
  const hoy = new Date(ahora);
  let previo: number | null = null;
  for (const i of v.items) {
    const t = msDe(i.creado, ahora);
    if (previo === null || diasEntre(new Date(t), new Date(previo)) !== 0 || t - previo >= HUECO_MS) fuera.push({ k: "dia", t: etiquetaDia(t, hoy) });
    previo = t;
    switch (i.clase) {
      case "mensaje":
        fuera.push(i.provisional ? { k: "b", id: i.clave, yo: false, t: i.texto, vivo: true } : { k: "b", id: i.clave, yo: i.quien === "yo", t: i.texto, ...(i.adjuntos?.length ? { adj: i.adjuntos } : {}), ...(seqMarcable(i) ? { seq: seqMarcable(i) as number } : {}) });
        if (i.envio === "en_cola" || i.envio === "error") fuera.push({ k: "envio", id: i.clave, envio: i.envio });
        break;
      case "aprobacion":
        fuera.push({ k: "aprobacion", id: i.id });
        break;
      case "secreto":
        fuera.push({ k: "secreto", item: i });
        break;
      case "opciones":
        fuera.push({ k: "opciones", id: i.clave, opciones: i.opciones });
        break;
      case "nota":
        if (i.texto) fuera.push({ k: "nota", id: i.clave, tipo: i.tipo, texto: i.texto });
        break;
    }
  }
  if (hayEspera(v, ahora) && !v.escribiendo) fuera.push({ k: "escribiendo" });
  else if (estadoTurno(v, ahora) === "sin_respuesta") {
    const yo = [...v.items].reverse().find((i): i is Extract<VistaChat["items"][number], { clase: "mensaje" }> => i.clase === "mensaje" && i.quien === "yo");
    if (yo) fuera.push({ k: "sin_respuesta", id: yo.clave, texto: yo.texto, ...(yo.adjuntos?.length ? { adj: yo.adjuntos } : {}) });
  }
  return fuera;
}

/* ---------- Bandeja (avisos) y Conexiones ---------- */

/** Una línea sin Markdown (por si el enlace es viejo y no lo limpia él). */
export function textoPlano(md: string): string {
  return md
    .replace(/\[([^\]]+)\]\([^)]+\)/g, "$1")
    .replace(/\*\*|__|`/g, "")
    .replace(/^\s*(#+|[-*>])\s+/gm, "")
    .split(/\s+/)
    .filter(Boolean)
    .join(" ");
}

export type CategoriaAviso = "sistema" | "correo" | "agenda" | "cuentas" | "proyectos" | "otros";
export type FiltroBandeja = "todo" | "para_ti" | CategoriaAviso;

const CATEGORIA: Record<string, CategoriaAviso> = { caja: "sistema", ci: "sistema", t3: "sistema", correo: "correo", agenda: "agenda", cuentas: "cuentas", equnovo: "proyectos" };
const NOMBRE_CATEGORIA: Record<CategoriaAviso, string> = { sistema: "Sistema", correo: "Correo", agenda: "Agenda", cuentas: "Cuentas", proyectos: "Proyectos", otros: "Otros" };
const ILUS_CATEGORIA: Record<CategoriaAviso, Ilustracion> = { sistema: "servidor", correo: "correo", agenda: "agenda", cuentas: "candado", proyectos: "grupo", otros: "bustia" };

export function categoriaAviso(grupo: string): CategoriaAviso {
  return CATEGORIA[grupo] ?? "otros";
}

export function filtrarAvisos(avisos: readonly AvisoApi[], f: FiltroBandeja): AvisoApi[] {
  if (f === "todo") return [...avisos];
  if (f === "para_ti") return avisos.filter((a) => categoriaAviso(a.grupo) !== "sistema");
  return avisos.filter((a) => categoriaAviso(a.grupo) === f);
}

/** Los filtros de arriba: «Todo», «Para ti» (lo que no es de la caja) y cada categoría con algo. */
export function chipsBandeja(avisos: readonly AvisoApi[]): { clave: FiltroBandeja; etiqueta: string; cuenta: number }[] {
  const fuera: { clave: FiltroBandeja; etiqueta: string; cuenta: number }[] = [{ clave: "todo", etiqueta: "Todo", cuenta: avisos.length }];
  const paraTi = filtrarAvisos(avisos, "para_ti").length;
  if (paraTi) fuera.push({ clave: "para_ti", etiqueta: "Para ti", cuenta: paraTi });
  for (const c of Object.keys(NOMBRE_CATEGORIA) as CategoriaAviso[]) {
    const n = filtrarAvisos(avisos, c).length;
    if (n) fuera.push({ clave: c, etiqueta: NOMBRE_CATEGORIA[c], cuenta: n });
  }
  return fuera;
}

/** «7 veces hoy», «3 veces desde ayer», «2 veces desde el lunes 7 de diciembre». */
function vecesTexto(a: AvisoApi, ahora: Date): string | undefined {
  if (!(a.veces > 1)) return undefined;
  const f = leerFecha(a.primera);
  if (!f) return `${a.veces} veces`;
  const n = diasEntre(f.d, ahora);
  return `${a.veces} veces ${n === 0 ? "hoy" : n === -1 ? "desde ayer" : `desde el ${fechaLarga(f.d, ahora)}`}`;
}

export function avisoAEntrada(a: AvisoApi, ahora: Date): EntradaBandeja {
  const t = textoPlano(a.titulo) || "Aviso sin título";
  // Lo mismo que el título (entero o cortado con «…») no es un resumen.
  const base = t.replace(/…$/, "").trimEnd();
  const repite = (l: string) => l === t || (base.length > 0 && l.startsWith(base));
  const cuerpoApi = textoPlano(a.resumen);
  const primera = (a.detalle ?? "").split("\n").map(textoPlano).find((l) => l && !repite(l));
  const e: EntradaBandeja = {
    id: a.id,
    ilus: ILUS_CATEGORIA[categoriaAviso(a.grupo)],
    t,
    cuerpo: (cuerpoApi && !repite(cuerpoApi) && cuerpoApi !== "Sin más detalle." ? cuerpoApi : "") || primera || "",
    hora: horaCorta(a.ultima, ahora),
    grupo: a.grupo,
    urgente: a.urgencia === "alta" || a.urgencia === "critica",
  };
  const veces = vecesTexto(a, ahora);
  return veces ? { ...e, veces } : e;
}

/** Lo que manda «Pídele a Naru que lo mire»: el aviso citado entero y la pregunta. */
export function mensajeParaNaru(a: AvisoApi): string {
  const detalle = (a.detalle ?? "").trim().slice(0, 800);
  const veces = a.veces > 1 ? ` (${a.veces} veces)` : "";
  return [
    `Mira este aviso de la Bandeja (ev_${a.id}${veces}). Dime qué lo provoca y propón una mejora concreta para que no vuelva o se entienda mejor.`,
    "",
    `> ${textoPlano(a.titulo)}`,
    a.resumen ? `> ${textoPlano(a.resumen)}` : "",
    ...(detalle ? ["", detalle] : []),
  ]
    .filter((l, i, arr) => l || arr[i - 1])
    .join("\n");
}
