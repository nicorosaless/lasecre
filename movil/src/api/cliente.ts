/**
 * Cliente HTTP de la instancia: `Authorization: Bearer`, timeout y errores tipados
 * (`SinRed`, `NoAutorizado`, `Servidor`). Usa el `fetch` global (o el que se le pase);
 * el SSE va aparte, en `sse.ts`, porque necesita streaming.
 */
import { API_APP, CABECERA_API } from "../actualizar/compat";
import { NoAutorizado, Servidor, SinRed } from "./errores";
import type {
  Actualizacion,
  ConexionApi, RespuestaDisponibles,
  DispositivoEmparejado,
  FiltrosApi,
  Instancia,
  PlazoApi,
  RespuestaAdjunto,
  RespuestaAprobacion,
  RespuestaTranscribir,
  OcurrenciasApi, RespuestaAvisos,
  RespuestaEmparejar,
  RespuestaHistorial,
  RespuestaMensaje,
  RespuestaSecreto,
} from "./tipos";

export type ModoWeb = "movil" | "escritorio";
export type EdicionWeb = {
  sitio: string; edicion: string;
  campo: {
    tipo: "text" | "textarea" | "email" | "tel" | "url" | "search" | "number" | "date" | "time"
      | "file" | "select" | "checkbox" | "radio" | "button" | "submit";
    etiqueta: string; acepta?: string; opciones?: string[]; deshabilitadas?: number[]; indice?: number; marcado?: boolean; maximo?: number;
  };
};
export type ImagenControl = {
  ventana?: string; emergente?: boolean; acceso?: string;
  modo?: ModoWeb;
  jpeg: string; ancho: number; alto: number; privada?: boolean; cuenta?: "guardada" | "nueva" | null;
  sitio: string; atras: boolean; adelante: boolean;
};
type CambioSitio = { destino: string; confirmacion: string };
export type GestoWeb = { tipo: "ver" | "atras" | "adelante" | "recargar" }
  | { tipo: "archivo"; edicion: string; nombre: string; datos: Blob; confirmado: true }
  | { tipo: "acceder"; sitio: string; acceso: string; confirmado: true }
  | { tipo: "aplicar"; edicion: string; valor: string; confirmado: true }
  | { tipo: "abrir_ventana"; ventana: string }
  | { tipo: "cerrar_ventana" }
  | { tipo: "modo"; modo: ModoWeb }
  | { tipo: "direccion"; url: string }
  | { tipo: "buscar"; consulta: string; texto: string }
  | { tipo: "continuar"; confirmacion: string }
  | { tipo: "toque" | "desplazar"; x: number; y: number };

export type HiloPendiente = {
  id: string; titulo: string; enlace: string; estado: "pregunta" | "aprobacion"; peticion: string;
  preguntas: { id: string; texto: string; opciones: string[] }[];
};

export type AjustesAvisos = {
  grupos: { id: string; nombre: string; auto: string }[];
  opciones: { id: string; nombre: string; detalle: string }[];
  niveles: Record<string, string>;
  silencio: { activo: boolean; inicio: number; fin: number };
  agrupar: "grupo" | "todo";
};

export type CambiosAvisos = Partial<Pick<AjustesAvisos, "niveles" | "silencio" | "agrupar">>;

type Respuesta = { ok: boolean; status: number; json(): Promise<unknown> };
export type FetchSimple = (
  url: string,
  init: { method?: string; headers?: Record<string, string>; body?: string | Blob; signal?: AbortSignal },
) => Promise<Respuesta>;

export const TIMEOUT_MS = 15_000;
/** El dictado por la CPU de tu ordenador tarda (el enlace corta a los 120 s). */
export const TIMEOUT_TRANSCRIBIR_MS = 130_000;
/** Un adjunto de hasta 25 MB por Tailscale. */
export const TIMEOUT_ADJUNTO_MS = 120_000;
/** Lo del onboarding que habla con el proveedor o reinicia la secre: hasta 30 s (docs/lasecre/onboarding-v2.md). */
export const TIMEOUT_ONBOARDING_MS = 45_000;

type Config = { url: string; token: string | null; fetch?: FetchSimple; timeoutMs?: number; alRevocar?: () => void };

function base(url: string) {
  return url.replace(/\/+$/, "");
}

/** Un cuerpo binario (audio, adjunto) con su `Content-Type`, en vez de JSON. */
type Binario = { datos: Blob; tipo: string; timeoutMs: number };

