/**
 * Onboarding de lasecre (maqueta `docs/lasecre/maquetas/onboarding.html`): quiz de 5 preguntas tras
 * emparejar y, al final, la primera victoria «Esta semana». La pregunta 3 es el mapa de conexiones:
 * la secre en el centro y, alrededor, las conexiones que publica tu ordenador: las del núcleo y las
 * de los módulos que tenga instalados. Cada nodo se enciende en directo cuando el ordenador detecta la cuenta
 * (evento SSE `conexion`); nadie pulsa «Ya está». La lógica vive en `estado/onboarding.ts`.
 */
import AsyncStorage from "@react-native-async-storage/async-storage";
import Constants from "expo-constants";
import * as Clipboard from "expo-clipboard";
import * as Haptics from "expo-haptics";
import * as WebBrowser from "expo-web-browser";
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { ActivityIndicator, Modal, Pressable, ScrollView, StyleSheet, Text, TextInput, View, useWindowDimensions } from "react-native";
import Animated, {
  Easing,
  FadeIn,
  FadeInDown,
  FadeOut,
  LinearTransition,
  useAnimatedProps,
  useAnimatedStyle,
  useReducedMotion,
  useSharedValue,
  withRepeat,
  withSequence,
  withSpring,
  withTiming,
} from "react-native-reanimated";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import Svg, { Circle, Line } from "react-native-svg";

import type { AvisoApi, PlazoApi } from "../api/tipos";
import { avisosDemo, plazosDemo } from "../datos/bandejaDemo";
import { DETALLE_DEMO, nodosDemo } from "../datos/onboardingDemo";
import { alConexion } from "../estado/cambiosApp";
import { useModo } from "../estado/modo";
import {
  aplicarNodo,
  CLAVE_ONBOARDING,
  codigoDispositivo,
  conectandoAhora,
  esperaTexto,
  fichaNodo,
  leerNodo,
  nodosIniciales,
  nombreNodo,
  OPCIONES_DEDICACION,
  OPCIONES_PRIMERO,
  PASOS,
  pieMapa,
  piden,
  posicionNodos,
  plazosSemana,
  puedeSeguir,
  subNodo,
  textoFalloConexion,
  subtituloPaso,
  tituloPaso,
  type Nodo,
  type NodoId,
  type Perfil,
} from "../estado/onboarding";
import { useAvisos, useClienteReal, usePlazos } from "../estado/real";
import { useNav } from "../navegacion";
import { useApariencia, useTema } from "../tema/apariencia";
import { extraBandeja } from "../tema/tokens";
import { toque } from "../ui/base";
import { Atenta } from "../ui/Atenta";
import { Icono, type NombreIcono } from "../ui/Icono";

const MUELLE = { damping: 20, stiffness: 160, mass: 1 } as const;
const SUAVE = Easing.bezier(0.25, 0.1, 0.25, 1);

const ICONO_NUCLEO: Record<string, NombreIcono> = {
  ordenador: "portatil",
  modelo: "chispa",
  correo: "env",
  calendario: "cal",
  github: "github",
};
/** Los que puede pedir un módulo para su nodo; cualquier otro, un enchufe. */
const ICONOS_MODULO = new Set<NombreIcono>(["uni", "book", "banco", "cal", "env", "globe", "mensaje", "srv", "plug", "github"]);
const iconoNodo = (n: Nodo): NombreIcono => ICONO_NUCLEO[n.id] ?? (n.icono && ICONOS_MODULO.has(n.icono as NombreIcono) ? (n.icono as NombreIcono) : "plug");

