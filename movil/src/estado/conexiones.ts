/**
 * Conexiones (R8): de `GET /api/conexiones` a dos secciones con un solo patrón de fila.
 * Aplicaciones llevan su logo (o su ilustración si no hay marca libre); Servicios y MCP, un
 * icono. El backend manda nombre, clase y estado en palabras; esto es el respaldo para un
 * enlace viejo. Nunca se pinta `nombre` (el id interno) ni `accion` (texto para el modelo).
 * Puro, para probarlo en Node.
 */
import type { ConexionApi, DisponibleApi } from "../api/tipos";
import type { Ilustracion } from "../ui/ilustraciones";
import type { NombreIcono } from "../ui/Icono";
import { LOGOS, type SlugLogo } from "../ui/logos";
import { hace } from "./adaptar";

export type ClaseConexion = "app" | "servicio" | "mcp";
export type Marca =
  | { tipo: "logo"; slug: SlugLogo }
  | { tipo: "ilus"; n: Ilustracion }
  | { tipo: "icono"; n: NombreIcono }
  /** el logo de Composio, con la inicial mientras carga o si falla */
  | { tipo: "remoto"; url: string; letra: string; tono: string }
  | { tipo: "inicial"; letra: string; tono: string };
export type Ficha = { nombre: string; clase: ClaseConexion; marca: Marca };

/**
 * Por `servicio` (el slug estable del backend): los del núcleo. Lo de un módulo trae su nombre
 * (`nombre_visible`) y su clase del ordenador; la app no lo conoce de antemano.
 */
const SERVICIOS: Record<string, Ficha> = {
  gmail: { nombre: "Gmail", clase: "app", marca: { tipo: "logo", slug: "gmail" } },
  google_calendar: { nombre: "Google Calendar", clase: "app", marca: { tipo: "logo", slug: "googlecalendar" } },
  todoist: { nombre: "Todoist", clase: "app", marca: { tipo: "logo", slug: "todoist" } },
  whatsapp: { nombre: "WhatsApp", clase: "app", marca: { tipo: "logo", slug: "whatsapp" } },
  telegram: { nombre: "Telegram", clase: "app", marca: { tipo: "logo", slug: "telegram" } },
  t3: { nombre: "T3 Code", clase: "mcp", marca: { tipo: "icono", n: "term" } },
  proxy_modelos: { nombre: "Proxy de modelos", clase: "servicio", marca: { tipo: "icono", n: "srv" } },
  bark: { nombre: "Avisos push", clase: "servicio", marca: { tipo: "icono", n: "bell" } },
  enlace: { nombre: "Enlace con el móvil", clase: "servicio", marca: { tipo: "icono", n: "movil" } },
  antigravity: { nombre: "Antigravity", clase: "servicio", marca: { tipo: "icono", n: "flash" } },
  respaldo: { nombre: "Copia de seguridad", clase: "servicio", marca: { tipo: "icono", n: "shield" } },
};

/** Un enlace viejo solo manda el id: id → servicio y cuenta. También los nombres de Composio. */
const IDS: Record<string, { servicio: string; cuenta?: string }> = {
  gmail_google: { servicio: "gmail", cuenta: "Google" },
  gmail_upc: { servicio: "gmail" },
  gmail: { servicio: "gmail" },
  calendar: { servicio: "google_calendar" },
  "google calendar": { servicio: "google_calendar" },
  todoist: { servicio: "todoist" },
  whatsapp: { servicio: "whatsapp" },
  telegram: { servicio: "telegram" },
  raco_api: { servicio: "raco" },
  raco_web: { servicio: "raco" },
  atenea: { servicio: "atenea" },
  t3_mcp: { servicio: "t3" },
  cliproxy: { servicio: "proxy_modelos" },
  bark: { servicio: "bark" },
  enlace_t3: { servicio: "enlace" },
  antigravity: { servicio: "antigravity" },
};
export const IDS_CONOCIDOS = Object.keys(IDS);

