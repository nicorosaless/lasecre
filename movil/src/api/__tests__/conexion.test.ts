import assert from "node:assert/strict";
import { test } from "node:test";

import { alCambiarApp, alCambiarRed, FUERA_LARGO_MS, redDe } from "../conexion";
import { trasIntento } from "../sse";

test("app: inactive (Centro de Control, Face ID, cambio de app) no cuenta como fuera", () => {
  assert.deepEqual(alCambiarApp(null, "inactive", 1000), { fueraDesde: null, accion: "nada" });
  // ni siquiera de vuelta a active: no hubo «fuera»
  assert.deepEqual(alCambiarApp(null, "active", 2000), { fueraDesde: null, accion: "nada" });
});

test("app: background pausa y apunta desde cuándo; un segundo background no mueve la marca", () => {
  assert.deepEqual(alCambiarApp(null, "background", 1000), { fueraDesde: 1000, accion: "pausar" });
  assert.deepEqual(alCambiarApp(1000, "background", 5000), { fueraDesde: 1000, accion: "nada" });
  // background → inactive (el sistema la está trayendo): sigue fuera
  assert.deepEqual(alCambiarApp(1000, "inactive", 5000), { fueraDesde: 1000, accion: "nada" });
});

test("app: vuelta tras menos de 10 s sondea; tras 10 s o más reconecta ya", () => {
  assert.deepEqual(alCambiarApp(1000, "active", 1000 + FUERA_LARGO_MS - 1), { fueraDesde: null, accion: "sondear" });
  assert.deepEqual(alCambiarApp(1000, "active", 1000 + FUERA_LARGO_MS), { fueraDesde: null, accion: "reconectar" });
  assert.deepEqual(alCambiarApp(1000, "active", 1000 + 3_600_000), { fueraDesde: null, accion: "reconectar" });
});

test("red: se va → pausar (una vez); vuelve → reconectar; cambia de wifi a datos → reconectar", () => {
  const wifi = { conectada: true, tipo: "WIFI" };
  const datos = { conectada: true, tipo: "CELLULAR" };
  const nada = { conectada: false, tipo: "NONE" };
  assert.equal(alCambiarRed(null, wifi), "nada");
  assert.equal(alCambiarRed(null, nada), "pausar");
  assert.equal(alCambiarRed(wifi, nada), "pausar");
  assert.equal(alCambiarRed(nada, nada), "nada");
  assert.equal(alCambiarRed(nada, wifi), "reconectar");
  assert.equal(alCambiarRed(wifi, datos), "reconectar");
  assert.equal(alCambiarRed(wifi, wifi), "nada");
  // sin saber (null) no se decide nada
  assert.equal(alCambiarRed(wifi, { conectada: null, tipo: null }), "nada");
});

test("backoff: tras una conexión que vivió, el primer reintento es inmediato", () => {
  assert.deepEqual(trasIntento(3, { conecto: true, vivioMs: 60_000 }, () => 0.5), { fallos: 0, esperaMs: 0 });
});

test("backoff: fallos seguidos esperan 1, 2, 4 s…; una conexión que se cae al instante cuenta como fallo", () => {
  assert.deepEqual(trasIntento(0, { conecto: false, vivioMs: 0 }, () => 0.5), { fallos: 1, esperaMs: 1000 });
  assert.deepEqual(trasIntento(1, { conecto: false, vivioMs: 0 }, () => 0.5), { fallos: 2, esperaMs: 2000 });
  assert.deepEqual(trasIntento(2, { conecto: true, vivioMs: 100 }, () => 0.5), { fallos: 3, esperaMs: 4000 });
});

test("red: de expo-network, solo NONE es «sin red»; UNKNOWN no se sabe", () => {
  assert.deepEqual(redDe({ type: "NONE", isConnected: false }), { conectada: false, tipo: "NONE" });
  assert.deepEqual(redDe({ type: "UNKNOWN", isConnected: false }), { conectada: null, tipo: "UNKNOWN" });
  assert.deepEqual(redDe({ type: "WIFI", isConnected: true }), { conectada: true, tipo: "WIFI" });
  assert.deepEqual(redDe({}), { conectada: null, tipo: null });
});
