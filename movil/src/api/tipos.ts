/**
 * Tipos del contrato v1 (docs/onboarding/contrato-v1.md) y del chat de la app
 * (lasecre/chat_app.py, scripts/secre-enlace-t3). Solo tipos: sin React Native,
 * para que los módulos puros y sus tests en Node los compartan.
 */

/* ---------- emparejamiento, instancia y dispositivo (§3) ---------- */

export type Dispositivo = { id: string; nombre: string };

export type InstanciaResumen = { nombre: string; dueno: string; url: string };

/** `POST /api/emparejar` → 200 */
export type RespuestaEmparejar = {
  ok: true;
  token: string;
  dispositivo: Dispositivo;
  instancia: InstanciaResumen;
};

/** `GET /api/instancia` */
export type Instancia = {
  nombre: string;
  /** nombre o login del dueño; `null` si la caja no lo sabe */
  dueno: string | null;
  version: string;
  modulos: string[];
  /** `voz`: el ordenador tiene la web de la voz (la llamada). Sin el campo, no. */
  capacidades: { navegador_en_vivo: boolean; voz?: boolean };
  /** la caja de antes, sin `instancia.toml`: `modulos` llega vacío pero tiene todo lo de la UPC */
  legado?: true;
  /** aditivo (Naru v2): «Tu ordenador»; vacío si no se pudo leer */
  maquina?: MaquinaApi | Record<string, never>;
  /** aditivo (lasecre, contratos-app §6.6): la API que habla el ordenador; sin ella, la 1 */
  api?: { version: number; minima_app: number; testflight?: string };
};

/** `GET /api/actualizacion` (contratos-app §6.1) */
export type Actualizacion = {
  ok: boolean;
  actual: { version: string | null; canal: string | null; secuencia: number | null };
  anterior: string | null;
  canal: "nightly" | "estable";
  automatico: boolean;
  fuente: boolean;
  fase: string | null;
  version_en_curso: string | null;
  disponible: { version?: string; canal?: string; comprobado?: string } | null;
  ultimo: { version: string; resultado: string; cuando: string; motivo: string } | null;
  api?: { version: number; minima_app: number };
  app?: { api: number; compatible: boolean; que_hacer: "actualizar_ordenador" | "actualizar_app" | null };
  error?: string;
  repetida?: boolean;
};

export type MaquinaApi = {
  /** el de Tailscale («marta-portatil») */
  nombre: string;
  tailscale: { conectado: boolean; ip: string | null };
  encendido_desde: string | null;
  servicio_desde?: string | null;
  version: string;
  commit: string | null;
  dueno: string | null;
};

/** `GET /api/dispositivos` */
export type DispositivoEmparejado = Dispositivo & {
  plataforma: string;
  creado: string;
  ultimo_uso: string | null;
  este: boolean;
};

/** Lo que guarda la app en el Keychain. Nunca en AsyncStorage. */
export type Sesion = {
  url: string;
  token: string;
  dispositivo: Dispositivo;
  instancia?: InstanciaResumen;
};

/* ---------- el diario del chat (chat_app.DiarioChat._como_dict) ---------- */

export type TipoPersistido = "entrada" | "final" | "tarjeta" | "secreto_estado" | "aviso" | "sistema";

/** Una fila de `chat.sqlite3`. Llega por el historial y por el SSE con `id:` = `seq`. */
export type Registro = {
  seq: number;
  uid: string | null;
  tipo: TipoPersistido;
  autor: string;
  texto: string;
  payload: Record<string, unknown>;
  creado: string;
  /** solo en `entrada` */
  adjuntos?: unknown[];
  entregado?: boolean;
};

/** `POST /api/transcribir`: lo dictado, transcrito en tu ordenador (Cohere Nano). */
export type RespuestaTranscribir = { ok: true; texto: string; ms: number; modelo: string; via: "gpu" | "cpu" };

