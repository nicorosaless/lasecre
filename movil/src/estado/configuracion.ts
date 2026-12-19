import type { DispositivoEmparejado, MaquinaApi } from "../api/tipos";
import { diasEntre, fechaLarga, hace, hora, leerFecha } from "./adaptar";
import { faseConexion, type FaseConexion, type LineaConexion } from "./faseConexion";

/**
 * Configuración (revisión Naru real §2.4): el sitio único de todo lo de la app. Qué secciones y
 * filas salen según el modo, y los textos de la cabecera. Puro, para probarlo sin React Native.
 */

export type AccionConfig = "conexiones" | "silencio" | "actualizar" | "informes" | "dispositivos" | "desemparejar" | "apariencia" | "bienvenida";
export type IconoConfig = "plug" | "bell" | "moon" | "download" | "movil" | "slash" | "paint" | "book" | "info" | "file" | "github";

export type FilaConfig = {
  id: string;
  titulo: string;
  icono: IconoConfig;
  /** línea de debajo, en t2 (o en aviso si `aviso`) */
  sub?: string;
  /** valor a la derecha, sin flecha (nombre, versión) */
  valor?: string;
  /** qué abre; `null` = fila solo para leer */
  accion: AccionConfig | null;
  peligro?: boolean;
  aviso?: boolean;
};

export type SeccionConfig = { id: "tu-naru" | "este-iphone" | "aplicacion" | "acerca"; titulo: string; filas: FilaConfig[] };

