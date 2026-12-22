import { abrirLlamada, telefono } from "../estado/telefono";
import { memo, useEffect, useRef, useState } from "react";
import { Pressable, Text, View } from "react-native";
import Animated, { cancelAnimation, Easing, FadeIn, FadeOut, ZoomIn, useAnimatedStyle, useReducedMotion, useSharedValue, withRepeat, withSequence, withTiming } from "react-native-reanimated";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import { NOMBRE, NOMBRE_TITULO } from "../datos/demo";
import { capacidadesUI, vozDisponible } from "../estado/capacidades";
import { textoConexion, type AvisoConexion } from "../estado/faseConexion";
import { sostener, type Sostenida } from "../estado/pildora";
import { useModo } from "../estado/modo";
import { useInstancia } from "../estado/real";
import { useAccionesPestana } from "../estado/pestana";
import { useCabeceraNavegador, type PoseMiga } from "../estado/navegador";
import { useNav } from "../navegacion";
import { useTema } from "../tema/apariencia";
import { CROMO } from "../tema/tokens";
import { alSoltar, Cristal, Pulsable, VeloArriba } from "../ui/base";
import { OlasCabecera } from "../ui/fondo";
import { Icono, type NombreIcono } from "../ui/Icono";
import { SecreViva, textoBocadillo } from "../ui/Secre";

export function BotonCirculo({ n, onPress, label, suave }: { n: NombreIcono; onPress: () => void; label: string; suave?: boolean }) {
  const t = useTema();
  return (
    <Pulsable onPress={onPress} label={label} radio={22} style={{ width: 44, height: 44 }}>
      <Cristal radio={22} suave={suave} style={{ width: 44, height: 44, alignItems: "center", justifyContent: "center" }}>
        <Icono n={n} size={20} color={t.t1} />
      </Cristal>
    </Pulsable>
  );
}

/** Cara de 40 pt dentro de un círculo de cristal de 48 pt (como el avatar flotante de Muse). */
const CIRCULO = 48;
const CARA = 40;

/** Anillo del avatar: el único muelle de la app (M-10), solo mientras trabaja. Con «reducir movimiento», quieto. */
function Anillo({ pausado }: { pausado: boolean }) {
  const t = useTema();
  const quieto = useReducedMotion() || pausado;
  const s = useSharedValue(1);
  useEffect(() => {
    if (quieto) {
      cancelAnimation(s);
      s.value = 1;
      return;
    }
    s.value = withRepeat(
      withSequence(withTiming(1.05, { duration: 900, easing: Easing.inOut(Easing.sin) }), withTiming(1, { duration: 1100, easing: Easing.inOut(Easing.sin) })),
      -1,
    );
  }, [s, quieto]);
  const st = useAnimatedStyle(() => ({ transform: [{ scale: s.value }], opacity: 1 - (s.value - 1) * 9 }));
  return (
    <Animated.View
      pointerEvents="none"
      style={[
        { position: "absolute", top: -3, left: -3, right: -3, bottom: -3, borderRadius: CIRCULO / 2 + 3, borderWidth: 2, borderColor: t.acc },
        st,
      ]}
    />
  );
}

/**
 * El bocadillo que sale al tocar a la secre: lo que está haciendo y «Ver actividad». Entra con
 * muelle desde la cara y se va solo a los 4 s.
 */
function Bocadillo({ texto, enfadada, alCerrar, alVer }: { texto: string; enfadada: boolean; alCerrar: () => void; alVer: () => void }) {
  const t = useTema();
  const quieto = useReducedMotion();
  // opaco: encima del buscador, lo de debajo no debe leerse a través
  const fondo = t.modo === "claro" ? "#FFFFFF" : "#2A2B2D";
  useEffect(() => {
    const tm = setTimeout(alCerrar, enfadada ? 2600 : 4200);
    return () => clearTimeout(tm);
  }, [alCerrar, enfadada]);
  return (
    <Animated.View
      entering={quieto ? undefined : ZoomIn.springify().damping(16).stiffness(170).mass(1)}
      exiting={quieto ? undefined : FadeOut.duration(220)}
      style={{ marginTop: 10, alignItems: "center", maxWidth: 280 }}
    >
      <View style={{ width: 14, height: 14, backgroundColor: fondo, transform: [{ rotate: "45deg" }], marginBottom: -8, borderRadius: 3 }} />
      <Pressable
        accessibilityRole="button"
        accessibilityLiveRegion="polite"
        accessibilityHint="Abre la actividad de la secre"
        onPress={alVer}
        style={({ pressed }) => [
          { backgroundColor: fondo, borderRadius: 18, paddingHorizontal: 14, paddingVertical: 10, opacity: pressed ? 0.85 : 1 },
          { shadowColor: "#000", shadowOpacity: t.modo === "claro" ? 0.12 : 0.45, shadowRadius: 18, shadowOffset: { width: 0, height: 6 } },
        ]}
      >
        <Text style={{ fontSize: 15, lineHeight: 20, color: t.t1, fontWeight: enfadada ? "700" : "500", textAlign: "center" }}>{texto}</Text>
        {enfadada ? null : <Text style={{ fontSize: 13, lineHeight: 18, color: t.t2, fontWeight: "600", textAlign: "center", marginTop: 4 }}>Ver actividad ›</Text>}
      </Pressable>
    </Animated.View>
  );
}

