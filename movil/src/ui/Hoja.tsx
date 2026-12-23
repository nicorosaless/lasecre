/**
 * Hoja inferior que mide lo que mide su contenido (hasta el 88 % de la pantalla). Se cierra tocando
 * fuera, con la «X» o arrastrándola hacia abajo por la parte de arriba. Con «reducir movimiento»,
 * aparece y desaparece sin deslizarse.
 */
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { Modal, Pressable, ScrollView, StyleSheet, useWindowDimensions, View } from "react-native";
import { GestureDetector, GestureHandlerRootView, usePanGesture } from "react-native-gesture-handler";
import Animated, { Easing, interpolate, useAnimatedStyle, useReducedMotion, useSharedValue, withSpring, withTiming } from "react-native-reanimated";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { scheduleOnRN } from "react-native-worklets";

import { useTema } from "../tema/apariencia";
import { MUELLE } from "../tema/tokens";

const ENTRA = { duration: 300, easing: Easing.bezier(0.22, 1, 0.36, 1) } as const;
const SALE = { duration: 200, easing: Easing.in(Easing.quad) } as const;

export function Hoja({ visible, alCerrar, cabecera, pie, children }: { visible: boolean; alCerrar: () => void; cabecera: ReactNode; pie?: ReactNode; children: ReactNode }) {
  const t = useTema();
  const ins = useSafeAreaInsets();
  const { height: H } = useWindowDimensions();
  const quieto = useReducedMotion();
  const [montada, setMontada] = useState(visible);
  const abierta = useRef(false);
  const y = useSharedValue(H);
  const desmontar = useCallback(() => setMontada(false), []);
  useEffect(() => {
    if (visible) {
      setMontada(true);
      abierta.current = true;
      y.value = quieto ? 0 : withTiming(0, ENTRA);
    } else if (abierta.current) {
      abierta.current = false;
      y.value = withTiming(H, quieto ? { duration: 0 } : SALE, (fin) => {
        if (fin) scheduleOnRN(desmontar);
      });
    }
  }, [visible, H, y, quieto, desmontar]);
  const arrastre = usePanGesture({
    activeOffsetY: 6,
    onUpdate: (e) => {
      y.value = Math.max(0, e.translationY);
    },
    onDeactivate: (e) => {
      if (e.translationY > 110 || e.velocityY > 900) scheduleOnRN(alCerrar);
      else y.value = withSpring(0, MUELLE.suave);
    },
  });
  const hoja = useAnimatedStyle(() => ({ transform: [{ translateY: y.value }] }));
  const velo = useAnimatedStyle(() => ({ opacity: interpolate(y.value, [0, H * 0.6], [1, 0], "clamp") }));
  if (!montada) return null;
  return (
    <Modal visible transparent animationType="none" onRequestClose={alCerrar}>
      <GestureHandlerRootView style={{ flex: 1, justifyContent: "flex-end" }}>
        <Animated.View style={[StyleSheet.absoluteFill, { backgroundColor: t.modo === "claro" ? "rgba(0,0,0,0.28)" : "rgba(0,0,0,0.6)" }, velo]}>
          <Pressable accessibilityLabel="Cerrar" style={{ flex: 1 }} onPress={alCerrar} />
        </Animated.View>
        <Animated.View
          accessibilityViewIsModal
          style={[{ maxHeight: H * 0.88, backgroundColor: t.modo === "claro" ? "#FFFFFF" : "#1A1A1B", borderTopLeftRadius: 32, borderTopRightRadius: 32, borderCurve: "continuous", paddingBottom: Math.max(ins.bottom, 16) }, hoja]}
        >
          <GestureDetector gesture={arrastre}>
            <View style={{ paddingHorizontal: 20, paddingBottom: 12 }}>
              <View style={{ alignSelf: "center", width: 36, height: 5, borderRadius: 3, backgroundColor: t.t3, opacity: 0.6, marginTop: 8, marginBottom: 12 }} />
              {cabecera}
            </View>
          </GestureDetector>
          <ScrollView style={{ flexGrow: 0, flexShrink: 1 }} showsVerticalScrollIndicator={false} contentContainerStyle={{ paddingHorizontal: 20, paddingBottom: 16 }}>
            {children}
          </ScrollView>
          {pie ? <View style={{ paddingHorizontal: 20, paddingTop: 12 }}>{pie}</View> : null}
        </Animated.View>
      </GestureHandlerRootView>
    </Modal>
  );
}