/** Un adjunto del chat: lo que devuelve `POST /api/chat/adjuntos` y lo que lleva la entrada. */
export type AdjuntoApi = { id: string; nombre: string; tipo: string; bytes: number };
export type RespuestaAdjunto = AdjuntoApi & { ok: true };
/** En el mensaje, la cola y la burbuja. `uri`: el fichero en este iPhone, solo para la miniatura. */
export type AdjuntoMensaje = AdjuntoApi & { uri?: string };

/** Payload de una `tarjeta` (CanalApp.tarjeta / CanalApp.final). */
export type PayloadTarjeta =
  | {
      clase: "aprobacion";
      solicitud_id: string;
      texto: string;
      irreversible: boolean;
      acciones: string[];
      turno?: string;
    }
  | { clase: "necesito"; solicitud_id: string; texto: string; cajita_id?: string; turno?: string }
  | { clase: "siguiente"; opciones: string[]; turno?: string }
  | { clase: string; turno?: string; texto?: string; [k: string]: unknown };

/** Estados de `secreto_estado` que escribe `secreto_inline`. */
export type EstadoCajita = "entregada" | "cancelada" | "error";

/* ---------- lo que solo viaja por el bus en vivo (no se guarda nunca) ---------- */

/**
 * Un trozo del segmento en curso (`turno` + `n`: lo que va entre dos `final`).
 * `completo` (enlace nuevo) es el texto entero del segmento y se sustituye;
 * sin él (plugin de antes), `texto` es lo nuevo y se suma.
 */
export type DatosDelta = { turno: string; texto: string; completo?: string; n?: number; segmento?: string };
export type DatosEstado = { turno: string; herramienta: string; paso: string };
/** El canal lateral de una cajita. `token` solo vive en memoria. */
export type CampoSecreto = { nombre: string; etiqueta?: string; secreto?: boolean; otp?: boolean; numerico?: boolean };
export type DatosSecreto = { host?: string; caduca_en?: string; turno?: string; cajita_id: string; token: string; solicitud_id?: string; etiqueta?: string; campos?: CampoSecreto[] };
export type DatosSnapshot = { turno: string; texto: string; n?: number; segmento?: string };

/** Un evento del SSE ya parseado (`event:` + `data:` JSON). */
export type EventoChat =
  | { tipo: "entrada" | "final" | "tarjeta" | "secreto_estado" | "aviso" | "sistema"; datos: Registro }
  | { tipo: "delta"; datos: DatosDelta }
  | { tipo: "estado"; datos: DatosEstado }
  | { tipo: "secreto"; datos: DatosSecreto }
  | { tipo: "snapshot"; datos: DatosSnapshot }
  /** algo cambió en la Bandeja, los Plazos o los filtros (también si lo hizo Naru) */
  | { tipo: "bandeja"; datos: { version: number; que: "avisos" | "plazos" | "filtros" | string } }
  /** onboarding: el ordenador detectó que una cuenta o un token cambió (`docs/lasecre/contratos-app.md` § 2.4) */
  | { tipo: "conexion"; datos: { nodo?: unknown } }
  /** la secre cambió algo de la app; con «Deshacer» (`docs/lasecre/contratos-app.md` § 3) */
  | { tipo: "cambio"; datos: Record<string, unknown> }
  /** el ordenador se está actualizando: cada cambio de fase (`docs/lasecre/contratos-app.md` § 6.5) */
  | { tipo: "actualizacion"; datos: Record<string, unknown> }
  /** el navegador de la secre (`estado/navegadorReal.ts`): no son del hilo */
  | { tipo: "tarea" | "paso" | "fotograma"; datos: Record<string, unknown> };

/* ---------- respuestas de las rutas del chat ---------- */

/** `POST /api/chat/mensajes` → 202 */
export type RespuestaMensaje = { ok: true; seq: number; uid: string; estado: "entregado" | "en_cola"; duplicado: boolean };

/** `GET /api/chat/historial` */
export type RespuestaHistorial = { ok: true; eventos: Registro[]; ultimo_seq: number };

