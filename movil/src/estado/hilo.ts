/**
 * Las filas del hilo del chat, sin React Native (se prueba en Node).
 *
 * El hilo es una lista invertida (`FlatList inverted`): el índice 0 es lo más nuevo y queda
 * abajo, y el desplazamiento 0 es «abajo del todo». Así abre en el último mensaje sin esperar a
 * medir nada, una respuesta que crece se queda a la vista sin perseguirla con `scrollToEnd`, y lo
 * anterior se añade por arriba sin mover lo que se lee.
 *
 * Las filas del modo real llevan datos (`pieza`), no JSX: dos pasadas sobre el mismo estado dan
 * filas iguales y el `memo` de cada una aguanta los `delta` de la que se escribe.
 */
import type { ReactNode } from "react";

import type { AdjuntoMensaje } from "../api/tipos";
import type { PiezaHilo } from "./adaptar";

/** Lo que no es burbuja ni día en el modo real: se pinta con sus datos. */
export type PiezaReal = Exclude<PiezaHilo, { k: "dia" } | { k: "b" } | { k: "escribiendo" }>;

/* Un elemento del hilo. `b` son burbujas; tarjetas y líneas del sistema cuentan como turno de Naru. */
export type Item =
  | { k: "dia"; t: string }
  | { k: "b"; yo: boolean; t: string; id: string; vivo?: boolean; adj?: AdjuntoMensaje[]; seq?: number }
  | { k: "escribiendo" }
  | { k: "pieza"; id: string; p: PiezaReal }
  /** la demo y las tarjetas del navegador: un nodo hecho */
  | { k: "otro"; id: string; nodo: ReactNode };

/** Lo que va debajo de un mensaje mío (no enviado, sin respuesta) cuenta como mío. */
const esMio = (id: string) => id === "noenv" || id.startsWith("noenv-") || id.startsWith("sinresp-");

export function quien(x: Item | undefined): "yo" | "naru" | "dia" | null {
  if (!x) return null;
  if (x.k === "dia") return "dia";
  if (x.k === "b") return x.yo ? "yo" : "naru";
  if ((x.k === "otro" || x.k === "pieza") && esMio(x.id)) return "yo";
  return "naru";
}

export function itemsReal(piezas: PiezaHilo[]): Item[] {
  return piezas.map((p): Item => {
    switch (p.k) {
      case "dia":
      case "escribiendo":
        return p;
      case "b":
        return { k: "b", id: p.id, yo: p.yo, t: p.t, vivo: p.vivo, adj: p.adj, seq: p.seq };
      case "envio":
        return { k: "pieza", id: `noenv-${p.id}`, p };
      case "sin_respuesta":
        return { k: "pieza", id: `sinresp-${p.id}`, p };
      case "aprobacion":
        return { k: "pieza", id: `ap-${p.id}`, p };
      case "secreto":
        return { k: "pieza", id: `sec-${p.item.id}`, p };
      case "opciones":
      case "nota":
        return { k: "pieza", id: p.id, p };
    }
  });
}

function mismaPieza(a: PiezaReal, b: PiezaReal): boolean {
  if (a.k !== b.k) return false;
  switch (a.k) {
    case "envio":
      return b.k === "envio" && a.id === b.id && a.envio === b.envio;
    case "sin_respuesta":
      return b.k === "sin_respuesta" && a.id === b.id && a.texto === b.texto && a.adj === b.adj;
    case "aprobacion":
      return b.k === "aprobacion" && a.id === b.id;
    case "secreto":
      return b.k === "secreto" && a.item === b.item;
    case "opciones":
      return b.k === "opciones" && a.id === b.id && a.opciones === b.opciones;
    case "nota":
      return b.k === "nota" && a.id === b.id && a.tipo === b.tipo && a.texto === b.texto;
  }
}

