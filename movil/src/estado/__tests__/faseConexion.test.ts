import assert from "node:assert/strict";
import { test } from "node:test";

import { AVISO_MS, faseConexion, lineaInicial, pasoLinea, SIN_CONEXION_MS, textoConexion, type LineaConexion } from "../faseConexion";

const caida = (desde: number, extra: Partial<LineaConexion> = {}): LineaConexion => ({ conectado: false, caidaDesde: desde, fallos: 0, hayRed: null, ...extra });

test("fase: conectado no enseña nada", () => {
  assert.deepEqual(faseConexion({ conectado: true, caidaDesde: null, fallos: 0, hayRed: true }, 0), { fase: "conectado", visible: false, proximoMs: null });
});

test("fase: los primeros 800 ms no se ve nada, y se dice cuándo mirar otra vez", () => {
  assert.deepEqual(faseConexion(caida(1000), 1000), { fase: "reconectando", visible: false, proximoMs: AVISO_MS });
  assert.deepEqual(faseConexion(caida(1000), 1500), { fase: "reconectando", visible: false, proximoMs: AVISO_MS - 500 });
  // ni siquiera sin red ni con fallos: el parpadeo de un instante no se enseña
  assert.equal(faseConexion(caida(1000, { hayRed: false, fallos: 5 }), 1500).visible, false);
});

test("fase: de 800 ms a 9 s, «Reconectando…»; luego «Sin conexión»", () => {
  assert.deepEqual(faseConexion(caida(0), AVISO_MS), { fase: "reconectando", visible: true, proximoMs: SIN_CONEXION_MS - AVISO_MS });
  assert.deepEqual(faseConexion(caida(0), SIN_CONEXION_MS), { fase: "sin_conexion", visible: true, proximoMs: null });
});

test("fase: varios fallos seguidos o sin red pasan antes a «Sin conexión»", () => {
  assert.equal(faseConexion(caida(0, { fallos: 2 }), 2000).fase, "reconectando");
  assert.equal(faseConexion(caida(0, { fallos: 3 }), 2000).fase, "sin_conexion");
  assert.equal(faseConexion(caida(0, { hayRed: false }), 1000).fase, "sin_conexion");
});

test("texto de la píldora por fase", () => {
  assert.equal(textoConexion("reconectando"), "Reconectando…");
  assert.equal(textoConexion("sin_conexion"), "Sin conexión con tu ordenador");
  assert.equal(textoConexion("conectado"), null);
});

test("línea: al arrancar, caída desde ya; conectar limpia; desconectar apunta la hora", () => {
  const l0 = lineaInicial(100);
  assert.deepEqual(l0, { conectado: false, caidaDesde: 100, fallos: 0, hayRed: null });
  const l1 = pasoLinea(pasoLinea(l0, { tipo: "fallo", fallos: 2 }, 200), { tipo: "conectar" }, 300);
  assert.deepEqual(l1, { conectado: true, caidaDesde: null, fallos: 0, hayRed: null });
  assert.deepEqual(pasoLinea(l1, { tipo: "desconectar" }, 400), { conectado: false, caidaDesde: 400, fallos: 0, hayRed: null });
});

test("línea: un fallo no mueve la hora de la caída", () => {
  const l = pasoLinea(caida(100), { tipo: "fallo", fallos: 1 }, 900);
  assert.deepEqual(l, caida(100, { fallos: 1 }));
});

test("línea: al volver a primer plano sin conexión, el reloj de la caída vuelve a empezar", () => {
  // en segundo plano el SSE pudo morir hace minutos: al volver no debe salir «Sin conexión» de golpe
  const l = pasoLinea(caida(0, { fallos: 4 }), { tipo: "volver" }, 60_000);
  assert.deepEqual(l, caida(60_000));
  const viva = { conectado: true, caidaDesde: null, fallos: 0, hayRed: true };
  assert.equal(pasoLinea(viva, { tipo: "volver" }, 60_000), viva);
});

test("línea: la red", () => {
  assert.equal(pasoLinea(caida(0), { tipo: "red", hayRed: false }, 10).hayRed, false);
});
