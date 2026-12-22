import assert from "node:assert/strict";
import { test } from "node:test";

import { analizar, analizarVivo, enlacesDe, recortar, textoParaCopiar, textoPlano, vacioVivo, type Bloque, type Trozo } from "../markdown";

const trozos = (b: Bloque | undefined) => (!b || b.k === "codigo" ? [] : b.trozos);
const plano = (ts: readonly Trozo[]) => ts.map((x) => x.t).join("");

test("markdown: un texto sin marcas es un párrafo tal cual", () => {
  const bs = analizar("Hola, Marta. Mañana tienes clase.");
  assert.equal(bs.length, 1);
  assert.equal(bs[0]?.k, "parrafo");
  assert.deepEqual(trozos(bs[0]), [{ t: "Hola, Marta. Mañana tienes clase.", desde: 0 }]);
});

test("markdown: negrita, cursiva y código pierden las marcas", () => {
  const [b] = analizar("**No te queda nada.** Es *casi* seguro: mira `secre estado`.");
  const ts = trozos(b);
  assert.equal(plano(ts), "No te queda nada. Es casi seguro: mira secre estado.");
  assert.deepEqual(ts[0], { t: "No te queda nada.", desde: 2, negrita: true });
  assert.ok(ts.some((x) => x.t === "casi" && x.cursiva));
  assert.ok(ts.some((x) => x.t === "secre estado" && x.codigo));
});

test("markdown: [texto](url) es un enlace con su texto", () => {
  const fuente = "Arrancado [Umbral del 80 %](https://app.t3.codes/threads/52179cea/mcp%3A16) con Opus.";
  const ts = trozos(analizar(fuente)[0]);
  assert.equal(plano(ts), "Arrancado Umbral del 80 % con Opus.");
  const e = ts.find((x) => x.url);
  assert.deepEqual(e, { t: "Umbral del 80 %", desde: fuente.indexOf("Umbral"), url: "https://app.t3.codes/threads/52179cea/mcp%3A16" });
});

test("markdown: un enlace con paréntesis en la URL (Wikipedia) no se corta", () => {
  const ts = trozos(analizar("Mira [Mercurio](https://es.wikipedia.org/wiki/Mercurio_(planeta)).")[0]);
  assert.equal(ts.find((x) => x.url)?.url, "https://es.wikipedia.org/wiki/Mercurio_(planeta)");
  assert.equal(plano(ts), "Mira Mercurio.");
});

test("markdown: negrita dentro del texto de un enlace", () => {
  const ts = trozos(analizar("[**Registro** a las 17:00](https://bitsxlamarato.fib.upc.edu/)")[0]);
  assert.deepEqual(ts, [
    { t: "Registro", desde: 3, negrita: true, url: "https://bitsxlamarato.fib.upc.edu/" },
    { t: " a las 17:00", desde: 13, url: "https://bitsxlamarato.fib.upc.edu/" },
  ]);
});

test("markdown: las URL sueltas se pueden tocar y la puntuación final no entra", () => {
  const ts = trozos(analizar("Está en https://raco.fib.upc.edu/horari.jsp. Y (https://x.com/a) también.")[0]);
  const urls = ts.filter((x) => x.url).map((x) => x.url);
  assert.deepEqual(urls, ["https://raco.fib.upc.edu/horari.jsp", "https://x.com/a"]);
  assert.equal(plano(ts), "Está en https://raco.fib.upc.edu/horari.jsp. Y (https://x.com/a) también.");
});

test("markdown: una URL pegada a una palabra no se convierte en enlace a medias", () => {
  const ts = trozos(analizar("abchttps://x.com")[0]);
  assert.ok(ts.every((x) => !x.url));
});