export function mismoItem(a: Item, b: Item): boolean {
  if (a.k === "b" && b.k === "b") return a.id === b.id && a.t === b.t && a.yo === b.yo && a.vivo === b.vivo && a.adj === b.adj && a.seq === b.seq;
  if (a.k === "dia" && b.k === "dia") return a.t === b.t;
  if (a.k === "pieza" && b.k === "pieza") return a.id === b.id && mismaPieza(a.p, b.p);
  if (a.k === "otro" && b.k === "otro") return a.id === b.id && a.nodo === b.nodo;
  return a.k === b.k;
}

export type Fila = { key: string; it: Item; mt: number; cont: boolean; contTyping: boolean };

export function claveItem(it: Item): string {
  return it.k === "dia" ? `d-${it.t}` : it.k === "escribiendo" ? "typing" : it.id;
}

/**
 * Las filas de la lista invertida: lo más nuevo primero. Los márgenes van por orden de lectura:
 * 5 pt dentro de un turno, 22 pt al cambiar de quien habla; el día lleva su margen.
 * `previas`: las de la pasada anterior; una fila que no cambia conserva su objeto.
 */
export function filasHilo(items: readonly Item[], previas?: ReadonlyMap<string, Fila>): Fila[] {
  const fuera: Fila[] = [];
  let prev: Item | undefined;
  for (const it of items) {
    const cont = it.k === "b" && prev?.k === "b" && prev.yo === it.yo;
    const contTyping = it.k === "escribiendo" && prev?.k === "b" && !prev.yo;
    const qa = quien(it);
    const qp = quien(prev);
    const mt = qa === "dia" ? 20 : qp === "dia" || qp === null ? 12 : qa === qp ? 5 : 22;
    prev = it;
    const key = claveItem(it);
    const vieja = previas?.get(key);
    fuera.push(vieja && vieja.mt === mt && vieja.cont === cont && vieja.contTyping === contTyping && mismoItem(vieja.it, it) ? vieja : { key, it, mt, cont, contTyping });
  }
  return fuera.reverse();
}

/**
 * Una celda medida: su alto y si es burbuja. La posición no se guarda: al crecer la fila 0 se
 * mueven todas las de encima y no todas vuelven a avisar, así que sale de sumar los altos (sin
 * huecos: el margen de cada fila va dentro de su celda).
 */
export type Celda = { h: number; burbuja: boolean };

/** Margen para no contar una burbuja por un par de puntos tapados. */
const HOLGURA = 8;

/**
 * Las celdas en coordenadas de la lista sin voltear, de abajo arriba en pantalla: `y` es el
 * borde de abajo de cada una (empieza tras el `relleno` del compositor) e `y + h`, el de arriba.
 * Lo aún sin medir ocupa 0.
 */
function* posiciones(claves: readonly string[], celdas: ReadonlyMap<string, Celda>, relleno: number) {
  let y = relleno;
  for (const k of claves) {
    const c = celdas.get(k);
    if (!c) continue;
    yield { k, y, c };
    y += c.h;
  }
}

/**
 * Cuántas burbujas tienen su FINAL por debajo del borde de lo que se lee (el compositor, el
 * mazo y el teclado tapan los `relleno` puntos de abajo). `claves` en el orden de la lista (lo
 * más nuevo primero). Lo aún sin medir no cuenta: si estabas abajo, en cuanto se mida estará a
 * la vista, y así no sale una píldora fantasma.
 */
export function debajoDelBorde(claves: readonly string[], celdas: ReadonlyMap<string, Celda>, desplazamiento: number, relleno: number): number {
  const borde = desplazamiento + relleno - HOLGURA;
  let n = 0;
  for (const { y, c } of posiciones(claves, celdas, relleno)) {
    if (y >= borde) break;
    if (c.burbuja) n++;
  }
  return n;
}

/** Las celdas que se cruzan con la pantalla (`alto` puntos desde `desplazamiento`). */
export function visiblesEn(claves: readonly string[], celdas: ReadonlyMap<string, Celda>, relleno: number, desplazamiento: number, alto: number): Set<string> {
  const v = new Set<string>();
  for (const { k, y, c } of posiciones(claves, celdas, relleno)) {
    if (y >= desplazamiento + alto) break;
    if (y + c.h > desplazamiento) v.add(k);
  }
  return v;
}

