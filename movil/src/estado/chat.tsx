import * as Haptics from "expo-haptics";
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";

import type { ItemAprobacion } from "../api/chat";
import { APROBACIONES, ORDEN_APROBACIONES, type Aprobacion, type IdAprobacion } from "../datos/demo";
import { aprobacionDeItem, fichaDeItem } from "./adaptar";
import { mismaLista } from "./estable";
import { useAhoraReal, useChatReal } from "./real";

/**
 * Estado del chat de la demo. Cada aprobación irreversible lleva su propia ficha con `hasta`
 * (I-01, X-05): la cuenta sale de la hora, no de los fotogramas, y deshacer una no toca otra.
 */

export const VENTANA_DESHACER_MS = 10_000;

/** «anulada»: la anuló parar la tarea; no es un rechazo tuyo. */
export type EstadoAprobacion = "pend" | "cuenta" | "hecha" | "rechazada" | "anulada";

export type FichaAprobacion = {
  st: EstadoAprobacion;
  texto: string;
  editada: boolean;
  /** solo en «cuenta» */
  hasta?: number;
  /** nota temporal de la fila del hilo (I-03) */
  nota?: string;
  /** «Recuperar» durante 6 s tras rechazar (I-05) */
  recuperable?: boolean;
};

/** El secreto nunca vive aquí: solo su estado. El valor se queda en el campo y se borra al salir. */
export type EstadoSecreto = "pide" | "cancelado" | "guardado";

export type MensajeExtra = { id: number; quien: "yo" | "naru"; texto: string };

type Ctx = {
  /** textos de cada aprobación (hoy, los de la demo) */
  aprobaciones: typeof APROBACIONES;
  fichas: Record<IdAprobacion, FichaAprobacion>;
  pendientes: IdAprobacion[];
  indice: number;
  setIndice: (i: number) => void;
  irA: (id: IdAprobacion) => void;
  decidir: (id: IdAprobacion, si: boolean) => void;
  deshacer: (id: IdAprobacion) => void;
  recuperar: (id: IdAprobacion) => void;
  editar: (id: IdAprobacion, texto: string) => void;
  /** ids en cuenta atrás, el más reciente primero */
  barras: IdAprobacion[];
  secreto: EstadoSecreto;
  setSecreto: (s: EstadoSecreto) => void;
  github: "hecho" | "deshecho";
  deshacerGithub: () => void;
  extras: MensajeExtra[];
  escribiendo: boolean;
  estado: string | null;
  enviar: (texto: string) => void;
  parar: () => void;
  /** demo del navegador: vuelve a pedir estas aprobaciones, al principio del mazo */
  reponer: (ids: IdAprobacion[]) => void;
  /** parar una tarea anula sus aprobaciones y quita su barra de Deshacer sin enviar nada */
  anular: (ids: IdAprobacion[]) => void;
};

const ChatCtx = createContext<Ctx | null>(null);

/**
 * Lo que pintan el mazo, las barras de Deshacer y las filas de aprobación del hilo. Lo da la demo
 * (`ChatProvider`) o, dentro de él, el backend (`ChatRealProvider`): el más cercano manda.
 */
export type Aprobaciones = {
  aprobaciones: Readonly<Record<string, Aprobacion>>;
  fichas: Readonly<Record<string, FichaAprobacion>>;
  pendientes: string[];
  indice: number;
  setIndice: (i: number) => void;
  irA: (id: string) => void;
  decidir: (id: string, si: boolean) => void;
  deshacer: (id: string) => void;
  recuperar: (id: string) => void;
  /** ids en cuenta atrás */
  barras: string[];
};
const AprobacionesCtx = createContext<Aprobaciones | null>(null);
/** Reloj de las barras de Deshacer, aparte: solo lo leen las cuentas atrás de las barras y de su fila (I7). */
const AhoraDeshacerCtx = createContext<number>(0);