/** Mismo texto que `lasecre/conexiones.py` (MENSAJE_APP), para un enlace viejo. */
const MENSAJE: Record<string, [string, boolean]> = {
  auth_caducada: ["Hay que volver a iniciar sesión", true],
  falta_permiso: ["Falta un permiso por dar", true],
  red: ["No responde ahora; se reintenta sola", false],
  limite: ["No responde ahora; se reintenta sola", false],
  nuestro: ["Tu cuenta está bien; la secre no la está leyendo", false],
  desconocido: ["Falla; aún no se sabe por qué", false],
};

const DESCRIPCION: Record<ClaseConexion, string | null> = {
  app: null,
  servicio: "Funciona en tu ordenador. La secre lo usa por dentro.",
  mcp: "Funciona en tu ordenador. La secre lo usa para trabajar en tus proyectos.",
};

const humano = (id: string) => {
  const s = id.replace(/[_-]+/g, " ").trim();
  return s ? s.charAt(0).toUpperCase() + s.slice(1) : "Conexión";
};

export function fichaServicio(idOServicio: string): Ficha {
  const s = SERVICIOS[idOServicio] ?? SERVICIOS[IDS[idOServicio.toLowerCase()]?.servicio ?? ""];
  return s ?? { nombre: humano(idOServicio), clase: "servicio", marca: { tipo: "icono", n: "plug" } };
}

/** Lo que agrupa en una fila: El Racó por API y por web son la misma. */
export function claveGrupo(c: ConexionApi): string {
  const id = IDS[c.nombre.toLowerCase()];
  const servicio = c.servicio || id?.servicio || c.nombre;
  const cuenta = c.cuenta === undefined ? id?.cuenta : c.cuenta;
  return `${servicio}|${cuenta ?? ""}`;
}

/** Si la persona tiene que hacer algo: el backend manda; si no lo dice, la clase del fallo. */
export function necesitaAccion(c: ConexionApi): boolean {
  if (typeof c.necesita_accion === "boolean") return c.necesita_accion;
  return !c.ok && !!c.clase_error && !!MENSAJE[c.clase_error]?.[1];
}

export type Indicador = "accion" | "espera" | "ok";

export type FilaConexion = {
  clave: string;
  titulo: string;
  clase: ClaseConexion;
  marca: Marca;
  /** una línea, en palabras */
  estado: string;
  necesitaAccion: boolean;
  indicador: Indicador;
  /** lo que añade la hoja */
  lineas: string[];
  /** «Volver a conectar»: solo si el backend lo da y te toca a ti */
  enlace?: string;
  /** los ids internos de la fila (para «Probar ahora»); nunca se pintan */
  ids: string[];
  /** «Volver a conectar» desde la app: el id a mandar a `POST /api/conexiones/<id>/conectar` */
  reconectar?: string;
  /** «Probar ahora» solo si tu ordenador tiene sonda para ella */
  sePrueba: boolean;
};

const RANGO: Record<Indicador, number> = { accion: 0, espera: 1, ok: 2 };

