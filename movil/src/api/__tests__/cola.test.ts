import assert from "node:assert/strict";
import { test } from "node:test";

import { SinRed, Servidor, NoAutorizado } from "../errores";
import { crearCola, uuidV4, type Almacen } from "../cola";

function almacenFalso(): Almacen & { datos: Map<string, string> } {
  const datos = new Map<string, string>();
  return {
    datos,
    getItem: async (k) => datos.get(k) ?? null,
    setItem: async (k, v) => {
      datos.set(k, v);
    },
  };
}

test("uuidV4: formato v4 y válido para el servidor ([0-9A-Za-z-]{8,64})", () => {
  const vistos = new Set<string>();
  for (let i = 0; i < 200; i++) {
    const u = uuidV4();
    assert.match(u, /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/);
    vistos.add(u);
  }
  assert.equal(vistos.size, 200);
});

test("cola: poner persiste con uid y sobrevive a recargar", async () => {
  const a = almacenFalso();
  const c = crearCola(a, { reloj: () => 1000 });
  const e = await c.poner("hola");
  assert.equal(e.texto, "hola");
  const otra = crearCola(a);
  assert.deepEqual((await otra.pendientes()).map((x) => x.uid), [e.uid]);
});

test("cola: vaciar manda en orden con el mismo uid y quita lo enviado", async () => {
  const a = almacenFalso();
  const c = crearCola(a);
  const e1 = await c.poner("uno");
  const e2 = await c.poner("dos");
  const enviados: string[] = [];
  const r = await c.vaciar(async (e) => {
    enviados.push(e.uid);
  });
  assert.deepEqual(enviados, [e1.uid, e2.uid]);
  assert.deepEqual(r, { enviados: [e1.uid, e2.uid], descartados: [], parada: null });
  assert.deepEqual(await c.pendientes(), []);
});

test("cola: sin red para y conserva; reintento reusa el uid (idempotente)", async () => {
  const a = almacenFalso();
  const c = crearCola(a);
  const e1 = await c.poner("uno");
  await c.poner("dos");
  const r = await c.vaciar(async () => {
    throw new SinRed("sin red");
  });
  assert.equal(r.parada, "sin_red");
  const p = await c.pendientes();
  assert.equal(p.length, 2);
  assert.equal(p[0]?.uid, e1.uid);
  assert.equal(p[0]?.intentos, 1);
});

test("cola: 5xx para, 400 descarta ese y sigue, 401 para", async () => {
  const a = almacenFalso();
  const c = crearCola(a);
  const malo = await c.poner("malo");
  const bueno = await c.poner("bueno");
  const r = await c.vaciar(async (e) => {
    if (e.uid === malo.uid) throw new Servidor(400, "el mensaje está vacío");
  });
  assert.deepEqual(r.descartados, [malo.uid]);
  assert.deepEqual(r.enviados, [bueno.uid]);

  await c.poner("x");
  assert.equal((await c.vaciar(async () => { throw new Servidor(502, "x"); })).parada, "servidor");
  assert.equal((await c.vaciar(async () => { throw new NoAutorizado(401); })).parada, "no_autorizado");
  assert.equal((await c.pendientes()).length, 1);
});

test("cola: dos vaciar a la vez no mandan dos veces", async () => {
  const a = almacenFalso();
  const c = crearCola(a);
  await c.poner("uno");
  let veces = 0;
  const enviar = async () => {
    veces++;
    await new Promise((r) => setTimeout(r, 5));
  };
  await Promise.all([c.vaciar(enviar), c.vaciar(enviar)]);
  assert.equal(veces, 1);
});

test("cola: no guarda textos vacíos", async () => {
  const c = crearCola(almacenFalso());
  await assert.rejects(c.poner("   "));
});

