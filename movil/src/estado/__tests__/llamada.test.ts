import assert from "node:assert/strict";
import { test } from "node:test";

import { inicio, presentar, reducirLlamada, reloj, simularDemo, TEXTO, type EstadoLlamada, type EventoEstado, type EventoVoz } from "../llamada";

const ev = (e: Partial<EventoEstado>): EventoVoz => ({ tipo: "estado", estado: "escuchando", silenciado: false, micro: true, sonido: false, error: null, ...e });

function pasar(eventos: [number, EventoVoz][]): EstadoLlamada {
  return eventos.reduce((e, [ahora, x]) => reducirLlamada(e, x, ahora), inicio);
}

test("llamada: antes de conectar dice «Llamando…» y no enseña reloj ni deja silenciar", () => {
  const v = presentar(inicio, 0);
  assert.equal(v.linea, TEXTO.llamando);
  assert.equal(v.reloj, null);
  assert.equal(v.puedeSilenciar, false);
  assert.equal(v.fase, "conectando");
});

test("llamada: la web en «colgado» antes de empezar no es el final, es que aún no ha llamado", () => {
  const e = reducirLlamada(inicio, ev({ estado: "colgado", micro: false }), 100);
  assert.equal(e.terminada, false);
  assert.equal(presentar(e, 100).linea, TEXTO.llamando);
});

test("llamada: el reloj empieza al conectar, no al abrir la pantalla", () => {
  const e = pasar([
    [0, ev({ estado: "conectando", micro: false })],
    [2500, ev({ estado: "escuchando" })],
  ]);
  assert.equal(e.desde, 2500);
  assert.equal(presentar(e, 2500 + 65_000).reloj, "1:05");
  assert.equal(presentar(e, 2500 + 65_000).linea, "Te escucho");
});

test("llamada: cada fase real tiene su línea", () => {
  const base = reducirLlamada(inicio, ev({ estado: "escuchando" }), 0);
  const linea = (estado: string) => presentar(reducirLlamada(base, ev({ estado }), 1000), 1000).linea;
  assert.equal(linea("te oigo"), "Te oigo");
  assert.equal(linea("pensando"), "Pensando…");
  assert.equal(linea("hablando"), "Hablando");
});

test("llamada: silenciar sale de la web, no de un estado local", () => {
  const e = pasar([
    [0, ev({ estado: "escuchando" })],
    [10, ev({ estado: "escuchando", silenciado: true })],
  ]);
  const v = presentar(e, 10);
  assert.equal(v.silenciado, true);
  assert.equal(v.linea, TEXTO.silenciado);
  // Mientras habla Naru se sigue diciendo «Hablando»: el silencio es solo tuyo.
  assert.equal(presentar(reducirLlamada(e, ev({ estado: "hablando", silenciado: true }), 20), 20).linea, "Hablando");
});

test("llamada: sin pista de micro viva no se puede silenciar", () => {
  const e = reducirLlamada(inicio, ev({ estado: "escuchando", micro: false }), 0);
  assert.equal(presentar(e, 0).puedeSilenciar, false);
});

test("llamada: las barras siguen el nivel solo mientras habla Naru", () => {
  let e = reducirLlamada(inicio, ev({ estado: "hablando" }), 0);
  e = reducirLlamada(e, { tipo: "nivel", nivel: 0.6 }, 10);
  assert.equal(presentar(e, 10).barras, 0.6);
  e = reducirLlamada(e, ev({ estado: "te oigo" }), 20);
  e = reducirLlamada(e, { tipo: "nivel", nivel: 0.4 }, 30);
  const v = presentar(e, 30);
  assert.equal(v.barras, 0, "cuando hablas tú, las barras quietas");
  assert.equal(v.halo, 0.4, "el halo late con tu voz");
});

test("llamada: sin medidor, «hablando» anima las barras sin inventar un nivel", () => {
  const e = reducirLlamada(inicio, ev({ estado: "hablando" }), 0);
  assert.equal(presentar(e, 0).barras, "sin-nivel");
});

