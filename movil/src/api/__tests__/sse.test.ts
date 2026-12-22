import assert from "node:assert/strict";
import { test } from "node:test";

import { crearControlEscucha, crearParserSSE, decodificadorUtf8, escucharChat, esperaReconexion, LIMITE_CONEXION_MS, SILENCIO_MAX_MS, type MensajeSSE } from "../sse";

function parsear(trozos: string[]) {
  const vistos: MensajeSSE[] = [];
  const comentarios: string[] = [];
  const p = crearParserSSE((m) => vistos.push(m), (c) => comentarios.push(c));
  for (const t of trozos) p.empujar(t);
  return { vistos, comentarios };
}

test("parser: id, event y data de una línea", () => {
  const { vistos } = parsear(['id: 7\nevent: final\ndata: {"seq":7}\n\n']);
  assert.deepEqual(vistos, [{ id: "7", evento: "final", datos: '{"seq":7}' }]);
});

test("parser: data multilínea se une con \\n y sin evento es «message»", () => {
  const { vistos } = parsear(["data: uno\ndata: dos\n\n"]);
  assert.deepEqual(vistos, [{ id: null, evento: "message", datos: "uno\ndos" }]);
});

test("parser: comentarios (: ping) no disparan evento y se avisan", () => {
  const { vistos, comentarios } = parsear([": ping\n\n", "event: delta\ndata: {}\n\n"]);
  assert.equal(vistos.length, 1);
  assert.deepEqual(comentarios, ["ping"]);
});

test("parser: trozos partidos en cualquier sitio y CRLF", () => {
  const texto = 'id: 3\r\nevent: entrada\r\ndata: {"a":1}\r\n\r\nevent: delta\rdata: x\r\r';
  const uno = parsear([texto]).vistos;
  const letras = parsear(texto.split("")).vistos;
  assert.deepEqual(letras, uno);
  assert.equal(uno.length, 2);
  assert.deepEqual(uno[1], { id: null, evento: "delta", datos: "x" });
});

test("parser: sin espacio tras los dos puntos, campos desconocidos y bloque sin data", () => {
  const { vistos } = parsear(["event:estado\nfoo: bar\ndata:{}\n\n", "event: nada\n\n"]);
  assert.deepEqual(vistos, [{ id: null, evento: "estado", datos: "{}" }]);
});

test("decodificador UTF-8: multibyte partido entre trozos", () => {
  const bytes = new TextEncoder().encode("Pensando… ñ 😀");
  const d = decodificadorUtf8();
  let s = "";
  for (const b of bytes) s += d.decodificar(new Uint8Array([b]));
  assert.equal(s, "Pensando… ñ 😀");
});

test("decodificador UTF-8 propio (sin TextDecoder, como en un Hermes viejo)", () => {
  const g = globalThis as { TextDecoder?: unknown };
  const original = g.TextDecoder;
  g.TextDecoder = undefined;
  try {
    const bytes = new TextEncoder().encode("Pensando… ñ 😀 ok");
    const d = decodificadorUtf8();
    let s = "";
    for (let i = 0; i < bytes.length; i += 3) s += d.decodificar(bytes.slice(i, i + 3));
    assert.equal(s, "Pensando… ñ 😀 ok");
  } finally {
    g.TextDecoder = original;
  }
});

test("backoff: de 1 s a 30 s con jitter y nunca por encima", () => {
  assert.equal(esperaReconexion(0, () => 0.5), 1000);
  assert.equal(esperaReconexion(3, () => 0.5), 8000);
  assert.equal(esperaReconexion(20, () => 0.5), 30000);
  const bajo = esperaReconexion(0, () => 0);
  const alto = esperaReconexion(20, () => 0.999);
  assert.ok(bajo >= 800 && bajo <= 1000);
  assert.ok(alto <= 30000 && alto >= 24000);
});

function cuerpo(trozos: string[], { cerrar = true } = {}) {
  const enc = new TextEncoder();
  let i = 0;
  return {
    getReader() {
      return {
        async read(): Promise<{ done: boolean; value?: Uint8Array }> {
          if (i < trozos.length) return { done: false, value: enc.encode(trozos[i++]) };
          if (cerrar) return { done: true };
          return new Promise(() => {});
        },
        cancel: async () => {},
        releaseLock() {},
      };
    },
  };
}

