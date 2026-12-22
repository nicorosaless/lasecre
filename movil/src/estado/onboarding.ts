/**
 * Onboarding v2 (docs/lasecre/onboarding-v2.md): elegir el modelo que piensa y conectar las
 * herramientas. Aquí se lee lo que manda el servidor, qué pantalla toca y qué se dice en cada caso.
 * La app no añade opciones ni herramientas: pinta las que llegan. Puro, para probarlo en Node.
 */
import { NoAutorizado, Servidor, SinRed } from "../api/errores";
import { marcaDe, type Marca } from "./conexiones";

/** Adónde vuelve la página de permiso: el esquema de la app. */
export const VOLVER = "secre://onboarding";
/** Con algo conectándose, cada cuánto se vuelve a leer. */
export const REFRESCO_MS = 3000;

export type EstadoPieza = "apagado" | "conectando" | "encendido" | "error";
export type Opcion = { id: string; nombre: string; tipo: "codigo" | "clave" | "url"; para: string; donde?: string };
export type Cerebro = { estado: EstadoPieza; detalle: string; opcion: string | null; modelo: string; opciones: Opcion[] };
export type Parte = { id: string; nombre: string; ok: boolean };
export type Herramienta = { id: string; nombre: string; para: string; estado: EstadoPieza; detalle: string; abre: boolean; partes: Parte[] };
export type Onboarding = {
  hecho: boolean;
  nombre: string;
  paso: "cerebro" | "herramientas" | "listo";
  puedeSeguir: boolean;
  cerebro: Cerebro;
  herramientas: Herramienta[];
};

/* ---------- leer ---------- */

type Objeto = Record<string, unknown>;
const objeto = (x: unknown): Objeto => (x && typeof x === "object" && !Array.isArray(x) ? (x as Objeto) : {});
const lista = (x: unknown): Objeto[] => (Array.isArray(x) ? x.map(objeto) : []);
const texto = (x: unknown): string => (typeof x === "string" ? x.trim() : "");
const web = (x: unknown): string => (/^https?:\/\/[^\s]+$/i.test(texto(x)) ? texto(x) : "");
const ESTADOS = new Set<string>(["apagado", "conectando", "encendido", "error"]);
const estado = (x: unknown): EstadoPieza => (typeof x === "string" && ESTADOS.has(x) ? (x as EstadoPieza) : "apagado");

function leerOpcion(o: Objeto): Opcion | null {
  const id = texto(o.id);
  if (!id || (o.tipo !== "codigo" && o.tipo !== "clave" && o.tipo !== "url")) return null;
  const donde = web(o.donde);
  return { id, nombre: texto(o.nombre) || id, tipo: o.tipo, para: texto(o.para), ...(donde ? { donde } : {}) };
}

function leerHerramienta(o: Objeto): Herramienta | null {
  const id = texto(o.id);
  if (!id) return null;
  const partes = lista(o.partes).flatMap((p) => (texto(p.id) ? [{ id: texto(p.id), nombre: texto(p.nombre) || texto(p.id), ok: p.ok === true }] : []));
  return { id, nombre: texto(o.nombre) || id, para: texto(o.para), estado: estado(o.estado), detalle: texto(o.detalle), abre: o.abre === true, partes };
}

const cierto = <T,>(x: T | null): x is T => x !== null;

/** `GET /api/onboarding`. `null` si el servidor no habla la versión 2: entonces no se enseña nada. */
export function leerOnboarding(x: unknown): Onboarding | null {
  const o = objeto(x);
  if (o.v !== 2) return null;
  const c = objeto(o.cerebro);
  const cerebro: Cerebro = { estado: estado(c.estado), detalle: texto(c.detalle), opcion: texto(c.opcion) || null, modelo: texto(c.modelo), opciones: lista(c.opciones).map(leerOpcion).filter(cierto) };
  const paso = o.paso === "cerebro" || o.paso === "herramientas" || o.paso === "listo" ? o.paso : cerebro.estado === "encendido" ? "herramientas" : "cerebro";
  return { hecho: o.hecho === true, nombre: texto(o.nombre), paso, puedeSeguir: o.puede_seguir === true, cerebro, herramientas: lista(o.herramientas).map(leerHerramienta).filter(cierto) };
}

/** Solo con un servidor que habla la versión 2 y que no lo da por hecho. */
export function ensenarOnboarding(o: Onboarding | null): boolean {
  return o !== null && !o.hecho;
}

/* ---------- qué pantalla y qué se dice ---------- */

