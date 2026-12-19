/**
 * La apariencia que elige la persona (color de la app, color de la secre, fondo y modo), sin React Native:
 * se prueba en Node. El modo es «Claro», «Oscuro» o «Sistema» (sigue al iPhone).
 * Por defecto todo en blanco y negro (La persona, 2026-12-15); el color se elige en Apariencia.
 */
import { caraPara, esHex, PALETA_SECRE } from "./colorSecre";
import { ACENTOS, FONDOS, type AcentoId, type FondoId, type Modo } from "./tokens";

export type ModoTema = Modo | "sistema";
/**
 * El color del blob de la secre: uno de los 16 elegidos a mano (`PALETA_SECRE`) o uno libre
 * (`#RRGGBB`, del selector de Apariencia). «tinta» es negra en claro y blanca en oscuro.
 */
export type ColorSecreId = string;
export type Preferencia = { acento: AcentoId; fondo: FondoId; modo: ModoTema; secre: ColorSecreId };

export const ORDEN_MODOS: readonly ModoTema[] = ["claro", "oscuro", "sistema"];
export const NOMBRE_MODO: Record<ModoTema, string> = { claro: "Claro", oscuro: "Oscuro", sistema: "Sistema" };
export const PREFERENCIA_INICIAL: Preferencia = { acento: "mono", fondo: "liso", modo: "sistema", secre: "tinta" };

export const ORDEN_SECRE: readonly ColorSecreId[] = PALETA_SECRE.map((c) => c.id);
export const NOMBRE_SECRE = (id: ColorSecreId): string => PALETA_SECRE.find((c) => c.id === id)?.nombre ?? (esHex(id) ? "Tu color" : "Tinta");

const TINTA = "#111112";
const PAPEL = "#FFFFFF";

/** Cuerpo y cara de la secre. Tinta contrasta con el fondo de cada modo; los demás son iguales en los dos, con la cara que más se lee. */
export function coloresSecre(id: ColorSecreId, modo: Modo): { cuerpo: string; cara: string } {
  if (id === "tinta") return modo === "claro" ? { cuerpo: TINTA, cara: PAPEL } : { cuerpo: PAPEL, cara: TINTA };
  const cuerpo = PALETA_SECRE.find((c) => c.id === id)?.cuerpo ?? (esHex(id) ? id.toUpperCase() : null);
  if (!cuerpo) return coloresSecre("tinta", modo);
  return { cuerpo, cara: caraPara(cuerpo) };
}

const esSecre = (x: unknown): x is ColorSecreId => typeof x === "string" && ((ORDEN_SECRE as readonly string[]).includes(x) || esHex(x));

/** El modo que se pinta. Sin dato del iPhone, oscuro (el de siempre de la app). */
export function resolverModo(modo: ModoTema, sistema: string | null | undefined): Modo {
  if (modo !== "sistema") return modo;
  return sistema === "light" ? "claro" : "oscuro";
}

/** Para `Appearance.setColorScheme`: alertas, teclado y navegador dentro de la app van con la app. */
export function esquemaNativo(modo: ModoTema): "light" | "dark" | "unspecified" {
  return modo === "claro" ? "light" : modo === "oscuro" ? "dark" : "unspecified";
}

const esModo = (x: unknown): x is ModoTema => x === "claro" || x === "oscuro" || x === "sistema";

/** Lo guardado; `null` si no sirve. Sin `modo` queda en «Sistema» y sin color de la secre, en tinta. */
export function leerPreferencia(raw: string | null): Preferencia | null {
  if (!raw) return null;
  let v: unknown;
  try {
    v = JSON.parse(raw);
  } catch {
    return null;
  }
  if (typeof v !== "object" || v === null) return null;
  const o = v as Record<string, unknown>;
  if (typeof o.acento !== "string" || !(o.acento in ACENTOS)) return null;
  if (typeof o.fondo !== "string" || !(o.fondo in FONDOS)) return null;
  return {
    acento: o.acento as AcentoId,
    fondo: o.fondo as FondoId,
    modo: esModo(o.modo) ? o.modo : "sistema",
    secre: esSecre(o.secre) ? o.secre : "tinta",
  };
}
