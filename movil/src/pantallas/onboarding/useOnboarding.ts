import * as Clipboard from "expo-clipboard";
import * as Haptics from "expo-haptics";
import * as WebBrowser from "expo-web-browser";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { AppState } from "react-native";

import { crearServidorDemo, type EscenaOnboarding } from "../../datos/onboardingDemo";
import { alConexion } from "../../estado/cambiosApp";
import { conectarHerramienta, ponerCerebro, type Entorno, type VueltaWeb } from "../../estado/conectar";
import { useModo } from "../../estado/modo";
import {
  buscarHerramienta,
  estadoDe,
  hayConectando,
  leerOnboarding,
  RARO,
  REFRESCO_MS,
  seHaEncendido,
  sinCanceladas,
  textoCancelado,
  textoFallo,
  VOLVER,
  type Onboarding,
  type Opcion,
} from "../../estado/onboarding";
import { useClienteReal } from "../../estado/real";

export type HojaCodigo = Extract<Hoja, { tipo: "codigo" }>;
export type Hoja =
  | { tipo: "opcion"; opcion: Opcion }
  /** `de`: quién lo pide, una opción del modelo o una herramienta */
  | { tipo: "codigo"; de: { que: "cerebro" | "herramienta"; id: string }; nombre: string; url: string; codigo: string }
  | { tipo: "composio"; id: string; url: string }
  | { tipo: "aMano"; id: string; nombre: string };

const esperar = (ms: number) => new Promise<void>((r) => setTimeout(r, ms));
/** iOS no abre una hoja mientras la anterior se está cerrando. */
const CIERRE_HOJA_MS = 600;
/** si iOS no avisa de que la página se ha cerrado, no se espera más que esto */
const PAGINA_FUERA_MS = 2000;
/** Lo que se ve el código antes de que la página lo tape. */
const VER_CODIGO_MS = 1300;

const PAGINA = { presentationStyle: WebBrowser.WebBrowserPresentationStyle.PAGE_SHEET } as const;

async function abrirPermiso(url: string): Promise<VueltaWeb> {
  const r = await WebBrowser.openAuthSessionAsync(url, VOLVER);
  await esperar(CIERRE_HOJA_MS);
  return r.type === "success" ? { volvio: true, url: r.url } : { volvio: false };
}

