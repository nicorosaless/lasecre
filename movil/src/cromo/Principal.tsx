import { useTelefono } from "../estado/telefono";
import { memo, useCallback, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { AppState, Pressable, StyleSheet, Text, TextInput, View, type StyleProp, type ViewStyle } from "react-native";
import { GestureDetector, usePanGesture } from "react-native-gesture-handler";
import Animated, { cancelAnimation, Easing, interpolate, useAnimatedStyle, useSharedValue, withSpring, withTiming } from "react-native-reanimated";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { scheduleOnRN, scheduleOnUI } from "react-native-worklets";
import { useIsFocused } from "@react-navigation/native";
import { Freeze } from "react-freeze";

import { BANDEJA, dia, NOMBRE_TITULO } from "../datos/demo";
import { capacidadesUI, conexionesPorArreglar } from "../estado/capacidades";
import { PESTANAS, useDemo, type Pestana } from "../estado/demo";
import { useModo } from "../estado/modo";
import { useAccionesPestana, usePestana } from "../estado/pestana";
import type { Cliente } from "../api/cliente";
import { ensenarOnboarding, leerOnboarding } from "../estado/onboarding";
import { useAvisos, useClienteReal, useConexiones, useInstancia } from "../estado/real";
import { esNuevo } from "../estado/bandejaVista";
import { marcarVista, useVisto } from "../estado/visto";
import { useNav } from "../navegacion";
import { ChatPantalla, useEstadoChatCabecera, useTecladoVisible } from "../pantallas/Chat";
import { BandejaPantalla, useTemaBandeja } from "../pantallas/Bandeja";
import { EspaciosPantalla } from "../pantallas/Espacios";
import { IdeasPantalla } from "../pantallas/Ideas";
import { PlazosPantalla } from "../pantallas/Plazos";
import { TemaLocal, useTema, useTemaPantalla } from "../tema/apariencia";
import { CROMO, MUELLE, T } from "../tema/tokens";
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

/**
 * El cristal de los botones del cajón: solo con el cajón a la vista. Cerrado, una vista con la
 * misma forma (está a opacidad 0), así abrirlo solo monta estos tres cristales.
 */
function Vidrio({ vivo, radio, style, children }: { vivo: boolean; radio: number; style?: StyleProp<ViewStyle>; children: ReactNode }) {
  if (vivo) return <Cristal radio={radio} style={style}>{children}</Cristal>;
  return <View style={[{ borderRadius: radio }, style]}>{children}</View>;
}

function Cajon({ vivo, empujar }: { vivo: boolean; empujar: (r: "Configuracion") => void }) {
  const t = useTema();
  const ins = useSafeAreaInsets();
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
          <Vidrio vivo={vivo} radio={23} style={{ width: 46, height: 46, alignItems: "center", justifyContent: "center" }}>
            <Icono n="gear" size={22} color={t.t1} />
          </Vidrio>
          {porArreglar ? <View style={{ position: "absolute", top: 2, right: 2, width: 10, height: 10, borderRadius: 5, backgroundColor: t.warn, borderWidth: 1.5, borderColor: t.bg }} /> : null}
        </Pulsable>
        {cap.buscar ? (
        <Vidrio vivo={vivo} radio={23} style={{ flex: 1 }}>
          <View style={{ height: 46, flexDirection: "row", alignItems: "center", gap: 8, paddingHorizontal: 14 }}>
            <Icono n="search" size={18} color={t.t2} />
            <TextInput
              placeholder="Buscar"
              placeholderTextColor={t.t3}
              accessibilityLabel="Buscar en los chats"
              style={{ flex: 1, fontSize: 17, color: t.t1, padding: 0 }}
            />
          </View>
        </Vidrio>
        ) : null}
        {cap.chatNuevo ? (
        <Pulsable label="Chat nuevo" radio={23} onPress={() => ir("chat")} style={{ width: 46, height: 46 }}>
          <Vidrio vivo={vivo} radio={23} style={{ width: 46, height: 46, alignItems: "center", justifyContent: "center" }}>
            <Icono n="edit" size={22} color={t.t1} />
          </Vidrio>
        </Pulsable>
        ) : null}
      </View>
    </View>
  );
}