/** «https://caja.tail2b4e.ts.net:8469/» → «caja.tail2b4e.ts.net». */
export function urlCorta(url: string | null | undefined): string | null {
  if (!url) return null;
  const host = url.replace(/^[a-z]+:\/\//i, "").split(/[/?#]/)[0]!.replace(/:\d+$/, "");
  return host || null;
}

/* ---------- «Tu ordenador» ---------- */

export type TarjetaOrdenador = {
  /** «La secre de Marta» o «Tu ordenador» */
  titulo: string;
  /** el nombre de la máquina en Tailscale; null si la caja no lo manda */
  nombre: string | null;
  estado: string;
  fase: FaseConexion;
  encendido: string | null;
  version: string | null;
  /** host corto de la URL emparejada */
  direccion: string | null;
  ip: string | null;
};

const ESTADO_FASE: Record<FaseConexion, string> = {
  conectado: "Conectado por Tailscale",
  reconectando: "Reconectando…",
  sin_conexion: "Sin conexión",
};

/** «Marta López» → «Marta»; un login con @ no es un nombre. */
function primerNombre(s: string | null | undefined): string | null {
  const n = s?.trim().split(/\s+/)[0];
  return n && !n.includes("@") ? n : null;
}

/** «Encendido desde hoy a las 9:05», «… ayer a las 22:40» o «… el lunes 30 de noviembre». */
export function encendidoDesde(s: string, ahora: Date): string | null {
  const f = leerFecha(s);
  if (!f) return null;
  const n = diasEntre(f.d, ahora);
  if (n === 0 && f.conHora) return `Encendido desde hoy a las ${hora(f.d)}`;
  if (n === -1 && f.conHora) return `Encendido desde ayer a las ${hora(f.d)}`;
  return `Encendido desde el ${fechaLarga(f.d, ahora)}`;
}

/** La fase que enseña la cabecera: lo que aún no se enseña (los primeros 800 ms) cuenta como conectado. */
export function faseTarjeta(l: LineaConexion, ahora: number): FaseConexion {
  const f = faseConexion(l, ahora);
  return f.visible ? f.fase : "conectado";
}

const esMaquina = (m: MaquinaApi | Record<string, never> | undefined): m is MaquinaApi => !!m && typeof (m as MaquinaApi).nombre === "string";

export function tarjetaOrdenador(o: {
  maquina: MaquinaApi | Record<string, never> | undefined;
  /** el de `/api/instancia` o la sesión, si la máquina no lo trae */
  dueno: string | null | undefined;
  fase: FaseConexion;
  url: string | null | undefined;
  ahora: Date;
}): TarjetaOrdenador {
  const m = esMaquina(o.maquina) ? o.maquina : null;
  const nombre = primerNombre(m?.dueno) ?? primerNombre(o.dueno);
  return {
    titulo: nombre ? `La secre de ${nombre}` : "Tu ordenador",
    nombre: m?.nombre || null,
    estado: ESTADO_FASE[o.fase],
    fase: o.fase,
    encendido: m?.encendido_desde ? encendidoDesde(m.encendido_desde, o.ahora) : null,
    version: m?.version ? `Versión ${m.version}${m.commit ? ` (${m.commit.slice(0, 7)})` : ""}` : null,
    direccion: urlCorta(o.url),
    ip: m?.tailscale?.ip ?? null,
  };
}

/** «Probar conexión»: la mediana de los intentos que llegaron, en palabras. */
export function textoLatencia(muestras: readonly (number | null)[]): { ok: boolean; texto: string } {
  const ok = muestras.filter((x): x is number => typeof x === "number").sort((a, b) => a - b);
  if (!ok.length) return { ok: false, texto: "No responde. Mira que Tailscale esté activo en este iPhone y que tu ordenador esté encendido." };
  const m = ok.length % 2 ? ok[(ok.length - 1) / 2]! : (ok[ok.length / 2 - 1]! + ok[ok.length / 2]!) / 2;
  const lenta = m >= 1000;
  const base = lenta ? `Responde en ${(m / 1000).toFixed(1).replace(".", ",")} s. Va lenta.` : `Responde en ${Math.round(m)} ms`;
  const perdidos = muestras.length - ok.length;
  if (!perdidos) return { ok: true, texto: base };
  return { ok: true, texto: `${lenta ? base : `${base}.`} ${perdidos} de ${muestras.length} intentos ${perdidos === 1 ? "no llegó" : "no llegaron"}.` };
}

/** «0.1.0 (202612101623)»: versión y build de la app. */
export function versionApp(version: string | null | undefined, build: string | null | undefined): string {
  if (!version) return "Desconocida";
  return build ? `${version} (${build})` : version;
}

function textoConexiones(n: number | null): Pick<FilaConfig, "sub" | "aviso"> {
  if (n === null) return { sub: undefined, aviso: false };
  if (n === 0) return { sub: "Todo en orden", aviso: false };
  return { sub: n === 1 ? "1 necesita que hagas algo" : `${n} necesitan que hagas algo`, aviso: true };
}

export function seccionesConfig(o: {
  demo: boolean;
  /** conexiones que te necesitan (`conexionesPorArreglar`); `null` = sin dato */
  porArreglar: number | null;
  versionApp: string;
  /** la línea de «Silenciar todo hasta…» (`textoSilencio`) */
  silencio?: string;
  /** la fila «Actualizar» (`subFilaActualizar`); `null` si el ordenador no tiene `/api/actualizacion` */
  actualizar?: { sub: string; aviso: boolean } | null;
  /** «Informar de un fallo» (`subFilaInformes`); `null` si el ordenador no tiene `/api/issues` */
  informes?: { sub: string; aviso: boolean } | null;
}): SeccionConfig[] {
  return [
    {
      id: "tu-naru",
      titulo: "Tu secre",
      filas: [
        { id: "conexiones", titulo: "Conexiones", icono: "plug", accion: "conexiones", ...textoConexiones(o.porArreglar) },
        { id: "silencio", titulo: "Silenciar todo hasta…", icono: "moon", accion: "silencio", sub: o.silencio ?? "Sin silenciar. Lo urgente suena; lo demás espera en la Bandeja." },
        ...(o.actualizar ? [{ id: "actualizar", titulo: "Actualizar", icono: "download" as const, accion: "actualizar" as const, sub: o.actualizar.sub, aviso: o.actualizar.aviso }] : []),
        ...(o.informes ? [{ id: "informes", titulo: "Informar de un fallo", icono: "github" as const, accion: "informes" as const, sub: o.informes.sub, aviso: o.informes.aviso }] : []),
      ],
    },
    {
      id: "este-iphone",
      titulo: "Este iPhone",
      filas: [
        { id: "dispositivos", titulo: "Dispositivos emparejados", icono: "movil", accion: "dispositivos" },
        o.demo
          ? { id: "desemparejar", titulo: "Desemparejar este iPhone", icono: "slash", accion: null, peligro: true, sub: "No con los datos de demostración" }
          : { id: "desemparejar", titulo: "Desemparejar este iPhone", icono: "slash", accion: "desemparejar", peligro: true },
      ],
    },
    {
      id: "aplicacion",
      titulo: "Aplicación",
      filas: [
        { id: "apariencia", titulo: "Apariencia", icono: "paint", sub: "Modo, fondo y color", accion: "apariencia" },
        { id: "bienvenida", titulo: "Cómo funciona la secre", icono: "book", accion: "bienvenida" },
      ],
    },
    {
      id: "acerca",
      titulo: "Acerca de",
      filas: [
        { id: "version", titulo: "Versión", icono: "info", valor: o.versionApp, accion: null },
        { id: "iconos", titulo: "Iconos", icono: "file", sub: "Tabler Icons, licencia MIT", accion: null },
        { id: "logos", titulo: "Logos", icono: "file", sub: "Simple Icons, CC0 1.0. Cada marca es de su dueño.", accion: null },
      ],
    },
  ];
}

export type FilaDispositivo = { id: string; titulo: string; sub: string; quitable: boolean; este: boolean };

const instante = (s: string | null) => (s ? (leerFecha(s)?.d.getTime() ?? 0) : 0);

/** Este iPhone primero (se quita con «Desemparejar»); los demás, del último usado al más viejo. */
export function filasDispositivos(lista: readonly DispositivoEmparejado[], ahora: Date): FilaDispositivo[] {
  return [...lista]
    .sort((a, b) => Number(b.este) - Number(a.este) || instante(b.ultimo_uso ?? b.creado) - instante(a.ultimo_uso ?? a.creado))
    .map((d) => ({
      id: d.id,
      titulo: d.nombre,
      sub: d.este ? "Este iPhone" : d.ultimo_uso ? `Usado ${hace(d.ultimo_uso, ahora)}` : `Emparejado ${hace(d.creado, ahora)}`,
      quitable: !d.este,
      este: d.este,
    }));
}
