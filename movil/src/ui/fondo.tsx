import { BlurView } from "expo-blur";
import { memo, useMemo } from "react";
import { StyleSheet, useWindowDimensions, View } from "react-native";
import Svg, { Defs, Ellipse, G, LinearGradient, Mask, Path, RadialGradient, Rect, Stop } from "react-native-svg";

import { useTema } from "../tema/apariencia";
import type { Modo } from "../tema/tokens";

/* Olas: el mismo algoritmo que el lienzo del prototipo, dibujado una vez como SVG fijo (X-07). */

const PAL = ["#204B42", "#255353", "#60918E", "#77A09A", "#98B8AD", "#B3D3C6"];

type Op = { n: number; alpha: number; amp: number; angle: number; bright: number; seed: number };

type Hebra = { d: string; color: string; op: number; ancho: number };

function hebras(w: number, h: number, o: Op, modo: Modo): Hebra[] {
  const light = modo === "claro";
  const t = 20000;
  const L = Math.hypot(w, h) * 1.25;
  const dx = Math.cos(o.angle);
  const dy = Math.sin(o.angle);
  const px = -dy;
  const py = dx;
  const cx = w / 2;
  const cy = h / 2;
  const tt = t * 0.00012 + o.seed;
  const crest = ((t * 0.00004) % 1.6) - 0.3;
  const out: Hebra[] = [];
  for (let i = 0; i < o.n; i++) {
    const f = i / (o.n - 1);
    const off = (f - 0.5) * L * 0.9;
    const ph = i * 0.37 + o.seed;
    const band = Math.exp(-Math.pow((f - 0.55 - 0.18 * Math.sin(tt * 1.3)) / 0.16, 2));
    const ci = Math.min(5, Math.floor(f * 3 + band * 3));
    const crestB = Math.exp(-Math.pow((f - crest) / 0.06, 2));
    const a = o.alpha * (0.25 + band * 0.9 + crestB * 0.8) * (0.6 + 0.4 * Math.sin(ph * 3.1));
    const color = PAL[light ? Math.max(0, ci - 1) : ci] ?? PAL[0]!;
    const op = Math.max(0, Math.min(1, a * o.bright * (light ? 0.5 : 1)));
    const ancho = 1 * (0.4 + band * 0.9 + ((i * 7) % 5) * 0.12);
    let d = "";
    for (let s = 0; s <= 36; s++) {
      const u = s / 36 - 0.5;
      const along = u * L;
      const wob =
        o.amp * (Math.sin(u * 4.2 + tt * 2 + ph * 0.15) * 0.7 + Math.sin(u * 9.1 - tt * 1.4 + f * 6) * 0.22) +
        off * 0.08 * Math.sin(u * 2 + tt);
      const x = cx + dx * along + px * (off + wob);
      const y = cy + dy * along + py * (off + wob);
      d += `${s ? "L" : "M"}${x.toFixed(1)} ${y.toFixed(1)}`;
    }
    out.push({ d, color, op, ancho });
  }
  return out;
}

const Olas = memo(function Olas({ w, h, modo, cabecera }: { w: number; h: number; modo: Modo; cabecera?: boolean }) {
  const lineas = useMemo(
    () =>
      hebras(
        w,
        h,
        cabecera
          ? { n: 90, alpha: 0.3, amp: 30, angle: -0.45, bright: 1, seed: 137 }
          : { n: 170, alpha: 0.34, amp: 42, angle: -0.62, bright: 1.2, seed: 0 },
        modo,
      ),
    [w, h, modo, cabecera],
  );
  const cuerpo = lineas.map((l, i) => (
    <Path key={i} d={l.d} stroke={l.color} strokeOpacity={l.op} strokeWidth={l.ancho} fill="none" />
  ));
  return (
    <Svg width={w} height={h} pointerEvents="none">
      {cabecera ? (
        <>
          <Defs>
            <LinearGradient id="mk" x1="0" y1="0" x2="0" y2="1">
              <Stop offset="0.35" stopColor="#fff" stopOpacity="1" />
              <Stop offset="1" stopColor="#fff" stopOpacity="0" />
            </LinearGradient>
            <Mask id="m">
              <Rect x="0" y="0" width={w} height={h} fill="url(#mk)" />
            </Mask>
          </Defs>
          <G mask="url(#m)">{cuerpo}</G>
        </>
      ) : (
        cuerpo
      )}
    </Svg>
  );
});

