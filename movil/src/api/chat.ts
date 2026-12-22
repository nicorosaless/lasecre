/**
 * Reductor puro del chat: historial + SSE + mensajes propios → lista de vista.
 *
 * - Deduplica por `seq` (el SSE repite al reanudar con `desde=`, y el historial
 *   se solapa con el vivo) y por `uid` (el eco de lo que escribió este iPhone).
 * - El texto de Naru va por segmentos (`turno` + `n`, clave `msg:T:n` desde el
 *   primer delta hasta el `final`, que le pone su `seq`). Un `delta` con
 *   `completo` y el `snapshot` sustituyen el texto entero; un `delta` sin
 *   `completo` (plugin de antes, clave `prov:T`) suma. Lo que llegue de un
 *   segmento ya cerrado se ignora. Al conectar (`conectado`) se tira
 *   el parcial: si el turno sigue vivo, el enlace manda su `snapshot` justo después
 *   del diario; si no (se cayó el gateway o se reinició el enlace), no se queda
 *   «escribiendo» para siempre.
 * - Aprobaciones con estado pend/cuenta/hecha/rechazada; «cuenta» lleva `hasta`
 *   (hora local) para la barra de Deshacer de 10 s, y vence con la acción `reloj`.
 * - Secretos: solo su estado (pide/cancelado/guardado) y, mientras pide, el token de
 *   la cajita, que solo vive en memoria y se borra al cerrarse. El valor nunca pasa
 *   por aquí: va directo de su campo a `POST /api/secretos/<token>`.
 *
 * Del disco solo entra lo que guarda `chatDisco.ts` (el último trozo, sin tokens), con `restaurar`.
 */
import type { AdjuntoApi, AdjuntoMensaje, EventoChat, PayloadTarjeta, Registro, RespuestaAprobacion, RespuestaSecreto } from "./tipos";

export const VENTANA_DESHACER_MS = 10_000;

export type EstadoAprobacion = "pend" | "cuenta" | "hecha" | "rechazada" | "anulada";
export type EstadoSecreto = "pide" | "cancelado" | "guardado";
export type EstadoEnvio = "hecho" | "enviando" | "en_cola" | "error";

type Base = { clave: string; seq: number | null; orden: number; turno?: string; creado?: string };

export type ItemMensaje = Base & {
  clase: "mensaje";
  quien: "yo" | "naru";
  texto: string;
  uid: string | null;
  /** el turno aún escribe (delta/snapshot) */
  provisional: boolean;
  envio: EstadoEnvio;
  /** lo adjunto (solo los míos); `uri` si se eligió en este iPhone */
  adjuntos?: AdjuntoMensaje[];
};
export type ItemAprobacion = Base & {
  clase: "aprobacion";
  /** `solicitud_id`: lo que va en `/api/aprobaciones/<id>` */
  id: string;
  texto: string;
  irreversible: boolean;
  acciones: string[];
  st: EstadoAprobacion;
  /** solo en «cuenta»: ms locales en los que vence */
  hasta?: number;
  nota?: string;
  error?: string;
};
export type Verificacion = { codigo?: "numerico" | "alfanumerico"; caduca?: number; host?: string };

export function normalizarCodigo(valor: string, tipo: Verificacion["codigo"]) {
  if (!tipo) return valor.trim();
  if (tipo === "numerico") {
    const limpio = valor.replace(/[\s-]/g, "");
    return /^[0-9]{4,8}$/.test(limpio) ? limpio : "";
  }
  const limpio = valor.trim();
  return /^(?=.*[0-9])[A-Za-z0-9][A-Za-z0-9-]{2,14}[A-Za-z0-9]$/.test(limpio) ? limpio : "";
}

export type ItemSecreto = Base & Verificacion & {
  clase: "secreto";
  /** `cajita_id` */
  id: string;
  solicitudId: string | null;
  texto: string;
  etiqueta: string;
  /** solo mientras pide; null si se perdió (otra sesión) o ya se cerró */
  token: string | null;
  /** nombre del campo con el que se manda el valor (`valores[campo]`); «valor» si el backend no lo dice */
  campo: string;
  st: EstadoSecreto;
  error?: string;
};
export type ItemOpciones = Base & { clase: "opciones"; opciones: string[] };
export type ItemNota = Base & { clase: "nota"; tipo: string; texto: string };

