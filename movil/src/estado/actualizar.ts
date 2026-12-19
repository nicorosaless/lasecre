/**
 * La pantalla «Actualizar» (contratos-app §6): la versión del ordenador, buscar, instalar y el canal
 * (estable o nightly). La OTA de la app y su compatibilidad las lleva el frente 2
 * (`movil/src/actualizar/`); aquí solo se decide qué texto enseñar. Puro, para probarlo en Node.
 */
import { diasEntre, fechaLarga, hora, leerFecha } from "./adaptar";

export type Canal = "estable" | "nightly";
export type Fase = "buscando" | "bajando" | "preparando" | "esperando" | "cambiando" | "probando" | "hecho" | "vuelta_atras" | "al_dia" | "error";
export type QueHacer = "actualizar_ordenador" | "actualizar_app" | null;

export type EstadoActualizacion = {
  version: string;
  /** `null` en una instalación hecha desde git */
  canalInstalado: Canal | null;
  anterior: string | null;
  canal: Canal;
  automatico: boolean;
  fuente: boolean;
  fase: Fase | null;
  enCurso: string | null;
  /** `undefined`: aún no se ha buscado; `null`: estás al día */
  disponible: { version: string; publicada: string | null } | null | undefined;
  comprobado: string | null;
  ultimo: { version: string; resultado: "hecho" | "vuelta_atras" | "error"; cuando: string; motivo: string; desde: string | null } | null;
  queHacer: QueHacer;
  error: string | null;
};

const FASES = new Set<string>(["buscando", "bajando", "preparando", "esperando", "cambiando", "probando", "hecho", "vuelta_atras", "al_dia", "error"]);
export const EN_MARCHA = new Set<Fase>(["buscando", "bajando", "preparando", "esperando", "cambiando", "probando"]);
const txt = (x: unknown): string | null => (typeof x === "string" && x.trim() ? x.trim() : null);
const canal = (x: unknown): Canal | null => (x === "nightly" || x === "estable" ? x : null);

/** `GET /api/actualizacion` (o el cuerpo de un `POST`/`PUT`); `null` si no se entiende. */
export function leerActualizacion(x: unknown): EstadoActualizacion | null {
  if (!x || typeof x !== "object") return null;
  const o = x as Record<string, unknown>;
  const actual = (o.actual ?? {}) as Record<string, unknown>;
  const version = txt(actual.version);
  if (!version) return null;
  const d = o.disponible as Record<string, unknown> | null | undefined;
  const u = o.ultimo as Record<string, unknown> | null | undefined;
  const app = o.app as Record<string, unknown> | undefined;
  const que = app?.que_hacer;
  return {
    version,
    canalInstalado: canal(actual.canal),
    anterior: txt(o.anterior),
    canal: canal(o.canal) ?? "estable",
    automatico: o.automatico !== false,
    fuente: o.fuente !== false,
    fase: typeof o.fase === "string" && FASES.has(o.fase) ? (o.fase as Fase) : null,
    enCurso: txt(o.version_en_curso),
    disponible: d === undefined || d === null ? undefined : txt(d.version) ? { version: txt(d.version)!, publicada: txt(d.publicada) } : null,
    comprobado: d && typeof d === "object" ? txt(d.comprobado) : null,
    ultimo:
      u && typeof u === "object" && txt(u.version) && (u.resultado === "hecho" || u.resultado === "vuelta_atras" || u.resultado === "error")
        ? { version: txt(u.version)!, resultado: u.resultado, cuando: txt(u.cuando) ?? "", motivo: txt(u.motivo) ?? "", desde: txt(u.desde) }
        : null,
    queHacer: que === "actualizar_ordenador" || que === "actualizar_app" ? que : null,
    error: txt(o.error),
  };
}

/** El evento SSE `actualizacion` encima del estado que había. */
export function aplicarEvento(a: EstadoActualizacion, ev: unknown): EstadoActualizacion {
  if (!ev || typeof ev !== "object") return a;
  const o = ev as Record<string, unknown>;
  const fase = typeof o.fase === "string" && FASES.has(o.fase) ? (o.fase as Fase) : a.fase;
  const u = leerActualizacion({ actual: { version: a.version }, ultimo: o.ultimo })?.ultimo ?? a.ultimo;
  const version = fase === "hecho" && u?.resultado === "hecho" ? u.version : a.version;
  return { ...a, fase, enCurso: txt(o.version) ?? a.enCurso, ultimo: u, version, disponible: fase === "hecho" ? null : a.disponible };
}

export const enMarcha = (a: EstadoActualizacion) => !!a.fase && EN_MARCHA.has(a.fase);

const cuando = (s: string, ahora: Date): string => {
  const d = leerFecha(s)?.d;
  if (!d) return "";
  const n = diasEntre(d, ahora);
  return n === 0 ? `hoy a las ${hora(d)}` : n === -1 ? `ayer a las ${hora(d)}` : `el ${fechaLarga(d, ahora)}`;
};

/** La línea gorda: qué pasa ahora. */
export function textoFase(a: EstadoActualizacion): string {
  const v = a.enCurso ?? a.disponible?.version ?? "";
  switch (a.fase) {
    case "buscando":
      return "Buscando versiones nuevas…";
    case "bajando":
      return `Bajando la ${v}…`;
    case "preparando":
      return `Preparando la ${v}…`;
    case "esperando":
      return "Espero a que acabes de hablar con la secre para cambiar.";
    case "cambiando":
      return `Cambiando a la ${v}. Me desconecto un momento.`;
    case "probando":
      return `Probando la ${v}. Si no va bien en 3 minutos, vuelvo sola a la de antes.`;
    default:
      return "";
  }
}

