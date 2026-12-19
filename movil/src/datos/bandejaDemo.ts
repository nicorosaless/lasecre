/**
 * Datos de demostración de la Bandeja v3 (maqueta `docs/lasecre/maquetas/bandeja-v3.html`). Las
 * fechas salen de `ahora`, así «Hoy» y «Vence hoy» se ven bien cualquier día que se abra la demo.
 * La usuaria de ejemplo es Marta, como en la maqueta del onboarding.
 */
import type { AvisoApi, PlazoApi } from "../api/tipos";
import { fechaLarga } from "../estado/adaptar";
import type { EventoRespuesta } from "../estado/busqueda";

const en = (ahora: Date, dias: number, h: number, m = 0) => new Date(ahora.getFullYear(), ahora.getMonth(), ahora.getDate() + dias, h, m);
const iso = (d: Date) => d.toISOString();

type Base = Partial<AvisoApi> & Pick<AvisoApi, "id" | "titulo">;

function aviso(o: Base, ultima: Date): AvisoApi {
  return {
    grupo: "correo",
    resumen: "",
    detalle: "",
    urgencia: "normal",
    resuelto: false,
    veces: 1,
    primera: iso(ultima),
    ultima: iso(ultima),
    fuente: null,
    secre: "",
    respuestas: [],
    leido: true,
    acciones: ["hecho", "silenciar"],
    ...o,
  };
}

export function avisosDemo(ahora: Date): AvisoApi[] {
  const jueves = en(ahora, ((4 - ahora.getDay() + 7) % 7) || 7, 10);
  const viernes = en(ahora, ((5 - ahora.getDay() + 7) % 7) || 7, 23, 59);
  return [
    aviso(
      {
        id: "d-redes",
        grupo: "agenda",
        origen: "campus",
        de: "Campus virtual",
        titulo: "Práctica 3 de Redes",
        resumen: "Cierra a las 23:59. Sin entregar.",
        detalle: "La entrega de la práctica 3 cierra hoy a las 23:59 en el campus virtual. No consta ninguna entrega tuya.",
        urgencia: "alta",
        tema: "Universidad",
        importante: true,
        vence: iso(en(ahora, 0, 23, 59)),
        vence_fuente: "Campus virtual",
        plazo_confirmado: true,
        leido: false,
        acciones: ["hecho", "silenciar", "abrir"],
        fuente: { nombre: "Campus virtual", url: "https://campus.example.org" },
      },
      en(ahora, 0, 9, 12),
    ),
    aviso(
      {
        id: "d-revision",
        origen: "correo",
        de: "Laura Pons",
        titulo: "Revisión del proyecto",
        resumen: `¿Os va bien el ${fechaLarga(jueves, ahora)} a las 10:00?`,
        tema: "Universidad",
        pide_respuesta: true,
        importante: true,
        leido: false,
        acciones: ["hecho", "responder", "silenciar"],
      },
      en(ahora, 0, 12, 40),
    ),
    aviso(
      {
        id: "d-turnos",
        origen: "correo",
        de: "Lumen Data",
        titulo: "Turnos de enero",
        resumen: `Antes del ${fechaLarga(viernes, ahora)}.`,
        tema: "Trabajo",
        pide_respuesta: true,
        importante: true,
        acciones: ["hecho", "responder", "silenciar"],
      },
      en(ahora, 0, 16, 40),
    ),
    aviso(
      {
        id: "d-rosa",
        origen: "correo",
        de: "Rosa (casera)",
        titulo: "Te aviso cuando conteste Rosa",
        resumen: "Le preguntaste por la factura del agua.",
        tema: "Casa",
        vigilando: true,
        importante: true,
        acciones: ["archivar"],
      },
      en(ahora, -1, 19, 5),
    ),
    aviso({ id: "d-raco", grupo: "agenda", origen: "campus", de: "Campus virtual", fuente: { nombre: "Campus virtual", url: "https://campus.example.org" }, titulo: "Nota publicada: parcial de Redes", tema: "Universidad", leido: false }, en(ahora, 0, 11, 5)),
    aviso({ id: "d-laura", origen: "correo", de: "Laura Sanz", titulo: "Te paso la parte 3 de la memoria", resumen: "Memoria final de Proyecto, en grupo.", tema: "Universidad", leido: false }, en(ahora, 0, 10, 20)),
    aviso({ id: "d-piso", origen: "mensajes", de: "Piso Gràcia", titulo: "¿Quién baja el reciclaje hoy?", tema: "Casa", leido: false }, en(ahora, 0, 9, 52)),
    aviso({ id: "d-bits", origen: "correo", de: "Bits semanales", titulo: "N.º 112: modelos pequeños en tu portátil", resumen: "La secre lo marcó como leído." }, en(ahora, 0, 8, 0)),
    aviso({ id: "d-aula", grupo: "agenda", origen: "calendario", de: "Calendario", titulo: "Cambio de aula: Proyecto pasa al A5-102", tema: "Universidad" }, en(ahora, -1, 17, 30)),
    aviso({ id: "d-tap", origen: "correo", de: "TAP Air Portugal", titulo: "Tu tarjeta de embarque a Lisboa", tema: "Viaje a Lisboa" }, en(ahora, -1, 12, 15)),
    aviso({ id: "d-reunion", grupo: "agenda", origen: "calendario", de: "Calendario", titulo: `Reunión de equipo, ${fechaLarga(jueves, ahora)}`, tema: "Trabajo" }, en(ahora, -1, 9, 30)),
    aviso({ id: "d-memo", origen: "correo", de: "Jordi Vidal", titulo: "Memoria de Proyecto: reparto de partes", tema: "Universidad" }, en(ahora, -2, 18, 2)),
    aviso({ id: "d-iker", origen: "mensajes", de: "Iker · Lumen Data", titulo: "«¿Has visto el memo de los turnos?»", tema: "Trabajo" }, en(ahora, -3, 13, 44)),
    aviso({ id: "d-agua", origen: "correo", de: "Aigües de Barcelona", titulo: "Factura de diciembre", tema: "Casa" }, en(ahora, -1, 8, 10)),
    // §5: el resumen de cuando el ordenador estuvo apagado llega como un aviso más, de `sistema`
    aviso(
      {
        id: "d-dormida",
        grupo: "caja",
        origen: "sistema",
        de: "Tu ordenador",
        titulo: "Mientras estaba apagada…",
        resumen: "Estuve apagada desde ayer a las 23:40 hasta hoy a las 8:50. Te llegaron 3 correos y una nota; ninguno era urgente.",
      },
      en(ahora, 0, 8, 50),
    ),
  ];
}

