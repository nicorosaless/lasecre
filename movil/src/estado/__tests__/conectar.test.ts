import assert from "node:assert/strict";
import { test } from "node:test";

import { Servidor, SinRed } from "../../api/errores";
import { crearServidorDemo } from "../../datos/onboardingDemo";
import { conectarHerramienta, ponerCerebro, type ApiOnboarding, type Entorno, type VueltaWeb } from "../conectar";
import { leerOnboarding, type Onboarding } from "../onboarding";

type Montaje = { conectar: unknown[]; estados: unknown[]; web?: VueltaWeb[]; api?: Partial<ApiOnboarding> };

/** Un servidor de guion: cada llamada gasta la respuesta siguiente; la última se repite. */
function montar(m: Montaje) {
  const hechas: string[] = [];
  const siguiente = <T,>(l: T[]): T => (l.length > 1 ? l.shift()! : l[0]!);
  const api = {
    conectarHerramienta: async (id: string, volver: string) => {
      hechas.push(`conectar ${id} ${volver}`);
      const r = siguiente(m.conectar);
      if (r instanceof Error) throw r;
      return r;
    },
    vueltaHerramienta: async (id: string, url: string) => {
      hechas.push(`vuelta ${id} ${url}`);
      return { ok: true, hecho: true };
    },
    ...m.api,
  } as ApiOnboarding;
  const e: Entorno = {
    api,
    abrirWeb: async (url) => {
      hechas.push(`web ${url}`);
      return siguiente(m.web ?? [{ volvio: true, url: "secre://onboarding" }]);
    },
    refrescar: async () => leerOnboarding(siguiente(m.estados)),
    esperar: async () => {
      hechas.push("esperar");
    },
  };
  return { e, hechas };
}

const conHerramienta = (h: Record<string, unknown>) => ({ v: 2, cerebro: { estado: "encendido", opcion: "claude" }, herramientas: [h] });
const google = (gmail: boolean, calendar: boolean, estado = gmail || calendar ? "encendido" : "conectando") =>
  conHerramienta({ id: "google", nombre: "Google", estado, abre: true, partes: [{ id: "gmail", nombre: "Gmail", ok: gmail }, { id: "googlecalendar", nombre: "Calendar", ok: calendar }] });
const atenea = (estado: string) => conHerramienta({ id: "atenea", nombre: "Atenea", estado, abre: true });
const una = (x: unknown) => (leerOnboarding(x) as Onboarding).herramientas[0]!;
const WEB = { ok: true, tipo: "web", url: "https://permiso.example", vuelta: false };
const veces = (hechas: string[], que: string) => hechas.filter((h) => h.startsWith(que)).length;

test("Google: tras el primer permiso sigue solo con el segundo", async () => {
  const { e, hechas } = montar({ conectar: [WEB], estados: [google(true, false), google(true, true)] });
  assert.deepEqual(await conectarHerramienta("google", una(google(false, false)), e), { fin: "hecho" });
  assert.equal(veces(hechas, "web"), 2);
  assert.equal(hechas[0], "conectar google secre://onboarding");
});

test("Google: el segundo se pide una sola vez, y si lo cierra vale con el primero", async () => {
  const { e, hechas } = montar({ conectar: [WEB], estados: [google(true, false)], web: [{ volvio: true, url: "secre://onboarding" }, { volvio: false }] });
  assert.deepEqual(await conectarHerramienta("google", una(google(false, false)), e), { fin: "hecho" });
  assert.equal(veces(hechas, "conectar"), 2);
});

test("Google: si cierra la primera página, no se le abre otra", async () => {
  const { e, hechas } = montar({ conectar: [WEB], estados: [google(false, false)], web: [{ volvio: false }] });
  assert.deepEqual(await conectarHerramienta("google", una(google(false, false)), e), { fin: "cancelado" });
  assert.equal(veces(hechas, "web"), 1);
});

test("Google: espera a que el servidor vea el permiso antes de pedir el siguiente", async () => {
  const { e, hechas } = montar({ conectar: [WEB], estados: [google(false, false), google(true, false), google(true, true)] });
  assert.deepEqual(await conectarHerramienta("google", una(google(false, false)), e), { fin: "hecho" });
  assert.equal(veces(hechas, "esperar"), 1);
  assert.equal(veces(hechas, "web"), 2);
});

