/**
 * Caídas (contratos-app §5): el estado de lo de dentro del ordenador (`maquina.servicios` en
 * `GET /api/instancia`) y «Reconectar». Si el ordenador no contesta, esto no llega: la app sigue
 * diciendo «Tu ordenador no responde». Puro, para probarlo en Node.
 */
import { diasEntre, fechaLarga, hora, leerFecha } from "./adaptar";

export type EstadoServicio = "bien" | "respaldo" | "mal" | "desconocido";
export type IdServicio = "secre" | "modelo" | "conexiones";
export type Servicio = { estado: EstadoServicio; detalle: string; desde: string | null; caidas: string[] };
export type Servicios = Partial<Record<IdServicio, Servicio>>;
export type Dormida = { desde: string; hasta: string };

export const ORDEN_SERVICIOS: readonly IdServicio[] = ["secre", "modelo", "conexiones"];
export const NOMBRE_SERVICIO: Record<IdServicio, string> = { secre: "La secre", modelo: "El modelo", conexiones: "Las conexiones" };

const ESTADOS = new Set<string>(["bien", "respaldo", "mal", "desconocido"]);

/** Lo que haya en `maquina.servicios`; `null` con un ordenador viejo (sin el campo). */
export function leerServicios(maquina: unknown): Servicios | null {
  if (!maquina || typeof maquina !== "object") return null;
  const s = (maquina as { servicios?: unknown }).servicios;
  if (!s || typeof s !== "object") return null;
  const fuera: Servicios = {};
  for (const id of ORDEN_SERVICIOS) {
    const x = (s as Record<string, unknown>)[id];
    if (!x || typeof x !== "object") continue;
    const o = x as Record<string, unknown>;
    let estado = typeof o.estado === "string" && ESTADOS.has(o.estado) ? (o.estado as EstadoServicio) : "desconocido";
    // `respaldo` solo tiene sentido en el modelo
    if (estado === "respaldo" && id !== "modelo") estado = "mal";
    fuera[id] = {
      estado,
      detalle: typeof o.detalle === "string" ? o.detalle.trim() : "",
      desde: typeof o.desde === "string" && leerFecha(o.desde) ? o.desde : null,
      caidas: Array.isArray(o.caidas) ? o.caidas.filter((c): c is string => typeof c === "string") : [],
    };
  }
  return Object.keys(fuera).length ? fuera : null;
}

/** `maquina.dormida`; `null` si no hay hueco o no se entiende. */
export function leerDormida(maquina: unknown): Dormida | null {
  const d = maquina && typeof maquina === "object" ? (maquina as { dormida?: unknown }).dormida : null;
  if (!d || typeof d !== "object") return null;
  const o = d as Record<string, unknown>;
  if (typeof o.desde !== "string" || typeof o.hasta !== "string" || !leerFecha(o.desde) || !leerFecha(o.hasta)) return null;
  return { desde: o.desde, hasta: o.hasta };
}

export type Tono = "bien" | "aviso" | "mal";
export type FilaServicio = { id: IdServicio; nombre: string; tono: Tono; detalle: string };
export type ResumenServicios = { tono: Tono; titulo: string; filas: FilaServicio[]; reconectable: boolean };

const TONO: Record<EstadoServicio, Tono> = { bien: "bien", respaldo: "aviso", desconocido: "aviso", mal: "mal" };

/** «desde las 9:40», «desde ayer a las 22:10», «desde el lunes 14 de diciembre». */
export function textoDesde(s: string | null, ahora: Date): string {
  const d = s ? leerFecha(s)?.d : null;
  if (!d) return "";
  const n = diasEntre(d, ahora);
  if (n === 0) return `desde las ${hora(d)}`;
  if (n === -1) return `desde ayer a las ${hora(d)}`;
  return `desde el ${fechaLarga(d, ahora)}`;
}

const DETALLE_POR_DEFECTO: Record<EstadoServicio, string> = {
  bien: "Bien",
  respaldo: "Va con el de respaldo",
  mal: "No responde",
  desconocido: "Sin datos todavía",
};

/** Lo que dice la lista de conexiones (`conexionesPorArreglar`): la misma frase en la tarjeta y en la fila. */
export function textoPorArreglar(n: number): string {
  return n === 0 ? "Todo en orden" : n === 1 ? "1 necesita que hagas algo" : `${n} necesitan que hagas algo`;
}

/**
 * La tarjeta de estado: lo peor manda en el título; «Reconectar» si algo está mal o no se sabe.
 * `porArreglar` (la lista de conexiones, si se tiene): la línea de las conexiones dice lo mismo
 * que la fila «Conexiones» de abajo; solo una caída que vea el ordenador (`mal`) pasa por delante.
 */
export function resumenServicios(s: Servicios, ahora: Date, porArreglar: number | null = null): ResumenServicios {
  const deLista = (id: IdServicio) => id === "conexiones" && porArreglar !== null && s.conexiones?.estado !== "mal";
  const filas: FilaServicio[] = ORDEN_SERVICIOS.filter((id) => s[id]).map((id) => {
    if (deLista(id)) return { id, nombre: NOMBRE_SERVICIO[id], tono: porArreglar ? "aviso" : "bien", detalle: textoPorArreglar(porArreglar!) };
    const x = s[id]!;
    const desde = x.estado === "bien" ? "" : textoDesde(x.desde, ahora);
    const detalle = [x.detalle || DETALLE_POR_DEFECTO[x.estado], desde].filter(Boolean).join(", ");
    return { id, nombre: NOMBRE_SERVICIO[id], tono: TONO[x.estado], detalle };
  });
  const peor: Tono = filas.some((f) => f.tono === "mal") ? "mal" : filas.some((f) => f.tono === "aviso") ? "aviso" : "bien";
  const titulo = peor === "bien" ? "Todo en marcha" : peor === "aviso" ? "Funciona, con algún aviso" : "Algo no va dentro de tu ordenador";
  const reconectable = ORDEN_SERVICIOS.some((id) => s[id] && !deLista(id) && (s[id]!.estado === "mal" || s[id]!.estado === "desconocido"));
  return { tono: peor, titulo, filas, reconectable };
}

/** «Estuvo apagada desde ayer a las 2:10 hasta hoy a las 9:40». */
export function textoDormida(d: Dormida, ahora: Date): string {
  const a = leerFecha(d.desde)!.d;
  const b = leerFecha(d.hasta)!.d;
  const cuando = (x: Date) => {
    const n = diasEntre(x, ahora);
    return n === 0 ? `hoy a las ${hora(x)}` : n === -1 ? `ayer a las ${hora(x)}` : `el ${fechaLarga(x, ahora)} a las ${hora(x)}`;
  };
  return `Estuvo apagada desde ${cuando(a)} hasta ${cuando(b)}`;
}

/** Lo que dice el botón tras pulsarlo, según lo que contestó el ordenador. */
export function textoReconectado(hecho: readonly string[], antes: Servicios | null, despues: Servicios | null): string {
  const seguian = despues ? ORDEN_SERVICIOS.filter((id) => despues[id]?.estado === "mal") : [];
  if (seguian.length) return `Sigue sin ir: ${seguian.map((id) => NOMBRE_SERVICIO[id].toLowerCase()).join(" y ")}.`;
  if (hecho.includes("secre") && antes?.secre?.estado === "mal") return "He reiniciado la secre y vuelve a estar atenta.";
  return "He vuelto a probar las conexiones; todo responde.";
}
