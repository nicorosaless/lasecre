/**
 * «Color de la secre» (Apariencia): 16 colores elegidos a mano y «Tu color», un selector libre de
 * tono y luz con la secre viva al lado. La lógica, en `tema/colorSecre.ts`.
 */
import { LinearGradient } from "expo-linear-gradient";
import { useEffect, useState } from "react";
import { Modal, Pressable, Text, View, useWindowDimensions } from "react-native";
import { GestureDetector, usePanGesture } from "react-native-gesture-handler";
import Animated, { useAnimatedStyle, useSharedValue } from "react-native-reanimated";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { scheduleOnRN } from "react-native-worklets";

import { useApariencia, useTema } from "../tema/apariencia";
import { caraPara, colorLibre, esHex, hslAHex, PALETA_SECRE, posicionLibre } from "../tema/colorSecre";
import { coloresSecre } from "../tema/preferencia";
import { R, SOMBRA } from "../tema/tokens";
import { toque } from "../ui/base";
import { Atenta } from "../ui/Atenta";
import { Icono } from "../ui/Icono";

/** Un círculo de color; tinta va partida en blanco y negro. */
function Circulo({ id, cuerpo, on, nombre, onPress }: { id: string; cuerpo: string; on: boolean; nombre: string; onPress: () => void }) {
  const t = useTema();
  return (
    <Pressable
      accessibilityRole="radio"
      accessibilityLabel={nombre}
      accessibilityState={{ checked: on }}
      onPress={() => {
        toque();
        onPress();
      }}
      style={{ width: 40, height: 40, borderRadius: 20, alignItems: "center", justifyContent: "center", borderWidth: on ? 2 : 0, borderColor: t.t1 }}
    >
      <View style={{ width: 30, height: 30, borderRadius: 15, overflow: "hidden", flexDirection: "row", borderWidth: 1, borderColor: "rgba(127,127,127,0.35)", backgroundColor: cuerpo, alignItems: "center", justifyContent: "center" }}>
        {id === "tinta" ? (
          <>
            <View style={{ flex: 1, alignSelf: "stretch", backgroundColor: "#111111" }} />
            <View style={{ flex: 1, alignSelf: "stretch", backgroundColor: "#FFFFFF" }} />
          </>
        ) : null}
        {on ? (
          <View style={{ position: "absolute" }}>
            <Icono n="ok" size={16} trazo={2.4} color={id === "tinta" ? "#888888" : caraPara(cuerpo)} />
          </View>
        ) : null}
      </View>
    </Pressable>
  );
}

const ARCOIRIS = [0, 30, 60, 90, 120, 150, 180, 210, 240, 270, 300, 330, 360].map((h) => hslAHex(h, 0.68, 0.5)) as [string, string, ...string[]];

/** Una barra con un tirador que se arrastra o se toca; devuelve 0–1. */
function Barra({ colores, valor, alCambiar, etiqueta }: { colores: [string, string, ...string[]]; valor: number; alCambiar: (v: number) => void; etiqueta: string }) {
  const [ancho, setAncho] = useState(0);
  const x = useSharedValue(0);
  const w = useSharedValue(0);
  // el tirador recorre la barra sin salirse: su centro va de R a ancho − R
  const R = 14;
  useEffect(() => {
    w.value = Math.max(0, ancho - 2 * R);
    x.value = valor * w.value;
  }, [valor, ancho, x, w]);
  const mover = (ex: number) => {
    "worklet";
    x.value = Math.max(0, Math.min(w.value, ex - R));
    scheduleOnRN(alCambiar, w.value ? x.value / w.value : 0);
  };
  const pan = usePanGesture({
    minDistance: 0,
    onBegin: (e) => mover(e.x),
    onUpdate: (e) => mover(e.x),
  });
  const tirador = useAnimatedStyle(() => ({ transform: [{ translateX: x.value }] }));
  return (
    <GestureDetector gesture={pan}>
      <View
        accessible
        accessibilityRole="adjustable"
        accessibilityLabel={etiqueta}
        accessibilityValue={{ min: 0, max: 100, now: Math.round(valor * 100) }}
        accessibilityActions={[{ name: "increment" }, { name: "decrement" }]}
        onAccessibilityAction={(e) => alCambiar(Math.max(0, Math.min(1, valor + (e.nativeEvent.actionName === "increment" ? 0.05 : -0.05))))}
        onLayout={(e) => setAncho(e.nativeEvent.layout.width)}
        style={{ height: 44, justifyContent: "center" }}
      >
        <LinearGradient colors={colores} start={{ x: 0, y: 0 }} end={{ x: 1, y: 0 }} style={{ height: 28, borderRadius: 14 }} />
        <Animated.View pointerEvents="none" style={[{ position: "absolute", width: 28, height: 28, borderRadius: 14, borderWidth: 3, borderColor: "#FFFFFF", backgroundColor: "transparent" }, SOMBRA.e3, tirador]} />
      </View>
    </GestureDetector>
  );
}