/** Fundidos del aviso de conexión: entra y sale en 250 ms, sin mover nada (como T3 Code Mobile). */
const FUNDIDO_CONEXION = 250;

/**
 * Latido mientras reconecta: un aro neutro que respira despacio alrededor de la cara (no es el
 * muelle de «trabajando»). Entra y sale con fundido; con «reducir movimiento», quieto.
 */
function Latido({ pausado }: { pausado: boolean }) {
  const t = useTema();
  const quieto = useReducedMotion() || pausado;
  const o = useSharedValue(0.55);
  useEffect(() => {
    if (quieto) {
      cancelAnimation(o);
      o.value = 0.55;
      return;
    }
    o.value = withRepeat(withSequence(withTiming(0.2, { duration: 900, easing: Easing.inOut(Easing.ease) }), withTiming(0.7, { duration: 900, easing: Easing.inOut(Easing.ease) })), -1);
  }, [o, quieto]);
  const st = useAnimatedStyle(() => ({ opacity: o.value }));
  return (
    <Animated.View
      pointerEvents="none"
      entering={FadeIn.duration(FUNDIDO_CONEXION)}
      exiting={FadeOut.duration(FUNDIDO_CONEXION)}
      style={{ position: "absolute", top: -3, left: -3, right: -3, bottom: -3 }}
    >
      <Animated.View style={[{ flex: 1, borderRadius: CIRCULO / 2 + 3, borderWidth: 2, borderColor: t.t2 }, st]} />
    </Animated.View>
  );
}

/**
 * La cabecera de las pestañas (M-03). Una sola, montada en `Principal` encima de todas: al cambiar
 * de pestaña no se cambia de cabecera ni de fotograma de Miga. Flotan el menú, la llamada y la
 * cara, pegados al borde seguro como en Muse. Mientras trabaja, el paso sale en una píldora bajo la
 * cara. En reposo no se mueve nada.
 *
 * `velo`: en el chat, el hilo se funde en 80 pt bajo los botones; en las listas, una banda del color
 * del fondo tapa hasta el pie de los botones y se funde en 16 pt, así el título grande nunca se ve
 * por debajo de los botones (ni al rebotar).
 */
/** La línea de la píldora, sostenida al menos `SOSTENER_MS` cada una (`estado/pildora`). */
function useSostenida(linea: string | null): string | null {
  const ref = useRef<Sostenida | null>(null);
  const [, repintar] = useState(0);
  const s = sostener(ref.current, linea, Date.now());
  ref.current = s;
  useEffect(() => {
    if (!s.esperar) return;
    const tm = setTimeout(() => repintar((x) => x + 1), s.esperar);
    return () => clearTimeout(tm);
  }, [s.esperar, s.texto, linea]);
  return s.texto;
}

/**
 * `pausada`: la cabecera no se ve (otra pantalla encima, cajón abierto). La secre y los aros se
 * quedan quietos; solo animan al cambiar de estado y a la vista.
 */
