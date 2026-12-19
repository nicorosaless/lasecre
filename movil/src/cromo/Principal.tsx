import { useTelefono } from "../estado/telefono";
import { memo, useEffect, useRef, type ReactNode } from "react";
import { Pressable, StyleSheet, Text, TextInput, View } from "react-native";
import { GestureDetector, usePanGesture } from "react-native-gesture-handler";
import Animated, { Easing, interpolate, useAnimatedStyle, useSharedValue, withSpring, withTiming } from "react-native-reanimated";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { scheduleOnRN } from "react-native-worklets";

import { BANDEJA, dia, NOMBRE_TITULO } from "../datos/demo";
import { capacidadesUI, conexionesPorArreglar } from "../estado/capacidades";
import { PESTANAS, useDemo, type Pestana } from "../estado/demo";
import { useModo } from "../estado/modo";
import { useAccionesPestana, usePestana } from "../estado/pestana";
import AsyncStorage from "@react-native-async-storage/async-storage";

import { CLAVE_ONBOARDING, ensenarQuiz } from "../estado/onboarding";
import { useAvisos, useClienteReal, useConexiones } from "../estado/real";
import { useNav } from "../navegacion";
import { ChatPantalla, useEstadoChatCabecera, useTecladoVisible } from "../pantallas/Chat";
import { BandejaPantalla, useTemaBandeja } from "../pantallas/Bandeja";
import { EspaciosPantalla } from "../pantallas/Espacios";
import { IdeasPantalla } from "../pantallas/Ideas";
import { PlazosPantalla } from "../pantallas/Plazos";
import { TemaLocal, useTema, useTemaPantalla } from "../tema/apariencia";
import { CROMO, MUELLE, SOMBRA, T } from "../tema/tokens";
import { Cristal, F, Pulsable } from "../ui/base";
import { Fondo } from "../ui/fondo";
import { arrastreCajon, cajonQuedaAbierto } from "../ui/geometria";
import { Icono, type NombreIcono } from "../ui/Icono";
import { AvisosSecre } from "./AvisosSecre";
import { Cabecera } from "./Cabecera";
import { Pestanas } from "./Pestanas";

const NAV = Easing.bezier(0.32, 0.72, 0, 1);
const DESPLAZA = 318;

const ITEMS_PESTANA: [NombreIcono, Pestana, string][] = [
  ["chat", "chat", "Chat"],
  ["tray", "bandeja", "Bandeja"],
  ["check", "plazos", "Plazos"],
  ["bulb", "ideas", "Ideas"],
  ["conn", "espacios", "Espacios"],
];

function ItemCajon({
  icono,
  children,
  actual,
  onPress,
  derecha,
}: {
  icono?: NombreIcono;
  children: ReactNode;
  actual?: boolean;
  onPress: () => void;
  derecha?: ReactNode;
}) {
  const t = useTema();
  return (
    <Pulsable
      onPress={onPress}
      radio={22}
      selected={actual}
      style={{
        flexDirection: "row",
        gap: 14,
        alignItems: "center",
        minHeight: 44,
        paddingHorizontal: 12,
        borderRadius: 22,
        width: 276,
        backgroundColor: actual ? t.btn2 : "transparent",
      }}
    >
      {icono ? <Icono n={icono} size={24} color={t.t1} /> : null}
      <View style={{ flex: 1 }}>{children}</View>
      {derecha}
    </Pulsable>
  );
}

