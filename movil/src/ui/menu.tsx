import { BlurView } from "expo-blur";
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode, type RefObject } from "react";
import { Animated, Dimensions, Modal, Pressable, StyleSheet, Text, View } from "react-native";

export type VistaRef = React.ComponentRef<typeof View>;

import { useTema } from "../tema/apariencia";
import { SOMBRA } from "../tema/tokens";
import { toque } from "./base";
import { Icono, type NombreIcono } from "./Icono";

export type ItemMenu = {
  label: string;
  sub?: string;
  icono?: NombreIcono;
  /** si se define, es un menuitemradio con marca */
  marca?: boolean;
  peligro?: boolean;
  desactivado?: boolean;
};

type Abierto = { x: number; y: number; w: number; h: number; items: ItemMenu[]; onPick: (i: number) => void };

const MenuCtx = createContext<((ancla: RefObject<VistaRef | null>, items: ItemMenu[], onPick: (i: number) => void) => void) | null>(
  null,
);

const ANCHO = 250;

export function MenuProvider({ children }: { children: ReactNode }) {
  const [m, setM] = useState<Abierto | null>(null);
  const abrir = useCallback((ancla: RefObject<VistaRef | null>, items: ItemMenu[], onPick: (i: number) => void) => {
    ancla.current?.measureInWindow((x, y, w, h) => {
      toque();
      setM({ x, y, w, h, items, onPick });
    });
  }, []);
  return (
    <MenuCtx.Provider value={abrir}>
      {children}
      <MenuFlotante m={m} cerrar={() => setM(null)} />
    </MenuCtx.Provider>
  );
}

export function useMenu() {
  const c = useContext(MenuCtx);
  if (!c) throw new Error("useMenu fuera de MenuProvider");
  return c;
}

function MenuFlotante({ m, cerrar }: { m: Abierto | null; cerrar: () => void }) {
  const t = useTema();
  const op = useRef(new Animated.Value(0)).current;
  const [alto, setAlto] = useState(0);
  useEffect(() => {
    if (m) {
      op.setValue(0);
      Animated.spring(op, { toValue: 1, damping: 18, stiffness: 190, mass: 1, useNativeDriver: true }).start();
    }
  }, [m, op]);
  const pos = useMemo(() => {
    if (!m) return { top: 0, left: 0 };
    const { width: W, height: H } = Dimensions.get("window");
    const left = Math.min(W - 16 - ANCHO, Math.max(16, m.x + m.w - ANCHO));
    let top = m.y + m.h + 4;
    if (alto && top + alto > H - 30) top = m.y - alto - 4;
    /* un ancla más alta que la pantalla (una respuesta larga): el menú, siempre dentro */
    if (alto) top = Math.max(60, Math.min(top, H - 30 - alto));
    return { top, left };
  }, [m, alto]);
  return (
    <Modal visible={!!m} transparent animationType="none" onRequestClose={cerrar}>
      <Pressable style={StyleSheet.absoluteFill} onPress={cerrar} accessibilityLabel="Cerrar el menú" />
      {m ? (
        <Animated.View
          accessibilityRole="menu"
          onLayout={(e) => setAlto(e.nativeEvent.layout.height)}
          style={[
            {
              position: "absolute",
              width: ANCHO,
              top: pos.top,
              left: pos.left,
              borderRadius: 16,
              opacity: op,
              transform: [{ scale: op.interpolate({ inputRange: [0, 1], outputRange: [0.98, 1] }) }],
            },
            SOMBRA.e3,
          ]}
        >
          <View style={{ borderRadius: 16, overflow: "hidden", paddingVertical: 4 }}>
            <BlurView intensity={50} tint={t.modo === "oscuro" ? "dark" : "light"} style={StyleSheet.absoluteFill} />
            <View style={[StyleSheet.absoluteFill, { backgroundColor: t.menuBg }]} />
            {m.items.map((it, i) => (
              <Pressable
                key={it.label}
                disabled={it.desactivado}
                accessibilityRole={it.marca !== undefined ? "radio" : "menuitem"}
                accessibilityState={{ checked: it.marca, disabled: it.desactivado }}
                onPress={() => {
                  cerrar();
                  m.onPick(i);
                }}
                style={({ pressed }) => ({
                  minHeight: 44,
                  flexDirection: "row",
                  alignItems: "center",
                  gap: 10,
                  paddingLeft: 12,
                  paddingRight: 14,
                  paddingVertical: it.sub ? 6 : 0,
                  borderTopWidth: i ? StyleSheet.hairlineWidth * 2 : 0,
                  borderTopColor: t.sep,
                  backgroundColor: pressed ? t.sep : "transparent",
                  opacity: it.desactivado ? 0.45 : 1,
                })}
              >
                {it.marca !== undefined ? (
                  <View style={{ width: 20, alignItems: "center" }}>
                    {it.marca ? <Icono n="ok" size={16} trazo={2.2} color={t.t1} /> : null}
                  </View>
                ) : null}
                <View style={{ flex: 1 }}>
                  <Text style={{ fontSize: 17, lineHeight: 22, color: it.peligro ? t.hot : t.t1 }}>{it.label}</Text>
                  {it.sub ? <Text style={{ fontSize: 13, lineHeight: 18, color: t.t2 }}>{it.sub}</Text> : null}
                </View>
                {it.icono ? <Icono n={it.icono} size={20} color={t.t2} /> : null}
              </Pressable>
            ))}
          </View>
        </Animated.View>
      ) : null}
    </Modal>
  );
}
