/**
 * Onboarding de lasecre (maqueta `docs/lasecre/maquetas/onboarding.html`, martes 15 de
 * diciembre de 2026): un quiz de 5 preguntas tras emparejar y, al final, la primera victoria
 * («Esta semana»). La pregunta 3 es el mapa de conexiones: cada nodo se enciende solo cuando el
 * ordenador detecta la cuenta. Los nodos los publica el ordenador (los del núcleo y los de cada
 * módulo instalado); la app no pone instituciones a mano. Contrato en
 * `docs/lasecre/contratos-app.md` § 2. Puro, para probarlo en Node.
 */
import type { AvisoApi, PlazoApi } from "../api/tipos";
import { diasEntre, fechaPlazo, leerFecha, textoPlano } from "./adaptar";

export type Dedicacion = "estudio" | "trabajo" | "las_dos";
export type Primero = "plazos" | "correo" | "organizar" | "otro";
export type Perfil = { nombre?: string; dedicacion?: Dedicacion; primero?: Primero; tecnico?: boolean };

/** Los del núcleo; un módulo puede publicar cualquier otro id. */
export type NodoNucleo = "ordenador" | "modelo" | "correo" | "calendario" | "github";
export type NodoId = string;
export type EstadoNodo = "apagado" | "conectando" | "encendido" | "error";
export type TipoConectar = "oauth" | "clave" | "web" | "ordenador";
/** Lo que se cuenta en la hoja de un nodo: qué lee, qué no hace sin ti, dónde se guarda. */
export type FichaNodo = { titulo: string; resumen: string; lee: string; nunca: string; guarda: string; pie: string };
export type Nodo = {
  id: NodoId;
  estado: EstadoNodo;
  detalle?: string;
  requerido: boolean;
  conectar?: { tipo: TipoConectar };
  /** cómo se llama; los del núcleo lo tienen por defecto, los de un módulo lo traen */
  nombre?: string;
  /** de qué módulo sale: solo para saber que no es del núcleo */
  modulo?: string;
  /** el icono que pide el módulo (uno de los de la app; si no, un enchufe) */
  icono?: string;
  /** la secre lo propone para tu perfil (lo decide el ordenador) */
  recomendado?: boolean;
  /** la frase mientras se espera («Esperando a que entres en …») */
  espera?: string;
  ficha?: Partial<FichaNodo>;
};

export const NUCLEO: readonly NodoNucleo[] = ["ordenador", "modelo", "correo", "calendario", "github"];
const ES_NUCLEO = new Set<string>(NUCLEO);

const NOMBRE_NUCLEO: Record<NodoNucleo, string> = {
  ordenador: "Tu ordenador",
  modelo: "Modelo",
  correo: "Correo",
  calendario: "Calendario",
  github: "GitHub",
};

/** El nombre de un nodo: el que manda el ordenador, el del núcleo o, si no, su id con mayúscula. */
export function nombreNodo(n: Pick<Nodo, "id" | "nombre">): string {
  if (n.nombre?.trim()) return n.nombre.trim();
  if (ES_NUCLEO.has(n.id)) return NOMBRE_NUCLEO[n.id as NodoNucleo];
  return n.id.charAt(0).toUpperCase() + n.id.slice(1);
}

export const CLAVE_ONBOARDING = "lasecre.onboarding.v1";
export const PASOS = 5;

/* ---------- preguntas ---------- */

export const OPCIONES_DEDICACION: { id: Dedicacion; titulo: string; sub: string }[] = [
  { id: "estudio", titulo: "Estudio", sub: "Clases, entregas y exámenes" },
  { id: "trabajo", titulo: "Trabajo", sub: "Reuniones, correo y encargos" },
  { id: "las_dos", titulo: "Las dos", sub: "Un poco de cada" },
];

