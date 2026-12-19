import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { test } from "node:test";

import { COMANDO_INSTALAR, pasosBienvenida, quePintar } from "../bienvenida";

test("mientras se lee el Keychain o la marca, se espera", () => {
  assert.equal(quePintar({ vista: null, sesion: "sin", enlace: false }), "esperando");
  assert.equal(quePintar({ vista: false, sesion: "cargando", enlace: false }), "esperando");
});

test("primera vez sin enlace: la bienvenida entera", () => {
  assert.equal(quePintar({ vista: false, sesion: "sin", enlace: false }), "bienvenida");
});

test("primera vez con enlace: primero se empareja y luego los pasos 1–4", () => {
  assert.equal(quePintar({ vista: false, sesion: "sin", enlace: true }), "emparejar");
  assert.equal(quePintar({ vista: false, sesion: "lista", enlace: true }), "bienvenida-corta");
});

test("ya vista y sin sesión: Emparejar, con enlace o sin él", () => {
  assert.equal(quePintar({ vista: true, sesion: "sin", enlace: false }), "emparejar");
  assert.equal(quePintar({ vista: true, sesion: "sin", enlace: true }), "emparejar");
});

test("con sesión: la app (quien ya estaba emparejado no ve la bienvenida de golpe)", () => {
  assert.equal(quePintar({ vista: true, sesion: "lista", enlace: false }), "app");
  assert.equal(quePintar({ vista: true, sesion: "lista", enlace: true }), "app");
  assert.equal(quePintar({ vista: false, sesion: "lista", enlace: false }), "app");
});

test("cinco pasos para conectar; cuatro si ya hay sesión", () => {
  const cinco = pasosBienvenida(true);
  assert.deepEqual(
    cinco.map((p) => p.titulo),
    ["Hola, soy tu secre.", "Pídeme cosas.", "Nada sale sin tu OK.", "Te aviso de lo que importa.", "Conecta tu ordenador."],
  );
  assert.deepEqual(pasosBienvenida(false).map((p) => p.titulo), cinco.slice(0, 4).map((p) => p.titulo));
});

test("el comando de instalar es el de INSTALL.md (o el README del repo público), no uno inventado", () => {
  // INSTALL.md se queda en la instancia del autor; el repo público lo trae en su README.
  const instalar = new URL("../../../../INSTALL.md", import.meta.url);
  const install = readFileSync(existsSync(instalar) ? instalar : new URL("../../../../README.md", import.meta.url), "utf8");
  assert.ok(install.includes(COMANDO_INSTALAR), COMANDO_INSTALAR);
});
