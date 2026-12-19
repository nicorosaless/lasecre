/**
 * Los adjuntos del compositor, sin React Native (se prueba en Node).
 *
 * Cada fichero elegido entra «subiendo» y se sube a tu ordenador uno detrás de otro
 * (`POST /api/chat/adjuntos`, ≤ 25 MB): así nunca hay varios ficheros grandes en memoria
 * a la vez. Al subir queda «listo» con su `id`; si falla, «error» con «Reintentar». El
 * mensaje solo sale cuando todos están listos y lleva `[{id}]` (más nombre, tipo y
 * tamaño para pintar la burbuja y la cola offline).
 */
import type { AdjuntoApi, AdjuntoMensaje } from "../api/tipos";

export { adjuntosDeRegistro } from "../api/chat";
export type { AdjuntoMensaje };

/** El tope del enlace (`chat_adjuntos.TOPE_BYTES`). */
export const TOPE_BYTES = 25 * 1024 * 1024;
/** Lo más que acepta un mensaje (`MAX_ADJUNTOS` del enlace). */
export const MAX_ADJUNTOS = 10;

export const TEXTO_ADJUNTOS = {
  subiendo: "Subiendo…",
  grande: "Pasa de 25 MB",
  sinRed: "Sin conexión con tu máquina",
  noSube: "No se pudo subir",
  reintentar: "Reintentar",
  demasiados: `Como mucho ${MAX_ADJUNTOS} por mensaje`,
  sinCamara: "La secre no tiene la cámara. Dale permiso en Ajustes.",
  noAbre: "No se pudo abrir. Prueba otra vez.",
};

export type EstadoSubida = "subiendo" | "listo" | "error";

/** Un adjunto en el compositor. `uri`: el fichero en el iPhone (o la imagen pegada, `data:`). */
export type AdjuntoLocal = {
  clave: string;
  nombre: string;
  tipo: string;
  bytes: number | null;
  uri: string;
  st: EstadoSubida;
  /** el de la caja, al subir */
  id?: string;
  error?: string;
};

export type Elegido = { nombre: string; tipo: string; bytes: number | null; uri: string };

export type AccionAdjuntos =
  | { tipo: "anadir"; elegidos: Elegido[]; claves: string[] }
  | { tipo: "subido"; clave: string; ficha: AdjuntoApi }
  | { tipo: "fallo"; clave: string; mensaje: string }
  | { tipo: "reintentar"; clave: string }
  | { tipo: "quitar"; clave: string }
  /** el mensaje ha salido: el compositor queda limpio */
  | { tipo: "vaciar" };

const demasiadoGrande = (bytes: number | null) => bytes !== null && bytes > TOPE_BYTES;

export function reducirAdjuntos(lista: AdjuntoLocal[], a: AccionAdjuntos): AdjuntoLocal[] {
  switch (a.tipo) {
    case "anadir": {
      const hueco = Math.max(0, MAX_ADJUNTOS - lista.length);
      const nuevos = a.elegidos.slice(0, hueco).map((e, i): AdjuntoLocal => {
        const clave = a.claves[i] ?? `${lista.length + i}`;
        return demasiadoGrande(e.bytes) ? { ...e, clave, st: "error", error: TEXTO_ADJUNTOS.grande } : { ...e, clave, st: "subiendo" };
      });
      return nuevos.length ? [...lista, ...nuevos] : lista;
    }
    case "subido":
      return lista.map((x) => (x.clave === a.clave && x.st === "subiendo" ? { ...x, st: "listo", id: a.ficha.id, tipo: a.ficha.tipo || x.tipo, bytes: a.ficha.bytes, error: undefined } : x));
    case "fallo":
      return lista.map((x) => (x.clave === a.clave && x.st === "subiendo" ? { ...x, st: "error", error: a.mensaje } : x));
    case "reintentar":
      return lista.map((x) => (x.clave === a.clave && x.st === "error" && puedeReintentar(x) ? { ...x, st: "subiendo", error: undefined } : x));
    case "quitar":
      return lista.filter((x) => x.clave !== a.clave);
    case "vaciar":
      return lista.length ? [] : lista;
  }
}

/** Uno que pasa de 25 MB no se arregla reintentando. */
export function puedeReintentar(x: AdjuntoLocal): boolean {
  return x.st === "error" && !demasiadoGrande(x.bytes);
}

/** El siguiente a subir: el primero «subiendo», si no hay otro en curso. */
export function siguienteASubir(lista: AdjuntoLocal[], enCurso: string | null): AdjuntoLocal | null {
  if (enCurso && lista.some((x) => x.clave === enCurso && x.st === "subiendo")) return null;
  return lista.find((x) => x.st === "subiendo") ?? null;
}

export type ResumenEnvio = {
  /** no hay ninguno o están todos listos: se puede enviar */
  puede: boolean;
  /** hay alguno y están todos listos: se puede enviar sin texto */
  soloAdjuntos: boolean;
  subiendo: number;
  errores: number;
  /** los listos, en orden, para el mensaje */
  listos: AdjuntoMensaje[];
};

export function resumenEnvio(lista: AdjuntoLocal[]): ResumenEnvio {
  const subiendo = lista.filter((x) => x.st === "subiendo").length;
  const errores = lista.filter((x) => x.st === "error").length;
  const listos = lista.flatMap((x): AdjuntoMensaje[] =>
    x.st === "listo" && x.id ? [{ id: x.id, nombre: x.nombre, tipo: x.tipo, bytes: x.bytes ?? 0, uri: x.uri }] : [],
  );
  const puede = subiendo === 0 && errores === 0;
  return { puede, soloAdjuntos: puede && listos.length > 0, subiendo, errores, listos };
}

