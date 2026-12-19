/**
 * Cuánto texto de una burbuja «en curso» se enseña en cada fotograma.
 *
 * El enlace manda el texto entero del segmento a saltos (cada ~0,8 s). La
 * burbuja no lo pinta de golpe: lo revela a velocidad constante, la justa para
 * acabar `CIERRE_MS` después de que llegó cada trozo. Si llega más a medias,
 * la velocidad se recalcula con lo que falta. Puro, para poder probarlo.
 */

export const CIERRE_MS = 200;
/** Velocidad mínima (caracteres por ms): lo poco que falta tampoco se arrastra. */
const MINIMA = 0.06;
/** Una palabra más larga que esto (una URL) se parte para no quedarse parada. */
const PALABRA_MAX = 24;

/** `n`: caracteres revelados (con decimales); `v`: caracteres/ms; `para`: el objetivo con el que se calculó `v`. */
export type Revelado = { n: number; v: number; para: number };

export function revelar(r: Revelado, objetivo: number, dtMs: number): Revelado {
  if (objetivo <= r.n) return { n: objetivo, v: 0, para: objetivo };
  const v = objetivo !== r.para || r.v <= 0 ? Math.max(MINIMA, (objetivo - r.n) / CIERRE_MS) : r.v;
  const n = Math.min(objetivo, r.n + Math.max(1, v * Math.max(0, dtMs)));
  return { n, v, para: objetivo };
}

/** Desde dónde seguir revelando si el texto cambió: lo común con lo de antes, sin pasar de lo ya enseñado. */
export function inicioRevelado(antes: string, ahora: string, mostrado: number): number {
  const tope = Math.min(antes.length, ahora.length, mostrado);
  let i = 0;
  while (i < tope && antes.charCodeAt(i) === ahora.charCodeAt(i)) i++;
  return i;
}

const esEspacio = (c: number) => c === 32 || c === 10 || c === 9 || c === 13;
const esAlto = (c: number) => c >= 0xd800 && c <= 0xdbff;

/** Dónde cortar lo visible cerca de `n`: al final de la palabra en curso (o de un emoji), nunca a medias. */
export function corteVisible(texto: string, n: number): number {
  let i = Math.max(0, Math.min(texto.length, Math.floor(n)));
  if (i === 0 || i >= texto.length) return i;
  if (esAlto(texto.charCodeAt(i - 1))) i++;
  const limite = Math.min(texto.length, i + PALABRA_MAX);
  let j = i;
  while (j < limite && !esEspacio(texto.charCodeAt(j)) && !esEspacio(texto.charCodeAt(j - 1))) j++;
  if (j < limite || j === texto.length) return j;
  return esAlto(texto.charCodeAt(i - 1)) ? i + 1 : i;
}
