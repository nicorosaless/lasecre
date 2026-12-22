import assert from "node:assert/strict";
import { test } from "node:test";

import { Servidor, SinRed } from "../../api/errores";
import {
  ensenarOnboarding,
  enumerar,
  estadoDe,
  filaHerramienta,
  filaOpcion,
  hayConectando,
  interpretarConectar,
  interpretarFallo,
  leerOnboarding,
  marcaOpcion,
  pantallaDe,
  pieHerramientas,
  seHaEncendido,
  SIN_RED,
  sinCanceladas,
  textoCancelado,
  textoGuardando,
  type Onboarding,
} from "../onboarding";

/** Lo que contesta `lasecre/onboarding_v2.py`. */
const crudo = (cambios: Record<string, unknown> = {}) => ({
  ok: true,
  hecho: false,
  perfil: {},
  nodos: [],
  v: 2,
  nombre: "Marta",
  paso: "herramientas",
  puede_seguir: false,
  composio: false,
  cerebro: {
    estado: "encendido",
    detalle: "claude-sonnet-5-5",
    opcion: "claude",
    modelo: "claude-sonnet-5-5",
    opciones: [
      { id: "chatgpt", nombre: "ChatGPT", tipo: "codigo", para: "Con tu suscripción" },
      { id: "claude", nombre: "Claude", tipo: "clave", para: "Con tu API key", donde: "https://platform.claude.com/settings/keys" },
      { id: "local", nombre: "Modelo local", tipo: "url", para: "Ollama" },
    ],
  },
  herramientas: [google("apagado", false, false), { id: "atenea", nombre: "Atenea", para: "Leo tus entregas.", tipo: "web", estado: "apagado", detalle: "", abre: true }, { id: "github", nombre: "GitHub", para: "Miro tus repositorios.", tipo: "codigo", estado: "apagado", detalle: "", abre: false }],
  ...cambios,
});
function google(estado: string, gmail: boolean, calendar: boolean) {
  return {
    id: "google",
    nombre: "Google",
    para: "Leo tu correo y tu calendario.",
    tipo: "web",
    estado,
    detalle: gmail && !calendar ? "Falta Calendar" : "",
    abre: true,
    partes: [
      { id: "gmail", nombre: "Gmail", ok: gmail },
      { id: "googlecalendar", nombre: "Calendar", ok: calendar },
    ],
  };
}
const leer = (c?: Record<string, unknown>): Onboarding => leerOnboarding(crudo(c))!;
const her = (o: Onboarding, id: string) => o.herramientas.find((h) => h.id === id)!;

test("leerOnboarding: solo la versión 2; un servidor de antes no enseña nada", () => {
  for (const x of [null, "x", [], {}, { ok: true, hecho: false, perfil: {}, nodos: [] }, crudo({ v: 1 })]) assert.equal(leerOnboarding(x), null);
  assert.equal(ensenarOnboarding(null), false);
  assert.equal(ensenarOnboarding(leer()), true);
  assert.equal(ensenarOnboarding(leer({ hecho: true })), false);
});

test("leerOnboarding: lo que no entiende lo ignora sin romperse", () => {
  const o = leer({ paso: "otro", cerebro: { estado: "raro", opciones: [{ id: "x", tipo: "magia" }, 3, { nombre: "sin id", tipo: "clave" }] }, herramientas: [null, { id: "nueva" }, { nombre: "sin id" }] });
  assert.equal(o.paso, "cerebro");
  assert.equal(o.cerebro.estado, "apagado");
  assert.deepEqual(o.cerebro.opciones, []);
  assert.deepEqual(o.herramientas, [{ id: "nueva", nombre: "nueva", para: "", estado: "apagado", detalle: "", abre: false, partes: [] }]);
  assert.deepEqual(leer({ herramientas: "no" }).herramientas, []);
});

test("pantallaDe: manda el servidor y se puede volver a mirar el modelo", () => {
  assert.equal(pantallaDe(leer({ paso: "cerebro" }), false), "cerebro");
  assert.equal(pantallaDe(leer(), false), "herramientas");
  assert.equal(pantallaDe(leer(), true), "cerebro");
  assert.equal(pantallaDe(leer({ paso: "listo" }), false), "herramientas");
});

test("pieHerramientas: dice qué falta con los nombres que da el servidor", () => {
  assert.equal(pieHerramientas(leer()), "Para empezar, conecta Google o Atenea.");
  assert.equal(pieHerramientas(leer({ herramientas: [google("conectando", false, false)] })), "Esperando a Google.");
  assert.match(pieHerramientas(leer({ puede_seguir: true })), /ya puedo empezar/);
  assert.equal(enumerar(["a", "b", "c"], "o"), "a, b o c");
});