export type ItemChat = ItemMensaje | ItemAprobacion | ItemSecreto | ItemOpciones | ItemNota;

export type EstadoChat = {
  items: Record<string, ItemChat>;
  vistos: Record<number, true>;
  ultimoSeq: number;
  primerSeq: number | null;
  turno: { id: string; paso: string | null } | null;
  /** la caja no tiene nada antes de `primerSeq` (lo podó): «cargar anteriores» no vuelve a pedir */
  sinAnteriores?: boolean;
  /** tokens de cajita que llegaron antes que su tarjeta */
  huerfanos: Record<string, Verificacion & { token: string; etiqueta: string; campo: string }>;
  contador: number;
};

export type AccionChat =
  /** `antes`: la página pedida con `?antes=` (cargar anteriores); vacía, ya no hay más atrás */
  | { tipo: "historial"; eventos: Registro[]; ultimoSeq: number; antes?: number }
  /** `ahora`: ms locales; el `creado` de un mensaje que empieza a escribirse */
  | { tipo: "sse"; evento: EventoChat; ahora?: number }
  | { tipo: "local"; uid: string; texto: string; ahora: number; adjuntos?: AdjuntoMensaje[] }
  | { tipo: "enviado"; uid: string; seq: number }
  | { tipo: "fallo_envio"; uid: string; descartado: boolean }
  | { tipo: "aprobacion"; id: string; respuesta: RespuestaAprobacion; ahora: number }
  | { tipo: "fallo_aprobacion"; id: string; error: string }
  | { tipo: "secreto"; cajitaId: string; respuesta: RespuestaSecreto }
  | { tipo: "reloj"; ahora: number }
  /** el SSE acaba de conectar: el enlace volcará el diario y el `snapshot` vigente */
  | { tipo: "conectado" }
  /** lo guardado en el disco (`chatDisco.ts`), antes de que llegue nada del diario */
  | { tipo: "restaurar"; estado: EstadoChat }
  | { tipo: "reiniciar" };

export function estadoInicial(): EstadoChat {
  return { items: {}, vistos: {}, ultimoSeq: 0, primerSeq: null, turno: null, huerfanos: {}, contador: 0 };
}

const str = (v: unknown) => (typeof v === "string" ? v : "");

type SinOrden<T> = T extends unknown ? Omit<T, "orden"> & { orden?: number } : never;

function poner(e: EstadoChat, item: SinOrden<ItemChat>): EstadoChat {
  const previo = e.items[item.clave];
  const orden = item.orden ?? previo?.orden ?? e.contador + 1;
  return { ...e, items: { ...e.items, [item.clave]: { ...item, orden } as ItemChat }, contador: Math.max(e.contador, orden) };
}

function quitar(e: EstadoChat, clave: string): EstadoChat {
  if (!e.items[clave]) return e;
  const items = { ...e.items };
  delete items[clave];
  return { ...e, items };
}

function cambiar<T extends ItemChat>(e: EstadoChat, clave: string, f: (i: T) => T): EstadoChat {
  const i = e.items[clave];
  return i ? { ...e, items: { ...e.items, [clave]: f(i as T) } } : e;
}

/** Los adjuntos de una entrada del diario: solo lo que tiene forma de ficha. */
export function adjuntosDeRegistro(crudos: unknown): AdjuntoMensaje[] {
  if (!Array.isArray(crudos)) return [];
  return crudos.flatMap((c): AdjuntoMensaje[] => {
    const x = c as Partial<AdjuntoApi> | null;
    if (!x || typeof x.id !== "string" || !x.id) return [];
    return [{ id: x.id, nombre: typeof x.nombre === "string" && x.nombre ? x.nombre : "Adjunto", tipo: typeof x.tipo === "string" ? x.tipo : "", bytes: typeof x.bytes === "number" ? x.bytes : 0 }];
  });
}

/** Lo que dice la caja, con la `uri` de este iPhone si lo eligió aquí (para la miniatura). */
function fundirAdjuntos(locales: AdjuntoMensaje[] | undefined, caja: AdjuntoMensaje[]): AdjuntoMensaje[] {
  if (!caja.length) return locales ?? [];
  const uri = new Map((locales ?? []).flatMap((a) => (a.uri ? [[a.id, a.uri] as const] : [])));
  return caja.map((a) => (uri.has(a.id) ? { ...a, uri: uri.get(a.id) } : a));
}

