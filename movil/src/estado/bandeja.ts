/**
 * Bandeja v2 (La persona, tras usar la build del 2026-12-10). Puro, para probarlo en Node.
 *
 * - La lista es lo abierto. Lo resuelto queda al final («Ver resueltos (N)»), sin control arriba.
 * - Una sola lista por tiempo: Hoy, Ayer, Esta semana, Antes. Lo urgente va marcado en su fila
 *   y, como mucho, las 3 urgentes más recientes van fijadas arriba: un bloque acotado que no tapa
 *   lo demás (si hay más, el filtro «Urgente» las enseña todas).
 * - Filtros configurables: qué chips se ven y en qué orden, guardado en el dispositivo.
 * - «Hecho» solo cuando lo cierras tú; lo que se cierra solo (caja, CI, T3) ofrece «Ocultar».
 */
import { Servidor } from "../api/errores";
import type { AccionAviso, AccionPlazo, AvisoApi, FiltroPersonalApi, FiltrosApi, OcurrenciasApi, PlazoApi } from "../api/tipos";
import { categoriaAviso, diasEntre, etiquetaDia, leerFecha, textoPlano, type CategoriaAviso } from "./adaptar";

export const CLAVE_FILTROS = "naru.bandeja.filtros.v1";
export type ClaveBase = "para_ti" | "urgente" | CategoriaAviso;
/** Los de siempre o el id (`f_xxxxxx`) de uno personalizado, que vive en la caja. */
export type ClaveFiltro = ClaveBase | (string & {});
export type FiltroActivo = "todo" | ClaveFiltro;
export type ConfigFiltros = { orden: ClaveFiltro[]; ocultos: ClaveFiltro[]; personalizados?: FiltroPersonalApi[] };

export const NOMBRE_FILTRO: Record<ClaveBase, string> = {
  para_ti: "Para ti",
  urgente: "Urgente",
  sistema: "Sistema",
  correo: "Correo",
  agenda: "Agenda",
  cuentas: "Cuentas",
  proyectos: "Proyectos",
  otros: "Otros",
};
export const EXPLICA_FILTRO: Record<ClaveBase, string> = {
  para_ti: "Todo menos las alertas de tu máquina",
  urgente: "Solo lo urgente o crítico",
  sistema: "Tu máquina, CI y T3",
  correo: "Correos que piden algo",
  agenda: "Calendario, entregas y plazos",
  cuentas: "Inicios de sesión y permisos",
  proyectos: "Tus proyectos",
  otros: "Lo que no encaja en lo demás",
};

const TODAS = Object.keys(NOMBRE_FILTRO) as ClaveBase[];
export const CONFIG_POR_DEFECTO: ConfigFiltros = {
  orden: ["para_ti", "urgente", "sistema", "correo", "agenda", "cuentas", "proyectos", "otros"],
  ocultos: ["urgente"],
};

const ID_PERSONAL = /^f_[0-9a-f]{6}$/;

function personalesDe(x: unknown): FiltroPersonalApi[] {
  if (!Array.isArray(x)) return [];
  return x.filter(
    (f): f is FiltroPersonalApi => !!f && typeof f === "object" && ID_PERSONAL.test(String((f as FiltroPersonalApi).id)) && typeof (f as FiltroPersonalApi).nombre === "string",
  );
}

/** Lo guardado (en el teléfono o en la caja), tolerante: sin repetidos ni claves desconocidas; las nuevas, al final. */
export function leerConfigFiltros(crudo: string | null | object): ConfigFiltros {
  let d: unknown;
  try {
    d = typeof crudo === "string" ? JSON.parse(crudo) : crudo;
  } catch {
    d = null;
  }
  if (!d || typeof d !== "object") return CONFIG_POR_DEFECTO;
  const o = d as { orden?: unknown; ocultos?: unknown; personalizados?: unknown };
  const personalizados = personalesDe(o.personalizados);
  const validas = new Set<string>([...TODAS, ...personalizados.map((f) => f.id)]);
  const esClave = (x: unknown): x is ClaveFiltro => typeof x === "string" && validas.has(x);
  const orden = [...new Set(Array.isArray(o.orden) ? o.orden.filter(esClave) : [])];
  for (const c of [...CONFIG_POR_DEFECTO.orden, ...personalizados.map((f) => f.id)]) if (!orden.includes(c)) orden.push(c);
  const ocultos = [...new Set(Array.isArray(o.ocultos) ? o.ocultos.filter(esClave) : CONFIG_POR_DEFECTO.ocultos)];
  return personalizados.length ? { orden, ocultos, personalizados } : { orden, ocultos };
}

/**
 * Los filtros viven en la caja (para que la secre también los toque). La primera vez, la caja no
 * tiene nada (`guardado: false`) y la app sube lo que tenía en el teléfono; después manda la caja.
 */