/** Lo que se ve y lo que se puede hacer en el onboarding; la lógica está en `estado/`. */
export function useOnboarding(escena: EscenaOnboarding | undefined, alAcabar: () => void) {
  const { demo } = useModo();
  const cliente = useClienteReal();
  const [servidor] = useState(() => (demo ? crearServidorDemo(escena ?? "inicio") : null));
  const api = servidor?.api ?? cliente;

  const [leido, setLeido] = useState<Onboarding | null>(null);
  const [fallo, setFallo] = useState<string | null>(null);
  const [hoja, setHoja] = useState<Hoja | null>(null);
  /** la herramienta o la opción del modelo que este iPhone está conectando: de una en una */
  const [ocupada, setOcupada] = useState<string | null>(null);
  const [fallos, setFallos] = useState<Record<string, string>>({});
  const [canceladas, setCanceladas] = useState<ReadonlySet<string>>(new Set());
  const abierta = useRef<Hoja | null>(null);
  abierta.current = hoja;
  const [acabando, setAcabando] = useState(false);

  const vivo = useRef(true);
  const ultimo = useRef<Onboarding | null>(null);
  /** cada lectura lleva su número; se pinta si es más nueva que la pintada, aunque haya otra en camino */
  const turno = useRef(0);
  const pintada = useRef(0);
  const enCurso = useRef(false);
  const acabar = useRef(alAcabar);
  acabar.current = alAcabar;
  useEffect(() => {
    vivo.current = true;
    return () => {
      vivo.current = false;
    };
  }, []);

  const refrescar = useCallback(async (): Promise<Onboarding | null> => {
    if (!api) return null;
    const mio = ++turno.current;
    try {
      const o = leerOnboarding(await api.onboarding());
      if (!vivo.current || mio < pintada.current) return o;
      pintada.current = mio;
      setFallo(o ? null : RARO);
      if (!o) return null;
      if (seHaEncendido(ultimo.current, o)) Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success).catch(() => {});
      ultimo.current = o;
      setLeido(o);
      if (o.hecho) acabar.current();
      return o;
    } catch (e) {
      if (vivo.current && mio > pintada.current) setFallo(textoFallo(e));
      return null;
    }
  }, [api]);

  useEffect(() => void refrescar(), [refrescar]);
  useEffect(() => {
    const sub = AppState.addEventListener("change", (s) => {
      if (s === "active") void refrescar();
    });
    const fuera = alConexion(() => void refrescar());
    return () => {
      sub.remove();
      fuera();
    };
  }, [refrescar]);
  const esperando = hayConectando(leido) || hoja?.tipo === "codigo";
  useEffect(() => {
    if (!esperando) return;
    const id = setInterval(() => void refrescar(), REFRESCO_MS);
    return () => clearInterval(id);
  }, [esperando, refrescar]);

  const entorno = useMemo<Entorno | null>(() => (api ? { api, abrirWeb: servidor?.abrirWeb ?? abrirPermiso, refrescar, esperar } : null), [api, servidor, refrescar]);

  const ponerFallo = useCallback((id: string, texto: string | null) => {
    setFallos((f) => {
      const { [id]: _, ...resto } = f;
      return texto ? { ...resto, [id]: texto } : resto;
    });
    if (texto) Haptics.notificationAsync(Haptics.NotificationFeedbackType.Error).catch(() => {});
  }, []);

  /** la página abierta encima de la hoja del código; acaba cuando ya se ha ido de la pantalla */
  const pagina = useRef<Promise<unknown> | null>(null);

  /** Con el código ya copiado y a la vista, abre la página que lo pide. */
  const abrirCodigo = useCallback(
    async (h: HojaCodigo) => {
      await Clipboard.setStringAsync(h.codigo).catch(() => false);
      if (servidor) {
        await esperar(4000);
        servidor.aceptarCodigo();
      } else {
        const web = WebBrowser.openBrowserAsync(h.url, PAGINA).catch(() => {});
        pagina.current = web;
        await web;
        if (pagina.current === web) pagina.current = null;
      }
      await refrescar();
    },
    [servidor, refrescar],
  );
  const ensenarCodigo = useCallback(
    async (h: HojaCodigo) => {
      setHoja(h);
      await Clipboard.setStringAsync(h.codigo).catch(() => false);
      await esperar(VER_CODIGO_MS);
      if (vivo.current && abierta.current === h) void abrirCodigo(h);
    },
    [abrirCodigo],
  );

  /** Una cosa cada vez: iOS solo abre una página de permiso. */
  const conTurno = useCallback(async (id: string, hacer: (e: Entorno) => Promise<HojaCodigo | null>) => {
    if (!entorno || enCurso.current) return;
    enCurso.current = true;
    setOcupada(id);
    ponerFallo(id, null);
    let codigo: HojaCodigo | null = null;
    try {
      codigo = await hacer(entorno);
      // la hoja se cierra al ver «encendido»: que no mire una lectura de antes de pedirlo
      if (codigo) await entorno.refrescar();
    } catch (e) {
      if (vivo.current) ponerFallo(id, textoFallo(e));
    }
    enCurso.current = false;
    if (!vivo.current) return;
    setOcupada(null);
    if (codigo) void ensenarCodigo(codigo);
  }, [entorno, ponerFallo, ensenarCodigo]);

  const conectar = useCallback(
    (id: string) =>
      conTurno(id, async (e) => {
        setCanceladas((s) => new Set([...s].filter((x) => x !== id)));
        const h = buscarHerramienta(ultimo.current, id);
        const r = await conectarHerramienta(id, h, e);
        if (!vivo.current) return null;
        if (r.fin === "codigo") return { tipo: "codigo", de: { que: "herramienta", id }, nombre: h?.nombre ?? id, url: r.url, codigo: r.codigo };
        if (r.fin === "composio") setHoja({ tipo: "composio", id, url: r.url });
        if (r.fin === "error") ponerFallo(id, r.texto);
        if (r.fin === "cancelado") {
          setCanceladas((s) => new Set(s).add(id));
          ponerFallo(id, textoCancelado(id));
        }
        return null;
      }),
    [conTurno, ponerFallo],
  );

  /** ChatGPT va sin hoja: pide el código. Las demás abren la suya para pegar la clave o la dirección. */
  const elegir = useCallback(
    (o: Opcion) => {
      if (o.tipo !== "codigo") {
        setHoja({ tipo: "opcion", opcion: o });
        return;
      }
      void conTurno(o.id, async (e) => {
        const r = await ponerCerebro({ opcion: o.id }, e);
        if (r.fin === "error") ponerFallo(o.id, r.texto);
        return r.fin === "codigo" ? { tipo: "codigo", de: { que: "cerebro", id: o.id }, nombre: o.nombre, url: r.url, codigo: r.codigo } : null;
      });
    },
    [conTurno, ponerFallo],
  );

  /** Lo que guardan las hojas: `null` si ha ido bien; si no, qué decir. */
  const guardar = useCallback(
    async (h: Hoja, valor: string): Promise<string | null> => {
      if (!entorno) return textoFallo(null);
      if (h.tipo === "opcion") {
        const r = await ponerCerebro({ opcion: h.opcion.id, ...(h.opcion.tipo === "url" ? { api: valor } : { clave: valor }) }, entorno);
        if (r.fin === "error") return r.texto;
        ponerFallo(h.opcion.id, null);
        setHoja(null);
        return null;
      }
      try {
        if (h.tipo === "composio") await entorno.api.guardarComposio(valor);
        else if (h.tipo === "aMano") await entorno.api.claveHerramienta(h.id, valor);
      } catch (e) {
        return textoFallo(e);
      }
      setHoja(null);
      if (h.tipo === "composio") {
        // sigue con lo que estaba conectando, cuando la hoja ya se ha ido
        await esperar(CIERRE_HOJA_MS);
        void conectar(h.id);
      } else if (h.tipo === "aMano") {
        ponerFallo(h.id, null);
        await refrescar();
      }
      return null;
    },
    [entorno, conectar, ponerFallo, refrescar],
  );

  /* El código ya está aceptado: se cierran solas la página y, cuando ya se ha ido, la hoja. A la vez
     no: iOS deja entonces la hoja en blanco encima de todo, sin forma de salir. */
  const estadoCodigo = hoja?.tipo === "codigo" ? estadoDe(leido, hoja.de) : undefined;
  useEffect(() => {
    if (estadoCodigo !== "encendido") return;
    const h = abierta.current;
    void (async () => {
      const web = pagina.current;
      if (web) {
        void Promise.resolve(WebBrowser.dismissBrowser()).catch(() => {});
        await Promise.race([web, esperar(PAGINA_FUERA_MS)]);
        await esperar(CIERRE_HOJA_MS);
      }
      if (vivo.current && abierta.current === h) setHoja(null);
    })();
  }, [estadoCodigo]);

  const empezar = useCallback(async () => {
    if (!entorno || enCurso.current) return;
    enCurso.current = true;
    setAcabando(true);
    try {
      await entorno.api.finOnboarding();
      acabar.current();
    } catch (e) {
      // el servidor reinicia la secre al acabar: si se cortó la respuesta, puede estar hecho
      const o = await refrescar();
      if (!o?.hecho && vivo.current) ponerFallo("fin", textoFallo(e));
    }
    enCurso.current = false;
    if (vivo.current) setAcabando(false);
  }, [entorno, refrescar, ponerFallo]);

  return {
    datos: useMemo(() => (leido ? sinCanceladas(leido, canceladas) : null), [leido, canceladas]),
    fallo,
    fallos,
    ocupada,
    hoja,
    estadoCodigo,
    acabando,
    demo,
    refrescar,
    conectar,
    elegir,
    guardar,
    abrirCodigo,
    empezar,
    ponerHoja: setHoja,
  };
}

export type EstadoOnboarding = ReturnType<typeof useOnboarding>;