/** La cabecera única de las pestañas: solo ella se repinta con el estado del chat. */
function CabeceraPrincipal({ velo, pausada }: { velo: "chat" | "lista"; pausada: boolean }) {
  const { estado, conexion } = useEstadoChatCabecera();
  return <Cabecera estado={estado} conexion={conexion} velo={velo} pausada={pausada} />;
}

type ProxyReanimated = { setShouldAnimateExitingForTag?: (tag: number, animar: boolean) => void };

/**
 * Una pestaña. memo: repintar `Principal` (cajón, punto de la Bandeja) no repinta su contenido.
 * Las que no se ven se congelan (`react-freeze`): siguen montadas (conservan el scroll) pero no se
 * repintan. Se congelan un cuadro después de dejar de ser la activa, para que vean `activa=false`
 * (el chat deja de marcar como leído). Al volver se descongelan en el mismo render.
 */
const ContenidoPestana = memo(function ContenidoPestana({ ps, activa }: { ps: Pestana; activa: boolean }) {
  const [congelada, setCongelada] = useState(false);
  /*
   * Con `display: none`, Fabric quita las vistas de la pantalla y Reanimated lo toma por un borrado:
   * reproducía los `exiting` (el FadeOut de las tarjetas de la Bandeja) encima de la pestaña nueva
   * durante ~170 ms. Antes del commit que la oculta, se le dice que esta pestaña no anima su salida.
   * (Es lo mismo que hace `LayoutAnimationConfig skipExiting` al desmontarse.)
   */
  const tag = useRef<number | null>(null);
  if (tag.current != null) {
    const proxy = (globalThis as { __reanimatedModuleProxy?: ProxyReanimated }).__reanimatedModuleProxy;
    proxy?.setShouldAnimateExitingForTag?.(tag.current, activa);
  }
  useEffect(() => {
    if (activa) {
      setCongelada(false);
      return;
    }
    const id = requestAnimationFrame(() => setCongelada(true));
    return () => cancelAnimationFrame(id);
  }, [activa]);
  return (
    <View
      ref={(v) => {
        tag.current = (v as unknown as { __nativeTag?: number } | null)?.__nativeTag ?? tag.current;
      }}
      collapsable={false}
      pointerEvents={activa ? "auto" : "none"}
      accessibilityElementsHidden={!activa}
      importantForAccessibility={activa ? "auto" : "no-hide-descendants"}
      style={[StyleSheet.absoluteFill, { display: activa ? "flex" : "none" }]}
    >
      <Freeze freeze={!activa && congelada}>
        {ps === "chat" ? <ChatPantalla activa={activa} /> : null}
        {ps === "bandeja" ? <BandejaPantalla /> : null}
        {ps === "plazos" ? <PlazosPantalla /> : null}
        {ps === "ideas" ? <IdeasPantalla /> : null}
        {ps === "espacios" ? <EspaciosPantalla /> : null}
      </Freeze>
    </View>
  );
});

/**
 * En real, el onboarding sale mientras el servidor no lo dé por hecho, también si se cerró la app a
 * medias. Con un servidor de antes, nunca (`ensenarOnboarding`). Si no contesta, se le vuelve a
 * preguntar al reconectar. Recién emparejado ya viene abierto desde `App`.
 */
function useAbrirOnboarding(demo: boolean) {
  const nav = useNav();
  const cliente = useClienteReal();
  const { conectado } = useInstancia();
  const preguntado = useRef<Cliente | null>(null);
  useEffect(() => {
    if (demo || !cliente || preguntado.current === cliente) return;
    let vivo = true;
    cliente
      .onboarding()
      .then((r) => {
        if (!vivo) return;
        preguntado.current = cliente;
        if (ensenarOnboarding(leerOnboarding(r))) nav.navigate("Onboarding");
      })
      .catch(() => {});
    return () => {
      vivo = false;
    };
  }, [demo, cliente, conectado, nav]);
}

