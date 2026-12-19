/**
 * Modelo del navegador en tu ordenador. Los nombres son los del contrato
 * (docs/app-secre/contrato-navegador.md §2), así pasar de la demo a datos reales es cambiar la fuente.
 * Las horas van en milisegundos desde 1970 (el backend las mandará en ISO; se convierten al leer).
 */
import { dia, type IdAprobacion } from "./demo";

/* ---------- ordenador, conexión, cuentas y credenciales ---------- */

export type EstadoNavegador = "listo" | "ocupado" | "caido";
export type IdNavegador = "secre" | "helium" | "escritorio";

export type Ordenador = {
  id: string;
  nombre: string;
  enlace: string;
  navegadores: Record<IdNavegador, EstadoNavegador>;
};

/** La da el cliente a partir del latido del SSE: el servidor apagado no puede decirlo. */
export type Conexion = { estado: "en_linea" } | { estado: "sin_conexion"; desde: number };

export type Cuenta = { servicio: string; via: "api" | "sesion" | "ambas"; sesion: "iniciada" | "caducada" | "sin_sesion" };

/** Nunca lleva la contraseña. */
export type Credencial = { id: string; sitio: string; usuario: string; ultimo_uso: { tarea_id: string; en: number } | null };

/* ---------- tarea, paso, fotograma y necesidad ---------- */

export type EstadoTarea = "en_cola" | "trabajando" | "esperandote" | "hecha" | "parada" | "no_aprobada" | "fallida";
export type Control = "naru" | "tu" | "nadie";
export type Capacidades = { ver_en_directo: boolean; tomar_control: boolean };
/** Toda fecha lleva su fuente y si el plazo está confirmado. */
export type PlazoTarea = { fecha: string; fuente: string; plazo_confirmado: boolean } | null;

export type Paso = {
  tarea_id: string;
  n: number;
  frase: string;
  sitio: string;
  empezado: number;
  segundos: number;
  /** `null` mientras el paso sigue en marcha */
  resultado: "ok" | "error" | null;
  agente: string;
};

export type Fotograma = {
  tarea_id: string;
  id: string;
  /** sin `url` cuando es sensible y conduce Naru */
  url: string | null;
  ancho: number;
  alto: number;
  tomado: number;
  sensible: boolean;
  /** último clic, en fracción del ancho y del alto */
  cursor: { x: number; y: number } | null;
  /** la llave de la sesión para pedir `url` al enlace; solo en memoria (modo real) */
  cabeceras?: Record<string, string>;
};

export type TipoNecesidad = "secreto" | "codigo" | "app_externa" | "aprobacion" | "control" | "pregunta";

export type Necesidad = {
  id: string;
  tarea_id: string;
  tipo: TipoNecesidad;
  texto: string;
  opciones?: string[];
  app?: string;
  /** id de la aprobación que pide (contrato §2); la demo usa los de `datos/demo` */
  aprobacion_id?: string;
  caduca: number;
  recordar_en: number | null;
};

export type Tarea = {
  id: string;
  titulo: string;
  sitio: string;
  navegador: IdNavegador;
  estado: EstadoTarea;
  control: Control;
  paso_actual: Paso | null;
  necesidad: Necesidad | null;
  capacidades: Capacidades;
  /** posición en la cola o `null` */
  cola: number | null;
  iniciada: number;
  actualizada: number;
  plazo: PlazoTarea;
  /** motivo legible de `fallida` o `no_aprobada` (§4.9; añadido al contrato §2) */
  motivo?: string;
  faseWeb?: "abriendo" | "consulta" | "acceso" | "verificacion" | "comprobando" | "trabajando" | "cerrando" | "cerrada" | "cierre_pendiente" | "error";
  cajitaId?: string;
};

/* ---------- nombres que ve el usuario: el sitio, nunca el programa ---------- */

const NOMBRES_SITIO: Record<string, { en: string; nombre: string }> = {
  "intranet.example.org": { en: "en la intranet", nombre: "la intranet" },
  "campus.example.org": { en: "en el campus", nombre: "el campus" },
};