function CabeceraBase({ estado, conexion, velo, pausada = false }: { estado?: string | null; conexion?: AvisoConexion; velo: "chat" | "lista"; pausada?: boolean }) {
  const t = useTema();
  const ins = useSafeAreaInsets();
  const ir = useNav();
  const { setCajon } = useAccionesPestana();
  const { demo } = useModo();
  const { llamada } = capacidadesUI(demo);
  const { instancia } = useInstancia();
  const voz = vozDisponible({ demo, telefono: !!telefono, instancia });
  const nav = useCabeceraNavegador();
  // Prioridad: la conexión con la caja (`estado/faseConexion`), después el navegador (§4.1) y,
  // si no, el estado del chat. Reconectando, Miga se queda como está y late el aro; sin conexión,
  // su pose de sin conexión (el cambio de gesto de Atenta ya encadena desde la pose actual).
  const base: { pose: PoseMiga; linea: string | null; acento: boolean; anillo: boolean } =
    nav && (nav.pose !== "reposo" || !estado)
      ? nav
      : estado
        ? { pose: "trabajando", linea: estado, acento: false, anillo: true }
        : { pose: "reposo", linea: null, acento: false, anillo: false };
  const c =
    conexion === "sin_conexion"
      ? { pose: "sinconexion" as PoseMiga, linea: textoConexion(conexion), acento: false, anillo: false }
      : conexion === "reconectando"
        ? { ...base, linea: textoConexion(conexion), acento: false, anillo: false }
        : base;
  const linea = useSostenida(c.linea);
  const quieto = useReducedMotion();
  const [bocadillo, setBocadillo] = useState<{ id: number; texto: string; enfadada: boolean } | null>(null);
  const top = ins.top;
  return (
    <>
    {velo === "chat" ? (
      <VeloArriba alto={top + CROMO.fundidoChat} opaco={top} />
    ) : (
      <VeloArriba alto={top + CROMO.botones + CROMO.fundido} opaco={top + CROMO.botones} />
    )}
    <View pointerEvents="box-none" style={{ position: "absolute", top, left: 0, right: 0, height: CROMO.cabecera, zIndex: 20 }}>
      <View style={{ position: "absolute", top: 0, left: 16 }}>
        <BotonCirculo n="menu" label="Chats y menú" onPress={() => setCajon(true)} />
      </View>
      {voz ? (
        <View style={{ position: "absolute", top: 0, right: 16 }}>
          <BotonCirculo n="phone" label={`Llamar a ${NOMBRE}`} onPress={() => llamada ? ir.navigate("Previa") : void abrirLlamada(ir)} />
        </View>
      ) : null}
      <View pointerEvents="box-none" style={{ position: "absolute", top: -2, alignSelf: "center", alignItems: "center" }}>
        <View style={{ width: CIRCULO, height: CIRCULO }}>
          {c.anillo ? <Anillo pausado={pausada} /> : null}
          {conexion === "reconectando" ? <Latido pausado={pausada} /> : null}
          <Cristal suave radio={CIRCULO / 2} style={{ width: CIRCULO, height: CIRCULO }}>
            <View style={{ position: "absolute", left: (CIRCULO - CARA) / 2, top: (CIRCULO - CARA) / 2, width: CARA, height: CARA, borderRadius: CARA / 2, backgroundColor: t.faceBg }} />
          </Cristal>
          {/* fuera del cristal: así se puede arrastrar más allá del círculo sin que se corte */}
          <View style={{ position: "absolute", left: (CIRCULO - CARA) / 2, top: (CIRCULO - CARA) / 2, zIndex: 30 }}>
            <SecreViva
              pose={c.pose}
              size={CARA}
              pausada={pausada}
              etiqueta={`${NOMBRE_TITULO}${linea ? `: ${linea}` : ""}`}
              alTocar={(n) => {
                alSoltar(n >= 4 ? "firme" : "suave");
                setBocadillo({ id: Date.now(), texto: textoBocadillo(c.pose, linea, n), enfadada: n >= 4 });
              }}
            />
          </View>
        </View>
        {bocadillo ? (
          <Bocadillo key={bocadillo.id} texto={bocadillo.texto} enfadada={bocadillo.enfadada} alCerrar={() => setBocadillo(null)} alVer={() => {
            setBocadillo(null);
            ir.navigate("Actividad");
          }} />
        ) : linea ? (
          <Animated.View entering={quieto ? undefined : FadeIn.duration(FUNDIDO_CONEXION)} exiting={quieto ? undefined : FadeOut.duration(FUNDIDO_CONEXION)}>
          {/* 10 pt: el aro de «trabajando» sale 3 pt del círculo con 2 de trazo; con 6, la píldora lo pisaba */}
          <Cristal suave radio={13} style={{ marginTop: 10 }}>
            {/* texto principal (blanco en oscuro) y 600: sobre el cristal, el gris no se leía */}
            <Animated.Text
              key={linea}
              entering={quieto ? undefined : FadeIn.duration(180)}
              accessibilityLiveRegion="polite"
              numberOfLines={1}
              style={{ fontSize: 13, lineHeight: 18, color: c.acento ? t.acc : t.t1, fontWeight: "600", paddingHorizontal: 12, paddingVertical: 4 }}
            >
              {linea}
            </Animated.Text>
          </Cristal>
          </Animated.View>
        ) : null}
      </View>
    </View>
    </>
  );
}

/** Cabecera de las pantallas empujadas: «‹» pegado al borde seguro y la banda de las listas (M-04). */
/** memo: el estado del chat llega como texto; un token que no lo cambia no repinta la cabecera. */
export const Cabecera = memo(CabeceraBase);

export function CabeceraEmpujada() {
  const ins = useSafeAreaInsets();
  const nav = useNav();
  const alto = ins.top + CROMO.botones + CROMO.fundido;
  return (
    <>
      <VeloArriba alto={alto} opaco={ins.top + CROMO.botones} />
      <OlasCabecera alto={alto} />
      <View style={{ position: "absolute", top: ins.top, left: 16, zIndex: 20 }}>
        <BotonCirculo n="back" label="Volver" onPress={() => nav.goBack()} />
      </View>
    </>
  );
}
