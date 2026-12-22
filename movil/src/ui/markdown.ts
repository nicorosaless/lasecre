/**
 * El Markdown de las burbujas de Naru, mínimo y seguro, sin React Native (se prueba en Node).
 *
 * Lo que manda la secre de verdad (historial de Hermes, diciembre de 2026): negritas,
 * enlaces `[texto](url)`, listas con «-», «•» o números, `código`, algún título y alguna
 * cursiva, y citas con «>» (el borrador de un correo). Eso y las URL sueltas es todo lo que se entiende. Sin HTML ni imágenes: una
 * etiqueta se queda como texto y una imagen `![alt](url)` se queda en su `alt`, sin cargar.
 *
 * Cada trozo recuerda dónde empieza en el texto original (`desde`) y su texto coincide
 * letra a letra con el original desde ahí: así el revelado suave, que avanza por el texto
 * original, puede cortar la burbuja ya formateada sin enseñar asteriscos (`recortar`).
 */

import { destinoEnlace } from "./enlaces";

export type Trozo = {
  t: string;
  /** índice en el texto original donde empieza `t` */
  desde: number;
  negrita?: boolean;
  cursiva?: boolean;
  codigo?: boolean;
  /** el trozo es (parte de) un enlace */
  url?: string;
  /** recién revelado: se pinta más claro un momento */
  tenue?: boolean;
};

/** `cita`: iba con «>» delante; se pinta con una raya a la izquierda. */
export type Bloque = (
  | { k: "parrafo" | "titulo"; trozos: Trozo[]; desde: number; junto: boolean }
  | { k: "item"; marca: string; trozos: Trozo[]; desde: number; junto: boolean }
  | { k: "codigo"; t: string; desde: number; junto: boolean }
) & { cita?: true };

type Estilo = Pick<Trozo, "negrita" | "cursiva" | "url">;

