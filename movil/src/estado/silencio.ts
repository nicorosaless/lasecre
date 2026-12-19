/**
 * «Silenciar todo hasta…»: lo único que queda de la pantalla de Avisos (martes 15 de
 * diciembre de 2026). La secre decide qué es urgente y se le corrige hablando. Contrato:
 * `docs/lasecre/contratos-app.md` § 4. Puro, para probarlo en Node.
 */
import { diasEntre, fechaLarga, hora, leerFecha } from "./adaptar";

export const CLAVE_SILENCIO = "lasecre.silencio.v1";

export type OpcionSilencio = { id: string; texto: string; hasta: Date };

const a = (d: Date, dias: number, h: number, m = 0) => new Date(d.getFullYear(), d.getMonth(), d.getDate() + dias, h, m);

/** Lo que se ofrece al tocar la fila: una hora, esta noche, mañana por la mañana y el lunes. */
export function opcionesSilencio(ahora: Date): OpcionSilencio[] {
  const fuera: OpcionSilencio[] = [{ id: "hora", texto: "Una hora", hasta: new Date(ahora.getTime() + 3_600_000) }];
  if (ahora.getHours() < 20) fuera.push({ id: "noche", texto: "Hasta esta noche a las 22:00", hasta: a(ahora, 0, 22) });
  fuera.push({ id: "manana", texto: "Hasta mañana a las 8:00", hasta: a(ahora, 1, 8) });
  const lunes = ((8 - ahora.getDay()) % 7) || 7;
  if (lunes > 1) fuera.push({ id: "lunes", texto: `Hasta el ${fechaLarga(a(ahora, lunes, 8), ahora)} a las 8:00`, hasta: a(ahora, lunes, 8) });
  return fuera;
}

/** `null` si no hay silencio o ya pasó. */
export function silencioVigente(hasta: string | null | undefined, ahora: Date): Date | null {
  if (!hasta) return null;
  const d = leerFecha(hasta)?.d;
  return d && d.getTime() > ahora.getTime() ? d : null;
}

/** La línea bajo «Silenciar todo hasta…»: «Sin silenciar…», «Hasta hoy a las 22:00», «Hasta el lunes 21 de diciembre a las 8:00». */
export function textoSilencio(hasta: Date | null, ahora: Date): string {
  if (!hasta) return "Sin silenciar. Lo urgente suena; lo demás espera en la Bandeja.";
  const n = diasEntre(hasta, ahora);
  const dia = n === 0 ? "hoy" : n === 1 ? "mañana" : `el ${fechaLarga(hasta, ahora)}`;
  return `Hasta ${dia} a las ${hora(hasta)}`;
}

/** Lo guardado en el teléfono cuando el ordenador no tiene `/api/silencio`. */
export function leerSilencioLocal(crudo: string | null): string | null {
  if (!crudo) return null;
  return leerFecha(crudo) ? crudo : null;
}