function unaFila(c: ConexionApi, ahora: Date): FilaConexion {
  const id = IDS[c.nombre.toLowerCase()];
  const ficha = fichaServicio(c.servicio || c.nombre);
  const marca = c.logo && ficha.marca.tipo === "icono" && ficha.marca.n === "plug" ? marcaDe(c.servicio || c.nombre, c.nombre_visible || ficha.nombre, c.logo) : ficha.marca;
  const cuenta = c.cuenta === undefined ? id?.cuenta : c.cuenta;
  const nombre = c.nombre_visible || ficha.nombre;
  const clase = c.clase ?? ficha.clase;
  const necesita = necesitaAccion(c);
  const estado =
    c.mensaje ||
    (c.ok ? (c.ultimo_ok ? "Conectada" : "Sin datos aún") : (c.clase_error && MENSAJE[c.clase_error]?.[0]) || "No responde");
  const indicador: Indicador = necesita ? "accion" : c.ok && !c.vieja ? "ok" : "espera";
  const lineas: string[] = [];
  if (c.detalle) lineas.push(c.detalle);
  const desc = DESCRIPCION[clase];
  if (desc) lineas.push(desc);
  const leido = c.ultimo_ok ? hace(c.ultimo_ok, ahora) : "";
  if (leido) lineas.push(`Última lectura ${leido}.`);
  const desde = !c.ok && c.desde ? hace(c.desde, ahora) : "";
  if (desde) lineas.push(`Falla desde ${desde}.`);
  // Con `detalle`, el backend ya dice qué hacer; esto es para un enlace viejo.
  if (!c.detalle && !c.ok && !necesita) lineas.push("No tienes que hacer nada.");
  if (!c.detalle && necesita && !c.enlace && !c.conectar) lineas.push("Se arregla desde tu ordenador.");
  const fila: FilaConexion = {
    clave: claveGrupo(c),
    titulo: cuenta ? `${nombre} · ${cuenta}` : nombre,
    clase: clase === "app" || clase === "mcp" ? clase : "servicio",
    marca,
    estado,
    necesitaAccion: necesita,
    indicador,
    lineas,
    ids: [c.nombre],
    sePrueba: c.se_prueba !== false,
    ...(necesita && c.conectar ? { reconectar: c.nombre } : {}),
  };
  return necesita && c.enlace ? { ...fila, enlace: c.enlace } : fila;
}

const orden = (a: FilaConexion, b: FilaConexion) => RANGO[a.indicador] - RANGO[b.indicador] || a.titulo.localeCompare(b.titulo, "es");

/** Las dos secciones de Conexiones, cada una con lo que te necesita primero. */
export function filasConexiones(lista: readonly ConexionApi[], ahora: Date): { apps: FilaConexion[]; servicios: FilaConexion[] } {
  const grupos = new Map<string, FilaConexion>();
  for (const c of lista) {
    const f = unaFila(c, ahora);
    const previa = grupos.get(f.clave);
    // La fila agrupada enseña el peor estado; la hoja, todas sus líneas sin repetir.
    if (!previa) grupos.set(f.clave, f);
    else {
      const [peor, otra] = RANGO[f.indicador] < RANGO[previa.indicador] ? [f, previa] : [previa, f];
      grupos.set(f.clave, {
        ...peor,
        ids: [...new Set([...peor.ids, ...otra.ids])],
        lineas: [...new Set([...peor.lineas, ...otra.lineas])].filter((l) => !(peor.necesitaAccion && l === "No tienes que hacer nada.")),
      });
    }
  }
  const filas = [...grupos.values()].sort(orden);
  return { apps: filas.filter((f) => f.clase === "app"), servicios: filas.filter((f) => f.clase !== "app") };
}

/** El color del logo: el de la marca, salvo las casi negras, que van con el color del texto. */
export function colorLogo(hex: string, texto: string): string {
  const m = /^#?([0-9a-f]{6})$/i.exec(hex);
  if (!m) return texto;
  const n = parseInt(m[1]!, 16);
  const lin = (v: number) => {
    const x = v / 255;
    return x <= 0.04045 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4;
  };
  const l = 0.2126 * lin((n >> 16) & 255) + 0.7152 * lin((n >> 8) & 255) + 0.0722 * lin(n & 255);
  return l < 0.03 ? texto : `#${m[1]!.toUpperCase()}`;
}

/* ---------- añadir una conexión: el catálogo entero ---------- */

/** Composio → Simple Icons cuando el nombre no coincide. */
const SLUG_SIMPLE: Record<string, string> = { twitter: "x", perplexityai: "perplexity", google_maps: "googlemaps", googlecalendar: "googlecalendar" };

