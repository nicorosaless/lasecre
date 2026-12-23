/** Lo que se puede hacer con un aviso y cómo se dice. Puro, para probarlo en Node. */
import type { AccionAviso, AvisoApi, OcurrenciasApi, PlazoApi } from "../api/tipos";
import { etiquetaDia, leerFecha, textoPlano } from "./adaptar";

export function tituloCompleto(a: AvisoApi): string {
  return textoPlano(a.titulo_completo || a.titulo) || "Aviso sin título";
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

export const textoVarios = (n: number) => (n === 1 ? "1 aviso archivado" : `${n} avisos archivados`);

/** Lo que se manda para volver a apuntar un plazo borrado («Deshacer»): igual que estaba. */
export function plazoParaRecrear(p: PlazoApi): Record<string, unknown> {
  const fuera: Record<string, unknown> = { titulo: p.titulo, fecha: p.fecha ?? null, fuente: p.fuente || "Tú, desde la app", plazo_confirmado: !!p.plazo_confirmado, categoria: p.categoria ?? "tareas" };
  if (p.nota) fuera.nota = p.nota;
  if (p.url) fuera.url = p.url;
  if (p.tipo) fuera.tipo = p.tipo;
  return fuera;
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
