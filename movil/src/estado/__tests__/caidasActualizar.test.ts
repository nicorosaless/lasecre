import assert from "node:assert/strict";
import { test } from "node:test";

import { aplicarEvento, avisoCompat, leerActualizacion, lineaVersion, subFilaActualizar, tarjetaActualizacion, textoUltimo } from "../actualizar";
import { leerDormida, leerServicios, resumenServicios, textoDormida, textoReconectado } from "../caidas";

/** Martes 15 de diciembre de 2026, 18:20. */
const AHORA = new Date(2026, 11, 15, 18, 20);
const iso = (d: number, h: number, m = 0) => new Date(2026, 11, d, h, m).toISOString();

/* ---------- §5 caídas ---------- */

test("leerServicios: tolerante; sin `servicios` (ordenador viejo), nada", () => {
  assert.equal(leerServicios({ nombre: "x" }), null);
  assert.equal(leerServicios(null), null);
  const s = leerServicios({ servicios: { secre: { estado: "bien", detalle: "Atenta" }, modelo: { estado: "respaldo", detalle: "Va con el modelo de respaldo", desde: iso(15, 11, 2) }, conexiones: { estado: "raro", caidas: ["correo", 3] }, otro: {} } });
  assert.deepEqual(s, {
    secre: { estado: "bien", detalle: "Atenta", desde: null, caidas: [] },
    modelo: { estado: "respaldo", detalle: "Va con el modelo de respaldo", desde: iso(15, 11, 2), caidas: [] },
    conexiones: { estado: "desconocido", detalle: "", desde: null, caidas: ["correo"] },
  });
  // `respaldo` solo vale en el modelo
  assert.equal(leerServicios({ servicios: { secre: { estado: "respaldo" } } })!.secre!.estado, "mal");
});

test("resumenServicios: lo peor manda; «Reconectar» si algo está mal o no se sabe", () => {
  const bien = resumenServicios(leerServicios({ servicios: { secre: { estado: "bien", detalle: "Atenta" }, modelo: { estado: "bien" }, conexiones: { estado: "bien" } } })!, AHORA);
  assert.equal(bien.tono, "bien");
  assert.equal(bien.titulo, "Todo en marcha");
  assert.equal(bien.reconectable, false);
  assert.deepEqual(bien.filas.map((f) => [f.nombre, f.detalle]), [["La secre", "Atenta"], ["El modelo", "Bien"], ["Las conexiones", "Bien"]]);
  const respaldo = resumenServicios(leerServicios({ servicios: { modelo: { estado: "respaldo", detalle: "Va con el modelo de respaldo", desde: iso(15, 11, 2) } } })!, AHORA);
  assert.equal(respaldo.tono, "aviso");
  assert.equal(respaldo.reconectable, false);
  assert.equal(respaldo.filas[0]!.detalle, "Va con el modelo de respaldo, desde las 11:02");
  const mal = resumenServicios(leerServicios({ servicios: { secre: { estado: "bien" }, conexiones: { estado: "mal", detalle: "El correo no responde", desde: iso(14, 22, 10) } } })!, AHORA);
  assert.equal(mal.tono, "mal");
  assert.equal(mal.reconectable, true);
  assert.equal(mal.filas[1]!.detalle, "El correo no responde, desde ayer a las 22:10");
});

test("dormida: el hueco en que estuvo apagada, con fechas enteras", () => {
  assert.equal(leerDormida({ dormida: null }), null);
  assert.equal(leerDormida({ dormida: { desde: "x", hasta: iso(15, 9) } }), null);
  const d = leerDormida({ dormida: { desde: iso(14, 2, 10), hasta: iso(15, 9, 40) } })!;
  assert.equal(textoDormida(d, AHORA), "Estuvo apagada desde ayer a las 2:10 hasta hoy a las 9:40");
  assert.equal(textoDormida({ desde: iso(12, 2, 0), hasta: iso(12, 8, 0) }, AHORA), "Estuvo apagada desde el sábado 12 de diciembre a las 2:00 hasta el sábado 12 de diciembre a las 8:00");
});

test("textoReconectado: qué hizo y si algo sigue mal", () => {
  const antes = leerServicios({ servicios: { secre: { estado: "mal" } } });
  const bien = leerServicios({ servicios: { secre: { estado: "bien" }, conexiones: { estado: "bien" } } });
  assert.equal(textoReconectado(["secre", "conexiones"], antes, bien), "He reiniciado la secre y vuelve a estar atenta.");
  assert.equal(textoReconectado(["conexiones"], bien, bien), "He vuelto a probar las conexiones; todo responde.");
  assert.equal(textoReconectado(["conexiones"], bien, leerServicios({ servicios: { conexiones: { estado: "mal" } } })), "Sigue sin ir: las conexiones.");
});

/* ---------- §6 actualizar ---------- */

const base = {
  ok: true,
  actual: { version: "0.9.2", canal: "estable", secuencia: 20261216043112 },
  anterior: "0.9.1",
  canal: "estable",
  automatico: true,
  fuente: true,
  fase: "hecho",
  version_en_curso: null,
  disponible: { version: "0.9.3", canal: "estable", publicada: iso(15, 4, 30), comprobado: iso(15, 9, 12) },
  ultimo: { version: "0.9.2", resultado: "hecho", cuando: iso(14, 4, 41), motivo: "", desde: "0.9.1" },
};