/** Inicial con un tono estable por app (de la paleta de acentos, nunca degradado). */
const TONOS = ["#2B7D6F", "#006FDE", "#4F46E5", "#7E3AF2", "#C2185B", "#C2410C", "#B91C1C", "#3F3F46"];
export function inicial(nombre: string): Marca {
  const limpio = nombre.trim();
  // «El Racó» es la R, no la E de su artículo.
  const letra = (limpio.replace(/^(el|la|els|les|los|las) /i, "").match(/[\p{L}\p{N}]/u)?.[0] ?? "?").toUpperCase();
  let h = 0;
  for (const c of limpio.toLowerCase()) h = (h * 31 + c.charCodeAt(0)) >>> 0;
  return { tipo: "inicial", letra, tono: TONOS[h % TONOS.length]! };
}

/**
 * El logo de una app del catálogo: Simple Icons si lo tenemos; si no, lo propio (ilustración o
 * icono); si no, el logo de Composio con la inicial de respaldo; si no, la inicial.
 */
export function marcaDe(servicio: string, nombre: string, logo?: string | null): Marca {
  const slug = SLUG_SIMPLE[servicio] ?? servicio;
  if (slug in LOGOS) return { tipo: "logo", slug: slug as SlugLogo };
  const propia = SERVICIOS[servicio] ?? SERVICIOS[IDS[servicio.toLowerCase()]?.servicio ?? ""];
  if (propia) return propia.marca;
  const ini = inicial(nombre) as Extract<Marca, { tipo: "inicial" }>;
  if (logo && /^https:\/\//.test(logo)) return { tipo: "remoto", url: logo, letra: ini.letra, tono: ini.tono };
  return ini;
}

export type FilaDisponible = {
  id: string;
  /** para saber, al volver, si hay una cuenta más de este servicio */
  servicio: string;
  /** se conecta con el permiso en el navegador, sin salir de la app */
  desdeLaApp: boolean;
  titulo: string;
  marca: Marca;
  para: string;
  /** «Conectada», «Sin conectar» o cómo se hace en el ordenador */
  estado: string;
  /** la línea de la fila en la lista: el motivo de la sugerencia, las cuentas o la categoría */
  linea: string;
  categoria: string;
  conectada: boolean;
  /** «Te llegan 5 correos de Notion a la semana.» */
  sugerida: string | null;
  /** botón: conectar desde la app, otra cuenta, o pedirle a Naru que guíe */
  boton: "conectar" | "otra" | "guiar" | null;
};

/**
 * La primera vez la caja baja la lista entera de apps en segundo plano (`cargando: true`) y,
 * mientras, da lo propio y lo conectado. La app vuelve a pedirla: 2 s, 3 s… hasta 10 s, y para
 * tras 12 intentos. `null`: no hace falta volver a pedir.
 */
export function esperaCatalogo(cargando: boolean, intentos: number): number | null {
  if (!cargando || intentos >= 12) return null;
  return Math.min(10_000, 2000 + intentos * 1000);
}

/** El catálogo de `GET /api/conexiones/disponibles`, en el orden del backend. */
export function filasDisponibles(lista: readonly DisponibleApi[]): FilaDisponible[] {
  return lista.map((d): FilaDisponible => {
    const marca = marcaDe(d.servicio, d.nombre, d.logo);
    const cuentas = d.cuentas ?? (d.conectada ? 1 : 0);
    const sugerida = !d.conectada && d.sugerida?.motivo ? d.sugerida.motivo : null;
    const base = { id: d.id, servicio: d.servicio, desdeLaApp: d.desde_la_app, titulo: d.nombre, marca, para: d.para, categoria: d.categoria ?? "", conectada: d.conectada, sugerida };
    const lineaConectada = cuentas > 1 ? `Conectada · ${cuentas} cuentas` : "Conectada";
    if (d.conectada) {
      const boton = d.desde_la_app && d.varias ? "otra" : null;
      return { ...base, estado: boton ? "Conectada. Puedes añadir otra cuenta." : "Conectada", linea: lineaConectada, boton };
    }
    if (d.desde_la_app) return { ...base, estado: "Sin conectar", linea: sugerida ?? base.categoria, boton: "conectar" };
    return { ...base, estado: d.como || "Se configura en tu ordenador.", linea: sugerida ?? base.categoria, boton: "guiar" };
  });
}

/** Las secciones de «Añadir conexión»: buscando, una sola lista; si no, Conectadas, Sugeridas y Todas. */
export function seccionesCatalogo(filas: readonly FilaDisponible[], buscando: boolean): { titulo: string; filas: FilaDisponible[] }[] {
  if (buscando) return filas.length ? [{ titulo: "Resultados", filas: [...filas] }] : [];
  const vistas = new Set<string>();
  const tomar = (f: (x: FilaDisponible) => boolean) =>
    filas.filter((x) => !vistas.has(x.id) && f(x)).map((x) => (vistas.add(x.id), x));
  const conectadas = tomar((x) => x.conectada);
  const sugeridas = tomar((x) => !!x.sugerida);
  const todas = tomar(() => true);
  return [
    { titulo: "Conectadas", filas: conectadas },
    { titulo: "Sugeridas para ti", filas: sugeridas },
    { titulo: "Todas las apps", filas: todas },
  ].filter((s) => s.filas.length);
}

/** Junta una página nueva sin repetir ids (la siguiente página puede solaparse si cambió el catálogo). */
export function juntarPaginas(previas: readonly DisponibleApi[], nuevas: readonly DisponibleApi[]): DisponibleApi[] {
  const ids = new Set(previas.map((d) => d.id));
  return [...previas, ...nuevas.filter((d) => !ids.has(d.id))];
}

/** Las tres promesas de la ficha antes de conectar (como Muse), en palabras de Naru. */
export function promesasFicha(f: Pick<FilaDisponible, "titulo" | "para">): { icono: "flash" | "shield" | "eye"; titulo: string; texto: string }[] {
  return [
    { icono: "flash", titulo: "Para qué la usa la secre", texto: f.para },
    { icono: "shield", titulo: "Tú decides", texto: `La secre te pide permiso antes de enviar, borrar o cambiar nada en ${f.titulo}. Puedes desconectarla cuando quieras.` },
    { icono: "eye", titulo: "Échale un ojo", texto: "La secre puede equivocarse. Revisa lo que hace, sobre todo al principio." },
  ];
}

/** Conectar desde la app: abriendo el enlace, esperando a que vuelvas del navegador, comprobando, hecho o error. */
export type FaseConectar =
  | { fase: "reposo" }
  | { fase: "abriendo" }
  | { fase: "esperando" }
  | { fase: "comprobando" }
  | { fase: "conectada" }
  | { fase: "error"; texto: string };

/** Lo que dijo Composio en vivo (`GET /api/conexiones/<id>/estado`). */
export type EstadoComposio = "activa" | "pendiente" | "fallida" | "ninguna";

/**
 * Qué dice la hoja tras volver del navegador. Manda lo que dice Composio en vivo: si quedó activa,
 * conectada aunque el navegador se cerrase a mano; si no, en palabras y sin culpar a nadie.
 */
export function trasVolver(resultado: "success" | "cancel" | "dismiss" | string, estado: EstadoComposio | null): FaseConectar {
  if (estado === "activa") return { fase: "conectada" };
  if (estado === "pendiente") return { fase: "error", texto: "El permiso aún se está guardando. Mira la lista en un momento." };
  if (estado === "fallida") return { fase: "error", texto: "La app no aceptó el permiso. Vuelve a intentarlo." };
  if (estado === null && resultado === "success") return { fase: "error", texto: "No pude comprobar si quedó conectada. Mira la lista en un momento." };
  return { fase: "error", texto: "No se completó el permiso. Puedes volver a intentarlo cuando quieras." };
}

/**
 * Espera acotada a que Composio dé la cuenta por activa: hasta `intentos` consultas, cada una
 * con su espera en el servidor. Un fallo de red cuenta como intento. Devuelve el último estado.
 */
export async function esperarConectada(
  consultar: () => Promise<{ estado: EstadoComposio }>,
  o: { intentos?: number; pausaMs?: number; dormir?: (ms: number) => Promise<void> } = {},
): Promise<EstadoComposio | null> {
  const intentos = o.intentos ?? 3;
  const dormir = o.dormir ?? ((ms: number) => new Promise<void>((r) => setTimeout(r, ms)));
  let ultimo: EstadoComposio | null = null;
  for (let i = 0; i < intentos; i++) {
    try {
      ultimo = (await consultar()).estado;
      if (ultimo === "activa" || ultimo === "fallida") return ultimo;
    } catch {
      /* sin red: otro intento */
    }
    if (i < intentos - 1) await dormir(o.pausaMs ?? 1500);
  }
  return ultimo;
}

/** El error de `POST …/conectar` en palabras (409 trae el motivo del backend). */
export function textoErrorConectar(estado: number | null, mensaje?: string | null): string {
  if (estado === 409 && mensaje) return `${mensaje}.`.replace(/\.\.$/, ".");
  if (estado === 502) return "Composio no responde ahora. Prueba en un rato.";
  if (estado === null) return "Sin conexión con tu ordenador. Prueba cuando vuelva.";
  return "No se pudo abrir el permiso. Prueba en un rato.";
}

/* ---------- «Probar ahora» y la vuelta del navegador ---------- */

/** Lo que devolvió `POST /api/conexiones/<id>/probar` por cada id de la fila. */
export type Probado = { ok: true; conexion: ConexionApi } | { ok: false; estado: number | null; mensaje?: string | null };

const minuscula = (s: string) => s.charAt(0).toLowerCase() + s.slice(1);
const punto = (s: string) => (/[.!?…]$/.test(s) ? s : `${s}.`);

/** El resultado de «Probar ahora» en una frase: una fila agrupada va bien solo si van bien todas. */
export function resultadoProbar(r: readonly Probado[]): { ok: boolean; texto: string } {
  if (!r.length) return { ok: false, texto: "No hay nada que probar aquí." };
  const fallo = r.find((x) => !x.ok);
  if (fallo && !fallo.ok) {
    if (fallo.estado === 409) return { ok: true, texto: "Esta se comprueba cuando la secre la usa. No hace falta probarla." };
    if (fallo.estado === null) return { ok: false, texto: "Tu ordenador no contesta. Prueba cuando vuelva la conexión." };
    return { ok: false, texto: "No se pudo probar ahora. Prueba en un rato." };
  }
  const mal = r.map((x) => (x.ok ? x.conexion : null)).find((c) => c && !c.ok);
  if (!mal) return { ok: true, texto: "Funciona. Comprobada ahora mismo." };
  return { ok: false, texto: mal.mensaje ? `Sigue fallando: ${punto(minuscula(mal.mensaje))}` : "Sigue fallando." };
}

/** A dónde vuelve el navegador tras dar el permiso: el esquema de la app, o el `exp://` en Expo Go. */
export function urlVolver(expoGo: boolean, urlProyecto: string | null | undefined): string {
  if (expoGo && urlProyecto && /^exp:\/\//.test(urlProyecto)) return `${urlProyecto.replace(/\/+$/, "")}/--/conexiones`;
  return "secre://conexiones";
}

const servicioDe = (c: ConexionApi) => c.servicio || IDS[c.nombre.toLowerCase()]?.servicio || c.nombre;

/**
 * Si de verdad quedó conectada al volver: con `ids` (volver a conectar), todas ya sin nada que
 * hacer; con `servicio` (una cuenta nueva), más cuentas bien de ese servicio que antes.
 */
export function seConecto(antes: readonly ConexionApi[], despues: readonly ConexionApi[], objetivo: { ids?: readonly string[]; servicio?: string }): boolean {
  if (objetivo.ids?.length) {
    const filas = objetivo.ids.map((id) => despues.find((c) => c.nombre === id));
    return filas.every((c) => !!c && !necesitaAccion(c));
  }
  if (!objetivo.servicio) return false;
  const bien = (l: readonly ConexionApi[]) => l.filter((c) => servicioDe(c) === objetivo.servicio && c.ok && !necesitaAccion(c)).length;
  return bien(despues) > bien(antes);
}
