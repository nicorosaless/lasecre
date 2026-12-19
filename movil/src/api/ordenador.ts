/**
 * Llamadas de la app al ordenador para «Reconectar» (contratos-app §5.2) y «Actualizar» (§6).
 * Van aparte de `cliente.ts` a propósito: el frente 2 está tocando ese fichero con el cliente de la
 * OTA y así no se pisan. Mismo trato de errores: 404 = el ordenador no lo tiene (no se enseña).
 * Sin React Native, para probarlo con `node --test`.
 */
import { leerActualizacion, type Canal, type EstadoActualizacion } from "../estado/actualizar";
import { leerServicios, type Servicios } from "../estado/caidas";

export type FetchJson = (
  url: string,
  init: { method: "GET" | "POST" | "PUT"; headers: Record<string, string>; body?: string; signal?: AbortSignal },
) => Promise<{ ok: boolean; status: number; json(): Promise<unknown> }>;

/** 404: el ordenador es de antes y no tiene el endpoint. */
export class NoLoTiene extends Error {}
/** 429 de «Reconectar»: se pulsó hace nada. */
export class EsperaUnPoco extends Error {
  readonly segundos: number;
  constructor(mensaje: string, segundos: number) {
    super(mensaje);
    this.segundos = segundos;
  }
}
/** Cualquier otro fallo, con la frase para enseñar. */
export class NoHaIdo extends Error {}

type Conexion = { url: string; token: string; fetch?: FetchJson };

async function pedir(c: Conexion, metodo: "GET" | "POST" | "PUT", ruta: string, cuerpo?: unknown): Promise<{ status: number; datos: Record<string, unknown> }> {
  const f = c.fetch ?? (globalThis.fetch as unknown as FetchJson);
  const headers: Record<string, string> = { Accept: "application/json", Authorization: `Bearer ${c.token}` };
  if (cuerpo !== undefined) headers["Content-Type"] = "application/json";
  let r: Awaited<ReturnType<FetchJson>>;
  try {
    r = await f(c.url.replace(/\/+$/, "") + ruta, { method: metodo, headers, body: cuerpo === undefined ? undefined : JSON.stringify(cuerpo) });
  } catch {
    throw new NoHaIdo("No llego a tu ordenador.");
  }
  if (r.status === 404) throw new NoLoTiene();
  let datos: Record<string, unknown> = {};
  try {
    const j = await r.json();
    if (j && typeof j === "object") datos = j as Record<string, unknown>;
  } catch {
    /* sin cuerpo */
  }
  return { status: r.status, datos };
}

const frase = (d: Record<string, unknown>, otra: string) => (typeof d.error === "string" && d.error.trim() ? d.error.trim() : otra);

/** `POST /api/reconectar` (§5.2). */
export async function reconectar(c: Conexion & { uid: string }): Promise<{ hecho: string[]; servicios: Servicios | null }> {
  const { status, datos } = await pedir(c, "POST", "/api/reconectar", { uid: c.uid });
  if (status === 429) throw new EsperaUnPoco(frase(datos, "Acabo de intentarlo; espera un poco."), typeof datos.reintentar_en === "number" ? datos.reintentar_en : 30);
  if (status >= 400 || datos.ok === false) throw new NoHaIdo(frase(datos, "No he podido reconectar."));
  return { hecho: Array.isArray(datos.hecho) ? datos.hecho.filter((x): x is string => typeof x === "string") : [], servicios: leerServicios(datos) };
}

function estado(datos: Record<string, unknown>): EstadoActualizacion {
  const a = leerActualizacion(datos);
  if (!a) throw new NoHaIdo(frase(datos, "Tu ordenador no ha dicho qué versión tiene."));
  return a;
}

/** `GET /api/actualizacion` (§6.1). */
export async function verActualizacion(c: Conexion): Promise<EstadoActualizacion> {
  const { status, datos } = await pedir(c, "GET", "/api/actualizacion");
  if (status >= 400) throw new NoHaIdo(frase(datos, "No he podido ver la versión."));
  return estado(datos);
}

/** `POST /api/actualizacion {accion: "buscar"}` (§6.2): un error del canal llega en `error`, con el resto. */
export async function buscarActualizacion(c: Conexion): Promise<EstadoActualizacion> {
  const { status, datos } = await pedir(c, "POST", "/api/actualizacion", { accion: "buscar" });
  if (status >= 400) throw new NoHaIdo(frase(datos, "No he podido buscar."));
  return estado(datos);
}

/** `POST /api/actualizacion {accion: "instalar", uid}` (§6.3): 202 y la fase en marcha; 409 si ya hay una. */
export async function instalarActualizacion(c: Conexion & { uid: string }): Promise<EstadoActualizacion> {
  const { status, datos } = await pedir(c, "POST", "/api/actualizacion", { accion: "instalar", uid: c.uid });
  if (status === 409) throw new NoHaIdo("Ya hay una actualización en marcha.");
  if (status >= 400) throw new NoHaIdo(frase(datos, "No he podido empezar a actualizar."));
  return estado(datos);
}

/** `PUT /api/actualizacion` (§6.4): el canal, lo automático o los dos. */
export async function cambiarActualizacion(c: Conexion & { canal?: Canal; automatico?: boolean }): Promise<EstadoActualizacion> {
  const cuerpo: Record<string, unknown> = {};
  if (c.canal) cuerpo.canal = c.canal;
  if (c.automatico !== undefined) cuerpo.automatico = c.automatico;
  const { status, datos } = await pedir(c, "PUT", "/api/actualizacion", cuerpo);
  if (status >= 400) throw new NoHaIdo(frase(datos, "No he podido cambiarlo."));
  return estado(datos);
}
