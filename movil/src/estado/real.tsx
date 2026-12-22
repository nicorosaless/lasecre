import { confirmarAccion } from "./proteccion";
import { telefono } from "../api/telefono";
import AsyncStorage from "@react-native-async-storage/async-storage";
import { fetch as fetchExpo } from "expo/fetch";
import * as Network from "expo-network";
import { createContext, type Context, useCallback, useContext, useEffect, useMemo, useReducer, useRef, useState, useSyncExternalStore, type ReactNode } from "react";
import { AppState } from "react-native";

import { estadoInicial, reducir, vista, type VistaChat } from "../api/chat";
import { CLAVE_CHAT_DISCO, deserializar, GUARDAR_TRAS_MS, reconciliar, serializar } from "../api/chatDisco";
import { crearCliente, type Cliente, type FetchSimple } from "../api/cliente";
import { alCambiarApp, alCambiarRed, redDe, SONDA_MS, type Red } from "../api/conexion";
import { crearCola } from "../api/cola";
import { NoAutorizado, Servidor, SinRed } from "../api/errores";
import { emparejar as emparejarYGuardar, leerSesion, olvidarSesion } from "../api/sesion";
import { crearControlEscucha, escucharChat, type FetchStreaming } from "../api/sse";
import type { AdjuntoMensaje, AvisoApi, OcurrenciasApi, ConexionApi, DispositivoEmparejado, Instancia, PlazoApi, Sesion } from "../api/tipos";
import { lineaInicial, pasoLinea, type EventoLinea, type LineaConexion } from "./faseConexion";
import { avisarActualizacion, avisarCambioApp, avisarConexion, leerCambio, recursosDe } from "./cambiosApp";
import { avisarCambioCaja } from "./cambiosCaja";
import { NAV_VACIO, reducirNavegador, TEXTO_REINTENTAR, type EstadoNavReal } from "./navegadorReal";
import { crearRecurso, type Disco, type Recurso as Cache } from "./recursos";

/**
 * La app contra la instancia real: sesión del Keychain, cliente HTTP, SSE del chat y
 * cola offline. Las pantallas de la demo siguen con `estado/demo.tsx` y
 * `estado/chat.tsx`; esto se enchufa en su lugar cuando se cableen.
 *
 * - El SSE se abre al tener sesión. En segundo plano no se abren conexiones nuevas, pero
 *   la abierta se deja; al volver, si estuvo fuera menos de 10 s se sondea y, si no,
 *   se reconecta al momento (`api/conexion.ts`). `inactive` (Centro de Control, Face ID)
 *   no cuenta como fuera. Reanuda con `desde=<último seq>`.
 * - `expo-network`: sin red se pausa; al volver la red o cambiar de wifi a datos, se reconecta ya.
 * - REST y SSE van por `expo/fetch`: la misma `URLSession`, así comparten conexión con la caja.
 * - La cola se vacía al (re)conectar el SSE, al volver a primer plano y cada 20 s
 *   si queda algo.
 * - El chat pinta al instante lo guardado en el disco (`api/chatDisco.ts`) y abre el SSE con
 *   su `seq` sin esperar al historial; el historial se funde al llegar (o, si la caja empezó
 *   de cero, sustituye lo guardado y el SSE vuelve a abrir). Sin nada guardado, el SSE espera
 *   al historial: con `desde=0` el enlace volcaría el diario entero.
 * - 401 en cualquier ruta = token revocado: se borra la sesión. Las rutas del chat
 *   responden 403 también a un token que no vale, así que un 403 se comprueba con
 *   `GET /api/instancia` (401 si el token ya no vale).
 * - `plazos`, `avisos` y `conexiones` viven en una caché compartida (`estado/recursos.ts`): una
 *   petición aunque los pidan varias pantallas, nada dentro de `FRESCO_MS`, y al volver a primer
 *   plano se refresca lo que alguien está mirando. Plazos y conexiones se guardan en el disco;
 *   la bandeja se cifra en iOS con una clave propia de la sesión.
 */

export type FaseSesion = "cargando" | "sin" | "lista";

/*
 * Tres contextos para que un token del chat no repinte la app:
 * - sesión (fase, cliente, instancia, conexión): cambia poco; la leen la puerta, el cajón y las listas;
 * - chat (el hilo y sus acciones): cambia con cada `delta`; solo lo lee el chat;
 * - reloj de Deshacer: cada 200 ms mientras hay barras, en `ChatRealProvider` (`useAhoraReal`); solo lo leen las barras.
 * Las acciones del chat van además aparte (estables) para lo que solo envía.
 */