function Cajon() {
  const t = useTema();
  const ins = useSafeAreaInsets();
  const nav = useNav();
  const { pestana } = usePestana();
  const { setPestana, setCajon } = useAccionesPestana();
  const { demo } = useModo();
  const cap = capacidadesUI(demo);
  const conexiones = useConexiones().datos;
  // Conexiones y Avisos viven en Configuración: el engranaje lleva un punto si alguna conexión te necesita.
  const porArreglar = demo ? 1 : (conexionesPorArreglar(conexiones) ?? 0);
  const ir = (p: Pestana) => {
    setPestana(p);
    setCajon(false);
  };
  /* primero se cierra el cajón y después se empuja la pantalla: nunca las dos animaciones a la vez */
  const empujar = (r: "Configuracion") => {
    setCajon(false);
    setTimeout(() => nav.navigate(r), T.navegar);
  };
  const sec = (s: string) => <Text style={[F.nota, { fontWeight: "500", color: t.t2, marginTop: 10, marginBottom: 2, marginHorizontal: 8 }]}>{s}</Text>;
  const hr = <View style={{ height: StyleSheet.hairlineWidth * 2, backgroundColor: t.sep, marginVertical: 8, marginHorizontal: 8, width: 262 }} />;
  return (
    <View accessibilityLabel="Menú" style={[StyleSheet.absoluteFill, { backgroundColor: t.bg, paddingTop: ins.top + 8, paddingLeft: 18 }]}>
      <Text style={[F.titulo, { color: t.t1, marginTop: 6, marginBottom: 12, marginHorizontal: 8 }]}>{NOMBRE_TITULO}</Text>
      {sec("Pestañas")}
      {ITEMS_PESTANA.filter(([, p]) => cap.pestanas.includes(p)).map(([ic, p, l]) => (
        <ItemCajon key={p} icono={ic} actual={pestana === p} onPress={() => ir(p)}>
          <Text style={[F.cuerpo, { color: t.t1 }]}>{l}</Text>
        </ItemCajon>
      ))}
      {cap.chatsParalelos ? (
        <>
      {hr}
      {sec("Chats paralelos")}
      <ItemCajon
        onPress={() => ir("chat")}
        derecha={<View accessibilityLabel="Con novedades" style={{ width: 8, height: 8, borderRadius: 4, backgroundColor: t.btn1 }} />}
      >
        <Text style={[F.cuerpo, { color: t.t1, lineHeight: 20 }]}>Lab 12 de CAP-GIA</Text>
        <Text style={[F.nota, { color: t.t2 }]}>Hace 20 min</Text>
      </ItemCajon>
      <ItemCajon onPress={() => ir("chat")}>
        <Text style={[F.cuerpo, { color: t.t1, lineHeight: 20 }]}>Preparar PROP</Text>
        <Text style={[F.nota, { color: t.t2 }]}>{`Ayer, ${dia(-1)}`}</Text>
      </ItemCajon>
        </>
      ) : null}
      <View style={{ position: "absolute", bottom: Math.max(ins.bottom, 20) + 6, left: 18, width: 282, flexDirection: "row", gap: 10, alignItems: "center" }}>
        <Pulsable
          label={porArreglar ? `Configuración: ${porArreglar === 1 ? "1 conexión necesita" : `${porArreglar} conexiones necesitan`} que hagas algo` : "Configuración"}
          radio={23}
          onPress={() => empujar("Configuracion")}
          style={{ width: 46, height: 46 }}
        >
          <Cristal radio={23} style={{ width: 46, height: 46, alignItems: "center", justifyContent: "center" }}>
            <Icono n="gear" size={22} color={t.t1} />
          </Cristal>
          {porArreglar ? <View style={{ position: "absolute", top: 2, right: 2, width: 10, height: 10, borderRadius: 5, backgroundColor: t.warn, borderWidth: 1.5, borderColor: t.bg }} /> : null}
        </Pulsable>
        {cap.buscar ? (
        <Cristal radio={23} style={{ flex: 1 }}>
          <View style={{ height: 46, flexDirection: "row", alignItems: "center", gap: 8, paddingHorizontal: 14 }}>
            <Icono n="search" size={18} color={t.t2} />
            <TextInput
              placeholder="Buscar"
              placeholderTextColor={t.t3}
              accessibilityLabel="Buscar en los chats"
              style={{ flex: 1, fontSize: 17, color: t.t1, padding: 0 }}
            />
          </View>
        </Cristal>
        ) : null}
        {cap.chatNuevo ? (
        <Pulsable label="Chat nuevo" radio={23} onPress={() => ir("chat")} style={{ width: 46, height: 46 }}>
          <Cristal radio={23} style={{ width: 46, height: 46, alignItems: "center", justifyContent: "center" }}>
            <Icono n="edit" size={22} color={t.t1} />
          </Cristal>
        </Pulsable>
        ) : null}
      </View>
    </View>
  );
}