export type Tarjeta = { titulo: string; texto: string; tono: "bien" | "aviso" | "mal"; boton: "instalar" | "buscar" | null };

/** Lo que dice la tarjeta de arriba de «Actualizar». */
export function tarjetaActualizacion(a: EstadoActualizacion, ahora: Date): Tarjeta {
  if (!a.fuente) return { titulo: "Este ordenador no tiene fuente de versiones", texto: "Se instaló a mano. Para actualizarlo, hazlo desde el propio ordenador.", tono: "aviso", boton: null };
  if (enMarcha(a)) return { titulo: textoFase(a), texto: "Puedes cerrar la app: sigue sola en tu ordenador.", tono: "bien", boton: null };
  if (a.fase === "vuelta_atras" && a.ultimo?.resultado === "vuelta_atras")
    return {
      titulo: `La ${a.ultimo.version} no fue bien; sigo con la ${a.version}`,
      texto: a.ultimo.motivo ? `Motivo: ${a.ultimo.motivo}. No la vuelvo a intentar.` : "No la vuelvo a intentar.",
      tono: "mal",
      boton: a.disponible ? "instalar" : "buscar",
    };
  if (a.fase === "error" || a.error) return { titulo: "No he podido mirar si hay versiones nuevas", texto: a.error ?? "Lo vuelvo a intentar esta noche.", tono: "aviso", boton: "buscar" };
  if (a.disponible) {
    const pub = a.disponible.publicada ? `Publicada ${cuando(a.disponible.publicada, ahora)}. ` : "";
    return { titulo: `Hay una versión nueva: la ${a.disponible.version}`, texto: `${pub}${a.automatico ? "Me actualizo sola esta noche, o ahora si quieres." : "Instálala cuando quieras."}`, tono: "aviso", boton: "instalar" };
  }
  if (a.disponible === undefined) return { titulo: "Aún no he buscado versiones nuevas", texto: a.automatico ? "Lo miro sola esta noche." : "Búscalas cuando quieras.", tono: "bien", boton: "buscar" };
  const mirado = a.comprobado ? `Lo miré ${cuando(a.comprobado, ahora)}.` : "";
  return { titulo: "Estás al día", texto: mirado, tono: "bien", boton: "buscar" };
}

/** «0.9.2 · estable», «git-3fa2c1 (desde git)». */
export function lineaVersion(a: EstadoActualizacion): string {
  if (a.version.startsWith("git-")) return `${a.version} (instalada desde git)`;
  return a.canalInstalado ? `${a.version} · ${a.canalInstalado === "nightly" ? "nightly" : "estable"}` : a.version;
}

/** La última actualización, en una línea; vacío si nunca hubo. */
export function textoUltimo(a: EstadoActualizacion, ahora: Date): string {
  const u = a.ultimo;
  if (!u) return "";
  const c = cuando(u.cuando, ahora);
  if (u.resultado === "hecho") return `${u.desde ? `De la ${u.desde} a la ${u.version}` : `A la ${u.version}`}${c ? `, ${c}` : ""}.`;
  if (u.resultado === "vuelta_atras") return `La ${u.version} volvió atrás${c ? ` ${c}` : ""}${u.motivo ? `: ${u.motivo}` : ""}.`;
  return `La ${u.version} falló${c ? ` ${c}` : ""}${u.motivo ? `: ${u.motivo}` : ""}.`;
}

/** La fila de Configuración. */
export function subFilaActualizar(a: EstadoActualizacion | null): { sub: string; aviso: boolean } {
  if (!a) return { sub: "Versión de tu ordenador y canal", aviso: false };
  if (enMarcha(a)) return { sub: textoFase(a), aviso: false };
  if (a.queHacer) return { sub: a.queHacer === "actualizar_ordenador" ? "Tu ordenador tiene que actualizarse" : "Hay que actualizar la app", aviso: true };
  if (a.disponible) return { sub: `${a.version} · hay una nueva: la ${a.disponible.version}`, aviso: true };
  return { sub: `${a.version} · al día`, aviso: false };
}

/* ---------- ¿encajan la app y el ordenador? (§6.6; la lógica es del frente 2) ---------- */

export type CasoCompat = "actualizar_ordenador" | "actualizar_app" | "testflight";
export type AvisoCompat = { titulo: string; texto: string; boton: string };

/** Los tres avisos de §6.6, con sus palabras. Cuál toca lo decide `compatibilidad()` (frente 2). */
export function avisoCompat(caso: CasoCompat): AvisoCompat {
  if (caso === "actualizar_ordenador")
    return { titulo: "Tu ordenador tiene que actualizarse", texto: "Esta versión de la app habla una más nueva que la de tu ordenador. Hasta entonces, algunas pantallas no cargan.", boton: "Actualizar el ordenador" };
  if (caso === "actualizar_app") return { titulo: "Hay que actualizar la app", texto: "Tu ordenador ya va por delante. Es un momento: se baja y la app se reinicia.", boton: "Actualizar ahora" };
  return { titulo: "Actualiza la app en TestFlight", texto: "Esta vez hace falta una versión nueva de la app entera, no solo un cambio rápido. Está en TestFlight.", boton: "Abrir TestFlight" };
}
