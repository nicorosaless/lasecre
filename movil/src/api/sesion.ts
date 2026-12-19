import { telefono } from "./telefono";
/**
 * La sesión del dispositivo: `{url, token, dispositivo}` en el Keychain con
 * `expo-secure-store` (AFTER_FIRST_UNLOCK: el SSE y la cola funcionan con el iPhone
 * bloqueado tras el primer desbloqueo). Nunca en AsyncStorage ni en la cola.
 *
 * Lo puro (enlace y código corto) vive en `enlace.ts` para poder probarlo en Node.
 */
import * as SecureStore from "expo-secure-store";

import { emparejar as postEmparejar, ErrorEmparejar, type FetchSimple } from "./cliente";
import { normalizarCodigoCorto, normalizarUrl } from "./enlace";
import { NoAutorizado } from "./errores";
import type { Sesion } from "./tipos";

export { analizarEnlace, normalizarCodigoCorto, normalizarUrl } from "./enlace";

const CLAVE = "naru.sesion";
const OPCIONES: SecureStore.SecureStoreOptions = { keychainAccessible: SecureStore.AFTER_FIRST_UNLOCK };
const CODIGO_LARGO = /^[A-Za-z0-9_-]{43}$/;

export async function leerSesion(): Promise<Sesion | null> {
  try {
    const crudo = await SecureStore.getItemAsync(CLAVE, OPCIONES);
    if (!crudo) return null;
    const s = JSON.parse(crudo) as Partial<Sesion>;
    if (typeof s.url !== "string" || typeof s.token !== "string" || !s.dispositivo) return null;
    return s as Sesion;
  } catch {
    return null;
  }
}

export async function guardarSesion(s: Sesion): Promise<void> {
  await SecureStore.setItemAsync(CLAVE, JSON.stringify(s), OPCIONES);
}

export async function olvidarSesion(): Promise<void> {
  await telefono?.olvidar();
  await SecureStore.deleteItemAsync(CLAVE, OPCIONES);
}

/** ¿Este error dice que el token ya no vale? (401; el 403 del chat se comprueba aparte) */
export function esRevocacion(e: unknown): boolean {
  return e instanceof NoAutorizado && e.revocado;
}

/**
 * `POST /api/emparejar` y guarda la sesión. `codigo`: el largo del enlace o el corto
 * (`abcd-efgh` vale). Lanza `ErrorEmparejar` con un `message` listo para enseñar.
 */
export async function emparejar(o: { url: string; codigo: string; nombre: string; fetch?: FetchSimple }): Promise<Sesion> {
  const url = normalizarUrl(o.url);
  const codigo = CODIGO_LARGO.test(o.codigo.trim()) ? o.codigo.trim() : normalizarCodigoCorto(o.codigo);
  if (!url || !codigo) throw new ErrorEmparejar("invalido");
  const r = await postEmparejar({ url, codigo, nombre: o.nombre.trim() || "iPhone", fetch: o.fetch });
  const sesion: Sesion = { url, token: r.token, dispositivo: r.dispositivo, instancia: r.instancia };
  await guardarSesion(sesion);
  return sesion;
}
