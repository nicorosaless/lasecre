#!/usr/bin/env node
/**
 * Genera `src/ui/logos.ts` con los trazos de Simple Icons (CC0 1.0) que usa la app, y nada más.
 * La versión es la fijada en `package.json` (devDependency exacta). Si un slug no existe en esa
 * versión, falla sin escribir nada.
 *
 *   node scripts/logos.mjs        (o `pnpm logos`)
 */
import { readFileSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

/** Los slugs de Simple Icons que pinta Conexiones. Añade aquí y vuelve a generar. */
// Lo propio y las apps más usadas de Composio; el resto lleva el logo de Composio o la inicial.
const SLUGS = [
  "gmail", "googlecalendar", "telegram", "todoist", "whatsapp",
  // el onboarding: Tailscale, el modelo que piensa y las cuentas
  "tailscale", "claude", "googlegemini", "openrouter", "google",
  "airtable", "asana", "calendly", "clickup", "confluence", "discord", "dropbox", "evernote", "facebook", "figma",
  "github", "gitlab", "googledocs", "googledrive", "googlemaps", "googlemeet", "googlesheets", "googletasks",
  "hubspot", "instagram", "jira", "linear", "mailchimp", "medium", "miro", "notion", "paypal", "perplexity",
  "pinterest", "reddit", "shopify", "spotify", "strava", "stripe", "substack", "supabase", "threads", "ticktick",
  "tiktok", "trello", "twitch", "typeform", "vercel", "wordpress", "x", "youtube", "zapier", "zendesk", "zoom",
];

/**
 * Marcas que Simple Icons ya no publica. El trazo es el de la última versión que lo traía (OpenAI:
 * 13.21.0, CC0 1.0); en negro, que la app pinta con el color del texto.
 */
const RETIRADOS = [
  { slug: "openai", title: "OpenAI", hex: "000000", path: "M22.2819 9.8211a5.9847 5.9847 0 0 0-.5157-4.9108 6.0462 6.0462 0 0 0-6.5098-2.9A6.0651 6.0651 0 0 0 4.9807 4.1818a5.9847 5.9847 0 0 0-3.9977 2.9 6.0462 6.0462 0 0 0 .7427 7.0966 5.98 5.98 0 0 0 .511 4.9107 6.051 6.051 0 0 0 6.5146 2.9001A5.9847 5.9847 0 0 0 13.2599 24a6.0557 6.0557 0 0 0 5.7718-4.2058 5.9894 5.9894 0 0 0 3.9977-2.9001 6.0557 6.0557 0 0 0-.7475-7.0729zm-9.022 12.6081a4.4755 4.4755 0 0 1-2.8764-1.0408l.1419-.0804 4.7783-2.7582a.7948.7948 0 0 0 .3927-.6813v-6.7369l2.02 1.1686a.071.071 0 0 1 .038.052v5.5826a4.504 4.504 0 0 1-4.4945 4.4944zm-9.6607-4.1254a4.4708 4.4708 0 0 1-.5346-3.0137l.142.0852 4.783 2.7582a.7712.7712 0 0 0 .7806 0l5.8428-3.3685v2.3324a.0804.0804 0 0 1-.0332.0615L9.74 19.9502a4.4992 4.4992 0 0 1-6.1408-1.6464zM2.3408 7.8956a4.485 4.485 0 0 1 2.3655-1.9728V11.6a.7664.7664 0 0 0 .3879.6765l5.8144 3.3543-2.0201 1.1685a.0757.0757 0 0 1-.071 0l-4.8303-2.7865A4.504 4.504 0 0 1 2.3408 7.872zm16.5963 3.8558L13.1038 8.364 15.1192 7.2a.0757.0757 0 0 1 .071 0l4.8303 2.7913a4.4944 4.4944 0 0 1-.6765 8.1042v-5.6772a.79.79 0 0 0-.407-.667zm2.0107-3.0231l-.142-.0852-4.7735-2.7818a.7759.7759 0 0 0-.7854 0L9.409 9.2297V6.8974a.0662.0662 0 0 1 .0284-.0615l4.8303-2.7866a4.4992 4.4992 0 0 1 6.6802 4.66zM8.3065 12.863l-2.02-1.1638a.0804.0804 0 0 1-.038-.0567V6.0742a4.4992 4.4992 0 0 1 7.3757-3.4537l-.142.0805L8.704 5.459a.7948.7948 0 0 0-.3927.6813zm1.0976-2.3654l2.602-1.4998 2.6069 1.4998v2.9994l-2.5974 1.4997-2.6067-1.4997Z" },
];

const aqui = dirname(fileURLToPath(import.meta.url));
const require = createRequire(import.meta.url);
const iconos = await import("simple-icons");
const version = JSON.parse(readFileSync(join(dirname(require.resolve("simple-icons")), "package.json"), "utf8")).version;
const porSlug = new Map(Object.values(iconos).filter((i) => i && typeof i === "object" && "slug" in i).map((i) => [i.slug, i]));

for (const i of RETIRADOS) if (!porSlug.has(i.slug)) porSlug.set(i.slug, i);

const faltan = SLUGS.filter((s) => !porSlug.has(s));
if (faltan.length) {
  console.error(`logos: no existen en simple-icons ${version}: ${faltan.join(", ")}`);
  process.exit(1);
}

const TODOS = [...SLUGS, ...RETIRADOS.map((i) => i.slug)];
const filas = [...TODOS].sort().map((s) => {
  const i = porSlug.get(s);
  return `  ${s}: { titulo: ${JSON.stringify(i.title)}, hex: "#${i.hex}", path: ${JSON.stringify(i.path)} },`;
});

const salida = `/* Generado por scripts/logos.mjs desde simple-icons ${version}. No editar a mano. */
/*
 * Logos de marca: Simple Icons (https://simpleicons.org), CC0 1.0. Cada marca es de su dueño;
 * se usan solo para señalar a qué servicio está conectada la app.
 */

export const LOGOS = {
${filas.join("\n")}
} as const satisfies Record<string, { titulo: string; hex: string; path: string }>;

export type SlugLogo = keyof typeof LOGOS;

/** Para la futura pantalla «Acerca de»: la atribución de los logos. */
export const ATRIBUCION_LOGOS = "Logos de marca de Simple Icons (CC0 1.0). Cada marca es de su dueño.";
`;
writeFileSync(join(aqui, "../src/ui/logos.ts"), salida);
console.log(`logos: ${TODOS.length} logos de simple-icons ${version} en src/ui/logos.ts`);