type SesionValor = {
  fase: FaseSesion;
  sesion: Sesion | null;
  revocada: boolean;
  cliente: Cliente | null;
  instancia: Instancia | null;
  conectado: boolean;
  /** para la fase que enseña la cabecera (`estado/faseConexion.ts`) */
  linea: LineaConexion;
  emparejar: (o: { url: string; codigo: string; nombre: string }) => Promise<Sesion>;
  olvidar: () => Promise<void>;
};

type AccionesChatValor = {
  /** `adjuntos`: ya subidos a la caja (`useAdjuntos`); con alguno, el texto puede ir vacío */
  enviar: (texto: string, adjuntos?: AdjuntoMensaje[]) => Promise<void>;
  aprobar: (id: string) => Promise<void>;
  rechazar: (id: string) => Promise<void>;
  deshacer: (id: string) => Promise<void>;
  enviarSecreto: (token: string, valores: Record<string, string>, opciones?: { guardarPw?: boolean }) => Promise<boolean>;
  cancelarSecreto: (token: string) => Promise<boolean>;
};

type ChatValor = {
  chat: VistaChat;
  conectado: boolean;
  linea: LineaConexion;
  /** hay algo que pintar: lo guardado en el disco o la primera página del historial (o falló) */
  historialListo: boolean;
  instancia: Instancia | null;
  cargarAnteriores: () => Promise<void>;
};

const SesionCtx = createContext<SesionValor | null>(null);
const ChatCtx = createContext<ChatValor | null>(null);
const AccionesChatCtx = createContext<AccionesChatValor | null>(null);

/** El navegador de la secre (`estado/navegadorReal.ts`): lo lee `NavegadorRealProvider`. */
export type NavegadorRealValor = {
  nav: EstadoNavReal;
  conectado: boolean;
  instancia: Instancia | null;
  /** `POST /api/tareas/<id>/parar`; con `actual`, el turno en curso */
  parar: (tareaId: string) => Promise<void>;
  /** «Volver a intentarlo»: se lo pide otra vez en el chat */
  reintentar: () => Promise<void>;
};
const NavRealCtx = createContext<NavegadorRealValor | null>(null);

const cola = crearCola(AsyncStorage);
const fetchStreaming = fetchExpo as unknown as FetchStreaming;
const fetchRest = fetchExpo as unknown as FetchSimple;
const CADA_VACIADO_MS = 20_000;
const FRESCO_MS = 60_000;

const disco: Disco = {
  leer: (k) => AsyncStorage.getItem(k),
  guardar: (k, v) => AsyncStorage.setItem(k, v),
  borrar: (k) => AsyncStorage.removeItem(k),
};

type Recursos = { plazos: Cache<PlazoApi[]>; avisos: Cache<AvisoApi[]>; conexiones: Cache<ConexionApi[]> };

/** Los tres recursos de una app; `cliente()` es el de la sesión en curso (o ninguno). */
function crearRecursos(cliente: () => Cliente | null): Recursos {
  const con = <T,>(f: (c: Cliente) => Promise<T>) => () => {
    const c = cliente();
    return c ? f(c) : Promise.reject(new SinRed());
  };
  return {
    plazos: crearRecurso({
      cargar: con((c) => c.plazos().then((r) => r.plazos)),
      frescoMs: FRESCO_MS,
      textoError: textoDeError,
      disco: { almacen: disco, clave: "naru.cache.plazos" },
    }),
    avisos: crearRecurso({
      cargar: con((c) => c.avisos().then((r) => r.avisos)),
      frescoMs: FRESCO_MS,
      textoError: textoDeError,
      disco: { clave: "bandeja", almacen: {
        leer: async () => {
          const c = cliente();
          return c && telefono ? telefono.leerBandeja(c.url, c.token) : null;
        },
        guardar: async (_, valor) => {
          const c = cliente();
          if (c && telefono) await telefono.guardarBandeja(c.url, c.token, valor);
        },
        borrar: async () => {}, // olvidarSesion elimina los archivos nativos y el llavero.
      } },
    }),
    conexiones: crearRecurso({
      cargar: con((c) => c.conexiones().then((r) => r.conexiones)),
      frescoMs: FRESCO_MS,
      textoError: textoDeError,
      disco: { almacen: disco, clave: "naru.cache.conexiones" },
    }),
  };
}

