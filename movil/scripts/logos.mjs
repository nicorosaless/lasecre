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
  "airtable", "asana", "calendly", "clickup", "confluence", "discord", "dropbox", "evernote", "facebook", "figma",
  "github", "gitlab", "googledocs", "googledrive", "googlemaps", "googlemeet", "googlesheets", "googletasks",
  "hubspot", "instagram", "jira", "linear", "mailchimp", "medium", "miro", "notion", "paypal", "perplexity",
  "pinterest", "reddit", "shopify", "spotify", "strava", "stripe", "substack", "supabase", "threads", "ticktick",
  "tiktok", "trello", "twitch", "typeform", "vercel", "wordpress", "x", "youtube", "zapier", "zendesk", "zoom",
];

const aqui = dirname(fileURLToPath(import.meta.url));
const require = createRequire(import.meta.url);
const iconos = await import("simple-icons");
const version = JSON.parse(readFileSync(join(dirname(require.resolve("simple-icons")), "package.json"), "utf8")).version;
const porSlug = new Map(Object.values(iconos).filter((i) => i && typeof i === "object" && "slug" in i).map((i) => [i.slug, i]));

const faltan = SLUGS.filter((s) => !porSlug.has(s));
if (faltan.length) {
  console.error(`logos: no existen en simple-icons ${version}: ${faltan.join(", ")}`);
  process.exit(1);
}

const filas = [...SLUGS].sort().map((s) => {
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
console.log(`logos: ${SLUGS.length} logos de simple-icons ${version} en src/ui/logos.ts`);
