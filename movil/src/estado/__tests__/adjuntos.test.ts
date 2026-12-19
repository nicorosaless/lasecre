import assert from "node:assert/strict";
import { test } from "node:test";

import {
  adjuntosDeRegistro,
  bytesDeDataUri,
  claseDeAdjunto,
  FICHA_CLASE,
  lineaFicha,
  MAX_ADJUNTOS,
  mensajeDeFalloSubida,
  nombreConExtension,
  nombreCorto,
  nombrePorDefecto,
  puedeReintentar,
  reducirAdjuntos,
  resumenEnvio,
  siguienteASubir,
  tamano,
  TEXTO_ADJUNTOS,
  TOPE_BYTES,
  type AccionAdjuntos,
  type AdjuntoLocal,
  type Elegido,
} from "../adjuntos";

const pdf: Elegido = { nombre: "Práctica 3.pdf", tipo: "application/pdf", bytes: 1200, uri: "file:///p.pdf" };
const foto: Elegido = { nombre: "IMG_1.jpg", tipo: "image/jpeg", bytes: 3000, uri: "file:///f.jpg" };
const correr = (acciones: AccionAdjuntos[], desde: AdjuntoLocal[] = []) => acciones.reduce(reducirAdjuntos, desde);

test("adjuntos: al elegir entran subiendo, en orden, y se suben de uno en uno", () => {
  const l = correr([{ tipo: "anadir", elegidos: [pdf, foto], claves: ["a", "b"] }]);
  assert.deepEqual(l.map((x) => [x.clave, x.st]), [["a", "subiendo"], ["b", "subiendo"]]);
  assert.equal(siguienteASubir(l, null)?.clave, "a");
  assert.equal(siguienteASubir(l, "a"), null, "uno en curso: el resto espera");
  const l2 = correr([{ tipo: "subido", clave: "a", ficha: { id: "ID-A", nombre: "Práctica 3.pdf", tipo: "application/pdf", bytes: 1200 } }], l);
  assert.equal(siguienteASubir(l2, "a")?.clave, "b", "el de antes ya acabó");
});

test("adjuntos: listo con el id de la caja; enviar espera a que estén todos", () => {
  let l = correr([{ tipo: "anadir", elegidos: [pdf, foto], claves: ["a", "b"] }]);
  assert.deepEqual(resumenEnvio(l), { puede: false, soloAdjuntos: false, subiendo: 2, errores: 0, listos: [] });
  l = correr([{ tipo: "subido", clave: "a", ficha: { id: "ID-A", nombre: "x", tipo: "application/pdf", bytes: 1300 } }], l);
  assert.equal(resumenEnvio(l).puede, false);
  l = correr([{ tipo: "subido", clave: "b", ficha: { id: "ID-B", nombre: "y", tipo: "image/jpeg", bytes: 3000 } }], l);
  const r = resumenEnvio(l);
  assert.equal(r.puede, true);
  assert.equal(r.soloAdjuntos, true, "se puede mandar sin texto");
  assert.deepEqual(r.listos, [
    { id: "ID-A", nombre: "Práctica 3.pdf", tipo: "application/pdf", bytes: 1300, uri: "file:///p.pdf" },
    { id: "ID-B", nombre: "IMG_1.jpg", tipo: "image/jpeg", bytes: 3000, uri: "file:///f.jpg" },
  ]);
  assert.deepEqual(correr([{ tipo: "vaciar" }], l), []);
});

test("adjuntos: sin ninguno se envía texto como siempre", () => {
  assert.deepEqual(resumenEnvio([]), { puede: true, soloAdjuntos: false, subiendo: 0, errores: 0, listos: [] });
});

test("adjuntos: error con mensaje, reintentar vuelve a subir y quitar lo saca", () => {
  let l = correr([{ tipo: "anadir", elegidos: [pdf], claves: ["a"] }, { tipo: "fallo", clave: "a", mensaje: TEXTO_ADJUNTOS.sinRed }]);
  assert.equal(l[0]?.st, "error");
  assert.equal(l[0]?.error, "Sin conexión con tu máquina");
  assert.equal(resumenEnvio(l).puede, false, "un error bloquea el envío hasta reintentar o quitar");
  assert.equal(siguienteASubir(l, null), null);
  l = correr([{ tipo: "reintentar", clave: "a" }], l);
  assert.equal(l[0]?.st, "subiendo");
  assert.equal(l[0]?.error, undefined);
  assert.equal(siguienteASubir(l, null)?.clave, "a");
  assert.deepEqual(correr([{ tipo: "quitar", clave: "a" }], l), []);
});

test("adjuntos: lo que acaba después de quitarlo no vuelve; un subido tardío no pisa un error", () => {
  const l = correr([{ tipo: "anadir", elegidos: [pdf], claves: ["a"] }, { tipo: "quitar", clave: "a" }]);
  assert.deepEqual(correr([{ tipo: "subido", clave: "a", ficha: { id: "X", nombre: "x", tipo: "", bytes: 1 } }], l), []);
  const e = correr([{ tipo: "anadir", elegidos: [pdf], claves: ["a"] }, { tipo: "fallo", clave: "a", mensaje: "x" }]);
  assert.equal(correr([{ tipo: "subido", clave: "a", ficha: { id: "X", nombre: "x", tipo: "", bytes: 1 } }], e)[0]?.st, "error");
});

