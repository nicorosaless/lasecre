/**
 * El enlace y el código corto del emparejamiento (contrato v1, §3). Puro: sin
 * `URL` ni `URLSearchParams`, que en Hermes no están completos.
 */

export type Oferta = { url: string; codigo: string };

/** `c`: 32 bytes en base64url, sin relleno. */
const CODIGO_LARGO = /^[A-Za-z0-9_-]{43}$/;
/** Crockford base32 sin I, L, O, U. */
const CROCKFORD = /^[0-9A-HJKMNP-TV-Z]{8}$/;

function decodificar(texto: string): string | null {
  try {
    return decodeURIComponent(texto.replace(/\+/g, " "));
  } catch {
    return null;
  }
}

/** `https://host[:puerto]` sin barra final, o null. Sin esquema, `https://`. */
export function normalizarUrl(texto: string): string | null {
  let t = texto.trim();
  if (!t) return null;
  if (!/^[a-z][a-z0-9+.-]*:\/\//i.test(t)) t = `https://${t}`;
  if (!/^https?:\/\/[^\s/?#]+(\/[^\s?#]*)?$/i.test(t)) return null;
  return t.replace(/\/+$/, "");
}

/** `secre://emparejar?u=<url>&c=<largo>` (también `secre:///emparejar/`). null si no vale. */
export function analizarEnlace(enlace: string): Oferta | null {
  const m = /^secre:\/\/\/?emparejar\/?\?(.*)$/i.exec(enlace.trim());
  if (!m) return null;
  const params: Record<string, string> = {};
  for (const par of (m[1] ?? "").split("&")) {
    const i = par.indexOf("=");
    if (i <= 0) continue;
    const valor = decodificar(par.slice(i + 1));
    if (valor === null) return null;
    params[par.slice(0, i)] = valor;
  }
  const codigo = params.c ?? "";
  if (!CODIGO_LARGO.test(codigo)) return null;
  if (!/^https?:\/\//i.test(params.u ?? "")) return null;
  const url = normalizarUrl(params.u ?? "");
  return url ? { url, codigo } : null;
}

/** «abcd efgh», «abcdefgh» o «abcd-efgh» → «ABCD-EFGH»; O → 0, I y L → 1. null si no vale. */
export function normalizarCodigoCorto(texto: string): string | null {
  const limpio = texto
    .toUpperCase()
    .replace(/[\s-]/g, "")
    .replace(/O/g, "0")
    .replace(/[IL]/g, "1");
  if (!CROCKFORD.test(limpio)) return null;
  return `${limpio.slice(0, 4)}-${limpio.slice(4)}`;
}
