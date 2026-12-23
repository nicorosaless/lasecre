/**
 * Tokens de Naru: modo × acento, sacados tal cual de propuestas-ui-v7.html (ACC, .m-dark y .m-light).
 * Regla A-03: en oscuro el botón principal es la burbuja del usuario.
 */

export type Modo = "oscuro" | "claro";
export type AcentoId = "verde" | "azul" | "indigo" | "morado" | "rosa" | "naranja" | "rojo" | "mono";
export type FondoId = "liso" | "cabecera" | "olas" | "aurora";

type TonoAcento = {
  /** burbuja del usuario */
  bn: string;
  bnT: string;
  /** botón principal */
  b1: string;
  b1T: string;
  /** acento sobre fondo o tarjeta */
  acc: string;
  /** pulgar del interruptor encendido (A-02) */
  thumb?: string;
};

type Acento = { nombre: string; muestra: string | [string, string]; claro: TonoAcento; oscuro: TonoAcento };

export const ACENTOS: Record<AcentoId, Acento> = {
  verde: {
    nombre: "Verde",
    muestra: "#2B7D6F",
    claro: { bn: "#CDE8DF", bnT: "#111112", b1: "#276F64", b1T: "#FFFFFF", acc: "#23695D" },
    oscuro: { bn: "#2B7D6F", bnT: "#FFFFFF", b1: "#2B7D6F", b1T: "#FFFFFF", acc: "#5FBFA8" },
  },
  azul: {
    nombre: "Azul",
    // Burbuja del tema «Blue» de Muse (#B8DBFE) en los dos modos (13-12-2026). En oscuro
    // va con texto oscuro y, por A-03, el botón principal y el interruptor la siguen, con el
    // pulgar oscuro como en monocromo.
    muestra: "#B8DBFE",
    claro: { bn: "#B8DBFE", bnT: "#111112", b1: "#005ABF", b1T: "#FFFFFF", acc: "#0064D4" },
    oscuro: { bn: "#B8DBFE", bnT: "#111112", b1: "#B8DBFE", b1T: "#111112", acc: "#4B93FF", thumb: "#111112" },
  },
  indigo: {
    nombre: "Índigo",
    muestra: "#4F46E5",
    claro: { bn: "#DCDDFF", bnT: "#111112", b1: "#4338CA", b1T: "#FFFFFF", acc: "#4F46E5" },
    oscuro: { bn: "#4F46E5", bnT: "#FFFFFF", b1: "#4F46E5", b1T: "#FFFFFF", acc: "#A5B4FC" },
  },
  morado: {
    nombre: "Morado",
    muestra: "#7E3AF2",
    claro: { bn: "#EBDDFF", bnT: "#111112", b1: "#7E22CE", b1T: "#FFFFFF", acc: "#7E22CE" },
    oscuro: { bn: "#7E3AF2", bnT: "#FFFFFF", b1: "#7E3AF2", b1T: "#FFFFFF", acc: "#C4A5FF" },
  },
  rosa: {
    nombre: "Rosa",
    muestra: "#C2185B",
    claro: { bn: "#FFDDEB", bnT: "#111112", b1: "#BE185D", b1T: "#FFFFFF", acc: "#BE185D" },
    oscuro: { bn: "#C2185B", bnT: "#FFFFFF", b1: "#C2185B", b1T: "#FFFFFF", acc: "#F9A8D4" },
  },
  naranja: {
    nombre: "Naranja",
    muestra: "#C2410C",
    claro: { bn: "#FFE4CC", bnT: "#111112", b1: "#C2410C", b1T: "#FFFFFF", acc: "#C2410C" },
    oscuro: { bn: "#C2410C", bnT: "#FFFFFF", b1: "#C2410C", b1T: "#FFFFFF", acc: "#FDBA74" },
  },
  rojo: {
    nombre: "Rojo",
    muestra: "#C62828",
    claro: { bn: "#FFD9D9", bnT: "#111112", b1: "#B91C1C", b1T: "#FFFFFF", acc: "#B91C1C" },
    oscuro: { bn: "#C62828", bnT: "#FFFFFF", b1: "#C62828", b1T: "#FFFFFF", acc: "#FCA5A5" },
  },
  mono: {
    nombre: "Blanco y negro",
    muestra: ["#111111", "#FFFFFF"],
    claro: { bn: "#111112", bnT: "#FFFFFF", b1: "#111112", b1T: "#FFFFFF", acc: "#111112" },
    oscuro: { bn: "#FFFFFF", bnT: "#000000", b1: "#FFFFFF", b1T: "#000000", acc: "#FFFFFF", thumb: "#111112" },
  },
};

/** Blanco y negro primero: es el de por defecto (La persona, 2026-12-15). */
export const ORDEN_ACENTOS: AcentoId[] = ["mono", "verde", "azul", "indigo", "morado", "rosa", "naranja", "rojo"];