test("cola: un mensaje con adjuntos guarda sus ids (y vale sin texto); sin nada, no", async () => {
  const a = almacenFalso();
  const c = crearCola(a, { reloj: () => 5 });
  const adj = [
    { id: "ID-A", nombre: "p.pdf", tipo: "application/pdf", bytes: 10, uri: "file:///p.pdf" },
    { id: "ID-B", nombre: "Imagen pegada.jpg", tipo: "image/jpeg", bytes: 20, uri: "data:image/jpeg;base64,AAAA" },
  ];
  const e = await c.poner("  ", adj);
  assert.equal(e.texto, "");
  const recargada = await crearCola(a).pendientes();
  assert.deepEqual(recargada[0]?.adjuntos, [
    { id: "ID-A", nombre: "p.pdf", tipo: "application/pdf", bytes: 10, uri: "file:///p.pdf" },
    { id: "ID-B", nombre: "Imagen pegada.jpg", tipo: "image/jpeg", bytes: 20 },
  ], "la imagen pegada no se guarda en base64");
  await assert.rejects(c.poner("  ", []));
  const enviados: unknown[] = [];
  await c.vaciar(async (x) => void enviados.push(x.adjuntos?.map((y) => y.id)));
  assert.deepEqual(enviados, [["ID-A", "ID-B"]]);
});

/** Un almacén lento, como AsyncStorage: cada lectura y escritura cede el turno. */
function almacenLento(): Almacen & { datos: Map<string, string> } {
  const datos = new Map<string, string>();
  const ceder = () => new Promise((r) => setTimeout(r, 1));
  return {
    datos,
    getItem: async (k) => {
      await ceder();
      return datos.get(k) ?? null;
    },
    setItem: async (k, v) => {
      await ceder();
      datos.set(k, v);
    },
  };
}

test("cola: lo que se pone mientras se vacía sale en el mismo vaciado (no espera 20 s)", async () => {
  const c = crearCola(almacenLento());
  const e1 = await c.poner("uno");
  const enviados: string[] = [];
  let segundo: Promise<{ uid: string }> | null = null;
  const r = await c.vaciar(async (e) => {
    enviados.push(e.uid);
    if (!segundo) segundo = c.poner("dos");
    await new Promise((res) => setTimeout(res, 5));
  });
  const e2 = await segundo!;
  assert.deepEqual(enviados, [e1.uid, e2.uid]);
  assert.deepEqual(r.enviados, [e1.uid, e2.uid]);
  assert.deepEqual(await c.pendientes(), []);
});

test("cola: poner a la vez que se vacía nunca pierde un mensaje sin enviar", async () => {
  const c = crearCola(almacenLento());
  await c.poner("uno");
  const puestos: Promise<{ uid: string }>[] = [];
  const vaciado = c.vaciar(async () => {
    // fallo de red: lo que había se queda; lo nuevo también
    throw new SinRed("sin red");
  });
  for (let i = 0; i < 5; i++) puestos.push(c.poner(`n${i}`));
  await vaciado;
  const uids = (await Promise.all(puestos)).map((e) => e.uid);
  const quedan = (await c.pendientes()).map((e) => e.uid);
  for (const u of uids) assert.ok(quedan.includes(u), "un mensaje puesto durante el vaciado se perdió");
  assert.equal(quedan.length, 6);
});

test("cola: vaciar mientras se pone y se envía bien no deja nada colgado ni duplica", async () => {
  const c = crearCola(almacenLento());
  const vistos: string[] = [];
  const enviar = async (e: { uid: string }) => {
    vistos.push(e.uid);
  };
  const ps = [c.poner("a"), c.poner("b"), c.poner("c")];
  const v1 = c.vaciar(enviar);
  ps.push(c.poner("d"));
  await Promise.all([...ps, v1]);
  await c.vaciar(enviar);
  assert.equal(new Set(vistos).size, vistos.length, "se mandó algo dos veces");
  assert.equal(vistos.length, 4);
  assert.deepEqual(await c.pendientes(), []);
});
