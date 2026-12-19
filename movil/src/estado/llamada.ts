/**
 * La llamada con Naru (M-15) sin React Native, para probarla con `node --test`.
 *
 * En real, el audio lo lleva la web de la voz (`voz/app/static/app.js`, WebRTC con la caja) dentro
 * de un WKWebView sin interfaz (`modules/naru/ios/VozNaru.swift`). El módulo nativo manda aquí lo que
 * la web dice de sí misma: fase, micro, nivel y fallos. La pantalla solo pinta este estado: no hay
 * reloj, silencio ni barras que no salgan de la llamada de verdad. En la demo, `simularDemo` hace de web.
 */

/** Las fases de la web (`ETIQUETAS` de app.js) más el «aún no» de antes de conectar. */
export type Fase = "conectando" | "escuchando" | "te oigo" | "pensando" | "hablando" | "error";

export type FalloVoz = { titulo: string; detalle?: string };

/** Lo que la web dice de sí misma cada vez que cambia algo a la vista. */
export type EventoEstado = {
      tipo: "estado";
      /** `estadoActual` de la web: colgado, conectando, escuchando, te oigo, pensando, hablando o error */
      estado: string;
      /** la pista del micro está apagada (`alternarMicro` de la web) */
      silenciado: boolean;
      /** hay pista de micro viva: el botón de silenciar sirve */
      micro: boolean;
      /** el iPhone no dejó sonar la voz sola: hace falta un toque */
      sonido: boolean;
      /** la caja de error de la web, si está a la vista */
      error: FalloVoz | null;
    };

/** Lo que manda `VozNaru` (evento `voz` del módulo `NaruNativo`) o `simularDemo`. */
export type EventoVoz =
  | EventoEstado
  /** nivel 0–1 del personaje de la web (voz de Naru al hablar, tu micro al escuchar); null = sin medidor */
  | { tipo: "nivel"; nivel: number | null }
  /** fallo antes de llegar a la web: sin red, sin permiso, otra página… */
  | { tipo: "fallo"; codigo: "permiso" | "red" | "pagina"; titulo: string; detalle?: string }
  /** el usuario pide volver a llamar: se vuelve a empezar */
  | { tipo: "reintentar" };

export type EstadoLlamada = {
  fase: Fase;
  silenciado: boolean;
  micro: boolean;
  nivel: number | null;
  sonido: boolean;
  /** fallo que corta la llamada */
  fallo: (FalloVoz & { accion: "reintentar" | "ajustes" }) | null;
  /** aviso con la llamada viva (se cortaron los eventos, pero el audio sigue) */
  aviso: string | null;
  /** cuándo conectó (ms): el reloj cuenta desde aquí */
  desde: number | null;
  /** cuándo acabó (ms): el reloj se congela */
  hasta: number | null;
  /** la web llegó a estar en llamada */
  empezada: boolean;
  /** la caja colgó después de empezar: la pantalla se va sola */
  terminada: boolean;
};

export const inicio: EstadoLlamada = {
  fase: "conectando",
  silenciado: false,
  micro: false,
  nivel: null,
  sonido: false,
  fallo: null,
  aviso: null,
  desde: null,
  hasta: null,
  empezada: false,
  terminada: false,
};

export const TEXTO = {
  llamando: "Llamando…",
  silenciado: "Micrófono silenciado",
  terminada: "Llamada terminada",
  sinPermiso: {
    titulo: "La secre no puede usar el micrófono",
    detalle: "Dale permiso en Ajustes > La secre > Micrófono y vuelve a llamar.",
  },
} as const;

const EN_LLAMADA = new Set<Fase>(["escuchando", "te oigo", "pensando", "hablando"]);
const ETIQUETAS: Record<Fase, string> = {
  conectando: TEXTO.llamando,
  escuchando: "Te escucho",
  "te oigo": "Te oigo",
  pensando: "Pensando…",
  hablando: "Hablando",
  error: "Llamada fallida",
};

function fase(estado: string): Fase | "colgado" | null {
  if (estado === "colgado" || estado === "error" || estado === "conectando") return estado;
  return EN_LLAMADA.has(estado as Fase) ? (estado as Fase) : null;
}