export function nombreSitio(sitio: string): { en: string; nombre: string } {
  return NOMBRES_SITIO[sitio] ?? { en: `en ${sitio}`, nombre: sitio };
}

/** Una tarea está viva mientras no ha terminado ni espera turno. */
export function tareaViva(t: Tarea): boolean {
  return t.estado === "trabajando" || t.estado === "esperandote";
}

export function tareaCerrada(t: Tarea): boolean {
  return t.estado === "hecha" || t.estado === "parada" || t.estado === "no_aprobada" || t.estado === "fallida";
}

/** Un fotograma es «en directo» si tiene menos de 5 s (§4.3). */
export const DIRECTO_MS = 5000;

/* ---------- demo: fotogramas locales y guion ---------- */

/** Las `url` de la demo apuntan a imágenes del paquete: `demo:<nombre>`. */
export const FOTOS_DEMO = {
  "raco-inicio": require("../../assets/navegador/raco-inicio.png") as number,
  "raco-asignatura": require("../../assets/navegador/raco-asignatura.png") as number,
  "raco-entregas": require("../../assets/navegador/raco-entregas.png") as number,
  "raco-entrega": require("../../assets/navegador/raco-entrega.png") as number,
  "raco-entrega-movil": require("../../assets/navegador/raco-entrega-movil.png") as number,
  "raco-login-movil": require("../../assets/navegador/raco-login-movil.png") as number,
} as const;
export type FotoDemo = keyof typeof FOTOS_DEMO;

/** Tamaño de cada fotograma: los de escritorio 4:3; los móviles, 3:4 (viewport emulado mientras controlas). */
export const TAMANO_FOTO: Record<FotoDemo, { ancho: number; alto: number }> = {
  "raco-inicio": { ancho: 960, alto: 720 },
  "raco-asignatura": { ancho: 960, alto: 720 },
  "raco-entregas": { ancho: 960, alto: 720 },
  "raco-entrega": { ancho: 960, alto: 720 },
  "raco-entrega-movil": { ancho: 750, alto: 1000 },
  "raco-login-movil": { ancho: 750, alto: 1000 },
};

/** Botones irreversibles de cada fotograma, en fracciones (demo del modo «tú conduces»). */
export type Objetivo = { x: number; y: number; w: number; h: number; etiqueta: "Entregar" | "Enviar" | "Pagar" | "Borrar"; aprobacion: string };
export const OBJETIVOS_DEMO: Partial<Record<FotoDemo, Objetivo[]>> = {
  "raco-entrega-movil": [{ x: 0.064, y: 0.76, w: 0.872, h: 0.1, etiqueta: "Entregar", aprobacion: "lab8" }],
};

export function fuenteFotograma(url: string | null, cabeceras?: Record<string, string>): number | { uri: string; headers?: Record<string, string> } | null {
  if (!url) return null;
  if (url.startsWith("demo:")) return FOTOS_DEMO[url.slice(5) as FotoDemo] ?? null;
  return cabeceras ? { uri: url, headers: cabeceras } : { uri: url };
}

export const ORDENADOR_DEMO: Ordenador = {
  id: "caja",
  nombre: "Tu ordenador",
  enlace: "https://portatil-de-marta.tail0000.ts.net",
  navegadores: { secre: "ocupado", helium: "listo", escritorio: "listo" },
};

/** Nombres que ve el usuario para cada navegador: el sitio o el uso, nunca el programa. */
export const NOMBRE_NAVEGADOR: Record<IdNavegador, string> = { secre: "Navegador de la secre", helium: "Tus cuentas", escritorio: "Escritorio" };

export const ID_TAREA = "t-lab8";
export const ID_COLA = "t-atenea";
/** La aprobación irreversible de la tarea de la intranet: parar la anula y quita su Deshacer. */
export const APROBACION_TAREA: IdAprobacion = "lab8";

