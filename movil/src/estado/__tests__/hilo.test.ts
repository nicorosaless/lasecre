import assert from "node:assert/strict";
import { test } from "node:test";

import { estadoInicial, reducir, vista, type AccionChat, type EstadoChat } from "../../api/chat";
import type { Registro } from "../../api/tipos";
import { estadoTurno, hiloReal } from "../adaptar";
import { aterrizar, congelar, debajoDelBorde, filasHilo, itemsReal, lectura, mismoItem, SIN_LEER, visiblesEn, vivasDe, type Celda, type EventoLectura } from "../hilo";

const AHORA = Date.parse("2026-12-10T10:00:30Z");
const correr = (acciones: AccionChat[], desde: EstadoChat = estadoInicial()) => acciones.reduce(reducir, desde);
function reg(seq: number, tipo: Registro["tipo"], extra: Partial<Registro> = {}): Registro {
  return { seq, uid: null, tipo, autor: tipo === "entrada" ? "marta" : "secre", texto: "", payload: {}, creado: "2026-12-10T10:00:00+00:00", ...extra };
}
const mio: AccionChat = { tipo: "historial", eventos: [reg(1, "entrada", { uid: "u1", texto: "Hola" })], ultimoSeq: 1 };

/* ---------- 2: la espera caduca y lo dice ---------- */

test("estadoTurno: tras mi mensaje está ocupado; si a los 2 min no ha llegado nada, «sin respuesta», no Parar para siempre", () => {
  const v = vista(correr([mio]));
  assert.equal(estadoTurno(v, AHORA), "ocupado");
  assert.equal(estadoTurno(v, AHORA + 3 * 60_000), "sin_respuesta");
  const h = hiloReal(v, AHORA + 3 * 60_000);
  const ultima = h.at(-1);
  assert.ok(ultima && ultima.k === "sin_respuesta", `lo último es ${ultima?.k}`);
  assert.equal(ultima.texto, "Hola");
  // con respuesta, libre
  const contestado = vista(correr([mio, { tipo: "historial", eventos: [reg(2, "final", { texto: "Hola", payload: { texto: "Hola", turno: "t" } })], ultimoSeq: 2 }]));
  assert.equal(estadoTurno(contestado, AHORA + 3 * 60_000), "libre");
  assert.ok(!hiloReal(contestado, AHORA + 3 * 60_000).some((p) => p.k === "sin_respuesta"));
});

test("estadoTurno: escribiendo o con un paso en curso está ocupado", () => {
  const escribe = vista(correr([mio, { tipo: "sse", evento: { tipo: "delta", datos: { turno: "t", n: 1, texto: "Ho", completo: "Ho" } } }]));
  assert.equal(estadoTurno(escribe, AHORA + 10 * 60_000), "ocupado");
  const paso = vista(correr([mio, { tipo: "sse", evento: { tipo: "estado", datos: { turno: "t", herramienta: "x", paso: "Mirando el correo" } } }]));
  assert.equal(estadoTurno(paso, AHORA), "ocupado");
});

/* ---------- 11: las filas llevan datos, no JSX: un delta no rompe el memo de las demás ---------- */

test("itemsReal: dos pasadas sobre el mismo estado dan filas iguales (el memo de cada fila aguanta un delta)", () => {
  const e = correr([
    { tipo: "historial", eventos: [reg(1, "entrada", { uid: "u1", texto: "Hola" }), reg(2, "tarjeta", { payload: { clase: "aprobacion", solicitud_id: "s1", texto: "Enviar" } }), reg(3, "tarjeta", { payload: { clase: "siguiente", opciones: ["Sí", "No"] } }), reg(4, "aviso", { texto: "Ojo" })], ultimoSeq: 4 },
    { tipo: "local", uid: "u9", texto: "otra", ahora: AHORA },
    { tipo: "fallo_envio", uid: "u9", descartado: false },
    { tipo: "sse", evento: { tipo: "delta", datos: { turno: "t", n: 1, texto: "Va", completo: "Va" } } },
  ]);
  const a = itemsReal(hiloReal(vista(e), AHORA));
  const e2 = reducir(e, { tipo: "sse", evento: { tipo: "delta", datos: { turno: "t", n: 1, texto: "mos", completo: "Vamos" } } });
  const b = itemsReal(hiloReal(vista(e2), AHORA));
  assert.equal(a.length, b.length);
  const cambian = a.flatMap((x, i) => (mismoItem(x, b[i]!) ? [] : [x.k === "b" ? x.id : x.k]));
  assert.deepEqual(cambian, ["msg:t:1"], "solo cambia la burbuja que se escribe");
});