export function reducirLlamada(e: EstadoLlamada, ev: EventoVoz, ahora: number): EstadoLlamada {
  switch (ev.tipo) {
    case "reintentar":
      return inicio;
    case "nivel":
      return { ...e, nivel: ev.nivel == null ? null : Math.max(0, Math.min(1, ev.nivel)) };
    case "fallo":
      if (e.terminada) return e;
      return {
        ...e,
        fase: "error",
        micro: false,
        nivel: null,
        hasta: e.hasta ?? (e.desde != null ? ahora : null),
        fallo:
          ev.codigo === "permiso"
            ? { ...TEXTO.sinPermiso, accion: "ajustes" }
            : { titulo: ev.titulo, detalle: ev.detalle, accion: "reintentar" },
        aviso: null,
      };
    case "estado": {
      if (e.terminada) return e;
      const f = fase(ev.estado);
      if (f === null) return e;
      const base = { ...e, silenciado: ev.silenciado, micro: ev.micro, sonido: ev.sonido };
      if (f === "colgado") {
        // Antes de empezar, la web está en «colgado» porque aún no ha llamado (o lo ha dejado por un fallo).
        if (ev.error) return { ...base, fase: "error", micro: false, fallo: { ...ev.error, accion: "reintentar" }, aviso: null, hasta: e.hasta ?? (e.desde != null ? ahora : null) };
        if (!e.empezada) return base;
        return { ...base, micro: false, nivel: null, terminada: true, hasta: e.hasta ?? ahora, aviso: null };
      }
      if (f === "error") {
        const fallo = ev.error ?? { titulo: "La voz ha tenido un fallo.", detalle: "Vuelve a llamar." };
        return { ...base, fase: "error", micro: false, nivel: null, fallo: { ...fallo, accion: "reintentar" }, aviso: null, hasta: e.hasta ?? (e.desde != null ? ahora : null) };
      }
      if (f === "conectando") return { ...base, fase: f, fallo: null, aviso: ev.error ? unir(ev.error) : null };
      return {
        ...base,
        fase: f,
        fallo: null,
        aviso: ev.error ? unir(ev.error) : null,
        empezada: true,
        desde: e.desde ?? ahora,
        hasta: null,
      };
    }
  }
}

function unir(f: FalloVoz): string {
  return f.detalle ? `${f.titulo} ${f.detalle}` : f.titulo;
}

/** m:ss, o h:mm:ss pasada la hora. */
export function reloj(ms: number): string {
  const s = Math.max(0, Math.floor(ms / 1000));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const ss = String(s % 60).padStart(2, "0");
  return h > 0 ? `${h}:${String(m).padStart(2, "0")}:${ss}` : `${m}:${ss}`;
}

export type VistaLlamada = {
  fase: Fase;
  linea: string;
  reloj: string | null;
  silenciado: boolean;
  puedeSilenciar: boolean;
  /** altura de las barras: nivel real 0–1, «sin-nivel» (habla pero no hay medidor) o 0 (quietas) */
  barras: number | "sin-nivel";
  /** el halo late con tu voz mientras te escucha (0 = quieto) */
  halo: number;
  sonidoBloqueado: boolean;
  fallo: EstadoLlamada["fallo"];
  aviso: string | null;
  terminada: boolean;
};

export function presentar(e: EstadoLlamada, ahora: number): VistaLlamada {
  const enLlamada = EN_LLAMADA.has(e.fase) && !e.terminada;
  const linea = e.terminada
    ? TEXTO.terminada
    : e.fallo
      ? ETIQUETAS.error
      : e.silenciado && (e.fase === "escuchando" || e.fase === "te oigo")
        ? TEXTO.silenciado
        : ETIQUETAS[e.fase];
  const habla = enLlamada && e.fase === "hablando";
  const escucha = enLlamada && !e.silenciado && (e.fase === "escuchando" || e.fase === "te oigo");
  return {
    fase: e.fase,
    linea,
    reloj: e.desde == null ? null : reloj((e.hasta ?? ahora) - e.desde),
    silenciado: e.silenciado,
    puedeSilenciar: enLlamada && e.micro,
    barras: habla ? (e.nivel ?? "sin-nivel") : 0,
    halo: escucha ? (e.nivel ?? 0) : 0,
    sonidoBloqueado: enLlamada && e.sonido,
    fallo: e.terminada ? null : e.fallo,
    aviso: enLlamada ? e.aviso : null,
    terminada: e.terminada,
  };
}

/**
 * La demo: lo que diría la web en una charla de ejemplo. 2 s conectando y luego ciclos de 10 s
 * (te escucha, te oye, piensa, habla). En silencio no te oye: se queda escuchando.
 */
export function simularDemo(ms: number, silenciado: boolean): EventoEstado {
  const base = { tipo: "estado" as const, silenciado, micro: true, sonido: false, error: null };
  if (ms < 2000) return { ...base, estado: "conectando", micro: false };
  const s = Math.floor((ms - 2000) / 1000) % 10;
  if (s < 3) return { ...base, estado: "escuchando" };
  if (s < 5) return { ...base, estado: silenciado ? "escuchando" : "te oigo" };
  if (s < 6) return { ...base, estado: silenciado ? "escuchando" : "pensando" };
  return { ...base, estado: silenciado ? "escuchando" : "hablando" };
}