test("escucharChat: reanuda con ?desde=<último seq> tras un corte y reparte eventos", async () => {
  const urls: string[] = [];
  const eventos: string[] = [];
  const esperas: number[] = [];
  const parar = new AbortController();
  let n = 0;
  const fetchFalso = async (url: string, init: { headers: Record<string, string> }) => {
    urls.push(url);
    assert.equal(init.headers.Authorization, "Bearer tok");
    n++;
    if (n === 1) return { ok: true, status: 200, body: cuerpo([": ping\n\n", 'id: 4\nevent: final\ndata: {"seq":4,"tipo":"final"}\n\n']) };
    if (n === 2) throw new TypeError("Network request failed");
    parar.abort();
    return { ok: true, status: 200, body: cuerpo(['event: snapshot\ndata: {"turno":"t","texto":"ho"}\n\n']) };
  };
  await escucharChat({
    url: "https://caja:8469/",
    token: "tok",
    desde: 2,
    fetch: fetchFalso,
    senal: parar.signal,
    alEvento: (e) => eventos.push(e.tipo),
    dormir: async (ms) => {
      esperas.push(ms);
    },
    azar: () => 0.5,
  });
  assert.deepEqual(urls, [
    "https://caja:8469/api/chat/eventos?desde=2",
    "https://caja:8469/api/chat/eventos?desde=4",
    "https://caja:8469/api/chat/eventos?desde=4",
  ]);
  assert.deepEqual(eventos, ["final", "snapshot"]);
  // tras una conexión buena el backoff vuelve a 1 s; tras un fallo, sube
  assert.deepEqual(esperas, [1000, 2000]);
});

test("escucharChat: 401 para y avisa de no autorizado sin reintentar", async () => {
  let llamadas = 0;
  let noAut = 0;
  await escucharChat({
    url: "https://caja",
    token: "t",
    desde: 0,
    fetch: async () => {
      llamadas++;
      return { ok: false, status: 401, body: null };
    },
    alEvento: () => {},
    alNoAutorizado: () => noAut++,
    dormir: async () => {},
  });
  assert.equal(llamadas, 1);
  assert.equal(noAut, 1);
});

/** Un cuerpo que no cierra nunca y que suelta `read()` con error al abortar (como `expo/fetch`). */
function abierto(senal: AbortSignal | undefined, trozos: string[] = [": ping\n\n"]) {
  const enc = new TextEncoder();
  let i = 0;
  return {
    getReader() {
      return {
        read(): Promise<{ done: boolean; value?: Uint8Array }> {
          if (i < trozos.length) return Promise.resolve({ done: false, value: enc.encode(trozos[i++]) });
          return new Promise((_, mal) => senal?.addEventListener("abort", () => mal(new Error("abortado"))));
        },
        cancel: async () => {},
      };
    },
  };
}

const pausa = (ms: number) => new Promise((r) => setTimeout(r, ms));

test("tiempos: ping del enlace cada 10 s y la app da por muerta la conexión a los 25 s", () => {
  assert.equal(SILENCIO_MAX_MS, 25_000);
  assert.equal(LIMITE_CONEXION_MS, 5_000);
});

test("escucharChat: el límite de conexión corta un fetch que no da cabeceras y avisa del fallo", async () => {
  const parar = new AbortController();
  const fallos: number[] = [];
  let n = 0;
  await escucharChat({
    url: "https://caja",
    token: "t",
    desde: 0,
    limiteConexionMs: 10,
    fetch: (_u, init) =>
      new Promise((_, mal) => {
        n++;
        init.signal?.addEventListener("abort", () => mal(new Error("abortado")));
      }),
    alEvento: () => {},
    alFallo: (f) => {
      fallos.push(f);
      if (f === 2) parar.abort();
    },
    senal: parar.signal,
    dormir: async () => {},
  });
  assert.equal(n, 2);
  assert.deepEqual(fallos, [1, 2]);
});

test("escucharChat: reconectar() corta lo abierto y vuelve a abrir al momento, sin esperar", async () => {
  const parar = new AbortController();
  const control = crearControlEscucha();
  const esperas: number[] = [];
  let n = 0;
  const hecho = escucharChat({
    url: "https://caja",
    token: "t",
    desde: 0,
    control,
    fetch: async (_u, init) => {
      n++;
      if (n === 2) setTimeout(() => parar.abort(), 5);
      return { ok: true, status: 200, body: abierto(init.signal) };
    },
    alEvento: () => {},
    senal: parar.signal,
    dormir: async (ms) => {
      esperas.push(ms);
    },
  });
  await pausa(10);
  control.reconectar();
  await hecho;
  assert.equal(n, 2);
  assert.deepEqual(esperas, []);
});

test("escucharChat: reconectar() despierta una espera larga de backoff", async () => {
  const parar = new AbortController();
  const control = crearControlEscucha();
  let n = 0;
  const t0 = Date.now();
  const hecho = escucharChat({
    url: "https://caja",
    token: "t",
    desde: 0,
    control,
    fetch: async () => {
      n++;
      if (n === 1) throw new TypeError("Network request failed");
      parar.abort();
      return { ok: true, status: 200, body: cuerpo([]) };
    },
    alEvento: () => {},
    senal: parar.signal,
    azar: () => 0.5,
    // sin `dormir` inyectado: el real, que esperaría 1 s
  });
  await pausa(10);
  control.reconectar();
  await hecho;
  assert.equal(n, 2);
  assert.ok(Date.now() - t0 < 500);
});