/** El id de una aprobación del chat, si lo es. El navegador las nombra con `string` (contrato §2). */
export function idAprobacion(id: string | undefined): IdAprobacion | null {
  return id && Object.prototype.hasOwnProperty.call(APROBACIONES, id) ? (id as IdAprobacion) : null;
}

function fichasIniciales(): Record<IdAprobacion, FichaAprobacion> {
  const f = {} as Record<IdAprobacion, FichaAprobacion>;
  for (const id of Object.keys(APROBACIONES) as IdAprobacion[]) f[id] = { st: "pend", texto: APROBACIONES[id].cita ?? "", editada: false };
  return f;
}

export function ChatProvider({ children }: { children: ReactNode }) {
  const [fichas, setFichas] = useState(fichasIniciales);
  const [pendientes, setPendientes] = useState<IdAprobacion[]>([...ORDEN_APROBACIONES]);
  const [indice, setIndiceRaw] = useState(0);
  const [ahora, setAhora] = useState(() => Date.now());
  const [orden, setOrden] = useState<IdAprobacion[]>([]);
  const [secreto, setSecreto] = useState<EstadoSecreto>("pide");
  const [github, setGithub] = useState<"hecho" | "deshecho">("hecho");
  const [extras, setExtras] = useState<MensajeExtra[]>([]);
  const [escribiendo, setEscribiendo] = useState(false);
  const [estado, setEstado] = useState<string | null>(null);
  const timers = useRef<ReturnType<typeof setTimeout>[]>([]);
  const nextId = useRef(1);

  const later = useCallback((fn: () => void, ms: number) => {
    timers.current.push(setTimeout(fn, ms));
  }, []);
  useEffect(() => () => timers.current.forEach(clearTimeout), []);

  const patch = useCallback((id: IdAprobacion, p: Partial<FichaAprobacion>) => {
    setFichas((f) => ({ ...f, [id]: { ...f[id], ...p } }));
  }, []);

  const setIndice = useCallback((i: number) => setIndiceRaw(i), []);

  const barras = useMemo(() => orden.filter((id) => fichas[id].st === "cuenta"), [orden, fichas]);

  /* reloj de las barras: solo corre mientras hay alguna */
  useEffect(() => {
    if (!barras.length) return;
    const iv = setInterval(() => setAhora(Date.now()), 200);
    return () => clearInterval(iv);
  }, [barras.length]);

  /* vencimiento por `hasta` */
  useEffect(() => {
    for (const id of barras) {
      const h = fichas[id].hasta ?? 0;
      if (ahora >= h) {
        patch(id, { st: "hecha", hasta: undefined });
        setOrden((o) => o.filter((x) => x !== id));
        Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success).catch(() => {});
      }
    }
  }, [ahora, barras, fichas, patch]);

  const quitarDePendientes = useCallback((id: IdAprobacion) => {
    setPendientes((p) => {
      const n = p.filter((x) => x !== id);
      setIndiceRaw((i) => Math.max(0, Math.min(i, n.length - 1)));
      return n;
    });
  }, []);

  const volverAPendientes = useCallback((id: IdAprobacion) => {
    setPendientes((p) => [id, ...p.filter((x) => x !== id)]);
    setIndiceRaw(0);
  }, []);

  const decidir = useCallback(
    (id: IdAprobacion, si: boolean) => {
      const a = APROBACIONES[id];
      quitarDePendientes(id);
      if (!si) {
        patch(id, { st: "rechazada", recuperable: true });
        later(() => patch(id, { recuperable: false }), 6000);
        return;
      }
      Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Medium).catch(() => {});
      if (a.irreversible) {
        const hasta = Date.now() + VENTANA_DESHACER_MS;
        patch(id, { st: "cuenta", hasta });
        setOrden((o) => [id, ...o.filter((x) => x !== id)]);
        setAhora(Date.now());
      } else {
        patch(id, { st: "hecha" });
      }
    },
    [fichas, later, patch, quitarDePendientes],
  );

  const deshacer = useCallback(
    (id: IdAprobacion) => {
      setFichas((f) => {
        if (f[id].st !== "cuenta") return f;
        return { ...f, [id]: { ...f[id], st: "pend", hasta: undefined, nota: "No ha salido nada · sigue esperando tu aprobación" } };
      });
      setOrden((o) => o.filter((x) => x !== id));
      volverAPendientes(id);
      later(() => patch(id, { nota: undefined }), 3000);
    },
    [later, patch, volverAPendientes],
  );

  const recuperar = useCallback(
    (id: IdAprobacion) => {
      patch(id, { st: "pend", recuperable: false });
      volverAPendientes(id);
    },
    [patch, volverAPendientes],
  );

  const irA = useCallback(
    (id: IdAprobacion) => {
      const i = pendientes.indexOf(id);
      if (i >= 0) setIndiceRaw(i);
    },
    [pendientes],
  );

  const editar = useCallback(
    (id: IdAprobacion, texto: string) => {
      setFichas((f) => (f[id].texto === texto ? f : { ...f, [id]: { ...f[id], texto, editada: true } }));
    },
    [],
  );


  const enviar = useCallback(
    (texto: string) => {
      const v = texto.trim();
      if (!v) return;
      setExtras((e) => [...e, { id: nextId.current++, quien: "yo", texto: v }]);
      setEstado("Pensando");
      later(() => setEscribiendo(true), 300);
      later(() => {
        setEscribiendo(false);
        setEstado(null);
        setExtras((e) => [...e, { id: nextId.current++, quien: "naru", texto: "Lo miro y te digo." }]);
      }, 1800);
    },
    [later],
  );

  const parar = useCallback(() => {
    timers.current.forEach(clearTimeout);
    timers.current = [];
    setEscribiendo(false);
    setEstado(null);
  }, []);

  const reponer = useCallback((ids: IdAprobacion[]) => {
    setFichas((f) => {
      const n = { ...f };
      for (const id of ids) n[id] = { ...f[id], st: "pend", hasta: undefined, nota: undefined, recuperable: false };
      return n;
    });
    setOrden((o) => o.filter((x) => !ids.includes(x)));
    setPendientes((p) => [...ids, ...p.filter((x) => !ids.includes(x))]);
    setIndiceRaw(0);
  }, []);

  const anular = useCallback((ids: IdAprobacion[]) => {
    setFichas((f) => {
      const n = { ...f };
      for (const id of ids) n[id] = { ...f[id], st: "anulada", hasta: undefined, nota: undefined, recuperable: false };
      return n;
    });
    setOrden((o) => o.filter((x) => !ids.includes(x)));
    setPendientes((p) => {
      const n = p.filter((x) => !ids.includes(x));
      setIndiceRaw((i) => Math.max(0, Math.min(i, n.length - 1)));
      return n;
    });
  }, []);

  const value = useMemo<Ctx>(
    () => ({
      aprobaciones: APROBACIONES,
      fichas,
      pendientes,
      indice,
      setIndice,
      irA,
      decidir,
      deshacer,
      recuperar,
      editar,
      barras,
      secreto,
      setSecreto,
      github,
      deshacerGithub: () => setGithub("deshecho"),
      extras,
      escribiendo,
      estado,
      enviar,
      parar,
      reponer,
      anular,
    }),
    [
      fichas,
      pendientes,
      indice,
      setIndice,
      irA,
      decidir,
      deshacer,
      recuperar,
      editar,
      barras,
      secreto,
      github,
      extras,
      escribiendo,
      estado,
      enviar,
      parar,
      reponer,
      anular,
    ],
  );
  const delMazo = useMemo<Aprobaciones>(() => {
    const con = (f: (id: IdAprobacion) => void) => (id: string) => {
      const x = idAprobacion(id);
      if (x) f(x);
    };
    return {
      aprobaciones: APROBACIONES,
      fichas,
      pendientes,
      indice,
      setIndice,
      irA: con(irA),
      decidir: (id, si) => con((x) => decidir(x, si))(id),
      deshacer: con(deshacer),
      recuperar: con(recuperar),
      barras,
    };
  }, [fichas, pendientes, indice, setIndice, irA, decidir, deshacer, recuperar, barras]);
  return (
    <ChatCtx.Provider value={value}>
      <AprobacionesCtx.Provider value={delMazo}>
        <AhoraDeshacerCtx.Provider value={ahora}>{children}</AhoraDeshacerCtx.Provider>
      </AprobacionesCtx.Provider>
    </ChatCtx.Provider>
  );
}

