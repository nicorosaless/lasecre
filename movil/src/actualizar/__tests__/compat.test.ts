import assert from "node:assert/strict";
import { test } from "node:test";

import { aviso, compatibilidad, urlTestflight } from "../compat";

const app = { api: 2, minimaOrdenador: 2 };

test("compat: un ordenador de antes, sin `api`, habla la 1", () => {
  assert.deepEqual(compatibilidad(undefined, { api: 1, minimaOrdenador: 1 }), { estado: "ok" });
  assert.deepEqual(compatibilidad(null, app), { estado: "ordenador", ordenador: 1, necesita: 2 });
});

test("compat: el JS va por delante del ordenador → actualizar el ordenador", () => {
  const c = compatibilidad({ version: 1, minima_app: 1 }, app);
  assert.equal(c.estado, "ordenador");
  const a = aviso(c, false);
  assert.equal(a?.titulo, "Tu ordenador tiene que actualizarse");
  assert.equal(a?.boton?.accion, "actualizar_ordenador");
  assert.equal(aviso(c, false, true)?.boton, null);
});

test("compat: el JS va por detrás → OTA si la hay; si no, TestFlight", () => {
  const c = compatibilidad({ version: 3, minima_app: 3 }, app);
  assert.deepEqual(c, { estado: "app", app: 2, necesita: 3 });
  assert.equal(aviso(c, true)?.boton?.accion, "actualizar_app");
  assert.equal(aviso(c, false)?.boton?.accion, "testflight");
});

test("compat: encajan aunque el ordenador sea más nuevo si aún sirve a esta app", () => {
  assert.deepEqual(compatibilidad({ version: 5, minima_app: 2 }, app), { estado: "ok" });
  assert.equal(aviso({ estado: "ok" }, false), null);
});

test("compat: valores raros cuentan como 1", () => {
  assert.deepEqual(compatibilidad({ version: -3 as number, minima_app: 1.5 }, { api: 1, minimaOrdenador: 1 }), { estado: "ok" });
});

test("compat: el enlace de TestFlight lo da el ordenador; si no, ninguno", () => {
  assert.equal(urlTestflight({ testflight: "https://testflight.apple.com/join/AbCd1234" }), "https://testflight.apple.com/join/AbCd1234");
  assert.equal(urlTestflight({ testflight: "https://malo.example" }), null);
  assert.equal(urlTestflight({ testflight: "" }), null);
  assert.equal(urlTestflight(null), null);
});
