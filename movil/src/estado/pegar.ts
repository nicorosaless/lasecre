/**
 * «Pegar lo copiado» encima del compositor, sin React Native (se prueba en Node).
 *
 * Solo se pregunta si hay algo (`hasStringAsync` / `hasImageAsync`: no saltan el aviso de
 * privacidad de iOS); el portapapeles se lee al tocar el chip. `expo-clipboard` no da el
 * `changeCount` de iOS, así que cada «generación» es lo que hubo entre dos cambios posibles:
 * un aviso de `addClipboardListener` (`cambio`) o una vuelta a primer plano (`volver`: pudo
 * copiarse algo en otra app). Se ofrece al enfocar el compositor y en cada cambio posible;
 * si lo cierras o lo usas, no vuelve hasta el siguiente.
 */

export type QueHay = "texto" | "imagen";

export type EstadoPegar = {
  gen: number;
  /** generación en la que se cerró o se usó: hasta que cambie, nada */
  cerradoGen: number | null;
  oferta: QueHay | null;
  /** lo último pegado de texto; si el compositor ya lo tiene, no se ofrece otra vez */
  leido: string | null;
};

export type AccionPegar =
  | { tipo: "cambio" }
  | { tipo: "volver" }
  /** lo que dicen `hasStringAsync` y `hasImageAsync`, y lo que hay escrito */
  | { tipo: "sondeo"; hayTexto: boolean; hayImagen: boolean; compositor: string }
  | { tipo: "cerrar" }
  | { tipo: "usado"; texto?: string };

export const pegarInicial: EstadoPegar = { gen: 0, cerradoGen: null, oferta: null, leido: null };

export const TEXTO_PEGAR = { chip: "Pegar lo copiado", texto: "texto", imagen: "imagen", cerrar: "No pegar" };

/** ¿El compositor ya tiene esto? Espacios aparte. */
export function yaEsta(compositor: string, texto: string): boolean {
  const t = texto.trim();
  return t.length > 0 && compositor.includes(t);
}

export function reducirPegar(e: EstadoPegar, a: AccionPegar): EstadoPegar {
  switch (a.tipo) {
    case "cambio":
      // Algo nuevo de verdad: lo pegado antes ya no cuenta.
      return { ...e, gen: e.gen + 1, oferta: null, leido: null };
    case "volver":
      // Pudo cambiar fuera; si no cambió, lo pegado ya está en el compositor y no se repite.
      return { ...e, gen: e.gen + 1, oferta: null };
    case "sondeo": {
      if (e.cerradoGen === e.gen) return e.oferta === null ? e : { ...e, oferta: null };
      // Una imagen copiada suele traer también su enlace en texto: manda la imagen.
      let oferta: QueHay | null = a.hayImagen ? "imagen" : a.hayTexto ? "texto" : null;
      if (oferta === "texto" && e.leido !== null && yaEsta(a.compositor, e.leido)) oferta = null;
      return oferta === e.oferta ? e : { ...e, oferta };
    }
    case "cerrar":
      return { ...e, oferta: null, cerradoGen: e.gen };
    case "usado":
      return { ...e, oferta: null, cerradoGen: e.gen, leido: a.texto?.trim() ? a.texto : e.leido };
  }
}

/** Lo que se mete en el compositor al tocar «Pegar»: nada si está vacío o ya está escrito. */
export function textoAPegar(compositor: string, leido: string): string | null {
  if (!leido.trim() || yaEsta(compositor, leido)) return null;
  return leido;
}