test("adjuntos: más de 25 MB no se sube y no se puede reintentar", () => {
  const l = correr([{ tipo: "anadir", elegidos: [{ ...pdf, bytes: TOPE_BYTES + 1 }], claves: ["a"] }]);
  assert.equal(l[0]?.st, "error");
  assert.equal(l[0]?.error, "Pasa de 25 MB");
  assert.equal(puedeReintentar(l[0]!), false);
  assert.equal(correr([{ tipo: "reintentar", clave: "a" }], l)[0]?.st, "error");
  assert.equal(siguienteASubir(l, null), null);
});

test("adjuntos: como mucho 10 por mensaje", () => {
  const muchos = Array.from({ length: 12 }, (_, i) => ({ ...pdf, nombre: `${i}.pdf` }));
  const l = correr([{ tipo: "anadir", elegidos: muchos, claves: muchos.map((_, i) => `k${i}`) }]);
  assert.equal(l.length, MAX_ADJUNTOS);
  assert.equal(correr([{ tipo: "anadir", elegidos: [pdf], claves: ["z"] }], l), l);
});

test("adjuntos: fallo de subida en palabras", () => {
  assert.equal(mensajeDeFalloSubida(413), "Pasa de 25 MB");
  assert.equal(mensajeDeFalloSubida(0), "Sin conexión con tu máquina");
  assert.equal(mensajeDeFalloSubida(500), "No se pudo subir");
});

test("tipo → clase, icono y etiqueta", () => {
  assert.equal(claseDeAdjunto("image/heic"), "imagen");
  assert.equal(claseDeAdjunto("application/pdf"), "pdf");
  assert.equal(claseDeAdjunto("audio/m4a"), "audio");
  assert.equal(claseDeAdjunto("video/quicktime"), "video");
  assert.equal(claseDeAdjunto("application/vnd.openxmlformats-officedocument.wordprocessingml.document"), "documento");
  assert.equal(claseDeAdjunto("text/plain; charset=utf-8"), "documento");
  assert.equal(claseDeAdjunto("application/octet-stream", "apuntes.PDF"), "pdf", "sin tipo útil, por la extensión");
  assert.equal(claseDeAdjunto("", "nota.m4a"), "audio");
  assert.equal(claseDeAdjunto("application/zip", "lab.zip"), "otro");
  assert.equal(claseDeAdjunto("", "sin-extension"), "otro");
  assert.deepEqual(FICHA_CLASE.pdf, { icono: "pdf", etiqueta: "PDF" });
  assert.deepEqual(FICHA_CLASE.otro, { icono: "file", etiqueta: "Archivo" });
  assert.equal(lineaFicha({ tipo: "application/pdf", nombre: "a.pdf", bytes: 1_258_291 }), "PDF · 1,2 MB");
  assert.equal(lineaFicha({ tipo: "", nombre: "a.bin", bytes: null }), "Archivo");
});

test("tamaño en español", () => {
  assert.equal(tamano(500), "500 B");
  assert.equal(tamano(340 * 1024), "340 KB");
  assert.equal(tamano(100), "100 B");
  assert.equal(tamano(1536 * 1024), "1,5 MB");
  assert.equal(tamano(24 * 1024 * 1024), "24 MB");
  assert.equal(tamano(null), "");
});

test("nombre corto: por el medio y con su extensión", () => {
  assert.equal(nombreCorto("Práctica 3.pdf"), "Práctica 3.pdf");
  const c = nombreCorto("Enunciado de la práctica final de APRNS 2026.pdf", 22);
  assert.ok(c.length <= 22, c);
  assert.ok(c.endsWith(".pdf"));
  assert.ok(c.startsWith("Enunciado"));
  assert.ok(c.includes("…"));
});

test("adjuntos del historial: solo lo que tiene id", () => {
  assert.deepEqual(adjuntosDeRegistro([{ id: "a", nombre: "x.pdf", tipo: "application/pdf", bytes: 3 }, { nombre: "sin id" }, null, "x"]), [
    { id: "a", nombre: "x.pdf", tipo: "application/pdf", bytes: 3 },
  ]);
  assert.deepEqual(adjuntosDeRegistro(undefined), []);
  assert.deepEqual(adjuntosDeRegistro([{ id: "b" }]), [{ id: "b", nombre: "Adjunto", tipo: "", bytes: 0 }]);
});

test("nombre por defecto y bytes de una imagen pegada", () => {
  assert.equal(nombrePorDefecto("Foto", new Date(2026, 11, 10, 8, 5)), "Foto 08.05.jpg");
  assert.equal(bytesDeDataUri("data:image/png;base64,AAAA"), 3);
  assert.equal(bytesDeDataUri("data:image/png;base64,AAA="), 2);
  assert.equal(bytesDeDataUri("file:///x.png"), null);
});

test("nombre con la extensión de lo que llega: HEIC convertido a JPEG", () => {
  assert.equal(nombreConExtension("IMG_0042.HEIC", "file:///c/ImagePicker/ABC.jpg"), "IMG_0042.jpg");
  assert.equal(nombreConExtension("IMG_0042.JPG", "file:///c/ABC.jpeg"), "IMG_0042.JPG");
  assert.equal(nombreConExtension("Foto 08.05.jpg", "file:///c/ABC.jpg"), "Foto 08.05.jpg");
  assert.equal(nombreConExtension("sin", "file:///c/ABC.png"), "sin.png");
  assert.equal(nombreConExtension("x.pdf", "file:///c/sin-ext"), "x.pdf");
});