test("markdown: listas con guion, asterisco, punto y número", () => {
  const bs = analizar("Esto:\n- uno\n* dos\n• tres\n1. cuatro\n2) cinco");
  assert.deepEqual(
    bs.map((b) => (b.k === "item" ? `${b.marca} ${plano(b.trozos)}` : b.k)),
    ["parrafo", "• uno", "• dos", "• tres", "1. cuatro", "2. cinco"],
  );
  assert.ok(bs.slice(1).every((b) => b.junto), "los puntos van juntos, sin hueco");
});

test("markdown: una lista sangrada se queda plana", () => {
  const bs = analizar("- uno\n  - dentro");
  assert.deepEqual(bs.map((b) => (b.k === "item" ? plano(b.trozos) : "")), ["uno", "dentro"]);
});

test("markdown: párrafos separados por línea en blanco; un salto simple se respeta", () => {
  const bs = analizar("Uno\nsigue\n\nDos");
  assert.equal(bs.length, 2);
  assert.equal(plano(trozos(bs[0])), "Uno\nsigue");
  assert.equal(bs[1]?.junto, false);
});

test("markdown: los títulos se ven en negrita, sin almohadillas", () => {
  const [b] = analizar("## Para hoy");
  assert.equal(b?.k, "titulo");
  assert.deepEqual(trozos(b), [{ t: "Para hoy", desde: 3, negrita: true }]);
});

test("markdown: bloque de código con vallas", () => {
  const bs = analizar("Lanza:\n```bash\nsecre estado\n```\nY ya.");
  assert.deepEqual(bs.map((b) => b.k), ["parrafo", "codigo", "parrafo"]);
  const c = bs[1];
  assert.equal(c?.k === "codigo" && c.t, "secre estado");
});

test("markdown: sin HTML ni imágenes remotas", () => {
  const ts = trozos(analizar('Hola <b>x</b> ![foto](https://mal.example/a.png) <img src="x">')[0]);
  assert.equal(plano(ts), 'Hola <b>x</b> foto <img src="x">');
  assert.ok(ts.every((x) => !x.url), "la imagen no se carga ni se toca");
});

test("markdown: marcas sueltas se quedan como texto", () => {
  assert.equal(textoPlano(analizar("5 * 3 = 15 y 2*4")), "5 * 3 = 15 y 2*4");
  assert.equal(textoPlano(analizar("[corchete] suelto y `sin cerrar")), "[corchete] suelto y `sin cerrar");
});

test("markdown: mientras se escribe, una negrita o un enlace sin cerrar no enseñan marcas", () => {
  assert.equal(textoPlano(analizar("**Hoy no hay")), "Hoy no hay");
  const ts = trozos(analizar("Mira [Registro a las 17:00](https://bitsx")[0]);
  assert.equal(plano(ts), "Mira Registro a las 17:00");
  assert.ok(ts.every((x) => !x.url), "sin URL completa no se puede tocar");
});

test("markdown: cada trozo apunta a su sitio en el texto original", () => {
  const fuente = "• Aina Hack, según [Eurecat](https://e.org/x).\n• **Lab 9**, el domingo.";
  for (const b of analizar(fuente))
    for (const x of trozos(b)) if (!x.url || x.url !== x.t) assert.equal(fuente.slice(x.desde, x.desde + x.t.length), x.t);
});

test("recortar: enseña solo lo revelado y aclara lo recién llegado", () => {
  const fuente = "**Hola** Marta\n- uno\n- dos";
  const bs = analizar(fuente);
  const corte = fuente.indexOf("uno") + 2; // «un»
  const r = recortar(bs, corte, fuente.indexOf("Marta"));
  assert.equal(r.length, 2, "el segundo punto aún no ha llegado");
  assert.deepEqual(
    r.flatMap((b) => trozos(b).map((x) => [x.t, !!x.tenue])),
    [["Hola", false], [" ", false], ["Marta", true], ["un", true]],
  );
});

test("recortar: con todo revelado no cambia nada", () => {
  const bs = analizar("Uno [dos](https://a.b) tres");
  assert.deepEqual(recortar(bs, 1e9, 1e9), bs);
});

