import { BlurView } from "expo-blur";
import { GlassView, isGlassEffectAPIAvailable, isLiquidGlassAvailable } from "expo-glass-effect";
import { Image } from "expo-image";
import * as Haptics from "expo-haptics";
import { LinearGradient } from "expo-linear-gradient";
import { useEffect, useRef, useState, type ReactNode } from "react";
import {
  Animated as RNAnimated,
  Pressable,
  type PressableProps,
  StyleSheet,
  Text,
  View,
  type AccessibilityRole,
  type GestureResponderEvent,
  type StyleProp,
  type TextProps,
  type TextStyle,
  type ViewStyle,
} from "react-native";

import Animated, { useAnimatedStyle, useSharedValue, withSpring } from "react-native-reanimated";

import { useApariencia, useTema } from "../tema/apariencia";
import { MUELLE, R, SOMBRA } from "../tema/tokens";
import { pulgarSegmentado, type PosTramo } from "./geometria";
import { Icono, type NombreIcono } from "./Icono";
import { ILUS, type Ilustracion } from "./ilustraciones";
import { SecreFija } from "./Secre";

/* ---------- tipografía (SF Pro del sistema; redonda solo en el nombre, el reloj y la cuenta) ---------- */

export const F = {
  titulo: { fontSize: 34, lineHeight: 41, fontWeight: "600" },
  cuerpo: { fontSize: 17, lineHeight: 22 },
  cuerpoM: { fontSize: 17, lineHeight: 22, fontWeight: "500" },
  fila: { fontSize: 16, lineHeight: 22, fontWeight: "500" },
  apoyo: { fontSize: 15, lineHeight: 20 },
  apoyoM: { fontSize: 15, lineHeight: 20, fontWeight: "500" },
  p14: { fontSize: 14, lineHeight: 20 },
  nota: { fontSize: 13, lineHeight: 18 },
  hora: { fontSize: 12, lineHeight: 16 },
  boton: { fontSize: 17, lineHeight: 22, fontWeight: "600" },
  redonda: { fontFamily: "ui-rounded" },
} as const satisfies Record<string, TextStyle>;

export function Tx({
  v = "cuerpo",
  c,
  style,
  ...rest
}: TextProps & { v?: keyof typeof F; c?: "t1" | "t2" | "t3" | "acc" | "hot" | "warn" | string }) {
  const t = useTema();
  const color =
    c === undefined || c === "t1"
      ? t.t1
      : c === "t2"
        ? t.t2
        : c === "t3"
          ? t.t3
          : c === "acc"
            ? t.acc
            : c === "hot"
              ? t.hot
              : c === "warn"
                ? t.warn
                : c;
  return <Text {...rest} style={[F[v], { color }, style]} />;
}

/*
 * ---------- pulsable: la única respuesta al pulsar de la app (M-10) ----------
 * Un velo negro (brillo .9 en oscuro y .975 en claro), sin escala ni opacidad, encima del
 * contenido y fuera de la vista de cristal. Háptica al soltar: ni al apoyar el dedo ni al empezar
 * a deslizar una lista (si el toque se cancela, no vibra).
 */

export function toque() {
  Haptics.selectionAsync().catch(() => {});
}

/**
 * Háptica al soltar: suave en todo, un poco más en lo principal y un golpe claro al enviar algo a la
 * secre (mensaje, idea, opción o dictado), para notar que ha salido sin mirar la pantalla.
 */
export type Haptica = "suave" | "firme" | "enviar" | "no";
const GOLPE: Record<Exclude<Haptica, "no">, Haptics.ImpactFeedbackStyle> = {
  suave: Haptics.ImpactFeedbackStyle.Soft,
  firme: Haptics.ImpactFeedbackStyle.Light,
  enviar: Haptics.ImpactFeedbackStyle.Medium,
};
export function alSoltar(h: Haptica) {
  if (h === "no") return;
  Haptics.impactAsync(GOLPE[h]).catch(() => {});
}

