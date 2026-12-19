import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { NATIVO_COMPARTIDO } from "../../../scripts/huella-nativa.mjs";

/**
 * La huella nativa con la que se publica un OTA (Ubuntu) tiene que ser la de la build (Mac). La
 * build copia a modules/naru/ios unos ficheros de ios/Avisos; si el chequeo no copiara los mismos,
 * las huellas no coincidirían y el OTA no llegaría a nadie (visto en la prueba del paso 4).
 */
test("huella: lo nativo compartido es lo mismo que copia mac-build.sh", () => {
  const script = readFileSync(new URL("../../../scripts/mac-build.sh", import.meta.url), "utf8");
  const lineas = script.split("\n");
  const i = lineas.findIndex((l) => l.startsWith('cp "$D/ext/'));
  const texto = (lineas[i] ?? "") + (lineas[i + 1] ?? "");
  assert.ok(i >= 0 && texto.includes("modules/naru/ios/"), "mac-build.sh ya no copia a modules/naru/ios");
  const copiados: string[] = [];
  for (const m of texto.matchAll(/\$D\/ext\/(\w+)\/"\{([^}]*)\}\.swift/g)) {
    for (const nombre of (m[2] ?? "").split(",")) copiados.push(`${m[1]}/${nombre}.swift`);
  }
  assert.deepEqual(copiados, NATIVO_COMPARTIDO);
});
