/**
 * Lo que decide el gesto de una burbuja, sin React Native (se prueba en Node): qué se copia,
 * qué enlaces van al rotor de VoiceOver, qué ofrece el menú y qué dice la pista.
 */
import { analizar, enlacesDe, textoParaCopiar } from "../../ui/markdown";

export const COPIAR = "Copiar";
export const SELECCIONAR = "Seleccionar texto";
export const FALLO = "Esto falló";
export const YA_APUNTADO = "Ya está apuntado";

export type ItemBurbuja = { label: string; icono: "copiar" | "seleccionar" | "bandera"; desactivado?: boolean };

/**
 * Lo de la secre es Markdown: se copia sin marcas y con la URL de cada enlace. Lo que escribe
 * Lo del usuario se pinta tal cual, así que se copia tal cual («---» o «a *b* c» no son formato).
 */
export function contenidoBurbuja(texto: string, esMarkdown: boolean): { copiar: string; enlaces: { texto: string; url: string }[] } {
  if (!esMarkdown) return { copiar: texto, enlaces: [] };
  const bloques = analizar(texto);
  return { copiar: textoParaCopiar(bloques), enlaces: enlacesDe(bloques) };
}

/**
 * El menú de mantener pulsado. Sin texto (una respuesta solo con adjuntos) no hay nada que copiar.
 * `conFallo`: es una respuesta de la secre que se puede marcar en este modo (hay `seq` y cliente).
 */
export function itemsBurbuja(o: { hayTexto: boolean; conFallo: boolean; marcable: boolean }): ItemBurbuja[] {
  const items: ItemBurbuja[] = o.hayTexto
    ? [
        { label: COPIAR, icono: "copiar" },
        { label: SELECCIONAR, icono: "seleccionar" },
      ]
    : [];
  if (o.conFallo) items.push(o.marcable ? { label: FALLO, icono: "bandera" } : { label: YA_APUNTADO, icono: "bandera", desactivado: true });
  return items;
}

/** La pista de VoiceOver: solo lo que de verdad se puede hacer. */
export function pistaBurbuja(o: { hayTexto: boolean; marcable: boolean }): string | undefined {
  if (o.hayTexto) return o.marcable ? "Mantén pulsado para copiar o marcar como fallo" : "Mantén pulsado para copiar";
  return o.marcable ? "Mantén pulsado para marcar como fallo" : undefined;
}