export function migrarFiltros(local: string | null, caja: FiltrosApi): { subir: boolean; config: ConfigFiltros } {
  if (caja.guardado === false && local) return { subir: true, config: leerConfigFiltros(local) };
  return { subir: false, config: leerConfigFiltros(caja) };
}

/**
 * Lo que la app sube al cambiar el orden o lo oculto. Los filtros propios los puede crear la secre
 * en cualquier momento, así que salen de lo último leído de la caja y no de lo que tenía la app.
 */
export function filtrosParaGuardar(c: ConfigFiltros, caja: FiltrosApi): FiltrosApi {
  return { orden: c.orden, ocultos: c.ocultos, personalizados: personalesDe(caja.personalizados) };
}

export function nombreFiltro(c: ConfigFiltros, k: ClaveFiltro): string {
  return (NOMBRE_FILTRO as Record<string, string>)[k] ?? c.personalizados?.find((f) => f.id === k)?.nombre ?? k;
}

export function explicaFiltro(c: ConfigFiltros, k: ClaveFiltro): string {
  const base = (EXPLICA_FILTRO as Record<string, string>)[k];
  if (base) return base;
  const f = c.personalizados?.find((x) => x.id === k);
  if (!f) return "";
  return [
    f.remitente ? `De «${f.remitente}»` : "",
    f.palabras?.length ? `Con ${f.palabras.map((p) => `«${p}»`).join(" o ")}` : "",
    f.categoria ? `En ${(NOMBRE_FILTRO as Record<string, string>)[f.categoria] ?? f.categoria}` : "",
    f.fuente ? `Desde ${f.fuente}` : "",
  ]
    .filter(Boolean)
    .join(" · ");
}

