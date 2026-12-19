import assert from "node:assert/strict";
import { test } from "node:test";

import type { DispositivoEmparejado } from "../../api/tipos";
import type { MaquinaApi } from "../../api/tipos";
import { encendidoDesde, faseTarjeta, filasDispositivos, seccionesConfig, tarjetaOrdenador, textoLatencia, urlCorta, versionApp } from "../configuracion";

const ids = (s: ReturnType<typeof seccionesConfig>) => s.map((x) => [x.id, x.filas.map((f) => f.id)]);

test("la URL corta es solo la máquina, sin esquema, puerto ni barra", () => {
  assert.equal(urlCorta("https://caja.tail2b4e.ts.net:8469/"), "caja.tail2b4e.ts.net");
  assert.equal(urlCorta("http://100.64.0.26:8085"), "100.64.0.26");
  assert.equal(urlCorta(""), null);
  assert.equal(urlCorta(undefined), null);
});

test("las secciones y filas, en modo real", () => {
  assert.deepEqual(ids(seccionesConfig({ demo: false, porArreglar: 0, versionApp: "0.1.0 (202612101623)" })), [
    ["tu-naru", ["conexiones", "silencio"]],
    ["este-iphone", ["dispositivos", "desemparejar"]],
    ["aplicacion", ["apariencia", "bienvenida"]],
    ["acerca", ["version", "iconos", "logos"]],
  ]);
});

test("en modo real, Avisos pasa a «Silenciar todo hasta…» y Desemparejar es destructivo", () => {
  const s = seccionesConfig({ demo: false, porArreglar: null, versionApp: "0.1.0" });
  const fila = (id: string) => s.flatMap((x) => x.filas).find((f) => f.id === id)!;
  assert.equal(s.flatMap((x) => x.filas).some((f) => f.id === "nombre"), false);
  assert.equal(s.flatMap((x) => x.filas).some((f) => f.id === "avisos"), false);
  assert.equal(fila("silencio").titulo, "Silenciar todo hasta…");
  assert.equal(fila("silencio").accion, "silencio");
  const conSilencio = seccionesConfig({ demo: false, porArreglar: 0, versionApp: "0.1.0", silencio: "Hasta mañana a las 8:00" });
  assert.equal(conSilencio[0]!.filas[1]!.sub, "Hasta mañana a las 8:00");
  assert.equal(fila("desemparejar").peligro, true);
  assert.equal(fila("desemparejar").accion, "desemparejar");
  assert.equal(fila("version").valor, "0.1.0");
});

test("Conexiones cuenta lo que necesita acción; sin dato, sin cuenta", () => {
  const sub = (n: number | null) =>
    seccionesConfig({ demo: false, porArreglar: n, versionApp: "0.1.0" })[0]!.filas[0]!;
  assert.equal(sub(null).sub, undefined);
  assert.equal(sub(null).aviso, false);
  assert.equal(sub(0).sub, "Todo en orden");
  assert.equal(sub(1).sub, "1 necesita que hagas algo");
  assert.equal(sub(1).aviso, true);
  assert.equal(sub(3).sub, "3 necesitan que hagas algo");
});

test("en la demo sale lo mismo, pero no se desempareja", () => {
  const s = seccionesConfig({ demo: true, porArreglar: 1, versionApp: "0.1.0" });
  assert.deepEqual(ids(s), ids(seccionesConfig({ demo: false, porArreglar: 1, versionApp: "y" })));
  const des = s[1]!.filas.find((f) => f.id === "desemparejar")!;
  assert.equal(des.accion, null);
  assert.equal(des.sub, "No con los datos de demostración");
  assert.equal(s[0]!.filas[1]!.titulo, "Silenciar todo hasta…");
});

test("la versión de la app: con build entre paréntesis, sin ella sola, sin nada «Desconocida»", () => {
  assert.equal(versionApp("0.1.0", "202612101623"), "0.1.0 (202612101623)");
  assert.equal(versionApp("0.1.0", null), "0.1.0");
  assert.equal(versionApp(null, null), "Desconocida");
});

const disp = (o: Partial<DispositivoEmparejado>): DispositivoEmparejado => ({
  id: "d",
  nombre: "iPhone",
  plataforma: "ios",
  creado: "2026-12-01T10:00:00Z",
  ultimo_uso: null,
  este: false,
  ...o,
});

test("dispositivos: este primero y sin «Quitar»; el resto por último uso, con la fecha entera", () => {
  const ahora = new Date("2026-12-10T12:00:00");
  const filas = filasDispositivos(
    [
      disp({ id: "a", nombre: "iPad", creado: "2026-12-07T10:00:00", ultimo_uso: null }),
      disp({ id: "b", nombre: "iPhone de Marta", este: true, ultimo_uso: "2026-12-10T11:58:00" }),
      disp({ id: "c", nombre: "iPhone viejo", ultimo_uso: "2026-12-10T09:00:00" }),
    ],
    ahora,
  );
  assert.deepEqual(
    filas.map((f) => [f.id, f.titulo, f.sub, f.quitable, f.este]),
    [
      ["b", "iPhone de Marta", "Este iPhone", false, true],
      ["c", "iPhone viejo", "Usado hace 3 h", true, false],
      ["a", "iPad", "Emparejado el lunes 7 de diciembre", true, false],
    ],
  );
});

/* ---------- «Tu ordenador» ---------- */

