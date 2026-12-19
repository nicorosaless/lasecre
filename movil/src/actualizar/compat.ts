/**
 * ¿Encajan esta app y el ordenador de su dueño? (contratos-app.md §6.6)
 *
 * Cada amigo tiene su propio ordenador, con su propio ritmo de actualizaciones, y la app le llega
 * por EAS Update o TestFlight. Así que la app y el backend se dicen qué versión de la API hablan:
 *
 * - la app manda `X-Lasecre-Api: <API_APP>` en cada petición;
 * - `GET /api/instancia` del ordenador trae `api: {version, minima_app}`.
 *
 * Si el JS va por delante (el ordenador habla una API más vieja que la que la app necesita): «Tu
 * ordenador tiene que actualizarse», con un botón que lanza su actualización. Si va por detrás
 * (el ordenador ya no sirve a una app tan vieja): actualizar la app, por OTA si hay una para su
 * huella nativa o, si no, en TestFlight.
 *
 * Un ordenador de antes de esto no trae `api`: habla la versión 1.
 */

/** La versión de la API que habla este JS. Súbela solo con un cambio del contrato que no sea aditivo. */
export const API_APP = 1;
/** La API más vieja de ordenador con la que este JS funciona. */
export const MINIMA_ORDENADOR = 1;
export const CABECERA_API = "X-Lasecre-Api";

export type ApiOrdenador = { version: number; minima_app: number; testflight?: string };

/**
 * El enlace público de TestFlight que anuncia el ordenador (`config/lasecre/app.json` →
 * `api.testflight`), o `null` si aún no hay: entonces no se ofrece un botón que no lleva a nada.
 */
export function urlTestflight(api: Partial<ApiOrdenador> | null | undefined): string | null {
  const url = api?.testflight;
  return typeof url === "string" && url.startsWith("https://testflight.apple.com/") ? url : null;
}

export type Compatibilidad =
  | { estado: "ok" }
  | { estado: "ordenador"; ordenador: number; necesita: number }
  | { estado: "app"; app: number; necesita: number };

function entero(v: unknown, porDefecto: number): number {
  return typeof v === "number" && Number.isInteger(v) && v > 0 ? v : porDefecto;
}

export function compatibilidad(
  api: Partial<ApiOrdenador> | null | undefined,
  app: { api: number; minimaOrdenador: number } = { api: API_APP, minimaOrdenador: MINIMA_ORDENADOR },
): Compatibilidad {
  const ordenador = entero(api?.version, 1);
  const minimaApp = entero(api?.minima_app, 1);
  if (ordenador < app.minimaOrdenador) return { estado: "ordenador", ordenador, necesita: app.minimaOrdenador };
  if (app.api < minimaApp) return { estado: "app", app: app.api, necesita: minimaApp };
  return { estado: "ok" };
}

export type AvisoCompat = {
  titulo: string;
  texto: string;
  boton: { etiqueta: string; accion: "actualizar_ordenador" | "actualizar_app" | "testflight" } | null;
};

/** Qué decir. `otaParaEstaApp`: hay un JS nuevo para la huella nativa de este iPhone. */
export function aviso(c: Compatibilidad, otaParaEstaApp: boolean, enMarcha = false): AvisoCompat | null {
  if (c.estado === "ok") return null;
  if (c.estado === "ordenador") {
    return {
      titulo: "Tu ordenador tiene que actualizarse",
      texto: enMarcha
        ? "Se está actualizando. La app vuelve a funcionar entera en cuanto acabe."
        : "Esta versión de la app necesita una más nueva de la secre en tu ordenador.",
      boton: enMarcha ? null : { etiqueta: "Actualizar el ordenador", accion: "actualizar_ordenador" },
    };
  }
  if (otaParaEstaApp) {
    return {
      titulo: "Hay que actualizar la app",
      texto: "Tu ordenador ya usa una versión más nueva. La app se actualiza en un momento.",
      boton: { etiqueta: "Actualizar ahora", accion: "actualizar_app" },
    };
  }
  return {
    titulo: "Actualiza la app en TestFlight",
    texto: "Tu ordenador ya usa una versión más nueva y esta app no puede ponerse al día sola.",
    boton: { etiqueta: "Abrir TestFlight", accion: "testflight" },
  };
}