const RecursosCtx = createContext<Recursos | null>(null);

export function textoDeError(e: unknown): string {
  if (e instanceof SinRed) return e.motivo === "tiempo" ? "Tu máquina no contesta" : "Sin conexión con tu máquina";
  if (e instanceof NoAutorizado) return e.message;
  if (e instanceof Servidor) return e.message;
  return "Algo ha fallado";
}

/** `apagado`: los datos de demostración; se lee la sesión, pero no se habla con el backend. */
export function ConexionProvider({ children, apagado = false }: { children: ReactNode; apagado?: boolean }) {
  const [fase, setFase] = useState<FaseSesion>("cargando");
  const [sesion, setSesion] = useState<Sesion | null>(null);
  const [revocada, setRevocada] = useState(false);
  const [instancia, setInstancia] = useState<Instancia | null>(null);
  const [linea, setLinea] = useState(() => lineaInicial(Date.now()));
  const conectado = linea.conectado;
  const paso = useCallback((e: EventoLinea) => setLinea((l) => pasoLinea(l, e, Date.now())), []);
  /* delante = no en `background`: `inactive` (Centro de Control, Face ID) no cuenta como fuera */
  const [activa, setActiva] = useState(AppState.currentState !== "background");
  const [control] = useState(crearControlEscucha);
  const fueraDesde = useRef<number | null>(AppState.currentState === "background" ? Date.now() : null);
  const [estado, dispatch] = useReducer(reducir, undefined, estadoInicial);
  const [nav, setNav] = useState<EstadoNavReal>(NAV_VACIO);
  const ultimoSeq = useRef(0);
  ultimoSeq.current = estado.ultimoSeq;
  const clienteRef = useRef<Cliente | null>(null);
  const [recursos] = useState(() => crearRecursos(() => clienteRef.current));
  const vaciarRecursos = useCallback(() => {
    for (const r of Object.values(recursos)) r.vaciar();
  }, [recursos]);
  /* lo escrito por última vez en el disco del chat (`api/chatDisco.ts`) */
  const escrito = useRef<string | null>(null);
  const borrarChatDisco = useCallback(() => {
    escrito.current = null;
    void AsyncStorage.removeItem(CLAVE_CHAT_DISCO).catch(() => {});
  }, []);

  useEffect(() => {
    leerSesion().then((s) => {
      setSesion(s);
      setFase(s ? "lista" : "sin");
    });
  }, []);

  useEffect(() => {
    if (fueraDesde.current !== null) control.pausar("fondo");
    const sub = AppState.addEventListener("change", (s) => {
      const r = alCambiarApp(fueraDesde.current, s, Date.now());
      fueraDesde.current = r.fueraDesde;
      if (r.accion === "pausar") {
        control.pausar("fondo");
        setActiva(false);
      } else if (r.accion === "sondear" || r.accion === "reconectar") {
        control.reanudar("fondo");
        if (r.accion === "sondear") control.sondear(SONDA_MS);
        else control.reconectar();
        paso({ tipo: "volver" });
        setActiva(true);
      }
    });
    return () => sub.remove();
  }, [control, paso]);

  /* la red: sin ella no se intenta; al volver o cambiar de tipo, se reconecta ya */
  useEffect(() => {
    let antes: Red | null = null;
    let vivo = true;
    const aplicar = (ahora: Red) => {
      const a = alCambiarRed(antes, ahora);
      if (ahora.conectada !== null) antes = ahora;
      paso({ tipo: "red", hayRed: ahora.conectada });
      if (a === "pausar") control.pausar("sin_red");
      else if (a === "reconectar") {
        control.reanudar("sin_red");
        control.reconectar();
      }
    };
    const sub = Network.addNetworkStateListener((e) => aplicar(redDe(e)));
    Network.getNetworkStateAsync()
      .then((e) => vivo && antes === null && aplicar(redDe(e)))
      .catch(() => {});
    return () => {
      vivo = false;
      sub.remove();
    };
  }, [control, paso]);

  const perderSesion = useCallback(async () => {
    await olvidarSesion().catch(() => {});
    vaciarRecursos();
    borrarChatDisco();
    setSesion(null);
    setInstancia(null);
    setRevocada(true);
    setFase("sin");
    dispatch({ tipo: "reiniciar" });
    setNav(NAV_VACIO);
  }, [vaciarRecursos, borrarChatDisco]);

  const cliente = useMemo(() => {
    if (!sesion || apagado) return null;
    /* Solo el 401 del cliente vigente borra la sesión: una petición que salió con la de antes
       (p. ej. tras el aviso de permisos, ya emparejado otra vez) no puede llevarse la nueva. */
    const c: Cliente = crearCliente({ url: sesion.url, token: sesion.token, fetch: fetchRest, alRevocar: () => {
      if (clienteRef.current === c) void perderSesion();
    } });
    return c;
  }, [sesion, apagado, perderSesion]);
  clienteRef.current = cliente;

  /* lo guardado en el disco, para no esperar a la red al arrancar */
  useEffect(() => {
    void recursos.plazos.cargarDisco();
    void recursos.conexiones.cargarDisco();
  }, [recursos]);

  useEffect(() => {
    if (cliente) void recursos.avisos.cargarDisco();
  }, [cliente, recursos]);

  /* al volver a primer plano, lo que alguien está mirando y ya no está fresco */
  useEffect(() => {
    if (!activa || !cliente) return;
    for (const r of Object.values(recursos)) if (r.suscriptores() > 0) void r.pedir();
  }, [activa, cliente, recursos]);

  /** Tras un 403: ¿el token sigue valiendo? `/api/instancia` da 401 si no (y `alRevocar` salta). */
  const comprobarToken = useCallback(() => {
    cliente?.instancia().catch(() => {});
  }, [cliente]);

  const vaciarCola = useCallback(async () => {
    if (!cliente) return;
    const r = await cola.vaciar(async (e) => {
      const adjuntos = e.adjuntos?.map((a) => ({ id: a.id }));
      const resp = await cliente.enviarMensaje({ uid: e.uid, texto: e.texto, ...(adjuntos?.length ? { adjuntos } : {}) });
      dispatch({ tipo: "enviado", uid: e.uid, seq: resp.seq });
    });
    for (const uid of r.descartados) dispatch({ tipo: "fallo_envio", uid, descartado: true });
    if (r.parada) for (const e of await cola.pendientes()) dispatch({ tipo: "fallo_envio", uid: e.uid, descartado: false });
    if (r.parada === "no_autorizado") comprobarToken();
  }, [cliente, comprobarToken]);

  /* al tener sesión: instancia, lo guardado en el disco, lo que quedó en cola e historial */
  const [historialListo, setHistorialListo] = useState(false);
  const [vueltaSse, setVueltaSse] = useState(0);
  useEffect(() => {
    if (!cliente) return;
    let vivo = true;
    setHistorialListo(false);
    cliente
      .instancia()
      .then((i) => vivo && setInstancia(i))
      .catch(() => {});
    const deCola = async () => {
      for (const e of await cola.pendientes()) dispatch({ tipo: "local", uid: e.uid, texto: e.texto, ahora: e.creado, adjuntos: e.adjuntos });
    };
    (async () => {
      const g = deserializar(await AsyncStorage.getItem(CLAVE_CHAT_DISCO).catch(() => null), cliente.url);
      if (!vivo) return;
      if (g) {
        dispatch({ tipo: "restaurar", estado: g });
        setHistorialListo(true);
      }
      await deCola();
      try {
        const h = await cliente.historial({ limite: 50 });
        const primero = h.eventos.reduce<number | null>((m, r) => (typeof r.seq === "number" && (m === null || r.seq < m) ? r.seq : m), null);
        if (vivo && g && reconciliar(g.ultimoSeq, h.ultimo_seq, primero) === "descartar") {
          dispatch({ tipo: "reiniciar" });
          await deCola();
          dispatch({ tipo: "historial", eventos: h.eventos, ultimoSeq: h.ultimo_seq });
          setVueltaSse((n) => n + 1);
        } else if (vivo) dispatch({ tipo: "historial", eventos: h.eventos, ultimoSeq: h.ultimo_seq });
      } catch (e) {
        if (e instanceof NoAutorizado && !e.revocado) comprobarToken();
      }
      if (vivo) setHistorialListo(true);
    })();
    return () => {
      vivo = false;
    };
  }, [cliente, comprobarToken]);

  /* el SSE: en segundo plano o sin red, el control no abre conexiones nuevas */
  useEffect(() => {
    if (!cliente || !historialListo) return;
    const corte = new AbortController();
    escucharChat({
      url: cliente.url,
      token: cliente.token,
      desde: ultimoSeq.current,
      fetch: fetchStreaming,
      senal: corte.signal,
      control,
      alEvento: (evento) => {
        if (evento.tipo === "bandeja") {
          // La Bandeja y los Plazos se vuelven a leer; los filtros, quien los pinte.
          if (evento.datos.que !== "plazos") void recursos.avisos.pedir({ forzar: true });
          if (evento.datos.que !== "avisos") void recursos.plazos.pedir({ forzar: true });
          avisarCambioCaja(evento.datos.que);
          return;
        }
        if (evento.tipo === "conexion") {
          avisarConexion();
          return;
        }
        if (evento.tipo === "actualizacion") {
          avisarActualizacion(evento.datos);
          return;
        }
        if (evento.tipo === "cambio") {
          // Lo que cambió la secre se ve al momento; el aviso con «Deshacer» lo pinta `AvisosSecre`.
          const c = leerCambio(evento.datos, Date.now());
          if (!c) return;
          for (const r of recursosDe(c.que)) void recursos[r].pedir({ forzar: true });
          avisarCambioCaja(c.que);
          avisarCambioApp(c);
          return;
        }
        if (evento.tipo === "tarea" || evento.tipo === "paso" || evento.tipo === "fotograma") {
          // La llave solo en memoria, para pedir el fotograma al enlace.
          const cabeceras = { Authorization: `Bearer ${cliente.token}` };
          setNav((s) => reducirNavegador(s, { tipo: evento.tipo, datos: evento.datos, base: cliente.url, cabeceras }));
        } else dispatch({ tipo: "sse", evento, ahora: Date.now() });
      },
      alConectar: () => {
        dispatch({ tipo: "conectado" });
        paso({ tipo: "conectar" });
        void vaciarCola();
      },
      alDesconectar: () => paso({ tipo: "desconectar" }),
      alFallo: (fallos) => paso({ tipo: "fallo", fallos }),
      alNoAutorizado: (s) => (s === 401 ? void perderSesion() : comprobarToken()),
    }).finally(() => paso({ tipo: "desconectar" }));
    void vaciarCola();
    const iv = setInterval(() => void vaciarCola(), CADA_VACIADO_MS);
    return () => {
      corte.abort();
      clearInterval(iv);
    };
  }, [cliente, historialListo, vueltaSse, control, paso, vaciarCola, perderSesion, comprobarToken]);

  /* al volver a primer plano, lo que quedó en cola */
  useEffect(() => {
    if (activa) void vaciarCola();
  }, [activa, vaciarCola]);

  /* el último trozo del chat al disco, medio segundo después del último cambio */
  const urlDisco = cliente?.url ?? null;
  useEffect(() => {
    if (!urlDisco || !historialListo || estado.ultimoSeq === 0) return;
    const tm = setTimeout(() => {
      const t = serializar(estado, urlDisco);
      if (t === escrito.current) return;
      escrito.current = t;
      void AsyncStorage.setItem(CLAVE_CHAT_DISCO, t).catch(() => {});
    }, GUARDAR_TRAS_MS);
    return () => clearTimeout(tm);
  }, [estado, urlDisco, historialListo]);

  const v = useMemo(() => vista(estado, nav.tareas), [estado, nav.tareas]);

  // La cuenta atrás es local. Solo el servidor sabe si se concedió o caducó.
  const pendientes = v.items.flatMap(i => i.clase === "aprobacion" && (i.st === "pend" || i.st === "cuenta")
    ? [i.id + ":" + i.st] : []).join(",");
  useEffect(() => {
    if (!cliente || !activa || !pendientes) return;
    let vivo = true;
    let timer: ReturnType<typeof setTimeout>;
    const revisar = async () => {
      let pronto = false;
      for (const par of pendientes.split(",")) {
        if (!vivo) return;
        const id = par.split(":")[0]!;
        const ficha = Object.values(tarjetas.current).find(i => i.clase === "aprobacion" && i.id === id);
        if (!ficha || ficha.clase !== "aprobacion" || decisiones.current.has(id)) continue;
        if (ficha.st === "cuenta" && (ficha.hasta ?? 0) > Date.now()) continue;
        try {
          const r = await cliente.estadoAprobacion(id);
          if (!vivo || tarjetas.current[ficha.clave] !== ficha || decisiones.current.has(id)) continue;
          if (r.estado === "ejecutando") { pronto = true; continue; }
          if (r.estado === "pendiente" && ficha.st === "pend" && !ficha.nota) continue;
          if (r.estado === "pendiente_deshacer" && r.deshacer_hasta) {
            r.segundos = Math.max(0.5, (Date.parse(r.deshacer_hasta) - Date.now()) / 1000);
          }
          dispatch({ tipo: "aprobacion", id, respuesta: r, ahora: Date.now() });
        } catch { /* se conserva el último estado hasta recuperar la conexión */ }
      }
      if (vivo) timer = setTimeout(revisar, pronto ? 1000 : 20000);
    };
    void revisar();
    return () => { vivo = false; clearTimeout(timer); };
  }, [cliente, activa, pendientes]);

  /* las barras de Deshacer que vencen: un solo aviso a la hora de la primera (la cuenta atrás
     que se ve la lleva la propia barra, `useAhoraReal`), no un tick global cada 200 ms */
  const vence = useMemo(() => {
    let m = Infinity;
    for (const i of v.items) if (i.clase === "aprobacion" && i.st === "cuenta") m = Math.min(m, i.hasta ?? 0);
    return m;
  }, [v.items]);
  useEffect(() => {
    if (vence === Infinity) return;
    const tm = setTimeout(() => dispatch({ tipo: "reloj", ahora: Date.now() }), Math.max(0, vence - Date.now()) + 16);
    return () => clearTimeout(tm);
  }, [vence]);

  const emparejar = useCallback(async (o: { url: string; codigo: string; nombre: string }) => {
    const s = await emparejarYGuardar(o);
    vaciarRecursos();
    borrarChatDisco();
    dispatch({ tipo: "reiniciar" });
    setRevocada(false);
    setSesion(s);
    setFase("lista");
    return s;
  }, [vaciarRecursos, borrarChatDisco]);

  const olvidar = useCallback(async () => {
    await olvidarSesion();
    vaciarRecursos();
    borrarChatDisco();
    setSesion(null);
    setInstancia(null);
    setRevocada(false);
    setFase("sin");
    dispatch({ tipo: "reiniciar" });
    setNav(NAV_VACIO);
  }, [vaciarRecursos, borrarChatDisco]);

  const enviar = useCallback(
    async (texto: string, adjuntos: AdjuntoMensaje[] = []) => {
      if (!texto.trim() && !adjuntos.length) return;
      const e = await cola.poner(texto, adjuntos);
      // En memoria, con la `uri` tal cual (también la de una imagen pegada) para la miniatura.
      dispatch({ tipo: "local", uid: e.uid, texto: e.texto, ahora: e.creado, adjuntos });
      void vaciarCola();
    },
    [vaciarCola],
  );

  const tarjetas = useRef(estado.items);
  tarjetas.current = estado.items;
  const decisiones = useRef(new Set<string>());
  const decidir = useCallback(
    async (id: string, que: "aprobar" | "rechazar" | "deshacer") => {
      if (!cliente || decisiones.current.has(id)) return;
      decisiones.current.add(id);
      try {
        let confirmacion: string | undefined;
        if (que === "aprobar") {
          const ficha = Object.values(tarjetas.current).find(i => i.clase === "aprobacion" && i.id === id);
          if (!ficha || ficha.clase !== "aprobacion" || ficha.st !== "pend") return;
          if (ficha.irreversible) {
            if (!(await confirmarAccion(ficha.texto)) || clienteRef.current !== cliente ||
                tarjetas.current[ficha.clave] !== ficha) return;
            confirmacion = id;
          }
        }
        const r = que === "deshacer" ? await cliente.deshacer(id) : await cliente.decidir(id, que, confirmacion);
        dispatch({ tipo: "aprobacion", id, respuesta: r, ahora: Date.now() });
      } catch (e) {
        dispatch({ tipo: "fallo_aprobacion", id, error: textoDeError(e) });
        if (e instanceof NoAutorizado && !e.revocado) comprobarToken();
      } finally {
        decisiones.current.delete(id);
      }
    },
    [cliente, comprobarToken],
  );

  /** Directo, sin cola ni reintento. Vacía `valores` pase lo que pase: el valor no se queda en memoria. */
  const secreto = useCallback(
    async (token: string, cuerpo: { valores?: Record<string, string>; accion: "enviar" | "cancelar"; guardar_pw?: boolean }) => {
      if (!cliente) return false;
      try {
        const r = await cliente.enviarSecreto(token, cuerpo);
        if (r.cajita_id) dispatch({ tipo: "secreto", cajitaId: r.cajita_id, respuesta: r });
        return r.ok;
      } catch {
        return false;
      } finally {
        if (cuerpo.valores) for (const k of Object.keys(cuerpo.valores)) delete cuerpo.valores[k];
      }
    },
    [cliente],
  );

  /* una página hacia atrás; si la caja ya no tiene nada (lo podó), no se vuelve a pedir */
  const cargarAnteriores = useCallback(async () => {
    const antes = estado.primerSeq;
    if (!cliente || antes === null || antes <= 1 || estado.sinAnteriores) return;
    const h = await cliente.historial({ antes, limite: 50 });
    dispatch({ tipo: "historial", eventos: h.eventos, ultimoSeq: h.ultimo_seq, antes });
  }, [cliente, estado.primerSeq, estado.sinAnteriores]);

  const valorSesion = useMemo<SesionValor>(
    () => ({ fase, sesion, revocada, cliente, instancia, conectado, linea, emparejar, olvidar }),
    [fase, sesion, revocada, cliente, instancia, conectado, linea, emparejar, olvidar],
  );
  const acciones = useMemo<AccionesChatValor>(
    () => ({
      enviar,
      aprobar: (id) => decidir(id, "aprobar"),
      rechazar: (id) => decidir(id, "rechazar"),
      deshacer: (id) => decidir(id, "deshacer"),
      enviarSecreto: (token, valores, o) => secreto(token, { valores, accion: "enviar", guardar_pw: o?.guardarPw }),
      cancelarSecreto: (token) => secreto(token, { accion: "cancelar" }),
    }),
    [enviar, decidir, secreto],
  );
  const pararTarea = useCallback(
    async (tareaId: string) => {
      if (!cliente) throw new SinRed();
      await cliente.pararTarea(tareaId);
    },
    [cliente],
  );
  const valorNav = useMemo<NavegadorRealValor>(
    () => ({ nav, conectado, instancia, parar: pararTarea, reintentar: () => enviar(TEXTO_REINTENTAR) }),
    [nav, conectado, instancia, pararTarea, enviar],
  );
  const valorChat = useMemo<ChatValor>(
    () => ({ chat: v, conectado, linea, historialListo, instancia, cargarAnteriores }),
    [v, conectado, linea, historialListo, instancia, cargarAnteriores],
  );
  return (
    <SesionCtx.Provider value={valorSesion}>
      <RecursosCtx.Provider value={recursos}>
        <AccionesChatCtx.Provider value={acciones}>
          <ChatCtx.Provider value={valorChat}>
            <NavRealCtx.Provider value={valorNav}>
              {children}
            </NavRealCtx.Provider>
          </ChatCtx.Provider>
        </AccionesChatCtx.Provider>
      </RecursosCtx.Provider>
    </SesionCtx.Provider>
  );
}