/** Por qué no se subió, en palabras. `estado`: el HTTP, o 0 si no hubo red. */
export function mensajeDeFalloSubida(estado: number): string {
  if (estado === 413) return TEXTO_ADJUNTOS.grande;
  if (estado === 0) return TEXTO_ADJUNTOS.sinRed;
  return TEXTO_ADJUNTOS.noSube;
}

/* ---------- tipo → icono y etiqueta ---------- */

export type ClaseAdjunto = "imagen" | "pdf" | "audio" | "video" | "documento" | "otro";

const EXT: Record<string, ClaseAdjunto> = {
  jpg: "imagen", jpeg: "imagen", png: "imagen", heic: "imagen", heif: "imagen", gif: "imagen", webp: "imagen",
  pdf: "pdf",
  m4a: "audio", mp3: "audio", wav: "audio", aac: "audio", ogg: "audio", opus: "audio", flac: "audio",
  mp4: "video", mov: "video", m4v: "video", webm: "video",
  doc: "documento", docx: "documento", odt: "documento", rtf: "documento", txt: "documento", md: "documento",
  pages: "documento", xls: "documento", xlsx: "documento", ods: "documento", csv: "documento", numbers: "documento",
  ppt: "documento", pptx: "documento", odp: "documento", key: "documento",
};

/** Por el tipo MIME y, si no dice nada, por la extensión. */
export function claseDeAdjunto(tipo: string, nombre = ""): ClaseAdjunto {
  const t = (tipo || "").toLowerCase().split(";")[0]!.trim();
  if (t.startsWith("image/")) return "imagen";
  if (t === "application/pdf") return "pdf";
  if (t.startsWith("audio/")) return "audio";
  if (t.startsWith("video/")) return "video";
  if (t.startsWith("text/") || /word|opendocument|officedocument|msexcel|ms-excel|powerpoint|rtf|iwork/.test(t)) return "documento";
  const ext = nombre.toLowerCase().match(/\.([a-z0-9]{1,8})$/)?.[1];
  return (ext && EXT[ext]) || "otro";
}

export const FICHA_CLASE: Record<ClaseAdjunto, { icono: "photo" | "pdf" | "audio" | "video" | "doc" | "file"; etiqueta: string }> = {
  imagen: { icono: "photo", etiqueta: "Imagen" },
  pdf: { icono: "pdf", etiqueta: "PDF" },
  audio: { icono: "audio", etiqueta: "Audio" },
  video: { icono: "video", etiqueta: "Vídeo" },
  documento: { icono: "doc", etiqueta: "Documento" },
  otro: { icono: "file", etiqueta: "Archivo" },
};

/** «340 KB», «1,2 MB». Sin bytes conocidos, vacío. */
export function tamano(bytes: number | null | undefined): string {
  if (bytes === null || bytes === undefined || !Number.isFinite(bytes) || bytes < 0) return "";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  const mb = bytes / (1024 * 1024);
  return `${(mb < 10 ? Math.round(mb * 10) / 10 : Math.round(mb)).toString().replace(".", ",")} MB`;
}

/** Corta por el medio y deja la extensión: «Práctica 3 de…final.pdf». */
export function nombreCorto(nombre: string, max = 22): string {
  const n = nombre.trim();
  if (n.length <= max) return n;
  const ext = n.match(/(\.[A-Za-z0-9]{1,8})$/)?.[1] ?? "";
  const cuerpo = n.slice(0, n.length - ext.length);
  const queda = Math.max(4, max - ext.length - 1);
  const ini = Math.ceil(queda * 0.6);
  const fin = queda - ini;
  return `${cuerpo.slice(0, ini)}…${fin > 0 ? cuerpo.slice(-fin) : ""}${ext}`;
}

/** «PDF · 1,2 MB». */
export function lineaFicha(a: { tipo: string; nombre: string; bytes: number | null }): string {
  return [FICHA_CLASE[claseDeAdjunto(a.tipo, a.nombre)].etiqueta, tamano(a.bytes)].filter(Boolean).join(" · ");
}

/** Un nombre para lo que no lo trae (cámara, pegado): «Foto 18.50.jpg». */
export function nombrePorDefecto(base: "Foto" | "Imagen pegada", ahora: Date, ext = "jpg"): string {
  const hh = String(ahora.getHours()).padStart(2, "0");
  const mm = String(ahora.getMinutes()).padStart(2, "0");
  return `${base} ${hh}.${mm}.${ext}`;
}

/**
 * El nombre con la extensión del fichero que llega: iOS pasa «IMG_1.HEIC» a JPEG al elegirla,
 * y el nombre tiene que decirlo (`IMG_1.jpg`).
 */
export function nombreConExtension(nombre: string, uri: string): string {
  const real = uri.split(/[?#]/)[0]!.match(/\.([A-Za-z0-9]{1,8})$/)?.[1];
  if (!real) return nombre;
  const m = nombre.match(/^(.*)\.([A-Za-z0-9]{1,8})$/);
  if (!m) return `${nombre}.${real.toLowerCase()}`;
  return m[2]!.toLowerCase() === real.toLowerCase() || (/^jpe?g$/i.test(m[2]!) && /^jpe?g$/i.test(real)) ? nombre : `${m[1]}.${real.toLowerCase()}`;
}

/** Los bytes de una imagen en base64 (`data:…;base64,XXXX`), sin decodificarla. */
export function bytesDeDataUri(uri: string): number | null {
  const i = uri.indexOf(";base64,");
  if (!uri.startsWith("data:") || i < 0) return null;
  const b64 = uri.slice(i + 8);
  const relleno = b64.endsWith("==") ? 2 : b64.endsWith("=") ? 1 : 0;
  return Math.floor((b64.length * 3) / 4) - relleno;
}
