import assert from "node:assert/strict";
import { test } from "node:test";

import {
  comprobar,
  crearAplazada,
  toqueOculto,
  volverAMirar,
  VOLVER_A_MIRAR_TRAS_MS,
  type ClienteActualizacion,
  type EntornoActualizacion,
  type EstadoActualizacionApp,
} from "../actualizarApp";

type Cfg = {
  hay?: boolean;
  atras?: boolean;
  nueva?: boolean;
  fallaMirar?: unknown;
  fallaRecarga?: boolean;
  fallaGuardar?: boolean;
  seguro?: boolean;
  confirma?: boolean;
};

function montar(cfg: Cfg = {}) {
  const log: string[] = [];
  const estados: EstadoActualizacionApp[] = [];
  const fallos: string[] = [];
  let fondo: { aplicar: () => void; incluirActual: boolean }[] = [];
  let delante: (() => void)[] = [];
  const cliente: ClienteActualizacion = {
    isEnabled: true,
    checkForUpdateAsync: async () => {
      log.push("mirar");
      if (cfg.fallaMirar) throw cfg.fallaMirar;
      return { isAvailable: cfg.hay ?? true, isRollBackToEmbedded: cfg.atras ?? false };
    },
    fetchUpdateAsync: async () => {
      log.push("bajar");
      return { isNew: cfg.nueva ?? !cfg.atras, isRollBackToEmbedded: cfg.atras ?? false };
    },
    reloadAsync: async () => {
      log.push("reiniciar");
      if (cfg.fallaRecarga) throw new Error("no");
    },
  };
  const entorno: EntornoActualizacion = {
    confirmarAhora: async () => {
      log.push("preguntar");
      return cfg.confirma ?? false;
    },
    guardarPendiente: async () => {
      log.push("guardar");
      if (cfg.fallaGuardar) throw new Error("disco");
    },
    sePuedeReiniciar: async () => cfg.seguro ?? true,
    alSiguienteFondo: (aplicar, incluirActual) => fondo.push({ aplicar, incluirActual }),
    alQuedarseDelante: (aplicar) => delante.push(aplicar),
  };
  const aplazada = crearAplazada();
  const o = { cliente, entorno, aplazada, alCambiar: (e: EstadoActualizacionApp) => estados.push(e), alFallar: (m: string) => fallos.push(m) };
  const pasarAFondo = async () => {
    const f = fondo;
    fondo = [];
    for (const x of f) x.aplicar();
    await new Promise((r) => setTimeout(r, 0));
  };
  const treintaMinutos = async () => {
    const d = delante;
    delante = [];
    for (const x of d) x();
    await new Promise((r) => setTimeout(r, 0));
  };
  return { o, log, estados, fallos, aplazada, pasarAFondo, treintaMinutos, fondo: () => fondo };
}

test("actualizar app: sin versión nueva, al día y sin bajar", async () => {
  const m = montar({ hay: false });
  await comprobar(m.o);
  assert.deepEqual(m.log, ["mirar"]);
  assert.deepEqual(m.estados, ["buscando", "al_dia"]);
});

test("actualizar app: baja, no reinicia en caliente y se instala al pasar a segundo plano tras guardar", async () => {
  const m = montar();
  await comprobar(m.o);
  assert.deepEqual(m.log, ["mirar", "bajar"]);
  assert.equal(m.estados.at(-1), "lista");
  assert.equal(m.aplazada.pendiente, true);
  assert.equal(m.fondo()[0]?.incluirActual, true);
  await m.pasarAFondo();
  assert.deepEqual(m.log, ["mirar", "bajar", "guardar", "reiniciar"]);
});

test("actualizar app: si guardar falla en segundo plano, no reinicia y lo intenta en el próximo", async () => {
  const m = montar({ fallaGuardar: true });
  await comprobar(m.o);
  await m.pasarAFondo();
  assert.ok(!m.log.includes("reiniciar"));
  assert.equal(m.fondo()[0]?.incluirActual, false);
  assert.equal(m.aplazada.instalando, false);
});

test("actualizar app: a los 30 min delante pregunta; con un sí reinicia", async () => {
  const m = montar({ confirma: true });
  await comprobar(m.o);
  await m.treintaMinutos();
  assert.deepEqual(m.log, ["mirar", "bajar", "preguntar", "guardar", "reiniciar"]);
});

test("actualizar app: con un no, sigue esperando al segundo plano", async () => {
  const m = montar({ confirma: false });
  await comprobar(m.o);
  await m.treintaMinutos();
  assert.ok(!m.log.includes("reiniciar"));
  await m.pasarAFondo();
  assert.equal(m.log.at(-1), "reiniciar");
});

test("actualizar app: la vuelta atrás se aplica sin preguntar", async () => {
  const m = montar({ hay: false, atras: true });
  await comprobar(m.o);
  assert.deepEqual(m.log, ["mirar", "bajar", "guardar", "reiniciar"]);
});

test("actualizar app: pedida a mano reinicia aunque guardar falle", async () => {
  const m = montar({ fallaGuardar: true });
  await comprobar({ ...m.o, modo: "ya" });
  assert.deepEqual(m.log, ["mirar", "bajar", "guardar", "reiniciar"]);
});

test("actualizar app: a mano con una descarga ya lista reinicia sin volver a mirar", async () => {
  const m = montar();
  await comprobar(m.o);
  await comprobar({ ...m.o, modo: "ya" });
  assert.deepEqual(m.log, ["mirar", "bajar", "guardar", "reiniciar"]);
});

test("actualizar app: en desarrollo o sin expo-updates no hace nada", async () => {
  const m = montar();
  await comprobar({ ...m.o, desarrollo: true });
  await comprobar({ ...m.o, cliente: { ...m.o.cliente, isEnabled: false } });
  assert.deepEqual(m.log, []);
});

test("actualizar app: un error de «no disponible» no se enseña; otro sí", async () => {
  const m = montar({ fallaMirar: Object.assign(new Error("x"), { code: "ERR_UPDATES_DISABLED" }) });
  await comprobar(m.o);
  assert.deepEqual(m.fallos, []);
  const n = montar({ fallaMirar: new Error("sin red") });
  await comprobar(n.o);
  assert.deepEqual(n.fallos, ["sin red"]);
  assert.equal(n.estados.at(-1), "parada");
});

test("actualizar app: dos comprobaciones a la vez bajan una sola vez", async () => {
  const m = montar();
  await Promise.all([comprobar(m.o), comprobar(m.o)]);
  assert.equal(m.log.filter((x) => x === "bajar").length, 1);
});

test("actualizar app: cinco toques y volver a mirar a los 15 min", () => {
  let c = 0;
  for (let i = 0; i < 4; i++) {
    const r = toqueOculto(c);
    assert.equal(r.buscar, false);
    c = r.siguiente;
  }
  assert.deepEqual(toqueOculto(c), { siguiente: 0, buscar: true });
  assert.equal(volverAMirar(0, VOLVER_A_MIRAR_TRAS_MS - 1, false), false);
  assert.equal(volverAMirar(0, VOLVER_A_MIRAR_TRAS_MS, false), true);
  assert.equal(volverAMirar(0, VOLVER_A_MIRAR_TRAS_MS, true), false);
  assert.equal(volverAMirar(null, VOLVER_A_MIRAR_TRAS_MS, false), false);
});