function SelectorLibre({ visible, inicial, alElegir, alCerrar }: { visible: boolean; inicial: string; alElegir: (hex: string) => void; alCerrar: () => void }) {
  const t = useTema();
  const ins = useSafeAreaInsets();
  const [pos, setPos] = useState(() => posicionLibre(inicial));
  useEffect(() => {
    if (visible) setPos(posicionLibre(inicial));
  }, [visible, inicial]);
  const color = colorLibre(pos.tono * 360, pos.luz);
  const cara = caraPara(color);
  const tono = pos.tono * 360;
  return (
    <Modal visible={visible} animationType="slide" presentationStyle="formSheet" onRequestClose={alCerrar}>
      <View style={{ flex: 1, backgroundColor: t.sheet, paddingHorizontal: 20, paddingTop: 18, paddingBottom: Math.max(ins.bottom, 16) }}>
        <View style={{ flexDirection: "row", justifyContent: "space-between", alignItems: "center" }}>
          <Pressable accessibilityRole="button" onPress={alCerrar} style={{ minHeight: 44, justifyContent: "center" }}>
            <Text style={{ fontSize: 17, color: t.t2 }}>Cancelar</Text>
          </Pressable>
          <Text accessibilityRole="header" style={{ fontSize: 17, fontWeight: "600", color: t.t1 }}>
            Tu color
          </Text>
          <Pressable
            accessibilityRole="button"
            onPress={() => {
              toque();
              alElegir(color);
            }}
            style={{ minHeight: 44, justifyContent: "center" }}
          >
            <Text style={{ fontSize: 17, fontWeight: "600", color: t.t1 }}>Usar</Text>
          </Pressable>
        </View>
        <View style={{ alignItems: "center", marginVertical: 22 }}>
          <Atenta gesto="reposo" size={120} cuerpo={color} cara={cara} interactiva />
          <Text style={{ fontSize: 13, color: t.t2, marginTop: 8, fontVariant: ["tabular-nums"] }}>{color}</Text>
        </View>
        <Text style={{ fontSize: 13, fontWeight: "600", color: t.t2, marginBottom: 2 }}>Tono</Text>
        <Barra colores={ARCOIRIS} valor={pos.tono} etiqueta="Tono" alCambiar={(v) => setPos((p) => ({ ...p, tono: v }))} />
        <Text style={{ fontSize: 13, fontWeight: "600", color: t.t2, marginTop: 14, marginBottom: 2 }}>Luz</Text>
        <Barra colores={[colorLibre(tono, 0), colorLibre(tono, 0.5), colorLibre(tono, 1)]} valor={pos.luz} etiqueta="Luz" alCambiar={(v) => setPos((p) => ({ ...p, luz: v }))} />
        <Text style={{ fontSize: 13, lineHeight: 18, color: t.t2, marginTop: 16 }}>La cara se pone blanca o negra sola, la que más se lea. Se ve igual en claro y en oscuro.</Text>
      </View>
    </Modal>
  );
}

/** Los 16 en dos filas de 8 y, debajo, «Tu color». */
export function ElegirColorSecre() {
  const t = useTema();
  const { secre, setSecre } = useApariencia();
  const { width } = useWindowDimensions();
  const [libre, setLibre] = useState(false);
  const propio = esHex(secre);
  const actual = coloresSecre(secre, t.modo).cuerpo;
  const porFila = width < 380 ? 8 : 8;
  return (
    <>
      <View accessibilityRole="radiogroup" accessibilityLabel="Color de la secre" style={[{ borderRadius: R.tarjeta, backgroundColor: t.card, paddingVertical: 8, paddingHorizontal: 6 }, t.cardShadow ? SOMBRA.e1 : null]}>
        {[0, 1].map((fila) => (
          <View key={fila} style={{ flexDirection: "row", justifyContent: "space-around" }}>
            {PALETA_SECRE.slice(fila * porFila, (fila + 1) * porFila).map((c) => (
              <Circulo key={c.id} id={c.id} cuerpo={c.cuerpo} nombre={c.nombre} on={secre === c.id} onPress={() => setSecre(c.id)} />
            ))}
          </View>
        ))}
        <Pressable
          accessibilityRole="button"
          accessibilityState={{ selected: propio }}
          onPress={() => {
            toque();
            setLibre(true);
          }}
          style={({ pressed }) => ({ flexDirection: "row", alignItems: "center", gap: 12, minHeight: 48, paddingHorizontal: 10, marginTop: 4, opacity: pressed ? 0.7 : 1 })}
        >
          <View style={{ width: 30, height: 30, borderRadius: 15, overflow: "hidden", borderWidth: propio ? 2 : 1, borderColor: propio ? t.t1 : "rgba(127,127,127,0.35)" }}>
            {propio ? <View style={{ flex: 1, backgroundColor: actual }} /> : <LinearGradient colors={ARCOIRIS} start={{ x: 0, y: 0 }} end={{ x: 1, y: 1 }} style={{ flex: 1 }} />}
          </View>
          <Text style={{ flex: 1, fontSize: 17, color: t.t1 }}>{propio ? `Tu color · ${secre.toUpperCase()}` : "Elegir otro color…"}</Text>
          <Icono n="chev" size={16} color={t.t3} />
        </Pressable>
      </View>
      <SelectorLibre
        visible={libre}
        inicial={actual}
        alCerrar={() => setLibre(false)}
        alElegir={(hex) => {
          setSecre(hex);
          setLibre(false);
        }}
      />
    </>
  );
}
