import { StackActions, useRoute, type RouteProp } from "@react-navigation/native";
import { requestRecordingPermissionsAsync } from "expo-audio";
import { Image } from "expo-image";
import { useCallback, useEffect, useReducer, useRef, useState } from "react";
import { AppState, Linking, Text, useWindowDimensions, View } from "react-native";
import Animated, {
  cancelAnimation,
  Easing,
  useAnimatedStyle,
  useReducedMotion,
  useSharedValue,
  withDelay,
  withRepeat,
  withTiming,
} from "react-native-reanimated";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import Svg, { Defs, RadialGradient, Rect, Stop } from "react-native-svg";

import { telefono } from "../api/telefono";
import { CabeceraEmpujada } from "../cromo/Cabecera";
import { NOMBRE, NOMBRE_TITULO } from "../datos/demo";
import { inicio, presentar, reducirLlamada, simularDemo, type EstadoLlamada, type EventoVoz, type VistaLlamada } from "../estado/llamada";
import { useModo } from "../estado/modo";
import { useNav, type Rutas } from "../navegacion";
import { useTema } from "../tema/apariencia";
import { alSoltar, Baldosa, Boton, Cara, Cristal, F, Pulsable } from "../ui/base";
import { Icono, type NombreIcono } from "../ui/Icono";
import { ILUS } from "../ui/ilustraciones";

/** Real si la app está en real, hay módulo nativo y no viene de la galería de la demo. */
function useEsReal(demoPedida: boolean | undefined): boolean {
  const { demo } = useModo();
  return !demoPedida && !demo && telefono != null;
}

/* ---------- antes de llamar (M-15): tres promesas antes de pedir el micrófono ---------- */

export function PreviaPantalla() {
  const t = useTema();
  const nav = useNav();
  const ins = useSafeAreaInsets();
  const { params } = useRoute<RouteProp<Rutas, "Previa">>();
  const real = useEsReal(params?.demo);
  const [pidiendo, setPidiendo] = useState(false);
  const promesas: [NombreIcono, string, string][] = [
    ["chat", "Cuéntaselo de palabra", "Como si se lo dijeras a alguien en el pasillo."],
    ["phone", "Con la secre en pantalla", "La pantalla no se apaga durante la llamada. Si sales de la app o bloqueas el iPhone, se corta."],
    ["mic", "Tú mandas", "El micrófono solo escucha durante la llamada. Lo silencias o cuelgas cuando quieras."],
  ];
  const hablar = async () => {
    if (!real) return nav.navigate("Llamada", { demo: params?.demo });
    setPidiendo(true);
    // Si dice que no, la llamada lo cuenta y lleva a Ajustes: no hace falta otro aviso aquí.
    await requestRecordingPermissionsAsync().catch(() => null);
    setPidiendo(false);
    nav.navigate("Llamada");
  };
  return (
    <View style={{ flex: 1, backgroundColor: t.bg }}>
      <View style={{ alignItems: "center", paddingTop: ins.top + 66, paddingHorizontal: 28 }}>
        <Cara size={96} />
        <Text style={{ fontSize: 28, lineHeight: 34, fontWeight: "600", color: t.t1, marginTop: 16, textAlign: "center" }}>Habla con {NOMBRE}</Text>
        <View style={{ marginTop: 22, gap: 16, alignSelf: "stretch" }}>
          {promesas.map(([ic, b, s]) => (
            <View key={b} style={{ flexDirection: "row", gap: 14, alignItems: "flex-start" }}>
              <Baldosa n={ic} />
              <View style={{ flex: 1 }}>
                <Text style={[F.cuerpoM, { color: t.t1 }]}>{b}</Text>
                <Text style={[F.apoyo, { color: t.t2 }]}>{s}</Text>
              </View>
            </View>
          ))}
        </View>
      </View>
      <View style={{ position: "absolute", left: 24, right: 24, bottom: ins.bottom + 22, gap: 6 }}>
        <View style={{ flexDirection: "row" }}>
          <Boton tipo="pri" disabled={pidiendo} onPress={() => void hablar()}>
            Hablar con {NOMBRE}
          </Boton>
        </View>
        <View style={{ flexDirection: "row" }}>
          <Boton tipo="llano" onPress={() => nav.goBack()}>
            Ahora no
          </Boton>
        </View>
      </View>
      <CabeceraEmpujada />
    </View>
  );
}

/* ---------- llamada: el estado sale de la web de la voz (real) o de simularDemo (demo) ---------- */

