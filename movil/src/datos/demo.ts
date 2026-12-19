/**
 * Datos de prueba: una sola línea de tiempo (K-01) que empieza hoy, a las 18:47 (las fechas, con `dia(n)`).
 * Textos copiados de propuestas-ui-v7.html. Toda fecha va entera y con «Fuente: X».
 */
import { fechaLarga } from "../estado/adaptar";
import type { NombreIcono } from "../ui/Icono";
import type { Ilustracion } from "../ui/ilustraciones";

/** La demo vive siempre «hoy»: sus fechas se cuentan desde el día en que la abres. */
const HOY = new Date();
const enDias = (n: number) => new Date(HOY.getFullYear(), HOY.getMonth(), HOY.getDate() + n);
/** «miércoles 9 de diciembre», `n` días desde hoy. */
export const dia = (n: number) => fechaLarga(enDias(n), HOY);
/** «jueves 10», para enumerar días seguidos del mismo mes. */
export const diaCorto = (n: number) => dia(n).replace(/ de .*$/, "");

/** Cómo se llama dentro de la app: «la secre» a mitad de frase, «La secre» al empezarla o como título. */
export const NOMBRE = "la secre";
export const NOMBRE_TITULO = "La secre";
/** La cara no tiene nombre propio visible: es la cara de la secre. */
export const PERSONAJE = NOMBRE_TITULO;

export type IdAprobacion = "aprns" | "capgia" | "lab9" | "lab8";

export type Aprobacion = {
  icono: NombreIcono;
  titulo: string;
  fila: string;
  sub: string;
  caduca?: string;
  para?: string;
  asunto?: string;
  cita?: string;
  irreversible: boolean;
  si: string;
  no: string;
  /** barra de Deshacer: verbo y complemento */
  u1?: string;
  u2?: string;
  ok: string;
  ko: string;
};

export const APROBACIONES: Record<IdAprobacion, Aprobacion> = {
  aprns: {
    icono: "env",
    titulo: "Contestar a la profesora de APRNS",
    fila: "Correo a la profesora de APRNS",
    sub: "En vuestro hilo «Lab 8» · desde tu cuenta de la universidad",
    caduca: `Caduca hoy, ${dia(0)}, a las 19:31`,
    para: "Profesora de APRNS",
    asunto: "Re: Lab 8",
    cita:
      `Buenas tardes:\nTe escribo por el Lab 8 de APRNS. Lo tengo casi terminado, pero me falta repasar la última parte y prefiero entregarlo bien.\n¿Te parece bien que lo suba mañana, ${dia(1)}, antes de las 12:00?\nGracias y perdona el retraso,\nMarta`,
    irreversible: true,
    si: "Enviar",
    no: "No enviar",
    u1: "Enviando el correo",
    u2: "a la profesora de APRNS",
    ok: "He enviado el correo a la profesora de APRNS",
    ko: "No he contestado a la profesora de APRNS",
  },
  capgia: {
    icono: "env",
    titulo: "Responder al profesor de CAP-GIA",
    fila: "Respuesta al profesor de CAP-GIA",
    sub: "A su correo de las 14:05 · desde tu cuenta de la universidad",
    caduca: `Caduca mañana, ${dia(1)}, a las 12:00`,
    para: "Profesor de CAP-GIA",
    asunto: "Re: Tutoría",
    cita: `Buenas tardes:\nConfirmo que mañana, ${dia(1)}, a las 16:00 paso por su despacho para la tutoría.\nGracias,\nMarta`,
    irreversible: true,
    si: "Enviar",
    no: "No enviar",
    u1: "Enviando la respuesta",
    u2: "al profesor de CAP-GIA",
    ok: "He respondido al profesor de CAP-GIA",
    ko: "No he respondido al profesor de CAP-GIA",
  },
  lab9: {
    icono: "download",
    titulo: "Descargar el enunciado del Lab 9",
    fila: "Enunciado del Lab 9",
    sub: "Del campus a tu carpeta de APRNS · 2,1 MB",
    irreversible: false,
    si: "Descargar",
    no: "No descargar",
    ok: "He descargado el enunciado del Lab 9",
    ko: "No he descargado el enunciado del Lab 9",
  },
  lab8: {
    icono: "file",
    titulo: "Entregar la práctica del Lab 8",
    fila: "Entrega del Lab 8 en el campus",
    sub: "APRNS · Laboratorio · lab8-final.pdf (1,4 MB)",
    irreversible: true,
    si: "Entregar",
    no: "No entregar",
    u1: "Entregando la práctica",
    u2: "del Lab 8 en el campus",
    ok: "He entregado la práctica del Lab 8",
    ko: "No he entregado la práctica del Lab 8",
  },
};
export const ORDEN_APROBACIONES: IdAprobacion[] = ["aprns", "capgia", "lab9"];

