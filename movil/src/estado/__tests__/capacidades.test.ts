import assert from "node:assert/strict";
import { test } from "node:test";

import { capacidadesUI, conexionesPorArreglar, pestanasVisibles, vozDisponible } from "../capacidades";
import type { ConexionApi } from "../../api/tipos";

test("en modo real solo quedan Chat, Bandeja y Plazos", () => {
  assert.deepEqual(pestanasVisibles(false), ["chat", "bandeja", "plazos"]);
});

test("en demo siguen las cinco pestañas", () => {
  assert.deepEqual(pestanasVisibles(true), ["chat", "bandeja", "plazos", "ideas", "espacios"]);
});

test("en modo real no sale nada de maqueta", () => {
  const c = capacidadesUI(false);
  assert.deepEqual(c.pestanas, ["chat", "bandeja", "plazos"]);
  for (const k of ["chatsParalelos", "buscar", "chatNuevo", "llamada", "adjuntar", "dictar", "actividadDemo"] as const) {
    assert.equal(c[k], false, k);
  }
});

test("el navegador de la secre se ve en real y en demo", () => {
  assert.equal(capacidadesUI(false).navegador, true);
  assert.equal(capacidadesUI(true).navegador, true);
});

test("en demo todo sigue como estaba", () => {
  const c = capacidadesUI(true);
  for (const k of ["chatsParalelos", "buscar", "chatNuevo", "llamada", "adjuntar", "dictar", "actividadDemo"] as const) {
    assert.equal(c[k], true, k);
  }
});

const con = (o: Partial<ConexionApi>): ConexionApi => ({ nombre: "x", error: "", ok: true, ...o });

test("el cajón cuenta solo lo que tienes que arreglar tú", () => {
  const lista = [
    con({ nombre: "racó", ok: false, clase_error: "auth_caducada" }),
    con({ nombre: "github", ok: false, clase_error: "falta_permiso" }),
    con({ nombre: "cliproxy", ok: false, clase_error: "nuestro" }),
    con({ nombre: "gmail", ok: false, clase_error: "red" }),
    con({ nombre: "t3", ok: false, clase_error: "limite" }),
    con({ nombre: "otra", ok: false, clase_error: "desconocido" }),
    con({ nombre: "bien", ok: true }),
  ];
  assert.equal(conexionesPorArreglar(lista), 2);
});

test("sin datos o sin la clase del fallo, no se enseña la cuenta", () => {
  assert.equal(conexionesPorArreglar(null), null);
  assert.equal(conexionesPorArreglar([con({ ok: false })]), null);
});

test("todo bien: cero", () => {
  assert.equal(conexionesPorArreglar([con({}), con({ ok: false, clase_error: "nuestro" })]), 0);
});

test("con el enlace de R8, el cajón cuenta solo necesita_accion, y El Racó una vez", () => {
  const lista = [
    con({ nombre: "raco_api", servicio: "raco", ok: false, clase_error: "auth_caducada", necesita_accion: true }),
    con({ nombre: "raco_web", servicio: "raco", ok: false, clase_error: "auth_caducada", necesita_accion: true }),
    con({ nombre: "calendar", servicio: "google_calendar", ok: false, clase_error: "nuestro", necesita_accion: false }),
    con({ nombre: "gmail", servicio: "gmail", ok: false, necesita_accion: true }),
    con({ nombre: "telegram", servicio: "telegram", ok: true, necesita_accion: false }),
  ];
  assert.equal(conexionesPorArreglar(lista), 2);
});

test("el teléfono solo sale si el ordenador anuncia la voz", () => {
  const con = { capacidades: { navegador_en_vivo: false, voz: true } };
  const sin = { capacidades: { navegador_en_vivo: false } };
  assert.equal(vozDisponible({ demo: false, telefono: true, instancia: con }), true);
  assert.equal(vozDisponible({ demo: false, telefono: true, instancia: sin }), false);
  assert.equal(vozDisponible({ demo: false, telefono: true, instancia: null }), false);
  assert.equal(vozDisponible({ demo: false, telefono: false, instancia: con }), false);
  assert.equal(vozDisponible({ demo: true, telefono: false, instancia: null }), true);
});