async function llamar<T>(cfg: Config, metodo: "GET" | "POST" | "PUT" | "PATCH" | "DELETE", ruta: string, cuerpo?: unknown, binario?: Binario): Promise<T> {
  const f = cfg.fetch ?? (globalThis.fetch as unknown as FetchSimple);
  const corte = new AbortController();
  const t = setTimeout(() => corte.abort(), binario?.timeoutMs ?? cfg.timeoutMs ?? TIMEOUT_MS);
  // La versión de API de este JS (contratos-app §6.6): el ordenador sabe si encajamos.
  const headers: Record<string, string> = { Accept: "application/json", [CABECERA_API]: String(API_APP) };
  if (cfg.token) headers.Authorization = `Bearer ${cfg.token}`;
  if (binario) headers["Content-Type"] = binario.tipo;
  else if (cuerpo !== undefined) headers["Content-Type"] = "application/json";
  let r: Respuesta;
  try {
    r = await f(`${base(cfg.url)}${ruta}`, {
      method: metodo,
      headers,
      body: binario ? binario.datos : cuerpo === undefined ? undefined : JSON.stringify(cuerpo),
      signal: corte.signal,
    });
  } catch {
    throw corte.signal.aborted ? new SinRed("Tu máquina no contesta", "tiempo") : new SinRed();
  } finally {
    clearTimeout(t);
  }
  let datos: unknown = null;
  try {
    datos = await r.json();
  } catch {
    datos = null;
  }
  if (r.ok) return datos as T;
  const error = (datos as { error?: unknown } | null)?.error;
  if (cfg.token && (r.status === 401 || r.status === 403)) {
    if (r.status === 401) cfg.alRevocar?.();
    throw new NoAutorizado(r.status, typeof error === "string" ? error : undefined);
  }
  throw new Servidor(r.status, typeof error === "string" ? error : errorEnPalabras(r.status), datos);
}

/** Un error sin texto del servidor, en palabras. */
function errorEnPalabras(estado: number): string {
  if (estado === 404) return "Tu ordenador tiene una versión de la secre sin esto; actualízala";
  if (estado >= 500) return "Tu ordenador ha fallado al responder";
  return "Tu ordenador no ha aceptado la petición";
}

export type MotivoEmparejar = "invalido" | "codigo" | "no_dueno" | "caducado" | "demasiados" | "servidor" | "sin_red";

const TEXTO_MOTIVO: Record<MotivoEmparejar, string> = {
  invalido: "Ese código no tiene buena pinta",
  codigo: "Ese código no existe",
  no_dueno: "Esta máquina es de otra cuenta de Tailscale",
  caducado: "El código ha caducado o ya se usó. Pide otro",
  demasiados: "Demasiados intentos. Espera un minuto",
  servidor: "Tu máquina ha fallado. Prueba otra vez",
  sin_red: "No llego a tu máquina. ¿Tienes Tailscale encendido?",
};

export class ErrorEmparejar extends Error {
  readonly motivo: MotivoEmparejar;
  constructor(motivo: MotivoEmparejar) {
    super(TEXTO_MOTIVO[motivo]);
    this.name = "ErrorEmparejar";
    this.motivo = motivo;
  }
}

/** `POST /api/emparejar` (sin token: el código es la llave). */
export async function emparejar(o: {
  url: string;
  codigo: string;
  nombre: string;
  plataforma?: string;
  fetch?: FetchSimple;
  timeoutMs?: number;
}): Promise<RespuestaEmparejar> {
  try {
    return await llamar<RespuestaEmparejar>({ url: o.url, token: null, fetch: o.fetch, timeoutMs: o.timeoutMs }, "POST", "/api/emparejar", {
      codigo: o.codigo,
      nombre: o.nombre,
      plataforma: o.plataforma ?? "ios",
    });
  } catch (e) {
    if (e instanceof SinRed) throw new ErrorEmparejar("sin_red");
    const s = e instanceof Servidor ? e.estado : 0;
    const motivo: MotivoEmparejar =
      s === 400 ? "invalido" : s === 401 ? "codigo" : s === 403 ? "no_dueno" : s === 410 ? "caducado" : s === 429 ? "demasiados" : "servidor";
    throw new ErrorEmparejar(motivo);
  }
}

