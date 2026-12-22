/**
 * Conectar algo del onboarding, de principio a fin: pedirlo al servidor, abrir la página, mandar la
 * vuelta y, si la cuenta pide dos permisos, seguir con el segundo. Lo que toca iOS y la red entra
 * por `Entorno`: aquí no hay React Native y se prueba en Node.
 */
import type { Cliente } from "../api/cliente";
import {
  buscarHerramienta,
  faltaOtroPermiso,
  interpretarConectar,
  interpretarFallo,
  partesListas,
  textoFallo,
  VOLVER,
  type Herramienta,
  type Onboarding,
} from "./onboarding";

export type ApiOnboarding = Pick<
  Cliente,
  "onboarding" | "ponerCerebro" | "guardarComposio" | "conectarHerramienta" | "vueltaHerramienta" | "claveHerramienta" | "finOnboarding"
>;

/** Cómo se cerró la página: volvió con su dirección o la cerró la persona. */
export type VueltaWeb = { volvio: boolean; url?: string };

export type Entorno = {
  api: ApiOnboarding;
  abrirWeb: (url: string) => Promise<VueltaWeb>;
  /** vuelve a leer el onboarding; `null` si no contesta */
  refrescar: () => Promise<Onboarding | null>;
  esperar: (ms: number) => Promise<void>;
};

export type Resultado =
  | { fin: "hecho" }
  /** ha vuelto bien, pero el servidor aún no lo da por encendido: sigue el refresco de cada 3 s */
  | { fin: "esperando" }
  | { fin: "cancelado" }
  | { fin: "codigo"; url: string; codigo: string }
  | { fin: "composio"; url: string }
  | { fin: "error"; texto: string };

/** El servidor puede tardar un momento en ver el permiso recién dado. */
const INTENTOS_PARTE = 3;
const ENTRE_INTENTOS_MS = 1500;

async function leerTrasVolver(id: string, listasAntes: number, e: Entorno): Promise<Herramienta | null> {
  let h: Herramienta | null = null;
  for (let i = 0; i < INTENTOS_PARTE; i++) {
    if (i) await e.esperar(ENTRE_INTENTOS_MS);
    h = buscarHerramienta(await e.refrescar(), id) ?? h;
    if (!h || h.partes.length < 2 || partesListas(h) > listasAntes || h.estado === "error") return h;
  }
  return h;
}

export async function conectarHerramienta(id: string, antes: Herramienta | null, e: Entorno, segunda = false): Promise<Resultado> {
  let accion;
  try {
    accion = interpretarConectar(await e.api.conectarHerramienta(id, VOLVER));
  } catch (x) {
    accion = interpretarFallo(x);
  }
  if (accion.que === "error") return { fin: "error", texto: accion.texto };
  if (accion.que === "composio") return { fin: "composio", url: accion.url };
  if (accion.que === "codigo") return { fin: "codigo", url: accion.url, codigo: accion.codigo };
  if (accion.que === "hecho") {
    await e.refrescar();
    return { fin: "hecho" };
  }

  const web = await e.abrirWeb(accion.url);
  if (accion.vuelta && web.volvio && web.url) {
    try {
      await e.api.vueltaHerramienta(id, web.url);
    } catch (x) {
      await e.refrescar();
      return { fin: "error", texto: textoFallo(x) };
    }
  }
  const h = web.volvio ? await leerTrasVolver(id, antes ? partesListas(antes) : 0, e) : buscarHerramienta(await e.refrescar(), id);

  if (h && faltaOtroPermiso(h)) {
    // Google: el segundo permiso sale solo, una vez. Si cerró la página, no se le vuelve a abrir.
    if (web.volvio && !segunda) return conectarHerramienta(id, h, e, true);
    return web.volvio || partesListas(h) > 0 ? { fin: "hecho" } : { fin: "cancelado" };
  }
  if (h?.estado === "encendido") return { fin: "hecho" };
  if (h?.estado === "error") return { fin: "error", texto: h.detalle || "No ha quedado conectada. Prueba otra vez." };
  return web.volvio ? { fin: "esperando" } : { fin: "cancelado" };
}

export type ResultadoCerebro = { fin: "hecho" } | { fin: "codigo"; url: string; codigo: string } | { fin: "error"; texto: string };

/** Pone el modelo. Si se corta la espera (reinicia la secre), pregunta antes de darlo por fallido. */
export async function ponerCerebro(c: { opcion: string; clave?: string; api?: string }, e: Pick<Entorno, "api" | "refrescar">): Promise<ResultadoCerebro> {
  try {
    const accion = interpretarConectar(await e.api.ponerCerebro(c));
    if (accion.que === "codigo") return { fin: "codigo", url: accion.url, codigo: accion.codigo };
    if (accion.que === "error") return { fin: "error", texto: accion.texto };
    await e.refrescar();
    return { fin: "hecho" };
  } catch (x) {
    const o = await e.refrescar();
    if (o?.cerebro.estado === "encendido" && o.cerebro.opcion === c.opcion && interpretarFallo(x).sinRed) return { fin: "hecho" };
    return { fin: "error", texto: textoFallo(x) };
  }
}