const conAdjuntos = (a: AdjuntoMensaje[]) => (a.length ? { adjuntos: a } : {});

const claveProv = (turno: string) => `prov:${turno}`;
/** Un segmento de Naru: la misma clave desde el primer delta hasta su `final`. */
const claveSeg = (turno: string, n: number) => `msg:${turno}:${n}`;
const numero = (v: unknown) => (typeof v === "number" && Number.isInteger(v) && v > 0 ? v : null);
const claveApr = (id: string) => `apr:${id}`;
const claveSec = (id: string) => `sec:${id}`;
const claveUid = (uid: string) => `uid:${uid}`;

/** Un registro del diario (por historial o SSE con `seq`). */
function persistido(e0: EstadoChat, r: Registro): EstadoChat {
  if (typeof r.seq !== "number" || e0.vistos[r.seq]) return e0;
  let e: EstadoChat = {
    ...e0,
    vistos: { ...e0.vistos, [r.seq]: true },
    ultimoSeq: Math.max(e0.ultimoSeq, r.seq),
    primerSeq: e0.primerSeq === null ? r.seq : Math.min(e0.primerSeq, r.seq),
  };
  const p = (r.payload ?? {}) as Record<string, unknown>;
  const turno = str(p.turno) || undefined;
  const comun = { seq: r.seq, turno, creado: r.creado };
  switch (r.tipo) {
    case "entrada": {
      const uid = r.uid ?? null;
      const adj = adjuntosDeRegistro(r.adjuntos);
      if (uid && e.items[claveUid(uid)]) {
        return cambiar<ItemMensaje>(e, claveUid(uid), (m) => ({ ...m, seq: r.seq, envio: "hecho", creado: r.creado, ...conAdjuntos(fundirAdjuntos(m.adjuntos, adj)) }));
      }
      return poner(e, { clase: "mensaje", clave: uid ? claveUid(uid) : `seq:${r.seq}`, quien: "yo", texto: r.texto, uid, provisional: false, envio: "hecho", ...conAdjuntos(adj), ...comun });
    }
    case "final": {
      if (turno) {
        e = quitar(e, claveProv(turno));
        if (e.turno?.id === turno) e = { ...e, turno: null };
      } else e = { ...e, turno: null };
      const texto = str(p.texto) || r.texto;
      // Diarios viejos: Hermes cerraba dos veces el mismo turno y quedaba el texto repetido.
      if (turno && yaCerrado(e, turno, texto)) return e;
      const n = numero(p.n);
      const clave = turno && n ? claveSeg(turno, n) : `seq:${r.seq}`;
      return poner(e, { clase: "mensaje", clave, quien: "naru", texto, uid: r.uid ?? null, provisional: false, envio: "hecho", ...comun });
    }
    case "tarjeta":
      return tarjeta(e, p as PayloadTarjeta, comun);
    case "secreto_estado": {
      const id = str(p.cajita_id);
      const est = str(p.estado);
      const huerfanos = { ...e.huerfanos };
      delete huerfanos[id];
      e = { ...e, huerfanos };
      return cambiar<ItemSecreto>(e, claveSec(id), (s) =>
        est === "entregada"
          ? { ...s, st: "guardado", token: null, error: undefined }
          : est === "cancelada"
            ? { ...s, st: "cancelado", token: null, error: undefined }
            : { ...s, error: "No se pudo entregar" },
      );
    }
    default:
      return poner(e, { clase: "nota", clave: `seq:${r.seq}`, tipo: r.tipo, texto: str(p.texto) || r.texto, ...comun });
  }
}

/** ¿Ese turno ya tiene un mensaje de Naru cerrado con el mismo texto? */
function yaCerrado(e: EstadoChat, turno: string, texto: string): boolean {
  return Object.values(e.items).some((i) => i.clase === "mensaje" && i.quien === "naru" && !i.provisional && i.turno === turno && i.texto === texto);
}