/** El nombre del iPhone («iPhone de Marta» → «Marta»); nada si es el genérico. */
function nombreDelIphone(): string {
  const n = (Constants.deviceName ?? "").trim();
  const m = /^iPhone de (.+)$/i.exec(n) ?? /^(.+?)['’]s iPhone$/i.exec(n);
  return m?.[1]?.trim().split(" ")[0] ?? "";
}

/* ---------- piezas ---------- */

function Puntos({ paso }: { paso: number }) {
  const t = useTema();
  return (
    <View accessibilityLabel={`Pregunta ${Math.min(paso, PASOS)} de ${PASOS}`} style={{ flexDirection: "row", gap: 6, alignItems: "center" }}>
      {Array.from({ length: PASOS }, (_, i) => (
        <Animated.View key={i} layout={LinearTransition.springify().damping(20).stiffness(160)} style={{ height: 6, width: i + 1 === paso ? 20 : 6, borderRadius: 3, backgroundColor: i + 1 === paso ? t.t1 : t.t3 }} />
      ))}
    </View>
  );
}

function Opcion({ titulo, sub, on, onPress }: { titulo: string; sub?: string; on: boolean; onPress: () => void }) {
  const t = useTema();
  const x = extraBandeja(t);
  return (
    <Pressable
      accessibilityRole="radio"
      accessibilityState={{ selected: on }}
      onPress={() => {
        toque();
        onPress();
      }}
      style={({ pressed }) => ({
        flexDirection: "row",
        alignItems: "center",
        gap: 12,
        paddingVertical: 14,
        paddingHorizontal: 16,
        borderRadius: 20,
        backgroundColor: t.card,
        borderWidth: on ? 1.5 : 1,
        borderColor: on ? t.t1 : x.borde,
        opacity: pressed ? 0.8 : 1,
      })}
    >
      <View style={{ flex: 1 }}>
        <Text style={{ fontSize: 17, lineHeight: 22, fontWeight: "600", color: t.t1 }}>{titulo}</Text>
        {sub ? <Text style={{ fontSize: 14, lineHeight: 19, color: t.t2, marginTop: 2 }}>{sub}</Text> : null}
      </View>
      <View style={{ width: 24, height: 24, borderRadius: 12, borderWidth: on ? 0 : 1.5, borderColor: t.t3, backgroundColor: on ? t.t1 : "transparent", alignItems: "center", justifyContent: "center" }}>
        {on ? <Icono n="ok" size={15} trazo={2.6} color={t.bg} /> : null}
      </View>
    </Pressable>
  );
}

function Chip({ texto, on, onPress }: { texto: string; on: boolean; onPress: () => void }) {
  const t = useTema();
  return (
    <Pressable
      accessibilityRole="radio"
      accessibilityState={{ selected: on }}
      onPress={() => {
        toque();
        onPress();
      }}
      style={({ pressed }) => ({ height: 38, paddingHorizontal: 15, borderRadius: 19, justifyContent: "center", backgroundColor: on ? t.btn1 : t.btn2, opacity: pressed ? 0.8 : 1 })}
    >
      <Text style={{ fontSize: 15, fontWeight: "500", color: on ? t.btn1T : t.t1 }}>{texto}</Text>
    </Pressable>
  );
}

function BotonGrande({ texto, onPress, activo = true, tipo = "pri" }: { texto: string; onPress: () => void; activo?: boolean; tipo?: "pri" | "texto" }) {
  const t = useTema();
  if (tipo === "texto")
    return (
      <Pressable accessibilityRole="button" onPress={onPress} style={{ height: 48, alignItems: "center", justifyContent: "center" }}>
        <Text style={{ fontSize: 17, fontWeight: "600", color: t.t1 }}>{texto}</Text>
      </Pressable>
    );
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityState={{ disabled: !activo }}
      onPress={() => {
        if (!activo) {
          Haptics.notificationAsync(Haptics.NotificationFeedbackType.Warning).catch(() => {});
          return;
        }
        Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Light).catch(() => {});
        onPress();
      }}
      style={({ pressed }) => ({ height: 52, borderRadius: 26, backgroundColor: activo ? t.btn1 : t.btn2, alignItems: "center", justifyContent: "center", opacity: pressed && activo ? 0.85 : 1 })}
    >
      <Text style={{ fontSize: 17, fontWeight: "600", color: activo ? t.btn1T : t.t3 }}>{texto}</Text>
    </Pressable>
  );
}

function Cabeza({ paso, nombre }: { paso: number; nombre?: string }) {
  const t = useTema();
  const { cuerpo, cara } = useApariencia().colorSecre;
  return (
    <View style={{ alignItems: "center", paddingHorizontal: 20 }}>
      {paso === 3 ? null : (
        <View style={{ marginBottom: 14 }}>
          <Atenta gesto={paso === 1 ? "bienvenida" : "escuchando"} size={paso === 1 ? 72 : 56} cuerpo={cuerpo} cara={cara} />
        </View>
      )}
      <Text accessibilityRole="header" style={{ fontSize: 28, lineHeight: 34, fontWeight: "700", color: t.t1, textAlign: "center" }}>
        {tituloPaso(paso, { nombre })}
      </Text>
      {subtituloPaso(paso, {}) ? <Text style={{ fontSize: 16, lineHeight: 21, color: t.t2, textAlign: "center", marginTop: 6 }}>{subtituloPaso(paso, {})}</Text> : null}
    </View>
  );
}

/* ---------- el mapa ---------- */

const ALine = Animated.createAnimatedComponent(Line);

function Linea({ x1, y1, x2, y2, estado }: { x1: number; y1: number; x2: number; y2: number; estado: Nodo["estado"] }) {
  const t = useTema();
  const quieto = useReducedMotion();
  const off = useSharedValue(0);
  const dibujo = useSharedValue(estado === "encendido" ? 1 : 0);
  useEffect(() => {
    if (estado === "conectando" && !quieto) off.value = withRepeat(withTiming(-16, { duration: 700, easing: Easing.linear }), -1);
    else off.value = 0;
    dibujo.value = estado === "encendido" ? (quieto ? 1 : withTiming(1, { duration: 650, easing: SUAVE })) : 0;
  }, [estado, quieto, off, dibujo]);
  const largo = Math.hypot(x2 - x1, y2 - y1);
  const animada = useAnimatedProps(() => ({ strokeDashoffset: off.value }));
  const llena = useAnimatedProps(() => ({ strokeDashoffset: largo * (1 - dibujo.value) }));
  return (
    <>
      <ALine x1={x1} y1={y1} x2={x2} y2={y2} stroke={estado === "conectando" ? t.t1 : t.t3} strokeWidth={estado === "conectando" ? 2 : 1.5} strokeDasharray={estado === "conectando" ? "6 10" : "2 6"} strokeLinecap="round" animatedProps={animada} />
      {estado === "encendido" ? <ALine x1={x1} y1={y1} x2={x2} y2={y2} stroke={t.t1} strokeWidth={2} strokeDasharray={`${largo} ${largo}`} strokeLinecap="round" animatedProps={llena} /> : null}
    </>
  );
}

