import { useCallback, useEffect, useRef, useState } from "react";
import { Animated, Pressable, Text, View } from "react-native";

import { useTema } from "../tema/apariencia";
import { Cristal } from "./base";

type Aviso = { id: number; texto: string; deshacer?: () => void };

/** Aviso con Deshacer de 5 s (Bandeja, Ideas). Devuelve el nodo y la función para lanzarlo. */
export function useAviso(abajo: number) {
  const [a, setA] = useState<Aviso | null>(null);
  const tm = useRef<ReturnType<typeof setTimeout> | null>(null);
  const n = useRef(0);
  /** `ms`: cuánto se ve (5 s; los cambios de la secre, lo que quede para deshacer). */
  const mostrar = useCallback((texto: string, deshacer?: () => void, ms = 5000) => {
    if (tm.current) clearTimeout(tm.current);
    n.current += 1;
    setA({ id: n.current, texto, deshacer });
    tm.current = setTimeout(() => setA(null), Math.max(ms, 3000));
  }, []);
  useEffect(() => () => {
    if (tm.current) clearTimeout(tm.current);
  }, []);
  const nodo = a ? (
    <AvisoVista
      key={a.id}
      abajo={abajo}
      texto={a.texto}
      onDeshacer={
        a.deshacer
          ? () => {
              if (tm.current) clearTimeout(tm.current);
              setA(null);
              a.deshacer?.();
            }
          : undefined
      }
    />
  ) : null;
  return [nodo, mostrar] as const;
}

function AvisoVista({ texto, onDeshacer, abajo }: { texto: string; onDeshacer?: () => void; abajo: number }) {
  const t = useTema();
  const op = useRef(new Animated.Value(0)).current;
  useEffect(() => {
    Animated.spring(op, { toValue: 1, damping: 18, stiffness: 190, mass: 1, useNativeDriver: true }).start();
  }, [op]);
  return (
    <Animated.View
      accessibilityLiveRegion="polite"
      style={{
        position: "absolute",
        left: 16,
        right: 16,
        bottom: abajo,
        zIndex: 28,
        opacity: op,
        transform: [{ translateY: op.interpolate({ inputRange: [0, 1], outputRange: [14, 0] }) }, { scale: op.interpolate({ inputRange: [0, 1], outputRange: [0.96, 1] }) }],
      }}
    >
      <Cristal radio={26}>
        <View style={{ minHeight: 52, flexDirection: "row", alignItems: "center", paddingLeft: 18, paddingRight: 4, gap: 10 }}>
          <Text style={{ flex: 1, fontSize: 15, lineHeight: 20, fontWeight: "500", color: t.t1 }}>{texto}</Text>
          {onDeshacer ? (
            <Pressable accessibilityRole="button" onPress={onDeshacer} style={{ minHeight: 44, paddingHorizontal: 16, justifyContent: "center" }}>
              <Text style={{ fontWeight: "600", fontSize: 15, color: t.acc }}>Deshacer</Text>
            </Pressable>
          ) : null}
        </View>
      </Cristal>
    </Animated.View>
  );
}