/** La cabecera única de las pestañas: solo ella se repinta con el estado del chat. */
function CabeceraPrincipal({ velo }: { velo: "chat" | "lista" }) {
  const { estado, conexion } = useEstadoChatCabecera();
  return <Cabecera estado={estado} conexion={conexion} velo={velo} />;
}

/** Una pestaña. memo: repintar `Principal` (cajón, punto de la Bandeja) no repinta su contenido. */
const ContenidoPestana = memo(function ContenidoPestana({ ps, activa }: { ps: Pestana; activa: boolean }) {
  return (
    <View style={[StyleSheet.absoluteFill, { display: activa ? "flex" : "none" }]}>
      {ps === "chat" ? <ChatPantalla activa={activa} /> : null}
      {ps === "bandeja" ? <BandejaPantalla /> : null}
      {ps === "plazos" ? <PlazosPantalla /> : null}
      {ps === "ideas" ? <IdeasPantalla /> : null}
      {ps === "espacios" ? <EspaciosPantalla /> : null}
    </View>
  );
});

/** Pestañas + cajón lateral que desplaza la pantalla (X-10). */
/**
 * En real, el quiz sale una vez tras emparejar: si este iPhone no lo ha hecho y el ordenador
 * conoce `/api/onboarding` y no lo da por hecho (`ensenarQuiz`). Con un ordenador viejo, nunca.
 */
function useAbrirOnboarding(demo: boolean) {
  const nav = useNav();
  const cliente = useClienteReal();
  useEffect(() => {
    if (demo || !cliente) return;
    let vivo = true;
    void (async () => {
      const marca = (await AsyncStorage.getItem(CLAVE_ONBOARDING).catch(() => null)) === "1";
      const servidor = marca ? ("sin" as const) : await cliente.onboarding().then((r) => ({ hecho: r.hecho === true }), () => "sin" as const);
      if (vivo && ensenarQuiz({ marcaLocal: marca, servidor })) nav.navigate("Onboarding");
    })();
    return () => {
      vivo = false;
    };
  }, [demo, cliente, nav]);
}

