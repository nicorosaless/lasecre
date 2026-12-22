import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { test } from "node:test";

import { COMANDO_EMPAREJAR, COMANDO_INSTALAR } from "../bienvenida";

test("el comando de instalar es el de INSTALL.md (o el README del repo público), no uno inventado", () => {
  // INSTALL.md se queda en la instancia del autor; el repo público lo trae en su README.
  const instalar = new URL("../../../../INSTALL.md", import.meta.url);
  const install = readFileSync(existsSync(instalar) ? instalar : new URL("../../../../README.md", import.meta.url), "utf8");
  assert.ok(install.includes(COMANDO_INSTALAR), COMANDO_INSTALAR);
});

test("el comando de sacar otro QR existe en el setup del servidor", () => {
  const setup = readFileSync(new URL("../../../../lasecre/setup.py", import.meta.url), "utf8");
  const paso = COMANDO_EMPAREJAR.replace("secre setup ", "");
  assert.ok(setup.includes(`"${paso}"`), COMANDO_EMPAREJAR);
});
