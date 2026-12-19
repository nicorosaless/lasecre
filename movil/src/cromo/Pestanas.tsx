import { useEffect } from "react";
import { Pressable, View } from "react-native";
import Animated, { useAnimatedStyle, useSharedValue, withSpring } from "react-native-reanimated";

import { type Pestana } from "../estado/demo";
import { useAccionesPestana, usePestana } from "../estado/pestana";
import { useTema } from "../tema/apariencia";
import { CROMO, MUELLE } from "../tema/tokens";
import { Cristal, toque } from "../ui/base";
import { Icono, type NombreIcono } from "../ui/Icono";

const ICONOS: Record<Pestana, [NombreIcono, NombreIcono, string]> = {
  chat: ["chat", "chatF", "Chat"],
  bandeja: ["tray", "trayF", "Bandeja"],
  plazos: ["check", "checkF", "Plazos"],
  ideas: ["bulb", "bulbF", "Ideas"],
  espacios: ["conn", "connF", "Espacios"],
};


/** Barra flotante solo con iconos (X-02): la activa lleva el icono relleno y la lente. */
export function Pestanas({ puntoBandeja, visibles }: { puntoBandeja: boolean; visibles: Pestana[] }) {
  const t = useTema();
  const { pestana } = usePestana();
  const { setPestana } = useAccionesPestana();
  const idx = Math.max(0, visibles.indexOf(pestana));
  const x = useSharedValue(idx * 70);
  useEffect(() => {
    x.value = withSpring(idx * 70, MUELLE.suave);
  }, [idx, x]);
  const lente = useAnimatedStyle(() => ({ transform: [{ translateX: x.value }] }));
  return (
    <View pointerEvents="box-none" style={{ position: "absolute", left: 0, right: 0, bottom: CROMO.tabsAbajo, alignItems: "center", zIndex: 25 }}>
      <Cristal radio={31}>
        <View accessibilityRole="tablist" style={{ height: CROMO.tabsAlto, flexDirection: "row", alignItems: "center", paddingHorizontal: 6, gap: 4 }}>
          <Animated.View style={[{ position: "absolute", top: 6, left: 6, width: 66, height: 50, borderRadius: 25, backgroundColor: t.lens }, lente]} />
          {visibles.map((p) => {
            const [l, f, label] = ICONOS[p];
            const on = p === pestana;
            return (
              <Pressable
                key={p}
                accessibilityRole="tab"
                accessibilityLabel={label}
                accessibilityState={{ selected: on }}
                onPress={() => {
                  if (!on) toque();
                  setPestana(p);
                }}
                style={{ width: 66, height: 50, borderRadius: 25, alignItems: "center", justifyContent: "center" }}
              >
                <Icono n={on ? f : l} size={24} color={on ? t.t1 : t.t2} />
                {p === "bandeja" && puntoBandeja ? (
                  <View style={{ position: "absolute", top: 10, right: 17, width: 8, height: 8, borderRadius: 4, backgroundColor: t.btn1 }} />
                ) : null}
              </Pressable>
            );
          })}
        </View>
      </Cristal>
    </View>
  );
}