function NodoVista({ n, sub, onda, onPress }: { n: Nodo; sub: string; onda: boolean; onPress: () => void }) {
  const t = useTema();
  const quieto = useReducedMotion();
  const on = n.estado === "encendido";
  const respira = useSharedValue(1);
  const giro = useSharedValue(0);
  const anillo = useSharedValue(0);
  const enciende = useSharedValue(on ? 1 : 0);
  useEffect(() => {
    enciende.value = withSpring(on ? 1 : 0, MUELLE);
    if (on && !quieto) respira.value = withRepeat(withSequence(withTiming(1.035, { duration: 1600, easing: SUAVE }), withTiming(1, { duration: 1600, easing: SUAVE })), -1);
    else respira.value = withTiming(1, { duration: 300 });
  }, [on, quieto, respira, enciende]);
  useEffect(() => {
    if (n.estado === "conectando" && !quieto) giro.value = withRepeat(withTiming(360, { duration: 1400, easing: Easing.linear }), -1);
    else giro.value = 0;
  }, [n.estado, quieto, giro]);
  useEffect(() => {
    if (!onda || quieto) return;
    anillo.value = 0;
    anillo.value = withTiming(1, { duration: 1100, easing: Easing.out(Easing.cubic) });
  }, [onda, quieto, anillo]);
  const cuerpo = useAnimatedStyle(() => ({ transform: [{ scale: respira.value * (0.92 + 0.08 * enciende.value) }] }));
  const giroSt = useAnimatedStyle(() => ({ transform: [{ rotate: `${giro.value}deg` }] }));
  const ondaSt = useAnimatedStyle(() => ({ opacity: anillo.value > 0 && anillo.value < 1 ? 0.5 * (1 - anillo.value) : 0, transform: [{ scale: 1 + anillo.value * 0.9 }] }));
  const borde = n.estado === "error" ? t.hot : n.requerido && !on ? t.t2 : t.t3;
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={`${nombreNodo(n)}. ${sub}`}
      onPress={() => {
        toque();
        onPress();
      }}
      style={{ alignItems: "center", width: 112 }}
    >
      <View style={{ width: 56, height: 56, alignItems: "center", justifyContent: "center" }}>
        <Animated.View pointerEvents="none" style={[{ position: "absolute", width: 56, height: 56, borderRadius: 28, borderWidth: 2, borderColor: t.t1 }, ondaSt]} />
        <Animated.View
          style={[
            {
              width: 56,
              height: 56,
              borderRadius: 28,
              alignItems: "center",
              justifyContent: "center",
              backgroundColor: on ? t.btn1 : t.bg,
              borderWidth: on ? 0 : 1.5,
              borderStyle: on || n.requerido || n.estado === "conectando" ? "solid" : "dashed",
              borderColor: n.estado === "conectando" ? t.sep : borde,
            },
            on ? { shadowColor: t.modo === "claro" ? "#111112" : "#FFFFFF", shadowOpacity: t.modo === "claro" ? 0.22 : 0.18, shadowRadius: 14, shadowOffset: { width: 0, height: 4 } } : null,
            cuerpo,
          ]}
        >
          <Icono n={iconoNodo(n)} size={22} color={on ? t.btn1T : n.estado === "conectando" ? t.t1 : t.t2} />
        </Animated.View>
        {n.estado === "conectando" ? (
          <Animated.View pointerEvents="none" style={[{ position: "absolute", width: 64, height: 64 }, giroSt]}>
            <Svg width={64} height={64}>
              <Circle cx={32} cy={32} r={30} stroke={t.t1} strokeWidth={2} fill="none" strokeDasharray="48 140" strokeLinecap="round" />
            </Svg>
          </Animated.View>
        ) : null}
        {on ? (
          <Animated.View entering={quieto ? undefined : FadeIn.duration(300).delay(250)} style={{ position: "absolute", right: -3, bottom: -3, width: 20, height: 20, borderRadius: 10, backgroundColor: t.btn1, borderWidth: 2, borderColor: t.bg, alignItems: "center", justifyContent: "center" }}>
            <Icono n="ok" size={11} trazo={3} color={t.btn1T} />
          </Animated.View>
        ) : null}
      </View>
      <Text numberOfLines={1} style={{ fontSize: 14, lineHeight: 18, fontWeight: "600", color: on || n.estado === "conectando" ? t.t1 : t.t2, marginTop: 6 }}>
        {nombreNodo(n)}
      </Text>
      <Text numberOfLines={1} style={{ fontSize: 12, lineHeight: 16, color: t.t2 }}>
        {sub}
      </Text>
    </Pressable>
  );
}

function Mapa({ nodos, perfil, luego, onda, alTocar }: { nodos: Nodo[]; perfil: Perfil; luego: ReadonlySet<NodoId>; onda: NodoId | null; alTocar: (id: NodoId) => void }) {
  const t = useTema();
  const { width } = useWindowDimensions();
  const { cuerpo, cara } = useApariencia().colorSecre;
  const W = width - 32;
  // alto que cabe entero: el nodo de arriba toca el borde y el nombre del de abajo no se sale
  const ry = 168;
  const cy = ry + 30;
  const H = cy + ry + 90;
  const cx = W / 2;
  const rx = Math.min(W / 2 - 58, 150);
  const hacia = conectandoAhora(nodos);
  // mira hacia el nodo que se está conectando
  const ids = nodos.map((n) => n.id).join("|");
  const POS = useMemo(() => posicionNodos(ids.split("|")), [ids]);
  const mirada = useMemo(() => (hacia && POS[hacia] ? { x: POS[hacia][0], y: POS[hacia][1] } : undefined), [hacia, POS]);
  return (
    <View style={{ width: W, height: H, alignSelf: "center" }}>
      <Svg width={W} height={H} style={StyleSheet.absoluteFill}>
        {nodos.map((n) => {
          const [px, py] = POS[n.id] ?? [0, 0];
          const x2 = cx + px * rx;
          const y2 = cy + py * ry;
          // de borde a borde: la línea no entra en los círculos
          const d = Math.hypot(x2 - cx, y2 - cy);
          const ux = (x2 - cx) / d;
          const uy = (y2 - cy) / d;
          // el nodo de arriba tiene su nombre debajo, en el camino de la línea: la línea para antes
          const fin = uy < -0.9 ? 84 : 32;
          return <Linea key={n.id} x1={cx + ux * 52} y1={cy + uy * 52} x2={x2 - ux * fin} y2={y2 - uy * fin} estado={n.estado} />;
        })}
      </Svg>
      <View style={{ position: "absolute", left: cx - 46, top: cy - 46, width: 92, height: 92, borderRadius: 46, backgroundColor: t.card, alignItems: "center", justifyContent: "center", shadowColor: t.modo === "claro" ? "#111112" : "#FFFFFF", shadowOpacity: t.modo === "claro" ? 0.12 : 0.1, shadowRadius: 24, shadowOffset: { width: 0, height: 0 } }}>
        <Atenta gesto={hacia ? "buscando" : "reposo"} size={66} cuerpo={cuerpo} cara={cara} mirada={mirada} interactiva alTocar={() => toque()} />
      </View>
      {nodos.map((n) => {
        const [px, py] = POS[n.id] ?? [0, 0];
        return (
          <View key={n.id} style={{ position: "absolute", left: cx + px * rx - 56, top: cy + py * ry - 28 }}>
            <NodoVista n={n} sub={subNodo(n, perfil, luego, nodos)} onda={onda === n.id} onPress={() => alTocar(n.id)} />
          </View>
        );
      })}
    </View>
  );
}

