/**
 * El servidor de la demo para el onboarding v2: contesta lo mismo que las rutas de
 * `docs/lasecre/onboarding-v2.md`, con estado en memoria. Así las pantallas recorren en la demo el
 * mismo código que en real, y las capturas salen de aquí.
 */
import { Servidor, SinRed } from "../api/errores";
import type { ApiOnboarding, VueltaWeb } from "../estado/conectar";

export type EscenaOnboarding = "inicio" | "herramientas" | "fallo" | "listo" | "cargando" | "sin_red" | "vacio";

type Estado = "apagado" | "conectando" | "encendido" | "error";
type Pieza = { id: string; nombre: string; para: string; estado: Estado; detalle: string; abre: boolean; partes?: { id: string; nombre: string; ok: boolean }[] };

const OPCIONES = [
  { id: "chatgpt", nombre: "ChatGPT", tipo: "codigo", para: "Con tu suscripción" },
  { id: "claude", nombre: "Claude", tipo: "clave", para: "Con tu API key", donde: "https://platform.claude.com/settings/keys" },
  { id: "gemini", nombre: "Gemini", tipo: "clave", para: "Con tu API key", donde: "https://aistudio.google.com/apikey" },
  { id: "openrouter", nombre: "OpenRouter", tipo: "clave", para: "Muchos modelos con una API key", donde: "https://openrouter.ai/settings/keys" },
  { id: "local", nombre: "Modelo local", tipo: "url", para: "Ollama, LM Studio o vLLM en tu servidor" },
];

const MODELO: Record<string, string> = { claude: "claude-sonnet-5-5", gemini: "gemini-9.5-flash", openrouter: "anthropic/claude-sonnet-5-5", local: "qwen4:9b" };
const COMPOSIO = "https://dashboard.composio.dev/~/project/settings/api-keys";
/** Lo que tarda la persona de la demo en aceptar en la página que se abriría. */
const ACEPTAR_MS = 1400;
const espera = (ms: number) => new Promise<void>((r) => setTimeout(r, ms));

function piezas(escena: EscenaOnboarding): Pieza[] {
  if (escena === "vacio") return [];
  const google = escena === "listo";
  return [
    {
      id: "google",
      nombre: "Google",
      para: "Leo tu correo y tu calendario para avisarte de lo que te piden.",
      estado: google ? "encendido" : "apagado",
      detalle: google ? "Gmail y Calendar" : "",
      abre: true,
      partes: [
        { id: "gmail", nombre: "Gmail", ok: google },
        { id: "googlecalendar", nombre: "Calendar", ok: google },
      ],
    },
    { id: "raco", nombre: "El Racó", para: "Leo los avisos y las entregas de la FIB.", estado: "apagado", detalle: "", abre: true },
    {
      id: "atenea",
      nombre: "Atenea",
      para: "Leo tus asignaturas y tus entregas de la UPC.",
      estado: escena === "fallo" ? "error" : "apagado",
      detalle: escena === "fallo" ? "La página no ha devuelto el permiso." : "",
      abre: true,
    },
    { id: "todoist", nombre: "Todoist", para: "Leo y apunto tus tareas.", estado: "apagado", detalle: "", abre: false },
    { id: "github", nombre: "GitHub", para: "Miro tus repositorios y te preparo issues.", estado: "apagado", detalle: "", abre: false },
  ];
}