const maq = (o: Partial<MaquinaApi> = {}): MaquinaApi => ({
  nombre: "marta-portatil",
  tailscale: { conectado: true, ip: "100.64.0.26" },
  encendido_desde: "2026-12-07T08:15:00",
  version: "0.4.0",
  commit: "2f0aa87d1720fbf5054693b241efbe465b46afe1",
  dueno: "Marta López",
  ...o,
});
const AHORA = new Date("2026-12-10T12:00:00");

test("tarjeta: «La secre de» con el primer nombre, la máquina, Tailscale, encendido, versión y dirección", () => {
  assert.deepEqual(tarjetaOrdenador({ maquina: maq(), dueno: null, fase: "conectado", url: "https://marta-portatil.tail1234.ts.net:8469/", ahora: AHORA }), {
    titulo: "La secre de Marta",
    nombre: "marta-portatil",
    estado: "Conectado por Tailscale",
    fase: "conectado",
    encendido: "Encendido desde el lunes 7 de diciembre",
    version: "Versión 0.4.0 (2f0aa87)",
    direccion: "marta-portatil.tail1234.ts.net",
    ip: "100.64.0.26",
  });
});

test("tarjeta: las mismas fases que la cabecera, en palabras", () => {
  const e = (fase: "conectado" | "reconectando" | "sin_conexion") => tarjetaOrdenador({ maquina: maq(), dueno: null, fase, url: null, ahora: AHORA }).estado;
  assert.equal(e("reconectando"), "Reconectando…");
  assert.equal(e("sin_conexion"), "Sin conexión");
});

test("tarjeta: sin dueño en la máquina usa el de la instancia; sin ninguno, «Tu ordenador»", () => {
  const t = (m: MaquinaApi | Record<string, never> | undefined, dueno: string | null) => tarjetaOrdenador({ maquina: m, dueno, fase: "conectado", url: null, ahora: AHORA });
  assert.equal(t(maq({ dueno: null }), "Ana").titulo, "La secre de Ana");
  assert.equal(t(maq({ dueno: "  " }), null).titulo, "Tu ordenador");
  // un login con @ no es un nombre
  assert.equal(t(maq({ dueno: "marta@example.com" }), null).titulo, "Tu ordenador");
});

test("tarjeta: una caja que no manda `maquina` no se inventa nada", () => {
  const c = tarjetaOrdenador({ maquina: {}, dueno: "Marta", fase: "conectado", url: "https://caja.ts.net", ahora: AHORA });
  assert.equal(c.nombre, null);
  assert.equal(c.encendido, null);
  assert.equal(c.version, null);
  assert.equal(c.ip, null);
  assert.equal(c.direccion, "caja.ts.net");
  assert.equal(c.estado, "Conectado por Tailscale");
  assert.equal(tarjetaOrdenador({ maquina: maq({ commit: null }), dueno: null, fase: "conectado", url: null, ahora: AHORA }).version, "Versión 0.4.0");
});

test("encendido: hoy y ayer con la hora; antes, la fecha entera", () => {
  assert.equal(encendidoDesde("2026-12-10T09:05:00", AHORA), "Encendido desde hoy a las 9:05");
  assert.equal(encendidoDesde("2026-12-09T22:40:00", AHORA), "Encendido desde ayer a las 22:40");
  assert.equal(encendidoDesde("2026-11-30T10:00:00", AHORA), "Encendido desde el lunes 30 de noviembre");
  assert.equal(encendidoDesde("basura", AHORA), null);
});

test("fase de la tarjeta: lo que la cabecera aún no enseña cuenta como conectado", () => {
  const l = { conectado: false, caidaDesde: 1_000, fallos: 0, hayRed: true };
  assert.equal(faseTarjeta({ ...l, conectado: true, caidaDesde: null }, 2_000), "conectado");
  assert.equal(faseTarjeta(l, 1_200), "conectado");
  assert.equal(faseTarjeta(l, 3_000), "reconectando");
  assert.equal(faseTarjeta(l, 20_000), "sin_conexion");
});

test("latencia: la mediana de 3 intentos, en palabras", () => {
  assert.deepEqual(textoLatencia([52, 41, 45]), { ok: true, texto: "Responde en 45 ms" });
  assert.deepEqual(textoLatencia([52, null, 40]), { ok: true, texto: "Responde en 46 ms. 1 de 3 intentos no llegó." });
  assert.equal(textoLatencia([null, 30, null]).texto, "Responde en 30 ms. 2 de 3 intentos no llegaron.");
  assert.deepEqual(textoLatencia([1840, 1210, 1500]), { ok: true, texto: "Responde en 1,5 s. Va lenta." });
  assert.deepEqual(textoLatencia([null, null, null]), { ok: false, texto: "No responde. Mira que Tailscale esté activo en este iPhone y que tu ordenador esté encendido." });
});

test("seccionesConfig: «Actualizar» solo si el ordenador lo tiene, con su línea", () => {
  const sin = seccionesConfig({ demo: false, porArreglar: 0, versionApp: "1.0", actualizar: null });
  assert.equal(sin[0]!.filas.some((f) => f.id === "actualizar"), false);
  const con = seccionesConfig({ demo: false, porArreglar: 0, versionApp: "1.0", actualizar: { sub: "0.9.2 · hay una nueva: la 0.9.3", aviso: true } });
  const f = con[0]!.filas.find((x) => x.id === "actualizar")!;
  assert.equal(f.accion, "actualizar");
  assert.equal(f.sub, "0.9.2 · hay una nueva: la 0.9.3");
  assert.equal(f.aviso, true);
});