/* ---------- Plazos ---------- */

export type Plazo = {
  ilus: Ilustracion;
  t: string;
  d: string;
  rem?: string;
  hot?: boolean;
  casilla?: boolean;
  fuente?: string;
  entregada?: boolean;
};

export const PLAZOS = {
  lab12: {
    ilus: "laboratorio",
    t: "CAP-GIA · Lab 12",
    d: `Hoy, ${dia(0)}, a las 23:59 · Fuente: Campus virtual`,
    rem: "Quedan 5 h",
    hot: true,
    casilla: true,
    fuente: "Campus virtual",
  },
  tut: {
    ilus: "tutoria",
    t: "CAP-GIA · Tutoría",
    d: `Mañana, ${dia(1)}, a las 16:00 · Fuente: correo de la universidad`,
    rem: "En el despacho del profesor",
  },
  lab9: {
    ilus: "plazo-movido",
    t: "APRNS · Lab 9",
    d: `El ${dia(2)} a las 23:59 · Fuente: Campus virtual`,
    rem: "El campus lo pasó del jueves al viernes",
    casilla: true,
    fuente: "Campus virtual",
  },
  prop: {
    ilus: "entrega",
    t: "PROP · Entrega parcial",
    d: `El ${dia(4)} a las 23:59 · Fuente: Campus virtual`,
    rem: "Quedan 4 días",
    casilla: true,
    fuente: "Campus virtual",
  },
  exam: { ilus: "examen", t: "APRNS · Examen parcial", d: `El ${dia(5)} a las 9:00 · Fuente: Campus virtual` },
  grupo: {
    ilus: "grupo",
    t: "PROP · Trabajo en grupo",
    d: `El ${dia(6)} a las 23:59 · Fuente: Campus virtual`,
    casilla: true,
    fuente: "Campus virtual",
  },
  tfgr: {
    ilus: "clase-cancelada",
    t: "TFG · Reunión con la tutora",
    d: `El ${dia(7)} a las 10:00 · Fuente: Calendario`,
    rem: "La movió ella: antes era el martes",
  },
  tfg: {
    ilus: "bustia",
    t: "TFG · Primer informe",
    d: "Sin fecha confirmada · Fuente: Campus virtual",
    rem: "El campus dice «antes de Navidad». Te aviso cuando haya fecha.",
  },
  lab11: {
    ilus: "nota",
    t: "CAP-GIA · Lab 11",
    d: `Entregado el ${dia(-2)} a las 21:14 · Fuente: Campus virtual`,
    entregada: true,
  },
} satisfies Record<string, Plazo>;

/* ---------- Bandeja ---------- */

export type EntradaBandeja = {
  id: string;
  ilus: Ilustracion;
  t: string;
  cuerpo: string;
  hora: string;
  grupo: string;
  urgente?: boolean;
  /** «7 veces hoy»: el mismo aviso repetido */
  veces?: string;
};

export const BANDEJA: EntradaBandeja[] = [
  {
    id: "b1",
    ilus: "universidad",
    t: "El Lab 12 de CAP-GIA vence hoy",
    cuerpo: `Hoy, ${dia(0)}, a las 23:59. Aún no consta como entregado. Fuente: Campus virtual`,
    hora: "17:59",
    grupo: "Campus virtual",
    urgente: true,
  },
  {
    id: "b2",
    ilus: "universidad",
    t: "Rúbrica nueva en PROP",
    cuerpo: "La memoria pasa a pesar un 30 %. Fuente: Campus virtual",
    hora: "17:58",
    grupo: "Campus virtual",
  },
  {
    id: "b3",
    ilus: "servidor",
    t: "El disco de tu ordenador está al 82 %",
    cuerpo: "Docker ocupa 41 GB. Puedo borrar las imágenes que no usas si me dejas.",
    hora: "16:12",
    grupo: "Caja",
  },
  {
    id: "b4",
    ilus: "correo",
    t: "El profesor de CAP-GIA te cita a tutoría",
    cuerpo:
      `Mañana, ${dia(1)}, a las 16:00, en su despacho. Te he dejado la respuesta para aprobar. Fuente: correo de la universidad`,
    hora: "14:05",
    grupo: "Correo de la universidad",
  },
  {
    id: "b5",
    ilus: "portatil",
    t: "Las pruebas de tu proyecto pasan",
    cuerpo: "Tres pasadas seguidas sin fallos. Fuente: GitHub",
    hora: "12:30",
    grupo: "GitHub",
  },
];

/* ---------- Ideas ---------- */

