import * as Haptics from "expo-haptics";
import { createContext, useCallback, useContext, useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from "react";

import type { IdAprobacion } from "../datos/demo";
import {
  APROBACION_TAREA,
  APROBACIONES_PASADAS,
  CREDENCIALES_DEMO,
  CUENTAS_DEMO,
  ESCENAS,
  escena as escenaDe,
  NOMBRE_NAVEGADOR,
  OBJETIVOS_DEMO,
  ORDENADOR_DEMO,
  TAREAS_RECIENTES,
  type Credencial,
  type Cuenta,
  type IdNavegador,
  type Objetivo,
  type Ordenador,
  type TareaReciente,
  type FotoDemo,
  TAMANO_FOTO,
  FRASES,
  GUION,
  ID_COLA,
  ID_TAREA,
  nombreSitio,
  TAREA_BASE,
  TAREA_COLA,
  tareaViva,
  type Conexion,
  type Escena,
  type Fotograma,
  type IdEscena,
  type Necesidad,
  type Paso,
  type Tarea,
} from "../datos/navegador";
import { idAprobacion, useChat } from "./chat";
import { useDemo } from "./demo";
import { useNavegadorReal, type NavegadorRealValor } from "./real";

/**
 * Estado del navegador en tu ordenador, aparte del chat. Las pantallas lo leen con los hooks de abajo
 * (`useTareas`, `useTarea(id)`, `useTareaViva`, `useFotograma(id)`, `usePasos(id)`, `useAhora`…) y
 * actúan con `useAccionesNavegador()`; nunca por posición ni con la API de la demo. Un proveedor real
 * solo tiene que dar los mismos tres contextos: estado, acciones y reloj.
 *
 * Este es el de la demo: un guion de escenas (datos/navegador.ts) recorre una tarea en el Racó con
 * otra en cola detrás. El menú de demo (`useDemoNavegador`) salta a cualquier escena y la deja
 * quieta, así cada estado se puede capturar igual cada vez. El reloj (`ahora`) solo corre mientras
 * se reproduce el guion: con el guion quieto, «Hace 12 s» sigue en 12 s y Miga se queda en «Hecha».
 */

export type PoseMiga = "reposo" | "trabajando" | "esperandote" | "hecho" | "sinconexion";

/** Lo que muestra la cabecera según §4.1. */
export type CabeceraNavegador = { pose: PoseMiga; linea: string | null; acento: boolean; anillo: boolean };

export type Recibo = { texto: string; en: number };
export type AprobacionPasada = (typeof APROBACIONES_PASADAS)[number];
export type CuentaConIlus = (typeof CUENTAS_DEMO)[number];

/** Estado: cambia con los datos, nunca con el reloj. */
export type EstadoNavegador = {
  /** hay un hilo del navegador en pantalla (en la demo, la variante «navegador» del chat) */
  activo: boolean;
  /** clave opaca que cambia cuando el estado salta de golpe: el chat vuelve al final y el mazo a su primera pieza */
  revision: string;
  /** todas las tareas en marcha o recién cerradas, en el orden del hilo */
  tareas: Tarea[];
  /** la primera tarea viva (trabajando o esperándote), si hay */
  tareaViva: Tarea | null;
  /** la primera tarea que espera turno, si hay */
  tareaEnCola: Tarea | null;
  /** tareas paradas antes de volver a intentarlo: se quedan en el hilo */
  anteriores: Tarea[];
  pasos: Record<string, Paso[]>;
  /** último fotograma de cada tarea; sin entrada o `null` = sin imagen */
  fotogramas: Record<string, Fotograma | null>;
  conexion: Conexion;
  /** preguntas ya contestadas, por id de necesidad: se quedan en el hilo con su check */
  respuestas: Record<string, { n: Necesidad; r: string }>;
  /** aprobaciones del mazo que Naru pide ahora en el hilo del navegador */
  aprobaciones: string[];
  /** una tarea acaba de terminar (2 s): Miga contenta y luego reposo (§4.1) */
  hechaReciente: boolean;
  /** cuántas veces has devuelto el control: la primera sale «Devolver no aprueba nada» */
  devoluciones: number;
  /** recibos de lo irreversible que has tocado tú con el control */
  recibos: Recibo[];
  nombreOrdenador: string;
  /** capacidades de la app; `navegador_en_vivo: false` = solo vista previa («Pronto») */
  capacidades: { navegador_en_vivo: boolean };
  ordenador: Ordenador;
  nombresNavegador: Record<IdNavegador, string>;
  cuentas: CuentaConIlus[];
  credenciales: Credencial[];
  recientes: TareaReciente[];
  aprobacionesPasadas: AprobacionPasada[];
};

/** Acciones: el objeto no cambia nunca, así quien solo actúa no se vuelve a pintar. */
export type AccionesNavegador = {
  parar: (tareaId: string) => void;
  reintentar: (tareaId: string) => void;
  /** la necesidad queda resuelta; `respuesta` para las preguntas */
  resolver: (n: Necesidad, respuesta?: string) => void;
  reintentarConexion: () => void;
  /** control, como POST /api/tareas/<id>/control: tomar (tras Face ID si hace falta), devolver y «Sí, sigue» desde «nadie» */
  tomarControl: (tareaId: string) => void;
  devolverControl: (tareaId: string) => void;
  seguirNaru: (tareaId: string) => void;
  /** Naru vuelve a pedir el secreto de esa tarea en el chat */
  pedirSecreto: (tareaId: string) => void;
  dejarRecibo: (texto: string) => void;
  setNombreOrdenador: (n: string) => void;
  setNavegadorEnVivo: (v: boolean) => void;
  borrarCredencial: (id: string) => void;
  /** «Deshacer» tras borrar: vuelve a la lista */
  restaurarCredencial: (id: string) => void;
  /** botones irreversibles de un fotograma (modo tú) */
  objetivos: (f: Fotograma) => Objetivo[];
};

/** Solo para el menú de demo (Apariencia › DemoPantalla). */
export type DemoNavegador = {
  escena: Escena;
  escenas: Escena[];
  reproduciendo: boolean;
  ir: (id: IdEscena, reproducir?: boolean) => void;
  /** ids de la tarea del Racó y de la de la cola, para abrir su pantalla */
  ids: { tarea: string; cola: string };
};

export type { Cuenta };

const EstadoCtx = createContext<EstadoNavegador | null>(null);
const AccionesCtx = createContext<AccionesNavegador | null>(null);
const AhoraCtx = createContext<number>(0);
const DemoCtx = createContext<DemoNavegador | null>(null);

const SIN_PASOS: Paso[] = [];
const SIN_APROBACIONES: string[] = [];

/** «Sin conexión desde las 18:40» de la línea de tiempo de la demo. */
function hoyA(h: number, m: number): number {
  const d = new Date();
  d.setHours(h, m, 0, 0);
  return d.getTime();
}

function idTarea(intento: number) {
  return intento ? `${ID_TAREA}-${intento + 1}` : ID_TAREA;
}

export function NavegadorProvider({ children }: { children: ReactNode }) {
  const { variante } = useDemo();
  const { reponer, anular, fichas } = useChat();
  const activo = variante === "navegador";
  const [idEscena, setIdEscena] = useState<IdEscena>("abriendo");
  const [reproduciendo, setReproduciendo] = useState(false);
  const [t0, setT0] = useState(() => Date.now());
  const [ahora, setAhora] = useState(() => Date.now());
  /* fotograma en directo: cuántos han llegado y cuándo llegó el último */
  const [foto, setFoto] = useState(() => ({ n: 0, en: Date.now() }));
  const [respuestas, setRespuestas] = useState<Record<string, { n: Necesidad; r: string }>>({});
  const [intento, setIntento] = useState(0);
  const [anteriores, setAnteriores] = useState<Tarea[]>([]);
  const [colaParada, setColaParada] = useState(false);
  const [devoluciones, setDevoluciones] = useState(0);
  const [recibos, setRecibos] = useState<Recibo[]>([]);
  const [nombreOrdenador, setNombreOrdenador] = useState(ORDENADOR_DEMO.nombre);
  const [enVivo, setNavegadorEnVivo] = useState(true);
  const [credenciales, setCredenciales] = useState<Credencial[]>(CREDENCIALES_DEMO);
  const borradas = useRef(new Map<string, Credencial>());
  const e = escenaDe(idEscena);

  /* el temporizador de `resolver` se limpia al cambiar de escena, al parar y al desmontar (I4) */
  const tResolver = useRef<ReturnType<typeof setTimeout> | null>(null);
  useEffect(
    () => () => {
      if (tResolver.current) clearTimeout(tResolver.current);
    },
    [],
  );
  const ir = useCallback(
    (id: IdEscena, reproducir = false) => {
      if (tResolver.current) clearTimeout(tResolver.current);
      tResolver.current = null;
      const n = Date.now();
      setIdEscena(id);
      setReproduciendo(reproducir);
      setT0(n);
      setAhora(n);
      setFoto((f) => ({ ...f, en: n }));
      setColaParada(false);
      const ap = escenaDe(id).aprobaciones;
      if (ap?.length) reponer(ap);
    },
    [reponer],
  );

  /* reloj y fotogramas en directo */
  useEffect(() => {
    if (!activo || !reproduciendo) return;
    const iv = setInterval(() => setAhora(Date.now()), 1000);
    return () => clearInterval(iv);
  }, [activo, reproduciendo]);
  const directo = activo && !!e.foto && !e.edad && !(e.sensible && (e.control ?? "naru") === "naru") && e.conexion !== "sin_conexion" && e.control !== "nadie";
  useEffect(() => {
    if (!directo) return;
    // Demo del screencast: llega un fotograma nuevo cada 3 s, con su clic.
    const iv = setInterval(() => setFoto((f) => ({ n: f.n + 1, en: Date.now() })), 3000);
    return () => clearInterval(iv);
  }, [directo, idEscena]);

  /* avance del guion */
  const siguiente = useCallback(() => {
    const i = GUION.indexOf(idEscena);
    // Fuera del guion (dos a la vez, sin conexión), resolver vuelve a Entregas.
    const sig: IdEscena | undefined = i >= 0 ? GUION[i + 1] : "entregas";
    if (sig) ir(sig, reproduciendo);
  }, [idEscena, ir, reproduciendo]);
  useEffect(() => {
    if (!activo || !reproduciendo || !e.ms) return;
    const tm = setTimeout(siguiente, e.ms);
    return () => clearTimeout(tm);
  }, [activo, reproduciendo, e.ms, siguiente]);

  /*
   * La aprobación del mazo decide la tarea: «Entregar» pasa a entregando con su Deshacer, que al
   * vencer la deja hecha; «No entregar» la deja «No aprobada»; Deshacer vuelve a pedirla.
   */
  const st = fichas[APROBACION_TAREA].st;
  const visto = useRef<string | null>(null);
  useEffect(() => {
    visto.current = null;
  }, [idEscena]);
  useEffect(() => {
    if (!activo) return;
    if (idEscena === "aprobacion") {
      if (st === "pend") visto.current = "pend";
      else if (visto.current === "pend" && (st === "hecha" || st === "cuenta")) ir("entregando", reproduciendo);
      else if (visto.current === "pend" && st === "rechazada") ir("no_aprobada");
    } else if (idEscena === "entregando") {
      if (st === "cuenta") visto.current = "cuenta";
      else if (visto.current === "cuenta" && st === "hecha") ir("hecha", reproduciendo);
      else if (visto.current === "cuenta" && st === "pend") ir("aprobacion", reproduciendo);
    }
  }, [activo, idEscena, st, ir, reproduciendo]);

  /* tareas a partir de la escena: la del Racó (`a`) y la de la cola (`b`); fuera de aquí, una lista */
  const { a, b, pasosA } = useMemo(() => {
    const id = idTarea(intento);
    const sitio = TAREA_BASE.sitio;
    const pasosA: Paso[] = FRASES.slice(0, e.paso + 1).map((frase, i) => ({
      tarea_id: id,
      n: i + 1,
      frase,
      sitio,
      empezado: t0 - (e.paso - i) * 4000,
      segundos: i < e.paso ? 4 : 0,
      resultado: i < e.paso ? "ok" : e.estado === "fallida" ? "error" : null,
      agente: "principal",
    }));
    const necesidad: Necesidad | null = e.necesidad
      ? {
          id: `${id}-${e.id}`,
          tarea_id: id,
          tipo: e.necesidad.tipo,
          texto: e.necesidad.texto,
          opciones: e.necesidad.opciones,
          app: e.necesidad.app,
          aprobacion_id: e.necesidad.aprobacion_id,
          caduca: t0 + e.necesidad.caducaMin * 60_000,
          recordar_en: e.necesidad.caducaMin >= 60 ? t0 + 30 * 60_000 : null,
        }
      : null;
    const a: Tarea = {
      ...TAREA_BASE,
      id,
      navegador: e.navegador ?? TAREA_BASE.navegador,
      estado: e.estado,
      control: e.control ?? "naru",
      paso_actual: pasosA[pasosA.length - 1] ?? null,
      necesidad,
      capacidades: { ver_en_directo: true, tomar_control: !e.compromiso },
      iniciada: t0 - e.paso * 4000,
      actualizada: t0,
      motivo: e.motivo,
    };
    const b: Tarea =
      e.cola === "trabajando" && !colaParada
        ? {
            ...TAREA_COLA,
            estado: "trabajando",
            cola: null,
            iniciada: t0,
            actualizada: t0,
            paso_actual: { tarea_id: ID_COLA, n: 1, frase: "Abriendo el campus…", sitio: TAREA_COLA.sitio, empezado: t0, segundos: 0, resultado: null, agente: "principal" },
          }
        : { ...TAREA_COLA, estado: colaParada ? "parada" : "en_cola", control: colaParada ? "nadie" : "naru", cola: colaParada ? null : 1 };
    return { a, b, pasosA };
  }, [e, t0, intento, colaParada]);

  const fotogramaA = useMemo((): Fotograma | null => {
    if (!e.foto) return null;
    return {
      tarea_id: a.id,
      id: `${e.id}-${foto.n}`,
      // Sensible con Naru al mando: sin url (contrato §3). Contigo al mando, se puede destapar.
      url: e.sensible && (e.control ?? "naru") === "naru" ? null : `demo:${e.foto}`,
      ...TAMANO_FOTO[e.foto],
      tomado: directo ? foto.en : t0 - (e.edad ?? 0) * 1000,
      sensible: !!e.sensible,
      cursor: e.cursor ?? null,
    };
  }, [e, a.id, foto, directo, t0]);

  const tareas = useMemo(() => [a, b], [a, b]);
  const pasos = useMemo(() => ({ [a.id]: pasosA, [b.id]: SIN_PASOS }), [a.id, b.id, pasosA]);
  const fotogramas = useMemo(() => ({ [a.id]: fotogramaA, [b.id]: null }), [a.id, b.id, fotogramaA]);
  const conexion = useMemo<Conexion>(() => (e.conexion === "sin_conexion" ? { estado: "sin_conexion", desde: hoyA(18, 40) } : { estado: "en_linea" }), [e.conexion]);

  /* «hecho» 2 s tras terminar; con el guion quieto el reloj no corre y se queda en hecho */
  const hechaReciente = tareas.some((t) => t.estado === "hecha" && ahora - t.actualizada < 2000);

  /* una tarea pasa a «te necesito» con la app abierta: un solo aviso háptico */
  const esperando = activo && tareas.some((t) => t.estado === "esperandote");
  const prevEsperando = useRef(esperando);
  useEffect(() => {
    if (esperando && !prevEsperando.current) {
      Haptics.notificationAsync(Haptics.NotificationFeedbackType.Warning).catch(() => {});
    }
    prevEsperando.current = esperando;
  }, [esperando]);

  /* ---------- acciones: implementaciones con el estado de este render, expuestas por un objeto fijo ---------- */

  const parar = (tareaId: string) => {
    Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Heavy).catch(() => {});
    if (tareaId === b.id) {
      setColaParada(true);
      return;
    }
    // Parar anula las aprobaciones de la tarea y su ventana de Deshacer (§2, «Parar»).
    const propias: IdAprobacion[] = [];
    const pedida = idAprobacion(a.necesidad?.aprobacion_id);
    if (pedida) propias.push(pedida);
    // Solo se anula si de verdad se pidió: en cuenta atrás, o pendiente en esta escena (I8).
    if (st === "cuenta" || (st === "pend" && e.aprobaciones?.includes(APROBACION_TAREA))) propias.push(APROBACION_TAREA);
    if (propias.length) anular([...new Set(propias)]);
    ir("parada");
  };
  const reintentar = (tareaId: string) => {
    if (tareaId === b.id) {
      setColaParada(false);
      return;
    }
    // «Volver a intentarlo» crea una tarea nueva, que empieza de cero.
    setAnteriores((x) => [...x, a]);
    setIntento((i) => i + 1);
    setRespuestas({});
    ir("abriendo", true);
  };
  const resolver = (n: Necesidad, respuesta?: string) => {
    if (respuesta !== undefined) setRespuestas((r) => ({ ...r, [n.id]: { n, r: respuesta } }));
    if (tResolver.current) clearTimeout(tResolver.current);
    tResolver.current = setTimeout(siguiente, respuesta !== undefined ? 700 : 300);
  };
  /* el control solo vale para la tarea viva del Racó (B2) */
  const esViva = (id: string) => id === a.id && tareaViva(a);
  const impl: AccionesNavegador = {
    parar,
    reintentar,
    resolver,
    reintentarConexion: () => ir("entregas", reproduciendo),
    tomarControl: (id) => {
      if (esViva(id) && a.capacidades.tomar_control) ir("tu", false);
    },
    devolverControl: (id) => {
      if (!esViva(id) || a.control !== "tu") return;
      setDevoluciones((d) => d + 1);
      ir("tras_devolver", reproduciendo);
    },
    seguirNaru: (id) => {
      if (esViva(id) && a.control === "nadie") ir("tras_devolver", reproduciendo);
    },
    pedirSecreto: (id) => {
      if (esViva(id)) ir("secreto");
    },
    dejarRecibo: (texto) => setRecibos((r) => [...r, { texto, en: Date.now() }]),
    setNombreOrdenador,
    setNavegadorEnVivo,
    borrarCredencial: (id) =>
      setCredenciales((cs) => {
        const c = cs.find((x) => x.id === id);
        if (c) borradas.current.set(id, c);
        return cs.filter((x) => x.id !== id);
      }),
    restaurarCredencial: (id) => {
      const c = borradas.current.get(id);
      if (!c) return;
      borradas.current.delete(id);
      setCredenciales((cs) => (cs.some((x) => x.id === id) ? cs : [...cs, c]));
    },
    objetivos: (f) => (f.url?.startsWith("demo:") ? (OBJETIVOS_DEMO[f.url.slice(5) as FotoDemo] ?? []) : []),
  };
  const ultimas = useRef(impl);
  useLayoutEffect(() => {
    ultimas.current = impl;
  });
  const acciones = useMemo<AccionesNavegador>(
    () => ({
      parar: (id) => ultimas.current.parar(id),
      reintentar: (id) => ultimas.current.reintentar(id),
      resolver: (n, r) => ultimas.current.resolver(n, r),
      reintentarConexion: () => ultimas.current.reintentarConexion(),
      tomarControl: (id) => ultimas.current.tomarControl(id),
      devolverControl: (id) => ultimas.current.devolverControl(id),
      seguirNaru: (id) => ultimas.current.seguirNaru(id),
      pedirSecreto: (id) => ultimas.current.pedirSecreto(id),
      dejarRecibo: (texto) => ultimas.current.dejarRecibo(texto),
      setNombreOrdenador: (n) => ultimas.current.setNombreOrdenador(n),
      setNavegadorEnVivo: (v) => ultimas.current.setNavegadorEnVivo(v),
      borrarCredencial: (id) => ultimas.current.borrarCredencial(id),
      restaurarCredencial: (id) => ultimas.current.restaurarCredencial(id),
      objetivos: (f) => ultimas.current.objetivos(f),
    }),
    [],
  );

  const estado = useMemo<EstadoNavegador>(
    () => ({
      activo,
      revision: idEscena,
      tareas,
      tareaViva: tareas.find(tareaViva) ?? null,
      tareaEnCola: tareas.find((t) => t.estado === "en_cola") ?? null,
      anteriores,
      pasos,
      fotogramas,
      conexion,
      respuestas,
      aprobaciones: e.aprobaciones ?? SIN_APROBACIONES,
      hechaReciente,
      devoluciones,
      recibos,
      nombreOrdenador,
      capacidades: { navegador_en_vivo: enVivo },
      ordenador: ORDENADOR_DEMO,
      nombresNavegador: NOMBRE_NAVEGADOR,
      cuentas: CUENTAS_DEMO,
      credenciales,
      recientes: TAREAS_RECIENTES,
      aprobacionesPasadas: APROBACIONES_PASADAS,
    }),
    [activo, idEscena, tareas, anteriores, pasos, fotogramas, conexion, respuestas, e.aprobaciones, hechaReciente, devoluciones, recibos, nombreOrdenador, enVivo, credenciales],
  );

  const demo = useMemo<DemoNavegador>(
    () => ({ escena: e, escenas: ESCENAS, reproduciendo, ir, ids: { tarea: a.id, cola: b.id } }),
    [e, reproduciendo, ir, a.id, b.id],
  );

  return (
    <AccionesCtx.Provider value={acciones}>
      <EstadoCtx.Provider value={estado}>
        <DemoCtx.Provider value={demo}>
          <AhoraCtx.Provider value={ahora}>{children}</AhoraCtx.Provider>
        </DemoCtx.Provider>
      </EstadoCtx.Provider>
    </AccionesCtx.Provider>
  );
}