export const OPCIONES_PRIMERO: { id: Primero; titulo: string; sub: string }[] = [
  { id: "plazos", titulo: "Que no se me pase nada", sub: "Plazos, entregas y fechas, con su fuente" },
  { id: "correo", titulo: "Estar al día con el correo", sub: "Lo que pide respuesta, primero" },
  { id: "organizar", titulo: "Organizar mi semana", sub: "Calendario, tareas y recordatorios" },
  { id: "otro", titulo: "Otra cosa", sub: "Te lo cuento en el chat" },
];

export function tituloPaso(paso: number, p: Perfil): string {
  if (paso === 1) return "¿Cómo te llamo?";
  if (paso === 2) return p.nombre?.trim() ? `¿A qué te dedicas, ${p.nombre.trim()}?` : "¿A qué te dedicas?";
  if (paso === 3) return "¿Qué conecto?";
  if (paso === 4) return "¿En qué te ayudo primero?";
  return "¿Eres de perfil técnico?";
}

export function subtituloPaso(paso: number, p: Perfil): string {
  if (paso === 1) return "Así te hablo yo. Puedes cambiarlo cuando quieras.";
  if (paso === 2) return "";
  if (paso === 3)
    return p.dedicacion === "estudio" || p.dedicacion === "las_dos"
      ? "Toca una pieza para conectarla. Te marco las que te sirven para estudiar."
      : "Toca una pieza para conectarla. Se enciende sola cuando esté lista.";
  if (paso === 4) return "Empiezo por ahí y lo demás lo vamos viendo.";
  return "Si algo se rompe, así sé cómo contártelo.";
}

/** Si se puede pasar a la siguiente. Solo el nombre, el ordenador y el modelo son imprescindibles. */
export function puedeSeguir(paso: number, p: Perfil, nodos: readonly Nodo[]): boolean {
  if (paso === 1) return !!p.nombre?.trim();
  if (paso === 2) return !!p.dedicacion;
  if (paso === 3) return nodos.filter((n) => n.requerido).every((n) => n.estado === "encendido");
  if (paso === 4) return !!p.primero;
  return p.tecnico !== undefined;
}

/** Lo que dice el pie del mapa. */
export function pieMapa(nodos: readonly Nodo[]): string {
  const faltan = nodos.filter((n) => n.requerido && n.estado !== "encendido");
  if (faltan.length === 0) return "Lo justo para empezar. Lo demás, cuando quieras.";
  const nombres = faltan.map((n) => (n.id === "ordenador" ? "tu ordenador" : ES_NUCLEO.has(n.id) ? `el ${nombreNodo(n).toLowerCase()}` : nombreNodo(n)));
  return `Me falta ${nombres.join(" y ")} para empezar.`;
}

/**
 * Qué nodos te propone la secre. Los del núcleo, por lo que has contestado; los de un módulo,
 * porque el ordenador los marca (`recomendado`) según lo que tiene instalado y tu perfil.
 */
export function recomendados(p: Perfil, nodos: readonly Nodo[] = []): Set<NodoId> {
  const r = new Set<NodoId>(["correo"]);
  if (p.dedicacion === "trabajo" || p.dedicacion === "las_dos" || p.primero === "organizar" || p.primero === "plazos") r.add("calendario");
  if (p.tecnico) r.add("github");
  for (const n of nodos) if (n.recomendado) r.add(n.id);
  return r;
}

/** La línea bajo el nombre del nodo en el mapa. */
export function subNodo(n: Nodo, p: Perfil, luego: ReadonlySet<NodoId>, nodos: readonly Nodo[] = []): string {
  if (n.estado === "encendido") return n.detalle || "Conectado";
  if (n.estado === "conectando") return "Esperando…";
  if (n.estado === "error") return "No ha ido; toca para reintentar";
  if (luego.has(n.id)) return "Luego";
  if (n.requerido) return "Hace falta";
  if (n.detalle) return n.detalle;
  return recomendados(p, nodos).has(n.id) ? "Toca para conectar" : "Opcional";
}