function usar<T>(ctx: Context<T | null>): T {
  const c = useContext(ctx);
  if (!c) throw new Error("hook de estado/real fuera de ConexionProvider");
  return c;
}

export function useSesion() {
  const { fase, sesion, revocada, emparejar, olvidar } = usar(SesionCtx);
  return { fase, sesion, revocada, emparejar, olvidar };
}

/** El cliente de la sesión (o ninguno): para lo que sube binario, como el dictado. */
export function useClienteReal(): Cliente | null {
  return usar(SesionCtx).cliente;
}

/** Lo que solo envía (compositor, secretos, opciones): estable, no se repinta con el hilo. */
export function useAccionesChatReal(): AccionesChatValor {
  return usar(AccionesChatCtx);
}

/** El hilo: se repinta con cada `delta`. Solo para el chat. */
export function useChatReal() {
  const c = usar(ChatCtx);
  const a = usar(AccionesChatCtx);
  const n = useContext(NavRealCtx);
  return {
    ...c.chat,
    conectado: c.conectado,
    linea: c.linea,
    historialListo: c.historialListo,
    instancia: c.instancia,
    ...a,
    cargarAnteriores: c.cargarAnteriores,
    /** Corta el turno en curso como `/stop` (`POST /api/tareas/actual/parar`). */
    parar: () => void n?.parar("actual").catch(() => {}),
    puedeParar: true as const,
    navegadorEnVivo: c.instancia?.capacidades.navegador_en_vivo === true,
  };
}

