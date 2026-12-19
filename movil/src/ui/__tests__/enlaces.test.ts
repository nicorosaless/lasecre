import assert from "node:assert/strict";
import { test } from "node:test";

import { destinoEnlace } from "../enlaces";

test("enlaces: http y https van al navegador dentro de la app", () => {
  assert.deepEqual(destinoEnlace("https://en.wikipedia.org/wiki/Dario_Amodei"), { tipo: "web", url: "https://en.wikipedia.org/wiki/Dario_Amodei" });
  assert.deepEqual(destinoEnlace(" http://raco.fib.upc.edu "), { tipo: "web", url: "http://raco.fib.upc.edu" });
  assert.deepEqual(destinoEnlace("HTTPS://X.com/a"), { tipo: "web", url: "HTTPS://X.com/a" });
});

test("enlaces: la página de los hilos por Tailscale también es web", () => {
  const u = "https://caja.ejemplo.ts.net:8469/h/mcp:ca6d";
  assert.deepEqual(destinoEnlace(u), { tipo: "web", url: u });
});

test("enlaces: correo y teléfono van al sistema", () => {
  assert.deepEqual(destinoEnlace("mailto:hola@upc.edu"), { tipo: "sistema", url: "mailto:hola@upc.edu" });
  assert.deepEqual(destinoEnlace("tel:+34600000000"), { tipo: "sistema", url: "tel:+34600000000" });
});

test("enlaces: secre:// se queda dentro de la app", () => {
  assert.deepEqual(destinoEnlace("secre://bandeja"), { tipo: "app", a: { pestana: "bandeja" } });
  assert.deepEqual(destinoEnlace("secre://plazos/"), { tipo: "app", a: { pestana: "plazos" } });
  assert.deepEqual(destinoEnlace("secre://chat"), { tipo: "app", a: { pestana: "chat" } });
  assert.deepEqual(destinoEnlace("secre://conexiones"), { tipo: "app", a: { pantalla: "Conexiones" } });
  assert.deepEqual(destinoEnlace("secre:///configuracion"), { tipo: "app", a: { pantalla: "Configuracion" } });
  // la pantalla de Avisos ya no existe: el enlace viejo lleva a Configuración, donde está «Silenciar todo hasta…»
  assert.deepEqual(destinoEnlace("secre://avisos"), { tipo: "app", a: { pantalla: "Configuracion" } });
  // emparejar lo atiende el arranque de la app (`App.tsx`): se le pasa tal cual
  assert.deepEqual(destinoEnlace("secre://emparejar?u=x&c=y"), { tipo: "sistema", url: "secre://emparejar?u=x&c=y" });
  assert.deepEqual(destinoEnlace("secre://otra-cosa"), { tipo: "no" });
});

test("enlaces: lo que solo existe en tu ordenador se dice, no se abre", () => {
  for (const u of ["http://127.0.0.1:8649/api", "http://localhost:3000", "https://0.0.0.0/", "http://[::1]:80/"])
    assert.deepEqual(destinoEnlace(u), { tipo: "local" }, u);
});

test("enlaces: esquemas peligrosos o rotos no se tocan", () => {
  for (const u of ["javascript:alert(1)", "file:///etc/passwd", "data:text/html,x", "ftp://a", "/ruta/relativa", "", "https://", "https://exa mple.com"])
    assert.deepEqual(destinoEnlace(u), { tipo: "no" }, u);
});

test("enlaces: lo de Google va a Safari (tiene tu sesión) o a su app, no al navegador de dentro", () => {
  for (const u of [
    "https://mail.google.com/mail/u/marta@example.com/#inbox/1a262a9287012db3",
    "https://mail.google.com/mail/u/0/#drafts?compose=abc",
    "https://calendar.google.com/calendar/r/eventedit/x",
    "https://docs.google.com/document/d/x/edit",
  ])
    assert.deepEqual(destinoEnlace(u), { tipo: "sistema", url: u }, u);
  assert.deepEqual(destinoEnlace("https://google.com.evil.example/x"), { tipo: "web", url: "https://google.com.evil.example/x" });
  assert.deepEqual(destinoEnlace("https://notgoogle.com/x"), { tipo: "web", url: "https://notgoogle.com/x" });
});

test("enlaces: la app de Gmail y Apple Mail se abren con el sistema", () => {
  assert.deepEqual(destinoEnlace("googlegmail:///cv=1a262a9287012db3"), { tipo: "sistema", url: "googlegmail:///cv=1a262a9287012db3" });
  assert.deepEqual(destinoEnlace("message://%3Cabc@mail.gmail.com%3E"), { tipo: "sistema", url: "message://%3Cabc@mail.gmail.com%3E" });
  assert.deepEqual(destinoEnlace("googlegmail:///cv=x y"), { tipo: "no" });
});