export function Principal() {
  useTelefono();
  const t = useTema();
  const temaBandeja = useTemaBandeja();
  const temaEspacios = useTemaPantalla("espacios");
  const ins = useSafeAreaInsets();
  const { pestana, cajon } = usePestana();
  const { setPestana, setCajon } = useAccionesPestana();
  const { resueltos, vacios } = useDemo();
  const { demo } = useModo();
  useAbrirOnboarding(demo);
  const visibles = capacidadesUI(demo).pestanas;
  /* al pasar de la demo a real con Ideas o Espacios abiertas, vuelve al chat */
  useEffect(() => {
    if (!visibles.includes(pestana)) setPestana("chat");
  }, [visibles, pestana, setPestana]);
  /* cada pestaña se monta la primera vez que se visita y luego se queda (conserva su scroll) */
  const visitadas = useRef(new Set<Pestana>());
  visitadas.current.add(pestana);
  const teclado = useTecladoVisible();
  const p = useSharedValue(0);
  const arrastre = useSharedValue(0);

  useEffect(() => {
    p.value = withTiming(cajon ? 1 : 0, { duration: T.navegar, easing: NAV });
  }, [cajon, p]);

  /* los gestos del cajón corren en el hilo de UI (worklets); a React solo llega el abrir/cerrar */
  const borde = usePanGesture({
    activeOffsetX: 12,
    failOffsetY: [-12, 12],
    onUpdate: (e) => {
      arrastre.value = arrastreCajon(e.translationX, DESPLAZA, false);
    },
    onDeactivate: (e) => {
      const abrir = cajonQuedaAbierto(arrastre.value, e.velocityX, false);
      p.value = arrastre.value;
      arrastre.value = 0;
      // sigue la velocidad del dedo: sin frenazo al soltar
      p.value = withSpring(abrir ? 1 : 0, { ...MUELLE.suave, velocity: e.velocityX / DESPLAZA });
      if (abrir) scheduleOnRN(setCajon, true);
    },
  });
  const cerrar = usePanGesture({
    activeOffsetX: -12,
    onUpdate: (e) => {
      arrastre.value = arrastreCajon(e.translationX, DESPLAZA, true);
    },
    onDeactivate: (e) => {
      const abierto = cajonQuedaAbierto(arrastre.value, e.velocityX, true);
      p.value = 1 + arrastre.value;
      arrastre.value = 0;
      p.value = withSpring(abierto ? 1 : 0, { ...MUELLE.suave, velocity: e.velocityX / DESPLAZA });
      if (!abierto) scheduleOnRN(setCajon, false);
    },
  });

  const principal = useAnimatedStyle(() => {
    const v = Math.max(0, Math.min(1, p.value + arrastre.value));
    return {
      borderRadius: 46 * v,
      transform: [{ translateX: DESPLAZA * v }, { scale: 1 - 0.1 * v }],
    };
  });
  const cajonSt = useAnimatedStyle(() => ({ opacity: interpolate(p.value + arrastre.value, [0, 1], [0, 1], "clamp") }));

  const real = !demo;
  const avisos = useAvisos();
  const abiertos = real ? (avisos.datos ?? []).filter((a) => !a.resuelto).length : BANDEJA.filter((b) => !resueltos.includes(b.id)).length;
  const punto = abiertos > 0 && !vacios.has("bandeja");

  return (
    <View style={{ flex: 1, backgroundColor: t.bg }}>
      <Animated.View style={[StyleSheet.absoluteFill, cajonSt]} pointerEvents={cajon ? "auto" : "none"}>
        <Cajon />
      </Animated.View>
      <Animated.View
        accessibilityElementsHidden={cajon}
        importantForAccessibility={cajon ? "no-hide-descendants" : "auto"}
        style={[StyleSheet.absoluteFill, { backgroundColor: t.bg, overflow: "hidden", transformOrigin: "left center" }, cajon ? SOMBRA.e3 : null, principal]}
      >
        <Fondo cabecera={ins.top + CROMO.cabecera + 60} />
        {PESTANAS.filter((ps) => visibles.includes(ps) && visitadas.current.has(ps)).map((ps) => (
          <ContenidoPestana key={ps} ps={ps} activa={ps === pestana} />
        ))}
        {/* Bandeja y Espacios van en gris en claro: la cabecera y la barra, con su fondo */}
        <TemaLocal tema={pestana === "bandeja" ? temaBandeja : pestana === "espacios" ? temaEspacios : t}>
          <CabeceraPrincipal velo={pestana === "chat" ? "chat" : "lista"} />
          {teclado ? null : <Pestanas puntoBandeja={punto} visibles={visibles} />}
          <AvisosSecre />
        </TemaLocal>
        {!cajon ? (
          <GestureDetector gesture={borde}>
            <View style={{ position: "absolute", left: 0, top: 120, bottom: 120, width: 18, zIndex: 40 }} />
          </GestureDetector>
        ) : (
          <GestureDetector gesture={cerrar}>
            <Pressable accessibilityLabel="Cerrar el menú" onPress={() => setCajon(false)} style={[StyleSheet.absoluteFill, { zIndex: 50 }]} />
          </GestureDetector>
        )}
      </Animated.View>
    </View>
  );
}