/** El navegador de la secre en modo real; `null` fuera de `ChatRealProvider`. */
export function useNavegadorReal(): NavegadorRealValor | null {
  return useContext(NavRealCtx);
}

/** La hora de las barras de Deshacer en modo real: corre cada 200 ms solo mientras `activo` (hay alguna), en quien la lee. */
export function useAhoraReal(activo: boolean): number {
  const [ahora, setAhora] = useState(() => Date.now());
  useEffect(() => {
    setAhora(Date.now());
    if (!activo) return;
    const iv = setInterval(() => setAhora(Date.now()), 200);
    return () => clearInterval(iv);
  }, [activo]);
  return ahora;
}

export type Recurso<T> = { datos: T | null; cargando: boolean; error: string | null; recargar: () => Promise<void> };

/** Lee de la caché compartida y la pide al montar (si ya está fresca o en camino, no sale nada a la red). */
function useRecurso<T>(elegir: (r: Recursos) => Cache<T>): Recurso<T> {
  const { cliente } = usar(SesionCtx);
  const r = elegir(usar(RecursosCtx));
  const e = useSyncExternalStore(r.suscribir, r.obtener);
  useEffect(() => {
    if (cliente) void r.pedir();
  }, [r, cliente]);
  /** «tirar para recargar» y «Reintentar»: a la red aunque esté fresco */
  const recargar = useCallback(() => (cliente ? r.pedir({ forzar: true }) : Promise.resolve()), [r, cliente]);
  return useMemo(() => ({ ...e, recargar }), [e, recargar]);
}