function HojaNodo({ id, perfil, nodo, alConectar, alLuego, alCerrar }: { id: NodoId | null; perfil: Perfil; nodo: Nodo | null; alConectar: () => void; alLuego: () => void; alCerrar: () => void }) {
  const t = useTema();
  const ins = useSafeAreaInsets();
  if (!id || !nodo) return null;
  const f = fichaNodo(nodo);
  const on = nodo.estado === "encendido";
  const fila = (icono: NombreIcono, titulo: string, texto: string, primera: boolean) => (
    <View style={{ flexDirection: "row", gap: 12, paddingVertical: 12, borderTopWidth: primera ? 0 : StyleSheet.hairlineWidth * 2, borderTopColor: t.sep }}>
      <Icono n={icono} size={18} color={t.t2} />
      <View style={{ flex: 1 }}>
        <Text style={{ fontSize: 15, fontWeight: "600", color: t.t1 }}>{titulo}</Text>
        <Text style={{ fontSize: 14, lineHeight: 19, color: t.t2, marginTop: 2 }}>{texto}</Text>
      </View>
    </View>
  );
  return (
    <Modal visible animationType="slide" presentationStyle="formSheet" onRequestClose={alCerrar}>
      <View style={{ flex: 1, backgroundColor: t.sheet, paddingHorizontal: 20, paddingTop: 22, paddingBottom: Math.max(ins.bottom, 16) }}>
        <View style={{ flexDirection: "row", gap: 14, alignItems: "center" }}>
          <View style={{ width: 52, height: 52, borderRadius: 26, borderWidth: on ? 0 : 1.5, borderStyle: "dashed", borderColor: t.t3, backgroundColor: on ? t.btn1 : "transparent", alignItems: "center", justifyContent: "center" }}>
            <Icono n={iconoNodo(nodo)} size={22} color={on ? t.btn1T : t.t2} />
          </View>
          <View style={{ flex: 1 }}>
            <Text accessibilityRole="header" style={{ fontSize: 22, lineHeight: 28, fontWeight: "700", color: t.t1 }}>
              {f.titulo}
            </Text>
            <Text style={{ fontSize: 13, color: t.t2 }}>{on ? (nodo.detalle ?? "Conectado") : nodo.requerido ? "Hace falta" : "Opcional"}</Text>
          </View>
        </View>
        <Text style={{ fontSize: 17, lineHeight: 23, color: t.t1, marginTop: 16 }}>{f.resumen}</Text>
        <View style={{ backgroundColor: t.btn2, borderRadius: 18, paddingHorizontal: 14, marginTop: 16 }}>
          {fila("eye", "Qué leo", f.lee, true)}
          {fila("lock", "Qué no hago sin ti", f.nunca, false)}
          {fila("portatil", "Dónde se guarda", f.guarda, false)}
        </View>
        <View style={{ flex: 1 }} />
        {on ? (
          <BotonGrande texto="Cerrar" onPress={alCerrar} />
        ) : (
          <>
            <Text style={{ fontSize: 13, lineHeight: 18, color: t.t2, textAlign: "center", marginBottom: 12 }}>{f.pie}</Text>
            <BotonGrande texto={nodo.estado === "conectando" ? "Abrir otra vez" : "Conectar"} onPress={alConectar} />
            {nodo.requerido ? null : <BotonGrande tipo="texto" texto="Luego" onPress={alLuego} />}
          </>
        )}
      </View>
    </Modal>
  );
}

/* ---------- la primera victoria ---------- */