export type Idea = { ilus: Ilustracion; t: string; d: string };
export const IDEAS: Idea[] = [
  {
    ilus: "entrega",
    t: "Puedo revisar el Lab 12 antes de que lo entregues",
    d: `Vence hoy, ${dia(0)}, a las 23:59. Fuente: Campus virtual. Miro que el .zip tenga lo que pide el enunciado y te digo si falta algo.`,
  },
  {
    ilus: "plan-estudio",
    t: "Puedo repartirte PROP en tres tardes",
    d: `La entrega parcial es el ${dia(4)} a las 23:59. Fuente: Campus virtual. Te reservo el ${diaCorto(1)}, el ${diaCorto(2)} y el ${dia(3)}, de 17:00 a 19:00.`,
  },
  {
    ilus: "fichas",
    t: "Puedo hacerte fichas para el parcial de APRNS",
    d: `Es el ${dia(5)} a las 9:00. Fuente: Campus virtual. Saco preguntas de los temas 1 a 4 y te las paso por aquí.`,
  },
  {
    ilus: "aula",
    t: "Puedo avisarte si te cambian de aula",
    d: "Con el pack «Horarios de la facultad», de la comunidad. Solo lee tu horario público. Se añade en Conexiones.",
  },
];

/* ---------- Conexiones ---------- */

export type Conexion = { ilus: Ilustracion; nombre: string; detalle: string; estado: "Conectada" | "Pausada" | "renovar" };
export const CONEXIONES: Conexion[] = [
  { ilus: "universidad", nombre: "Campus virtual", detalle: "Leído hace 2 min", estado: "Conectada" },
  { ilus: "libros", nombre: "Token del campus", detalle: `El token caducó ayer, ${dia(-1)}`, estado: "renovar" },
  { ilus: "correo", nombre: "Correo de la universidad", detalle: "Leído hace 3 min", estado: "Conectada" },
  { ilus: "agenda", nombre: "Calendario", detalle: "Próxima pasada a las 19:00", estado: "Conectada" },
  { ilus: "servidor", nombre: "La caja de casa", detalle: "Responde · disco al 82 %", estado: "Conectada" },
  { ilus: "portatil", nombre: "GitHub", detalle: "Pausada hoy a las 15:20", estado: "Pausada" },
];

/* ---------- Avisos ---------- */

export type Modo = "la" | "son" | "sil" | "res" | "off" | "urg";
export const MODOS: Record<Modo, string> = {
  la: "Live Activity",
  son: "Con sonido",
  sil: "Sin sonido",
  res: "Solo resumen",
  off: "Nada",
  urg: "Solo urgentes",
};
export const SUB_MODO: Partial<Record<Modo, string>> = { urg: "Live Activity de plazos confirmados de menos de 6 h" };
export type Plantilla = "normal" | "examenes" | "off";
export const PLANTILLAS: Record<Plantilla, Modo[]> = {
  normal: ["la", "son", "son", "sil", "son", "sil", "off"],
  examenes: ["la", "sil", "son", "res", "res", "res", "off"],
  off: ["urg", "res", "res", "res", "res", "res", "off"],
};
export const CAPTION: Record<Plantilla | "custom", string> = {
  normal: "Lo de siempre: suena lo importante y lo demás espera.",
  examenes: "Solo lo de la universidad suena. Lo demás espera al resumen.",
  off: "Nada suena ni aparece. Lo que llegue te espera en el resumen. Solo pasa la Live Activity de un plazo confirmado que venza en menos de 6 h.",
  custom: "Has cambiado algún grupo a mano. Elige una plantilla para volver a ella.",
};
export const GRUPOS_AVISOS: { icono: NombreIcono; nombre: string }[] = [
  { icono: "book", nombre: "Campus virtual" },
  { icono: "env", nombre: "Correo de la universidad" },
  { icono: "cal", nombre: "Calendario" },
  { icono: "srv", nombre: "La caja de casa" },
  { icono: "branch", nombre: "GitHub" },
  { icono: "term", nombre: "T3 Code" },
  { icono: "coin", nombre: "Cuentas" },
];

/* ---------- Actividad ---------- */

export const ACTIVIDAD_HOY: { icono: NombreIcono; t: string; d: string; h: string }[] = [
  { icono: "book", t: "Pasada por el campus", d: "Nada nuevo desde las 17:58", h: "18:46" },
  { icono: "bell", t: "Avisos de GitHub", d: "Los pasé a «Solo resumen», como pediste", h: "18:33" },
  { icono: "key", t: "Token del campus", d: "Te lo pedí en el chat: el de antes caducó ayer", h: "18:32" },
  { icono: "env", t: "Respuesta al profesor de CAP-GIA", d: "Esperando tu aprobación", h: "18:32" },
  { icono: "download", t: "Enunciado del Lab 9", d: "Esperando tu aprobación", h: "18:32" },
  { icono: "env", t: "Correo a la profesora de APRNS", d: "Esperando tu aprobación", h: "18:31" },
  { icono: "book", t: "Pasada por el campus", d: "Rúbrica nueva en PROP", h: "17:58" },
];
