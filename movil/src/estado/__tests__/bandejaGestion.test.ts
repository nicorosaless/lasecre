/** P2 (2026-12-11): gestionar cada aviso y cada plazo sin entrar; lo decide la caja. */
import assert from "node:assert/strict";
import { test } from "node:test";

import { NoAutorizado, Servidor, SinRed } from "../../api/errores";
import type { AvisoApi, PlazoApi } from "../../api/tipos";
import {
  accionesAviso,
  accionesPlazo,
  caeALaRutaVieja,
  CONFIG_POR_DEFECTO,
  enlaceWebFuente,
  enlacesFuente,
  etiquetaAccion,
  filtrarBandeja,
  filtrosParaGuardar,
  filtrosVisibles,
  leerConfigFiltros,
  migrarFiltros,
  plazoParaRecrear,
  principalAviso,
  textoHecho,
} from "../bandeja";

let n = 0;
const aviso = (o: Partial<AvisoApi>): AvisoApi =>
  ({
    id: `id${String(n++).padStart(6, "0")}`,
    grupo: "correo",
    titulo: "Responde a Ana",
    resumen: "",
    detalle: "",
    urgencia: "normal",
    resuelto: false,
    veces: 1,
    primera: "2026-12-10T09:00:00+00:00",
    ultima: "2026-12-10T10:00:00+00:00",
    fuente: null,
    secre: "",
    respuestas: [],
    ...o,
  }) as AvisoApi;

const GMAIL = {
  nombre: "Gmail",
  url: "https://mail.google.com/mail/u/marta@example.com/#inbox/1a262a9287012db3",
  app: "googlegmail:///cv=1a262a9287012db3",
  web_movil: "https://mail.google.com/mail/u/marta@example.com/mu/mp/#cv/All%20Mail/1a262a9287012db3",
};

test("accionesAviso: manda la caja; sin ella (enlace viejo), se deduce del cierre", () => {
  assert.deepEqual(accionesAviso(aviso({ acciones: ["archivar", "silenciar"] })), ["archivar", "silenciar"]);
  assert.deepEqual(accionesAviso(aviso({ cierre: "solo" })), ["archivar", "silenciar"]);
  assert.deepEqual(accionesAviso(aviso({ cierre: "tu" })), ["hecho", "silenciar"]);
  assert.deepEqual(accionesAviso(aviso({ cierre: "tu", fuente: GMAIL })), ["hecho", "silenciar", "abrir"]);
  assert.deepEqual(accionesAviso(aviso({ resuelto: true, fuente: GMAIL })), ["abrir"]);
  assert.deepEqual(accionesAviso(aviso({ acciones: ["borrar", "hecho"] as never })), ["hecho"], "lo desconocido no se pinta");
});

test("principalAviso: lo del deslizar es hecho o archivar; lo informativo no lleva «Hecho»", () => {
  assert.equal(principalAviso(aviso({ acciones: ["hecho", "silenciar"] })), "hecho");
  assert.equal(principalAviso(aviso({ acciones: ["archivar", "silenciar", "abrir"] })), "archivar");
  assert.equal(principalAviso(aviso({ acciones: ["abrir"] })), null);
});

test("etiquetas y textos del deshacer en frases claras", () => {
  assert.equal(etiquetaAccion("hecho", aviso({})), "Marcar como hecho");
  assert.equal(etiquetaAccion("archivar", aviso({})), "Archivar");
  assert.equal(etiquetaAccion("silenciar", aviso({ grupo_nombre: "Correo" })), "No avisar de cosas así");
  assert.equal(etiquetaAccion("abrir", aviso({ fuente: GMAIL })), "Abrir en Gmail");
  assert.equal(etiquetaAccion("responder", aviso({})), "Responder");
  assert.equal(textoHecho("hecho"), "Marcado como hecho");
  assert.equal(textoHecho("archivar"), "Archivado");
  assert.equal(textoHecho("silenciar"), "No te avisaré de cosas así");
});

test("enlacesFuente: Apple Mail si se sabe el mensaje, luego la app de Gmail, luego la web móvil; nunca #inbox", () => {
  assert.deepEqual(enlacesFuente(GMAIL), [GMAIL.app, GMAIL.web_movil]);
  const mail = "message://%3Cabc@mail.gmail.com%3E";
  assert.deepEqual(enlacesFuente({ ...GMAIL, mail }), [mail, GMAIL.app, GMAIL.web_movil]);
  assert.deepEqual(enlacesFuente({ ...GMAIL, mail: "javascript:x" }), [GMAIL.app, GMAIL.web_movil], "un mail raro no entra");
  assert.deepEqual(enlacesFuente({ nombre: "GitHub", url: "https://github.com/x/y/actions", app: "" }), ["https://github.com/x/y/actions"]);
  assert.deepEqual(enlacesFuente(null), []);
  assert.deepEqual(enlacesFuente({ url: "javascript:alert(1)" }), []);
});