function EstaSemana({ nombre, plazos, avisos, ahora, alEmpezar }: { nombre: string; plazos: readonly PlazoApi[]; avisos: readonly AvisoApi[]; ahora: Date; alEmpezar: () => void }) {
  const t = useTema();
  const x = extraBandeja(t);
  const ins = useSafeAreaInsets();
  const { cuerpo, cara } = useApariencia().colorSecre;
  const filas = useMemo(() => plazosSemana(plazos, ahora), [plazos, ahora]);
  const resp = useMemo(() => piden(avisos, ahora), [avisos, ahora]);
  const caja = (hijos: ReactNode) => <View style={{ backgroundColor: t.card, borderRadius: 22, borderWidth: 1, borderColor: x.borde, paddingHorizontal: 16 }}>{hijos}</View>;
  return (
    <View style={{ flex: 1 }}>
      <ScrollView contentContainerStyle={{ paddingHorizontal: 16, paddingBottom: 24 }}>
        <View style={{ alignItems: "center", marginBottom: 10 }}>
          <Atenta gesto="hecho" size={44} cuerpo={cuerpo} cara={cara} />
        </View>
        <Animated.Text entering={FadeInDown.duration(420)} accessibilityRole="header" style={{ fontSize: 34, lineHeight: 41, fontWeight: "700", color: t.t1, marginHorizontal: 4 }}>
          Esta semana
        </Animated.Text>
        <Animated.Text entering={FadeInDown.duration(420).delay(80)} style={{ fontSize: 16, lineHeight: 21, color: t.t2, marginHorizontal: 4, marginTop: 4, marginBottom: 18 }}>
          {`Hola, ${nombre}. He mirado tu correo de los últimos 30 días. Esto es lo que te toca.`}
        </Animated.Text>
        <Animated.View entering={FadeInDown.duration(420).delay(160)}>
          <Text style={{ fontSize: 13, fontWeight: "600", color: t.t2, marginLeft: 4, marginBottom: 8 }}>{`Plazos  ${filas.length}`}</Text>
          {caja(
            filas.length ? (
              filas.map((f, i) => (
                <View key={f.id} style={{ flexDirection: "row", gap: 12, paddingVertical: 12, borderTopWidth: i ? StyleSheet.hairlineWidth * 2 : 0, borderTopColor: t.sep }}>
                  <View style={{ width: 8, height: 8, borderRadius: 4, marginTop: 7, backgroundColor: f.hoy ? t.hot : "transparent", borderWidth: f.hoy ? 0 : 1.5, borderColor: t.t3 }} />
                  <View style={{ flex: 1 }}>
                    <Text style={{ fontSize: 16, lineHeight: 21, fontWeight: "500", color: t.t1 }}>{f.titulo}</Text>
                    <Text style={{ fontSize: 14, lineHeight: 19, color: t.t2 }}>{f.fecha}</Text>
                    <Text style={{ fontSize: 13, lineHeight: 18, color: t.t2 }}>{f.fuente}</Text>
                  </View>
                  <Text style={{ fontSize: 13, fontWeight: f.hoy ? "700" : "500", color: f.hoy ? t.hot : t.t2, marginTop: 2 }}>{f.cuando}</Text>
                </View>
              ))
            ) : (
              <Text style={{ fontSize: 15, color: t.t2, paddingVertical: 14 }}>Nada que cierre esta semana.</Text>
            ),
          )}
        </Animated.View>
        <Animated.View entering={FadeInDown.duration(420).delay(240)} style={{ marginTop: 20 }}>
          <Text style={{ fontSize: 13, fontWeight: "600", color: t.t2, marginLeft: 4, marginBottom: 8 }}>{`Piden respuesta  ${resp.length}`}</Text>
          {caja(
            resp.length ? (
              resp.map((r, i) => (
                <View key={r.id} style={{ flexDirection: "row", gap: 12, alignItems: "center", paddingVertical: 12, borderTopWidth: i ? StyleSheet.hairlineWidth * 2 : 0, borderTopColor: t.sep }}>
                  <View style={{ width: 30, height: 30, borderRadius: 15, backgroundColor: t.btn2, alignItems: "center", justifyContent: "center" }}>
                    <Text style={{ fontSize: 13, fontWeight: "600", color: t.t2 }}>{r.quien.charAt(0).toUpperCase()}</Text>
                  </View>
                  <View style={{ flex: 1, minWidth: 0 }}>
                    <Text style={{ fontSize: 16, lineHeight: 21, fontWeight: "500", color: t.t1 }}>{r.quien}</Text>
                    <Text numberOfLines={1} style={{ fontSize: 14, lineHeight: 19, color: t.t1 }}>
                      {r.texto}
                    </Text>
                    <Text style={{ fontSize: 13, lineHeight: 18, color: t.t2 }}>{r.desde}</Text>
                  </View>
                  <Icono n="chev" size={16} color={t.t3} />
                </View>
              ))
            ) : (
              <Text style={{ fontSize: 15, color: t.t2, paddingVertical: 14 }}>Nadie espera respuesta tuya ahora.</Text>
            ),
          )}
          <Text style={{ fontSize: 14, color: t.t2, textAlign: "center", marginTop: 14 }}>Antes de enviar una respuesta, te la enseño.</Text>
        </Animated.View>
      </ScrollView>
      <View style={{ paddingHorizontal: 16, paddingBottom: Math.max(ins.bottom, 16) }}>
        <BotonGrande texto="Empezar" onPress={alEmpezar} />
      </View>
    </View>
  );
}

/* ---------- el código de GitHub o el fallo al conectar ---------- */

