import assert from "node:assert/strict";
import { test } from "node:test";

import type { MotivoEmparejar } from "../../api/cliente";
import { escribirCodigo, falloEmparejar, leerQr, MEMORIA_QR, REPETIR_AVISO_MS, trasFallo } from "../emparejar";

const qr = (letra: string) => `secre://emparejar?u=https%3A%2F%2Fservidor.ts.net%3A8469&c=${letra.repeat(43)}`;

test("leerQr: el QR del servidor empareja una vez, aunque la cámara lo repita", () => {
  const uno = leerQr(qr("a"), MEMORIA_QR, 1000);
  assert.deepEqual(uno.lectura, { que: "emparejar", oferta: { url: "https://servidor.ts.net:8469", codigo: "a".repeat(43) } });
  assert.deepEqual(leerQr(qr("a"), uno.memoria, 1030).lectura, { que: "nada" });
  // pasado un rato, el mismo código no se vuelve a mandar: se dice por qué
  assert.equal(leerQr(qr("a"), uno.memoria, 1000 + REPETIR_AVISO_MS).lectura.que, "avisar");
  assert.equal(leerQr(qr("b"), uno.memoria, 1040).lectura.que, "emparejar");
});

test("leerQr: un QR ajeno avisa sin repetirse y no impide leer el bueno", () => {
  const uno = leerQr("https://ejemplo.com", MEMORIA_QR, 0);
  assert.equal(uno.lectura.que, "avisar");
  assert.equal(leerQr("https://ejemplo.com", uno.memoria, 100).lectura.que, "nada");
  assert.equal(leerQr("https://ejemplo.com", uno.memoria, REPETIR_AVISO_MS).lectura.que, "avisar");
  assert.equal(leerQr(qr("a"), uno.memoria, 100).lectura.que, "emparejar");
});

test("trasFallo: con Tailscale apagado el mismo QR se puede volver a leer; caducado, no", () => {
  const { memoria } = leerQr(qr("a"), MEMORIA_QR, 0);
  assert.equal(leerQr(qr("a"), trasFallo(memoria, "sin_red"), 100).lectura.que, "emparejar");
  assert.equal(leerQr(qr("a"), trasFallo(memoria, "caducado"), REPETIR_AVISO_MS).lectura.que, "avisar");
});

test("falloEmparejar: cada motivo dice qué hacer", () => {
  const motivos: MotivoEmparejar[] = ["invalido", "codigo", "no_dueno", "caducado", "demasiados", "servidor", "sin_red"];
  for (const m of motivos) {
    const f = falloEmparejar(m);
    assert.ok(f.titulo && f.texto, m);
    // o se reintenta el mismo código o se dice cómo sacar otro
    assert.equal(f.reintentar, !f.comando, m);
  }
  const red = falloEmparejar("sin_red");
  assert.ok(red.tailscale && red.reintentar && /Tailscale/.test(red.texto));
});

test("escribirCodigo: pone el guion y no pasa de ocho", () => {
  assert.equal(escribirCodigo("abc"), "ABC");
  assert.equal(escribirCodigo("abcd efgh9"), "ABCD-EFGH");
});