test("enlaceWebFuente: la web del correo como segunda vía, solo si también hay app", () => {
  assert.equal(enlaceWebFuente(GMAIL), GMAIL.web_movil);
  assert.equal(enlaceWebFuente({ ...GMAIL, web_movil: undefined }), GMAIL.url);
  assert.equal(enlaceWebFuente({ nombre: "GitHub", url: "https://github.com/x/y/actions", app: "" }), null, "sin app, «Abrir» ya es la web");
  assert.equal(enlaceWebFuente(null), null);
});

test("filtros de la caja: personalizados como chips y migración la primera vez", () => {
  const conPropio = leerConfigFiltros(
    JSON.stringify({ orden: ["f_0a0b0c", "correo"], ocultos: [], personalizados: [{ id: "f_0a0b0c", nombre: "UPC", remitente: "upc.edu" }] }),
  );
  assert.equal(conPropio.orden[0], "f_0a0b0c");
  const avisos = [aviso({ de: "Ana <ana@upc.edu>" }), aviso({ de: "Banco <no@banco.es>" })];
  assert.equal(filtrarBandeja(avisos, "f_0a0b0c", conPropio).length, 1);
  const chips = filtrosVisibles(conPropio, avisos);
  assert.deepEqual(
    chips.slice(0, 2).map((c) => c.etiqueta),
    ["Todo", "UPC"],
  );
  // Lo que había en el teléfono sube la primera vez; después manda la caja.
  const local = JSON.stringify({ orden: ["correo", "para_ti"], ocultos: [] });
  assert.deepEqual(migrarFiltros(local, { ...CONFIG_POR_DEFECTO, guardado: false }), { subir: true, config: leerConfigFiltros(local) });
  assert.deepEqual(migrarFiltros(local, { ...conPropio, guardado: true }), { subir: false, config: conPropio });
  assert.deepEqual(migrarFiltros(null, { ...CONFIG_POR_DEFECTO, guardado: false }), { subir: false, config: CONFIG_POR_DEFECTO });
});

test("accionesPlazo: los manuales se editan y se borran; los demás solo se ocultan", () => {
  const base = { id: "raco:lab12", origen: "raco", titulo: "Lab 12", asignatura: "", fecha: null, fuente: "", estado_entrega: "pendiente", plazo_confirmado: false, url: "" } as PlazoApi;
  assert.deepEqual(accionesPlazo({ ...base, acciones: ["abrir", "ocultar"] }), ["abrir", "ocultar"]);
  assert.deepEqual(accionesPlazo({ ...base, url: "https://raco.fib.upc.edu/x" }), ["abrir"], "enlace viejo: solo abrir");
  assert.deepEqual(accionesPlazo({ ...base, id: "manual:m_00000000", acciones: ["editar", "borrar"] }), ["editar", "borrar"]);
});

test("filtrosParaGuardar: el orden y lo oculto son de la app; los filtros propios, de lo último de la caja", () => {
  const nuevo = { id: "f_0c0c0c", nombre: "LinkedIn", remitente: "linkedin.com" };
  const enApp = { orden: ["correo", "para_ti"], ocultos: ["urgente"] } as typeof CONFIG_POR_DEFECTO;
  const caja = { orden: ["para_ti", "f_0c0c0c"], ocultos: [], personalizados: [nuevo], guardado: true };
  assert.deepEqual(filtrosParaGuardar(enApp, caja), { orden: ["correo", "para_ti"], ocultos: ["urgente"], personalizados: [nuevo] });
  assert.deepEqual(filtrosParaGuardar(enApp, { orden: [], ocultos: [] }), { orden: ["correo", "para_ti"], ocultos: ["urgente"], personalizados: [] });
});

test("plazoParaRecrear: deshacer un borrado lo apunta igual, con su nota, su enlace y su tipo", () => {
  const borrado = {
    id: "manual:m_0a0b0c0d", origen: "manual", titulo: "Pagar la matrícula", asignatura: "", fecha: "2026-12-20", fuente: "Tú, desde la app",
    estado_entrega: "pendiente", plazo_confirmado: true, url: "https://example.com/pago", categoria: "otros", tipo: "entrega", nota: "Con la tarjeta",
  } as PlazoApi;
  assert.deepEqual(plazoParaRecrear(borrado), {
    titulo: "Pagar la matrícula", fecha: "2026-12-20", fuente: "Tú, desde la app", plazo_confirmado: true, categoria: "otros",
    nota: "Con la tarjeta", url: "https://example.com/pago", tipo: "entrega",
  });
  const pelado = plazoParaRecrear({ ...borrado, url: "", nota: "", tipo: undefined, categoria: undefined, fuente: "" });
  assert.deepEqual(pelado, { titulo: "Pagar la matrícula", fecha: "2026-12-20", fuente: "Tú, desde la app", plazo_confirmado: true, categoria: "tareas" });
});

test("caeALaRutaVieja: solo un 404 (un enlace sin «/accion») va por la respuesta de siempre", () => {
  assert.equal(caeALaRutaVieja(new Servidor(404, "")), true);
  assert.equal(caeALaRutaVieja(new Servidor(409, "«hecho» no cabe en este aviso")), false);
  assert.equal(caeALaRutaVieja(new Servidor(500, "")), false);
  assert.equal(caeALaRutaVieja(new SinRed()), false);
  assert.equal(caeALaRutaVieja(new NoAutorizado(401)), false);
});
