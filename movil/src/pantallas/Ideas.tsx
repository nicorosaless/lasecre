import type { VistaRef } from "../ui/menu";
import { useRef, useState } from "react";
import { Pressable, Text, View } from "react-native";

import { IDEAS, type Idea } from "../datos/demo";
import { useDemo } from "../estado/demo";
import { useTema } from "../tema/apariencia";
import { CROMO } from "../tema/tokens";
import { F, Ilus, Plano, Pulsable, Titulo, toque, Vacio } from "../ui/base";
import { useAviso } from "../ui/aviso";
import { Icono } from "../ui/Icono";
import { useMenu } from "../ui/menu";
import { PaginaPestana } from "./comun";

function FilaIdea({ idea, hecha, onHazlo, onMenu }: { idea: Idea; hecha: boolean; onHazlo: () => void; onMenu: (r: React.RefObject<VistaRef | null>) => void }) {
  const t = useTema();
  const mas = useRef<VistaRef>(null);
  return (
    <Pulsable
      label={idea.t}
      hint="Hazlo"
      onPress={onHazlo}
      radio={16}
      style={{ flexDirection: "row", gap: 14, paddingVertical: 12, paddingLeft: 4, alignItems: "flex-start", borderRadius: 16 }}
    >
      <Ilus n={idea.ilus} />
      <View style={{ flex: 1, minWidth: 0 }}>
        <Text style={[F.fila, { color: t.t1 }]}>{idea.t}</Text>
        <Text style={[F.p14, { color: t.t2, marginTop: 2 }]}>{idea.d}</Text>
        {hecha ? (
          <View style={{ flexDirection: "row", gap: 6, alignItems: "center", marginTop: 6 }}>
            <Icono n="ok" size={16} trazo={2} color={t.acc} />
            <Text style={{ fontSize: 14, lineHeight: 20, fontWeight: "500", color: t.acc }}>En marcha. Te aviso en el chat.</Text>
          </View>
        ) : null}
      </View>
      <Pressable
        ref={mas}
        accessibilityRole="button"
        accessibilityLabel={`Más opciones: ${idea.t}`}
        onPress={() => onMenu(mas)}
        style={{ width: 44, height: 44, alignItems: "center", justifyContent: "center", alignSelf: "center", marginRight: -10 }}
      >
        <Icono n="more" size={20} color={t.t2} />
      </Pressable>
    </Pulsable>
  );
}

export function IdeasPantalla() {
  const menu = useMenu();
  const { vacios } = useDemo();
  const [hechas, setHechas] = useState<Set<number>>(new Set());
  const [fuera, setFuera] = useState<Set<number>>(new Set());
  const [aviso, avisar] = useAviso(CROMO.compositorAbajo);
  const visibles = vacios.has("ideas") ? [] : IDEAS.map((d, i) => [d, i] as const).filter(([, i]) => !fuera.has(i));
  const hazlo = (i: number) => {
    toque();
    setHechas((s) => new Set(s).add(i));
  };
  const descartar = (i: number) => {
    setFuera((s) => new Set(s).add(i));
    avisar("Idea descartada", () =>
      setFuera((s) => {
        const n = new Set(s);
        n.delete(i);
        return n;
      }),
    );
  };
  return (
    <PaginaPestana encima={aviso}>
      <Titulo>Ideas</Titulo>
      {visibles.length ? (
        <Plano>
          {visibles.map(([d, i]) => (
            <FilaIdea
              key={i}
              idea={d}
              hecha={hechas.has(i)}
              onHazlo={() => hazlo(i)}
              onMenu={(r) =>
                menu(
                  r,
                  [
                    { label: "Hazlo", icono: "ok" },
                    { label: "Más como esta", icono: "up2" },
                    { label: "Ahora no", icono: "slash" },
                  ],
                  (k) => {
                    if (k === 0) hazlo(i);
                    if (k === 1) avisar("Te traeré más como esta");
                    if (k === 2) descartar(i);
                  },
                )
              }
            />
          ))}
        </Plano>
      ) : (
        <Vacio ilus="planta" titulo="No se me ocurre nada ahora" texto="Vuelvo con ideas cuando cambie algo." />
      )}
    </PaginaPestana>
  );
}
