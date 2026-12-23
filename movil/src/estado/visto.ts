/**
 * Cuándo miraste la Bandeja por última vez, en el teléfono. De ahí sale el punto de «nuevo»: con
 * «sin leer» a secas lo llevaba todo, porque casi nada se abre uno a uno.
 */
import AsyncStorage from "@react-native-async-storage/async-storage";
import { useSyncExternalStore } from "react";

const CLAVE = "lasecre.bandeja.visto.v1";
let visto = Date.now();
const oyentes = new Set<() => void>();

const poner = (n: number) => {
  visto = n;
  oyentes.forEach((f) => f());
};

AsyncStorage.getItem(CLAVE)
  .then((v) => {
    const n = Number(v);
    if (v && Number.isFinite(n)) poner(n);
  })
  .catch(() => {});

/** Al salir de la Bandeja: lo que había ya no es nuevo. */
export function marcarVista(ahora = Date.now()): void {
  poner(ahora);
  AsyncStorage.setItem(CLAVE, String(ahora)).catch(() => {});
}

export function useVisto(): number {
  return useSyncExternalStore(
    (f) => {
      oyentes.add(f);
      return () => oyentes.delete(f);
    },
    () => visto,
  );
}