/**
 * El código de dispositivo de GitHub en el `detalle` que da el ordenador al conectar
 * (`gh auth login --web`: «Código ABCD-1234»). Hay que enseñarlo antes de abrir
 * github.com/login/device, que lo pide. Sin código, `null`.
 */
export function codigoDispositivo(detalle: string | null | undefined): string | null {
  const m = /c[oó]digo\s*:?\s*([A-Z0-9]{4}-[A-Z0-9]{4})\b/i.exec(detalle ?? "");
  return m?.[1] ? m[1].toUpperCase() : null;
}

/** El texto de un fallo al conectar: el que da el ordenador (p. ej. el 409 «Falta gh…»), si lo hay. */
export function textoFalloConexion(e: unknown): string {
  const m = e instanceof Error ? e.message.trim() : "";
  return m || "No he podido conectarlo. Prueba otra vez.";
}

/** Lo mínimo antes de oír al ordenador: el núcleo, sin ningún módulo. */
export function nodosIniciales(): Nodo[] {
  return [
    { id: "ordenador", estado: "encendido", detalle: "Emparejado", requerido: true },
    { id: "modelo", estado: "apagado", requerido: true, conectar: { tipo: "clave" } },
    { id: "correo", estado: "apagado", requerido: false, conectar: { tipo: "oauth" } },
    { id: "calendario", estado: "apagado", requerido: false, conectar: { tipo: "oauth" } },
    { id: "github", estado: "apagado", requerido: false, conectar: { tipo: "oauth" } },
  ];
}

const ES_ESTADO = new Set<string>(["apagado", "conectando", "encendido", "error"]);
const ES_TIPO = new Set<string>(["oauth", "clave", "web", "ordenador"]);
const texto = (x: unknown): string | undefined => (typeof x === "string" && x.trim() ? x.trim() : undefined);

/** Un nodo del backend (`GET /api/onboarding` o el evento SSE `conexion`); `null` si no sirve. */
export function leerNodo(x: unknown): Nodo | null {
  if (!x || typeof x !== "object") return null;
  const o = x as Record<string, unknown>;
  if (typeof o.id !== "string" || !/^[a-z0-9][a-z0-9_.:-]{0,40}$/i.test(o.id) || typeof o.estado !== "string" || !ES_ESTADO.has(o.estado)) return null;
  const n: Nodo = { id: o.id, estado: o.estado as EstadoNodo, requerido: o.requerido === true };
  const detalle = texto(o.detalle);
  if (detalle) n.detalle = detalle;
  const c = o.conectar as { tipo?: unknown } | undefined;
  if (c && typeof c.tipo === "string" && ES_TIPO.has(c.tipo)) n.conectar = { tipo: c.tipo as TipoConectar };
  const nombre = texto(o.nombre);
  if (nombre) n.nombre = nombre;
  const modulo = texto(o.modulo);
  if (modulo) n.modulo = modulo;
  const icono = texto(o.icono);
  if (icono) n.icono = icono;
  if (o.recomendado === true) n.recomendado = true;
  const espera = texto(o.espera);
  if (espera) n.espera = espera;
  if (o.ficha && typeof o.ficha === "object") {
    const f = o.ficha as Record<string, unknown>;
    const ficha: Partial<FichaNodo> = {};
    for (const k of ["titulo", "resumen", "lee", "nunca", "guarda", "pie"] as const) {
      const v = texto(f[k]);
      if (v) ficha[k] = v;
    }
    if (Object.keys(ficha).length) n.ficha = ficha;
  }
  return n;
}

/** Cambia un nodo (o lo añade al final si es nuevo) y dice si acaba de encenderse. */
export function aplicarNodo(nodos: readonly Nodo[], nuevo: Nodo): { nodos: Nodo[]; encendido: NodoId | null } {
  const antes = nodos.find((n) => n.id === nuevo.id);
  const encendido = nuevo.estado === "encendido" && antes?.estado !== "encendido" ? nuevo.id : null;
  const fuera = antes ? nodos.map((n) => (n.id === nuevo.id ? { ...antes, ...nuevo } : n)) : [...nodos, nuevo];
  return { nodos: fuera, encendido };
}