function Aurora({ w, h, modo }: { w: number; h: number; modo: Modo }) {
  return (
    <View style={[StyleSheet.absoluteFill, { opacity: modo === "claro" ? 0.42 : 1 }]} pointerEvents="none">
      <Svg width={w} height={h}>
        <Defs>
          <LinearGradient id="ad" x1="0" y1="0.2" x2="1" y2="0.8">
            <Stop offset="0.18" stopColor="#204B42" stopOpacity="0" />
            <Stop offset="0.30" stopColor="#204B42" stopOpacity="0.75" />
            <Stop offset="0.38" stopColor="#60918E" stopOpacity="0.45" />
            <Stop offset="0.48" stopColor="#60918E" stopOpacity="0" />
            <Stop offset="0.62" stopColor="#255353" stopOpacity="0.6" />
            <Stop offset="0.68" stopColor="#98B8AD" stopOpacity="0.3" />
            <Stop offset="0.78" stopColor="#98B8AD" stopOpacity="0" />
          </LinearGradient>
          <RadialGradient id="r1" cx="0.8" cy="0.15" rx="0.6" ry="0.4">
            <Stop offset="0" stopColor="#77A09A" stopOpacity="0.42" />
            <Stop offset="0.7" stopColor="#77A09A" stopOpacity="0" />
          </RadialGradient>
          <RadialGradient id="r2" cx="0.15" cy="0.95" rx="0.5" ry="0.5">
            <Stop offset="0" stopColor="#204B42" stopOpacity="0.6" />
            <Stop offset="0.7" stopColor="#204B42" stopOpacity="0" />
          </RadialGradient>
        </Defs>
        <Rect x={-w * 0.3} y={-h * 0.3} width={w * 1.6} height={h * 1.6} fill="url(#ad)" />
        <Ellipse cx={w / 2} cy={h / 2} rx={w} ry={h} fill="url(#r1)" />
        <Ellipse cx={w / 2} cy={h / 2} rx={w} ry={h} fill="url(#r2)" />
      </Svg>
      <BlurView intensity={30} tint={modo === "oscuro" ? "dark" : "light"} style={StyleSheet.absoluteFill} />
    </View>
  );
}

/**
 * Fondo de pantalla completo (Olas o Aurora). Con `cabecera`, «Olas en cabecera» se pinta aquí,
 * detrás del hilo, porque la cabecera de las pestañas es transparente.
 */
export function Fondo({ cabecera }: { cabecera?: number }) {
  const t = useTema();
  const { width, height } = useWindowDimensions();
  if (t.fondo === "cabecera" && cabecera) {
    return (
      <View pointerEvents="none" style={{ position: "absolute", top: 0, left: 0, right: 0, height: cabecera }}>
        <Olas w={width} h={cabecera} modo={t.modo} cabecera />
      </View>
    );
  }
  if (t.fondo === "olas") {
    return (
      <View style={StyleSheet.absoluteFill} pointerEvents="none">
        <Olas w={width} h={height} modo={t.modo} />
      </View>
    );
  }
  if (t.fondo === "aurora") return <Aurora w={width} h={height} modo={t.modo} />;
  return null;
}

/** «Olas en cabecera»: las hebras se pintan dentro del velo superior y se funden (M-04). */
export function OlasCabecera({ alto }: { alto: number }) {
  const t = useTema();
  const { width } = useWindowDimensions();
  if (t.fondo !== "cabecera") return null;
  return (
    <View pointerEvents="none" style={{ position: "absolute", top: 0, left: 0, right: 0, height: alto, zIndex: 16 }}>
      <Olas w={width} h={alto} modo={t.modo} cabecera />
    </View>
  );
}