export const FONDOS: Record<FondoId, { nombre: string; nota: string }> = {
  liso: { nombre: "Liso", nota: "Negro puro en oscuro y #FCFCFC en claro. Es el fondo por defecto." },
  cabecera: { nombre: "Olas en cabecera", nota: "Las hebras viven detrás de la cara y se funden antes del primer mensaje." },
  olas: { nombre: "Olas", nota: "Hebras minerales en toda la pantalla, quietas." },
  aurora: { nombre: "Aurora", nota: "Mancha diagonal de pino a celadón, quieta." },
};
export const ORDEN_FONDOS: FondoId[] = ["liso", "cabecera", "olas", "aurora"];

type Superficies = {
  bg: string;
  bg85: string;
  bg0: string;
  veil: string;
  t1: string;
  t2: string;
  t3: string;
  glass: string;
  /** cristal casi transparente del cromo flotante (cara y botones de la cabecera) */
  glassSuave: string;
  /** filo fino del cristal suave cuando no hay Liquid Glass */
  glassBorde: string;
  menuBg: string;
  bs: string;
  card: string;
  cardShadow: boolean;
  quote: string;
  chip: string;
  sep: string;
  btn2: string;
  segOn: string;
  lens: string;
  togOff: string;
  pressBrightness: number;
  hot: string;
  warn: string;
  end: string;
  sheet: string;
  overlay: string;
  faceBg: string;
  lockBg: [string, string];
  /** alto contraste del texto sobre la isla, siempre oscura */
  islandT2: string;
};

const OSCURO: Superficies = {
  bg: "#000000",
  bg85: "rgba(0,0,0,0.85)",
  bg0: "rgba(0,0,0,0)",
  veil: "rgba(0,0,0,0.85)",
  t1: "#FFFFFF",
  t2: "rgba(242,247,255,0.53)",
  t3: "rgba(241,246,255,0.38)",
  glass: "rgba(56,56,56,0.8)",
  glassSuave: "rgba(56,56,56,0.28)",
  glassBorde: "rgba(255,255,255,0.14)",
  menuBg: "rgba(40,41,43,0.97)",
  bs: "#1F1F20",
  card: "#1F1F20",
  cardShadow: false,
  quote: "#28292B",
  chip: "#28292B",
  sep: "rgba(255,255,255,0.08)",
  btn2: "#28292B",
  segOn: "#3A3B3D",
  lens: "rgba(255,255,255,0.12)",
  togOff: "#39393D",
  pressBrightness: 0.9,
  hot: "#FA4758",
  warn: "#E9C46A",
  end: "#E7354A",
  sheet: "#1F1F20",
  overlay: "rgba(0,0,0,0.4)",
  faceBg: "#0E0F0F",
  lockBg: ["#101415", "#000000"],
  islandT2: "rgba(242,247,255,0.6)",
};

const CLARO: Superficies = {
  bg: "#FCFCFC",
  bg85: "rgba(252,252,252,0.85)",
  bg0: "rgba(252,252,252,0)",
  veil: "rgba(252,252,252,0.85)",
  t1: "#111112",
  t2: "rgba(0,4,9,0.59)",
  t3: "rgba(0,7,17,0.37)",
  glass: "rgba(255,255,255,0.76)",
  glassSuave: "rgba(255,255,255,0.34)",
  glassBorde: "rgba(0,0,0,0.08)",
  menuBg: "rgba(255,255,255,0.97)",
  bs: "#E9EAEB",
  card: "#FFFFFF",
  cardShadow: true,
  quote: "#F3F4F5",
  chip: "#FFFFFF",
  sep: "rgba(0,0,0,0.07)",
  btn2: "#F3F4F5",
  segOn: "#FFFFFF",
  lens: "rgba(0,0,0,0.06)",
  togOff: "#E3E4E6",
  pressBrightness: 0.975,
  hot: "#C01F37",
  warn: "#9A5B00",
  end: "#C01F37",
  sheet: "#FFFFFF",
  overlay: "rgba(0,0,0,0.1)",
  faceBg: "#EEF0F1",
  lockBg: ["#DDE4E7", "#F6F7F8"],
  islandT2: "rgba(242,247,255,0.6)",
};

/**
 * Barra del navegador: siempre oscura, con el texto claro, en los dos modos (§4.5).
 * Son las superficies del modo oscuro, no colores nuevos.
 */
export const BARRA_OSCURA = { bg: OSCURO.bg, t1: OSCURO.t1, t2: OSCURO.t2, boton: OSCURO.btn2, sep: OSCURO.sep } as const;

export type Tema = Superficies & {
  modo: Modo;
  acento: AcentoId;
  fondo: FondoId;
  bn: string;
  bnT: string;
  btn1: string;
  btn1T: string;
  acc: string;
  accSoft: string;
  togOn: string;
  togThumb: string;
  /** punto de la sección «Hoy» de Plazos: urgencia al 20 % (X-06, precalculado) */
  hotSoft: string;
};

export function conAlfa(hex: string, a: number): string {
  const n = parseInt(hex.slice(1), 16);
  return `rgba(${n >> 16},${(n >> 8) & 255},${n & 255},${a})`;
}

