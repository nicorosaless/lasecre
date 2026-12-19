/**
 * «Informar de un fallo» (contratos-app §7): los borradores de issue que prepara tu ordenador
 * (`GET /api/issues`) y cómo abrirlos en GitHub. Puro, para probarlo sin React Native.
 */

export type BorradorIssue = {
  id: string;
  titulo: string;
  cuerpo: string;
  version: string;
  creado: string;
  estado: "borrador" | "esperando" | "publicado";
  repo: string;
  /** la URL del issue ya publicado */
  url: string;
  comentar_en: number | null;
  /** `issues/new` ya relleno, como lo arma el ordenador; `null` sin repo */
  abrir_en_github: string | null;
};

export type Informes = {
  repo: string;
  /** el ordenador tiene `gh` con sesión: se puede publicar con tu cuenta (con tu aprobación) */
  gh: boolean;
  /** lo que contestaste en el quiz; `null` si no se sabe */
  tecnico: boolean | null;
  borradores: BorradorIssue[];
};

/** GitHub corta las URL de `issues/new` largas; la misma cota que el ordenador (`issues.MAX_URL`). */
export const MAX_URL_ISSUE = 7000;
const REPO = /^[\w.-]+\/[\w.-]+$/;

const texto = (v: unknown) => (typeof v === "string" ? v : "");

export function leerInforme(x: unknown): BorradorIssue | null {
  if (!x || typeof x !== "object") return null;
  const o = x as Record<string, unknown>;
  const id = texto(o.id);
  const estado = o.estado === "esperando" || o.estado === "publicado" ? o.estado : o.estado === "borrador" ? "borrador" : null;
  if (!id || !estado) return null;
  return {
    id,
    titulo: texto(o.titulo) || "Informe de un fallo",
    cuerpo: texto(o.cuerpo),
    version: texto(o.version),
    creado: texto(o.creado),
    estado,
    repo: texto(o.repo),
    url: texto(o.url),
    comentar_en: typeof o.comentar_en === "number" ? o.comentar_en : null,
    abrir_en_github: texto(o.abrir_en_github) || null,
  };
}

export function leerInformes(x: unknown): Informes {
  const o = (x && typeof x === "object" ? x : {}) as Record<string, unknown>;
  const lista = Array.isArray(o.borradores) ? o.borradores : [];
  return {
    repo: texto(o.repo),
    gh: o.gh === true,
    tecnico: typeof o.tecnico === "boolean" ? o.tecnico : null,
    borradores: lista.map(leerInforme).filter((b): b is BorradorIssue => b !== null),
  };
}

/**
 * El enlace de «Abrir en GitHub»: el que arma el ordenador si cabe; si no, uno propio con el cuerpo
 * recortado hasta caber en `maximo`. `null` sin repo válido: entonces solo se puede copiar el texto.
 */
export function urlAbrirEnGithub(b: Pick<BorradorIssue, "repo" | "titulo" | "cuerpo" | "abrir_en_github">, maximo = MAX_URL_ISSUE): string | null {
  const dada = b.abrir_en_github;
  if (dada && dada.startsWith("https://github.com/") && dada.length <= maximo) return dada;
  if (!REPO.test(b.repo)) return null;
  const base = `https://github.com/${b.repo}/issues/new?title=${encodeURIComponent(b.titulo)}&body=`;
  let cuerpo = b.cuerpo;
  while (base.length + encodeURIComponent(cuerpo).length > maximo && cuerpo.length > 200) {
    cuerpo = `${cuerpo.slice(0, Math.floor(cuerpo.length * 0.8)).trimEnd()}\n\n(recortado)`;
  }
  const url = base + encodeURIComponent(cuerpo);
  return url.length <= maximo ? url : null;
}

/** «Publicar con mi cuenta»: hace falta `gh` con sesión, un repo y no haber dicho que no en el quiz. */
export function sePuedePublicar(i: Pick<Informes, "gh" | "tecnico">, b: Pick<BorradorIssue, "repo" | "estado">): boolean {
  return i.gh && i.tecnico !== false && REPO.test(b.repo) && b.estado === "borrador";
}

/** La línea de la fila de Configuración. */
export function subFilaInformes(n: number | null): { sub: string; aviso: boolean } {
  if (n === null || n === 0) return { sub: "Cuando algo falle, te preparo el informe para GitHub", aviso: false };
  return { sub: n === 1 ? "1 informe listo para mandar" : `${n} informes listos para mandar`, aviso: true };
}