/** `POST /api/aprobaciones/<id>[/deshacer]` (ColaDeshacer._vista y `aprobacion`). */
export type RespuestaAprobacion = {
  ok: boolean;
  id: string;
  estado: "pendiente_deshacer" | "ejecutada" | "cancelada" | "ya_ejecutada" | "fallida" | "desconocida" | "caducada" | "pendiente" | "ejecutando";
  decision?: "aprobar" | "rechazar";
  deshacer_hasta?: string;
  segundos?: number;
  resultado?: string;
  error?: string;
  repetida?: boolean;
};

/** `POST /api/secretos/<token>` */
export type RespuestaSecreto = { ok: boolean; cajita_id?: string; estado?: EstadoCajita; error?: string };

/* ---------- plazos, conexiones y avisos ---------- */

export type EstadoEntrega = "entregada" | "declarada" | "pendiente" | "desconocido";

/** `GET /api/plazos` → `plazos[]`. Toda fecha lleva `fuente`; sin fecha, `plazo_confirmado: false`. */
export type PlazoApi = {
  id: string;
  origen: string;
  titulo: string;
  asignatura: string;
  fecha: string | null;
  fuente: string;
  estado_entrega: EstadoEntrega;
  plazo_confirmado: boolean;
  url: string;
  /** aditivos (R7): pueden faltar en un enlace viejo */
  fuente_nombre?: string;
  asignatura_corta?: string;
  asignatura_nombre?: string;
  vencido?: boolean;
  /** aditivos (plazos generales): de dónde sale y qué hay que hacer; `cita`, el texto del correo */
  categoria?: CategoriaPlazo;
  tipo?: TipoPlazo;
  cita?: string;
  /** aditivos (P2): apuntado a mano, oculto y lo que se puede hacer con él */
  manual?: boolean;
  oculto?: boolean;
  acciones?: AccionPlazo[];
  nota?: string;
};

export type CategoriaPlazo = "universidad" | "tareas" | "agenda" | "correo" | "otros";
export type TipoPlazo = "entrega" | "examen" | "tarea" | "invitacion" | "respuesta" | "plazo_escrito";

/** `GET /api/conexiones` → `conexiones[]` (CAMPOS_CONEXION + `ok`). `nombre` es el id interno: no se pinta. */
export type ConexionApi = {
  nombre: string;
  /** aditivos (R8): pueden faltar en un enlace viejo; entonces manda `estado/conexiones.ts` */
  nombre_visible?: string;
  servicio?: string;
  /** «UPC» / «Google»: distingue dos del mismo servicio */
  cuenta?: string | null;
  clase?: "app" | "servicio" | "mcp";
  /** el estado en palabras para la persona */
  mensaje?: string;
  /** solo si la persona tiene que hacer algo */
  necesita_accion?: boolean;
  /** enlace para volver a conectar; hoy el enlace no lo manda nunca */
  enlace?: string | null;
  tipo?: string;
  ultimo_ok?: string | null;
  ultimo_error?: string | null;
  error: string;
  clase_error?: string | null;
  desde?: string | null;
  fallos_seguidos?: number;
  abierto?: boolean;
  /** texto para el modelo; un enlace viejo aún lo manda. La app no lo lee nunca. */
  accion?: string | null;
  ok: boolean;
  /** aditivos (Naru v2): 1–2 frases para la hoja; toolkit si se vuelve a conectar desde la app; sin un ok en 48 h */
  detalle?: string;
  conectar?: string | null;
  vieja?: boolean;
  /** aditivos (P4): logo de Composio de lo conectado que el inventario no sigue; sin sonda */
  logo?: string | null;
  se_prueba?: boolean;
};

