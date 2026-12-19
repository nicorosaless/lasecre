/**
 * lasecre es para cualquiera: la app no nombra instituciones a mano. «UPC», «FIB», «Racó» y
 * «Atenea» solo pueden llegar en los datos del ordenador (o en los datos de demo, `src/datos/`).
 * Los comentarios no cuentan; el código, los textos y el JSX, sí.
 */
import assert from "node:assert/strict";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { dirname, join, relative } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

const RAIZ = join(dirname(fileURLToPath(import.meta.url)), "..");
const PROHIBIDO = /\bUPC\b|\bFIB\b|Rac[óo](?![a-záéíóúñ])|Atenea/;

function ficheros(dir: string): string[] {
  const fuera: string[] = [];
  for (const nombre of readdirSync(dir)) {
    const ruta = join(dir, nombre);
    if (statSync(ruta).isDirectory()) {
      if (nombre === "__tests__" || nombre === "node_modules") continue;
      if (relative(RAIZ, ruta) === "datos") continue;
      fuera.push(...ficheros(ruta));
    } else if (/\.(ts|tsx)$/.test(nombre)) fuera.push(ruta);
  }
  return fuera;
}

/** Quita los comentarios y deja intactos los textos (cadenas, plantillas y JSX). */
export function sinComentarios(src: string): string {
  let fuera = "";
  let i = 0;
  while (i < src.length) {
    const c = src[i]!;
    const d = src[i + 1];
    if (c === "/" && d === "/") {
      while (i < src.length && src[i] !== "\n") i++;
      continue;
    }
    if (c === "/" && d === "*") {
      const fin = src.indexOf("*/", i + 2);
      const trozo = src.slice(i, fin < 0 ? src.length : fin + 2);
      fuera += trozo.replace(/[^\n]/g, " ");
      i = fin < 0 ? src.length : fin + 2;
      continue;
    }
    if (c === '"' || c === "'" || c === "`") {
      let j = i + 1;
      while (j < src.length && src[j] !== c) {
        if (src[j] === "\\") j++;
        if (c !== "`" && src[j] === "\n") break;
        j++;
      }
      fuera += src.slice(i, j + 1);
      i = j + 1;
      continue;
    }
    fuera += c;
    i++;
  }
  return fuera;
}

test("sinComentarios: quita // y /* */ pero no lo que va entre comillas", () => {
  assert.equal(sinComentarios('a // UPC\nb'), "a \nb");
  assert.equal(sinComentarios('x /* Racó */ y').includes("Racó"), false);
  assert.equal(sinComentarios('const u = "https://x.y"; // z'), 'const u = "https://x.y"; ');
});

test("ninguna institución fija en la app (fuera de los datos de demo y de lo que llega del ordenador)", () => {
  const malos: string[] = [];
  for (const f of ficheros(RAIZ)) {
    const lineas = sinComentarios(readFileSync(f, "utf8")).split("\n");
    lineas.forEach((l, n) => {
      if (PROHIBIDO.test(l)) malos.push(`${relative(RAIZ, f)}:${n + 1}: ${l.trim().slice(0, 120)}`);
    });
  }
  assert.deepEqual(malos, [], `Textos fijos con una institución:\n${malos.join("\n")}`);
});
