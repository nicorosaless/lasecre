/**
 * Caché compartida de un recurso de solo lectura (`plazos`, `avisos`, `conexiones`).
 *
 * - Dos pantallas que lo piden a la vez comparten una sola petición.
 * - Dentro de `frescoMs` desde el último acierto no se vuelve a pedir; `forzar` (tirar para
 *   recargar) se salta eso, pero nunca duplica una petición en curso.
 * - Un error conserva el dato anterior y lo dice en `error`; un error no cuenta como fresco.
 * - `invalidar` deja el dato pero obliga a ir a la red la próxima vez; `vaciar` (otra sesión)
 *   lo tira y descarta la respuesta que esté en camino.
 * - Con `disco`, se arranca con lo último guardado (sin darlo por fresco) y se guarda cada acierto.
 *
 * Puro: sin React ni React Native, para probarlo con `node --test`. `estado/real.tsx` lo cablea.
 */

export type EstadoRecurso<T> = { datos: T | null; cargando: boolean; error: string | null };

/** Lo que hace falta de AsyncStorage. */
export type Disco = {
  leer: (clave: string) => Promise<string | null>;
  guardar: (clave: string, valor: string) => Promise<void>;
  borrar: (clave: string) => Promise<void>;
};

export type OpcionesRecurso<T> = {
  cargar: () => Promise<T>;
  frescoMs: number;
  textoError: (e: unknown) => string;
  ahora?: () => number;
  disco?: { almacen: Disco; clave: string };
};

export type Recurso<T> = {
  obtener: () => EstadoRecurso<T>;
  suscribir: (fn: () => void) => () => void;
  suscriptores: () => number;
  pedir: (o?: { forzar?: boolean }) => Promise<void>;
  invalidar: () => void;
  vaciar: () => void;
  cargarDisco: () => Promise<void>;
};

export function crearRecurso<T>({ cargar, frescoMs, textoError, ahora = Date.now, disco }: OpcionesRecurso<T>): Recurso<T> {
  let estado: EstadoRecurso<T> = { datos: null, cargando: false, error: null };
  let actualizado: number | null = null;
  let enCurso: Promise<void> | null = null;
  /** sube al vaciar: lo que estaba en camino ya no es de esta sesión */
  let generacion = 0;
  const oyentes = new Set<() => void>();

  const poner = (cambio: Partial<EstadoRecurso<T>>) => {
    estado = { ...estado, ...cambio };
    for (const fn of [...oyentes]) fn();
  };

  const pedir = (o?: { forzar?: boolean }): Promise<void> => {
    if (enCurso) return enCurso;
    if (!o?.forzar && actualizado !== null && ahora() - actualizado < frescoMs) return Promise.resolve();
    const gen = generacion;
    poner({ cargando: true });
    const p = (async () => {
      try {
        const datos = await cargar();
        if (gen !== generacion) return;
        actualizado = ahora();
        poner({ datos, error: null, cargando: false });
        if (disco) disco.almacen.guardar(disco.clave, JSON.stringify({ t: actualizado, datos })).catch(() => {});
      } catch (e) {
        if (gen !== generacion) return;
        poner({ error: textoError(e), cargando: false });
      } finally {
        if (gen === generacion) enCurso = null;
      }
    })();
    enCurso = p;
    return p;
  };

  return {
    obtener: () => estado,
    suscribir: (fn) => {
      oyentes.add(fn);
      return () => {
        oyentes.delete(fn);
      };
    },
    suscriptores: () => oyentes.size,
    pedir,
    invalidar: () => {
      actualizado = null;
    },
    vaciar: () => {
      generacion++;
      enCurso = null;
      actualizado = null;
      if (disco) disco.almacen.borrar(disco.clave).catch(() => {});
      if (estado.datos !== null || estado.cargando || estado.error !== null) poner({ datos: null, cargando: false, error: null });
    },
    cargarDisco: async () => {
      if (!disco || estado.datos !== null) return;
      const gen = generacion;
      let guardado: unknown;
      try {
        const crudo = await disco.almacen.leer(disco.clave);
        guardado = crudo ? JSON.parse(crudo) : null;
      } catch {
        return;
      }
      if (gen !== generacion || estado.datos !== null) return;
      if (guardado && typeof guardado === "object" && "datos" in guardado) poner({ datos: (guardado as { datos: T }).datos });
    },
  };
}