function TarjetaAvisoConexion({ aviso, nodos, alCerrar }: { aviso: AvisoConexion; nodos: readonly Nodo[]; alCerrar: () => void }) {
  const t = useTema();
  const [copiado, setCopiado] = useState(false);
  const nodo = nodos.find((n) => n.id === aviso.id);
  const nombre = nodo ? nombreNodo(nodo) : aviso.id;
  if ("error" in aviso)
    return (
      <Animated.View entering={FadeIn.duration(250)} style={{ marginHorizontal: 16, marginTop: 10, padding: 14, borderRadius: 18, backgroundColor: t.card, gap: 6 }}>
        <Text style={{ fontSize: 15, fontWeight: "600", color: t.t1 }}>{`No he podido conectar ${nombre}`}</Text>
        <Text selectable style={{ fontSize: 14, lineHeight: 19, color: t.t2 }}>{aviso.error}</Text>
        <Pressable accessibilityRole="button" onPress={alCerrar} style={{ alignSelf: "flex-end", minHeight: 44, paddingHorizontal: 10, justifyContent: "center" }}>
          <Text style={{ fontSize: 15, fontWeight: "600", color: t.t1 }}>Entendido</Text>
        </Pressable>
      </Animated.View>
    );
  if (nodo && nodo.estado === "encendido") return null;
  const copiar = () =>
    Clipboard.setStringAsync(aviso.codigo)
      .then(() => setCopiado(true))
      .catch(() => {});
  const abrir = () => {
    void copiar();
    void WebBrowser.openBrowserAsync(aviso.url, { presentationStyle: WebBrowser.WebBrowserPresentationStyle.PAGE_SHEET });
  };
  return (
    <Animated.View entering={FadeIn.duration(250)} style={{ marginHorizontal: 16, marginTop: 10, padding: 14, borderRadius: 18, backgroundColor: t.card, gap: 8 }}>
      <Text style={{ fontSize: 15, fontWeight: "600", color: t.t1 }}>Tu código para GitHub</Text>
      <Text style={{ fontSize: 14, lineHeight: 19, color: t.t2 }}>GitHub te lo pedirá en la página que abro. Te lo copio al abrirla.</Text>
      <Text selectable accessibilityLabel={`Código ${aviso.codigo.split("").join(" ")}`} style={{ fontSize: 28, fontWeight: "700", letterSpacing: 2, color: t.t1, fontVariant: ["tabular-nums"], textAlign: "center", marginVertical: 4 }}>
        {aviso.codigo}
      </Text>
      <View style={{ flexDirection: "row", gap: 10 }}>
        <Pressable accessibilityRole="button" onPress={() => void copiar()} style={{ flex: 1, height: 44, borderRadius: 22, backgroundColor: t.btn2, alignItems: "center", justifyContent: "center" }}>
          <Text style={{ fontSize: 15, fontWeight: "600", color: t.t1 }}>{copiado ? "Copiado" : "Copiar"}</Text>
        </Pressable>
        <Pressable accessibilityRole="button" onPress={abrir} style={{ flex: 1, height: 44, borderRadius: 22, backgroundColor: t.btn1, alignItems: "center", justifyContent: "center" }}>
          <Text style={{ fontSize: 15, fontWeight: "600", color: t.btn1T }}>Abrir GitHub</Text>
        </Pressable>
      </View>
    </Animated.View>
  );
}

/* ---------- la pantalla ---------- */

/** Lo que hay que enseñar tras pedir una conexión: el código de GitHub o el fallo del ordenador. */
type AvisoConexion = { id: NodoId; codigo: string; url: string } | { id: NodoId; error: string };

type FuenteOnb = {
  nodos: Nodo[];
  aviso: AvisoConexion | null;
  quitarAviso: () => void;
  ponerNodo: (n: Nodo) => void;
  conectar: (id: NodoId) => void;
  guardarPerfil: (p: Perfil) => void;
  acabar: () => void;
  plazos: readonly PlazoApi[];
  avisos: readonly AvisoApi[];
  ahora: Date;
  nombreInicial: string;
};

function useFuenteOnboarding(demo: boolean): FuenteOnb & { onda: NodoId | null } {
  const cliente = useClienteReal();
  const plazosReal = usePlazos();
  const avisosReal = useAvisos();
  const [nodos, setNodos] = useState<Nodo[]>(() => (demo ? nodosDemo() : nodosIniciales()));
  const [onda, setOnda] = useState<NodoId | null>(null);
  const [aviso, setAviso] = useState<AvisoConexion | null>(null);
  const ahora = useMemo(() => new Date(), []);
  const timers = useRef<ReturnType<typeof setTimeout>[]>([]);
  useEffect(() => () => timers.current.forEach(clearTimeout), []);
  const actuales = useRef(nodos);
  const ponerNodo = useCallback((n: Nodo) => {
    const r = aplicarNodo(actuales.current, n);
    actuales.current = r.nodos;
    setNodos(r.nodos);
    if (r.encendido) {
      setOnda(r.encendido);
      Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success).catch(() => {});
    }
  }, []);
  // en real: lo que diga el ordenador y lo que vaya llegando por el SSE
  useEffect(() => {
    if (demo || !cliente) return;
    let vivo = true;
    cliente
      .onboarding()
      .then((r) => {
        if (!vivo) return;
        for (const x of r.nodos) {
          const n = leerNodo(x);
          if (n) ponerNodo(n);
        }
      })
      .catch(() => {});
    const fuera = alConexion(ponerNodo);
    return () => {
      vivo = false;
      fuera();
    };
  }, [demo, cliente, ponerNodo]);
  // si el SSE no está abierto: cada 4 s mientras haya un nodo conectándose
  const hayConectando = nodos.some((n) => n.estado === "conectando");
  useEffect(() => {
    if (demo || !cliente || !hayConectando) return;
    const id = setInterval(() => {
      cliente
        .onboarding()
        .then((r) => r.nodos.forEach((x) => (leerNodo(x) ? ponerNodo(leerNodo(x)!) : null)))
        .catch(() => {});
    }, 4000);
    return () => clearInterval(id);
  }, [demo, cliente, hayConectando, ponerNodo]);

  const conectar = useCallback(
    (id: NodoId) => {
      const actual = nodos.find((n) => n.id === id);
      if (!actual) return;
      ponerNodo({ ...actual, estado: "conectando" });
      setAviso(null);
      if (demo) {
        // en la demo el ordenador «detecta» la cuenta a los 2,4 s; Google enciende también el calendario
        timers.current.push(
          setTimeout(() => {
            ponerNodo({ ...actual, estado: "encendido", detalle: DETALLE_DEMO[id] ?? "Conectado" });
            if (id === "correo") timers.current.push(setTimeout(() => ponerNodo({ id: "calendario", estado: "encendido", detalle: DETALLE_DEMO.calendario, requerido: false }), 700));
          }, 2400),
        );
        return;
      }
      if (!cliente) return;
      cliente
        .conectarNodo(id, "secre://onboarding")
        .then((r) => {
          // GitHub: primero el código (github.com/login/device lo pide); la página la abre quien lo ha visto.
          const codigo = codigoDispositivo(r.detalle);
          if (codigo && r.url) {
            setAviso({ id, codigo, url: r.url });
            return;
          }
          if (r.url) void WebBrowser.openBrowserAsync(r.url, { presentationStyle: WebBrowser.WebBrowserPresentationStyle.PAGE_SHEET });
        })
        .catch((e: unknown) => {
          ponerNodo({ ...actual, estado: "error" });
          setAviso({ id, error: textoFalloConexion(e) });
        });
    },
    [nodos, demo, cliente, ponerNodo],
  );
  const guardarPerfil = useCallback(
    (p: Perfil) => {
      if (!demo) {
        cliente?.guardarPerfil(p).catch(() => {});
        return;
      }
      // el ordenador vuelve a decidir qué recomienda con el perfil nuevo; en la demo, lo hace ella
      for (const n of nodosDemo(p)) {
        const antes = actuales.current.find((x) => x.id === n.id);
        if (n.modulo && antes) ponerNodo({ ...antes, recomendado: n.recomendado });
      }
    },
    [demo, cliente, ponerNodo],
  );
  const acabar = useCallback(() => {
    AsyncStorage.setItem(CLAVE_ONBOARDING, "1").catch(() => {});
    if (!demo) cliente?.finOnboarding().catch(() => {});
  }, [demo, cliente]);
  const demoPlazos = useMemo(() => plazosDemo(ahora), [ahora]);
  const demoAvisos = useMemo(() => avisosDemo(ahora), [ahora]);
  const quitarAviso = useCallback(() => setAviso(null), []);
  return {
    nodos,
    aviso,
    quitarAviso,
    onda,
    ponerNodo,
    conectar,
    guardarPerfil,
    acabar,
    plazos: demo ? demoPlazos : (plazosReal.datos ?? []),
    avisos: demo ? demoAvisos : (avisosReal.datos ?? []),
    ahora,
    nombreInicial: demo ? "Marta" : nombreDelIphone(),
  };
}