test("escucharChat: en pausa no abre conexiones; al reanudar, sí", async () => {
  const parar = new AbortController();
  const control = crearControlEscucha();
  control.pausar("fondo");
  let n = 0;
  const hecho = escucharChat({
    url: "https://caja",
    token: "t",
    desde: 0,
    control,
    fetch: async () => {
      n++;
      parar.abort();
      return { ok: true, status: 200, body: cuerpo([]) };
    },
    alEvento: () => {},
    senal: parar.signal,
  });
  await pausa(20);
  assert.equal(n, 0);
  control.reanudar("fondo");
  await hecho;
  assert.equal(n, 1);
});

test("escucharChat: la sonda da por viva una conexión por la que llega algo y reconecta una muda", async () => {
  // viva: llega un ping durante la sonda → no se reconecta
  {
    const parar = new AbortController();
    const control = crearControlEscucha();
    let n = 0;
    let soltar: (() => void) | null = null;
    const hecho = escucharChat({
      url: "https://caja",
      token: "t",
      desde: 0,
      control,
      fetch: async (_u, init) => {
        n++;
        const enc = new TextEncoder();
        let i = 0;
        return {
          ok: true,
          status: 200,
          body: {
            getReader: () => ({
              read: () =>
                i++ === 0
                  ? Promise.resolve({ done: false, value: enc.encode(": ping\n\n") })
                  : new Promise<{ done: boolean; value?: Uint8Array }>((r, mal) => {
                      soltar = () => r({ done: false, value: enc.encode(": ping\n\n") });
                      init.signal?.addEventListener("abort", () => mal(new Error("abortado")));
                    }),
              cancel: async () => {},
            }),
          },
        };
      },
      alEvento: () => {},
      senal: parar.signal,
    });
    await pausa(10);
    control.sondear(30);
    await pausa(5);
    soltar!();
    await pausa(60);
    parar.abort();
    await hecho;
    assert.equal(n, 1);
  }
  // muda: nada en la sonda → reconecta
  {
    const parar = new AbortController();
    const control = crearControlEscucha();
    let n = 0;
    const hecho = escucharChat({
      url: "https://caja",
      token: "t",
      desde: 0,
      control,
      fetch: async (_u, init) => {
        n++;
        if (n === 2) setTimeout(() => parar.abort(), 5);
        return { ok: true, status: 200, body: abierto(init.signal) };
      },
      alEvento: () => {},
      senal: parar.signal,
      dormir: async () => {},
    });
    await pausa(10);
    control.sondear(20);
    await hecho;
    assert.equal(n, 2);
  }
});

test("escucharChat: el evento «bandeja» llega a la app (lo que cambia la secre se ve al momento)", async () => {
  const eventos: { tipo: string; datos: unknown }[] = [];
  const parar = new AbortController();
  const fetchFalso = async () => {
    parar.abort();
    return { ok: true, status: 200, body: cuerpo(['id: 7\nevent: bandeja\ndata: {"version":3,"que":"filtros"}\n\n']) };
  };
  await escucharChat({
    url: "https://caja:8469",
    token: "tok",
    desde: 0,
    fetch: fetchFalso,
    senal: parar.signal,
    alEvento: (e) => eventos.push(e),
    dormir: async () => {},
  });
  assert.deepEqual(eventos, [{ tipo: "bandeja", datos: { version: 3, que: "filtros" } }]);
});

test("fondo cierra incluso un SSE colgado y vuelve desde el cursor", async () => {
  const parar = new AbortController();
  const control = crearControlEscucha();
  const urls: string[] = [];
  let conexion: AbortSignal | undefined;
  const hecho = escucharChat({
    url: "https://caja", token: "t", desde: 17, control, senal: parar.signal,
    alEvento: () => {},
    fetch: (url, init) => {
      urls.push(url);
      conexion = init.signal;
      if (urls.length === 2) parar.abort();
      return new Promise(() => {});
    },
  });
  control.pausar("fondo");
  try {
    assert.equal(conexion?.aborted, true);
    await pausa(10);
    assert.equal(urls.length, 1);
    control.reanudar("fondo");
    await hecho;
    assert.deepEqual(urls, Array(2).fill("https://caja/api/chat/eventos?desde=17"));
  } finally { parar.abort(); }
});

test("escucharChat: un 403 con el token aún válido no deja el SSE muerto: avisa y reintenta con backoff", async () => {
  const esperas: number[] = [];
  const estados: number[] = [];
  const parar = new AbortController();
  let n = 0;
  const eventos: string[] = [];
  await escucharChat({
    url: "https://caja",
    token: "t",
    desde: 5,
    fetch: async () => {
      n++;
      if (n <= 2) return { ok: false, status: 403, body: null };
      parar.abort();
      return { ok: true, status: 200, body: cuerpo(['id: 6\nevent: final\ndata: {"seq":6,"tipo":"final"}\n\n']) };
    },
    senal: parar.signal,
    alEvento: (e) => eventos.push(e.tipo),
    alNoAutorizado: (s) => estados.push(s),
    dormir: async (ms) => {
      esperas.push(ms);
    },
    azar: () => 0.5,
  });
  assert.equal(n, 3);
  assert.deepEqual(estados, [403, 403]);
  assert.deepEqual(esperas, [1000, 2000]);
  assert.deepEqual(eventos, ["final"]);
});
