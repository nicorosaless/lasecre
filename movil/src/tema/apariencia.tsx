import AsyncStorage from "@react-native-async-storage/async-storage";
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { Appearance, useColorScheme } from "react-native";

import {
  coloresSecre,
  esquemaNativo,
  leerPreferencia,
  PREFERENCIA_INICIAL,
  resolverModo,
  type ColorSecreId,
  type ModoTema,
  type Preferencia,
} from "./preferencia";
import { crearTema, type AcentoId, type FondoId, type Tema, temaDePantalla, type PantallaFondo } from "./tokens";

const CLAVE = "naru.apariencia.v1";

export type TipoCristal = "liquido" | "muse";

type Ctx = {
  tema: Tema;
  acento: AcentoId;
  fondo: FondoId;
  listo: boolean;
  setAcento: (a: AcentoId) => void;
  setFondo: (f: FondoId) => void;
  /** «Claro», «Oscuro» o «Sistema» (sigue al iPhone). Se guarda con lo demás. */
  modo: ModoTema;
  setModo: (m: ModoTema) => void;
  /** El color del blob de la secre, aparte del de la app. */
  secre: ColorSecreId;
  setSecre: (s: ColorSecreId) => void;
  /** Cuerpo y cara de la secre ya resueltos para el modo que se pinta. */
  colorSecre: { cuerpo: string; cara: string };
  /** Liquid Glass (expo-glass-effect) o el material de Muse con expo-blur. */
  cristal: TipoCristal;
  setCristal: (c: TipoCristal) => void;
};

const AparienciaCtx = createContext<Ctx | null>(null);

export function AparienciaProvider({ children }: { children: ReactNode }) {
  const sistema = useColorScheme();
  const [g, setG] = useState<Preferencia>(PREFERENCIA_INICIAL);
  const [listo, setListo] = useState(false);
  const [cristal, setCristal] = useState<TipoCristal>("liquido");

  useEffect(() => {
    let vivo = true;
    AsyncStorage.getItem(CLAVE)
      .then((raw) => {
        const v = vivo ? leerPreferencia(raw) : null;
        if (v) setG(v);
      })
      .catch(() => {})
      .finally(() => vivo && setListo(true));
    return () => {
      vivo = false;
    };
  }, []);

  const guardar = useCallback((next: Preferencia) => {
    setG(next);
    AsyncStorage.setItem(CLAVE, JSON.stringify(next)).catch(() => {});
  }, []);

  // Lo nativo (alertas, hojas, teclado, navegador dentro de la app) va con el modo de la app.
  useEffect(() => {
    try {
      Appearance.setColorScheme(esquemaNativo(g.modo));
    } catch {
      // una versión sin `setColorScheme`: solo cambia lo que pinta la app
    }
  }, [g.modo]);

  const modo = resolverModo(g.modo, sistema);
  const tema = useMemo(() => crearTema(modo, g.acento, g.fondo), [modo, g.acento, g.fondo]);
  const colorSecre = useMemo(() => coloresSecre(g.secre, modo), [g.secre, modo]);

  const value = useMemo<Ctx>(
    () => ({
      tema,
      acento: g.acento,
      fondo: g.fondo,
      listo,
      setAcento: (acento) => guardar({ ...g, acento }),
      setFondo: (fondo) => guardar({ ...g, fondo }),
      modo: g.modo,
      setModo: (m) => guardar({ ...g, modo: m }),
      secre: g.secre,
      setSecre: (secre) => guardar({ ...g, secre }),
      colorSecre,
      cristal,
      setCristal,
    }),
    [tema, g, listo, guardar, cristal, colorSecre],
  );

  return <AparienciaCtx.Provider value={value}>{children}</AparienciaCtx.Provider>;
}

export function useApariencia(): Ctx {
  const c = useContext(AparienciaCtx);
  if (!c) throw new Error("useApariencia fuera de AparienciaProvider");
  return c;
}

/** Un tema distinto para un trozo de pantalla (la Bandeja en claro, con fondo gris). */
const TemaLocalCtx = createContext<Tema | null>(null);

export function TemaLocal({ tema, children }: { tema: Tema; children: ReactNode }) {
  return <TemaLocalCtx.Provider value={tema}>{children}</TemaLocalCtx.Provider>;
}

/** El tema de una pantalla entera: en claro, gris donde hay tarjetas (`FONDO_PANTALLA`). */
export function useTemaPantalla(p: PantallaFondo): Tema {
  const { tema } = useApariencia();
  return useMemo(() => temaDePantalla(tema, p), [tema, p]);
}

export function useTema(): Tema {
  const local = useContext(TemaLocalCtx);
  const global = useApariencia().tema;
  return local ?? global;
}
