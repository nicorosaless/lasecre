import type { ReactNode } from "react";
import { ActivityIndicator, Modal, ScrollView, useWindowDimensions, View } from "react-native";
import Animated, { FadeIn } from "react-native-reanimated";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import { useApariencia, useTema } from "../../tema/apariencia";
import { Atenta, type GestoAtenta } from "../../ui/Atenta";
import { Pulsable, Tx } from "../../ui/base";
import { Fondo } from "../../ui/fondo";
import { Icono } from "../../ui/Icono";

/** Con la letra muy grande, los botones de las filas bajan debajo del texto. */
export function useLetraGrande(): boolean {
  return useWindowDimensions().fontScale > 1.35;
}

function BotonRedondo({ icono, label, onPress }: { icono: "back" | "close"; label: string; onPress: () => void }) {
  const t = useTema();
  return (
    <Pulsable label={label} onPress={onPress} radio={22} style={{ width: 44, height: 44, borderRadius: 22, backgroundColor: t.btn2, alignItems: "center", justifyContent: "center" }}>
      <Icono n={icono} size={icono === "back" ? 22 : 20} color={t.t1} />
    </Pulsable>
  );
}

/** Una pantalla del onboarding: la cara, el título, lo que toque y el pie fijo. */
export function Pagina({
  gesto,
  titulo,
  texto,
  children,
  pie,
  alVolver,
  alCerrar,
}: {
  gesto: GestoAtenta;
  titulo: string;
  texto?: string;
  children?: ReactNode;
  pie?: ReactNode;
  alVolver?: () => void;
  /** solo en la demo: en real no se sale sin acabar */
  alCerrar?: () => void;
}) {
  const t = useTema();
  const ins = useSafeAreaInsets();
  const { cuerpo, cara } = useApariencia().colorSecre;
  return (
    <View style={{ flex: 1, backgroundColor: t.bg }}>
      <Fondo />
      <View style={{ paddingTop: ins.top + 4, paddingHorizontal: 16, minHeight: ins.top + 48, flexDirection: "row", justifyContent: "space-between" }}>
        {alVolver ? <BotonRedondo icono="back" label="Volver al modelo" onPress={alVolver} /> : <View />}
        {alCerrar ? <BotonRedondo icono="close" label="Cerrar la demo" onPress={alCerrar} /> : null}
      </View>
      <ScrollView showsVerticalScrollIndicator={false} contentContainerStyle={{ paddingHorizontal: 16, paddingBottom: 24 }}>
        <View style={{ alignItems: "center", marginBottom: 20 }}>
          <Atenta gesto={gesto} size={72} cuerpo={cuerpo} cara={cara} />
          <Tx accessibilityRole="header" style={{ fontSize: 28, lineHeight: 34, fontWeight: "600", textAlign: "center", marginTop: 12 }}>
            {titulo}
          </Tx>
          {texto ? (
            <Tx c="t2" style={{ textAlign: "center", marginTop: 6, maxWidth: 330 }}>
              {texto}
            </Tx>
          ) : null}
        </View>
        <Animated.View entering={FadeIn.duration(240)}>{children}</Animated.View>
      </ScrollView>
      {pie ? <View style={{ paddingHorizontal: 16, paddingTop: 10, paddingBottom: Math.max(ins.bottom, 16), gap: 10 }}>{pie}</View> : null}
    </View>
  );
}

/** Una hoja que sube desde abajo. Mientras `ocupada`, no se cierra. */
export function Hoja({ titulo, ocupada = false, alCerrar, children }: { titulo: string; ocupada?: boolean; alCerrar: () => void; children: ReactNode }) {
  const t = useTema();
  const ins = useSafeAreaInsets();
  return (
    <Modal visible animationType="slide" presentationStyle="pageSheet" allowSwipeDismissal={!ocupada} onRequestClose={ocupada ? undefined : alCerrar}>
      <View style={{ flex: 1, backgroundColor: t.sheet }}>
        <ScrollView keyboardShouldPersistTaps="handled" automaticallyAdjustKeyboardInsets contentContainerStyle={{ padding: 16, paddingBottom: Math.max(ins.bottom, 16) + 16, gap: 16 }}>
          <View style={{ flexDirection: "row", alignItems: "center", gap: 12 }}>
            <Tx accessibilityRole="header" style={{ flex: 1, fontSize: 22, lineHeight: 28, fontWeight: "600" }}>
              {titulo}
            </Tx>
            {ocupada ? null : <BotonRedondo icono="close" label="Cerrar" onPress={alCerrar} />}
          </View>
          {children}
        </ScrollView>
      </View>
    </Modal>
  );
}

/** Lo que está pasando o lo que ha fallado, en una línea. */
export function Linea({ tipo, children }: { tipo: "espera" | "error"; children: string }) {
  const t = useTema();
  return (
    <View accessible accessibilityLiveRegion="polite" style={{ flexDirection: "row", gap: 8, alignItems: "flex-start" }}>
      {tipo === "espera" ? <ActivityIndicator size="small" color={t.t2} /> : <Icono n="alert" size={18} color={t.hot} />}
      <Tx v="apoyo" c={tipo === "espera" ? "t2" : "hot"} style={{ flex: 1 }}>
        {children}
      </Tx>
    </View>
  );
}