export const TAREA_BASE: Tarea = {
  id: ID_TAREA,
  titulo: "Entregar la práctica del Lab 8",
  sitio: "intranet.example.org",
  navegador: "secre",
  estado: "trabajando",
  control: "naru",
  paso_actual: null,
  necesidad: null,
  capacidades: { ver_en_directo: true, tomar_control: true },
  cola: null,
  iniciada: 0,
  actualizada: 0,
  plazo: { fecha: `${dia(1)}, 12:00`, fuente: "Intranet", plazo_confirmado: true },
};

export const TAREA_COLA: Tarea = {
  id: ID_COLA,
  titulo: "Mirar tus entregas del campus",
  sitio: "campus.example.org",
  navegador: "secre",
  estado: "en_cola",
  control: "naru",
  paso_actual: null,
  necesidad: null,
  capacidades: { ver_en_directo: true, tomar_control: true },
  cola: 1,
  iniciada: 0,
  actualizada: 0,
  plazo: null,
};

/** Frases de los pasos de la tarea de la intranet, en orden. */
export const FRASES = [
  "Abriendo la intranet…",
  "Entrando en APRNS…",
  "Iniciando sesión en la universidad…",
  "Abriendo Entregas…",
  "Buscando la entrega del Lab 8…",
  "Adjuntando tu práctica…",
  "Entregando la práctica del Lab 8…",
] as const;

export type IdEscena =
  | "abriendo"
  | "asignatura"
  | "secreto"
  | "codigo"
  | "app_externa"
  | "entregas"
  | "antiguo"
  | "pregunta"
  | "control"
  | "control_helium"
  | "tu"
  | "tu_sensible"
  | "nadie"
  | "tras_devolver"
  | "compromiso"
  | "aprobacion"
  | "varias"
  | "sinconexion"
  | "entregando"
  | "hecha"
  | "siguiente"
  | "parada"
  | "no_aprobada"
  | "fallida";

type NecesidadEscena = Omit<Necesidad, "id" | "tarea_id" | "caduca" | "recordar_en"> & { caducaMin: number };

/**
 * Un estado del guion, descrito de forma declarativa. El proveedor lo convierte en tareas,
 * pasos y fotograma con la hora de cuando se aplica.
 */
export type Escena = {
  id: IdEscena;
  /** nombre en el menú de demo */
  nombre: string;
  sub: string;
  /** cuánto dura al reproducir el guion; `0` = espera a que hagas algo */
  ms: number;
  estado: EstadoTarea;
  control?: Control;
  /** demo: la misma tarea marcada como de Helium, para enseñar Face ID */
  navegador?: IdNavegador;
  /** índice en FRASES del paso actual */
  paso: number;
  necesidad?: NecesidadEscena;
  foto: FotoDemo | null;
  sensible?: boolean;
  /** segundos que tiene el último fotograma; 0 = en directo */
  edad?: number;
  cursor?: { x: number; y: number };
  /** hay algo irreversible a medio hacer en la página: no se puede tomar el control */
  compromiso?: boolean;
  cola: "en_cola" | "trabajando";
  conexion?: "sin_conexion";
  /** aprobaciones del mazo de siempre que salen en esta escena */
  aprobaciones?: IdAprobacion[];
  motivo?: string;
};

const CONTROL: NecesidadEscena = { tipo: "control", texto: "La intranet me pide un captcha. Resuélvelo tú y te lo devuelvo.", caducaMin: 120 };