const VINETA = /^([ \t]*)([-*+•])[ \t]+/;
const NUMERO = /^([ \t]*)(\d{1,3})[.)][ \t]+/;
const TITULO = /^(#{1,6})[ \t]+/;
const CITA = /^[ \t]*(?:>[ \t]?)+/;
const VALLA = /^[ \t]*```/;
const RAYA = /^[ \t]*([-*_])([ \t]*\1){2,}[ \t]*$/;

/** El texto de la secre en bloques. `base`: dónde empieza `fuente` en el texto entero (`analizarVivo`). */
export function analizar(fuente: string, base = 0): Bloque[] {
  const bloques: Bloque[] = [];
  const lineas = fuente.split("\n");
  let pos = base;
  let blanco = true;
  let citando = false;
  let codigo: { desde: number; lineas: string[] } | null = null;
  const poner = (b: Bloque) => {
    bloques.push({ ...b, junto: bloques.length > 0 && !blanco, ...(citando ? { cita: true as const } : {}) });
    blanco = false;
  };
  for (const entera of lineas) {
    const principio = pos;
    pos += entera.length + 1;
    const q = codigo ? null : CITA.exec(entera);
    if (!codigo && !!q !== citando) {
      // Entrar o salir de una cita separa, aunque no haya línea en blanco.
      if (entera.trim()) blanco = true;
      citando = !!q;
    }
    const inicio = principio + (q ? q[0].length : 0);
    const linea = q ? entera.slice(q[0].length) : entera;
    if (codigo) {
      if (VALLA.test(linea)) {
        poner({ k: "codigo", t: codigo.lineas.join("\n"), desde: codigo.desde, junto: false });
        codigo = null;
      } else codigo.lineas.push(linea);
      continue;
    }
    if (VALLA.test(linea)) {
      codigo = { desde: pos, lineas: [] };
      continue;
    }
    if (!linea.trim()) {
      blanco = true;
      continue;
    }
    if (RAYA.test(linea)) {
      blanco = true;
      continue;
    }
    const v = VINETA.exec(linea) ?? NUMERO.exec(linea);
    if (v) {
      const marca = /\d/.test(v[2] ?? "") ? `${v[2]}.` : "•";
      poner({ k: "item", marca, trozos: enLinea(linea.slice(v[0].length), inicio + v[0].length), desde: inicio, junto: false });
      continue;
    }
    const h = TITULO.exec(linea);
    if (h) {
      const cuerpo = linea.slice(h[0].length).replace(/[ \t]+#*[ \t]*$/, "");
      poner({ k: "titulo", trozos: enLinea(cuerpo, inicio + h[0].length, { negrita: true }), desde: inicio, junto: false });
      continue;
    }
    const previo = bloques[bloques.length - 1];
    // Un salto simple dentro de un párrafo se respeta (en el chat es intencionado).
    if (previo && previo.k === "parrafo" && !blanco) {
      previo.trozos.push({ t: "\n", desde: principio - 1 }, ...enLinea(linea, inicio));
      continue;
    }
    poner({ k: "parrafo", trozos: enLinea(linea, inicio), desde: inicio, junto: false });
  }
  // Una valla sin cerrar (se está escribiendo) ya enseña su código.
  if (codigo && codigo.lineas.length) poner({ k: "codigo", t: codigo.lineas.join("\n"), desde: codigo.desde, junto: false });
  return bloques.map((b) => (b.k === "codigo" ? b : { ...b, trozos: unir(b.trozos) }));
}

/**
 * Lo ya analizado de una burbuja que se escribe: `cerrado` es el texto hasta el último corte
 * seguro (tras una línea en blanco y fuera de un bloque de código) y `fijos`, sus bloques, que
 * ya no cambian por mucho que crezca lo de detrás.
 */
export type Vivo = { cerrado: string; fijos: Bloque[]; texto: string; bloques: Bloque[] };

export function vacioVivo(): Vivo {
  return { cerrado: "", fijos: [], texto: "", bloques: [] };
}

/** El primer corte seguro a partir de `desde`: el inicio de la línea tras la última en blanco fuera de código. */
function corteSeguro(texto: string, desde: number): number {
  let corte = desde;
  let dentro = false;
  let i = desde;
  while (i < texto.length) {
    const fin = texto.indexOf("\n", i);
    if (fin < 0) break; // la última línea aún puede crecer
    const linea = texto.slice(i, fin);
    if (VALLA.test(linea)) dentro = !dentro;
    else if (!dentro && !linea.trim()) corte = fin + 1;
    i = fin + 1;
  }
  return corte;
}

/**
 * Como `analizar`, pero para un texto que crece por el final: solo vuelve a leer lo que va desde
 * el último corte seguro. Si el texto ya no empieza por lo cerrado (Hermes reescribió el borrador),
 * empieza de cero. Da los mismos bloques que `analizar(texto)`.
 */
export function analizarVivo(previo: Vivo, texto: string): Vivo {
  if (texto === previo.texto) return previo;
  const p = texto.startsWith(previo.cerrado) ? previo : vacioVivo();
  const corte = corteSeguro(texto, p.cerrado.length);
  const fijos = corte > p.cerrado.length ? [...p.fijos, ...analizar(texto.slice(p.cerrado.length, corte), p.cerrado.length)] : p.fijos;
  const abiertos = analizar(texto.slice(corte), corte);
  return { cerrado: texto.slice(0, corte), fijos, texto, bloques: abiertos.length ? [...fijos, ...abiertos] : fijos };
}

/** El texto que se ve, sin marcas (para VoiceOver, copiar y los tests). */
export function textoPlano(bloques: readonly Bloque[]): string {
  return bloques
    .map((b) => (b.k === "codigo" ? b.t : b.k === "item" ? `${b.marca} ${b.trozos.map((x) => x.t).join("")}` : b.trozos.map((x) => x.t).join("")))
    .join("\n");
}

/**
 * Los enlaces de una burbuja (el primero de cada URL), con su texto. La burbuja que se mantiene
 * pulsada es un solo elemento de VoiceOver, así que cada enlace va como acción propia. Solo los
 * que la burbuja deja tocar (`Markdown.tsx`): nada de `javascript:` ni `file://`.
 */
export function enlacesDe(bloques: readonly Bloque[]): { texto: string; url: string }[] {
  const fuera: { texto: string; url: string }[] = [];
  for (const b of bloques) {
    if (b.k === "codigo") continue;
    for (let i = 0; i < b.trozos.length; i++) {
      const url = b.trozos[i]?.url;
      if (!url || b.trozos[i - 1]?.url === url || destinoEnlace(url).tipo === "no") continue;
      let texto = "";
      for (let j = i; b.trozos[j]?.url === url; j++) texto += (b.trozos[j] as Trozo).t;
      if (!fuera.some((e) => e.url === url)) fuera.push({ texto: texto.trim() || url, url });
    }
  }
  return fuera;
}

/**
 * Lo que «Copiar» y «Seleccionar texto» ponen en el portapapeles: sin marcas, pero con la URL
 * de cada enlace tras su texto (`la web (https://…)`) y una línea en blanco entre bloques que
 * no van juntos, para que al pegarlo no se pierda ni el destino ni los párrafos.
 */
export function textoParaCopiar(bloques: readonly Bloque[]): string {
  const linea = (ts: readonly Trozo[]) => {
    let fuera = "";
    for (let i = 0; i < ts.length; i++) {
      const x = ts[i] as Trozo;
      fuera += x.t;
      if (!x.url || ts[i + 1]?.url === x.url) continue;
      let texto = "";
      for (let j = i; j >= 0 && ts[j]?.url === x.url; j--) texto = (ts[j] as Trozo).t + texto;
      if (texto.trim() !== x.url) fuera += ` (${x.url})`;
    }
    return fuera;
  };
  return bloques
    .map((b, i) => (i > 0 && !b.junto ? "\n" : "") + (b.k === "codigo" ? b.t : b.k === "item" ? `${b.marca} ${linea(b.trozos)}` : linea(b.trozos)))
    .join("\n");
}

/**
 * Lo revelado hasta `corte` (índice en el texto original); desde `fresco`, tenue. Los
 * bloques que aún no han llegado no salen. Con todo revelado devuelve lo mismo.
 */
export function recortar(bloques: readonly Bloque[], corte: number, fresco: number): Bloque[] {
  const fuera: Bloque[] = [];
  for (const b of bloques) {
    if (b.desde >= corte) break;
    if (b.k === "codigo") {
      fuera.push(b.desde + b.t.length <= corte ? b : { ...b, t: b.t.slice(0, corte - b.desde) });
      continue;
    }
    const trozos: Trozo[] = [];
    for (const x of b.trozos) {
      if (x.desde >= corte) break;
      const visto = x.t.slice(0, corte - x.desde);
      const claro = Math.max(0, Math.min(visto.length, fresco - x.desde));
      if (claro > 0) trozos.push(claro === x.t.length ? x : { ...x, t: visto.slice(0, claro) });
      if (claro < visto.length) trozos.push({ ...x, t: visto.slice(claro), desde: x.desde + claro, tenue: true });
    }
    if (trozos.length) fuera.push({ ...b, trozos });
  }
  return fuera;
}

/* ---------- dentro de una línea ---------- */

/** Fin de un enlace `](url)` con paréntesis equilibrados dentro de la URL; -1 si no cierra. */
function cierreUrl(s: string, abre: number): number {
  let hondo = 0;
  for (let i = abre; i < s.length; i++) {
    const c = s[i];
    if (c === " " || c === "\t") return -1;
    if (c === "(") hondo++;
    else if (c === ")") {
      if (hondo === 0) return i;
      hondo--;
    }
  }
  return -1;
}

/** El `]` que cierra el `[` de `i`, sin saltar a otro enlace. */
function cierreCorchete(s: string, i: number): number {
  let hondo = 0;
  for (let j = i; j < s.length; j++) {
    if (s[j] === "[") hondo++;
    else if (s[j] === "]" && --hondo === 0) return j;
  }
  return -1;
}

const URL_SUELTA = /^https?:\/\/[^\s<>"'`]+/i;

/** La URL suelta sin la puntuación de la frase ni un `)` que no abrió ella. */
function limpiarUrl(u: string): string {
  let fin = u.length;
  for (;;) {
    const c = u[fin - 1] ?? "";
    if (/[.,;:!?*»"'\]]/.test(c)) fin--;
    else if (c === ")" && (u.slice(0, fin).match(/\(/g)?.length ?? 0) < (u.slice(0, fin).match(/\)/g)?.length ?? 0)) fin--;
    else break;
  }
  return u.slice(0, fin);
}

function enLinea(s: string, base: number, estilo: Estilo = {}): Trozo[] {
  const fuera: Trozo[] = [];
  let texto = "";
  let desdeTexto = base;
  const soltar = () => {
    if (texto) fuera.push({ t: texto, desde: desdeTexto, ...estilo });
    texto = "";
  };
  const letra = (c: string, en: number) => {
    if (!texto) desdeTexto = en;
    texto += c;
  };
  let i = 0;
  while (i < s.length) {
    const c = s[i] ?? "";
    // `código`
    if (c === "`") {
      const fin = s.indexOf("`", i + 1);
      if (fin > i + 1) {
        soltar();
        fuera.push({ t: s.slice(i + 1, fin), desde: base + i + 1, codigo: true, ...(estilo.url ? { url: estilo.url } : {}) });
        i = fin + 1;
        continue;
      }
    }
    // **negrita** (sin cerrar: hasta el final, para que no asome mientras se escribe)
    if (c === "*" && s[i + 1] === "*" && s[i + 2] && s[i + 2] !== " ") {
      const fin = s.indexOf("**", i + 2);
      const hasta = fin === -1 ? s.length : fin;
      soltar();
      fuera.push(...enLinea(s.slice(i + 2, hasta), base + i + 2, { ...estilo, negrita: true }));
      i = fin === -1 ? s.length : fin + 2;
      continue;
    }
    // *cursiva*: pegada al texto por dentro y no en medio de una palabra
    if (c === "*" && s[i + 1] && s[i + 1] !== " " && s[i + 1] !== "*" && !/\w/.test(s[i - 1] ?? "")) {
      let fin = s.indexOf("*", i + 1);
      while (fin !== -1 && (s[fin - 1] === " " || s[fin + 1] === "*")) fin = s.indexOf("*", fin + 2);
      if (fin !== -1 && !/\w/.test(s[fin + 1] ?? "")) {
        soltar();
        fuera.push(...enLinea(s.slice(i + 1, fin), base + i + 1, { ...estilo, cursiva: true }));
        i = fin + 1;
        continue;
      }
    }
    // [texto](url) y ![alt](url), que se queda en su texto
    const imagen = c === "!" && s[i + 1] === "[";
    if ((c === "[" || imagen) && !estilo.url) {
      const abre = imagen ? i + 1 : i;
      const cierra = cierreCorchete(s, abre);
      if (cierra !== -1 && s[cierra + 1] === "(") {
        const fin = cierreUrl(s, cierra + 2);
        const url = fin === -1 ? "" : s.slice(cierra + 2, fin).trim();
        // Sin cerrar al final de la línea: se está escribiendo; sale el texto, sin poder tocarlo.
        if (fin !== -1 || !/\s/.test(s.slice(cierra + 2))) {
          soltar();
          const etiqueta = s.slice(abre + 1, cierra);
          fuera.push(...enLinea(etiqueta, base + abre + 1, imagen || !url ? estilo : { ...estilo, url }));
          i = fin === -1 ? s.length : fin + 1;
          continue;
        }
      }
    }
    // URL suelta, que no empiece pegada a una palabra
    if ((c === "h" || c === "H") && !estilo.url && !/[\w/]/.test(s[i - 1] ?? "")) {
      const m = URL_SUELTA.exec(s.slice(i));
      if (m) {
        const url = limpiarUrl(m[0]);
        if (/^https?:\/\/[^/]/i.test(url)) {
          soltar();
          fuera.push({ t: url, desde: base + i, ...estilo, url });
          i += url.length;
          continue;
        }
      }
    }
    letra(c, base + i);
    i++;
  }
  soltar();
  return fuera;
}

/** Junta trozos seguidos con el mismo estilo y contiguos en el original. */
function unir(trozos: Trozo[]): Trozo[] {
  const fuera: Trozo[] = [];
  for (const x of trozos) {
    const p = fuera[fuera.length - 1];
    if (p && p.desde + p.t.length === x.desde && p.negrita === x.negrita && p.cursiva === x.cursiva && p.codigo === x.codigo && p.url === x.url)
      fuera[fuera.length - 1] = { ...p, t: p.t + x.t };
    else fuera.push(x);
  }
  return fuera;
}