test("con `vuelta`, manda la dirección con la que vuelve; si la cierra, no", async () => {
  const con = { ...WEB, vuelta: true };
  const bien = montar({ conectar: [con], estados: [atenea("encendido")], web: [{ volvio: true, url: "secre://token=abc" }] });
  assert.deepEqual(await conectarHerramienta("atenea", null, bien.e), { fin: "hecho" });
  assert.ok(bien.hechas.includes("vuelta atenea secre://token=abc"));
  const cerrada = montar({ conectar: [con], estados: [atenea("conectando")], web: [{ volvio: false }] });
  assert.deepEqual(await conectarHerramienta("atenea", null, cerrada.e), { fin: "cancelado" });
  assert.equal(veces(cerrada.hechas, "vuelta"), 0);
});

test("la vuelta rechazada cuenta lo que dice el servidor", async () => {
  const { e } = montar({
    conectar: [{ ...WEB, vuelta: true }],
    estados: [atenea("apagado")],
    api: { vueltaHerramienta: async () => Promise.reject(new Servidor(400, "Esa vuelta no es de este servidor")) },
  });
  assert.deepEqual(await conectarHerramienta("atenea", null, e), { fin: "error", texto: "Esa vuelta no es de este servidor" });
});

test("sin clave de Composio, a su hoja; con código, a la suya; sin red, a decirlo", async () => {
  const falta = new Servidor(409, "x", { falta: "composio", url: "https://platform.composio.dev" });
  assert.deepEqual(await conectarHerramienta("google", null, montar({ conectar: [falta], estados: [google(false, false)] }).e), { fin: "composio", url: "https://platform.composio.dev" });
  const codigo = { ok: true, tipo: "codigo", url: "https://github.com/login/device", codigo: "AB12-CD34" };
  assert.deepEqual(await conectarHerramienta("github", null, montar({ conectar: [codigo], estados: [null] }).e), { fin: "codigo", url: codigo.url, codigo: codigo.codigo });
  const red = await conectarHerramienta("google", null, montar({ conectar: [new SinRed()], estados: [null] }).e);
  assert.ok(red.fin === "error" && /Tailscale/.test(red.texto));
});

test("volvió bien y el servidor aún no la ve: se sigue esperando", async () => {
  const { e } = montar({ conectar: [WEB], estados: [atenea("conectando")] });
  assert.deepEqual(await conectarHerramienta("atenea", null, e), { fin: "esperando" });
});

test("ponerCerebro: si se corta la espera pero el modelo quedó puesto, vale", async () => {
  const corte = { ponerCerebro: async () => Promise.reject(new SinRed("x", "tiempo")) };
  const puesto = { v: 2, cerebro: { estado: "encendido", opcion: "claude" } };
  assert.deepEqual(await ponerCerebro({ opcion: "claude", clave: "k" }, montar({ conectar: [], estados: [puesto], api: corte }).e), { fin: "hecho" });
  assert.equal((await ponerCerebro({ opcion: "gemini", clave: "k" }, montar({ conectar: [], estados: [puesto], api: corte }).e)).fin, "error");
  const mala = { ponerCerebro: async () => Promise.reject(new Servidor(400, "Claude no acepta esa clave.")) };
  assert.deepEqual(await ponerCerebro({ opcion: "claude", clave: "k" }, montar({ conectar: [], estados: [puesto], api: mala }).e), { fin: "error", texto: "Claude no acepta esa clave." });
});

test("la demo recorre el onboarding entero, con la hoja de Composio y los dos permisos", async () => {
  const s = crearServidorDemo("inicio");
  const refrescar = async () => leerOnboarding(await s.api.onboarding());
  const e: Entorno = { api: s.api, abrirWeb: s.abrirWeb, refrescar, esperar: async () => {} };
  assert.equal((await refrescar())!.paso, "cerebro");
  assert.equal((await ponerCerebro({ opcion: "chatgpt" }, e)).fin, "codigo");
  s.aceptarCodigo();
  assert.equal((await refrescar())!.paso, "herramientas");
  assert.equal((await conectarHerramienta("google", null, e)).fin, "composio");
  await s.api.guardarComposio("una-clave-de-prueba");
  assert.equal((await conectarHerramienta("google", null, e)).fin, "hecho");
  const o = (await refrescar())!;
  assert.deepEqual([o.paso, o.puedeSeguir, o.herramientas[0]!.partes.every((p) => p.ok)], ["listo", true, true]);
  assert.equal((await conectarHerramienta("atenea", null, e)).fin, "error");
  await s.api.finOnboarding();
});