/* ---------- proveedor real: el navegador de la secre por el SSE ---------- */

const SIN_TAREAS: Tarea[] = [];
const ORDENADOR_REAL: Ordenador = { id: "caja", nombre: "Tu ordenador", enlace: "", navegadores: { secre: "listo", helium: "listo", escritorio: "listo" } };
const ACCIONES_NULAS = {
  resolver: () => {},
  reintentarConexion: () => {},
  tomarControl: () => {},
  devolverControl: () => {},
  seguirNaru: () => {},
  pedirSecreto: () => {},
  dejarRecibo: () => {},
  setNombreOrdenador: () => {},
  setNavegadorEnVivo: () => {},
  borrarCredencial: () => {},
  restaurarCredencial: () => {},
  objetivos: () => [],
};

/**
 * Modo real (fases 2 y 3 del contrato): los mismos tres contextos que la demo, con las tareas, los
 * pasos y el fotograma que llegan por el chat (`estado/navegadorReal.ts`). Parar va a
 * `POST /api/tareas/<id>/parar` y «Volver a intentarlo» se lo pide otra vez en el chat. Lo que aún
 * no tiene backend (control, necesidades, credenciales) no hace nada y no se enseña.
 * Va dentro de `ChatRealProvider`; fuera de él (la demo) deja pasar el de la demo.
 */
