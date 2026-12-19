/**
 * «Color de la secre» (Apariencia): 16 colores elegidos a mano y un selector libre de tono y luz.
 * La cara sale blanca o tinta según lo que más contraste con el cuerpo. Puro, para probarlo en Node.
 */

export type ColorPaleta = { id: string; nombre: string; cuerpo: string };

/**
 * Tinta primero (negra en claro, blanca en oscuro). Los de los acentos de la app conservan su id y
 * su muestra, así lo guardado antes sigue igual. Ordenados por tono, para que la fila se lea.
 */
export const PALETA_SECRE: readonly ColorPaleta[] = [
  { id: "tinta", nombre: "Tinta", cuerpo: "#111112" },
  { id: "grafito", nombre: "Grafito", cuerpo: "#5B5F66" },
  { id: "rojo", nombre: "Rojo", cuerpo: "#C62828" },
  { id: "coral", nombre: "Coral", cuerpo: "#E8664F" },
  { id: "naranja", nombre: "Naranja", cuerpo: "#C2410C" },
  { id: "mostaza", nombre: "Mostaza", cuerpo: "#D9A21B" },
  { id: "oliva", nombre: "Oliva", cuerpo: "#6B7A2A" },
  { id: "verde", nombre: "Verde", cuerpo: "#2B7D6F" },
  { id: "turquesa", nombre: "Turquesa", cuerpo: "#1A9AA0" },
  { id: "cielo", nombre: "Cielo", cuerpo: "#5AA9E6" },
  { id: "azul", nombre: "Azul", cuerpo: "#006FDE" },
  { id: "indigo", nombre: "Índigo", cuerpo: "#4F46E5" },
  { id: "lavanda", nombre: "Lavanda", cuerpo: "#9C8CF0" },
  { id: "morado", nombre: "Morado", cuerpo: "#7E3AF2" },
  { id: "ciruela", nombre: "Ciruela", cuerpo: "#7A2E5A" },
  { id: "rosa", nombre: "Rosa", cuerpo: "#C2185B" },
];

const TINTA = "#111112";
const PAPEL = "#FFFFFF";

export const esHex = (x: string): boolean => /^#[0-9a-f]{6}$/i.test(x);

function canales(hex: string): [number, number, number] {
  const n = parseInt(hex.slice(1), 16);
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
}

/** Luminancia relativa (WCAG). */
export function luminancia(hex: string): number {
  const [r, g, b] = canales(hex).map((c) => {
    const v = c / 255;
    return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
  }) as [number, number, number];
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

export function contraste(a: string, b: string): number {
  const [x, y] = [luminancia(a), luminancia(b)].sort((m, n) => n - m) as [number, number];
  return (x + 0.05) / (y + 0.05);
}

/** La cara que más se lee sobre ese cuerpo: blanca o tinta. */
export function caraPara(cuerpo: string): string {
  return contraste(cuerpo, PAPEL) >= contraste(cuerpo, TINTA) ? PAPEL : TINTA;
}

/** HSL (h en grados, s y l de 0 a 1) a `#RRGGBB`. */
export function hslAHex(h: number, s: number, l: number): string {
  const hh = ((h % 360) + 360) % 360;
  const ss = Math.max(0, Math.min(1, s));
  const ll = Math.max(0, Math.min(1, l));
  const c = (1 - Math.abs(2 * ll - 1)) * ss;
  const x = c * (1 - Math.abs(((hh / 60) % 2) - 1));
  const m = ll - c / 2;
  const [r, g, b] = hh < 60 ? [c, x, 0] : hh < 120 ? [x, c, 0] : hh < 180 ? [0, c, x] : hh < 240 ? [0, x, c] : hh < 300 ? [x, 0, c] : [c, 0, x];
  const a = (v: number) =>
    Math.round((v + m) * 255)
      .toString(16)
      .padStart(2, "0");
  return `#${a(r)}${a(g)}${a(b)}`.toUpperCase();
}

/** `#RRGGBB` a HSL, para poner el selector libre donde está el color actual. */
export function hexAHsl(hex: string): { h: number; s: number; l: number } {
  const [r, g, b] = canales(hex).map((c) => c / 255) as [number, number, number];
  const max = Math.max(r, g, b);
  const min = Math.min(r, g, b);
  const l = (max + min) / 2;
  if (max === min) return { h: 0, s: 0, l };
  const d = max - min;
  const s = l > 0.5 ? d / (2 - max - min) : d / (max + min);
  const h = max === r ? ((g - b) / d + (g < b ? 6 : 0)) * 60 : max === g ? ((b - r) / d + 2) * 60 : ((r - g) / d + 4) * 60;
  return { h, s, l };
}

/** El selector libre mueve tono (0–360) y luz (0,25–0,75); la saturación queda alta para que tenga color. */
export const SATURACION_LIBRE = 0.68;
export const LUZ_MIN = 0.25;
export const LUZ_MAX = 0.75;

export function colorLibre(tono: number, luz: number): string {
  return hslAHex(tono, SATURACION_LIBRE, LUZ_MIN + (LUZ_MAX - LUZ_MIN) * Math.max(0, Math.min(1, luz)));
}

/** Dónde poner los dos tiradores para un color dado (0–1 cada uno). */
export function posicionLibre(hex: string): { tono: number; luz: number } {
  const { h, l } = hexAHsl(esHex(hex) ? hex : "#7A2E5A");
  return { tono: h / 360, luz: Math.max(0, Math.min(1, (l - LUZ_MIN) / (LUZ_MAX - LUZ_MIN))) };
}