/** Lo que aún se escribe (burbujas `vivo`) tal y como se ve ahora: lo que se congela al irse del fondo. */
export function vivasDe(filas: readonly Fila[]): Map<string, Fila> {
  return new Map(filas.flatMap((f) => (f.it.k === "b" && f.it.vivo ? [[f.key, f] as const] : [])));
}

/**
 * Separado del fondo, lo que se ve no se mueve: en la lista invertida la respuesta que crece es
 * la fila de abajo y empuja hacia arriba todo lo demás, también lo que se está leyendo de ella
 * misma. Así que mientras lees, cada fila congelada se pinta como estaba (`congeladas`) y
 * `ocultas` dice cuántas tienen ya más texto, para la píldora. De vuelta abajo, `null`: todo.
 */
export function congelar(filas: Fila[], congeladas: ReadonlyMap<string, Fila> | null): { filas: Fila[]; ocultas: number } {
  if (!congeladas || congeladas.size === 0) return { filas, ocultas: 0 };
  let ocultas = 0;
  const fuera = filas.map((f) => {
    const c = congeladas.get(f.key);
    if (!c || c === f) return f;
    ocultas++;
    return c;
  });
  return { filas: ocultas ? fuera : filas, ocultas };
}

/** Fuera más que esto (app en segundo plano) y al volver se aterriza en el último mensaje. */
export const VOLVER_ABAJO_MS = 60_000;

/**
 * ¿Bajar al último mensaje? Al entrar en el chat (desde otra pestaña o el cajón: `visible` pasa a
 * true) o al volver la app tras más de un minuto fuera. Dentro del chat se conserva la posición.
 */
export function aterrizar(o: { visibleAntes: boolean; visible: boolean; fueraMs?: number }): boolean {
  if (!o.visible) return false;
  return !o.visibleAntes || (o.fueraMs ?? 0) > VOLVER_ABAJO_MS;
}

/** A menos de esto del fondo (pt) se está «abajo»: la lista sigue lo que llega. */
export const CERCA_ABAJO = 40;

/**
 * El gesto del usuario sobre el hilo: `leyendo` = separado del fondo por su mano (se congela lo
 * vivo). `tocado`: hubo un arrastre (y su impulso) desde la última vez abajo; `dedo`: el dedo
 * sigue encima. Con el dedo encima no se deja de leer por pasar cerca del fondo: un arrastre lento
 * empieza abajo y sus primeros `onScroll` llegan con 5, 10, 30 pt, que antes lo borraban.
 */
export type Lectura = { dedo: boolean; tocado: boolean; leyendo: boolean };
/** `suelta.impulso`: el dedo se levantó con velocidad y la lista sigue sola (lo cierra `para`). */
export type EventoLectura =
  | { tipo: "empieza" }
  | { tipo: "suelta"; y: number; impulso: boolean }
  | { tipo: "para"; y: number }
  | { tipo: "scroll"; y: number }
  | { tipo: "abajo" };

export const SIN_LEER: Lectura = { dedo: false, tocado: false, leyendo: false };

export function lectura(l: Lectura, e: EventoLectura): Lectura {
  switch (e.tipo) {
    case "empieza":
      return { ...l, dedo: true, tocado: true };
    case "suelta":
      if (e.y > CERCA_ABAJO) return { ...l, dedo: false, leyendo: l.leyendo || l.tocado };
      // cerca del fondo: si sale disparado hacia arriba, su impulso sigue siendo del usuario
      return e.impulso ? { ...l, dedo: false, leyendo: false } : SIN_LEER;
    case "para":
      return e.y <= CERCA_ABAJO ? SIN_LEER : l;
    case "abajo":
      return SIN_LEER;
    case "scroll":
      if (e.y <= CERCA_ABAJO) return l.dedo ? l : SIN_LEER;
      return l.tocado && !l.leyendo ? { ...l, leyendo: true } : l;
  }
}