/** El servidor falso y lo que haría la persona en cada página (`abrirWeb`, `aceptarCodigo`). */
export function crearServidorDemo(escena: EscenaOnboarding): { api: ApiOnboarding; abrirWeb: (url: string) => Promise<VueltaWeb>; aceptarCodigo: () => void } {
  const herramientas = piezas(escena);
  const conCerebro = escena !== "inicio";
  const cerebro = { estado: (conCerebro ? "encendido" : "apagado") as Estado, detalle: conCerebro ? "" : "Falta elegir con qué pienso", opcion: conCerebro ? "claude" : (null as string | null), modelo: conCerebro ? "claude-sonnet-5-5" : (null as string | null) };
  let composio = escena === "listo";
  let pendiente: (() => void) | null = null;

  const listo = () => cerebro.estado === "encendido" && herramientas.some((h) => h.abre && h.estado === "encendido");
  const pieza = (id: string) => {
    const h = herramientas.find((x) => x.id === id);
    if (!h) throw new Servidor(400, "No conozco esa herramienta.");
    return h;
  };
  const encender = (h: Pieza) => {
    const parte = h.partes?.find((p) => !p.ok);
    if (parte) parte.ok = true;
    h.estado = "encendido";
    const falta = h.partes?.find((p) => !p.ok);
    h.detalle = falta ? `Falta ${falta.nombre}` : h.partes ? "Gmail y Calendar" : "Conectado";
  };

  const api: ApiOnboarding = {
    async onboarding() {
      await espera(escena === "cargando" ? 3_600_000 : 250);
      if (escena === "sin_red") throw new SinRed();
      return {
        ok: true,
        v: 2,
        hecho: false,
        nombre: "Marta",
        paso: cerebro.estado !== "encendido" ? "cerebro" : listo() ? "listo" : "herramientas",
        puede_seguir: listo(),
        composio,
        cerebro: { ...cerebro, opciones: OPCIONES },
        herramientas: herramientas.map((h) => ({ ...h, tipo: h.id === "github" ? "codigo" : "web", partes: h.partes?.map((p) => ({ ...p })) })),
      };
    },
    async ponerCerebro(c) {
      if (c.opcion === "chatgpt") {
        await espera(700);
        Object.assign(cerebro, { estado: "conectando", opcion: c.opcion, modelo: null, detalle: "" });
        pendiente = () => Object.assign(cerebro, { estado: "encendido" });
        return { ok: true, estado: "conectando", url: "https://auth.openai.com/codex/device", codigo: "WDJB-MJHT" };
      }
      await espera(3500);
      if (c.clave !== undefined && c.clave.length < 12) throw new Servidor(400, "Esa clave no vale. Cópiala entera y pégala otra vez.");
      const modelo = MODELO[c.opcion] ?? "";
      Object.assign(cerebro, { estado: "encendido", opcion: c.opcion, modelo, detalle: modelo });
      return { ok: true, estado: "encendido", modelo, detalle: modelo };
    },
    async guardarComposio(clave) {
      await espera(900);
      if (clave.length < 12) throw new Servidor(400, "Composio no acepta esa clave. Cópiala entera y pégala otra vez.");
      composio = true;
      return { ok: true };
    },
    async conectarHerramienta(id) {
      await espera(500);
      const h = pieza(id);
      if (id === "github") {
        h.estado = "conectando";
        pendiente = () => encender(h);
        return { ok: true, tipo: "codigo", url: "https://github.com/login/device", codigo: "7F3A-91CE" };
      }
      const porComposio = id === "google" || id === "todoist";
      if (porComposio && !composio) throw new Servidor(409, "Falta tu clave de Composio.", { ok: false, falta: "composio", url: COMPOSIO });
      // las que mandan la vuelta se encienden en `vueltaHerramienta`
      if (porComposio) pendiente = () => encender(h);
      return { ok: true, tipo: "web", url: `https://demo.invalid/${id}`, vuelta: !porComposio };
    },
    async vueltaHerramienta(id) {
      await espera(500);
      // Atenea falla en la demo para enseñar «Pegar la clave a mano»
      if (id === "atenea") {
        Object.assign(pieza(id), { estado: "error", detalle: "La página no ha devuelto el permiso." });
        throw new Servidor(400, "La página no ha devuelto el permiso.");
      }
      encender(pieza(id));
      return { ok: true, hecho: true };
    },
    async claveHerramienta(id, token) {
      await espera(900);
      if (token.length < 12) throw new Servidor(400, "Esa clave no vale. Cópiala entera y pégala otra vez.");
      encender(pieza(id));
      return { ok: true, hecho: true };
    },
    async finOnboarding() {
      await espera(400);
      if (!listo()) throw new Servidor(409, "Aún falta conectar una herramienta.");
      return { ok: true };
    },
  };

  const aceptar = () => {
    pendiente?.();
    pendiente = null;
  };
  return {
    api,
    async abrirWeb() {
      await espera(ACEPTAR_MS);
      aceptar();
      return { volvio: true, url: "secre://onboarding?demo=1" };
    },
    aceptarCodigo: aceptar,
  };
}
