import assert from "node:assert/strict";
import { test } from "node:test";

import { crearRecurso, type Disco } from "../recursos";

/** Una petición que se resuelve a mano: cuenta las llamadas y deja decidir cuándo y cómo acaba. */
function peticiones<T>() {
  const abiertas: { ok: (v: T) => void; mal: (e: unknown) => void }[] = [];
  let llamadas = 0;
  const cargar = () => {
    llamadas++;
    return new Promise<T>((ok, mal) => abiertas.push({ ok, mal }));
  };
  return {
    cargar,
    get llamadas() {
      return llamadas;
    },
    resolver: (v: T) => abiertas.shift()!.ok(v),
    fallar: (e: unknown) => abiertas.shift()!.mal(e),
  };
}

function reloj(t = 1_000) {
  const r = { t, ahora: () => r.t };
  return r;
}

const textoError = (e: unknown) => (e instanceof Error ? e.message : "Algo ha fallado");

test("dos suscriptores a la vez: una sola petición", async () => {
  const p = peticiones<number[]>();
  const r = crearRecurso({ cargar: p.cargar, frescoMs: 60_000, textoError });
  const a = r.pedir();
  const b = r.pedir();
  assert.equal(p.llamadas, 1);
  assert.equal(r.obtener().cargando, true);
  p.resolver([1, 2]);
  await Promise.all([a, b]);
  assert.deepEqual(r.obtener().datos, [1, 2]);
  assert.equal(r.obtener().cargando, false);
});

test("dentro del plazo de frescura no se pide nada; pasado, sí", async () => {
  const p = peticiones<string>();
  const c = reloj();
  const r = crearRecurso({ cargar: p.cargar, frescoMs: 60_000, ahora: c.ahora, textoError });
  const a = r.pedir();
  p.resolver("uno");
  await a;
  c.t += 59_000;
  await r.pedir();
  assert.equal(p.llamadas, 1);
  c.t += 2_000;
  const b = r.pedir();
  assert.equal(p.llamadas, 2);
  p.resolver("dos");
  await b;
  assert.equal(r.obtener().datos, "dos");
});

test("forzar (tirar para recargar) pide aunque esté fresco, pero no duplica una en curso", async () => {
  const p = peticiones<string>();
  const r = crearRecurso({ cargar: p.cargar, frescoMs: 60_000, textoError });
  const a = r.pedir();
  p.resolver("uno");
  await a;
  const b = r.pedir({ forzar: true });
  const b2 = r.pedir({ forzar: true });
  assert.equal(p.llamadas, 2);
  p.resolver("dos");
  await Promise.all([b, b2]);
  assert.equal(r.obtener().datos, "dos");
});

test("un error conserva el dato anterior y lo dice; el siguiente acierto limpia el error", async () => {
  const p = peticiones<string>();
  const r = crearRecurso({ cargar: p.cargar, frescoMs: 0, textoError });
  const a = r.pedir();
  p.resolver("bueno");
  await a;
  const b = r.pedir();
  p.fallar(new Error("Sin conexión con tu máquina"));
  await b;
  assert.equal(r.obtener().datos, "bueno");
  assert.equal(r.obtener().error, "Sin conexión con tu máquina");
  assert.equal(r.obtener().cargando, false);
  const c = r.pedir();
  p.resolver("mejor");
  await c;
  assert.equal(r.obtener().datos, "mejor");
  assert.equal(r.obtener().error, null);
});

test("un error no cuenta como fresco: la siguiente vez se vuelve a pedir", async () => {
  const p = peticiones<string>();
  const r = crearRecurso({ cargar: p.cargar, frescoMs: 60_000, textoError });
  const a = r.pedir();
  p.fallar(new Error("x"));
  await a;
  const b = r.pedir();
  assert.equal(p.llamadas, 2);
  p.resolver("y");
  await b;
});

test("invalidar: la siguiente petición va a la red aunque estuviera fresco, y el dato se queda", async () => {
  const p = peticiones<string>();
  const r = crearRecurso({ cargar: p.cargar, frescoMs: 60_000, textoError });
  const a = r.pedir();
  p.resolver("uno");
  await a;
  r.invalidar();
  assert.equal(r.obtener().datos, "uno");
  const b = r.pedir();
  assert.equal(p.llamadas, 2);
  p.resolver("dos");
  await b;
});