export function Pulsable({
  children,
  onPress,
  onLongPress,
  style,
  radio = 0,
  label,
  role = "button",
  disabled,
  hitSlop,
  checked,
  selected,
  hint,
  haptica = "suave",
}: {
  children?: ReactNode;
  /** «no» para quien ya da su propia háptica semántica (parar, tomar el control…) */
  haptica?: Haptica;
  onPress?: (e: GestureResponderEvent) => void;
  onLongPress?: () => void;
  style?: StyleProp<ViewStyle>;
  radio?: number;
  label?: string;
  role?: AccessibilityRole;
  disabled?: boolean;
  hitSlop?: PressableProps["hitSlop"];
  checked?: boolean;
  selected?: boolean;
  hint?: string;
}) {
  return (
    <Pressable
      onPress={
        onPress
          ? (e) => {
              alSoltar(haptica);
              onPress(e);
            }
          : undefined
      }
      onLongPress={
        onLongPress
          ? () => {
              Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Medium).catch(() => {});
              onLongPress();
            }
          : undefined
      }
      disabled={disabled}
      hitSlop={hitSlop}
      accessibilityRole={role}
      accessibilityLabel={label}
      accessibilityHint={hint}
      accessibilityState={{ disabled, checked, selected }}
      style={style}
    >
      {({ pressed }) => (
        <>
          {children}
          {pressed && !disabled ? <VeloPulsado radio={radio} /> : null}
        </>
      )}
    </Pressable>
  );
}

/** El velo de pulsación, para los `Pressable` que no pueden ser `Pulsable` (los que anclan un menú). */
export function VeloPulsado({ radio = 0 }: { radio?: number }) {
  const t = useTema();
  return <View pointerEvents="none" style={[StyleSheet.absoluteFill, { borderRadius: radio, backgroundColor: `rgba(0,0,0,${1 - t.pressBrightness})` }]} />;
}

/* ---------- cristal: Liquid Glass si está, si no expo-blur con el material de Muse ---------- */

let liquido: boolean | null = null;
export function hayLiquidGlass(): boolean {
  if (liquido === null) {
    try {
      liquido = isLiquidGlassAvailable() && isGlassEffectAPIAvailable();
    } catch {
      liquido = false;
    }
  }
  return liquido;
}

export function Cristal({
  children,
  style,
  radio,
  sombra = true,
  suave = false,
}: {
  children?: ReactNode;
  style?: StyleProp<ViewStyle>;
  radio: number;
  sombra?: boolean;
  /** cristal casi transparente para el cromo que flota sobre el hilo (cabecera) */
  suave?: boolean;
}) {
  const t = useTema();
  const { cristal } = useApariencia();
  const sh = sombra ? SOMBRA.e1 : null;
  const tinte = suave ? t.glassSuave : t.glass;
  if (cristal === "liquido" && hayLiquidGlass()) {
    return (
      <GlassView
        glassEffectStyle={suave ? "clear" : "regular"}
        tintColor={tinte}
        colorScheme={t.modo === "oscuro" ? "dark" : "light"}
        style={[{ borderRadius: radio, overflow: "hidden" }, style]}
      >
        {children}
      </GlassView>
    );
  }
  return (
    <View style={[{ borderRadius: radio }, sh, style]}>
      <BlurView
        intensity={suave ? 24 : 60}
        tint={t.modo === "oscuro" ? "dark" : "light"}
        style={[StyleSheet.absoluteFill, { borderRadius: radio, overflow: "hidden" }]}
      />
      <View
        pointerEvents="none"
        style={[
          StyleSheet.absoluteFill,
          { borderRadius: radio, backgroundColor: tinte },
          suave ? { borderWidth: StyleSheet.hairlineWidth, borderColor: t.glassBorde } : null,
        ]}
      />
      {children}
    </View>
  );
}

/* ---------- botones (K-06: 46 pt el principal, 36 pt el secundario con zona de 44) ---------- */