/** Sin tildes ni mayúsculas, como `bandeja_avisos._plano` en la caja. */
const plano = (s: string) =>
  s
    .normalize("NFKD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .split(/\s+/)
    .filter(Boolean)
    .join(" ");

/** La misma regla que `bandeja_avisos.casa_filtro`: todas las condiciones; de las palabras, una basta. */
export function casaFiltro(f: FiltroPersonalApi, a: AvisoApi): boolean {
  let conds = 0;
  if (f.remitente) {
    conds++;
    if (!plano(a.de ?? "").includes(plano(f.remitente))) return false;
  }
  if (f.categoria) {
    conds++;
    if ((a.categoria ?? categoriaAviso(a.grupo)) !== f.categoria) return false;
  }
  if (f.fuente) {
    conds++;
    const nombre = a.fuente && typeof a.fuente === "object" ? String((a.fuente as { nombre?: string }).nombre ?? "") : "";
    if (!plano(`${a.origen ?? ""} ${nombre}`).includes(plano(f.fuente))) return false;
  }
  if (f.palabras?.length) {
    conds++;
    const texto = plano([a.titulo_completo, a.titulo, a.resumen, a.detalle, a.de].filter(Boolean).join(" "));
    if (!f.palabras.some((p) => plano(p) && texto.includes(plano(p)))) return false;
  }
  return conds > 0;
}

export function alternarFiltro(c: ConfigFiltros, k: ClaveFiltro): ConfigFiltros {
  return { ...c, ocultos: c.ocultos.includes(k) ? c.ocultos.filter((x) => x !== k) : [...c.ocultos, k] };
}

export function moverFiltro(c: ConfigFiltros, k: ClaveFiltro, delta: number): ConfigFiltros {
  const i = c.orden.indexOf(k);
  const j = Math.max(0, Math.min(c.orden.length - 1, i + delta));
  if (i < 0 || i === j) return c;
  const orden = c.orden.filter((x) => x !== k);
  orden.splice(j, 0, k);
  return { ...c, orden };
}

const urgente = (a: AvisoApi) => a.urgencia === "alta" || a.urgencia === "critica";

export function filtrarBandeja(avisos: readonly AvisoApi[], f: FiltroActivo, c?: ConfigFiltros): AvisoApi[] {
  if (f === "todo") return [...avisos];
  if (f === "urgente") return avisos.filter(urgente);
  if (f === "para_ti") return avisos.filter((a) => categoriaAviso(a.grupo) !== "sistema");
  const propio = c?.personalizados?.find((x) => x.id === f);
  if (propio) return avisos.filter((a) => casaFiltro(propio, a));
  return avisos.filter((a) => categoriaAviso(a.grupo) === f);
}

export type ChipFiltro = { clave: FiltroActivo; etiqueta: string; cuenta: number };

/** «Todo» y, en el orden elegido, los filtros visibles que tienen algo. */
export function filtrosVisibles(c: ConfigFiltros, avisos: readonly AvisoApi[]): ChipFiltro[] {
  const fuera: ChipFiltro[] = [{ clave: "todo", etiqueta: "Todo", cuenta: avisos.length }];
  for (const k of c.orden) {
    if (c.ocultos.includes(k)) continue;
    const n = filtrarBandeja(avisos, k, c).length;
    if (n) fuera.push({ clave: k, etiqueta: nombreFiltro(c, k), cuenta: n });
  }
  return fuera;
}

export const MAX_FIJADAS = 3;
export type SeccionBandeja = { clave: string; titulo: string; urgente: boolean; avisos: AvisoApi[] };
export type ListaBandeja = { secciones: SeccionBandeja[]; resueltos: AvisoApi[]; urgentesFuera: number };

/** Lunes = 0. */
const diaSemana = (d: Date) => (d.getDay() + 6) % 7;

function tramo(a: AvisoApi, ahora: Date): "Hoy" | "Ayer" | "Esta semana" | "Antes" {
  const f = leerFecha(a.ultima);
  if (!f) return "Antes";
  const n = diasEntre(f.d, ahora);
  if (n >= 0) return "Hoy";
  if (n === -1) return "Ayer";
  return -n <= diaSemana(ahora) ? "Esta semana" : "Antes";
}

/** Abiertos agrupados por tiempo, con las urgentes más recientes fijadas; lo resuelto aparte. */
export function listaBandeja(avisos: readonly AvisoApi[], ahora: Date): ListaBandeja {
  const orden = [...avisos].sort((a, b) => b.ultima.localeCompare(a.ultima));
  const abiertos = orden.filter((a) => !a.resuelto);
  const urgentes = abiertos.filter(urgente);
  const fijadas = urgentes.slice(0, MAX_FIJADAS);
  const fijadasIds = new Set(fijadas.map((a) => a.id));
  const secciones: SeccionBandeja[] = fijadas.length ? [{ clave: "urgente", titulo: "Urgente", urgente: true, avisos: fijadas }] : [];
  for (const titulo of ["Hoy", "Ayer", "Esta semana", "Antes"] as const) {
    const de = abiertos.filter((a) => !fijadasIds.has(a.id) && tramo(a, ahora) === titulo);
    if (de.length) secciones.push({ clave: titulo, titulo, urgente: false, avisos: de });
  }
  return { secciones, resueltos: orden.filter((a) => a.resuelto), urgentesFuera: urgentes.length - fijadas.length };
}

/** Lo mismo que el enlace (`pagina_aviso.recortar_titulo`), por si el enlace es viejo. */
export function recortarTitulo(titulo: string, maximo = 70): string {
  const t = titulo.trim();
  if (t.length <= maximo) return t;
  const cabe = t.slice(0, maximo + 1);
  const corte = cabe.lastIndexOf(" ");
  const trozo = corte >= maximo / 2 ? cabe.slice(0, corte) : t.slice(0, maximo);
  return `${trozo.replace(/[\s,;:.\-—·]+$/, "")}…`;
}

export function tituloCompleto(a: AvisoApi): string {
  return textoPlano(a.titulo_completo || a.titulo) || "Aviso sin título";
}

/** El botón del detalle según quién lo cierra. Un enlace viejo sin `cierre`: como antes («Hecho»). */
export function accionAviso(a: AvisoApi): { boton: "Hecho" | "Ocultar" | null; nota: string } {
  if (a.resuelto) return { boton: null, nota: "" };
  if (a.cierre === "solo") return { boton: "Ocultar", nota: "Se cierra solo cuando se arregle." };
  return { boton: "Hecho", nota: "" };
}

/* ---------- gestionar sin entrar (P2): las acciones las decide la caja ---------- */

const ACCIONES: readonly AccionAviso[] = ["hecho", "archivar", "silenciar", "responder", "abrir"];
const ESQUEMAS = /^(https:\/\/|http:\/\/|googlegmail:\/\/|message:\/\/)/;

type Fuente = { nombre?: string; url?: string; app?: string; web_movil?: string; mail?: string } | null;

const fuenteDe = (a: AvisoApi): Fuente => (a.fuente && typeof a.fuente === "object" ? (a.fuente as Fuente) : null);

/**
 * Por orden, cómo abrir el original en el iPhone. Un correo: en Apple Mail si la caja sabe su
 * Message-ID, en la app de Gmail y, si no está, en la web móvil de Gmail (la de escritorio,
 * `#inbox/<hilo>`, no abre el hilo en Safari). `abrirFuente` decide dónde se abre cada una.
 */
export function enlacesFuente(f: Fuente): string[] {
  if (!f) return [];
  const web = f.web_movil || f.url || "";
  return [...new Set([f.mail ?? "", f.app ?? "", web].filter((u) => ESQUEMAS.test(u)))];
}

/**
 * La web del original como segunda vía cuando «Abrir» va a una app. La app de Gmail se abre
 * aunque no encuentre el hilo (sin `accountId` cae en la última cuenta usada) y eso no se puede
 * detectar, así que el detalle ofrece también «Abrir en Safari».
 */
export function enlaceWebFuente(f: Fuente): string | null {
  if (!f || !(f.app || f.mail)) return null;
  const web = f.web_movil || f.url || "";
  return /^https?:\/\//.test(web) ? web : null;
}

/** Lo que cabe con el aviso, la principal primero. Un enlace viejo sin `acciones`: del `cierre`. */
export function accionesAviso(a: AvisoApi): AccionAviso[] {
  const abrir: AccionAviso[] = enlacesFuente(fuenteDe(a)).length ? ["abrir"] : [];
  if (a.acciones) return a.acciones.filter((x) => ACCIONES.includes(x));
  if (a.resuelto) return abrir;
  return [a.cierre === "solo" || a.cierre === "info" ? "archivar" : "hecho", "silenciar", ...abrir];
}

/** La del deslizar: «hecho» o «archivar»; nada si no cierra nada. */
export function principalAviso(a: AvisoApi): "hecho" | "archivar" | null {
  const x = accionesAviso(a).find((y) => y === "hecho" || y === "archivar");
  return x === "hecho" || x === "archivar" ? x : null;
}

export function etiquetaAccion(x: AccionAviso, a: AvisoApi): string {
  switch (x) {
    case "hecho":
      return "Marcar como hecho";
    case "archivar":
      return "Archivar";
    case "silenciar":
      return "No avisar de cosas así";
    case "responder":
      return "Responder";
    case "abrir": {
      const n = fuenteDe(a)?.nombre;
      return n ? `Abrir en ${n}` : "Abrir el original";
    }
  }
}

/** Lo que dice el aviso de abajo, con «Deshacer». */
export function textoHecho(x: "hecho" | "archivar" | "silenciar"): string {
  return x === "hecho" ? "Marcado como hecho" : x === "archivar" ? "Archivado" : "No te avisaré de cosas así";
}

/** Lo que se puede hacer con un plazo. Un enlace viejo sin `acciones`: solo abrir, si hay enlace. */
/** Un enlace de antes no tiene `POST /api/avisos/<id>/accion` (404): solo entonces «Hecho» y «Archivar» van por la respuesta de siempre. */
export function caeALaRutaVieja(e: unknown): boolean {
  return e instanceof Servidor && e.estado === 404;
}

/** Lo que se manda para volver a apuntar un plazo borrado («Deshacer»): igual que estaba. */
export function plazoParaRecrear(p: PlazoApi): Record<string, unknown> {
  const fuera: Record<string, unknown> = { titulo: p.titulo, fecha: p.fecha ?? null, fuente: p.fuente || "Tú, desde la app", plazo_confirmado: !!p.plazo_confirmado, categoria: p.categoria ?? "tareas" };
  if (p.nota) fuera.nota = p.nota;
  if (p.url) fuera.url = p.url;
  if (p.tipo) fuera.tipo = p.tipo;
  return fuera;
}

export function accionesPlazo(p: PlazoApi): AccionPlazo[] {
  if (p.acciones) return p.acciones;
  return p.url ? ["abrir"] : [];
}

const minuscula = (s: string) => s.charAt(0).toLowerCase() + s.slice(1);

/**
 * Cada vez que llegó, la más reciente arriba. El texto solo si no es el que ya se lee arriba.
 * Lo que solo consta como cuenta se dice tal cual: no se inventa ni una hora.
 */
export function vistaOcurrencias(v: OcurrenciasApi, a: AvisoApi, ahora: Date): { filas: { cuando: string; texto: string }[]; nota: string } {
  const base = [textoPlano(a.titulo_completo || a.titulo), textoPlano(a.resumen)].filter(Boolean).join(" · ");
  const filas = [...v.ocurrencias]
    .sort((x, y) => y.cuando.localeCompare(x.cuando))
    .map((o) => {
      const texto = [textoPlano(o.titulo), textoPlano(o.resumen)].filter(Boolean).join(" · ");
      const d = leerFecha(o.cuando);
      return { cuando: d ? etiquetaDia(d.d.getTime(), ahora) : "", texto: texto === base ? "" : texto };
    });
  const p = leerFecha(v.primera);
  const primera = p ? minuscula(etiquetaDia(p.d.getTime(), ahora)) : "";
  let nota = "";
  if (v.sin_detalle > 0) {
    const veces = v.sin_detalle === 1 ? "1 vez" : `${v.sin_detalle} veces`;
    nota = filas.length
      ? `Y ${veces} más antes, de las que solo guardé la cuenta.${primera ? ` La primera, ${primera}.` : ""}`
      : `Antes solo se contaban: ${veces}${primera ? `, la primera ${primera}` : ""}.`;
  }
  return { filas, nota };
}
