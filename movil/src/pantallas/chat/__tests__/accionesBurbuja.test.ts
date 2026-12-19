import assert from "node:assert/strict";
import { test } from "node:test";

import { contenidoBurbuja, itemsBurbuja, pistaBurbuja } from "../accionesBurbuja";

test("lo del usuario se copia tal cual, sin pasar por el Markdown", () => {
  assert.equal(contenidoBurbuja("---", false).copiar, "---");
  assert.equal(contenidoBurbuja("a *b* c", false).copiar, "a *b* c");
  assert.deepEqual(contenidoBurbuja("mira [esto](https://example.com)", false).enlaces, []);
});

test("lo de la secre sí se copia sin marcas y con sus enlaces", () => {
  const c = contenidoBurbuja("a **b** [web](https://example.com)", true);
  assert.equal(c.copiar, "a b web (https://example.com)");
  assert.deepEqual(c.enlaces, [{ texto: "web", url: "https://example.com" }]);
});

test("una respuesta solo con adjuntos tiene menú: sin Copiar ni Seleccionar, con «Esto falló»", () => {
  assert.deepEqual(itemsBurbuja({ hayTexto: false, conFallo: true, marcable: true }).map((x) => x.label), ["Esto falló"]);
  assert.deepEqual(itemsBurbuja({ hayTexto: true, conFallo: true, marcable: false }).map((x) => [x.label, !!x.desactivado]), [
    ["Copiar", false],
    ["Seleccionar texto", false],
    ["Ya está apuntado", true],
  ]);
  assert.deepEqual(itemsBurbuja({ hayTexto: true, conFallo: false, marcable: false }).map((x) => x.label), ["Copiar", "Seleccionar texto"]);
});

test("la pista de VoiceOver solo dice «marcar» donde se puede", () => {
  assert.equal(pistaBurbuja({ hayTexto: true, marcable: false }), "Mantén pulsado para copiar");
  assert.equal(pistaBurbuja({ hayTexto: true, marcable: true }), "Mantén pulsado para copiar o marcar como fallo");
  assert.equal(pistaBurbuja({ hayTexto: false, marcable: true }), "Mantén pulsado para marcar como fallo");
  assert.equal(pistaBurbuja({ hayTexto: false, marcable: false }), undefined);
});