export function NavegadorRealProvider({ children }: { children: ReactNode }) {
  const real = useNavegadorReal();
  if (!real) return <>{children}</>;
  return <NavegadorReal valor={real}>{children}</NavegadorReal>;
}

function NavegadorReal({ valor, children }: { valor: NavegadorRealValor; children: ReactNode }) {
  const { nav, conectado, instancia } = valor;
  const [desde, setDesde] = useState(() => Date.now());
  useEffect(() => {
    if (!conectado) setDesde(Date.now());
  }, [conectado]);
  /* «Hace 12 s»: el reloj solo corre mientras hay una tarea viva con imagen */
  const conFoto = nav.tareas.some((t) => tareaViva(t) && !!nav.fotogramas[t.id]);
  const [ahora, setAhora] = useState(() => Date.now());
  useEffect(() => {
    if (!conFoto) return;
    setAhora(Date.now());
    const iv = setInterval(() => setAhora(Date.now()), 1000);
    return () => clearInterval(iv);
  }, [conFoto]);
  const ultimo = useRef(valor);
  useLayoutEffect(() => {
    ultimo.current = valor;
  });
  const acciones = useMemo<AccionesNavegador>(
    () => ({
      ...ACCIONES_NULAS,
      parar: (id) => {
        void Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Medium).catch(() => {});
        void ultimo.current.parar(id).catch(() => {});
      },
      reintentar: () => void ultimo.current.reintentar().catch(() => {}),
    }),
    [],
  );
  const estado = useMemo<EstadoNavegador>(() => {
    const tareas = nav.tareas.length ? nav.tareas : SIN_TAREAS;
    const u = tareas[tareas.length - 1];
    return {
      activo: tareas.length > 0,
      revision: u ? `${u.id}:${u.estado}` : "",
      tareas,
      tareaViva: tareas.find(tareaViva) ?? null,
      tareaEnCola: tareas.find((t) => t.estado === "en_cola") ?? null,
      anteriores: SIN_TAREAS,
      pasos: nav.pasos,
      fotogramas: nav.fotogramas,
      conexion: conectado ? { estado: "en_linea" } : { estado: "sin_conexion", desde },
      respuestas: {},
      aprobaciones: SIN_APROBACIONES,
      hechaReciente: false,
      devoluciones: 0,
      recibos: [],
      nombreOrdenador: ORDENADOR_REAL.nombre,
      capacidades: { navegador_en_vivo: instancia?.capacidades.navegador_en_vivo === true },
      ordenador: ORDENADOR_REAL,
      nombresNavegador: NOMBRE_NAVEGADOR,
      cuentas: [],
      credenciales: [],
      recientes: [],
      aprobacionesPasadas: [],
    };
  }, [nav, conectado, desde, instancia]);
  return (
    <AccionesCtx.Provider value={acciones}>
      <EstadoCtx.Provider value={estado}>
        <AhoraCtx.Provider value={ahora}>{children}</AhoraCtx.Provider>
      </EstadoCtx.Provider>
    </AccionesCtx.Provider>
  );
}

