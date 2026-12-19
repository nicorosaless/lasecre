import assert from "node:assert/strict";
import { test } from "node:test";

import type { AvisoApi } from "../../api/tipos";
import { avisoAEntrada, categoriaAviso, chipsBandeja, filtrarAvisos, mensajeParaNaru, textoPlano } from "../adaptar";

/** Jueves 10 de diciembre de 2026, 18:30 hora local. */
const AHORA = new Date(2026, 11, 10, 18, 30);
const iso = (d: number, h: number, m = 0) => new Date(2026, 11, d, h, m).toISOString();

const aviso = (o: Partial<AvisoApi>): AvisoApi => ({
  id: "ab12cd34",
  grupo: "caja",
  titulo: "Proxy de modelos con 503",
  resumen: "El gateway no responde",
  detalle: "Tres reinicios seguidos",
  urgencia: "normal",
  resuelto: false,
  veces: 1,
  primera: iso(10, 9, 12),
  ultima: iso(10, 18, 12),
  fuente: null,
  secre: "",
  ...o,
} as AvisoApi);

test("textoPlano: sin Markdown, en una línea", () => {
  assert.equal(textoPlano("**Proxy** caído: `x`"), "Proxy caído: x");
  assert.equal(textoPlano("## Qué pasa\n- [Gmail](https://x) dice algo"), "Qué pasa Gmail dice algo");
});

test("categoriaAviso: los grupos reales en cinco categorías", () => {
  assert.deepEqual(["caja", "ci", "t3", "correo", "agenda", "cuentas", "equnovo", "raro"].map(categoriaAviso), [
    "sistema",
    "sistema",
    "sistema",
    "correo",
    "agenda",
    "cuentas",
    "proyectos",
    "otros",
  ]);
});

test("chipsBandeja: Todo, Para ti y solo las categorías que tienen algo", () => {
  const lista = [aviso({ id: "1" }), aviso({ id: "2", grupo: "correo" }), aviso({ id: "3", grupo: "ci" })];
  assert.deepEqual(chipsBandeja(lista), [
    { clave: "todo", etiqueta: "Todo", cuenta: 3 },
    { clave: "para_ti", etiqueta: "Para ti", cuenta: 1 },
    { clave: "sistema", etiqueta: "Sistema", cuenta: 2 },
    { clave: "correo", etiqueta: "Correo", cuenta: 1 },
  ]);
  assert.deepEqual(filtrarAvisos(lista, "para_ti").map((a) => a.id), ["2"]);
  assert.deepEqual(filtrarAvisos(lista, "sistema").map((a) => a.id), ["1", "3"]);
  assert.equal(filtrarAvisos(lista, "todo").length, 3);
});

test("avisoAEntrada: repetidos con su cuenta; ilustración por grupo; nunca Markdown", () => {
  assert.equal(avisoAEntrada(aviso({ veces: 7 }), AHORA).veces, "7 veces hoy");
  assert.equal(avisoAEntrada(aviso({ veces: 3, primera: iso(9, 8) }), AHORA).veces, "3 veces desde ayer");
  assert.equal(avisoAEntrada(aviso({ veces: 2, primera: iso(7, 8) }), AHORA).veces, "2 veces desde el lunes 7 de diciembre");
  assert.equal(avisoAEntrada(aviso({}), AHORA).veces, undefined);
  assert.equal(avisoAEntrada(aviso({}), AHORA).ilus, "servidor");
  assert.equal(avisoAEntrada(aviso({ grupo: "cuentas" }), AHORA).ilus, "candado");
  assert.equal(avisoAEntrada(aviso({ grupo: "equnovo" }), AHORA).ilus, "grupo");
  const e = avisoAEntrada(aviso({ titulo: "**Gateway** caído", resumen: "", detalle: "## Causa\nnada" }), AHORA);
  assert.equal(e.t, "Gateway caído");
  assert.equal(e.cuerpo, "Causa");
  // Sin nada más que decir, sin relleno; y el resumen no repite el título cortado.
  assert.equal(avisoAEntrada(aviso({ resumen: "", detalle: "" }), AHORA).cuerpo, "");
  const largo = "El gateway no está conectado a Telegram: reinícialo";
  assert.equal(avisoAEntrada(aviso({ titulo: largo.slice(0, 20) + "…", resumen: "", detalle: largo }), AHORA).cuerpo, "");
});

test("mensajeParaNaru: cita el aviso entero y pide una mejora", () => {
  const m = mensajeParaNaru(aviso({ veces: 7 }));
  assert.match(m, /ev_ab12cd34/);
  assert.match(m, /Proxy de modelos con 503/);
  assert.match(m, /Tres reinicios seguidos/);
  assert.match(m, /7 veces/);
  assert.match(m, /qué lo provoca/);
  assert.match(m, /mejora/);
});