/** El que se está conectando, para la línea que se dibuja y hacia dónde mira la secre. */
export function conectandoAhora(nodos: readonly Nodo[]): NodoId | null {
  return nodos.find((n) => n.estado === "conectando")?.id ?? null;
}

/** La frase mientras se espera. La de un módulo la trae el ordenador. */
export function esperaTexto(n: Nodo): string {
  if (n.espera) return n.espera;
  if (n.id === "correo" || n.id === "calendario") return "Esperando a que aceptes en Google…";
  if (n.id === "github") return "Esperando a que aceptes en GitHub…";
  if (n.id === "modelo") return "Esperando la clave en tu ordenador…";
  if (n.conectar?.tipo === "web") return `Esperando a que entres en ${nombreNodo(n)}…`;
  return "Esperando a tu ordenador…";
}

/* ---------- la hoja de cada nodo ---------- */

const NUNCA = "Entregar, enviar o borrar. Cada vez te lo pido en el iPhone.";

const FICHA_NUCLEO: Record<NodoNucleo, FichaNodo> = {
  ordenador: { titulo: "Tu ordenador", resumen: "Vivo en él. Este iPhone solo me habla.", lee: "Nada que no le pidas.", nunca: NUNCA, guarda: "Todo se queda en tu ordenador, no en la nube.", pie: "Ya estamos emparejados." },
  modelo: {
    titulo: "Modelo",
    resumen: "El que piensa por mí: tu cuenta de ChatGPT, Claude o Gemini, o uno que corra en tu ordenador.",
    lee: "Solo lo que le paso para responderte.",
    nunca: NUNCA,
    guarda: "La clave se queda en tu ordenador. Este iPhone no la ve.",
    pie: "Te lo pregunto en tu ordenador. Cuando esté, la pieza se enciende sola.",
  },
  correo: {
    titulo: "Correo",
    resumen: "Leo tu correo para decirte qué pide respuesta y qué trae fechas.",
    lee: "Remitente, asunto y texto de los correos de los últimos 30 días.",
    nunca: "Enviar ni borrar nada. Cada respuesta te la enseño antes.",
    guarda: "El permiso se queda en tu ordenador.",
    pie: "Te abro Google. Cuando aceptes, la pieza se enciende sola.",
  },
  calendario: {
    titulo: "Calendario",
    resumen: "Veo tus eventos para no proponerte nada encima de otra cosa.",
    lee: "Tus eventos y sus horas.",
    nunca: "Crear ni mover eventos sin que me digas que sí.",
    guarda: "El permiso se queda en tu ordenador.",
    pie: "Va con el mismo permiso de Google que el correo.",
  },
  github: {
    titulo: "GitHub",
    resumen: "Si algo se rompe, te preparo un issue con los detalles.",
    lee: "Los repositorios que elijas.",
    nunca: "Abrir el issue sin enseñártelo antes.",
    guarda: "El permiso se queda en tu ordenador.",
    pie: "Te abro GitHub. Cuando aceptes, la pieza se enciende sola.",
  },
};

/** La hoja de un nodo: lo que mande el ordenador encima de lo de siempre. */
export function fichaNodo(n: Pick<Nodo, "id" | "nombre" | "ficha">): FichaNodo {
  const base: FichaNodo = ES_NUCLEO.has(n.id)
    ? FICHA_NUCLEO[n.id as NodoNucleo]
    : {
        titulo: nombreNodo(n),
        resumen: "Una conexión que tiene instalada tu ordenador.",
        lee: "Lo que esta conexión le deja leer a tu ordenador.",
        nunca: NUNCA,
        guarda: "Tu usuario y tu contraseña se quedan en tu ordenador.",
        pie: "Te abro su acceso. Cuando entres, la pieza se enciende sola.",
      };
  return { ...base, ...n.ficha, titulo: n.ficha?.titulo ?? (n.nombre?.trim() || base.titulo) };
}