test("llamada: el nivel se recorta a 0–1 y un nivel ausente vuelve a «sin medidor»", () => {
  let e = reducirLlamada(inicio, ev({ estado: "hablando" }), 0);
  e = reducirLlamada(e, { tipo: "nivel", nivel: 3 }, 1);
  assert.equal(presentar(e, 1).barras, 1);
  e = reducirLlamada(e, { tipo: "nivel", nivel: null }, 2);
  assert.equal(presentar(e, 2).barras, "sin-nivel");
});

test("llamada: si la caja cuelga después de empezar, la pantalla se cierra sola", () => {
  const e = pasar([
    [0, ev({ estado: "escuchando" })],
    [5000, ev({ estado: "colgado", micro: false })],
  ]);
  assert.equal(e.terminada, true);
  assert.equal(presentar(e, 5000).linea, TEXTO.terminada);
  assert.equal(presentar(e, 5000).reloj, "0:05", "el reloj se congela al colgar");
  assert.equal(presentar(e, 9000).reloj, "0:05");
});

test("llamada: un fallo de la web se enseña con su texto y la acción de volver a llamar", () => {
  const e = pasar([
    [0, ev({ estado: "conectando", micro: false })],
    [20_000, ev({ estado: "error", micro: false, error: { titulo: "La conexión está tardando demasiado.", detalle: "Comprueba Tailscale." } })],
  ]);
  const v = presentar(e, 20_000);
  assert.equal(v.fase, "error");
  assert.deepEqual(v.fallo, { titulo: "La conexión está tardando demasiado.", detalle: "Comprueba Tailscale.", accion: "reintentar" });
  assert.equal(v.puedeSilenciar, false);
});

test("llamada: sin permiso de micro, la acción es abrir Ajustes", () => {
  const e = reducirLlamada(inicio, { tipo: "fallo", codigo: "permiso", titulo: "x", detalle: "y" }, 0);
  const v = presentar(e, 0);
  assert.equal(v.fallo?.accion, "ajustes");
  assert.equal(v.fallo?.titulo, TEXTO.sinPermiso.titulo);
});

test("llamada: si la web avisa de un corte de eventos con la llamada viva, es aviso y no fallo", () => {
  const e = pasar([
    [0, ev({ estado: "escuchando" })],
    [100, ev({ estado: "escuchando", error: { titulo: "Conexión perdida con el servidor.", detalle: "Reintentando…" } })],
  ]);
  const v = presentar(e, 100);
  assert.equal(v.fase, "escuchando");
  assert.equal(v.fallo, null);
  assert.equal(v.aviso, "Conexión perdida con el servidor. Reintentando…");
  assert.equal(v.puedeSilenciar, true);
});

test("llamada: reintentar vuelve a «Llamando…» y reinicia el reloj", () => {
  let e = pasar([
    [0, ev({ estado: "escuchando" })],
    [4000, ev({ estado: "error", micro: false, error: { titulo: "Se ha cortado la llamada.", detalle: "" } })],
  ]);
  e = reducirLlamada(e, { tipo: "reintentar" }, 5000);
  assert.deepEqual(e, inicio);
});

test("llamada: el sonido bloqueado se pide con un botón solo cuando hace falta", () => {
  const e = reducirLlamada(inicio, ev({ estado: "hablando", sonido: true }), 0);
  assert.equal(presentar(e, 0).sonidoBloqueado, true);
  assert.equal(presentar(reducirLlamada(e, ev({ estado: "hablando" }), 1), 1).sonidoBloqueado, false);
});

test("llamada: el reloj pasa a horas sin perder los ceros", () => {
  assert.equal(reloj(0), "0:00");
  assert.equal(reloj(59_999), "0:59");
  assert.equal(reloj(61_000), "1:01");
  assert.equal(reloj(3_723_000), "1:02:03");
});

test("demo: conecta, escucha, piensa y habla, y en silencio no te oye", () => {
  assert.equal(simularDemo(0, false).estado, "conectando");
  const fases = new Set(Array.from({ length: 12 }, (_, s) => simularDemo(2000 + s * 1000, false).estado));
  for (const f of ["escuchando", "te oigo", "pensando", "hablando"]) assert.ok(fases.has(f), f);
  for (let s = 0; s < 12; s++) {
    const x = simularDemo(2000 + s * 1000, true);
    assert.notEqual(x.estado, "te oigo");
    assert.equal(x.silenciado, true);
  }
});