type Acciones = {
  silenciar: (si: boolean) => void;
  sonido: () => void;
  reintentar: () => void;
  colgar: () => void;
};

type Reloj = { e: EstadoLlamada; ahora: number };
function reducir(r: Reloj, a: { ev: EventoVoz; ahora: number } | { tic: number }): Reloj {
  if ("tic" in a) return { ...r, ahora: a.tic };
  return { e: reducirLlamada(r.e, a.ev, a.ahora), ahora: a.ahora };
}

/** El segundero del reloj de la llamada: solo corre mientras hay llamada. */
function useSegundero(r: Reloj, dispatch: (a: { tic: number }) => void) {
  const corre = r.e.desde != null && r.e.hasta == null;
  useEffect(() => {
    if (!corre) return;
    const iv = setInterval(() => dispatch({ tic: Date.now() }), 1000);
    return () => clearInterval(iv);
  }, [corre, dispatch]);
}

function useVozReal(): [VistaLlamada, Acciones] {
  const nav = useNav();
  const [r, dispatch] = useReducer(reducir, { e: inicio, ahora: Date.now() });
  const fallo = r.e.fallo?.accion;
  useEffect(() => {
    const movil = telefono;
    if (!movil) return;
    const sub = movil.addListener("voz", (ev) => dispatch({ ev, ahora: Date.now() }));
    movil.vozEmpezar().catch(() =>
      dispatch({
        ev: { tipo: "fallo", codigo: "red", titulo: "No he podido empezar la llamada", detalle: "Comprueba que el iPhone sigue emparejado con tu ordenador." },
        ahora: Date.now(),
      }),
    );
    // Salir de la pantalla, por donde sea, cuelga: la llamada no se queda abierta en la caja.
    return () => {
      sub.remove();
      void movil.vozColgar().catch(() => {});
    };
  }, []);
  // Al volver de Ajustes con el permiso, se vuelve a llamar sin otro toque.
  useEffect(() => {
    if (fallo !== "ajustes") return;
    const s = AppState.addEventListener("change", (v) => {
      if (v !== "active") return;
      dispatch({ ev: { tipo: "reintentar" }, ahora: Date.now() });
      void telefono?.vozReintentar().catch(() => {});
    });
    return () => s.remove();
  }, [fallo]);
  useSegundero(r, dispatch);
  const acciones = useRef<Acciones>({
    silenciar: (si) => void telefono?.vozSilenciar(si).catch(() => {}),
    sonido: () => void telefono?.vozSonido().catch(() => {}),
    reintentar: () => {
      dispatch({ ev: { tipo: "reintentar" }, ahora: Date.now() });
      void telefono?.vozReintentar().catch(() => {});
    },
    colgar: () => nav.dispatch(StackActions.popToTop()),
  }).current;
  return [presentar(r.e, r.ahora), acciones];
}

function useVozDemo(): [VistaLlamada, Acciones] {
  const nav = useNav();
  const [r, dispatch] = useReducer(reducir, { e: inicio, ahora: Date.now() });
  const [silenciado, setSilenciado] = useState(false);
  const t0 = useRef(Date.now()).current;
  useEffect(() => {
    const paso = () => {
      const ahora = Date.now();
      dispatch({ ev: simularDemo(ahora - t0, silenciado), ahora });
    };
    paso();
    const iv = setInterval(paso, 500);
    return () => clearInterval(iv);
  }, [silenciado, t0]);
  const acciones: Acciones = {
    silenciar: setSilenciado,
    sonido: () => {},
    reintentar: () => {},
    colgar: () => nav.dispatch(StackActions.popToTop()),
  };
  return [presentar(r.e, r.ahora), acciones];
}

export function LlamadaPantalla() {
  const { params } = useRoute<RouteProp<Rutas, "Llamada">>();
  return useEsReal(params?.demo) ? <LlamadaReal /> : <LlamadaDemo />;
}

function LlamadaReal() {
  const [vista, acciones] = useVozReal();
  return <Llamada vista={vista} acciones={acciones} />;
}

function LlamadaDemo() {
  const [vista, acciones] = useVozDemo();
  return <Llamada vista={vista} acciones={acciones} />;
}

/* ---------- la pantalla (M-15 de la v7): halo, miga, nombre, «estado · reloj», barras y dos botones ---------- */

const BARRAS = 14;
/** Alto máximo de una barra (6 + 32 con el nivel a tope); las demás alturas son escalas de esta. */
const ALTO_BARRA = 38;
/** Perfil de las barras con nivel real: más altas en el centro, sin repetirse. */
const FORMA = [0.42, 0.6, 0.5, 0.78, 0.66, 0.92, 1, 0.86, 0.97, 0.7, 0.8, 0.56, 0.64, 0.45];

