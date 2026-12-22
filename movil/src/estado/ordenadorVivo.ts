/**
 * Los hooks del estado del ordenador (§5) y de «Actualizar» (§6), con su versión de demo. La
 * lógica de qué enseñar vive en `estado/caidas.ts` y `estado/actualizar.ts`; aquí solo se pide,
 * se escucha el SSE y se simula la demo.
 */
import { useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";

import { buscarActualizacion, cambiarActualizacion, EsperaUnPoco, instalarActualizacion, NoLoTiene, reconectar, verActualizacion } from "../api/ordenador";
import { aplicarEvento, enMarcha, leerActualizacion, type Canal, type CasoCompat, type EstadoActualizacion, type Fase } from "./actualizar";
import { leerDormida, leerServicios, textoReconectado, type Dormida, type Servicios } from "./caidas";
import { VERSION_ORDENADOR_DEMO as V } from "../datos/versionDemo";
import { alActualizacion } from "./cambiosApp";
import { useInstancia, useSesion } from "./real";

const uid = () => `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
const hace = (min: number) => new Date(Date.now() - min * 60_000).toISOString();

/* ---------- la demo: un almacén pequeño que cambia desde el menú de Demo ---------- */

export type EscenaDemo = "bien" | "respaldo" | "caida";
type Demo = { escena: EscenaDemo; compat: CasoCompat | null };
let demo: Demo = { escena: "respaldo", compat: null };
const oyentes = new Set<() => void>();
const cambiarDemo = (d: Partial<Demo>) => {
  demo = { ...demo, ...d };
  for (const o of oyentes) o();
};
const suscribir = (o: () => void) => {
  oyentes.add(o);
  return () => {
    oyentes.delete(o);
  };
};
export const ponerEscenaDemo = (escena: EscenaDemo) => cambiarDemo({ escena });
export const ponerCompatDemo = (compat: CasoCompat | null) => cambiarDemo({ compat });
export const useDemoOrdenador = () => useSyncExternalStore(suscribir, () => demo);

function serviciosDemo(e: EscenaDemo): Servicios {
  const secre = { estado: "bien" as const, detalle: "Atenta", desde: hace(9 * 60), caidas: [] };
  if (e === "bien")
    return { secre, modelo: { estado: "bien", detalle: "ChatGPT", desde: hace(9 * 60), caidas: [] }, conexiones: { estado: "bien", detalle: "Todo responde", desde: hace(30), caidas: [] } };
  if (e === "respaldo")
    return {
      secre,
      modelo: { estado: "respaldo", detalle: "Va con el modelo de respaldo", desde: hace(42), caidas: [] },
      conexiones: { estado: "bien", detalle: "Todo responde", desde: hace(30), caidas: [] },
    };
  return {
    secre: { estado: "mal", detalle: "No da señales", desde: hace(6), caidas: [] },
    modelo: { estado: "bien", detalle: "ChatGPT", desde: hace(9 * 60), caidas: [] },
    conexiones: { estado: "mal", detalle: "El correo no responde", desde: hace(14), caidas: ["correo"] },
  };
}

/* ---------- §5: el estado de dentro del ordenador y «Reconectar» ---------- */

export type EstadoOrdenador = {
  servicios: Servicios | null;
  dormida: Dormida | null;
  /** `false` si el ordenador no tiene `POST /api/reconectar` (404) */
  sePuedeReconectar: boolean;
  reconectando: boolean;
  mensaje: string | null;
  reconectar: () => void;
};

export function useEstadoOrdenador(enDemo: boolean): EstadoOrdenador {
  const { instancia } = useInstancia();
  const { sesion } = useSesion();
  const d = useDemoOrdenador();
  const [tras, setTras] = useState<Servicios | null>(null);
  const [reconectando, setReconectando] = useState(false);
  const [mensaje, setMensaje] = useState<string | null>(null);
  const [sinBoton, setSinBoton] = useState(false);
  const delServidor = useMemo(() => leerServicios(instancia?.maquina), [instancia]);
  useEffect(() => setTras(null), [delServidor, d.escena]);
  const servicios = enDemo ? (tras ?? serviciosDemo(d.escena)) : (tras ?? delServidor);
  const dormida = enDemo ? { desde: hace(16 * 60), hasta: hace(9 * 60 + 20) } : leerDormida(instancia?.maquina);
  const vivo = useRef(true);
  useEffect(
    () => () => {
      vivo.current = false;
    },
    [],
  );

  const pulsar = useCallback(() => {
    if (reconectando) return;
    setReconectando(true);
    setMensaje(null);
    if (enDemo) {
      setTimeout(() => {
        if (!vivo.current) return;
        const nuevo = serviciosDemo("bien");
        setTras(nuevo);
        setMensaje(textoReconectado(["secre", "conexiones"], servicios, nuevo));
        setReconectando(false);
      }, 1800);
      return;
    }
    if (!sesion) {
      setReconectando(false);
      return;
    }
    reconectar({ url: sesion.url, token: sesion.token, uid: uid() })
      .then((r) => {
        if (!vivo.current) return;
        if (r.servicios) setTras(r.servicios);
        setMensaje(textoReconectado(r.hecho, servicios, r.servicios));
      })
      .catch((e: unknown) => {
        if (!vivo.current) return;
        if (e instanceof NoLoTiene) setSinBoton(true);
        else setMensaje(e instanceof EsperaUnPoco ? e.message : e instanceof Error && e.message ? e.message : "No he podido reconectar.");
      })
      .finally(() => vivo.current && setReconectando(false));
  }, [enDemo, reconectando, sesion, servicios]);

  return { servicios, dormida, sePuedeReconectar: !sinBoton, reconectando, mensaje, reconectar: pulsar };
}

/* ---------- §6: «Actualizar» ---------- */

function actualizacionDemo(): EstadoActualizacion {
  return leerActualizacion({
    ok: true,
    actual: { version: V.actual, canal: "estable", secuencia: 1 },
    anterior: V.anterior,
    canal: "estable",
    automatico: true,
    fuente: true,
    fase: "hecho",
    version_en_curso: null,
    disponible: { version: V.nueva, canal: "estable", publicada: hace(13 * 60), comprobado: hace(95) },
    ultimo: { version: V.actual, resultado: "hecho", cuando: hace(26 * 60), motivo: "", desde: V.anterior },
  })!;
}

/** En la demo, «Actualizar» recorre las fases como lo haría el ordenador (y acaba bien). */
const FASES_DEMO: [Fase, number][] = [
  ["bajando", 1100],
  ["preparando", 1100],
  ["cambiando", 1300],
  ["probando", 2200],
];

export type UsoActualizacion = {
  estado: EstadoActualizacion | null;
  /** `false`: el ordenador no tiene `/api/actualizacion` (no se enseña «Actualizar») */
  existe: boolean;
  cargando: boolean;
  trabajando: boolean;
  error: string | null;
  buscar: () => void;
  instalar: () => void;
  cambiar: (c: { canal?: Canal; automatico?: boolean }) => void;
};

export function useActualizacion(enDemo: boolean): UsoActualizacion {
  const { sesion } = useSesion();
  const [estado, setEstado] = useState<EstadoActualizacion | null>(() => (enDemo ? actualizacionDemo() : null));
  const [existe, setExiste] = useState(true);
  const [cargando, setCargando] = useState(!enDemo);
  const [trabajando, setTrabajando] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const timers = useRef<ReturnType<typeof setTimeout>[]>([]);
  useEffect(() => () => timers.current.forEach(clearTimeout), []);
  const con = useMemo(() => (sesion ? { url: sesion.url, token: sesion.token } : null), [sesion]);

  const fallo = useCallback((e: unknown) => {
    if (e instanceof NoLoTiene) setExiste(false);
    else setError(e instanceof Error && e.message ? e.message : "No he podido hablar con tu ordenador.");
  }, []);

  // real: lo que diga el ordenador y lo que llegue por el SSE
  useEffect(() => {
    if (enDemo || !con) return;
    let vivo = true;
    verActualizacion(con)
      .then((a) => vivo && setEstado(a))
      .catch((e) => vivo && fallo(e))
      .finally(() => vivo && setCargando(false));
    const fuera = alActualizacion((ev) => setEstado((a) => (a ? aplicarEvento(a, ev) : a)));
    return () => {
      vivo = false;
      fuera();
    };
  }, [enDemo, con, fallo]);
  // si el SSE no llega, cada 5 s mientras esté en marcha (§6.5)
  const corriendo = !!estado && enMarcha(estado);
  useEffect(() => {
    if (enDemo || !con || !corriendo) return;
    const id = setInterval(() => {
      verActualizacion(con).then(setEstado).catch(() => {});
    }, 5000);
    return () => clearInterval(id);
  }, [enDemo, con, corriendo]);

  const correr = useCallback(
    (f: () => Promise<EstadoActualizacion>) => {
      setTrabajando(true);
      setError(null);
      f()
        .then(setEstado)
        .catch(fallo)
        .finally(() => setTrabajando(false));
    },
    [fallo],
  );

  const buscar = useCallback(() => {
    if (enDemo) {
      setTrabajando(true);
      timers.current.push(
        setTimeout(() => {
          setEstado((a) => (a ? { ...a, comprobado: new Date().toISOString() } : a));
          setTrabajando(false);
        }, 900),
      );
      return;
    }
    if (con) correr(() => buscarActualizacion(con));
  }, [enDemo, con, correr]);

  const instalar = useCallback(() => {
    if (enDemo) {
      setEstado((a) => (a ? { ...a, fase: "buscando", enCurso: a.disponible?.version ?? a.version } : a));
      let t = 600;
      for (const [fase, ms] of FASES_DEMO) {
        timers.current.push(setTimeout(() => setEstado((a) => (a ? aplicarEvento(a, { fase }) : a)), t));
        t += ms;
      }
      timers.current.push(
        setTimeout(
          () =>
            setEstado((a) =>
              a ? aplicarEvento(a, { fase: "hecho", version: a.enCurso, ultimo: { version: a.enCurso, resultado: "hecho", cuando: new Date().toISOString(), motivo: "", desde: a.version } }) : a,
            ),
          t,
        ),
      );
      return;
    }
    if (con) correr(() => instalarActualizacion({ ...con, uid: uid() }));
  }, [enDemo, con, correr]);

  const cambiar = useCallback(
    (c: { canal?: Canal; automatico?: boolean }) => {
      // se ve al momento; si el ordenador dice que no, vuelve
      setEstado((a) => (a ? { ...a, ...(c.canal ? { canal: c.canal } : {}), ...(c.automatico !== undefined ? { automatico: c.automatico } : {}) } : a));
      if (enDemo || !con) return;
      correr(() => cambiarActualizacion({ ...con, ...c }));
    },
    [enDemo, con, correr],
  );

  return { estado, existe, cargando, trabajando, error, buscar, instalar, cambiar };
}
