import assert from "node:assert/strict";
import { test } from "node:test";

import { crearTema, extraBandeja, FONDO_PANTALLA, GRIS_CLARO, temaDePantalla } from "../tokens";

test("fondo por pantalla: gris solo donde hay tarjetas (Bandeja, Configuración, Espacios), y solo en claro", () => {
  // decisión del martes 15 de diciembre de 2026): Plazos, Ideas y Chat se quedan en blanco
  assert.deepEqual(FONDO_PANTALLA, { bandeja: "gris", configuracion: "gris", espacios: "gris", plazos: "base", ideas: "base", chat: "base" });
  const claro = crearTema("claro", "mono", "liso");
  for (const p of ["bandeja", "configuracion", "espacios"] as const) assert.equal(temaDePantalla(claro, p).bg, GRIS_CLARO, p);
  for (const p of ["plazos", "ideas", "chat"] as const) assert.equal(temaDePantalla(claro, p).bg, claro.bg, p);
  // las tarjetas siguen blancas sobre el gris
  assert.equal(temaDePantalla(claro, "configuracion").card, claro.card);
  const oscuro = crearTema("oscuro", "mono", "liso");
  assert.equal(temaDePantalla(oscuro, "bandeja"), oscuro);
});

test("aro del buscador activo: tenue en oscuro, el de siempre en claro", () => {
  assert.equal(extraBandeja(crearTema("oscuro", "mono", "liso")).aroBusqueda, "rgba(255,255,255,0.28)");
  const claro = crearTema("claro", "mono", "liso");
  assert.equal(extraBandeja(claro).aroBusqueda, claro.t1);
});