export function Boton({
  children,
  tipo = "sec",
  pequeno,
  onPress,
  icono,
  style,
  disabled,
  label,
  compacto,
  haptica,
}: {
  children: ReactNode;
  tipo?: "pri" | "sec" | "peligro" | "llano";
  /** por defecto, firme en el principal y en el de peligro, y suave en el resto */
  haptica?: Haptica;
  pequeno?: boolean;
  /** para tarjetas del hilo y el mazo: 40 pt el principal y 36 el resto, con 44 de toque */
  compacto?: boolean;
  onPress?: () => void;
  icono?: NombreIcono;
  style?: StyleProp<ViewStyle>;
  disabled?: boolean;
  label?: string;
}) {
  const t = useTema();
  const bg = tipo === "pri" ? t.btn1 : tipo === "sec" ? t.btn2 : "transparent";
  const fg = tipo === "pri" ? t.btn1T : tipo === "peligro" ? t.hot : t.t1;
  const alto = pequeno ? 36 : compacto ? (tipo === "pri" ? 40 : 36) : 46;
  return (
    <Pulsable
      onPress={onPress}
      haptica={haptica ?? (tipo === "pri" || tipo === "peligro" ? "firme" : "suave")}
      disabled={disabled}
      radio={alto / 2}
      label={label}
      hitSlop={pequeno || compacto ? (44 - alto) / 2 : undefined}
      style={[
        {
          minHeight: alto,
          borderRadius: alto / 2,
          backgroundColor: bg,
          paddingHorizontal: pequeno ? 14 : 16,
          flexDirection: "row",
          alignItems: "center",
          justifyContent: "center",
          gap: 6,
          opacity: disabled ? 0.45 : 1,
        },
        pequeno ? { alignSelf: "flex-start" } : { flex: 1 },
        style,
      ]}
    >
      {icono ? <Icono n={icono} size={pequeno ? 16 : 20} color={fg} /> : null}
      <Text style={[pequeno || compacto ? { fontSize: 15, lineHeight: 20, fontWeight: "600" } : F.boton, { color: fg, textAlign: "center" }]}>
        {children}
      </Text>
    </Pulsable>
  );
}

/** Enlace de texto en el acento, con 44 pt de zona táctil. */
export function Enlace({
  children,
  onPress,
  icono,
  style,
}: {
  children: ReactNode;
  onPress?: () => void;
  icono?: NombreIcono;
  style?: StyleProp<ViewStyle>;
}) {
  const t = useTema();
  return (
    <Pulsable onPress={onPress} radio={10} style={[{ minHeight: 44, paddingHorizontal: 6, flexDirection: "row", alignItems: "center", gap: 4 }, style]}>
      {icono ? <Icono n={icono} size={16} color={t.acc} /> : null}
      <Text style={{ color: t.acc, fontSize: 15, lineHeight: 20, fontWeight: "600" }}>{children}</Text>
    </Pulsable>
  );
}

/* ---------- baldosa neutra de 40 pt, radio 10 (M-07) ---------- */

export function Baldosa({
  n,
  size = 40,
  color,
  fondo,
}: {
  n: NombreIcono;
  size?: number;
  color?: string;
  fondo?: string;
}) {
  const t = useTema();
  return (
    <View
      style={{
        width: size,
        height: size,
        borderRadius: R.baldosa,
        backgroundColor: fondo ?? t.btn2,
        alignItems: "center",
        justifyContent: "center",
      }}
    >
      <Icono n={n} size={size >= 40 ? 20 : 16} color={color ?? t.t1} />
    </View>
  );
}

export function Ilus({ n, size = 44, style }: { n: Ilustracion; size?: number; style?: StyleProp<ViewStyle> }) {
  return (
    <View style={[{ width: size, height: size }, style]}>
      <Image source={ILUS[n]} style={{ width: size, height: size }} contentFit="contain" />
    </View>
  );
}

export function Cara({ size, sombra }: { size: number; sombra?: boolean }) {
  const t = useTema();
  return (
    <View style={[{ width: size, height: size, borderRadius: size / 2, backgroundColor: t.faceBg }, sombra ? SOMBRA.e1 : null]}>
      <SecreFija pose="reposo" size={size} />
    </View>
  );
}

/* ---------- tarjeta y lista ---------- */

export function Tarjeta({ children, style }: { children: ReactNode; style?: StyleProp<ViewStyle> }) {
  const t = useTema();
  return (
    <View
      style={[
        { borderRadius: R.tarjeta, backgroundColor: t.card, padding: 16, borderCurve: "continuous" },
        t.cardShadow ? SOMBRA.e1 : null,
        style,
      ]}
    >
      {children}
    </View>
  );
}

export function Lista({ children, style }: { children: ReactNode; style?: StyleProp<ViewStyle> }) {
  const t = useTema();
  return (
    <View
      style={[
        { borderRadius: R.tarjeta, backgroundColor: t.card, borderCurve: "continuous" },
        t.cardShadow ? SOMBRA.e1 : null,
        style,
      ]}
    >
      <View style={{ borderRadius: R.tarjeta, overflow: "hidden" }}>{children}</View>
    </View>
  );
}