export function usePlazos(): Recurso<PlazoApi[]> {
  return useRecurso((r) => r.plazos);
}

export function useConexiones(): Recurso<ConexionApi[]> {
  return useRecurso((r) => r.conexiones);
}

export function useAvisos(): Recurso<AvisoApi[]> {
  return useRecurso((r) => r.avisos);
}

/** Cada vez que llegó un aviso (`GET /api/avisos/<id>/ocurrencias`). Lanza si no se pudo. */
export function useCargarOcurrencias(): (id: string) => Promise<OcurrenciasApi> {
  const { cliente } = usar(SesionCtx);
  return useCallback(
    async (id: string) => {
      if (!cliente) throw new SinRed();
      return cliente.ocurrencias(id);
    },
    [cliente],
  );
}

/** Resuelve un aviso en la caja y vuelve a leer la Bandeja. Lanza si no se pudo. */
export function useResolverAviso(): (id: string) => Promise<void> {
  const { cliente } = usar(SesionCtx);
  const avisos = usar(RecursosCtx).avisos;
  return useCallback(
    async (id: string) => {
      if (!cliente) throw new SinRed();
      const uid = `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
      await cliente.resolverAviso(id, uid);
      await avisos.pedir({ forzar: true });
    },
    [cliente, avisos],
  );
}

export function useInstancia() {
  const { instancia, conectado, linea } = usar(SesionCtx);
  return { instancia, conectado, linea, navegadorEnVivo: instancia?.capacidades.navegador_en_vivo === true };
}

/** Los dispositivos emparejados con la caja: sin caché (se miran poco), y «Quitar» revoca y vuelve a leer. */
export function useDispositivos(): Recurso<DispositivoEmparejado[]> & { quitar: (id: string) => Promise<void> } {
  const { cliente } = usar(SesionCtx);
  const [e, setE] = useState<{ datos: DispositivoEmparejado[] | null; cargando: boolean; error: string | null }>({ datos: null, cargando: true, error: null });
  const recargar = useCallback(async () => {
    if (!cliente) return;
    setE((p) => ({ ...p, cargando: true, error: null }));
    try {
      const r = await cliente.dispositivos();
      setE({ datos: r.dispositivos, cargando: false, error: null });
    } catch (err) {
      setE((p) => ({ ...p, cargando: false, error: textoDeError(err) }));
    }
  }, [cliente]);
  useEffect(() => {
    void recargar();
  }, [recargar]);
  const quitar = useCallback(
    async (id: string) => {
      if (!cliente) throw new SinRed();
      await cliente.revocar(id);
      await recargar();
    },
    [cliente, recargar],
  );
  return useMemo(() => ({ ...e, recargar, quitar }), [e, recargar, quitar]);
}

/**
 * «Desemparejar este iPhone»: avisa a la caja (si contesta) y borra la sesión del Keychain y la
 * caché. Sin red, se olvida igual: el iPhone deja de hablarle y la caja lo verá sin uso.
 */
export function useDesemparejar(): () => Promise<void> {
  const { cliente, sesion, olvidar } = usar(SesionCtx);
  return useCallback(async () => {
    if (cliente && sesion) await cliente.revocar(sesion.dispositivo.id).catch(() => {});
    await olvidar();
  }, [cliente, sesion, olvidar]);
}