export function crearTema(modo: Modo, acento: AcentoId, fondo: FondoId): Tema {
  const s = modo === "oscuro" ? OSCURO : CLARO;
  const a = ACENTOS[acento][modo];
  return {
    ...s,
    modo,
    acento,
    fondo,
    bn: a.bn,
    bnT: a.bnT,
    btn1: a.b1,
    btn1T: a.b1T,
    acc: a.acc,
    accSoft: conAlfa(a.acc, 0.16),
    togOn: a.b1,
    togThumb: a.thumb ?? "#FFFFFF",
    hotSoft: conAlfa(s.hot, 0.2),
  };
}

/** Escala de radios (M-08). */
export const R = { cola: 6, baldosa: 10, campo: 16, tarjeta: 22, hoja: 24, compositor: 21 } as const;

/** Tiempos (M-10). */
export const T = { corto: 200, navegar: 240 } as const;

/**
 * Muelles de la app (vuelta de fluidez, 2026-12-15): con masa 1, sin rebote visible y sensibles a
 * la velocidad del dedo. `suave` para lo que se desliza (lente, pulgares, cajón); `pop` para lo
 * que aparece (avisos, menús, bocadillos).
 */
export const MUELLE = {
  // 2026-12-20: más firme (antes 26/220, ~500 ms en asentarse; ahora ~250 ms y sin rebote)
  suave: { damping: 38, stiffness: 400, mass: 1 },
  pop: { damping: 18, stiffness: 190, mass: 1 },
} as const;

/** Medidas del cromo (M-03, M-04). Alturas relativas al borde superior seguro. */
export const CROMO = {
  /**
   * Alto de la cabecera bajo la barra de estado. Es transparente: solo flotan los botones y la
   * cara en cristal (44 y 48 pt), y el hilo pasa por debajo.
   */
  cabecera: 62,
  /** Pie de los botones de la cabecera bajo el borde seguro (cara de 48 pt subida 2 pt). */
  botones: 46,
  /** Fundido de la banda de las listas bajo el pie de los botones. */
  fundido: 16,
  /** Fundido superior del chat: el hilo se desvanece bajo los botones. */
  fundidoChat: 80,
  tabsAbajo: 24,
  tabsAlto: 62,
  compositorAbajo: 96,
} as const;

/** Sombras elevation-01 y elevation-03 de Muse. */
export const SOMBRA = {
  e1: { shadowColor: "#111112", shadowOpacity: 0.08, shadowRadius: 8, shadowOffset: { width: 0, height: 2 } },
  e3: { shadowColor: "#111112", shadowOpacity: 0.16, shadowRadius: 16, shadowOffset: { width: 0, height: 6 } },
} as const;

/**
 * Claro con fondo gris (Bandeja v3, 2026-12-15: «había demasiado blanco»): tarjetas blancas
 * sobre #EFEFF1. De momento solo en la Bandeja; si se aprueba, pasa a ser el claro de todo.
 * En oscuro no cambia nada.
 */
export const GRIS_CLARO = "#EFEFF1";

export function conFondoGris(t: Tema): Tema {
  if (t.modo !== "claro") return t;
  return {
    ...t,
    bg: GRIS_CLARO,
    bg85: "rgba(239,239,241,0.88)",
    bg0: "rgba(239,239,241,0)",
    veil: "rgba(239,239,241,0.85)",
    chip: "#FFFFFF",
    sheet: GRIS_CLARO,
  };
}

/**
 * El fondo de cada pantalla en claro (martes 15 de diciembre de 2026): gris solo donde hay
 * tarjetas, para que se vean; donde todo es lista (Plazos, Ideas, Chat), blanco. En oscuro, igual.
 */
export type PantallaFondo = "bandeja" | "configuracion" | "espacios" | "plazos" | "ideas" | "chat";
export const FONDO_PANTALLA: Record<PantallaFondo, "gris" | "base"> = {
  bandeja: "gris",
  configuracion: "gris",
  espacios: "gris",
  plazos: "base",
  ideas: "base",
  chat: "base",
};
export function temaDePantalla(t: Tema, p: PantallaFondo): Tema {
  return FONDO_PANTALLA[p] === "gris" ? conFondoGris(t) : t;
}

/** Lo propio de la Bandeja v3 (borde fino de tarjeta, carril del segmentado, resaltado de la búsqueda). */
export function extraBandeja(t: Tema) {
  const claro = t.modo === "claro";
  return {
    borde: claro ? "rgba(0,0,0,0.07)" : "rgba(255,255,255,0.07)",
    carril: claro ? "#E2E2E5" : "#1F1F20",
    pulgar: claro ? "#FFFFFF" : "#3A3B3D",
    marca: claro ? "rgba(0,0,0,0.10)" : "rgba(255,255,255,0.22)",
    /** el aro del buscador activo: en oscuro, un gris tenue (el blanco entero gritaba) */
    aroBusqueda: claro ? t.t1 : "rgba(255,255,255,0.28)",
    sombra: claro ? { shadowColor: "#111112", shadowOpacity: 0.06, shadowRadius: 10, shadowOffset: { width: 0, height: 3 } } : null,
  };
}
