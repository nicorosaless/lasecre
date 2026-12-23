import assert from "node:assert/strict";
import { test } from "node:test";

import type { AvisoApi, OcurrenciasApi } from "../../api/tipos";
import {
  vistaOcurrencias,
} from "../bandeja";

/** Jueves 10 de diciembre de 2026, 18:30 hora local. */
const AHORA = new Date(2026, 11, 10, 18, 30);
const iso = (d: number, h: number, m = 0) => new Date(2026, 11, d, h, m).toISOString();

let n = 0;
const aviso = (o: Partial<AvisoApi>): AvisoApi =>
  ({
    id: `id${String(n++).padStart(6, "0")}`,
    grupo: "caja",
    titulo: "Proxy de modelos con 503",
    resumen: "",
    detalle: "",
    urgencia: "normal",
    resuelto: false,
    veces: 1,
    primera: iso(10, 9),
    ultima: iso(10, 18),
    fuente: null,
    secre: "",
    respuestas: [],
    ...o,
  }) as AvisoApi;

test("vistaOcurrencias: cada una con su hora; el texto solo si cambia; la verdad de lo viejo", () => {
  const a = aviso({ titulo: "Disco al 91 %", resumen: "", veces: 3 });
  const v: OcurrenciasApi = {
    ok: true,
    id: a.id,
    veces: 9,
    primera: iso(8, 7, 5),
    ultima: iso(10, 18),
    sin_detalle: 6,
    ocurrencias: [
      { cuando: iso(10, 9, 0), titulo: "Disco al 91 %", resumen: "" },
      { cuando: iso(10, 12, 5), titulo: "Disco al 93 %", resumen: "" },
      { cuando: iso(9, 23, 40), titulo: "Disco al 91 %", resumen: "Quedan 4 GB" },
    ],
  };
  const vista = vistaOcurrencias(v, a, AHORA);
  assert.deepEqual(
    vista.filas.map((f) => [f.cuando, f.texto]),
    [
      ["Hoy a las 12:05", "Disco al 93 %"],
      ["Hoy a las 9:00", ""],
      ["Ayer a las 23:40", "Disco al 91 % · Quedan 4 GB"],
    ],
    "la más reciente arriba",
  );
  assert.equal(vista.nota, "Y 6 veces más antes, de las que solo guardé la cuenta. La primera, el martes 8 de diciembre a las 7:05.");
  const vieja = vistaOcurrencias({ ...v, ocurrencias: [], veces: 6, sin_detalle: 6 }, a, AHORA);
  assert.deepEqual(vieja.filas, []);
  assert.equal(vieja.nota, "Antes solo se contaban: 6 veces, la primera el martes 8 de diciembre a las 7:05.");
});
