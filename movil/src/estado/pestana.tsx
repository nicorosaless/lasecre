import { createContext, useContext, useMemo, useState, type ReactNode } from "react";

import type { Pestana } from "./capacidades";

/**
 * La pestaña activa y el cajón, fuera del contexto de la demo: cambiar de pestaña repinta solo
 * a quien la enseña (barra, cajón, `Principal`). Los setters van en su propio contexto, estable,
 * para que quien solo navega (botones, menús) no se repinte al cambiar.
 */

type Valor = { avisoPush: string | null; pestana: Pestana; cajon: boolean };
type Acciones = { setAvisoPush: (id: string | null) => void; setPestana: (p: Pestana) => void; setCajon: (v: boolean) => void };

const ValorCtx = createContext<Valor | null>(null);
const AccionesCtx = createContext<Acciones | null>(null);

export function PestanaProvider({ children }: { children: ReactNode }) {
  const [pestana, setPestana] = useState<Pestana>("chat");
  const [cajon, setCajon] = useState(false);
  const [avisoPush, setAvisoPush] = useState<string | null>(null);
  const valor = useMemo(() => ({ pestana, cajon, avisoPush }), [pestana, cajon, avisoPush]);
  const acciones = useMemo(() => ({ setPestana, setCajon, setAvisoPush }), []);
  return (
    <AccionesCtx.Provider value={acciones}>
      <ValorCtx.Provider value={valor}>{children}</ValorCtx.Provider>
    </AccionesCtx.Provider>
  );
}

export function usePestana(): Valor {
  const c = useContext(ValorCtx);
  if (!c) throw new Error("usePestana fuera de PestanaProvider");
  return c;
}

export function useAccionesPestana(): Acciones {
  const c = useContext(AccionesCtx);
  if (!c) throw new Error("useAccionesPestana fuera de PestanaProvider");
  return c;
}