export type PantallaOnb = "cerebro" | "herramientas";
/** Manda el servidor. `atras`: la persona ha vuelto a mirar el modelo. */
export function pantallaDe(o: Onboarding, atras: boolean): PantallaOnb {
  return o.paso === "cerebro" || atras ? "cerebro" : "herramientas";
}

export function hayConectando(o: Onboarding | null): boolean {
  return !!o && (o.cerebro.estado === "conectando" || o.herramientas.some((h) => h.estado === "conectando"));
}

export const buscarHerramienta = (o: Onboarding | null, id: string): Herramienta | null => o?.herramientas.find((h) => h.id === id) ?? null;
/** Cómo va quien pidió un código. El modelo solo cuenta si es el que se ha elegido. */
export function estadoDe(o: Onboarding | null, de: { que: "cerebro" | "herramienta"; id: string }): EstadoPieza | undefined {
  if (de.que === "herramienta") return buscarHerramienta(o, de.id)?.estado;
  return o?.cerebro.opcion === de.id ? o.cerebro.estado : undefined;
}
export const partesListas = (h: Herramienta): number => h.partes.filter((p) => p.ok).length;
/** Pide varios permisos y aún falta alguno (Google: Gmail y Calendar). */
export const faltaOtroPermiso = (h: Herramienta): boolean => partesListas(h) < h.partes.length;

/** Algo acaba de encenderse: para la vibración. */
export function seHaEncendido(antes: Onboarding | null, ahora: Onboarding): boolean {
  if (!antes) return false;
  if (ahora.cerebro.estado === "encendido" && antes.cerebro.estado !== "encendido") return true;
  return ahora.herramientas.some((h) => {
    const a = buscarHerramienta(antes, h.id);
    return !!a && ((h.estado === "encendido" && a.estado !== "encendido") || partesListas(h) > partesListas(a));
  });
}

/** «Gmail y Calendar», «Google, GitHub o Notion». */
export function enumerar(nombres: readonly string[], nexo: "y" | "o"): string {
  if (nombres.length < 2) return nombres[0] ?? "";
  return `${nombres.slice(0, -1).join(", ")} ${nexo} ${nombres[nombres.length - 1]}`;
}

/** La línea del pie de Herramientas: qué falta o que ya vale. */
export function pieHerramientas(o: Onboarding): string {
  if (o.puedeSeguir) return "Con esto ya puedo empezar. Lo demás, cuando quieras.";
  if (o.cerebro.estado !== "encendido") return "Falta elegir el modelo.";
  const abren = o.herramientas.filter((h) => h.abre);
  const esperando = abren.find((h) => h.estado === "conectando");
  if (esperando) return `Esperando a ${esperando.nombre}.`;
  return abren.length ? `Para empezar, conecta ${enumerar(abren.map((h) => h.nombre), "o")}.` : "Falta una herramienta que conectar.";
}

export type FilaHerramienta = {
  boton: "conectar" | "conectando" | "hecho";
  sub: string;
  tono: "normal" | "error";
  /** lleva a pegar la clave a mano: solo tras un fallo y si esa herramienta lo admite */
  aMano: boolean;
};

/**
 * Las que admiten pegar la clave si el acceso no vuelve (contrato, «Herramientas»). Por `id`: el
 * nombre lo pone el servidor.
 */
export const A_MANO: Record<string, string> = { atenea: "https://atenea.upc.edu/user/managetoken.php" };

/** `ocupada`: la está conectando este iPhone. `fallo`: lo que ha ido mal aquí, si lo hay. */
export function filaHerramienta(h: Herramienta, ocupada: boolean, fallo: string | null): FilaHerramienta {
  const falta = faltaOtroPermiso(h);
  const error = !ocupada && (fallo ?? (h.estado === "error" ? h.detalle || "No ha quedado conectada. Prueba otra vez." : null));
  if (error) return { boton: "conectar", sub: error, tono: "error", aMano: h.id in A_MANO };
  if (ocupada || h.estado === "conectando") {
    const segundo = partesListas(h) > 0 && falta;
    const sub = segundo ? `Ahora el permiso de ${enumerar(h.partes.filter((p) => !p.ok).map((p) => p.nombre), "y")}.` : ocupada ? "Acepta en la página que se abre." : "Toca para abrir la página otra vez.";
    return { boton: "conectando", sub, tono: "normal", aMano: false };
  }
  if (h.estado === "encendido" && !falta) return { boton: "hecho", sub: h.detalle || "Conectado", tono: "normal", aMano: false };
  if (partesListas(h) > 0)
    return {
      boton: "conectar",
      sub: `${enumerar(h.partes.filter((p) => p.ok).map((p) => p.nombre), "y")}, listo. Falta ${enumerar(h.partes.filter((p) => !p.ok).map((p) => p.nombre), "y")}.`,
      tono: "normal",
      aMano: false,
    };
  const dos = h.partes.length === 2 ? `Te pregunta dos veces: por ${h.partes[0]!.nombre} y por ${h.partes[1]!.nombre}.` : "";
  return { boton: "conectar", sub: [h.para, dos].filter(Boolean).join(" "), tono: "normal", aMano: false };
}