/* ---------- hooks: lo único que leen las pantallas ---------- */

export function useEstadoNavegador(): EstadoNavegador {
  const c = useContext(EstadoCtx);
  if (!c) throw new Error("useEstadoNavegador fuera de NavegadorProvider");
  return c;
}

export function useAccionesNavegador(): AccionesNavegador {
  const c = useContext(AccionesCtx);
  if (!c) throw new Error("useAccionesNavegador fuera de NavegadorProvider");
  return c;
}

/** La hora para «Hace 12 s», la píldora de directo y lo que caduca. Solo la leen esas piezas (I7). */
export function useAhora(): number {
  return useContext(AhoraCtx);
}

/** Solo el menú de demo. */
export function useDemoNavegador(): DemoNavegador {
  const c = useContext(DemoCtx);
  if (!c) throw new Error("useDemoNavegador fuera de NavegadorProvider");
  return c;
}

export function useTareas(): Tarea[] {
  return useEstadoNavegador().tareas;
}

/** Una tarea en marcha o ya parada en este hilo, por id. */
export function useTarea(id: string | undefined): Tarea | null {
  const s = useEstadoNavegador();
  if (!id) return null;
  return s.tareas.find((t) => t.id === id) ?? s.anteriores.find((t) => t.id === id) ?? null;
}