function Llamada({ vista, acciones }: { vista: VistaLlamada; acciones: Acciones }) {
  const t = useTema();
  const ins = useSafeAreaInsets();
  const { height } = useWindowDimensions();
  const quieto = useReducedMotion();
  const bajo = height < 740; // SE, mini y los 6,1" antiguos
  const miga = bajo ? 164 : 200;
  const terminada = vista.terminada;

  const colgar = useCallback(() => {
    alSoltar("firme");
    acciones.colgar();
  }, [acciones]);
  // La caja colgó: «Llamada terminada» un momento y de vuelta al chat.
  useEffect(() => {
    if (!terminada) return;
    const to = setTimeout(acciones.colgar, 1500);
    return () => clearTimeout(to);
  }, [terminada, acciones]);

  const estado = vista.reloj ? `${vista.linea} · ${vista.reloj}` : vista.linea;
  const fallo = vista.fallo;
  return (
    <View style={{ flex: 1, backgroundColor: t.bg, paddingTop: ins.top, paddingBottom: ins.bottom }}>
      <View style={{ flex: 1, alignItems: "center", justifyContent: "center", paddingHorizontal: 28, paddingBottom: bajo ? 8 : 40 }}>
        <View style={{ width: miga, height: miga, alignItems: "center", justifyContent: "center" }}>
          <Halo nivel={vista.halo} lado={miga * 1.25} color={t.acc} quieto={quieto} apagado={!!fallo || terminada} />
          <Image
            source={ILUS["miga-entera"]}
            style={{ width: miga, height: miga, opacity: fallo || terminada ? 0.55 : 1 }}
            contentFit="contain"
            accessibilityIgnoresInvertColors
          />
        </View>
        <Text style={[F.redonda, { marginTop: bajo ? 16 : 22, fontSize: 22, lineHeight: 28, fontWeight: "500", color: t.t1 }]}>{NOMBRE_TITULO}</Text>
        <Text
          accessibilityLiveRegion="polite"
          accessibilityLabel={vista.reloj ? `${vista.linea}, ${vista.reloj}` : vista.linea}
          style={[F.cuerpo, { color: fallo ? t.hot : t.t2, marginTop: 4, fontVariant: ["tabular-nums"], textAlign: "center" }]}
        >
          {estado}
        </Text>
        {fallo ? (
          <View style={{ marginTop: 18, maxWidth: 320, alignItems: "center", gap: 4 }}>
            <Text style={[F.cuerpoM, { color: t.t1, textAlign: "center" }]}>{fallo.titulo}</Text>
            {fallo.detalle ? <Text style={[F.apoyo, { color: t.t2, textAlign: "center" }]}>{fallo.detalle}</Text> : null}
          </View>
        ) : (
          <View accessibilityElementsHidden importantForAccessibility="no-hide-descendants" style={{ flexDirection: "row", gap: 4, alignItems: "center", height: 40, marginTop: bajo ? 16 : 20 }}>
            {Array.from({ length: BARRAS }, (_, i) => (
              <Barra key={i} i={i} barras={vista.barras} color={t.acc} quieto={quieto} />
            ))}
          </View>
        )}
        {vista.sonidoBloqueado ? (
          <View style={{ marginTop: 14 }}>
            <Boton pequeno icono="spk" onPress={acciones.sonido}>
              Activar el sonido
            </Boton>
          </View>
        ) : null}
        {vista.aviso ? (
          <Text accessibilityLiveRegion="polite" style={[F.nota, { color: t.warn, marginTop: 12, textAlign: "center", maxWidth: 300 }]}>
            {vista.aviso}
          </Text>
        ) : null}
      </View>
      <View style={{ flexDirection: "row", justifyContent: "center", gap: 48, paddingBottom: bajo ? 20 : 36, opacity: terminada ? 0.4 : 1 }}>
        {fallo ? (
          fallo.accion === "ajustes" ? (
            <BotonLlamada label="Abrir Ajustes" texto="Ajustes" icono="gear" onPress={() => void Linking.openSettings()} />
          ) : (
            <BotonLlamada label="Volver a llamar" texto="Reintentar" icono="retry" onPress={acciones.reintentar} />
          )
        ) : (
          <BotonLlamada
            label={vista.silenciado ? "Activar el micrófono" : "Silenciar el micrófono"}
            texto={vista.silenciado ? "Activar" : "Silenciar"}
            icono={vista.silenciado ? "micoff" : "mic"}
            invertido={vista.silenciado}
            disabled={!vista.puedeSilenciar}
            onPress={() => acciones.silenciar(!vista.silenciado)}
          />
        )}
        <BotonLlamada label="Colgar la llamada" texto="Colgar" icono="hangup" colgar disabled={terminada} onPress={colgar} />
      </View>
    </View>
  );
}