/** Separador de fila dentro de una lista. `izq` = 68 con icono, 16 sin él. */
export function Sep({ izq = 68 }: { izq?: number }) {
  const t = useTema();
  return <View style={{ height: StyleSheet.hairlineWidth * 2, marginLeft: izq, backgroundColor: t.sep }} />;
}

/** Una fila de un `Plano` partido para una lista virtualizada: el mismo velo, con las esquinas solo en los extremos. */
export function TramoPlano({ pos, children }: { pos: PosTramo; children: ReactNode }) {
  const t = useTema();
  const velo = t.fondo === "olas" || t.fondo === "aurora";
  const arriba = pos === "sola" || pos === "primera" ? R.tarjeta : 0;
  const abajo = pos === "sola" || pos === "ultima" ? R.tarjeta : 0;
  return (
    <View
      style={[
        { borderTopLeftRadius: arriba, borderTopRightRadius: arriba, borderBottomLeftRadius: abajo, borderBottomRightRadius: abajo },
        velo ? { backgroundColor: t.veil } : null,
      ]}
    >
      {children}
    </View>
  );
}

/** Velo de 85 % bajo las listas sin tarjeta cuando el fondo no es liso (A-08). */
export function Plano({ children, style }: { children: ReactNode; style?: StyleProp<ViewStyle> }) {
  const t = useTema();
  const velo = t.fondo === "olas" || t.fondo === "aurora";
  return <View style={[{ borderRadius: R.tarjeta }, velo ? { backgroundColor: t.veil } : null, style]}>{children}</View>;
}

export function SeccionH({ children, c, icono }: { children: ReactNode; c?: string; icono?: NombreIcono }) {
  const t = useTema();
  const color = c ?? t.t2;
  return (
    <View style={{ flexDirection: "row", gap: 6, alignItems: "center", marginTop: 20, marginBottom: 8, marginHorizontal: 4 }}>
      {icono ? <Icono n={icono} size={16} color={color} /> : null}
      <Text style={[F.nota, { fontWeight: "500", color }]} accessibilityRole="header">
        {children}
      </Text>
    </View>
  );
}

export function Titulo({ children, onLongPress }: { children: ReactNode; onLongPress?: () => void }) {
  return (
    <Tx v="titulo" accessibilityRole="header" onLongPress={onLongPress} style={{ marginHorizontal: 4, marginBottom: 12 }}>
      {children}
    </Tx>
  );
}

/* ---------- segmentado único (K-06): relleno gris, cápsula, 36 pt con zona de 44 ---------- */

export function Segmentado({
  opciones,
  sel,
  onChange,
  pequeno,
  style,
}: {
  opciones: string[];
  sel: number;
  onChange: (i: number) => void;
  pequeno?: boolean;
  style?: StyleProp<ViewStyle>;
}) {
  const t = useTema();
  const [ancho, setAncho] = useState(0);
  const x = useSharedValue(0);
  const geo = pulgarSegmentado(ancho, opciones.length, sel);
  const destino = geo?.x ?? 0;
  const medido = geo !== null;
  // Al medir, el pulgar ya está en su sitio (onLayout); después, solo se anima al cambiar de opción.
  useEffect(() => {
    if (medido) x.value = withSpring(destino, MUELLE.suave);
  }, [destino, medido, x]);
  const st = useAnimatedStyle(() => ({ transform: [{ translateX: x.value }] }));
  return (
    <View
      accessibilityRole="tablist"
      onLayout={(e) => {
        const w = e.nativeEvent.layout.width;
        const g = pulgarSegmentado(w, opciones.length, sel);
        if (g) x.value = g.x;
        setAncho(w);
      }}
      style={[{ flexDirection: "row", padding: 4, borderRadius: 999, backgroundColor: t.btn2, marginBottom: 14 }, style]}
    >
      {geo ? (
        <Animated.View
          style={[{ position: "absolute", top: 4, bottom: 4, left: 4, borderRadius: 18, backgroundColor: t.segOn, width: geo.ancho }, SOMBRA.e1, st]}
        />
      ) : null}
      {opciones.map((o, i) => (
        <Pressable
          key={o}
          accessibilityRole="tab"
          accessibilityState={{ selected: i === sel }}
          hitSlop={{ top: 4, bottom: 4 }}
          onPress={() => {
            if (i !== sel) toque();
            onChange(i);
          }}
          style={{ flex: 1, minHeight: 36, alignItems: "center", justifyContent: "center", paddingHorizontal: 4 }}
        >
          {/* mismo tamaño en todas: nada de encoger la que no cabe */}
          <Text numberOfLines={1} style={{ fontSize: pequeno ? 14 : 15, lineHeight: 20, fontWeight: "500", color: i === sel ? t.t1 : t.t2 }}>
            {o}
          </Text>
        </Pressable>
      ))}
    </View>
  );
}


