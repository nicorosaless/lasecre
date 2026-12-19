import AsyncStorage from "@react-native-async-storage/async-storage";
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";

/**
 * «Datos de demostración»: la app como en el hilo de diseño, sin backend, para capturas.
 * Se guarda en el dispositivo. Por defecto, apagado: real si hay sesión y, si no, Emparejar.
 */

const CLAVE = "naru.datos-demo";

type Ctx = { demo: boolean; listo: boolean; setDemo: (v: boolean) => void };

const ModoCtx = createContext<Ctx | null>(null);

export function ModoProvider({ children }: { children: ReactNode }) {
  const [demo, setDemoRaw] = useState(false);
  const [listo, setListo] = useState(false);
  useEffect(() => {
    AsyncStorage.getItem(CLAVE)
      .then((v) => setDemoRaw(v === "1"))
      .catch(() => {})
      .finally(() => setListo(true));
  }, []);
  const setDemo = useCallback((v: boolean) => {
    setDemoRaw(v);
    AsyncStorage.setItem(CLAVE, v ? "1" : "0").catch(() => {});
  }, []);
  const value = useMemo(() => ({ demo, listo, setDemo }), [demo, listo, setDemo]);
  return <ModoCtx.Provider value={value}>{children}</ModoCtx.Provider>;
}

export function useModo(): Ctx {
  const c = useContext(ModoCtx);
  if (!c) throw new Error("useModo fuera de ModoProvider");
  return c;
}