test("markdown: copiar una burbuja conserva la URL de cada enlace y los párrafos", () => {
  const fuente = "Mira [la **web**](https://e.org/x) y https://f.org.\nSigue.\n\nOtro párrafo\n- a\n- b\n\n```\nx = 1\n```";
  assert.equal(
    textoParaCopiar(analizar(fuente)),
    "Mira la web (https://e.org/x) y https://f.org.\nSigue.\n\nOtro párrafo\n• a\n• b\n\nx = 1",
  );
});

test("markdown: copiar un enlace cuyo texto ya es la URL no la repite", () => {
  assert.equal(textoParaCopiar(analizar("[https://e.org](https://e.org)")), "https://e.org");
});

test("markdown: los enlaces de una burbuja, una vez cada uno, para VoiceOver", () => {
  assert.deepEqual(enlacesDe(analizar("Mira [la **web**](https://e.org/x), https://f.org y otra vez [aquí](https://e.org/x).\n- [Doc](https://g.org)")), [
    { texto: "la web", url: "https://e.org/x" },
    { texto: "https://f.org", url: "https://f.org" },
    { texto: "Doc", url: "https://g.org" },
  ]);
  assert.deepEqual(enlacesDe(analizar("Sin enlaces y `codigo`")), []);
});

test("markdown: enlacesDe deja fuera lo que no se puede abrir (javascript:, file://)", () => {
  const urls = enlacesDe(analizar("[a](javascript:alert(1)) [b](file:///etc/passwd) [c](https://example.com)")).map((e) => e.url);
  assert.deepEqual(urls, ["https://example.com"]);
});

test("analizarVivo: parsear solo lo que crece da los mismos bloques que el texto entero", () => {
  const textos = [
    "Hola **mundo**.\n\nSegundo párrafo con [enlace](https://x.es).\n\n- uno\n- dos\n\n```\ncodigo\n\nmás\n```\n\nFin *ya*.\nOtra línea\n\n## Título\n\n1. a\n2. b",
    "Uno\n\n\n\nDos\n---\nTres\n\n```js\nabierto\n\nsigue",
    "Te dejo el texto:\n\n> Hola, Ana:\n>\n> Dos líneas\n> seguidas.\n>\n> - uno\n\nFin.",
    "Solo una línea larga sin saltos que va creciendo poco a poco",
  ];
  for (const t of textos) {
    let cache = vacioVivo();
    for (let n = 1; n <= t.length; n += 3) {
      const parte = t.slice(0, n);
      cache = analizarVivo(cache, parte);
      assert.deepEqual(cache.bloques, analizar(parte), `distinto con ${JSON.stringify(parte)}`);
    }
    cache = analizarVivo(cache, t);
    assert.deepEqual(cache.bloques, analizar(t));
    // si el texto se reescribe (no empieza por lo de antes), vuelve a empezar
    cache = analizarVivo(cache, "Otra cosa");
    assert.deepEqual(cache.bloques, analizar("Otra cosa"));
  }
});

test("markdown: una cita con «>» no enseña los «>» y cada trozo sigue donde estaba", () => {
  const fuente = "Te dejo el texto:\n> Hola, **Ana**:\n>\n> Dos líneas\n> seguidas.\nFin.";
  const bloques = analizar(fuente);
  assert.deepEqual(
    bloques.map((b) => [b.k === "codigo" ? b.t : b.trozos.map((x) => x.t).join(""), !!b.cita, b.junto]),
    [["Te dejo el texto:", false, false], ["Hola, Ana:", true, false], ["Dos líneas\nseguidas.", true, false], ["Fin.", false, false]],
  );
  for (const b of bloques) if (b.k !== "codigo") for (const x of b.trozos) if (x.t !== "\n" && !x.t.includes("\n")) assert.equal(fuente.slice(x.desde, x.desde + x.t.length), x.t);
});