export function crearCliente(cfg: { url: string; token: string; fetch?: FetchSimple; timeoutMs?: number; alRevocar?: () => void }) {
  const get = <T>(ruta: string) => llamar<T>(cfg, "GET", ruta);
  const post = <T>(ruta: string, cuerpo: unknown) => llamar<T>(cfg, "POST", ruta, cuerpo);
  const lento = (metodo: "POST" | "PUT", ruta: string, cuerpo: unknown) => llamar<unknown>({ ...cfg, timeoutMs: TIMEOUT_ONBOARDING_MS }, metodo, `/api/onboarding/${ruta}`, cuerpo);
  return {
    url: base(cfg.url),
    token: cfg.token,
    salud: () => get<{ ok: boolean; version: string }>("/salud"),
    instancia: () => get<Instancia>("/api/instancia"),
    /** `/api/actualizacion` (contratos-app §6): el estado, «Actualizar» y el canal del ordenador. */
    actualizacion: () => get<Actualizacion>("/api/actualizacion"),
    actualizarOrdenador: (uid: string) => post<Actualizacion>("/api/actualizacion", { accion: "instalar", uid }),
    cambiarActualizacion: (c: { canal?: "nightly" | "estable"; automatico?: boolean }) =>
      llamar<Actualizacion>(cfg, "PUT", "/api/actualizacion", c),
    dispositivos: () => get<{ dispositivos: DispositivoEmparejado[] }>("/api/dispositivos"),
    revocar: (id: string) => post<{ ok: boolean }>(`/api/dispositivos/${encodeURIComponent(id)}/revocar`, {}),
    enviarMensaje: (m: { uid: string; texto: string; adjuntos?: { id: string }[]; audio_transcrito?: string }) =>
      post<RespuestaMensaje>("/api/chat/mensajes", m),
    /** `POST /api/transcribir`: el audio (m4a) a tu ordenador; vuelve el texto. */
    transcribir: (audio: Blob, tipo = "audio/m4a") =>
      llamar<RespuestaTranscribir>(cfg, "POST", "/api/transcribir", undefined, { datos: audio, tipo, timeoutMs: TIMEOUT_TRANSCRIBIR_MS }),
    /** `POST /api/chat/adjuntos?nombre=`: el fichero tal cual; vuelve su `id` para el mensaje. */
    subirAdjunto: (nombre: string, datos: Blob, tipo: string) =>
      llamar<RespuestaAdjunto>(cfg, "POST", `/api/chat/adjuntos?nombre=${encodeURIComponent(nombre)}`, undefined, {
        datos,
        tipo: tipo || "application/octet-stream",
        timeoutMs: TIMEOUT_ADJUNTO_MS,
      }),
    historial: (o: { antes?: number; limite?: number } = {}) => {
      const q = [o.antes !== undefined ? `antes=${o.antes}` : "", o.limite !== undefined ? `limite=${o.limite}` : ""].filter(Boolean).join("&");
      return get<RespuestaHistorial>(`/api/chat/historial${q ? `?${q}` : ""}`);
    },
    /** El SSE sin quedarse escuchando (`once=1`): texto crudo, para pruebas. */
    eventosUnaVez: (desde: number) => get<unknown>(`/api/chat/eventos?desde=${desde}&once=1`),
    /** «Esto falló» sobre la respuesta `seq` del diario; 200 con el mismo `id` si ya estaba apuntada. */
    marcarFallo: (m: { uid: string; seq: number; motivo?: string; version_app?: string }) =>
      post<{ ok: boolean; id: string; estado: "activo" | "deshecho"; duplicado: boolean }>("/api/chat/fallos", m),
    deshacerFallo: (id: string, uid: string) =>
      post<{ ok: boolean; id: string; estado: "deshecho" }>(`/api/chat/fallos/${encodeURIComponent(id)}/deshacer`, { uid }),
    /** Las respuestas marcadas que siguen activas. */
    fallos: () => get<{ ok: boolean; fallos: { id: string; seq: number }[] }>("/api/chat/fallos"),
    estadoAprobacion: (id: string) => get<RespuestaAprobacion>(`/api/aprobaciones/${encodeURIComponent(id)}`),
    decidir: (id: string, decision: "aprobar" | "rechazar", confirmacion?: string) =>
      post<RespuestaAprobacion>(`/api/aprobaciones/${encodeURIComponent(id)}`, { decision, confirmacion }),
    deshacer: (id: string) => post<RespuestaAprobacion>(`/api/aprobaciones/${encodeURIComponent(id)}/deshacer`, {}),
    tomarControl: (id: string) => post<ImagenControl & { permiso: string }>(
      `/api/tareas/${encodeURIComponent(id)}/control`, { accion: "tomar", identificado: true, modo: "movil" }),
    guardarCuentaWeb: (id: string, permiso: string, confirmar: string, username: string, password: string) =>
      llamar<{ ok: boolean }>({ ...cfg, timeoutMs: 65000 }, "POST", `/api/tareas/${encodeURIComponent(id)}/control`,
        { accion: "guardar_cuenta", permiso, confirmar, username, password }),
    seguirTu: (id: string) => post<{ control: "naru" }>(
      `/api/tareas/${encodeURIComponent(id)}/control`, { accion: "seguir_tu" }),
    devolverControl: (id: string, permiso: string) => post<{ control: "naru" }>(
      `/api/tareas/${encodeURIComponent(id)}/control`, { accion: "devolver", permiso }),
    gestoWeb: (id: string, permiso: string, seq: number, gesto: GestoWeb) => {
      type Resultado = ImagenControl | EdicionWeb | CambioSitio | { consulta: string; sitio: string };
      const ruta = `/api/tareas/${encodeURIComponent(id)}/entrada`;
      if (gesto.tipo === "archivo") {
        const { datos, ...resto } = gesto;
        const tipo = "application/vnd.naru.archivo";
        const meta = JSON.stringify({ permiso, seq, ...resto, mime: datos.type }) + "\n";
        return llamar<Resultado>(cfg, "POST", ruta, undefined, {
          datos: new Blob([meta, datos], { type: tipo }), tipo, timeoutMs: TIMEOUT_ADJUNTO_MS,
        });
      }
      return llamar<Resultado>(gesto.tipo === "acceder" ? { ...cfg, timeoutMs: 90000 } : cfg,
        "POST", ruta, { permiso, seq, ...gesto });
    },
    /** Detiene una tarea o el turno actual. */
    pararTarea: (id: string) => post<{ ok: boolean; estado?: string; aprobaciones_anuladas?: string[] }>(`/api/tareas/${encodeURIComponent(id)}/parar`, {}),
    /** Directo, sin cola ni reintentos: el valor no se guarda en ningún sitio. */
    enviarSecreto: (token: string, cuerpo: { valores?: Record<string, string>; accion?: "enviar" | "cancelar"; guardar_pw?: boolean }) =>
      post<RespuestaSecreto>(`/api/secretos/${encodeURIComponent(token)}`, cuerpo),
    plazos: () => get<{ ok: true; plazos: PlazoApi[] }>("/api/plazos"),
    /** solo los ocultos, para volver a mostrarlos */
    plazosOcultos: () => get<{ ok: true; plazos: PlazoApi[] }>("/api/plazos?ocultos=1"),
    conexiones: () => get<{ ok: true; conexiones: ConexionApi[] }>("/api/conexiones"),
    disponibles: (o: { q?: string; pagina?: number } = {}) => {
      const q = [o.q ? `q=${encodeURIComponent(o.q)}` : "", o.pagina ? `pagina=${o.pagina}` : ""].filter(Boolean).join("&");
      return get<RespuestaDisponibles>(`/api/conexiones/disponibles${q ? `?${q}` : ""}`);
    },
    /** Tras volver del permiso: espera en tu ordenador (≤ `esperar` s) a que Composio la dé por activa. */
    estadoConexion: (id: string, o: { cuenta?: string; esperar?: number } = {}) => {
      const q = [o.cuenta ? `cuenta=${encodeURIComponent(o.cuenta)}` : "", o.esperar ? `esperar=${o.esperar}` : ""].filter(Boolean).join("&");
      return get<{ ok: true; estado: "activa" | "pendiente" | "fallida" | "ninguna"; conectada: boolean }>(
        `/api/conexiones/${encodeURIComponent(id)}/estado${q ? `?${q}` : ""}`,
      );
    },
    /** «Probar ahora»: la sonda de esa conexión en tu ordenador; vuelve la fila nueva. */
    probarConexion: (id: string) => post<{ ok: true; conexion: ConexionApi }>(`/api/conexiones/${encodeURIComponent(id)}/probar`, {}),
    /** El enlace de Composio para dar permiso (`id` = toolkit o fila); `volver`, el esquema de la app. */
    conectarConexion: (id: string, volver?: string) =>
      post<{ ok: true; url: string; cuenta?: string }>(`/api/conexiones/${encodeURIComponent(id)}/conectar`, volver ? { volver } : {}),
    actividad: () => get<{ hilos: HiloPendiente[] }>("/api/actividad"),
    responderHilo: (id: string, peticion: string, respuestas: Record<string, string | number>) =>
      post<{ ok: boolean }>("/api/actividad/responder", { id, peticion, respuestas }),
    ajustes: () => get<AjustesAvisos>("/api/ajustes"),
    guardarAjustes: (cambios: CambiosAvisos) => post<AjustesAvisos>("/api/ajustes", cambios),
    probarAviso: (grupo: string) => post<{ enviado: boolean; motivo?: string }>("/api/prueba", { grupo, urgencia: "normal" }),
    desactivarAvisos: () => post<{ ok: boolean }>("/api/dispositivo", { app: "com.nicorosales.naru", desactivar: true }),
    avisos: () => get<RespuestaAvisos>("/api/avisos"),
    /** `POST /api/avisos/<id>/accion`: hecho, archivar o silenciar, si caben. 409 si no. */
    actuarAviso: (id: string, accion: "hecho" | "archivar" | "silenciar", uid: string) =>
      post<{ ok: boolean; estado: string }>(`/api/avisos/${encodeURIComponent(id)}/accion`, { accion, uid }),
    /* ---------- lasecre (docs/lasecre/contratos-app.md) ---------- */
    /** Onboarding v2 (docs/lasecre/onboarding-v2.md). Se lee con `leerOnboarding` e `interpretarConectar`. */
    onboarding: () => get<unknown>("/api/onboarding"),
    /** Las claves van directas, sin cola ni reintentos: no se guardan en el iPhone. */
    ponerCerebro: (c: { opcion: string; clave?: string; api?: string }) => lento("POST", "cerebro", c),
    guardarComposio: (clave: string) => lento("PUT", "composio", { clave }),
    conectarHerramienta: (id: string, volver: string) => lento("POST", `herramientas/${encodeURIComponent(id)}/conectar`, { volver }),
    vueltaHerramienta: (id: string, url: string) => lento("POST", `herramientas/${encodeURIComponent(id)}/vuelta`, { url }),
    claveHerramienta: (id: string, token: string) => lento("POST", `herramientas/${encodeURIComponent(id)}/token`, { token }),
    finOnboarding: () => lento("POST", "fin", {}),
    /** Informes de fallos para GitHub (§7): leer con `leerInformes`. 404 en un ordenador viejo. */
    informes: () => get<unknown>("/api/issues"),
    publicarInforme: (id: string) => post<{ ok: boolean; estado: string; detalle?: string }>(`/api/issues/${encodeURIComponent(id)}/publicar`, {}),
    descartarInforme: (id: string) => post<{ ok: boolean; estado: string }>(`/api/issues/${encodeURIComponent(id)}/descartar`, {}),
    deshacerCambio: (id: string, uid: string) => post<{ ok: true; texto?: string }>(`/api/cambios/${encodeURIComponent(id)}/deshacer`, { uid }),
    silencio: () => get<{ ok: true; hasta: string | null }>("/api/silencio"),
    guardarSilencio: (hasta: string | null) => llamar<{ ok: true; hasta: string | null }>(cfg, "PUT", "/api/silencio", { hasta }),
    /** Bandeja v3: al abrir un aviso, deja de contar como «Sin leer». Un enlace viejo responde 409 o 404: se ignora. */
    marcarLeido: (id: string, uid: string) => post<{ ok: boolean; estado: string }>(`/api/avisos/${encodeURIComponent(id)}/accion`, { accion: "leido", uid }),
    deshacerAviso: (id: string, uid: string) => post<{ ok: boolean; estado: string }>(`/api/avisos/${encodeURIComponent(id)}/deshacer`, { uid }),
    filtros: () => get<FiltrosApi & { ok: true }>("/api/bandeja/filtros"),
    guardarFiltros: (f: FiltrosApi) => llamar<FiltrosApi & { ok: true }>(cfg, "PUT", "/api/bandeja/filtros", f),
    crearPlazo: (p: Record<string, unknown>) => post<{ ok: true; plazo: PlazoApi }>("/api/plazos", p),
    editarPlazo: (id: string, p: Record<string, unknown>) => llamar<{ ok: true; plazo: PlazoApi }>(cfg, "PATCH", `/api/plazos/${encodeURIComponent(id)}`, p),
    borrarPlazo: (id: string) => llamar<{ ok: true; borrado?: PlazoApi }>(cfg, "DELETE", `/api/plazos/${encodeURIComponent(id)}`),
    ocultarPlazo: (id: string, ocultar: boolean) => post<{ ok: true }>(`/api/plazos/${encodeURIComponent(id)}/${ocultar ? "ocultar" : "mostrar"}`, {}),
    ocurrencias: (id: string) => get<OcurrenciasApi>(`/api/avisos/${encodeURIComponent(id)}/ocurrencias`),
    /** `POST /api/avisos/<id>/respuesta`; `uid` hace idempotente el reintento. */
    resolverAviso: (id: string, uid: string) =>
      post<{ ok: boolean; estado?: string }>(`/api/avisos/${encodeURIComponent(id)}/respuesta`, { accion: "resuelto", uid, origen: "app" }),
  };
}

export type Cliente = ReturnType<typeof crearCliente>;