/** `GET /api/conexiones/disponibles` → `disponibles[]` */
export type DisponibleApi = {
  id: string;
  nombre: string;
  servicio: string;
  para: string;
  conectada: boolean;
  desde_la_app: boolean;
  varias: boolean;
  /** si no se conecta desde la app, cómo se hace en el ordenador */
  como: string;
  /** aditivos (P4): el catálogo entero de Composio y lo propio */
  categoria?: string;
  logo?: string | null;
  /** oauth: permiso en el navegador; clave: una clave de la app; sin_cuenta; ordenador: se configura allí */
  auth?: "oauth" | "clave" | "sin_cuenta" | "ordenador";
  cuentas?: number;
  propia?: boolean;
  sugerida?: { motivo: string } | null;
};

/** `GET /api/conexiones/disponibles?q=&pagina=&por_pagina=` */
export type RespuestaDisponibles = {
  ok: true;
  disponibles: DisponibleApi[];
  /** la caja aún baja la lista entera de apps: lo que viene es lo propio y lo conectado */
  cargando?: boolean;
  total?: number;
  pagina?: number;
  siguiente?: number | null;
};

/** `GET /api/avisos` (pagina_aviso.api). */
export type AvisoApi = {
  id: string;
  grupo: string;
  /** aditivo (R6) */
  grupo_nombre?: string;
  titulo: string;
  resumen: string;
  detalle: string;
  urgencia: string;
  resuelto: boolean;
  veces: number;
  primera: string;
  ultima: string;
  fuente: unknown;
  secre: string;
  respuestas: unknown[];
  /** aditivos (Bandeja v2): pueden faltar en un enlace viejo */
  titulo_completo?: string;
  /** `solo`: se cierra cuando se arregla (caja, CI, T3); `tu`: lo cierras tú; `info`: no pide nada */
  cierre?: "solo" | "tu" | "info";
  /** aditivos (P2): lo que cabe con el aviso, la principal primero; la app solo pinta esto */
  acciones?: AccionAviso[];
  categoria?: string;
  /** abierto: lo pone el núcleo o un módulo; la app trata lo que no conoce como `otro` */
  origen?: string;
  /** el remitente, si es un correo (para los filtros personalizados) */
  de?: string;
  /** aditivos (Bandeja v3, `docs/lasecre/contratos-app.md`): lo decide la secre; pueden faltar */
  leido?: boolean;
  pide_respuesta?: boolean;
  vigilando?: boolean;
  tema?: string | null;
  importante?: boolean;
  /** la línea pequeña sobre el título en «Para ti»: «Vence hoy · Atenea» */
  motivo?: string;
  /** ISO; cuándo cierra lo que pide (una entrega, una respuesta con fecha). `null` si no hay fuente. */
  vence?: string | null;
  /** de dónde sale `vence` («Atenea», «correo del profesor»); sin ella la app no pinta la fecha */
  vence_fuente?: string | null;
  /** si la fecha está confirmada en la fuente o es una lectura de la secre */
  plazo_confirmado?: boolean;
};

export type AccionAviso = "hecho" | "archivar" | "silenciar" | "responder" | "abrir";
export type AccionPlazo = "abrir" | "editar" | "borrar" | "ocultar" | "mostrar";

/** `GET|PUT /api/bandeja/filtros` */
export type FiltroPersonalApi = { id: string; nombre: string; remitente?: string; palabras?: string[]; categoria?: string; fuente?: string };
export type FiltrosApi = { orden: string[]; ocultos: string[]; personalizados?: FiltroPersonalApi[]; guardado?: boolean };

/** `GET /api/avisos/<id>/ocurrencias`: cada vez que llegó, de la más vieja a la más nueva. */
export type OcurrenciasApi = {
  ok: true;
  id: string;
  veces: number;
  primera: string;
  ultima: string;
  /** las que solo constan como cuenta: de antes de apuntarlas una a una, o podadas */
  sin_detalle: number;
  ocurrencias: { cuando: string; titulo: string; resumen: string }[];
};

export type RespuestaAvisos = { grupos: Record<string, { nombre: string; icono: string }>; avisos: AvisoApi[] };
