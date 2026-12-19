/** Cuentas del cromo, puras para probarlas sin React Native. Las de teclado corren en el hilo de UI. */

/** Pulgar del segmentado: un hueco entero desde el primer fotograma; `null` hasta medir. */
export function pulgarSegmentado(anchoTotal: number, n: number, sel: number, relleno = 4): { ancho: number; x: number } | null {
  if (anchoTotal <= 2 * relleno || n <= 0) return null;
  const ancho = (anchoTotal - 2 * relleno) / n;
  const i = Math.max(0, Math.min(n - 1, sel));
  return { ancho, x: i * ancho };
}

/** Cuánto sube la pila del compositor para quedar 8 pt sobre el teclado (0 si no llega). */
export function subidaCompositor(teclado: number, abajoEnReposo: number, margen = 8): number {
  "worklet";
  return Math.max(0, teclado + margen - abajoEnReposo);
}

export type PosTramo = "sola" | "primera" | "media" | "ultima";

/** Dónde cae la fila `i` de `n` en un plano partido para una lista virtualizada. */
export function posTramo(i: number, n: number): PosTramo {
  if (n <= 1) return "sola";
  return i === 0 ? "primera" : i === n - 1 ? "ultima" : "media";
}

/* ---------- gestos: corren como worklets en el hilo de UI ---------- */

/** Fracción del cajón que se arrastra: 0..1 abriendo, -1..0 cerrando. */
export function arrastreCajon(dx: number, desplaza: number, abierto: boolean): number {
  "worklet";
  const f = dx / desplaza;
  return abierto ? Math.max(-1, Math.min(0, f)) : Math.max(0, Math.min(1, f));
}

/** Al soltar: abre pasado un 35 % (o un tirón de 500 pt/s); abierto, cierra pasado un 25 %. */
export function cajonQuedaAbierto(arrastre: number, velocidad: number, abierto: boolean): boolean {
  "worklet";
  if (!abierto) return arrastre > 0.35 || velocidad > 500;
  return !(arrastre < -0.25 || velocidad < -500);
}

/** Deslizar una fila de la Bandeja: solo a la izquierda y como mucho 140 pt. */
export function deslizamientoFila(dx: number): number {
  "worklet";
  return Math.max(-140, Math.min(0, dx));
}

export function resuelveAlSoltar(dx: number): boolean {
  "worklet";
  return dx < -80;
}