export function OnboardingPantalla() {
  const t = useTema();
  const ins = useSafeAreaInsets();
  const nav = useNav();
  const { demo } = useModo();
  const f = useFuenteOnboarding(demo);
  const [paso, setPaso] = useState(1);
  const [dir, setDir] = useState<1 | -1>(1);
  const [perfil, setPerfil] = useState<Perfil>(() => ({ nombre: f.nombreInicial || undefined }));
  const [luego, setLuego] = useState<ReadonlySet<NodoId>>(new Set());
  const [hoja, setHoja] = useState<NodoId | null>(null);
  const puede = puedeSeguir(paso, perfil, f.nodos);
  const ir = (n: number) => {
    setDir(n > paso ? 1 : -1);
    f.guardarPerfil(perfil);
    setPaso(n);
  };
  const cerrar = () => {
    f.acabar();
    if (nav.canGoBack()) nav.goBack();
  };
  const conectando = f.nodos.find((n) => n.estado === "conectando") ?? null;
  const github = f.nodos.find((n) => n.id === "github")!;

  const cuerpo = (() => {
    if (paso === 1)
      return (
        <View style={{ paddingHorizontal: 20, marginTop: 24 }}>
          <TextInput
            value={perfil.nombre ?? ""}
            onChangeText={(v) => setPerfil((p) => ({ ...p, nombre: v }))}
            autoFocus
            autoCapitalize="words"
            autoComplete="given-name"
            returnKeyType="next"
            onSubmitEditing={() => puede && ir(2)}
            placeholder="Tu nombre"
            placeholderTextColor={t.t3}
            accessibilityLabel="Cómo te llamo"
            style={{ height: 56, borderRadius: 18, backgroundColor: t.card, paddingHorizontal: 16, fontSize: 20, color: t.t1 }}
          />
          {f.nombreInicial ? <Text style={{ fontSize: 13, color: t.t2, marginTop: 10, marginLeft: 4 }}>Lo he sacado del nombre de tu iPhone.</Text> : null}
        </View>
      );
    if (paso === 2)
      return (
        <View style={{ paddingHorizontal: 16, marginTop: 24, gap: 10 }}>
          {OPCIONES_DEDICACION.map((o) => (
            <Opcion key={o.id} titulo={o.titulo} sub={o.sub} on={perfil.dedicacion === o.id} onPress={() => setPerfil((p) => ({ ...p, dedicacion: o.id }))} />
          ))}
          {perfil.dedicacion === "estudio" || perfil.dedicacion === "las_dos" ? (
            <Animated.View entering={FadeInDown.duration(320)}>
              <Text style={{ fontSize: 13, lineHeight: 18, color: t.t2, marginTop: 8, marginLeft: 4 }}>
                En el siguiente paso te marco qué conectar para estudiar, según lo que tenga instalado tu ordenador.
              </Text>
            </Animated.View>
          ) : null}
        </View>
      );
    if (paso === 3)
      return (
        <View style={{ marginTop: 6 }}>
          <Mapa nodos={f.nodos} perfil={perfil} luego={luego} onda={f.onda} alTocar={setHoja} />
          {f.aviso ? <TarjetaAvisoConexion aviso={f.aviso} nodos={f.nodos} alCerrar={f.quitarAviso} /> : null}
          {conectando ? (
            <Animated.View entering={FadeIn.duration(250)} exiting={FadeOut.duration(200)} style={{ marginHorizontal: 16, flexDirection: "row", alignItems: "center", gap: 10, paddingVertical: 10, paddingLeft: 14, paddingRight: 6, borderRadius: 18, backgroundColor: t.card }}>
              <ActivityIndicator color={t.t2} />
              <Text style={{ flex: 1, fontSize: 14, lineHeight: 19, color: t.t2 }}>{esperaTexto(conectando)}</Text>
              <Pressable accessibilityRole="button" onPress={() => f.conectar(conectando.id)} style={{ minHeight: 44, paddingHorizontal: 10, justifyContent: "center" }}>
                <Text style={{ fontSize: 15, fontWeight: "600", color: t.t1 }}>Abrir otra vez</Text>
              </Pressable>
            </Animated.View>
          ) : null}
        </View>
      );
    if (paso === 4)
      return (
        <View style={{ paddingHorizontal: 16, marginTop: 24, gap: 10 }}>
          {OPCIONES_PRIMERO.map((o) => (
            <Opcion key={o.id} titulo={o.titulo} sub={o.sub} on={perfil.primero === o.id} onPress={() => setPerfil((p) => ({ ...p, primero: o.id }))} />
          ))}
        </View>
      );
    return (
      <View style={{ paddingHorizontal: 16, marginTop: 24, gap: 10 }}>
        <Opcion titulo="Sí" sub="Preparo un issue en GitHub con los detalles. Te lo enseño antes de abrirlo." on={perfil.tecnico === true} onPress={() => setPerfil((p) => ({ ...p, tecnico: true }))} />
        <Opcion titulo="No" sub="Te lo explico sin jerga y me ocupo yo de avisar." on={perfil.tecnico === false} onPress={() => setPerfil((p) => ({ ...p, tecnico: false }))} />
        {perfil.tecnico && github.estado !== "encendido" ? (
          <Animated.View entering={FadeInDown.duration(320)} style={{ flexDirection: "row", alignItems: "center", gap: 12, padding: 14, borderRadius: 20, backgroundColor: t.card, marginTop: 6 }}>
            <Icono n="github" size={20} color={t.t2} />
            <View style={{ flex: 1 }}>
              <Text style={{ fontSize: 15, fontWeight: "600", color: t.t1 }}>Para abrir issues necesito GitHub</Text>
              <Text style={{ fontSize: 13, color: t.t2, marginTop: 2 }}>{github.estado === "conectando" ? "Esperando a que aceptes en GitHub…" : github.estado === "error" ? "No ha ido. Mira abajo por qué." : luego.has("github") ? "Lo dejaste para luego." : "Aún no está conectado."}</Text>
            </View>
            <Pressable accessibilityRole="button" onPress={() => f.conectar("github")} style={{ height: 36, paddingHorizontal: 14, borderRadius: 18, backgroundColor: t.btn1, justifyContent: "center" }}>
              <Text style={{ fontSize: 15, fontWeight: "600", color: t.btn1T }}>Conectar</Text>
            </Pressable>
          </Animated.View>
        ) : null}
        {perfil.tecnico && f.aviso?.id === "github" ? <TarjetaAvisoConexion aviso={f.aviso} nodos={f.nodos} alCerrar={f.quitarAviso} /> : null}
      </View>
    );
  })();

  if (paso > PASOS)
    return (
      <View style={{ flex: 1, backgroundColor: t.bg, paddingTop: ins.top + 12 }}>
        <EstaSemana nombre={perfil.nombre?.trim() || "hola"} plazos={f.plazos} avisos={f.avisos} ahora={f.ahora} alEmpezar={cerrar} />
      </View>
    );

  return (
    <View style={{ flex: 1, backgroundColor: t.bg, paddingTop: ins.top + 8 }}>
      <View style={{ height: 44, flexDirection: "row", alignItems: "center", justifyContent: "center", paddingHorizontal: 16, marginBottom: 10 }}>
        {paso > 1 ? (
          <Pressable accessibilityRole="button" accessibilityLabel="Atrás" onPress={() => ir(paso - 1)} style={{ position: "absolute", left: 16, width: 44, height: 44, borderRadius: 22, backgroundColor: t.btn2, alignItems: "center", justifyContent: "center" }}>
            <Icono n="back" size={22} color={t.t1} />
          </Pressable>
        ) : null}
        <Puntos paso={paso} />
        {paso === PASOS ? (
          <Pressable accessibilityRole="button" onPress={() => ir(PASOS + 1)} style={{ position: "absolute", right: 16, height: 44, justifyContent: "center" }}>
            <Text style={{ fontSize: 15, color: t.t2 }}>Saltar</Text>
          </Pressable>
        ) : null}
      </View>
      <ScrollView keyboardShouldPersistTaps="handled" contentContainerStyle={{ paddingBottom: 16 }} scrollEnabled={paso !== 3}>
        <Animated.View key={paso} entering={FadeInDown.duration(380).withInitialValues({ transform: [{ translateY: dir * 18 }] })}>
          <Cabeza paso={paso} nombre={perfil.nombre} />
          {cuerpo}
        </Animated.View>
      </ScrollView>
      <View style={{ paddingHorizontal: 16, paddingBottom: Math.max(ins.bottom, 16), gap: 10 }}>
        {paso === 3 ? <Text style={{ fontSize: 14, color: t.t2, textAlign: "center" }}>{pieMapa(f.nodos)}</Text> : null}
        <BotonGrande texto="Seguir" activo={puede} onPress={() => ir(paso + 1)} />
      </View>
      <HojaNodo
        id={hoja}
        perfil={perfil}
        nodo={f.nodos.find((n) => n.id === hoja) ?? null}
        alCerrar={() => setHoja(null)}
        alLuego={() => {
          if (hoja) setLuego((s) => new Set(s).add(hoja));
          setHoja(null);
        }}
        alConectar={() => {
          if (hoja) {
            setLuego((s) => {
              const n = new Set(s);
              n.delete(hoja);
              return n;
            });
            f.conectar(hoja);
          }
          setHoja(null);
        }}
      />
    </View>
  );
}
