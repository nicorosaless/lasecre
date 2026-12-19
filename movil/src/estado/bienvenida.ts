import type { Ilustracion } from "../ui/ilustraciones";

/**
 * Bienvenida de 5 pasos (revisión Naru real §2.3) y la decisión de qué pinta la app sin demo.
 * Puro, para probarlo sin React Native.
 */

/** Marca en AsyncStorage: la bienvenida ya se vio (o se saltó). */
export const CLAVE_BIENVENIDA = "naru.bienvenida.v1";

/** El de `INSTALL.md` («A mano»); un test comprueba que sigue siendo el mismo. */
export const COMANDO_INSTALAR = "curl -fsSL https://raw.githubusercontent.com/nicorosaless/lasecre/main/scripts/instalar.sh | bash";

export type Pintar = "esperando" | "bienvenida" | "bienvenida-corta" | "emparejar" | "app";

/**
 * - `vista`: la marca de la bienvenida; `null` mientras se lee.
 * - `sesion`: la fase de `estado/real.tsx`.
 * - `enlace`: la app se abrió (o recibió) un `secre://emparejar…` en esta ejecución.
 *
 * Con enlace, se empareja primero y después se enseñan los pasos 1–4 («bienvenida-corta»).
 * Quien ya tenía sesión antes de que existiera la bienvenida entra directo (la tiene en
 * Configuración › Cómo funciona Naru).
 */
export function quePintar({ vista, sesion, enlace }: { vista: boolean | null; sesion: "cargando" | "sin" | "lista"; enlace: boolean }): Pintar {
  if (vista === null || sesion === "cargando") return "esperando";
  if (sesion === "lista") return enlace && !vista ? "bienvenida-corta" : "app";
  if (enlace || vista) return "emparejar";
  return "bienvenida";
}

export type PasoBienvenida = { id: string; titulo: string; texto: string; ilus: Ilustracion };

const PASOS: PasoBienvenida[] = [
  { id: "hola", titulo: "Hola, soy tu secre.", texto: "Vivo en tu ordenador, no en la nube. Este iPhone solo me habla.", ilus: "portatil" },
  { id: "pide", titulo: "Pídeme cosas.", texto: "Escríbeme como a una persona. Arriba ves en qué estoy.", ilus: "mensajes" },
  {
    id: "ok",
    titulo: "Nada sale sin tu OK.",
    texto: "Te pido aprobación y tienes 10 s para deshacer. Nunca entrego, borro ni pago por mi cuenta.",
    ilus: "escudo",
  },
  { id: "avisos", titulo: "Te aviso de lo que importa.", texto: "En Bandeja y Plazos, cada fecha con su fuente.", ilus: "agenda" },
  { id: "conecta", titulo: "Conecta tu ordenador.", texto: "Tu ordenador te enseña un QR y un código. Con cualquiera de los dos, quedamos emparejados.", ilus: "llave" },
];

/** Los cinco pasos; sin el de conectar cuando ya hay sesión (tras emparejar o desde Configuración). */
export function pasosBienvenida(conConectar: boolean): PasoBienvenida[] {
  return conConectar ? [...PASOS] : PASOS.slice(0, 4);
}
