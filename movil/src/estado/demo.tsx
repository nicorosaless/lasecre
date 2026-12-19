import { createContext, useContext, useMemo, useState, type ReactNode } from "react";

export { PESTANAS, type Pestana } from "./capacidades";

/** Variantes del chat que el selector de la v7 enseña como estados. */
/** «navegador» es la demo de Naru en tu ordenador (estado/navegador.tsx). */
export type VarianteChat = "normal" | "escribiendo" | "sinconexion" | "secreto" | "compositor" | "finales" | "navegador" | "sesion";
export type Vacio = "bandeja" | "ideas" | "plazos" | "espacios";

type Ctx = {
  variante: VarianteChat;
  setVariante: (v: VarianteChat) => void;
  vacios: ReadonlySet<Vacio>;
  setVacio: (v: Vacio, on: boolean) => void;
  errorFuente: boolean;
  setErrorFuente: (v: boolean) => void;
  /** «Ya la entregué» en Plazos y en la Live Activity (I-16) */
  lab12Declarada: boolean;
  setLab12Declarada: (v: boolean) => void;
  /** Bandeja: ids resueltos, el último primero */
  resueltos: string[];
  setResuelto: (id: string, on: boolean) => void;
  /** reinicia el chat y los estados */
  version: number;
  reiniciar: () => void;
};

const DemoCtx = createContext<Ctx | null>(null);

export function DemoProvider({ children }: { children: ReactNode }) {
  const [variante, setVariante] = useState<VarianteChat>("normal");
  const [vacios, setVacios] = useState<ReadonlySet<Vacio>>(new Set());
  const [errorFuente, setErrorFuente] = useState(false);
  const [lab12Declarada, setLab12Declarada] = useState(false);
  const [version, setVersion] = useState(0);
  const [resueltos, setResueltos] = useState<string[]>([]);

  const value = useMemo<Ctx>(
    () => ({
      variante,
      setVariante,
      vacios,
      setVacio: (v, on) =>
        setVacios((prev) => {
          const n = new Set(prev);
          if (on) n.add(v);
          else n.delete(v);
          return n;
        }),
      errorFuente,
      setErrorFuente,
      lab12Declarada,
      setLab12Declarada,
      resueltos,
      setResuelto: (id, on) => setResueltos((r) => (on ? [id, ...r.filter((x) => x !== id)] : r.filter((x) => x !== id))),
      version,
      reiniciar: () => {
        setResueltos([]);
        setVariante("normal");
        setVacios(new Set());
        setErrorFuente(false);
        setLab12Declarada(false);
        setVersion((x) => x + 1);
      },
    }),
    [variante, vacios, errorFuente, lab12Declarada, resueltos, version],
  );
  return <DemoCtx.Provider value={value}>{children}</DemoCtx.Provider>;
}

export function useDemo(): Ctx {
  const c = useContext(DemoCtx);
  if (!c) throw new Error("useDemo fuera de DemoProvider");
  return c;
}