export const ESCENAS: Escena[] = [
  { id: "abriendo", nombre: "Trabajando · abriendo la intranet", sub: "Paso 1, en directo", ms: 3000, estado: "trabajando", paso: 0, foto: "raco-inicio", cursor: { x: 0.12, y: 0.22 }, cola: "en_cola" },
  { id: "asignatura", nombre: "Trabajando · APRNS", sub: "Paso 2, punto del cursor", ms: 3000, estado: "trabajando", paso: 1, foto: "raco-asignatura", cursor: { x: 0.55, y: 0.5 }, cola: "en_cola" },
  {
    id: "secreto",
    nombre: "Te necesito · iniciar sesión",
    sub: "Tarjeta de secreto con «Guardar para la próxima vez»",
    ms: 4000,
    estado: "esperandote",
    paso: 2,
    necesidad: { tipo: "secreto", texto: "Iniciar sesión en la intranet", caducaMin: 60 },
    foto: "raco-inicio",
    sensible: true,
    cola: "en_cola",
  },
  {
    id: "codigo",
    nombre: "Te necesito · código",
    sub: "Campo numérico con la cuenta atrás de 5 min",
    ms: 4000,
    estado: "esperandote",
    paso: 2,
    necesidad: { tipo: "codigo", texto: "Código de verificación de la universidad", caducaMin: 5 },
    foto: "raco-inicio",
    sensible: true,
    cola: "en_cola",
  },
  {
    id: "app_externa",
    nombre: "Te necesito · otra app",
    sub: "«Abre la app y aprueba»",
    ms: 4000,
    estado: "esperandote",
    paso: 2,
    necesidad: { tipo: "app_externa", texto: "Abre la app y aprueba", app: "Microsoft Authenticator", caducaMin: 5 },
    foto: "raco-inicio",
    sensible: true,
    cola: "en_cola",
  },
  { id: "entregas", nombre: "Trabajando · Entregas", sub: "En directo", ms: 3000, estado: "trabajando", paso: 3, foto: "raco-entregas", cursor: { x: 0.4, y: 0.32 }, cola: "en_cola" },
  { id: "antiguo", nombre: "Trabajando · «Hace 12 s»", sub: "Sin fotograma nuevo en 5 s", ms: 3000, estado: "trabajando", paso: 4, foto: "raco-entregas", edad: 12, cola: "en_cola" },
  {
    id: "pregunta",
    nombre: "Te necesito · pregunta",
    sub: "Burbuja con respuestas rápidas",
    ms: 4000,
    estado: "esperandote",
    paso: 4,
    necesidad: { tipo: "pregunta", texto: "Tienes dos versiones del Lab 8. ¿Cuál entrego?", opciones: ["lab8-final.pdf", "lab8-v2.pdf"], caducaMin: 120 },
    foto: "raco-entrega",
    cola: "en_cola",
  },
  { id: "control", nombre: "Te necesito · tomar el control", sub: "Tarjeta con «Tomar el control» en el acento", ms: 4000, estado: "esperandote", paso: 4, necesidad: CONTROL, foto: "raco-entrega", cola: "en_cola" },
  {
    id: "control_helium",
    nombre: "Te necesito · control con Face ID",
    sub: "La tarea marcada como de tus cuentas (Helium)",
    ms: 0,
    estado: "esperandote",
    navegador: "helium",
    paso: 4,
    necesidad: CONTROL,
    foto: "raco-entrega",
    cola: "en_cola",
  },
  { id: "tu", nombre: "Tienes el control", sub: "Modo «tú conduces» con la página móvil", ms: 4000, estado: "trabajando", control: "tu", paso: 4, foto: "raco-entrega-movil", cola: "en_cola" },
  {
    id: "tu_sensible",
    nombre: "Tienes el control · pantalla sensible",
    sub: "Tapa que se destapa solo en este modo",
    ms: 0,
    estado: "trabajando",
    control: "tu",
    paso: 2,
    foto: "raco-login-movil",
    sensible: true,
    cola: "en_cola",
  },
  {
    id: "nadie",
    nombre: "Nadie tiene el control",
    sub: "«¿Sigo yo?» con «Sí, sigue» y «Lo hago yo»",
    ms: 0,
    estado: "esperandote",
    control: "nadie",
    paso: 4,
    necesidad: { tipo: "control", texto: "¿Sigo yo?", caducaMin: 120 },
    foto: "raco-entrega-movil",
    edad: 300,
    cola: "en_cola",
  },
  { id: "tras_devolver", nombre: "Trabajando · tras devolver", sub: "Sigue la secre", ms: 3000, estado: "trabajando", paso: 4, foto: "raco-entrega", cursor: { x: 0.3, y: 0.32 }, cola: "en_cola" },
  {
    id: "compromiso",
    nombre: "Trabajando · control bloqueado",
    sub: "«Espera a que la secre te pida aprobación»",
    ms: 3000,
    estado: "trabajando",
    paso: 5,
    foto: "raco-entrega",
    cursor: { x: 0.62, y: 0.42 },
    compromiso: true,
    cola: "en_cola",
  },
  {
    id: "aprobacion",
    nombre: "Te necesito · aprobación",
    sub: "Entregar el Lab 8 en el mazo, con Deshacer",
    ms: 0,
    estado: "esperandote",
    paso: 5,
    necesidad: { tipo: "aprobacion", texto: "Entregar la práctica del Lab 8", aprobacion_id: "lab8", caducaMin: 10 },
    foto: "raco-entrega",
    compromiso: true,
    cola: "en_cola",
    aprobaciones: ["lab8"],
  },
  {
    id: "varias",
    nombre: "Te necesito · dos a la vez",
    sub: "Código y correo en el mazo, «1 de 2»",
    ms: 0,
    estado: "esperandote",
    paso: 2,
    necesidad: { tipo: "codigo", texto: "Código de verificación de la universidad", caducaMin: 5 },
    foto: "raco-inicio",
    sensible: true,
    cola: "en_cola",
    aprobaciones: ["aprns"],
  },
  { id: "sinconexion", nombre: "Sin conexión con tu ordenador", sub: "La secre dormida y navegador sin imagen", ms: 0, estado: "trabajando", paso: 3, foto: "raco-entregas", edad: 40, cola: "en_cola", conexion: "sin_conexion" },
  { id: "entregando", nombre: "Trabajando · entregando", sub: "Tras aprobar; acaba al vencer el Deshacer", ms: 0, estado: "trabajando", paso: 6, foto: "raco-entrega", compromiso: true, cola: "en_cola" },
  { id: "hecha", nombre: "Hecha", sub: "La secre contenta, resultado con su fuente", ms: 4000, estado: "hecha", paso: 6, foto: null, cola: "en_cola" },
  { id: "siguiente", nombre: "Empieza la de la cola", sub: "El campus sin fotograma todavía", ms: 0, estado: "hecha", paso: 6, foto: null, cola: "trabajando" },
  { id: "parada", nombre: "Parada", sub: "«Has parado la tarea · Volver a intentarlo»", ms: 0, estado: "parada", control: "nadie", paso: 4, foto: null, cola: "en_cola" },
  { id: "no_aprobada", nombre: "No aprobada", sub: "Al decir «No entregar»", ms: 0, estado: "no_aprobada", control: "nadie", paso: 5, foto: null, cola: "en_cola" },
  { id: "fallida", nombre: "Falló", sub: "Con un motivo legible", ms: 0, estado: "fallida", control: "nadie", paso: 3, foto: null, cola: "en_cola", motivo: "La intranet no responde desde hace 2 min" },
];