test("vaciar: fuera el dato, y una respuesta que llega tarde no lo resucita", async () => {
  const p = peticiones<string>();
  const r = crearRecurso({ cargar: p.cargar, frescoMs: 60_000, textoError });
  const a = r.pedir();
  r.vaciar();
  p.resolver("de la sesión anterior");
  await a;
  assert.equal(r.obtener().datos, null);
  assert.equal(r.obtener().cargando, false);
});

test("avisa a los suscriptores y deja de hacerlo al darse de baja; la instantánea es estable sin cambios", async () => {
  const p = peticiones<string>();
  const r = crearRecurso({ cargar: p.cargar, frescoMs: 60_000, textoError });
  let avisos = 0;
  const baja = r.suscribir(() => avisos++);
  assert.equal(r.suscriptores(), 1);
  const s0 = r.obtener();
  assert.equal(r.obtener(), s0);
  const a = r.pedir();
  p.resolver("uno");
  await a;
  assert.equal(avisos, 2); // cargando y resuelto
  const s1 = r.obtener();
  await r.pedir(); // fresco: nada cambia
  assert.equal(r.obtener(), s1);
  assert.equal(avisos, 2);
  baja();
  assert.equal(r.suscriptores(), 0);
  r.invalidar();
  const b = r.pedir();
  p.resolver("dos");
  await b;
  assert.equal(avisos, 2);
});

function discoEnMemoria(inicial: Record<string, string> = {}): Disco & { datos: Record<string, string> } {
  const datos = { ...inicial };
  return {
    datos,
    leer: async (k) => datos[k] ?? null,
    guardar: async (k, v) => {
      datos[k] = v;
    },
    borrar: async (k) => {
      delete datos[k];
    },
  };
}

test("con disco: arranca con lo guardado (sin darlo por fresco) y guarda lo nuevo", async () => {
  const disco = discoEnMemoria({ plazos: JSON.stringify({ t: 5, datos: ["viejo"] }) });
  const p = peticiones<string[]>();
  const r = crearRecurso({ cargar: p.cargar, frescoMs: 60_000, textoError, disco: { almacen: disco, clave: "plazos" } });
  await r.cargarDisco();
  assert.deepEqual(r.obtener().datos, ["viejo"]);
  const a = r.pedir();
  assert.equal(p.llamadas, 1);
  p.resolver(["nuevo"]);
  await a;
  assert.deepEqual(JSON.parse(disco.datos.plazos!).datos, ["nuevo"]);
});

test("con disco: lo guardado no pisa un dato de red que llegó antes", async () => {
  const disco = discoEnMemoria({ plazos: JSON.stringify({ t: 5, datos: ["viejo"] }) });
  const p = peticiones<string[]>();
  const r = crearRecurso({ cargar: p.cargar, frescoMs: 60_000, textoError, disco: { almacen: disco, clave: "plazos" } });
  const a = r.pedir();
  p.resolver(["red"]);
  await a;
  await r.cargarDisco();
  assert.deepEqual(r.obtener().datos, ["red"]);
});

test("con disco: vaciar borra lo guardado; un disco roto o ilegible no rompe nada", async () => {
  const disco = discoEnMemoria({ plazos: "{no es json" });
  const r = crearRecurso({ cargar: async () => ["x"], frescoMs: 60_000, textoError, disco: { almacen: disco, clave: "plazos" } });
  await r.cargarDisco();
  assert.equal(r.obtener().datos, null);
  await r.pedir();
  r.vaciar();
  await new Promise((ok) => setTimeout(ok, 0));
  assert.equal(disco.datos.plazos, undefined);
  const roto: Disco = { leer: async () => Promise.reject(new Error("disco")), guardar: async () => Promise.reject(new Error("disco")), borrar: async () => {} };
  const r2 = crearRecurso({ cargar: async () => 1, frescoMs: 0, textoError, disco: { almacen: roto, clave: "k" } });
  await r2.cargarDisco();
  await r2.pedir();
  assert.equal(r2.obtener().datos, 1);
});
