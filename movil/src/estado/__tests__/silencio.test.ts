import assert from "node:assert/strict";
import { test } from "node:test";

import { leerSilencioLocal, opcionesSilencio, silencioVigente, textoSilencio } from "../silencio";

/** Martes 15 de diciembre de 2026, 18:20. */
const AHORA = new Date(2026, 11, 15, 18, 20);

test("opcionesSilencio: una hora, esta noche, mañana y el lunes", () => {
  const o = opcionesSilencio(AHORA);
  assert.deepEqual(
    o.map((x) => x.texto),
    ["Una hora", "Hasta esta noche a las 22:00", "Hasta mañana a las 8:00", "Hasta el lunes 21 de diciembre a las 8:00"],
  );
  assert.equal(o[0]!.hasta.getTime() - AHORA.getTime(), 3_600_000);
  assert.deepEqual(o[3]!.hasta, new Date(2026, 11, 21, 8));
  // a las 23:00 ya no se ofrece «esta noche»; un domingo, el lunes es mañana
  assert.equal(opcionesSilencio(new Date(2026, 11, 15, 23)).some((x) => x.id === "noche"), false);
  assert.equal(opcionesSilencio(new Date(2026, 11, 20, 10)).some((x) => x.id === "lunes"), false);
});

test("silencioVigente y textoSilencio: con fecha entera; lo pasado no cuenta", () => {
  assert.equal(silencioVigente(null, AHORA), null);
  assert.equal(silencioVigente(new Date(2026, 11, 15, 10).toISOString(), AHORA), null);
  const d = silencioVigente(new Date(2026, 11, 21, 8).toISOString(), AHORA)!;
  assert.equal(textoSilencio(d, AHORA), "Hasta el lunes 21 de diciembre a las 8:00");
  assert.equal(textoSilencio(new Date(2026, 11, 15, 22), AHORA), "Hasta hoy a las 22:00");
  assert.equal(textoSilencio(new Date(2026, 11, 16, 8), AHORA), "Hasta mañana a las 8:00");
  assert.match(textoSilencio(null, AHORA), /^Sin silenciar\./);
  assert.equal(leerSilencioLocal("basura"), null);
});
