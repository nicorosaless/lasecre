import assert from "node:assert/strict";
import { test } from "node:test";

import {
  armPairs, bodies, cascosEn, dBrazo, dCuerpo, dDosCurvas, dOjos, faces,
  interpolarVector, movement, nacimiento, nacimientoEn, planAtenta, poseEn,
} from "../atentaDatos";
import type { GestoAtenta, PoseAtenta } from "../atentaDatos";

const gestos: readonly GestoAtenta[] = [
  "reposo", "escuchando", "pensando", "conduce", "buscando", "esperando", "hecho", "noHaPodido",
  "sinConexion", "bienvenida", "toque", "arrastre",
];
const comandos = (d: string) => d.replace(/[^A-Z]/g, "");

test("todas las siluetas, caras y manos mantienen su topología al interpolar", () => {
  for (const body of Object.values(bodies)) {
    assert.equal(body.length, 32);
    assert.deepEqual(body.slice(-2), body.slice(0, 2));
    assert.equal(comandos(dCuerpo(interpolarVector(bodies.base, body, .41))), "MCCCCCZ");
  }
  for (const [ojos, boca] of Object.values(faces)) {
    assert.equal(ojos.length, 12);
    assert.equal(boca.length, 10);
    assert.equal(comandos(dOjos(interpolarVector(faces.base[0], ojos, .58))), "MQMQ");
    assert.equal(comandos(dDosCurvas(interpolarVector(faces.base[1], boca, .58))), "MQQ");
  }
  for (const gesto of gestos) {
    for (const [i, par] of (armPairs[gesto] ?? []).entries()) {
      assert.deepEqual(par.map(comandos), ["MQQ", "MQQ"]);
      assert.equal(comandos(dBrazo(gesto, i, .57)), "MQQ");
    }
  }
});

test("los siete bucles cierran con la misma pose y velocidad", () => {
  let total = 0;
  const numerica = (p: PoseAtenta) => Object.values(p).flat();
  for (const gesto of gestos) {
    const { periodo } = planAtenta(gesto);
    if (!periodo) continue;
    total++;
    assert.deepEqual(poseEn(gesto, 0), poseEn(gesto, periodo), gesto);
    const inicio = numerica(poseEn(gesto, 0));
    const antes = numerica(poseEn(gesto, periodo - .001));
    const despues = numerica(poseEn(gesto, .001));
    for (const [i, n] of inicio.entries()) {
      assert.ok(Math.abs((n - antes[i]!) - (despues[i]! - n)) < 1e-6, `${gesto} canal ${i}`);
    }
  }
  assert.equal(total, 7);
});

test("serializa exactamente los paths base y redondea una interpolación", () => {
  assert.equal(dCuerpo(bodies.base), "M17 53C15 36 26 19 42 17C50 16 57 18 64 20C79 23 87 30 87 44C87 64 74 80 57 83C37 87 20 73 17 53Z");
  assert.equal(dOjos(faces.base[0]), "M35 51Q40 45 45 50M57 47Q63 40 69 46");
  assert.equal(dDosCurvas(faces.base[1]), "M51 58Q54 61 57 58Q54 61 51 58");
  assert.equal(dOjos(interpolarVector(faces.base[0], faces.blink[0], .3333)), "M35 51Q40 46.67 45 50.33M57 47.33Q63 42.33 69 46.67");
  assert.throws(() => interpolarVector([1], [], .5), RangeError);
});

test("los doce gestos tienen poses finitas, y el nacimiento y los cascos conservan el contacto", () => {
  for (const gesto of gestos) {
    for (const ms of [0, ...movement[gesto].sample, planAtenta(gesto).duracion]) {
      assert.ok(Object.values(poseEn(gesto, ms)).flat().every(Number.isFinite), gesto);
    }
  }
  assert.ok(nacimientoEn(0).y < -100);
  assert.equal(nacimientoEn(nacimiento.caida.contacto).y, 13);
  assert.equal(comandos(nacimiento.cara), "MQQQQ");
  assert.equal(comandos(dCuerpo(nacimientoEn(nacimiento.fin).body)), "MCCCCCZ");
  assert.deepEqual(cascosEn(352), { x: -1, y: 2.1, r: 7, s: 1.035 });
});