/** El halo del acento detrás de la miga: late con tu voz mientras te escucha; quieto si no. */
function Halo({ nivel, lado, color, quieto, apagado }: { nivel: number; lado: number; color: string; quieto: boolean; apagado: boolean }) {
  const v = useSharedValue(0);
  useEffect(() => {
    v.value = withTiming(quieto ? 0 : nivel, { duration: nivel > v.value ? 90 : 260 });
  }, [nivel, quieto, v]);
  const st = useAnimatedStyle(() => ({ transform: [{ scale: 1 + v.value * 0.16 }], opacity: apagado ? 0.35 : 0.8 + v.value * 0.2 }));
  return (
    <Animated.View pointerEvents="none" style={[{ position: "absolute", width: lado, height: lado }, st]}>
      <Svg width={lado} height={lado}>
        <Defs>
          <RadialGradient id="halo" cx="0.5" cy="0.5" r="0.5">
            <Stop offset="0" stopColor={color} stopOpacity="0.2" />
            <Stop offset="0.7" stopColor={color} stopOpacity="0" />
          </RadialGradient>
        </Defs>
        <Rect width={lado} height={lado} fill="url(#halo)" />
      </Svg>
    </Animated.View>
  );
}

/**
 * Una barra. Con nivel real sigue la voz de Naru; si la web no da medidor y Naru habla, una onda
 * que solo dice «está hablando»; si no habla, quieta (v7: «las barras solo se mueven cuando habla»).
 */
function Barra({ i, barras, color, quieto }: { i: number; barras: VistaLlamada["barras"]; color: string; quieto: boolean }) {
  const h = useSharedValue(6);
  const onda = barras === "sin-nivel";
  const nivel = typeof barras === "number" ? barras : 0;
  const forma = FORMA[i] ?? 1;
  useEffect(() => {
    cancelAnimation(h);
    if (onda && !quieto) {
      const d = 700 + ((i * 53) % 40) * 10;
      h.value = withDelay((i * 97) % 700, withRepeat(withTiming(28, { duration: d / 2, easing: Easing.inOut(Easing.ease) }), -1, true));
    } else if (onda) {
      h.value = withTiming(6 + 14 * forma, { duration: 150 });
    } else {
      h.value = withTiming(6 + nivel * 32 * forma, { duration: nivel > 0 ? 90 : 150 });
    }
  }, [onda, nivel, forma, quieto, h, i]);
  // escala, no alto: animar `height` recalcula el layout de la fila en cada cuadro
  const st = useAnimatedStyle(() => ({ transform: [{ scaleY: h.value / ALTO_BARRA }] }));
  return <Animated.View style={[{ width: 4, height: ALTO_BARRA, borderRadius: 2, backgroundColor: color, opacity: 0.85 }, st]} />;
}

function BotonLlamada({
  label,
  texto,
  icono,
  onPress,
  colgar,
  invertido,
  disabled,
}: {
  label: string;
  texto: string;
  icono: NombreIcono;
  onPress?: () => void;
  colgar?: boolean;
  invertido?: boolean;
  disabled?: boolean;
}) {
  const t = useTema();
  const contenido = (
    <Pulsable
      label={label}
      onPress={onPress}
      disabled={disabled}
      selected={invertido}
      // Colgar ya da su háptica firme; el resto, la suave de siempre.
      haptica={colgar ? "no" : "suave"}
      radio={34}
      hitSlop={6}
      style={{
        width: 68,
        height: 68,
        borderRadius: 34,
        alignItems: "center",
        justifyContent: "center",
        backgroundColor: colgar ? t.end : invertido ? t.t1 : "transparent",
      }}
    >
      <Icono n={icono} size={colgar ? 28 : 26} color={colgar ? "#FFFFFF" : invertido ? t.bg : t.t1} />
    </Pulsable>
  );
  return (
    <View style={{ alignItems: "center", gap: 8, width: 76, opacity: disabled && !colgar ? 0.4 : 1 }}>
      {colgar || invertido ? contenido : <Cristal radio={34}>{contenido}</Cristal>}
      <Text style={[F.nota, { color: t.t2, textAlign: "center" }]}>{texto}</Text>
    </View>
  );
}