/* ---------- interruptor 51 × 31 con zona de 55 × 45 (A-05); pulgar #111112 en mono oscuro (A-02) ---------- */

export function Interruptor({ on, onChange, label }: { on: boolean; onChange: (v: boolean) => void; label: string }) {
  const t = useTema();
  const x = useRef(new RNAnimated.Value(on ? 20 : 0)).current;
  useEffect(() => {
    RNAnimated.spring(x, { toValue: on ? 20 : 0, damping: 22, stiffness: 260, mass: 1, useNativeDriver: true }).start();
  }, [on, x]);
  return (
    <Pressable
      accessibilityRole="switch"
      accessibilityLabel={label}
      accessibilityState={{ checked: on }}
      hitSlop={{ top: 7, bottom: 7, left: 2, right: 2 }}
      onPress={() => {
        toque();
        onChange(!on);
      }}
      style={{ width: 51, height: 31, borderRadius: 16, backgroundColor: on ? t.togOn : t.togOff }}
    >
      <RNAnimated.View
        style={{
          position: "absolute",
          top: 2,
          left: 2,
          width: 27,
          height: 27,
          borderRadius: 14,
          backgroundColor: on ? t.togThumb : "#FFFFFF",
          shadowColor: "#000",
          shadowOpacity: 0.2,
          shadowRadius: 5,
          shadowOffset: { width: 0, height: 2 },
          transform: [{ translateX: x }],
        }}
      />
    </Pressable>
  );
}

/* ---------- vacíos (I-09): ilustración de 96 pt, título 17/22 500 y una línea en t2 ---------- */

export function Vacio({ ilus, titulo, texto, children }: { ilus: Ilustracion; titulo: string; texto: string; children?: ReactNode }) {
  const t = useTema();
  const velo = t.fondo === "olas" || t.fondo === "aurora";
  return (
    <View
      style={[
        { alignItems: "center", paddingTop: 40, paddingHorizontal: 24 },
        velo ? { backgroundColor: t.veil, borderRadius: R.tarjeta, paddingBottom: 24 } : null,
      ]}
    >
      <Ilus n={ilus} size={96} />
      <Tx v="cuerpoM" style={{ marginTop: 14, textAlign: "center" }}>
        {titulo}
      </Tx>
      <Tx v="apoyo" c="t2" style={{ marginTop: 4, maxWidth: 290, textAlign: "center" }}>
        {texto}
      </Tx>
      {children ? <View style={{ marginTop: 18 }}>{children}</View> : null}
    </View>
  );
}

/* ---------- velos superior e inferior (M-04) ---------- */

export function VeloArriba({ alto, opaco }: { alto: number; opaco: number }) {
  const t = useTema();
  return (
    <LinearGradient
      pointerEvents="none"
      colors={[t.bg, t.bg, t.bg85, t.bg0]}
      locations={[0, opaco / alto, (opaco + (alto - opaco) * 0.45) / alto, 1]}
      style={{ position: "absolute", top: 0, left: 0, right: 0, height: alto, zIndex: 15 }}
    />
  );
}

export function VeloAbajo({ alto, opaco }: { alto: number; opaco: number }) {
  const t = useTema();
  return (
    <LinearGradient
      pointerEvents="none"
      colors={[t.bg0, t.bg, t.bg]}
      locations={[0, Math.max(0, (alto - opaco) / alto), 1]}
      style={{ position: "absolute", bottom: 0, left: 0, right: 0, height: alto, zIndex: 15 }}
    />
  );
}

export function Casilla({ on }: { on: boolean }) {
  const t = useTema();
  return (
    <View
      style={{
        width: 22,
        height: 22,
        borderRadius: 6,
        borderWidth: 1.75,
        borderColor: on ? t.btn1 : t.t2,
        backgroundColor: on ? t.btn1 : "transparent",
        alignItems: "center",
        justifyContent: "center",
      }}
    >
      {on ? <Icono n="ok" size={14} trazo={2.2} color={t.btn1T} /> : null}
    </View>
  );
}
