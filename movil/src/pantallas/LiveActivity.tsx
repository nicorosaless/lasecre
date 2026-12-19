import { LinearGradient } from "expo-linear-gradient";
import { useRoute, type RouteProp } from "@react-navigation/native";
import { useEffect, useState } from "react";
import Svg, { Circle } from "react-native-svg";
import { Pressable, Text, View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import { BotonCirculo } from "../cromo/Cabecera";
import { dia, NOMBRE, NOMBRE_TITULO } from "../datos/demo";
import { useDemo } from "../estado/demo";
import { nombreSitio } from "../datos/navegador";
import { useAccionesNavegador, useEstadoNavegador } from "../estado/navegador";
import type { Tarea } from "../datos/navegador";
import { useNav, type Rutas } from "../navegacion";
import { SecreFija } from "../ui/Secre";
import { useTema } from "../tema/apariencia";
import { Cara, Cristal, F } from "../ui/base";
import { Icono } from "../ui/Icono";

/**
 * Vista previa de la pantalla bloqueada con la Live Activity (X-03).
 * La de verdad necesita un target de WidgetKit; aquí solo se dibuja. Sigue el modo (A-01),
 * mide 152 pt y solo cambia la cuenta atrás.
 */
export function LiveActivityPantalla() {
  const t = useTema();
  const ins = useSafeAreaInsets();
  const { lab12Declarada, setLab12Declarada } = useDemo();
  const [queda, setQueda] = useState(5 * 3600 + 12 * 60 + 40);
  const [gracias, setGracias] = useState(false);
  const [isla, setIsla] = useState<"compacta" | "abierta">("compacta");
  const navEstado = useRoute<RouteProp<Rutas, "LiveActivity">>().params?.navegador;
  useEffect(() => {
    const iv = setInterval(() => setQueda((q) => Math.max(0, q - 1)), 1000);
    return () => clearInterval(iv);
  }, []);

  const h = Math.floor(queda / 3600);
  const m = Math.floor((queda % 3600) / 60);
  const s = queda % 60;
  const cuenta = `${h}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
  const titulo = lab12Declarada ? "Declarada · CAP-GIA · Lab 12" : "CAP-GIA · Lab 12";

  return (
    <View style={{ flex: 1 }}>
      <LinearGradient colors={t.lockBg} start={{ x: 0.2, y: 0 }} end={{ x: 0.5, y: 0.75 }} style={{ position: "absolute", inset: 0 }} />

      {/* isla dinámica: compacta o abierta al tocarla */}
      <Pressable
        accessibilityRole="button"
        accessibilityLabel="Live Activity: CAP-GIA, Lab 12"
        hitSlop={{ bottom: 24, left: 8, right: 8 }}
        onPress={() => {
          setIsla((v) => (v === "compacta" ? "abierta" : "compacta"));
        }}
        style={{
          position: "absolute",
          // Expo Go no deja esconder la barra de estado: la isla simulada va justo debajo.
          top: ins.top + 4,
          alignSelf: "center",
          width: isla === "abierta" ? 370 : 200,
          height: isla === "abierta" ? 150 : 36,
          borderRadius: isla === "abierta" ? 44 : 20,
          backgroundColor: "#000000",
          zIndex: 40,
          paddingHorizontal: isla === "abierta" ? 20 : 10,
          paddingVertical: isla === "abierta" ? 18 : 0,
          justifyContent: isla === "abierta" ? "flex-start" : "center",
        }}
      >
        {navEstado ? (
          <IslaNavegador estado={navEstado} abierta={isla === "abierta"} />
        ) : isla === "compacta" ? (
          <View style={{ flexDirection: "row", alignItems: "center", justifyContent: "space-between" }}>
            <Cara size={22} />
            <Text style={{ color: "#FFFFFF", fontWeight: "600", fontSize: 14, fontVariant: ["tabular-nums"] }}>{h} h</Text>
          </View>
        ) : (
          <View>
            <View style={{ flexDirection: "row", gap: 10, alignItems: "center" }}>
              <Cara size={30} />
              <View style={{ flex: 1 }}>
                <Text style={{ color: "#FFFFFF", fontWeight: "600", fontSize: 15, lineHeight: 20 }}>{titulo}</Text>
                <Text style={{ color: t.islandT2, fontSize: 13, lineHeight: 18 }}>{`Hoy, ${dia(0)}, a las 23:59`}</Text>
              </View>
              <Text style={{ color: "#FFFFFF", fontWeight: "600", fontSize: 20, fontVariant: ["tabular-nums"] }}>{cuenta}</Text>
            </View>
            <View style={{ flexDirection: "row", gap: 5, alignItems: "center", marginTop: 14 }}>
              <Icono n="seal" size={16} color={t.islandT2} />
              <Text style={{ color: t.islandT2, fontSize: 13, lineHeight: 18 }}>Fuente: Campus virtual</Text>
            </View>
          </View>
        )}
      </Pressable>

      <View style={{ position: "absolute", top: ins.top + 56, left: 0, right: 0, alignItems: "center" }}>
        <Text style={{ fontSize: 20, lineHeight: 25, fontWeight: "600", color: t.t1 }}>{dia(0).replace(" ", ", ")}</Text>
        <Text style={[F.redonda, { fontSize: 96, lineHeight: 100, fontWeight: "600", color: t.t1, letterSpacing: -2, marginTop: 2 }]}>18:47</Text>
        <Cristal radio={999} style={{ marginTop: 12 }}>
          <View style={{ flexDirection: "row", gap: 6, alignItems: "center", paddingVertical: 5, paddingHorizontal: 11 }}>
            <Icono n="moon" size={16} color={t.t1} />
            <Text style={[F.nota, { color: t.t1 }]}>No molestar</Text>
          </View>
        </Cristal>
      </View>

      {navEstado ? (
        <TarjetaLiveNavegador estado={navEstado} abajo={ins.bottom + 86} />
      ) : (
      <View style={{ position: "absolute", left: 12, right: 12, bottom: ins.bottom + 86 }}>
        <Cristal radio={24}>
          <View accessibilityLabel="Live Activity" style={{ paddingVertical: 14, paddingHorizontal: 16, height: 152 }}>
            <View style={{ flexDirection: "row", alignItems: "center", gap: 6 }}>
              <Cara size={20} />
              <Text style={[F.nota, { color: t.t2, fontWeight: "500" }]}>{NOMBRE_TITULO}</Text>
              <View style={{ marginLeft: "auto", flexDirection: "row", gap: 4, alignItems: "center" }}>
                <Icono n="seal" size={16} color={t.t2} />
                <Text style={[F.nota, { color: t.t2, fontWeight: "500" }]}>Fuente: Campus virtual</Text>
              </View>
            </View>
            <View style={{ flexDirection: "row", alignItems: "baseline", justifyContent: "space-between", gap: 10, marginTop: 4 }}>
              <Text numberOfLines={1} style={{ fontSize: 17, lineHeight: 22, fontWeight: "600", color: t.t1, flexShrink: 1 }}>
                {titulo}
              </Text>
              <Text accessibilityLabel="Tiempo que queda" style={[F.redonda, { fontSize: 22, lineHeight: 28, fontWeight: "600", color: t.t1, fontVariant: ["tabular-nums"] }]}>
                {cuenta}
              </Text>
            </View>
            <Text style={[F.nota, { color: t.t2 }]}>{`Hoy, ${dia(0)}, a las 23:59`}</Text>
            <View style={{ flexDirection: "row", gap: 8, marginTop: 10, alignItems: "center" }}>
              <Pressable
                accessibilityRole="button"
                onPress={() => setLab12Declarada(!lab12Declarada)}
                style={({ pressed }) => ({
                  flex: 1,
                  minHeight: 44,
                  borderRadius: 22,
                  alignItems: "center",
                  justifyContent: "center",
                  backgroundColor: lab12Declarada ? t.btn2 : t.btn1,
                  opacity: pressed ? 0.85 : 1,
                })}
              >
                <Text style={{ fontSize: 15, fontWeight: "600", color: lab12Declarada ? t.t1 : t.btn1T }}>
                  {lab12Declarada ? "Declarada · espero al campus" : "Ya la entregué"}
                </Text>
              </Pressable>
              {gracias ? (
                <View style={{ flexDirection: "row", gap: 6, alignItems: "center", paddingHorizontal: 8 }}>
                  <Icono n="ok" size={16} trazo={2.2} color={t.t2} />
                  <Text style={{ fontSize: 14, color: t.t2 }}>Gracias</Text>
                </View>
              ) : (
                (["up2", "down2"] as const).map((n) => (
                  <Pressable
                    key={n}
                    accessibilityRole="button"
                    accessibilityLabel={n === "up2" ? "El aviso me ha servido" : "El aviso no me ha servido"}
                    onPress={() => {
                      setGracias(true);
                      setTimeout(() => setGracias(false), 2000);
                    }}
                    style={{ width: 44, height: 44, borderRadius: 22, backgroundColor: t.btn2, alignItems: "center", justifyContent: "center" }}
                  >
                    <Icono n={n} size={20} color={t.t1} />
                  </Pressable>
                ))
              )}
            </View>
          </View>
        </Cristal>
      </View>
      )}

      <View style={{ position: "absolute", bottom: ins.bottom + 10, left: 46, right: 46, flexDirection: "row", justifyContent: "space-between" }}>
        {(["flash", "cam"] as const).map((n) => (
          <Cristal key={n} radio={25}>
            <View style={{ width: 50, height: 50, alignItems: "center", justifyContent: "center" }}>
              <Icono n={n} size={20} color={t.t1} />
            </View>
          </Cristal>
        ))}
      </View>
      {isla === "compacta" ? <CabeceraSinVelo /> : null}
    </View>
  );
}

/* ---------- Live Activity del navegador (§4.6): texto genérico, nunca la frase del paso ---------- */

type EstadoLive = "trabajando" | "esperandote" | "hecha";
const POSE_LIVE = { trabajando: "trabajando", esperandote: "esperandote", hecha: "hecho" } as const;

function textoLive(estado: EstadoLive, en: string): string {
  return estado === "trabajando" ? `Trabajando ${en}` : estado === "esperandote" ? `Te necesito ${en}` : `Hecho ${en}`;
}

/** Anillo de progreso alrededor del botón de parar. Fijo: la Live Activity no anima. */
function AnilloParar({ size, onPress }: { size: number; onPress: () => void }) {
  const t = useTema();
  const r = size / 2 - 2;
  const c = 2 * Math.PI * r;
  return (
    <Pressable accessibilityRole="button" accessibilityLabel="Parar la tarea" onPress={onPress} hitSlop={(44 - size) / 2 > 0 ? (44 - size) / 2 : 0}>
      <View style={{ width: size, height: size, alignItems: "center", justifyContent: "center" }}>
        <Svg width={size} height={size} style={{ position: "absolute", transform: [{ rotate: "-90deg" }] }}>
          <Circle cx={size / 2} cy={size / 2} r={r} stroke={t.islandT2} strokeOpacity={0.3} strokeWidth={3} fill="none" />
          <Circle cx={size / 2} cy={size / 2} r={r} stroke={t.btn1} strokeWidth={3} fill="none" strokeLinecap="round" strokeDasharray={c} strokeDashoffset={c * 0.35} />
        </Svg>
        <View style={{ width: size - 12, height: size - 12, borderRadius: (size - 12) / 2, backgroundColor: t.btn1, alignItems: "center", justifyContent: "center" }}>
          <Icono n="stop" size={size > 30 ? 16 : 12} color={t.btn1T} />
        </View>
      </View>
    </Pressable>
  );
}

/** La tarea de la Live Activity: la viva o, si no hay, la última que no espera turno. */
function useTareaLive(): Tarea | null {
  const { tareas, tareaViva } = useEstadoNavegador();
  return tareaViva ?? tareas.find((t) => t.estado !== "en_cola") ?? null;
}

function IslaNavegador({ estado, abierta }: { estado: EstadoLive; abierta: boolean }) {
  const t = useTema();
  const { en } = nombreSitio(useTareaLive()?.sitio ?? "");
  const derecha =
    estado === "trabajando" ? <AnilloParar size={abierta ? 40 : 26} onPress={() => {}} /> : estado === "hecha" ? <Icono n="ok" size={20} trazo={2.2} color="#FFFFFF" /> : <Icono n="hand" size={18} color="#FFFFFF" />;
  if (!abierta)
    return (
      <View style={{ flexDirection: "row", alignItems: "center", justifyContent: "space-between" }}>
        <SecreFija pose={POSE_LIVE[estado]} size={24} />
        {derecha}
      </View>
    );
  return (
    <View style={{ flexDirection: "row", gap: 10, alignItems: "center" }}>
      <SecreFija pose={POSE_LIVE[estado]} size={40} />
      <View style={{ flex: 1 }}>
        <Text style={{ color: "#FFFFFF", fontWeight: "600", fontSize: 15, lineHeight: 20 }}>{NOMBRE_TITULO}</Text>
        <Text style={{ color: t.islandT2, fontSize: 13, lineHeight: 18 }}>{textoLive(estado, en)}</Text>
      </View>
      {derecha}
    </View>
  );
}

function TarjetaLiveNavegador({ estado, abajo }: { estado: EstadoLive; abajo: number }) {
  const t = useTema();
  const acc = useAccionesNavegador();
  const tarea = useTareaLive();
  const nav = useNav();
  const { en } = nombreSitio(tarea?.sitio ?? "");
  const [cerrada, setCerrada] = useState(false);
  const [parada, setParada] = useState(false);
  /* hecha: el check unos segundos y se cierra */
  useEffect(() => {
    if (estado !== "hecha") return;
    const tm = setTimeout(() => setCerrada(true), 4000);
    return () => clearTimeout(tm);
  }, [estado]);
  if (cerrada) return null;
  return (
    <View style={{ position: "absolute", left: 12, right: 12, bottom: abajo }}>
      <Cristal radio={24}>
        <View accessible={estado === "hecha"} accessibilityLabel={`Live Activity: ${NOMBRE}, ${parada ? "has parado la tarea" : textoLive(estado, en)}`} style={{ flexDirection: "row", alignItems: "center", gap: 12, padding: 14 }}>
          <View style={{ width: 52, height: 52, borderRadius: 26, backgroundColor: t.faceBg, overflow: "hidden" }}>
            <SecreFija pose={parada ? "reposo" : POSE_LIVE[estado]} size={52} />
          </View>
          <View style={{ flex: 1 }}>
            <Text style={[F.nota, { color: t.t2, fontWeight: "500" }]}>{NOMBRE_TITULO}</Text>
            <View style={{ flexDirection: "row", alignItems: "center", gap: 6 }}>
              {estado === "hecha" ? <Icono n="ok" size={18} trazo={2.2} color={t.acc} /> : null}
              <Text numberOfLines={1} style={{ fontSize: 17, lineHeight: 22, fontWeight: "600", color: t.t1, flexShrink: 1 }}>
                {parada ? "Has parado la tarea" : textoLive(estado, en)}
              </Text>
            </View>
          </View>
          {estado === "trabajando" && !parada ? <AnilloParar
              size={44}
              onPress={() => {
                if (tarea) acc.parar(tarea.id);
                setParada(true);
              }}
            /> : null}
          {estado === "esperandote" ? (
            <Pressable
              accessibilityRole="button"
              onPress={() => nav.navigate("Principal")}
              style={({ pressed }) => ({ minHeight: 40, paddingHorizontal: 18, borderRadius: 20, backgroundColor: t.btn1, justifyContent: "center", opacity: pressed ? 0.85 : 1 })}
            >
              <Text style={{ color: t.btn1T, fontWeight: "600", fontSize: 15 }}>Abrir</Text>
            </Pressable>
          ) : null}
        </View>
      </Cristal>
    </View>
  );
}

/** Solo el «‹»: la pantalla bloqueada no lleva velo. */
function CabeceraSinVelo() {
  const ins = useSafeAreaInsets();
  const nav = useNav();
  return (
    <View style={{ position: "absolute", top: ins.top + 8, left: 16, zIndex: 50 }}>
      <BotonCirculo n="back" label="Volver" onPress={() => nav.goBack()} />
    </View>
  );
}
