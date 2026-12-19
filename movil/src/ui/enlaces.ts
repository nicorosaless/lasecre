/**
 * A dónde lleva un enlace del chat, sin React Native (se prueba en Node).
 *
 * - `web`: http(s), en el navegador dentro de la app (expo-web-browser).
 * - `sistema`: `mailto:`, `tel:`, la app de Gmail (`googlegmail:`), Apple Mail (`message:`),
 *   `secre://emparejar` (lo atiende el arranque) y lo de Google, con Linking. Google va a Safari
 *   o a su app porque el navegador de dentro no comparte la sesión con Safari (iOS 11+): ahí
 *   Gmail pide entrar y, al volver, pierde el `#…` del hilo.
 * - `app`: otro `secre://`, a una pestaña o pantalla de Naru.
 * - `local`: apunta a tu ordenador por dentro (127.0.0.1, localhost): el iPhone no llega.
 * - `no`: cualquier otra cosa (javascript:, file:, rotos): se queda como texto.
 */
import type { Pestana } from "../estado/capacidades";

export type PantallaEnlace = "Conexiones" | "Configuracion";
export type Destino =
  | { tipo: "web"; url: string }
  | { tipo: "sistema"; url: string }
  | { tipo: "app"; a: { pestana: Pestana } | { pantalla: PantallaEnlace } }
  | { tipo: "local" }
  | { tipo: "no" };

const PESTANAS: Record<string, Pestana> = { chat: "chat", bandeja: "bandeja", plazos: "plazos" };
const PANTALLAS: Record<string, PantallaEnlace> = { conexiones: "Conexiones", configuracion: "Configuracion", avisos: "Configuracion", silencio: "Configuracion" };
const LOCALES = /^(127\.\d+\.\d+\.\d+|localhost|0\.0\.0\.0|\[::1?\])$/i;
const GOOGLE = /(^|\.)google\.com$/i;
const CORREO_APP = /^(googlegmail:\/\/|message:\/\/)\S+$/i;

export function destinoEnlace(crudo: string): Destino {
  const url = crudo.trim();
  const web = /^https?:\/\/([^/?#\s]+)([/?#]\S*)?$/i.exec(url);
  if (web) {
    const host = (web[1] ?? "").replace(/^[^@]*@/, "").replace(/:\d+$/, "");
    if (LOCALES.test(host)) return { tipo: "local" };
    return GOOGLE.test(host) ? { tipo: "sistema", url } : { tipo: "web", url };
  }
  if (CORREO_APP.test(url)) return { tipo: "sistema", url };
  if (/^(mailto:[^\s@]+@[^\s@]+|tel:\+?[\d\s().-]{3,})$/i.test(url)) return { tipo: "sistema", url };
  const secre = /^secre:\/\/\/?([a-z-]+)\/?([?#].*)?$/i.exec(url);
  if (secre) {
    const ruta = (secre[1] ?? "").toLowerCase();
    if (ruta === "emparejar") return { tipo: "sistema", url };
    if (PESTANAS[ruta]) return { tipo: "app", a: { pestana: PESTANAS[ruta] } };
    if (PANTALLAS[ruta]) return { tipo: "app", a: { pantalla: PANTALLAS[ruta] } };
  }
  return { tipo: "no" };
}
