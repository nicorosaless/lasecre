/**
 * Emparejar (docs/lasecre/onboarding-v2.md, pasos 2 y 3): qué hacer con cada QR que ve la cámara y
 * qué contar cuando no se puede emparejar. Puro, para probarlo en Node.
 */
import type { MotivoEmparejar } from "../api/cliente";
import { analizarEnlace, type Oferta } from "../api/enlace";
import { COMANDO_EMPAREJAR } from "./bienvenida";

/* ---------- la cámara ---------- */

/** La cámara repite el mismo QR muchas veces por segundo: el mismo aviso no sale más a menudo. */
export const REPETIR_AVISO_MS = 4000;

export type MemoriaQr = {
  /** lo último que se atendió, y cuándo */
  visto: string | null;
  cuando: number;
  /** el código que ya se intentó: no se vuelve a mandar solo */
  usado: string | null;
};
export const MEMORIA_QR: MemoriaQr = { visto: null, cuando: 0, usado: null };

export type Lectura = { que: "nada" } | { que: "avisar"; texto: string } | { que: "emparejar"; oferta: Oferta };

export function leerQr(texto: string, m: MemoriaQr, ahora: number): { lectura: Lectura; memoria: MemoriaQr } {
  if (texto === m.visto && ahora - m.cuando < REPETIR_AVISO_MS) return { lectura: { que: "nada" }, memoria: m };
  const oferta = analizarEnlace(texto);
  const memoria = { ...m, visto: texto, cuando: ahora };
  if (!oferta) return { lectura: { que: "avisar", texto: "Ese QR no es el mío. Busca el que sale en tu servidor." }, memoria };
  if (oferta.codigo === m.usado) return { lectura: { que: "avisar", texto: "Ese QR ya lo he probado. Saca otro en tu servidor." }, memoria };
  return { lectura: { que: "emparejar", oferta }, memoria: { ...memoria, usado: oferta.codigo } };
}

/* ---------- cuando no se puede ---------- */

export type FalloEmparejar = {
  titulo: string;
  texto: string;
  /** lo que hay que escribir en el servidor, para copiarlo */
  comando?: string;
  /** Tailscale es lo que falla: botón para abrirlo */
  tailscale: boolean;
  /** el mismo código sigue valiendo: «Reintentar» lo manda otra vez */
  reintentar: boolean;
};

const CODIGO_NUEVO = "Caduca a los 10 minutos y solo sirve una vez. Saca otro en tu servidor con este comando.";

export function falloEmparejar(motivo: MotivoEmparejar): FalloEmparejar {
  switch (motivo) {
    case "sin_red":
      return {
        titulo: "No llego a tu servidor",
        texto: "Lo más probable es que Tailscale esté apagado en este iPhone. Ábrelo, enciéndelo y vuelve aquí.",
        tailscale: true,
        reintentar: true,
      };
    case "caducado":
    case "codigo":
      return { titulo: "Ese código ya no vale", texto: CODIGO_NUEVO, comando: COMANDO_EMPAREJAR, tailscale: false, reintentar: false };
    case "invalido":
      return { titulo: "Ese código no está bien", texto: "Compruébalo o saca otro en tu servidor con este comando.", comando: COMANDO_EMPAREJAR, tailscale: false, reintentar: false };
    case "no_dueno":
      return {
        titulo: "Ese servidor es de otra cuenta",
        texto: "En este iPhone, entra en Tailscale con la misma cuenta que usaste en tu servidor.",
        tailscale: true,
        reintentar: true,
      };
    case "demasiados":
      return { titulo: "Demasiados intentos seguidos", texto: "Espera un minuto y vuelve a probar.", tailscale: false, reintentar: true };
    case "servidor":
      return { titulo: "Tu servidor ha fallado", texto: "He llegado a él, pero no ha podido emparejarme. Vuelve a probar en un momento.", tailscale: false, reintentar: true };
  }
}

/** Tras cerrar un fallo: si el código sigue valiendo, la cámara lo puede volver a leer. */
export function trasFallo(m: MemoriaQr, motivo: MotivoEmparejar): MemoriaQr {
  return falloEmparejar(motivo).reintentar ? MEMORIA_QR : m;
}

/** «abcdefgh» → «ABCD-EFGH» mientras se escribe. */
export function escribirCodigo(v: string): string {
  const limpio = v.toUpperCase().replace(/[^0-9A-Z]/g, "").slice(0, 8);
  return limpio.length > 4 ? `${limpio.slice(0, 4)}-${limpio.slice(4)}` : limpio;
}