export function useTareaViva(): Tarea | null {
  return useEstadoNavegador().tareaViva;
}

export function useTareaEnCola(): Tarea | null {
  return useEstadoNavegador().tareaEnCola;
}

export function useFotograma(tareaId: string | undefined): Fotograma | null {
  const f = useEstadoNavegador().fotogramas;
  return tareaId ? (f[tareaId] ?? null) : null;
}

export function usePasos(tareaId: string | undefined): Paso[] {
  const p = useEstadoNavegador().pasos;
  return tareaId ? (p[tareaId] ?? SIN_PASOS) : SIN_PASOS;
}

/** La tarea que conduce Naru ahora mismo, si hay: la que para el botón del compositor. */
export function useTareaConducida(): Tarea | null {
  const s = useEstadoNavegador();
  if (!s.activo || s.conexion.estado === "sin_conexion") return null;
  return s.tareas.find((t) => tareaViva(t) && t.control === "naru") ?? null;
}

/** Pose de Miga y etiqueta de la cabecera (§4.1). `null` si no hay hilo del navegador. */
export function useCabeceraNavegador(): CabeceraNavegador | null {
  const s = useEstadoNavegador();
  if (!s.activo) return null;
  if (s.conexion.estado === "sin_conexion") return { pose: "sinconexion", linea: "Sin conexión con tu ordenador", acento: false, anillo: false };
  const viva = s.tareaViva;
  if (viva) {
    const en = nombreSitio(viva.sitio).en;
    if (viva.necesidad) return { pose: "esperandote", linea: `Te necesito ${en}`, acento: true, anillo: false };
    if (viva.control === "tu") return { pose: "esperandote", linea: "Tienes el control", acento: false, anillo: false };
    if (viva.control === "nadie") return { pose: "esperandote", linea: "Nadie tiene el control", acento: false, anillo: false };
    return { pose: "trabajando", linea: viva.paso_actual?.frase ?? null, acento: false, anillo: true };
  }
  // Hecho: 2 s tras terminar, luego reposo (con el guion quieto se queda en hecho).
  if (s.hechaReciente) return { pose: "hecho", linea: null, acento: false, anillo: false };
  return { pose: "reposo", linea: null, acento: false, anillo: false };
}