/**
 * La persona ha cerrado la página sin acabar. El servidor sigue «conectando» un rato, pero aquí la
 * fila vuelve a ofrecer «Conectar».
 */
export function sinCanceladas(o: Onboarding, canceladas: ReadonlySet<string>): Onboarding {
  if (!canceladas.size) return o;
  return { ...o, herramientas: o.herramientas.map((h) => (canceladas.has(h.id) && h.estado === "conectando" ? { ...h, estado: "apagado" } : h)) };
}

/** Al cerrar la página: si esa herramienta admite la clave a mano, puede que el acceso no supiera volver. */
export function textoCancelado(id: string): string | null {
  return id in A_MANO ? "No he recibido el permiso. Prueba otra vez o pega la clave a mano." : null;
}

/** Mientras se guarda la clave del modelo (hasta 30 s: la secre se reinicia). */
export function textoGuardando(segundos: number): string {
  if (segundos < 5) return "Compruebo la clave…";
  if (segundos < 20) return "Me reinicio con el modelo nuevo…";
  return "Ya casi. Puedo tardar hasta 30 segundos.";
}

/** La línea de una opción del modelo: para qué es o, si es la elegida, cómo va. */
export function filaOpcion(o: Opcion, c: Cerebro, ocupada: boolean): { estado: "libre" | "conectando" | "elegida"; sub: string } {
  if (ocupada) return { estado: "conectando", sub: "Pido el código…" };
  if (c.opcion !== o.id || c.estado === "apagado") return { estado: "libre", sub: o.para };
  if (c.estado === "encendido") return { estado: "elegida", sub: c.modelo || o.para };
  if (c.estado === "conectando") return { estado: "conectando", sub: "Toca para pedir el código otra vez." };
  return { estado: "libre", sub: c.detalle || o.para };
}

const SLUG_CEREBRO: Record<string, string> = { chatgpt: "openai", gemini: "googlegemini" };
/** El logo de una opción; el modelo local no es de ninguna marca. */
export function marcaOpcion(o: Pick<Opcion, "id" | "nombre" | "tipo">): Marca {
  return o.tipo === "url" ? { tipo: "icono", n: "srv" } : marcaDe(SLUG_CEREBRO[o.id] ?? o.id, o.nombre);
}

/* ---------- las respuestas ---------- */

export type Accion =
  | { que: "hecho" }
  | { que: "web"; url: string; vuelta: boolean }
  | { que: "codigo"; url: string; codigo: string }
  | { que: "composio"; url: string }
  | { que: "error"; texto: string };

export const RARO = "Tu servidor ha contestado algo que no entiendo. Actualízalo y prueba otra vez.";

/** Lo que contestan bien `conectar` y `cerebro`. */
export function interpretarConectar(x: unknown): Accion {
  const o = objeto(x);
  const url = web(o.url);
  const codigo = texto(o.codigo);
  if (o.ok !== true) return { que: "error", texto: texto(o.error) || RARO };
  if (codigo && url) return { que: "codigo", url, codigo };
  if (url) return { que: "web", url, vuelta: o.vuelta === true };
  if (o.hecho === true || o.estado === "encendido") return { que: "hecho" };
  return { que: "error", texto: RARO };
}

export const SIN_RED = "No llego a tu servidor. Mira que Tailscale esté encendido en este iPhone.";

/** Un fallo, en palabras: lo que diga el servidor o, si no ha llegado, Tailscale. */
export function textoFallo(e: unknown): string {
  if (e instanceof SinRed) return SIN_RED;
  if (e instanceof Servidor || e instanceof NoAutorizado) return e.message;
  return "No he podido hacerlo. Prueba otra vez.";
}

/** Un fallo de `conectar`: el 409 de Composio lleva a su hoja; el resto se cuenta. */
export function interpretarFallo(e: unknown): Extract<Accion, { que: "composio" | "error" }> & { sinRed: boolean } {
  const cuerpo = e instanceof Servidor && e.estado === 409 ? objeto(e.cuerpo) : {};
  if (cuerpo.falta === "composio") return { que: "composio", url: web(cuerpo.url) || "https://dashboard.composio.dev/~/project/settings/api-keys", sinRed: false };
  return { que: "error", texto: textoFallo(e), sinRed: e instanceof SinRed };
}