/**
 * Las aprobaciones reales (`useChatReal`) con la forma de las de la demo. Va dentro de `ChatProvider`:
 * la demo del navegador sigue leyendo `useChat()`; el mazo, las barras y las filas, esto.
 * Aprobar pide al backend y la cuenta atrás sale de su `hasta`; sin «Ver y editar» ni «Recuperar».
 */
export function ChatRealProvider({ children }: { children: ReactNode }) {
  const r = useChatReal();
  const ahora = useAhoraReal(r.barras.length > 0);
  const { aprobar, rechazar, deshacer: deshacerReal } = r;
  const [indice, setIndiceRaw] = useState(0);
  /* un `delta` crea una lista nueva con las mismas aprobaciones: se conserva la anterior para no
     repintar a quien lee `useAprobaciones` (el mazo, las barras, las filas) con cada token */
  const previas = useRef<readonly ItemAprobacion[] | null>(null);
  const items = useMemo(() => {
    const nuevas = mismaLista(previas.current, r.items.filter((i): i is ItemAprobacion => i.clase === "aprobacion"));
    previas.current = nuevas;
    return nuevas;
  }, [r.items]);
  const barrasPrevias = useRef<readonly string[] | null>(null);
  const barras = useMemo(() => {
    const nuevas = mismaLista(barrasPrevias.current, r.barras);
    barrasPrevias.current = nuevas;
    return nuevas as string[];
  }, [r.barras]);
  const valor = useMemo<Aprobaciones>(() => {
    const aprobaciones: Record<string, Aprobacion> = {};
    const fichas: Record<string, FichaAprobacion> = {};
    for (const i of items) {
      aprobaciones[i.id] = aprobacionDeItem(i);
      fichas[i.id] = fichaDeItem(i);
    }
    const pendientes = items.filter((i) => i.st === "pend").map((i) => i.id);
    return {
      aprobaciones,
      fichas,
      pendientes,
      indice: Math.max(0, Math.min(indice, pendientes.length - 1)),
      setIndice: setIndiceRaw,
      irA: (id) => {
        const i = pendientes.indexOf(id);
        if (i >= 0) setIndiceRaw(i);
      },
      decidir: (id, si) => {
        if (si) Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Medium).catch(() => {});
        void (si ? aprobar(id) : rechazar(id));
      },
      deshacer: (id) => void deshacerReal(id),
      recuperar: () => {},
      barras,
    };
  }, [items, indice, aprobar, rechazar, deshacerReal, barras]);
  return (
    <AprobacionesCtx.Provider value={valor}>
      <AhoraDeshacerCtx.Provider value={ahora}>{children}</AhoraDeshacerCtx.Provider>
    </AprobacionesCtx.Provider>
  );
}

export function useAprobaciones(): Aprobaciones {
  const c = useContext(AprobacionesCtx);
  if (!c) throw new Error("useAprobaciones fuera de ChatProvider");
  return c;
}

export function useChat(): Ctx {
  const c = useContext(ChatCtx);
  if (!c) throw new Error("useChat fuera de ChatProvider");
  return c;
}

/** La hora de las barras de Deshacer; corre cada 200 ms solo mientras hay alguna. */
export function useAhoraDeshacer(): number {
  return useContext(AhoraDeshacerCtx);
}

export function segundosRestantes(hasta: number | undefined, ahora: number): number {
  return Math.max(0, Math.ceil(((hasta ?? 0) - ahora) / 1000));
}