/** Orden del guion automático; se para en la aprobación y en la entrega hasta que vence el Deshacer. */
export const GUION: IdEscena[] = [
  "abriendo",
  "asignatura",
  "secreto",
  "codigo",
  "app_externa",
  "entregas",
  "antiguo",
  "pregunta",
  "control",
  "tu",
  "tras_devolver",
  "compromiso",
  "aprobacion",
  "entregando",
  "hecha",
  "siguiente",
];

export function escena(id: IdEscena): Escena {
  const e = ESCENAS.find((x) => x.id === id);
  if (!e) throw new Error(`escena desconocida: ${id}`);
  return e;
}

/* ---------- demo: historial de la hoja de actividad, cuentas y credenciales ---------- */

/** Tareas recientes ya cerradas, con sus pasos; los de subagentes se pliegan bajo «Subagente 1». */
export type TareaReciente = { tarea: Tarea; cuando: string; pasos: Omit<Paso, "tarea_id" | "empezado">[] };

const reciente = (id: string, titulo: string, sitio: string, estado: EstadoTarea, motivo?: string): Tarea => ({
  ...TAREA_BASE,
  id,
  titulo,
  sitio,
  estado,
  control: "nadie",
  motivo,
  plazo: null,
});

export const TAREAS_RECIENTES: TareaReciente[] = [
  {
    tarea: reciente("r-lab9", "Descargar el enunciado del Lab 9", "intranet.example.org", "hecha"),
    cuando: "Hoy a las 17:12",
    pasos: [
      { n: 1, frase: "Abrí la intranet", sitio: "intranet.example.org", segundos: 3, resultado: "ok", agente: "principal" },
      { n: 2, frase: "Busqué el enunciado en APRNS", sitio: "intranet.example.org", segundos: 6, resultado: "ok", agente: "principal" },
      { n: 3, frase: `Comprobé que era la versión del ${dia(-1)}`, sitio: "intranet.example.org", segundos: 4, resultado: "ok", agente: "subagente 1" },
      { n: 4, frase: "Comparé con el del curso pasado", sitio: "intranet.example.org", segundos: 5, resultado: "ok", agente: "subagente 1" },
      { n: 5, frase: "Lo guardé en tu carpeta de APRNS", sitio: "intranet.example.org", segundos: 2, resultado: "ok", agente: "principal" },
    ],
  },
  {
    tarea: reciente("r-foro", "Responder en el foro de PAR", "campus.example.org", "no_aprobada", "Dijiste «No publicar»"),
    cuando: "Hoy a las 12:40",
    pasos: [
      { n: 1, frase: "Abrí el foro de PAR en el campus", sitio: "campus.example.org", segundos: 4, resultado: "ok", agente: "principal" },
      { n: 2, frase: "Redacté la respuesta", sitio: "campus.example.org", segundos: 9, resultado: "ok", agente: "principal" },
    ],
  },
  {
    tarea: reciente("r-notas", "Mirar las notas de CAP-GIA", "campus.example.org", "fallida", "El campus no respondió; no hubo resultado"),
    cuando: "Ayer a las 21:05",
    pasos: [
      { n: 1, frase: "Abrí el campus", sitio: "campus.example.org", segundos: 30, resultado: "error", agente: "principal" },
    ],
  },
];