/** Dónde va cada nodo alrededor de la secre (unidades del radio): el ordenador arriba y los demás en corro. */
export function posicionNodos(ids: readonly NodoId[]): Record<NodoId, [number, number]> {
  const fuera: Record<NodoId, [number, number]> = {};
  const n = ids.length || 1;
  ids.forEach((id, i) => {
    const a = -Math.PI / 2 + (i * 2 * Math.PI) / n;
    fuera[id] = [Math.round(Math.cos(a) * 1000) / 1000, Math.round(Math.sin(a) * 1000) / 1000];
  });
  return fuera;
}

/* ---------- la primera victoria: «Esta semana» ---------- */

export type FilaSemana = { id: string; titulo: string; fecha: string; fuente: string; cuando: string; confirmado: boolean; hoy: boolean };
export type FilaRespuesta = { id: string; quien: string; texto: string; desde: string };

/** Plazos de los próximos 7 días sin entregar, con fecha entera y fuente. */
export function plazosSemana(plazos: readonly PlazoApi[], ahora: Date): FilaSemana[] {
  return plazos
    .filter((p) => !p.oculto && p.fecha && p.estado_entrega !== "entregada" && p.estado_entrega !== "declarada")
    .map((p) => ({ p, d: leerFecha(p.fecha!)?.d ?? null }))
    .filter((x): x is { p: PlazoApi; d: Date } => !!x.d && diasEntre(x.d, ahora) >= 0 && diasEntre(x.d, ahora) <= 7)
    .sort((a, b) => a.d.getTime() - b.d.getTime())
    .map(({ p, d }) => {
      const n = diasEntre(d, ahora);
      const asignatura = p.asignatura_nombre || p.asignatura_corta || p.asignatura;
      return {
        id: p.id,
        titulo: asignatura && !p.titulo.includes(asignatura) ? `${textoPlano(p.titulo)} · ${asignatura}` : textoPlano(p.titulo),
        fecha: fechaPlazo(p.fecha!, ahora) ?? "",
        fuente: `Fuente: ${p.fuente_nombre || p.fuente}${p.plazo_confirmado ? "" : " · Sin confirmar"}`,
        cuando: n === 0 ? "Hoy" : n === 1 ? "Mañana" : `En ${n} días`,
        confirmado: p.plazo_confirmado,
        hoy: n === 0,
      };
    });
}

/** Correos que piden respuesta, del más viejo al más nuevo (el que más espera, arriba). */
export function piden(avisos: readonly AvisoApi[], ahora: Date): FilaRespuesta[] {
  return avisos
    .filter((a) => a.pide_respuesta && !a.resuelto)
    .sort((a, b) => a.primera.localeCompare(b.primera))
    .map((a) => {
      const d = leerFecha(a.primera)?.d;
      const desde = d ? (fechaPlazo(a.primera, ahora) ?? "").replace(/,? a las \d+:\d+$/, "") : "";
      return { id: a.id, quien: textoPlano(a.de || "") || "Correo", texto: textoPlano(a.titulo_completo || a.titulo), desde: desde ? `Desde ${desde.charAt(0).toLowerCase()}${desde.slice(1)}` : "" };
    });
}

/** Si se enseña el quiz: solo con un backend que lo conoce y que no lo da por hecho. */
export function ensenarQuiz(o: { marcaLocal: boolean; servidor: "cargando" | "sin" | { hecho: boolean } }): boolean | null {
  if (o.marcaLocal) return false;
  if (o.servidor === "cargando") return null;
  if (o.servidor === "sin") return false;
  return !o.servidor.hecho;
}
