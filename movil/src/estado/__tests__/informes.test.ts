import assert from "node:assert/strict";
import { test } from "node:test";

import { leerInformes, MAX_URL_ISSUE, sePuedePublicar, subFilaInformes, urlAbrirEnGithub } from "../informes";

const REPO = "lasecre/lasecre";
const uno = {
  id: "3fa2c1d4e5b6",
  firma: "9c1e0b7a2d44",
  tipo: "usuario",
  titulo: "[auto] Algo que falla",
  cuerpo: "**Qué ha pasado:** algo",
  version: "0.9.3",
  creado: "2026-12-16T04:41:07+00:00",
  estado: "borrador",
  repo: REPO,
  url: "",
  comentar_en: null,
  abrir_en_github: `https://github.com/${REPO}/issues/new?title=x&body=y`,
};

test("leerInformes: el contrato §7.1, tolerando lo raro", () => {
  const i = leerInformes({ ok: true, repo: REPO, gh: true, tecnico: true, borradores: [uno, { id: "" }, null, { ...uno, id: "b", estado: "descartado" }] });
  assert.equal(i.borradores.length, 1);
  assert.equal(i.borradores[0]!.abrir_en_github, uno.abrir_en_github);
  assert.deepEqual(leerInformes(null), { repo: "", gh: false, tecnico: null, borradores: [] });
});

test("urlAbrirEnGithub: la del ordenador si cabe; si no, una recortada", () => {
  assert.equal(urlAbrirEnGithub(uno), uno.abrir_en_github);
  const largo = { ...uno, abrir_en_github: null, cuerpo: "la bandeja falla ".repeat(1000) };
  const url = urlAbrirEnGithub(largo)!;
  assert.ok(url.startsWith(`https://github.com/${REPO}/issues/new?title=`));
  assert.ok(url.length <= MAX_URL_ISSUE);
  assert.ok(decodeURIComponent(new URL(url).searchParams.get("body") ?? "").endsWith("(recortado)"));
  const demasiado = { ...uno, abrir_en_github: "https://github.com/x/y/issues/new?body=" + "a".repeat(MAX_URL_ISSUE) };
  assert.ok(urlAbrirEnGithub(demasiado)!.length <= MAX_URL_ISSUE);
  assert.equal(urlAbrirEnGithub({ ...uno, repo: "", abrir_en_github: null }), null);
  assert.equal(urlAbrirEnGithub({ ...uno, abrir_en_github: "https://malo.example/x" , repo: "mal repo" }), null);
});

test("sePuedePublicar: gh con sesión, repo y sin un «no» en el quiz", () => {
  const b = { repo: REPO, estado: "borrador" as const };
  assert.equal(sePuedePublicar({ gh: true, tecnico: true }, b), true);
  assert.equal(sePuedePublicar({ gh: true, tecnico: null }, b), true);
  assert.equal(sePuedePublicar({ gh: true, tecnico: false }, b), false);
  assert.equal(sePuedePublicar({ gh: false, tecnico: true }, b), false);
  assert.equal(sePuedePublicar({ gh: true, tecnico: true }, { ...b, repo: "" }), false);
  assert.equal(sePuedePublicar({ gh: true, tecnico: true }, { ...b, estado: "esperando" }), false);
});

test("subFilaInformes", () => {
  assert.equal(subFilaInformes(0).aviso, false);
  assert.deepEqual(subFilaInformes(2), { sub: "2 informes listos para mandar", aviso: true });
});