/** Historial de aprobaciones que no sale del chat de hoy. */
export const APROBACIONES_PASADAS: { titulo: string; estado: "Enviada" | "Rechazada" | "Deshecha" | "Caducada"; cuando: string }[] = [
  { titulo: "Correo a la secretaría de la facultad", estado: "Deshecha", cuando: "Hoy a las 12:10" },
  { titulo: "Respuesta en el foro de PAR", estado: "Rechazada", cuando: "Hoy a las 12:41" },
  { titulo: "Correo al grupo de PAR", estado: "Caducada", cuando: "Ayer a las 19:31" },
  { titulo: "Entrega del Lab 7 en la intranet", estado: "Enviada", cuando: `${dia(-2).charAt(0).toUpperCase()}${dia(-2).slice(1)} a las 23:02` },
];

export const CUENTAS_DEMO: (Cuenta & { ilus: "universidad" | "libros" | "correo" | "agenda" | "archivo" })[] = [
  { servicio: "Intranet", via: "sesion", sesion: "iniciada", ilus: "universidad" },
  { servicio: "Campus virtual", via: "ambas", sesion: "caducada", ilus: "libros" },
  { servicio: "Correo de la universidad", via: "api", sesion: "iniciada", ilus: "correo" },
  { servicio: "Google Calendar", via: "api", sesion: "iniciada", ilus: "agenda" },
  { servicio: "GitHub", via: "api", sesion: "iniciada", ilus: "archivo" },
];

export const CREDENCIALES_DEMO: Credencial[] = [
  { id: "c-upc", sitio: "upc.edu", usuario: "marta.lopez", ultimo_uso: { tarea_id: "r-notas", en: Date.now() - 2 * 3600_000 } },
  { id: "c-seguro", sitio: "miseguro.es", usuario: "marta.lopez", ultimo_uso: null },
  { id: "c-renfe", sitio: "renfe.com", usuario: "marta.lopez", ultimo_uso: { tarea_id: "r-tren", en: Date.now() - 3 * 86400_000 } },
];