/* ---------- 3 y 4: el hilo invertido (lo más nuevo, abajo, en el índice 0) ---------- */

test("filasHilo: lo más nuevo primero (lista invertida) y los márgenes según quién hablaba antes", () => {
  const items = itemsReal(hiloReal(vista(correr([mio, { tipo: "historial", eventos: [reg(2, "final", { texto: "Hola", payload: { texto: "Hola", turno: "t" } }), reg(3, "final", { texto: "Qué tal", payload: { texto: "Qué tal", turno: "t2" } })], ultimoSeq: 3 }])), AHORA));
  const f = filasHilo(items);
  assert.deepEqual(f.map((x) => x.key), ["seq:3", "seq:2", "uid:u1", `d-${(items[0] as { t: string }).t}`]);
  assert.deepEqual(f.map((x) => x.mt), [5, 22, 12, 20]);
  assert.deepEqual(f.map((x) => x.cont), [true, false, false, false]);
});

/* Celdas en coordenadas de la lista invertida sin voltear: `y` crece hacia arriba en pantalla. El
   borde de abajo de lo que se lee está en `desplazamiento + relleno`; lo que queda por debajo del
   compositor, tapado. */
const celdas = (alturas: number[], relleno: number, burbujas = alturas.map(() => true)): Map<string, Celda & { y: number }> => {
  const m = new Map<string, Celda & { y: number }>();
  let y = relleno;
  alturas.forEach((h, i) => {
    m.set(`k${i}`, { y, h, burbuja: burbujas[i]! });
    y += h;
  });
  return m;
};
const claves = (n: number) => Array.from({ length: n }, (_, i) => `k${i}`);

test("debajoDelBorde: abajo del todo no hay nada debajo, aunque la última respuesta sea larguísima", () => {
  assert.equal(debajoDelBorde(claves(3), celdas([2000, 60, 60], 120), 0, 120), 0);
});

test("debajoDelBorde: cuenta las burbujas cuyo FINAL queda bajo el borde, no su cima", () => {
  // leyendo 300 px más arriba: la burbuja 0 (de 2000 px) asoma, pero su final está tapado
  assert.equal(debajoDelBorde(claves(3), celdas([2000, 60, 60], 120), 300, 120), 1);
  // 2050 px arriba: el final de la 0 y el de la 1 quedan por debajo; el de la 2, a la vista
  assert.equal(debajoDelBorde(claves(3), celdas([2000, 60, 60], 120), 2050, 120), 2);
  // 2100 px arriba: también el de la 2
  assert.equal(debajoDelBorde(claves(3), celdas([2000, 60, 60], 120), 2100, 120), 3);
  // lo que no es burbuja (día, tarjetas) no cuenta
  assert.equal(debajoDelBorde(claves(3), celdas([60, 60, 60], 120, [false, true, true]), 100, 120), 1);
});

test("debajoDelBorde: una fila aún sin medir (recién llegada estando abajo) no deja una píldora fantasma", () => {
  const m = celdas([60, 60], 120);
  assert.equal(debajoDelBorde(["nueva", ...claves(2)], m, 0, 120), 0);
});

test("debajoDelBorde: la posición sale de las alturas, no de un `y` viejo (las filas se mueven sin volver a medirse)", () => {
  // una respuesta larga (índice 0) con su final tapado y, encima, cuatro mensajes cortos a la vista;
  // los `y` guardados son de antes de que creciera la 0 (todos se quedaron abajo)
  const m = celdas([1500, 60, 60, 60, 60], 120);
  for (const [k, c] of m) m.set(k, { ...c, y: k === "k0" ? 120 : 200 });
  assert.equal(debajoDelBorde(claves(5), m, 400, 120), 1);
});

test("visiblesEn: solo las celdas que se cruzan con la pantalla", () => {
  const m = celdas([100, 100, 100, 100], 0);
  assert.deepEqual([...visiblesEn(claves(4), m, 0, 150, 100)].sort(), ["k1", "k2"]);
});

/* ---------- F1: leyendo separado del fondo, nada de lo que se ve se mueve ---------- */