function tarjeta(e: EstadoChat, p: PayloadTarjeta, comun: { seq: number; turno?: string; creado?: string }): EstadoChat {
  const q = p as Record<string, unknown>;
  if (p.clase === "aprobacion" && str(q.solicitud_id)) {
    const id = str(q.solicitud_id);
    if (e.items[claveApr(id)]) return e;
    return poner(e, {
      clase: "aprobacion",
      clave: claveApr(id),
      id,
      texto: str(q.texto),
      irreversible: q.irreversible === true,
      acciones: Array.isArray(q.acciones) ? q.acciones.map(String) : ["aprobar", "rechazar"],
      st: "pend",
      ...comun,
    });
  }
  if (p.clase === "necesito" && str(q.cajita_id)) {
    const id = str(q.cajita_id);
    if (e.items[claveSec(id)]) return e;
    const h = e.huerfanos[id];
    const huerfanos = { ...e.huerfanos };
    delete huerfanos[id];
    return poner(
      { ...e, huerfanos },
      { clase: "secreto", clave: claveSec(id), id, solicitudId: str(q.solicitud_id) || null, texto: str(q.texto), etiqueta: h?.etiqueta ?? "", token: h?.token ?? null, campo: h?.campo ?? "valor", ...h, st: "pide", ...comun },
    );
  }
  if (p.clase === "siguiente" && Array.isArray(q.opciones)) {
    const opciones = q.opciones.map(String);
    // La misma tarjeta repetida por el doble cierre de un diario viejo.
    if (comun.turno && Object.values(e.items).some((i) => i.clase === "opciones" && i.turno === comun.turno && i.opciones.join("\u0000") === opciones.join("\u0000"))) return e;
    return poner(e, { clase: "opciones", clave: `seq:${comun.seq}`, opciones: q.opciones.map(String), ...comun });
  }
  return poner(e, { clase: "nota", clave: `seq:${comun.seq}`, tipo: p.clase, texto: str(q.texto) || str(q.titulo), ...comun });
}

function enVivo(e: EstadoChat, ev: EventoChat, ahora?: number): EstadoChat {
  switch (ev.tipo) {
    case "tarea":
    case "paso":
    case "fotograma":
      return e; // del navegador (`estado/navegadorReal.ts`), no del hilo
    case "delta":
    case "snapshot": {
      const { turno, texto } = ev.datos;
      const n = numero(ev.datos.n);
      const clave = n ? claveSeg(turno, n) : claveProv(turno);
      const previo = e.items[clave] as ItemMensaje | undefined;
      // Segmento ya cerrado: un delta o snapshot tardío no reabre la burbuja.
      if (previo && !previo.provisional) return e;
      const completo = ev.tipo === "delta" ? ev.datos.completo : undefined;
      const nuevo = ev.tipo === "snapshot" ? texto : typeof completo === "string" ? completo : (previo?.texto ?? "") + texto;
      if (previo && previo.texto === nuevo) return e;
      const creado = previo?.creado ?? (ahora !== undefined ? new Date(ahora).toISOString() : undefined);
      // Llega texto: la herramienta de antes ya acabó (la píldora pasa a «Escribiendo»).
      const e2 = { ...e, turno: { id: turno, paso: null } };
      return poner(e2, { clase: "mensaje", clave, seq: null, quien: "naru", texto: nuevo, uid: null, provisional: true, envio: "hecho", turno, creado });
    }
    case "estado":
      return { ...e, turno: { id: ev.datos.turno, paso: ev.datos.paso || ev.datos.herramienta || null } };
    case "secreto": {
      const { cajita_id: id, token } = ev.datos;
      const etiqueta = str(ev.datos.etiqueta);
      const campos = Array.isArray(ev.datos.campos) ? ev.datos.campos : [];
      const elegido = campos.find(c => c && c.secreto !== false) ?? campos[0];
      const campo = str(elegido?.nombre) || "valor";
      const hasta = Date.parse(ev.datos.caduca_en ?? "");
      const formato: Verificacion = {
        codigo: elegido?.otp ? (elegido.numerico ? "numerico" : "alfanumerico") : undefined,
        caduca: Number.isFinite(hasta) ? hasta : undefined,
        host: str(ev.datos.host) || undefined,
      };
      const s = e.items[claveSec(id)] as ItemSecreto | undefined;
      if (s) return s.st === "pide" ? cambiar<ItemSecreto>(e, claveSec(id), (x) => ({ ...x, ...formato, token, campo, etiqueta: etiqueta || x.etiqueta })) : e;
      return { ...e, huerfanos: { ...e.huerfanos, [id]: { token, etiqueta, campo, ...formato } } };
    }
    case "bandeja":
    case "conexion":
    case "cambio":
    case "actualizacion":
      return e; // lo lee `estado/real.tsx`: no es del hilo
    default:
      return persistido(e, ev.datos);
  }
}