test("filaHerramienta: Google avisa de que pregunta dos veces y ofrece el permiso que falta", () => {
  const fila = (g: unknown, ocupada = false, fallo: string | null = null) => filaHerramienta(leer({ herramientas: [g] }).herramientas[0]!, ocupada, fallo);
  assert.deepEqual(fila(google("apagado", false, false)).sub, "Leo tu correo y tu calendario. Te pregunta dos veces: por Gmail y por Calendar.");
  const medias = fila(google("encendido", true, false));
  assert.deepEqual([medias.boton, medias.sub], ["conectar", "Gmail, listo. Falta Calendar."]);
  assert.equal(fila(google("encendido", true, false), true).sub, "Ahora el permiso de Calendar.");
  assert.equal(fila(google("encendido", true, true)).boton, "hecho");
  assert.equal(fila(google("conectando", false, false)).boton, "conectando");
});

test("filaHerramienta: la clave a mano solo sale tras un fallo y donde se admite", () => {
  const o = leer();
  assert.equal(filaHerramienta(her(o, "atenea"), false, null).aMano, false);
  assert.deepEqual(filaHerramienta(her(o, "atenea"), false, "No ha vuelto."), { boton: "conectar", sub: "No ha vuelto.", tono: "error", aMano: true });
  assert.equal(filaHerramienta(her(o, "github"), false, "No ha ido.").aMano, false);
  assert.ok(textoCancelado("atenea"));
  assert.equal(textoCancelado("google"), null);
});

test("sinCanceladas: si cerró la página, vuelve «Conectar» aunque el servidor siga esperando", () => {
  const o = leer({ herramientas: [google("conectando", false, false)] });
  assert.equal(hayConectando(o), true);
  assert.equal(sinCanceladas(o, new Set(["google"])).herramientas[0]!.estado, "apagado");
  const on = leer({ herramientas: [google("encendido", true, false)] });
  assert.equal(sinCanceladas(on, new Set(["google"])).herramientas[0]!.estado, "encendido");
});

test("seHaEncendido: el modelo, una herramienta o el segundo permiso; al abrir, no", () => {
  const antes = leer({ herramientas: [google("encendido", true, false)] });
  assert.equal(seHaEncendido(null, antes), false);
  assert.equal(seHaEncendido(antes, antes), false);
  assert.equal(seHaEncendido(antes, leer({ herramientas: [google("encendido", true, true)] })), true);
  assert.equal(seHaEncendido(leer({ cerebro: { estado: "conectando" } }), leer()), true);
});

test("cerebro: la elegida enseña su modelo; un código solo cuenta para su opción", () => {
  const { cerebro } = leer();
  const [chatgpt, claude, local] = cerebro.opciones;
  assert.deepEqual(filaOpcion(claude!, cerebro, false), { estado: "elegida", sub: "claude-sonnet-5-5" });
  assert.deepEqual(filaOpcion(chatgpt!, cerebro, false), { estado: "libre", sub: "Con tu suscripción" });
  assert.equal(filaOpcion(chatgpt!, cerebro, true).estado, "conectando");
  // Claude ya estaba encendido: la hoja del código de ChatGPT no se cierra por eso
  assert.equal(estadoDe(leer(), { que: "cerebro", id: "chatgpt" }), undefined);
  assert.equal(estadoDe(leer(), { que: "cerebro", id: "claude" }), "encendido");
  assert.deepEqual(marcaOpcion(chatgpt!), { tipo: "logo", slug: "openai" });
  assert.deepEqual(marcaOpcion(claude!), { tipo: "logo", slug: "claude" });
  assert.equal(marcaOpcion(local!).tipo, "icono");
});

test("interpretarConectar: cada respuesta del contrato", () => {
  assert.deepEqual(interpretarConectar({ ok: true, hecho: true }), { que: "hecho" });
  assert.deepEqual(interpretarConectar({ ok: true, estado: "encendido", modelo: "m" }), { que: "hecho" });
  assert.deepEqual(interpretarConectar({ ok: true, tipo: "web", url: "https://x.y/z", vuelta: false }), { que: "web", url: "https://x.y/z", vuelta: false });
  assert.deepEqual(interpretarConectar({ ok: true, tipo: "codigo", url: "https://x.y", codigo: "ABCD-12345" }), { que: "codigo", url: "https://x.y", codigo: "ABCD-12345" });
  for (const x of [null, {}, { ok: true }, { ok: true, tipo: "web", url: "javascript:alert(1)" }]) assert.equal(interpretarConectar(x).que, "error");
});

test("interpretarFallo: Composio abre su hoja; sin red, Tailscale; lo demás, lo que diga el servidor", () => {
  const falta = new Servidor(409, "Antes necesito tu clave de Composio", { ok: false, falta: "composio", url: "https://platform.composio.dev" });
  assert.deepEqual(interpretarFallo(falta), { que: "composio", url: "https://platform.composio.dev", sinRed: false });
  assert.deepEqual(interpretarFallo(new SinRed()), { que: "error", texto: SIN_RED, sinRed: true });
  assert.deepEqual(interpretarFallo(new Servidor(409, "Composio no contesta ahora.", {})), { que: "error", texto: "Composio no contesta ahora.", sinRed: false });
});

test("textoGuardando: cambia mientras se espera hasta 30 s", () => {
  assert.equal(new Set([0, 10, 25].map(textoGuardando)).size, 3);
});