test("congelar: mientras lees arriba, la respuesta que se escribe se queda como estaba y se avisa de que hay más", () => {
  const conTexto = (t: string) =>
    filasHilo(itemsReal(hiloReal(vista(correr([mio, { tipo: "sse", evento: { tipo: "delta", datos: { turno: "t", n: 1, texto: t, completo: t } } }])), AHORA)));
  const antes = conTexto("Primer párrafo");
  const congeladas = vivasDe(antes);
  assert.deepEqual([...congeladas.keys()], ["msg:t:1"]);
  const despues = conTexto("Primer párrafo y mucho más texto que llega");
  const r = congelar(despues, congeladas);
  assert.equal(r.filas[0], antes[0], "la burbuja que se lee no cambia");
  assert.equal(r.ocultas, 1);
  // al volver abajo (sin congeladas) se ve todo
  const libre = congelar(despues, null);
  assert.equal(libre.filas, despues);
  assert.equal(libre.ocultas, 0);
  // sin cambios, nada oculto
  assert.equal(congelar(antes, congeladas).ocultas, 0);
});

/* ---------- F2: al entrar en el chat, abajo ---------- */

test("aterrizar: entrar en el chat (otra pestaña, el cajón) o volver tras más de 1 min lleva al último mensaje", () => {
  assert.equal(aterrizar({ visibleAntes: false, visible: true }), true);
  assert.equal(aterrizar({ visibleAntes: true, visible: true }), false, "dentro del chat se conserva la posición");
  assert.equal(aterrizar({ visibleAntes: true, visible: false }), false);
  assert.equal(aterrizar({ visibleAntes: true, visible: true, fueraMs: 61_000 }), true);
  assert.equal(aterrizar({ visibleAntes: true, visible: true, fueraMs: 20_000 }), false);
  assert.equal(aterrizar({ visibleAntes: true, visible: false, fueraMs: 61_000 }), false, "en otra pestaña no se toca");
});

/* ---------- F1 (bis): un arrastre corto y lento desde el fondo también cuenta como «leyendo» ---------- */

const pasos = (eventos: EventoLectura[]) => eventos.reduce(lectura, SIN_LEER);

test("lectura: un arrastre lento que empieza abajo pasa por los primeros 40 pt y aun así acaba leyendo", () => {
  // como un dedo de verdad: muchos `onScroll` pequeños antes de pasar del umbral
  const l = pasos([{ tipo: "empieza" }, { tipo: "scroll", y: 4 }, { tipo: "scroll", y: 18 }, { tipo: "scroll", y: 37 }, { tipo: "scroll", y: 120 }, { tipo: "scroll", y: 220 }]);
  assert.equal(l.leyendo, true);
  // y se queda leyendo al soltar arriba, aunque luego crezca lo de abajo
  assert.equal(lectura(l, { tipo: "suelta", y: 220, impulso: false }).leyendo, true);
});

test("lectura: soltar cerca del fondo, o volver a él sin el dedo, deja de leer; lo que mueve la lista sola no cuenta", () => {
  const arriba = pasos([{ tipo: "empieza" }, { tipo: "scroll", y: 200 }]);
  assert.equal(lectura(lectura(arriba, { tipo: "scroll", y: 20 }), { tipo: "suelta", y: 20, impulso: false }).leyendo, false);
  const suelto = lectura(arriba, { tipo: "suelta", y: 200, impulso: true });
  // un impulso que baja hasta el fondo
  assert.equal(lectura(suelto, { tipo: "scroll", y: 10 }).leyendo, false);
  // un impulso hacia arriba tras soltar sigue siendo del usuario
  assert.equal(pasos([{ tipo: "empieza" }, { tipo: "scroll", y: 20 }, { tipo: "suelta", y: 30, impulso: true }, { tipo: "scroll", y: 300 }]).leyendo, true);
  // soltar abajo sin impulso: lo que mueva luego la lista sola no es leer
  assert.equal(pasos([{ tipo: "empieza" }, { tipo: "scroll", y: 20 }, { tipo: "suelta", y: 20, impulso: false }, { tipo: "scroll", y: 300 }]).leyendo, false);
  // un impulso que acaba en el fondo, tampoco
  assert.equal(pasos([{ tipo: "empieza" }, { tipo: "scroll", y: 20 }, { tipo: "suelta", y: 30, impulso: true }, { tipo: "para", y: 0 }, { tipo: "scroll", y: 300 }]).leyendo, false);
  // sin gesto, un desplazamiento (la lista al seguir, `MANTENER`) no es leer
  assert.equal(pasos([{ tipo: "scroll", y: 300 }]).leyendo, false);
  assert.equal(lectura(arriba, { tipo: "abajo" }).leyendo, false);
});