test("leerActualizacion: el contrato §6.1; sin versión, nada", () => {
  const a = leerActualizacion(base)!;
  assert.equal(a.version, "0.9.2");
  assert.equal(a.canalInstalado, "estable");
  assert.deepEqual(a.disponible, { version: "0.9.3", publicada: iso(15, 4, 30) });
  assert.equal(a.ultimo!.desde, "0.9.1");
  assert.equal(leerActualizacion({ actual: {} }), null);
  // `{comprobado}` sin versión es «al día»; `null`, que aún no se ha buscado
  assert.equal(leerActualizacion({ ...base, disponible: { comprobado: iso(15, 9) } })!.disponible, null);
  assert.equal(leerActualizacion({ ...base, disponible: null })!.disponible, undefined);
  assert.equal(leerActualizacion({ ...base, app: { api: 1, compatible: false, que_hacer: "actualizar_app" } })!.queHacer, "actualizar_app");
});

test("tarjetaActualizacion: nueva, al día, en marcha, vuelta atrás y sin fuente", () => {
  const a = leerActualizacion(base)!;
  assert.deepEqual(tarjetaActualizacion(a, AHORA), {
    titulo: "Hay una versión nueva: la 0.9.3",
    texto: "Publicada hoy a las 4:30. Me actualizo sola esta noche, o ahora si quieres.",
    tono: "aviso",
    boton: "instalar",
  });
  const alDia = leerActualizacion({ ...base, disponible: { comprobado: iso(15, 9, 12) } })!;
  assert.equal(tarjetaActualizacion(alDia, AHORA).titulo, "Estás al día");
  assert.equal(tarjetaActualizacion(alDia, AHORA).texto, "Lo miré hoy a las 9:12.");
  const probando = leerActualizacion({ ...base, fase: "probando", version_en_curso: "0.9.3" })!;
  assert.equal(tarjetaActualizacion(probando, AHORA).titulo, "Probando la 0.9.3. Si no va bien en 3 minutos, vuelvo sola a la de antes.");
  assert.equal(tarjetaActualizacion(probando, AHORA).boton, null);
  const atras = leerActualizacion({ ...base, fase: "vuelta_atras", disponible: { comprobado: iso(15, 9) }, ultimo: { version: "0.9.3", resultado: "vuelta_atras", cuando: iso(15, 4, 50), motivo: "/salud no responde" } })!;
  assert.equal(tarjetaActualizacion(atras, AHORA).titulo, "La 0.9.3 no fue bien; sigo con la 0.9.2");
  assert.equal(tarjetaActualizacion(atras, AHORA).texto, "Motivo: /salud no responde. No la vuelvo a intentar.");
  assert.equal(tarjetaActualizacion(leerActualizacion({ ...base, fuente: false })!, AHORA).boton, null);
});

test("aplicarEvento: el SSE mueve la fase y, al acabar bien, la versión", () => {
  const a = leerActualizacion(base)!;
  const b = aplicarEvento(a, { fase: "probando", version: "0.9.3" });
  assert.equal(b.fase, "probando");
  assert.equal(b.enCurso, "0.9.3");
  const c = aplicarEvento(b, { fase: "hecho", version: "0.9.3", ultimo: { version: "0.9.3", resultado: "hecho", cuando: iso(15, 18, 30), motivo: "" } });
  assert.equal(c.version, "0.9.3");
  assert.equal(c.disponible, null);
  assert.equal(textoUltimo(c, AHORA), "A la 0.9.3, hoy a las 18:30.");
});

test("lineaVersion, textoUltimo y la fila de Configuración", () => {
  const a = leerActualizacion(base)!;
  assert.equal(lineaVersion(a), "0.9.2 · estable");
  assert.equal(lineaVersion(leerActualizacion({ ...base, actual: { version: "git-3fa2c1", canal: null, secuencia: null } })!), "git-3fa2c1 (instalada desde git)");
  assert.equal(textoUltimo(a, AHORA), "De la 0.9.1 a la 0.9.2, ayer a las 4:41.");
  assert.deepEqual(subFilaActualizar(a), { sub: "0.9.2 · hay una nueva: la 0.9.3", aviso: true });
  assert.deepEqual(subFilaActualizar(null), { sub: "Versión de tu ordenador y canal", aviso: false });
});

test("avisoCompat: los tres avisos de §6.6", () => {
  assert.equal(avisoCompat("actualizar_ordenador").titulo, "Tu ordenador tiene que actualizarse");
  assert.equal(avisoCompat("actualizar_app").boton, "Actualizar ahora");
  assert.equal(avisoCompat("testflight").boton, "Abrir TestFlight");
});

test("resumenServicios: la línea de las conexiones sale de la misma lista que la fila «Conexiones»", () => {
  const sinProbar = leerServicios({ servicios: { secre: { estado: "bien" }, modelo: { estado: "bien" }, conexiones: { estado: "desconocido", detalle: "Sin probar todavía" } } })!;
  const enOrden = resumenServicios(sinProbar, AHORA, 0);
  assert.deepEqual(enOrden.filas.at(-1), { id: "conexiones", nombre: "Las conexiones", tono: "bien", detalle: "Todo en orden" });
  assert.equal(enOrden.titulo, "Todo en marcha");
  assert.equal(enOrden.reconectable, false);
  const una = resumenServicios(sinProbar, AHORA, 1);
  assert.deepEqual(una.filas.at(-1), { id: "conexiones", nombre: "Las conexiones", tono: "aviso", detalle: "1 necesita que hagas algo" });
  // sin la lista, lo que diga el ordenador
  assert.equal(resumenServicios(sinProbar, AHORA, null).filas.at(-1)?.detalle, "Sin probar todavía");
  // una caída de verdad manda
  const mal = leerServicios({ servicios: { conexiones: { estado: "mal", detalle: "El correo no responde" } } })!;
  assert.equal(resumenServicios(mal, AHORA, 0).filas[0]?.tono, "mal");
});