export function reducir(e: EstadoChat, a: AccionChat): EstadoChat {
  switch (a.tipo) {
    case "historial": {
      let s = a.eventos.reduce(persistido, e);
      s = { ...s, ultimoSeq: Math.max(s.ultimoSeq, a.ultimoSeq) };
      if (a.antes !== undefined && !a.eventos.some((r) => typeof r.seq === "number" && r.seq < (a.antes as number))) s = { ...s, sinAnteriores: true };
      return s;
    }
    case "sse":
      return enVivo(e, a.evento, a.ahora);
    case "local":
      if (e.items[claveUid(a.uid)]) return e;
      return poner(e, { clase: "mensaje", clave: claveUid(a.uid), seq: null, quien: "yo", texto: a.texto, creado: new Date(a.ahora).toISOString(), uid: a.uid, provisional: false, envio: "enviando", ...conAdjuntos(a.adjuntos ?? []) });
    case "enviado": {
      const s = cambiar<ItemMensaje>(e, claveUid(a.uid), (m) => ({ ...m, seq: a.seq, envio: "hecho" }));
      return { ...s, vistos: { ...s.vistos, [a.seq]: true }, ultimoSeq: Math.max(s.ultimoSeq, a.seq) };
    }
    case "fallo_envio":
      return cambiar<ItemMensaje>(e, claveUid(a.uid), (m) => (m.envio === "hecho" ? m : { ...m, envio: a.descartado ? "error" : "en_cola" }));
    case "aprobacion": {
      const r = a.respuesta;
      return cambiar<ItemAprobacion>(e, claveApr(a.id), (x) => {
        const limpio = { ...x, hasta: undefined, nota: undefined, error: undefined };
        switch (r.estado) {
          case "pendiente_deshacer":
            return { ...limpio, st: "cuenta", hasta: a.ahora + (r.segundos ?? VENTANA_DESHACER_MS / 1000) * 1000 };
          case "ejecutada":
            return { ...limpio, st: r.decision === "rechazar" ? "rechazada" : "hecha" };
          case "ya_ejecutada":
            return { ...limpio, st: x.st === "rechazada" ? "rechazada" : "hecha" };
          case "cancelada":
            return { ...limpio, st: "pend", nota: "No ha salido nada · sigue esperando tu aprobación" };
          case "caducada":
            return { ...limpio, st: "anulada", nota: "Aprobación caducada" };
          case "pendiente":
            return { ...limpio, st: "pend", nota: "Sigue esperando tu aprobación" };
          case "fallida":
            return { ...limpio, st: "pend", error: "No se pudo hacer" };
          default:
            return x;
        }
      });
    }
    case "fallo_aprobacion":
      return cambiar<ItemAprobacion>(e, claveApr(a.id), (x) => ({ ...x, error: a.error }));
    case "secreto": {
      const r = a.respuesta;
      return cambiar<ItemSecreto>(e, claveSec(a.cajitaId), (s) =>
        r.ok && r.estado === "entregada"
          ? { ...s, st: "guardado", token: null, error: undefined }
          : r.ok && r.estado === "cancelada"
            ? { ...s, st: "cancelado", token: null, error: undefined }
            : { ...s, error: r.error ?? "No se pudo entregar" },
      );
    }
    case "reloj": {
      let s = e;
      for (const i of Object.values(e.items)) {
        if (i.clase === "aprobacion" && i.st === "cuenta" && (i.hasta ?? 0) <= a.ahora) {
          s = cambiar<ItemAprobacion>(s, i.clave, (x) => ({ ...x, st: "pend", hasta: undefined, nota: "Esperando confirmación del servidor" }));
        }
      }
      return s;
    }
    case "conectado": {
      const items: Record<string, ItemChat> = {};
      for (const [k, i] of Object.entries(e.items)) if (!(i.clase === "mensaje" && i.provisional)) items[k] = i;
      return { ...e, items, turno: null };
    }
    case "restaurar": {
      // si ya llegó algo del diario, eso manda; lo local (la cola) se queda encima
      if (Object.values(e.items).some((i) => i.seq !== null)) return e;
      const r = a.estado;
      const items = { ...r.items };
      let contador = r.contador;
      for (const i of Object.values(e.items).sort((x, y) => x.orden - y.orden)) items[i.clave] = { ...i, orden: ++contador };
      return { ...r, items, contador, vistos: { ...r.vistos, ...e.vistos }, ultimoSeq: Math.max(r.ultimoSeq, e.ultimoSeq) };
    }
    case "reiniciar":
      return estadoInicial();
  }
}

