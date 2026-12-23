#!/usr/bin/env node
// La secre en SVG animado para el README, con la geometría y los muelles de la app
// (`src/ui/atentaDatos.ts`). El dibujo sigue a `AtentaFija` de `src/ui/Atenta.tsx`.
//
//   node --import ./scripts/resolver-ts.mjs scripts/mascota-svg.mjs [carpeta]
//
// Por defecto escribe en `assets/readme/`. Cada gesto sale en claro y en oscuro; la animación
// es SMIL, que GitHub reproduce dentro de una <img>.
import { mkdirSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

import { armPairs, dBrazo, dCuerpo, dDosCurvas, dOjos, extras, limitar, planAtenta, poseEn } from "../src/ui/atentaDatos.ts";
import { PALETA_SECRE, caraPara } from "../src/tema/colorSecre.ts";

const FPS = 16;
const PAUSA = 1700; // lo que se queda quieta tras un gesto que no es un bucle
const VUELTA = 380; // el final se funde con el principio
const TEMAS = { claro: ["#111112", "#FFFFFF"], oscuro: ["#FFFFFF", "#111112"] };

const redondo = (n) => String(Math.round(n * 100) / 100);

// --- El dibujo de un fotograma: un árbol {tag, attrs, hijos} ---------------------------------

const nodo = (tag, attrs = {}, hijos = []) => ({ tag, attrs, hijos });

/** La `matriz` de Atenta.tsx: giro y escala alrededor de (cx, cy), más un desplazamiento. */
function colocar(hijos, { x = 0, y = 0, r = 0, sx = 1, sy = sx, cx = 50, cy = 53 }, attrs = {}) {
  return nodo("g", { ...attrs, mover: [x + cx, y + cy], girar: [r], escalar: [sx, sy] }, [nodo("g", { transform: `translate(${-cx} ${-cy})` }, hijos)]);
}

function orientar(pose, gesto) {
  if (!["pensando", "conduce", "buscando"].includes(gesto)) return pose;
  const g = pose.gaze, rad = (2.6 * g * Math.PI) / 180, sx = 1 - 0.08 * Math.abs(g);
  const c = Math.cos(rad), s = Math.sin(rad);
  const girar = (v) => v.map((n, i) => {
    const px = (i % 2 ? v[i - 1] : n) - 50, py = (i % 2 ? n : v[i + 1]) - 53;
    return i % 2 ? s * sx * px + c * py + 53 - 1.7 * Math.abs(g) : c * sx * px - s * py + 50 + 5 * g;
  });
  return { ...pose, eyes: girar(pose.eyes), mouth: girar(pose.mouth) };
}

function canalEn(canal, gesto, pose) {
  const p = limitar(pose.prop), g = pose.gaze;
  if (canal === "headset") return [{ x: 5.5 * g, r: 5 * g, sx: 1 - 0.09 * Math.abs(g), sy: 1, cx: 51, cy: 43 }];
  if (canal.startsWith("wave")) return [{ sx: 1, sy: 0.55 + 0.45 * p, cx: 81 + Number(canal[4]) * 7, cy: 38 }];
  if (canal === "chin") return [{}, 0.5 + 0.5 * limitar(pose.arm)];
  if (canal === "pointer") return [{}, p];
  switch (gesto) {
    case "pensando": return [{ y: 3 * (1 - p), sx: 0.76 + 0.24 * p, cx: 72, cy: 22 }, 0.58 + 0.42 * p];
    case "conduce": return [{ y: -1.9 * p, r: 2.4 * p - 0.9 }];
    case "buscando": return [{ x: -4 + 4 * p, y: 3 - 4 * p, r: -13 + 15 * p, cx: 72, cy: 54 }];
    case "esperando": return [{ y: 6 * (1 - pose.paper), r: -4 + 5 * pose.paper, cx: 72, cy: 68 }];
    case "hecho": return [{ y: 5 * (1 - p), sx: 0.66 + 0.34 * p, cx: 50, cy: 20 }, p];
    case "noHaPodido": return [{ y: -4 + 4 * p, r: -14 * (1 - p), cx: 79, cy: 37 }, limitar(pose.opacity)];
    case "sinConexion": return [{ y: 3 - 5 * p, sx: 0.91 + 0.09 * p, cx: 82, cy: 28 }, 0.58 + 0.42 * p];
    case "bienvenida": return [{ y: 4 - 4 * p, r: 4 - 4 * p, cx: 17, cy: 25 }, p];
    default: return [{}, p];
  }
}

function pieza(figura, pose, gesto, colores, hereda) {
  const fill = figura.fill && colores[figura.fill], stroke = figura.stroke && colores[figura.stroke];
  const ancho = figura.strokeWidth;
  const enCanal = (hijos) => {
    if (!figura.canal) return hijos;
    const [sitio, opacity] = canalEn(figura.canal, gesto, pose);
    return [colocar(hijos, sitio, opacity === undefined ? {} : { opacity })];
  };
  if (figura.tipo === "g") {
    const herencia = figura.stroke && ancho ? { stroke: figura.stroke, ancho } : hereda;
    return enCanal([nodo("g", { fill, stroke, "stroke-width": ancho }, figura.hijos.flatMap((h) => pieza(h, pose, gesto, colores, herencia)))]);
  }
  if (figura.tipo === "circle") {
    const borde = gesto === "pensando";
    return [nodo("circle", { cx: figura.cx, cy: figura.cy, r: figura.r, fill, stroke: borde ? colores.cuerpo : stroke, "stroke-width": borde ? 1.8 : ancho })];
  }
  if (figura.tipo === "rect") {
    const width = figura.width + (figura.canal === "cupleft" ? -2.8 : 2.8) * pose.gaze;
    return [nodo("rect", { x: figura.x, y: figura.y, width, height: figura.height, rx: figura.rx, fill, stroke: colores.cuerpo, "stroke-width": 1.8 })];
  }
  if (figura.tipo === "ellipse") {
    return [nodo("ellipse", { cx: 75 + 4.4 * pose.gaze, cy: figura.cy, rx: 4.9 - 0.6 * Math.abs(pose.gaze), ry: figura.ry, fill })];
  }
  if (figura.canal === "draw") {
    const largo = gesto === "esperando" ? 26.61 : 14.15;
    const raya = { d: figura.d, "stroke-dasharray": `${largo} ${largo}`, "stroke-dashoffset": largo * (1 - limitar(pose.prop)) };
    return [nodo("path", { ...raya, stroke: colores.cuerpo, "stroke-width": ancho + 2.2 }), nodo("path", { ...raya, stroke: colores.acento, "stroke-width": ancho })];
  }
  const borde = hereda?.stroke === "acento" ? hereda.ancho + 2.6 : 0;
  return enCanal([
    ...(borde ? [nodo("path", { d: figura.d, stroke: colores.cuerpo, "stroke-width": borde })] : []),
    nodo("path", { d: figura.d, fill, stroke, "stroke-width": ancho }),
  ]);
}

function accesorios(lado, pose, gesto, colores) {
  const piezas = (extras[gesto][lado] ?? []).flatMap((f) => pieza(f, pose, gesto, colores));
  const brazos = lado === "front" ? (armPairs[gesto] ?? []) : [];
  const sy = 1 + 0.64 * (limitar(pose.sy, 0.75, 1.27) - 1);
  return [
    ...(piezas.length ? [colocar(piezas, { x: pose.dragX, y: pose.dragY, r: pose.dragR })] : []),
    ...(brazos.length ? [colocar(
      brazos.map((_, i) => nodo("path", { d: dBrazo(gesto, i, pose.arm), stroke: colores.cuerpo, "stroke-width": 5.7, opacity: limitar(pose.armOpacity) })),
      { x: 0.6 * pose.dragX, y: 0.45 * pose.dragY, r: pose.armR, sx: 1 / sy, sy, cx: 50, cy: 64 },
    )] : []),
  ];
}

function dibujo(gesto, ms, [cuerpo, cara]) {
  const pose = orientar(poseEn(gesto, ms), gesto), colores = { cuerpo, cara, acento: cara };
  const sy = limitar(pose.sy, 0.75, 1.27);
  return colocar([
    ...accesorios("back", pose, gesto, colores),
    colocar([
      nodo("path", { d: dCuerpo(pose.body), fill: cuerpo }),
      nodo("path", { d: dOjos(pose.eyes), stroke: cara, "stroke-width": pose.width }),
      nodo("path", { d: dDosCurvas(pose.mouth), stroke: cara, "stroke-width": 3.6, opacity: limitar(pose.visible) }),
    ], { sx: 1 / sy, sy, cx: 50, cy: 64 }),
    ...accesorios("front", pose, gesto, colores),
  ], { x: pose.x, y: pose.y, r: pose.r, cx: 50, cy: 64 });
}

// --- De fotogramas a SMIL ---------------------------------------------------------------------

const texto = (v) => (Array.isArray(v) ? v.map(redondo).join(" ") : typeof v === "number" ? redondo(v) : v);

/** Mezcla dos textos con los mismos números en los mismos sitios. */
function mezclar(a, b, u) {
  const nb = b.match(/-?\d+(?:\.\d+)?/g) ?? [];
  let i = 0;
  return a.replace(/-?\d+(?:\.\d+)?/g, (n) => redondo(Number(n) + (Number(nb[i++]) - Number(n)) * u));
}

const GIROS = { mover: "translate", girar: "rotate", escalar: "scale" };

function pintar(arboles, dur, cierre) {
  const { tag, attrs } = arboles[0];
  let fijos = "", animados = "", abre = "", cierra = "";
  for (const clave of Object.keys(attrs)) {
    if (attrs[clave] === undefined) continue;
    let valores = arboles.map((a) => texto(a.attrs[clave]));
    if (cierre.length) {
      const ultimo = valores[valores.length - 1];
      valores = [...valores, ...cierre.map((u) => mezclar(ultimo, valores[0], u))];
    }
    const quieto = valores.every((v) => v === valores[0]);
    const lista = `values="${valores.join(";")}" dur="${dur}s" repeatCount="indefinite"`;
    if (GIROS[clave]) {
      const neutro = { mover: "0 0", girar: "0", escalar: "1 1" }[clave];
      if (quieto && valores[0] === neutro) continue;
      abre += `<g transform="${GIROS[clave]}(${valores[0]})">` + (quieto ? "" : `<animateTransform attributeName="transform" type="${GIROS[clave]}" ${lista}/>`);
      cierra += "</g>";
    } else {
      fijos += ` ${clave}="${valores[0]}"`;
      if (!quieto) animados += `<animate attributeName="${clave}" ${lista}/>`;
    }
  }
  const dentro = arboles[0].hijos.map((_, i) => pintar(arboles.map((a) => a.hijos[i]), dur, cierre)).join("");
  if (tag === "g") return abre + (fijos || animados ? `<g${fijos}>${animados}${dentro}</g>` : dentro) + cierra;
  return `<${tag}${fijos}${animados ? `>${animados}</${tag}>` : "/>"}`;
}

function secre(gesto, colores, { fps = FPS, desfase = 0 } = {}) {
  const { periodo, duracion } = planAtenta(gesto);
  const total = periodo || duracion + PAUSA;
  const n = Math.round((total / 1000) * fps);
  const arboles = Array.from({ length: n + (periodo ? 1 : 0) }, (_, i) => dibujo(gesto, desfase + (i * total) / n, colores));
  const vuelta = periodo ? 0 : Math.max(2, Math.round((VUELTA / 1000) * fps));
  const cierre = Array.from({ length: vuelta }, (_, i) => { const u = (i + 1) / vuelta; return u * u * (3 - 2 * u); });
  return pintar(arboles, redondo((total + (vuelta * 1000) / fps) / 1000), cierre);
}

const svg = (ancho, alto, titulo, dentro) =>
  `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${ancho} ${alto}" fill="none" stroke-linecap="round" stroke-linejoin="round" role="img" aria-label="${titulo}">${dentro}</svg>\n`;

/** Una fila de secres respirando, cada una de un color y a su ritmo. */
function colores() {
  const ids = ["coral", "mostaza", "verde", "cielo", "azul", "lavanda", "ciruela", "grafito"];
  const paso = 86;
  const fila = ids.map((id, i) => {
    const { cuerpo } = PALETA_SECRE.find((c) => c.id === id);
    return `<g transform="translate(${i * paso} 0) scale(.86)">${secre("reposo", [cuerpo, caraPara(cuerpo)], { fps: 9, desfase: (i * 1130) % 4100 })}</g>`;
  });
  return svg(ids.length * paso, 86, "La secre en ocho colores", fila.join(""));
}

const GESTOS = {
  bienvenida: "La secre saluda",
  buscando: "La secre busca con una lupa",
  conduce: "La secre trabaja con cascos y un portátil",
  esperando: "La secre te enseña un papel y espera tu firma",
  hecho: "La secre levanta los brazos",
};

const destino = process.argv[2] ?? join(dirname(fileURLToPath(import.meta.url)), "..", "assets", "readme");
mkdirSync(destino, { recursive: true });
for (const [gesto, titulo] of Object.entries(GESTOS)) {
  for (const [tema, par] of Object.entries(TEMAS)) {
    writeFileSync(join(destino, `${gesto}-${tema}.svg`), svg(100, 100, titulo, secre(gesto, par)));
  }
}
writeFileSync(join(destino, "colores.svg"), colores());