export function plazosDemo(ahora: Date): PlazoApi[] {
  const viernes = en(ahora, ((5 - ahora.getDay() + 7) % 7) || 7, 23, 59);
  const base = { origen: "campus", fuente: "Campus virtual", estado_entrega: "pendiente" as const, plazo_confirmado: true, url: "https://campus.example.org", fuente_nombre: "Campus virtual" };
  return [
    { ...base, id: "p-redes", titulo: "Práctica 3 de Redes", asignatura: "XC", asignatura_corta: "Redes", fecha: iso(en(ahora, 0, 23, 59)), nota: "Sin entregar" },
    { ...base, id: "p-memoria", titulo: "Memoria final de Proyecto", asignatura: "PROP", asignatura_corta: "Proyecto", fecha: iso(viernes), nota: "Entrega en grupo de 3" },
  ];
}

/**
 * La respuesta de ejemplo a «¿qué me falta entregar esta semana?», en trozos como llegaría de
 * tu ordenador. Para cualquier otra pregunta, una respuesta honesta de demo.
 */
export function respuestaDemo(pregunta: string, ahora: Date): EventoRespuesta[] {
  const viernes = en(ahora, ((5 - ahora.getDay() + 7) % 7) || 7, 23, 59);
  const p = pregunta.toLowerCase();
  const texto =
    /entreg|plazo|falta|semana|pendiente/.test(p)
      ? `Te faltan dos entregas esta semana:\n- **Práctica 3 de Redes**, hoy a las 23:59. No consta como entregada.\n- **Memoria final de Proyecto**, el ${fechaLarga(viernes, ahora)}. Laura ya te mandó la parte 3; falta revisarla.`
      : /leido|leído|resume/.test(p)
        ? "Tienes cuatro cosas sin leer:\n- **Campus virtual**: nota publicada del parcial de Redes.\n- **Laura Sanz**: te pasa la parte 3 de la memoria.\n- **Piso Gràcia**: preguntan quién baja el reciclaje.\n- **Laura Pons**: pregunta si os va bien la revisión."
        : "En la demo solo sé responder a lo que hay en esta Bandeja. Con tu ordenador conectado, miro tu correo, tus plazos y tus mensajes.";
  const fuentes = /entreg|plazo|falta|semana|pendiente/.test(p) ? ["p-redes", "p-memoria", "d-laura"] : /leido|leído|resume/.test(p) ? ["d-raco", "d-laura", "d-piso", "d-revision"] : [];
  const trozos = texto.match(/.{1,6}(\s|$)|.{1,6}/gs) ?? [texto];
  return [...trozos.map((t): EventoRespuesta => ({ tipo: "delta", texto: t })), { tipo: "fuentes", ids: fuentes }, { tipo: "fin" }];
}