export type VistaChat = {
  items: ItemChat[];
  /** Naru está escribiendo (hay texto provisional) */
  escribiendo: boolean;
  /** el paso en curso («Mirando el correo») o null */
  estado: string | null;
  /** lo último es un mensaje mío y aún no hay respuesta («Pensando») */
  esperando: boolean;
  /** aprobaciones en cuenta atrás, la que vence más tarde primero */
  barras: string[];
  ultimoSeq: number;
  primerSeq: number | null;
  /** queda algo más atrás que pedir con `?antes=` */
  hayAnteriores: boolean;
};

type TareaChat = Pick<import("../datos/navegador").Tarea, "iniciada" | "control" | "estado">;

/* El orden de la última vista: un `delta` solo cambia el texto de un mensaje, y reordenar todo el
   hilo en cada token sobra. Si las claves y su `seq`/`orden` son los mismos, se reutiliza. */
let ordenPrevio: { items: Record<string, ItemChat>; claves: string[] } | null = null;

function ordenar(items: Record<string, ItemChat>): ItemChat[] {
  const p = ordenPrevio;
  if (p && p.items !== items) {
    let igual = true;
    let n = 0;
    for (const k in items) {
      n++;
      const a = items[k]!;
      const b = p.items[k];
      if (!b || a.seq !== b.seq || a.orden !== b.orden) {
        igual = false;
        break;
      }
    }
    if (igual && n === p.claves.length) {
      ordenPrevio = { items, claves: p.claves };
      return p.claves.map((k) => items[k]!);
    }
  } else if (p) return p.claves.map((k) => items[k]!);
  const lista = Object.values(items).sort((a, b) => {
    if (a.seq !== null && b.seq !== null) return a.seq - b.seq;
    if (a.seq !== null) return -1;
    if (b.seq !== null) return 1;
    // Lo que la secre aún escribe va al final: su `final` tendrá el `seq` más alto. Un mensaje mío
    // que sale entretanto va encima desde el principio, y no salta al confirmarse.
    const pa = a.clase === "mensaje" && a.provisional;
    const pb = b.clase === "mensaje" && b.provisional;
    if (pa !== pb) return pa ? 1 : -1;
    return a.orden - b.orden;
  });
  ordenPrevio = { items, claves: lista.map((i) => i.clave) };
  return lista;
}

export function vista(e: EstadoChat, tareas: readonly TareaChat[] = []): VistaChat {
  const items = ordenar(e.items);
  // El servidor registra el inicio de la tarea con precisión de segundos.
  const yo = [...items].reverse().find(i => i.clase === "mensaje" && i.quien === "yo");
  const desde = Math.floor(Date.parse(yo?.creado ?? "") / 1000) * 1000;
  const tarea = tareas.filter(t => t.iniciada >= desde).sort((a, b) => b.iniciada - a.iniciada)[0];
  const pausa = tarea && (tarea.control !== "naru" || tarea.estado !== "trabajando");
  const tarjeta = yo && items.some(i => i.orden > yo.orden && (i.clase === "secreto" || i.clase === "aprobacion"));
  const escribiendo = !pausa && items.some((i) => i.clase === "mensaje" && i.provisional);
  const ultimoMensaje = [...items].reverse().find((i): i is ItemMensaje => i.clase === "mensaje");
  const esperando = !tarea && !tarjeta && !escribiendo && ultimoMensaje?.quien === "yo" && (ultimoMensaje.envio === "hecho" || ultimoMensaje.envio === "enviando");
  const barras = items
    .filter((i): i is ItemAprobacion => i.clase === "aprobacion" && i.st === "cuenta")
    .sort((a, b) => (b.hasta ?? 0) - (a.hasta ?? 0))
    .map((i) => i.id);
  const hayAnteriores = e.primerSeq !== null && e.primerSeq > 1 && !e.sinAnteriores;
  return { items, escribiendo, estado: pausa ? null : e.turno?.paso ?? null, esperando, barras, ultimoSeq: e.ultimoSeq, primerSeq: e.primerSeq, hayAnteriores };
}

export function segundosRestantes(hasta: number | undefined, ahora: number): number {
  return Math.max(0, Math.ceil(((hasta ?? 0) - ahora) / 1000));
}
