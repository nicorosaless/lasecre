/**
 * «Esto falló»: el estado de cada respuesta de la secre que el usuario marca en el chat.
 *
 * Se guarda por `seq` del diario (el del `final` de esa burbuja): es lo que el servidor
 * enlaza con el turno de Hermes (`POST /api/chat/fallos`). Sin `seq` (aún escribe, o es
 * la demo) no se puede marcar. Copiar no pasa por aquí: siempre se puede.
 */
import type { ItemChat } from "../api/chat";
import { Servidor } from "../api/errores";

export const MAX_MOTIVO = 280;

/** enviando → activo ⇄ deshaciendo → (nada); `error` vuelve a dejar marcar. */
export type EstadoFallo =
  | { st: "enviando"; uid: string }
  /** `aviso`: no se pudo quitar la marca; «Deshacer» lo reintenta */
  | { st: "activo"; id: string; aviso?: string }
  | { st: "deshaciendo"; id: string }
  | { st: "error"; texto: string };

export type Fallos = Readonly<Record<number, EstadoFallo>>;

export type AccionFallo =
  | { tipo: "enviar"; seq: number; uid: string }
  | { tipo: "apuntado"; seq: number; id: string }
  | { tipo: "deshacer"; seq: number }
  | { tipo: "deshecho"; seq: number }
  | { tipo: "error"; seq: number; texto: string }
  /** otro cliente (re-emparejar): lo marcado era de la caja anterior */
  | { tipo: "reiniciar" }
  /** lo que ya está apuntado en tu ordenador (`GET /api/chat/fallos`) */
  | { tipo: "servidor"; activos: readonly { id: string; seq: number }[] };

/** El `seq` de una respuesta de la secre ya cerrada, o null si no se puede marcar. */
export function seqMarcable(item: ItemChat | undefined): number | null {
  if (!item || item.clase !== "mensaje" || item.quien !== "naru" || item.provisional) return null;
  return typeof item.seq === "number" && item.seq > 0 ? item.seq : null;
}

/** ¿Se ofrece «Esto falló»? No si ya está apuntado o a medias. */
export function sePuedeMarcar(f: EstadoFallo | undefined): boolean {
  return !f || f.st === "error";
}

export function limpiarMotivo(texto: string): string | undefined {
  const t = texto.replace(/[\u0000-\u001f\u007f]+/g, " ").trim().slice(0, MAX_MOTIVO);
  return t || undefined;
}

function sin(f: Fallos, seq: number): Fallos {
  const n = { ...f };
  delete n[seq];
  return n;
}

export function reducirFallos(f: Fallos, a: AccionFallo): Fallos {
  switch (a.tipo) {
    case "enviar":
      return sePuedeMarcar(f[a.seq]) ? { ...f, [a.seq]: { st: "enviando", uid: a.uid } } : f;
    case "apuntado":
      return { ...f, [a.seq]: { st: "activo", id: a.id } };
    case "deshacer": {
      const x = f[a.seq];
      return x?.st === "activo" ? { ...f, [a.seq]: { st: "deshaciendo", id: x.id } } : f;
    }
    case "deshecho":
      return sin(f, a.seq);
    case "error": {
      const x = f[a.seq];
      /* si falla deshacer, sigue apuntado, con el aviso y «Deshacer» para reintentar */
      if (x?.st === "deshaciendo") return { ...f, [a.seq]: { st: "activo", id: x.id, ...(a.texto ? { aviso: a.texto } : {}) } };
      return { ...f, [a.seq]: { st: "error", texto: a.texto } };
    }
    case "reiniciar":
      return {};
    case "servidor": {
      const n: Record<number, EstadoFallo> = {};
      for (const [k, v] of Object.entries(f)) if (v.st !== "activo") n[Number(k)] = v;
      for (const x of a.activos) if (!n[x.seq] || n[x.seq]?.st === "error") n[x.seq] = { st: "activo", id: x.id };
      return n;
    }
  }
}

/** La línea bajo la burbuja, o null si no hay nada que decir. */
export function lineaFallo(f: EstadoFallo | undefined): { texto: string; deshacer: boolean; tono: "normal" | "mal" } | null {
  if (!f) return null;
  if (f.st === "enviando") return { texto: "Apuntando…", deshacer: false, tono: "normal" };
  if (f.st === "activo") return f.aviso ? { texto: f.aviso, deshacer: true, tono: "mal" } : { texto: "Apuntado como fallo", deshacer: true, tono: "normal" };
  if (f.st === "deshaciendo") return { texto: "Quitando la marca…", deshacer: false, tono: "normal" };
  return { texto: f.texto, deshacer: false, tono: "mal" };
}

/** Lo que deja `POST /api/chat/fallos`: un reporte que ya estaba deshecho no queda activo. */
export function accionTrasMarcar(seq: number, r: { id: string; estado: "activo" | "deshecho" }): AccionFallo {
  return r.estado === "deshecho" ? { tipo: "deshecho", seq } : { tipo: "apuntado", seq, id: r.id };
}

/** Si falla «Deshacer»: con 404 ese reporte ya no existe (se quita la marca); si no, se avisa. */
export function accionTrasDeshacerFallido(seq: number, e: unknown): AccionFallo {
  if (e instanceof Servidor && e.estado === 404) return { tipo: "deshecho", seq };
  return { tipo: "error", seq, texto: "No he podido quitar la marca. Prueba otra vez." };
}

type Vista = { conectado: boolean; activa: boolean };

/** ¿Volver a pedir lo apuntado? Al recuperar la conexión o al volver a primer plano con ella. */
export function debeRecargarFallos(antes: Vista, ahora: Vista): boolean {
  return ahora.conectado && (!antes.conectado || !antes.activa) && ahora.activa;
}