/** Pestañas + cajón lateral que desplaza la pantalla (X-10). */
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
  const enfocada = useIsFocused();
  const nav = useNav();
  const p = useSharedValue(0);
  const arrastre = useSharedValue(0);
  /*
   * Los cristales del cajón solo están montados mientras se ve: abierto, abriéndose con el dedo o
   * cerrándose. El resto del cajón se queda montado, así abrirlo no monta una pantalla entera.
   */
  const [cajonMontado, setCajonMontado] = useState(false);
  const desmontarCajon = useCallback(() => setCajonMontado(false), []);
  const montarCajon = useCallback(() => setCajonMontado(true), []);
  /* si lo ha movido el dedo, el muelle del gesto ya va hacia donde toca: el efecto no lo pisa */
  const porGesto = useRef(false);
  const cambiarPorGesto = useCallback(
    (abrir: boolean) => {
      porGesto.current = true;
      setCajon(abrir);
    },
    [setCajon],
  );

  /*
   * Desde el cajón se empuja la pantalla con el cajón abierto: la nueva entra por encima y, cuando ya
   * lo tapa todo (`transitionEnd`), el cajón se cierra de golpe debajo. Así no se ve el chat entre
   * el cajón que se va y la pantalla que entra, y al tocar no hay más trabajo que la navegación.
   */
  const cerrarDeGolpe = useRef(false);
  const esperaTapado = useRef(false);
  const empujar = useCallback(
    (r: "Configuracion") => {
      esperaTapado.current = true;
      nav.navigate(r);
    },
    [nav],
  );
  useEffect(() => {
    type Evento = { data?: { closing?: boolean } };
    const escuchar = nav.addListener as unknown as (ev: "transitionEnd" | "focus", f: (e: Evento) => void) => () => void;
    const tapada = escuchar("transitionEnd", (e) => {
      if (!e.data?.closing || !esperaTapado.current) return;
      esperaTapado.current = false;
      cerrarDeGolpe.current = true;
      setCajon(false);
    });
    // si se vuelve antes de que acabe la transición, el cajón se cierra como siempre
    const vuelta = escuchar("focus", () => {
      if (!esperaTapado.current) return;
      esperaTapado.current = false;
      setCajon(false);
    });
    return () => {
      tapada();
      vuelta();
    };
  }, [nav, setCajon]);

  /*
   * La animación arranca en el hilo de UI en el cuadro siguiente al commit: si empezara antes, el
   * montaje de los cristales se comería su recorrido y el cajón aparecería de golpe.
   */
  useLayoutEffect(() => {
    if (cajon) setCajonMontado(true);
    if (porGesto.current) {
      porGesto.current = false;
      return;
    }
    if (cerrarDeGolpe.current) {
      cerrarDeGolpe.current = false;
      cancelAnimation(p);
      p.value = 0;
      setCajonMontado(false);
      return;
    }
    scheduleOnUI((abrir: boolean) => {
      "worklet";
      requestAnimationFrame(() => {
        p.value = withTiming(abrir ? 1 : 0, { duration: T.navegar, easing: NAV }, (fin) => {
          if (fin && !abrir) scheduleOnRN(desmontarCajon);
        });
      });
    }, cajon);
  }, [cajon, p, desmontarCajon]);

  /* los gestos del cajón corren en el hilo de UI (worklets); a React solo llega el abrir/cerrar */
  const borde = usePanGesture({
    activeOffsetX: 12,
    failOffsetY: [-12, 12],
    onActivate: () => {
      scheduleOnRN(montarCajon);
    },
    onUpdate: (e) => {
      arrastre.value = arrastreCajon(e.translationX, DESPLAZA, false);
    },
    onDeactivate: (e) => {
      const abrir = cajonQuedaAbierto(arrastre.value, e.velocityX, false);
      p.value = arrastre.value;
      arrastre.value = 0;
      // sigue la velocidad del dedo: sin frenazo al soltar
      p.value = withSpring(abrir ? 1 : 0, { ...MUELLE.suave, velocity: e.velocityX / DESPLAZA }, (fin) => {
        if (fin && !abrir) scheduleOnRN(desmontarCajon);
      });
      if (abrir) scheduleOnRN(cambiarPorGesto, true);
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
      p.value = withSpring(abierto ? 1 : 0, { ...MUELLE.suave, velocity: e.velocityX / DESPLAZA }, (fin) => {
        if (fin && !abierto) scheduleOnRN(desmontarCajon);
      });
      if (!abierto) scheduleOnRN(cambiarPorGesto, false);
    },
  });

  /*
   * Solo transform: el radio no se anima (fijo mientras el cajón asoma; las esquinas de la
   * pantalla ya son redondas, no se nota que aparece de golpe) y sin sombra a pantalla completa.
   */
  const principal = useAnimatedStyle(() => {
    const v = Math.max(0, Math.min(1, p.value + arrastre.value));
    return {
      borderRadius: v > 0.001 ? 46 : 0,
      transform: [{ translateX: DESPLAZA * v }, { scale: 1 - 0.1 * v }],
    };
  });
  const cajonSt = useAnimatedStyle(() => ({ opacity: interpolate(p.value + arrastre.value, [0, 1], [0, 1], "clamp") }));

  const real = !demo;
  const avisos = useAvisos();
  const visto = useVisto();
  const hayNuevos = real ? (avisos.datos ?? []).some((a) => esNuevo(a, visto)) : BANDEJA.some((b) => !resueltos.includes(b.id));
  const punto = hayNuevos && pestana !== "bandeja" && !vacios.has("bandeja");
  /* al salir de la Bandeja, lo que había deja de ser nuevo */
  const enBandeja = real && pestana === "bandeja";
  useEffect(() => {
    if (!enBandeja) return;
    const sub = AppState.addEventListener("change", (s) => {
      if (s === "background") marcarVista();
    });
    return () => {
      sub.remove();
      marcarVista();
    };
  }, [enBandeja]);

  return (
    <View style={{ flex: 1, backgroundColor: t.bg }}>
      <Animated.View
        style={[StyleSheet.absoluteFill, cajonSt]}
        pointerEvents={cajon ? "auto" : "none"}
        accessibilityElementsHidden={!cajon}
        importantForAccessibility={cajon ? "auto" : "no-hide-descendants"}
      >
        <Cajon vivo={cajonMontado || cajon} empujar={empujar} />
      </Animated.View>
      <Animated.View
        accessibilityElementsHidden={cajon}
        importantForAccessibility={cajon ? "no-hide-descendants" : "auto"}
        style={[StyleSheet.absoluteFill, { backgroundColor: t.bg, overflow: "hidden", transformOrigin: "left center" }, principal]}
      >
        <Fondo cabecera={ins.top + CROMO.cabecera + 60} />
        {PESTANAS.filter((ps) => visibles.includes(ps) && visitadas.current.has(ps)).map((ps) => (
          <ContenidoPestana key={ps} ps={ps} activa={ps === pestana} />
        ))}
        {/* Bandeja y Espacios van en gris en claro: la cabecera y la barra, con su fondo */}
        <TemaLocal tema={pestana === "bandeja" ? temaBandeja : pestana === "espacios" ? temaEspacios : t}>
          <CabeceraPrincipal velo={pestana === "chat" ? "chat" : "lista"} pausada={cajon || !enfocada} />
          {/* con el teclado se esconde sin desmontarse (su cristal no se vuelve a crear al cerrarlo) */}
          <View
            pointerEvents={teclado ? "none" : "box-none"}
            accessibilityElementsHidden={teclado}
            importantForAccessibility={teclado ? "no-hide-descendants" : "auto"}
            style={[StyleSheet.absoluteFill, { zIndex: 25, opacity: teclado ? 0 : 1, transform: [{ translateY: teclado ? 24 : 0 }] }]}
          >
            <Pestanas puntoBandeja={punto} visibles={visibles} />
          </View>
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
