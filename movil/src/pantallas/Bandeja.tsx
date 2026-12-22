/**
 * Bandeja v3, dirección B «Primero lo importante» (maqueta `docs/lasecre/maquetas/bandeja-v3.html`).
 *
 * - Todo con aire: tarjetas con margen y borde; nada pegado a los bordes, «El resto» incluido.
 * - Búsqueda siempre visible y local: resultados mientras escribes, agrupados y con la coincidencia
 *   marcada. Desde el teclado se convierte en pregunta a la secre, con la respuesta en streaming
 *   arriba y las fuentes debajo, en la misma hoja.
 * - Pastillas (Sin leer · Piden respuesta · Hoy · Universidad · Vigilando) y la hoja de filtros, que
 *   dice cuántas coinciden y deja «Guardar como pastilla».
 * - En claro, fondo gris con tarjetas blancas (`conFondoGris`).
 *
 * La lógica es pura (`estado/bandejaVista.ts`, `estado/busqueda.ts`); aquí solo se pinta. Demo y
 * real pintan lo mismo: cambia de dónde salen los avisos (`useFuenteDemo` / `useFuenteReal`).
 */
import AsyncStorage from "@react-native-async-storage/async-storage";
import { fetch as fetchExpo } from "expo/fetch";
import * as Haptics from "expo-haptics";
import { memo, useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import {
  ActivityIndicator,
  Alert,
  Keyboard,
  KeyboardAvoidingView,
  Modal,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
  type StyleProp,
  type ViewStyle,
} from "react-native";
import { GestureDetector, usePanGesture } from "react-native-gesture-handler";
import Animated, { Easing, FadeIn, FadeOut, LayoutAnimationConfig, LinearTransition, useAnimatedScrollHandler, useAnimatedStyle, useReducedMotion, useSharedValue, withSpring, withTiming } from "react-native-reanimated";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { scheduleOnRN } from "react-native-worklets";

import { preguntarBandeja, SinPreguntar, type FetchPost } from "../api/preguntar";
import type { AccionAviso, AvisoApi, PlazoApi } from "../api/tipos";
import { avisosDemo, plazosDemo, respuestaDemo } from "../datos/bandejaDemo";
import { horaCorta } from "../estado/adaptar";
import { alCambioApp, alDeshecho } from "../estado/cambiosApp";
import { principalAviso, textoHecho } from "../estado/bandeja";
import {
  alternarEn,
  CLAVE_PASTILLAS,
  elementoDeAviso,
  filtrar,
  hojaFiltros,
  leerPastillas,
  mismaSeleccion,
  nuevaPastilla,
  pastillasVisibles,
  SIN_FILTRO,
  subtituloTemas,
  vacia,
  vistaImportancia,
  vistaTemas,
  type Elemento,
  type Origen,
  type Pastilla,
  type Seleccion,
  fechaFila,
} from "../estado/bandejaVista";
import {
  buscar,
  CLAVE_RECIENTES,
  esPregunta,
  leerRecientes,
  marcar,
  nuevaRespuesta,
  recordarBusqueda,
  reducirRespuesta,
  sugerencias,
  type EventoRespuesta,
  type Respuesta,
  type Resultado,
} from "../estado/busqueda";
import { useDemo } from "../estado/demo";
import { useModo } from "../estado/modo";
import { useAccionesPestana, usePestana } from "../estado/pestana";
import { useAccionesChatReal, useAvisos, useClienteReal, usePlazos } from "../estado/real";
import { TemaLocal, useApariencia, useTema, useTemaPantalla } from "../tema/apariencia";
import { conFondoGris, CROMO, extraBandeja, type Tema } from "../tema/tokens";
import { Vacio, VeloAbajo, VeloArriba, toque } from "../ui/base";
import { useAviso } from "../ui/aviso";
import { deslizamientoFila, resuelveAlSoltar } from "../ui/geometria";
import { Icono, type NombreIcono } from "../ui/Icono";
import { Markdown } from "../ui/Markdown";
import { analizar } from "../ui/markdown";
import { AtentaFija } from "../ui/Atenta";
import { SecreFija } from "../ui/Secre";
import { HojaAviso, useAccionesAviso } from "./AvisoHoja";
import { useTirarParaRecargar } from "./comun";

type Avisar = (texto: string, deshacer?: () => void) => void;
type Actuar = (a: AvisoApi, x: AccionAviso | "naru" | "web") => Promise<void>;

/** De dónde salen los avisos y qué se hace con ellos. Demo y real dan lo mismo. */
type Fuente = {
  avisos: AvisoApi[] | null;
  plazos: PlazoApi[];
  cargando: boolean;
  error: string | null;
  recargar?: () => Promise<void>;
  ahora: Date;
  actuar: Actuar;
  leer: (id: string) => void;
  /** Lanza la pregunta; devuelve cómo pararla. */
  preguntar: (q: string, alEvento: (e: EventoRespuesta) => void) => () => void;
};

/* ---------- curvas: con peso, sin golpe ---------- */

const SUAVE = Easing.bezier(0.25, 0.1, 0.25, 1);
const MUELLE = { damping: 22, stiffness: 180, mass: 1 } as const;

/** Los del núcleo tienen su icono; lo de un módulo (`otro`), un globo. */
const ICONO_ORIGEN: Record<Origen, NombreIcono> = {
  correo: "env",
  mensajes: "mensaje",
  calendario: "cal",
  sistema: "srv",
  otro: "globe",
};

const uid = () => `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;

/* ---------- piezas ---------- */

/** Tarjeta de la Bandeja: margen, borde fino, sombra suave en claro. */
function Caja({ children, style }: { children: ReactNode; style?: StyleProp<ViewStyle> }) {
  const t = useTema();
  const x = extraBandeja(t);
  return (
    <View style={[{ marginHorizontal: 16, backgroundColor: t.card, borderRadius: 20, borderWidth: 1, borderColor: x.borde, borderCurve: "continuous" }, x.sombra, style]}>
      {children}
    </View>
  );
}

function Marcado({ texto, q, style, color, lineas = 1 }: { texto: string; q: string; style: object; color: string; lineas?: number }) {
  const t = useTema();
  const x = extraBandeja(t);
  return (
    <Text numberOfLines={lineas} style={[style, { color }]}>
      {marcar(texto, q).map((tr, i) =>
        tr.marca ? (
          <Text key={i} style={{ backgroundColor: x.marca, color: t.t1, fontWeight: "600" }}>
            {tr.t}
          </Text>
        ) : (
          tr.t
        ),
      )}
    </Text>
  );
}

/** El segmentado de 40 pt: el pulgar se desliza con muelle amortiguado, sin rebote. */
function Segmento({ opciones, sel, alCambiar }: { opciones: readonly string[]; sel: number; alCambiar: (i: number) => void }) {
  const t = useTema();
  const x = extraBandeja(t);
  const [anchos, setAnchos] = useState<number[]>([]);
  const pos = useSharedValue(0);
  const ancho = useSharedValue(0);
  const quieto = useReducedMotion();
  useEffect(() => {
    if (anchos.length !== opciones.length) return;
    const izq = anchos.slice(0, sel).reduce((a, b) => a + b, 0);
    const w = anchos[sel] ?? 0;
    if (quieto || ancho.value === 0) {
      pos.value = izq;
      ancho.value = w;
    } else {
      pos.value = withSpring(izq, MUELLE);
      ancho.value = withSpring(w, MUELLE);
    }
  }, [anchos, sel, opciones.length, pos, ancho, quieto]);
  const pulgar = useAnimatedStyle(() => ({ width: ancho.value, transform: [{ translateX: pos.value }] }));
  return (
    <View accessibilityRole="tablist" style={{ flexDirection: "row", height: 40, padding: 3, borderRadius: 20, backgroundColor: x.carril, borderWidth: 1, borderColor: x.borde }}>
      <Animated.View
        style={[
          { position: "absolute", top: 3, bottom: 3, left: 3, borderRadius: 17, backgroundColor: x.pulgar },
          t.modo === "claro" ? { shadowColor: "#111112", shadowOpacity: 0.12, shadowRadius: 4, shadowOffset: { width: 0, height: 1 } } : null,
          pulgar,
        ]}
      />
      {opciones.map((o, i) => (
        <Pressable
          key={o}
          accessibilityRole="tab"
          accessibilityState={{ selected: i === sel }}
          hitSlop={{ top: 4, bottom: 4 }}
          onLayout={(e) => {
            const w = e.nativeEvent.layout.width;
            setAnchos((prev) => {
              const n = [...prev];
              n[i] = w;
              return n;
            });
          }}
          onPress={() => {
            if (i === sel) return;
            toque();
            alCambiar(i);
          }}
          style={{ paddingHorizontal: 16, justifyContent: "center" }}
        >
          <Text style={{ fontSize: 15, lineHeight: 20, fontWeight: "600", color: i === sel ? t.t1 : t.t2 }}>{o}</Text>
        </Pressable>
      ))}
    </View>
  );
}

/** Una pastilla de 38 pt. Encendida, rellena. */
function PastillaVista({
  nombre,
  cuenta,
  on,
  icono,
  onPress,
  onLongPress,
  alMedir,
}: {
  nombre: string;
  cuenta?: number;
  on: boolean;
  icono?: NombreIcono;
  onPress: () => void;
  onLongPress?: () => void;
  alMedir?: (x: number) => void;
}) {
  const t = useTema();
  const x = extraBandeja(t);
  return (
    <Pressable
      onLayout={alMedir ? (ev) => alMedir(ev.nativeEvent.layout.x) : undefined}
      accessibilityRole="button"
      accessibilityState={{ selected: on }}
      accessibilityLabel={cuenta === undefined ? nombre : `${nombre}, ${cuenta}`}
      onPress={() => {
        toque();
        onPress();
      }}
      onLongPress={onLongPress}
      style={({ pressed }) => [
        {
          height: 38,
          paddingHorizontal: 15,
          borderRadius: 19,
          flexDirection: "row",
          alignItems: "center",
          gap: 6,
          backgroundColor: on ? t.btn1 : t.chip,
          borderWidth: 1,
          borderColor: on ? t.btn1 : x.borde,
          opacity: pressed ? 0.75 : 1,
        },
        on ? null : x.sombra,
      ]}
    >
      {icono ? <Icono n={icono} size={16} color={on ? t.btn1T : t.t1} /> : null}
      <Text style={{ fontSize: 15, lineHeight: 20, fontWeight: "500", color: on ? t.btn1T : t.t1 }}>{nombre}</Text>
      {cuenta === undefined ? null : <Text style={{ fontSize: 15, lineHeight: 20, color: on ? t.btn1T : t.t2, opacity: on ? 0.7 : 1, fontVariant: ["tabular-nums"] }}>{cuenta}</Text>}
    </Pressable>
  );
}

/** Deslizar a la izquierda para «Hecho» o «Archivar»; corre en el hilo de UI. */
function Deslizable({ etiqueta, onResolver, fondo, children }: { etiqueta: string | null; onResolver: () => void; fondo: string; children: ReactNode }) {
  const t = useTema();
  const x = useSharedValue(0);
  const activo = useSharedValue(0);
  const umbral = useSharedValue(0);
  const pan = usePanGesture({
    activeOffsetX: -12,
    failOffsetY: [-10, 10],
    enabled: !!etiqueta,
    onActivate: () => {
      activo.value = 1;
    },
    onUpdate: (ev) => {
      x.value = deslizamientoFila(ev.translationX);
      const pasa = resuelveAlSoltar(ev.translationX) ? 1 : 0;
      if (pasa !== umbral.value) {
        umbral.value = pasa;
        if (pasa) scheduleOnRN(toque);
      }
    },
    onDeactivate: (ev) => {
      activo.value = 0;
      if (resuelveAlSoltar(ev.translationX)) {
        x.value = withTiming(-420, { duration: 220, easing: SUAVE });
        scheduleOnRN(onResolver);
      } else x.value = withSpring(0, MUELLE);
    },
  });
  const frente = useAnimatedStyle(() => ({ backgroundColor: activo.value || x.value < 0 ? fondo : "transparent", transform: [{ translateX: x.value }] }));
  const detras = useAnimatedStyle(() => ({ opacity: Math.min(1, -x.value / 60) }));
  if (!etiqueta) return <>{children}</>;
  return (
    <View style={{ overflow: "hidden" }}>
      <Animated.View
        pointerEvents="none"
        style={[{ position: "absolute", inset: 0, backgroundColor: t.btn1, flexDirection: "row", justifyContent: "flex-end", alignItems: "center", gap: 6, paddingRight: 20 }, detras]}
      >
        <Icono n={etiqueta === "Hecho" ? "ok" : "eyeoff"} size={20} color={t.btn1T} />
        <Text style={{ color: t.btn1T, fontWeight: "600", fontSize: 15 }}>{etiqueta}</Text>
      </Animated.View>
      <GestureDetector gesture={pan}>
        <Animated.View style={frente}>{children}</Animated.View>
      </GestureDetector>
    </View>
  );
}

const etiquetaRapida = (e: Elemento) => {
  const p = principalAviso(e.aviso);
  return p === "hecho" ? "Hecho" : p === "archivar" ? "Archivar" : null;
};

/*
 * Lo que se recoloca al resolver o abrir algo: corto y sin muelle (rendimiento, 2026-12-20; el
 * muelle de antes tardaba medio segundo en asentarse y recalculaba la lista entera cuadro a cuadro).
 * Al filtrar o cambiar de vista la lista se cambia de golpe, sin transiciones (`LayoutAnimationConfig`).
 */
const RECOLOCA = LinearTransition.duration(180).easing(Easing.out(Easing.quad));

/* ---------- «Para ti» ---------- */

const TarjetaParaTi = memo(function TarjetaParaTi({
  e,
  ahora,
  abrir,
  actuar,
}: {
  e: Elemento;
  ahora: Date;
  abrir: (e: Elemento) => void;
  actuar: Actuar;
}) {
  const t = useTema();
  const caliente = !!e.vence || e.urgente;
  const icono: NombreIcono | null = caliente ? null : e.pideRespuesta ? "responder" : e.vigilando ? "eye" : ICONO_ORIGEN[e.origen];
  return (
    <Animated.View entering={FadeIn.duration(220)} exiting={FadeOut.duration(180)} layout={RECOLOCA} style={{ marginBottom: 10 }}>
      <Caja style={{ overflow: "hidden" }}>
        <Deslizable etiqueta={etiquetaRapida(e)} fondo={t.card} onResolver={() => void actuar(e.aviso, principalAviso(e.aviso) ?? "hecho")}>
          <Pressable
            accessibilityRole="button"
            accessibilityLabel={[e.motivo, e.asunto, e.detalle].filter(Boolean).join(". ")}
            accessibilityHint="Abre el aviso entero."
            onPress={() => abrir(e)}
            style={({ pressed }) => ({ flexDirection: "row", gap: 10, alignItems: "center", paddingVertical: 13, paddingLeft: 16, paddingRight: 12, opacity: pressed ? 0.7 : 1 })}
          >
            <View style={{ flex: 1, minWidth: 0 }}>
              {e.motivo ? (
                <View style={{ flexDirection: "row", alignItems: "center", gap: 5, marginBottom: 3 }}>
                  {caliente ? <View style={{ width: 7, height: 7, borderRadius: 4, backgroundColor: t.hot }} /> : icono ? <Icono n={icono} size={13} color={t.t2} /> : null}
                  <Text numberOfLines={1} style={{ fontSize: 12, lineHeight: 16, fontWeight: "600", color: t.t2, flex: 1 }}>
                    {e.motivo}
                  </Text>
                </View>
              ) : null}
              <Text numberOfLines={1} style={{ fontSize: 16, lineHeight: 21, fontWeight: "600", color: t.t1 }}>
                {e.asunto}
              </Text>
              {e.detalle ? (
                <Text numberOfLines={1} style={{ fontSize: 14, lineHeight: 19, color: t.t2, marginTop: 1 }}>
                  {e.detalle}
                </Text>
              ) : null}
              {e.pideRespuesta ? (
                <View style={{ flexDirection: "row", gap: 8, marginTop: 11 }}>
                  <Pressable
                    accessibilityRole="button"
                    onPress={() => {
                      toque();
                      void actuar(e.aviso, "naru");
                    }}
                    style={({ pressed }) => ({ height: 34, paddingLeft: 8, paddingRight: 14, borderRadius: 17, backgroundColor: t.btn1, flexDirection: "row", alignItems: "center", gap: 6, opacity: pressed ? 0.8 : 1 })}
                  >
                    <View style={{ width: 20, height: 20, borderRadius: 10, overflow: "hidden", backgroundColor: t.btn1 }}>
                      <SecreInvertida size={20} />
                    </View>
                    <Text style={{ fontSize: 15, fontWeight: "600", color: t.btn1T }}>Pásaselo a la secre</Text>
                  </Pressable>
                  <Pressable
                    accessibilityRole="button"
                    onPress={() => {
                      toque();
                      void actuar(e.aviso, "responder");
                    }}
                    style={({ pressed }) => ({ height: 34, paddingHorizontal: 14, borderRadius: 17, backgroundColor: t.btn2, justifyContent: "center", opacity: pressed ? 0.8 : 1 })}
                  >
                    <Text style={{ fontSize: 15, fontWeight: "600", color: t.t1 }}>Responder</Text>
                  </Pressable>
                </View>
              ) : null}
            </View>
            {e.pideRespuesta ? null : (
              <View style={{ width: 32, height: 32, borderRadius: 16, backgroundColor: t.btn2, alignItems: "center", justifyContent: "center" }}>
                <Icono n="chev" size={16} color={t.t2} />
              </View>
            )}
          </Pressable>
        </Deslizable>
      </Caja>
    </Animated.View>
  );
});

/** La cara de la secre sobre el botón principal: con los colores del botón, para que se lea. */
function SecreInvertida({ size }: { size: number }) {
  const t = useTema();
  return <AtentaFija gesto="reposo" size={size} cuerpo={t.btn1T} cara={t.btn1} />;
}

/* ---------- «El resto» ---------- */

const FilaResto = memo(function FilaResto({ e, ahora, primera, abrir, actuar }: { e: Elemento; ahora: Date; primera: boolean; abrir: (e: Elemento) => void; actuar: Actuar }) {
  const t = useTema();
  const nuevo = !e.leido;
  const fecha = fechaFila(e.cuando, ahora);
  return (
    <Deslizable etiqueta={etiquetaRapida(e)} fondo={t.card} onResolver={() => void actuar(e.aviso, principalAviso(e.aviso) ?? "hecho")}>
      <Pressable
        accessibilityRole="button"
        accessibilityLabel={[nuevo ? "Sin leer" : null, e.quien, e.asunto, e.cuando ? horaCorta(e.cuando.toISOString(), ahora) : null].filter(Boolean).join(". ")}
        onPress={() => abrir(e)}
        style={({ pressed }) => ({ flexDirection: "row", gap: 12, alignItems: "flex-start", paddingVertical: 12, paddingHorizontal: 14, opacity: pressed ? 0.6 : 1 })}
      >
        {primera ? null : <View style={{ position: "absolute", left: 44, right: 0, top: 0, height: StyleSheet.hairlineWidth * 2, backgroundColor: t.sep }} />}
        <View style={{ width: 18, height: 20, alignItems: "center", justifyContent: "center" }}>
          <Icono n={ICONO_ORIGEN[e.origen]} size={18} color={t.t2} />
        </View>
        <View style={{ flex: 1, minWidth: 0 }}>
          <View style={{ flexDirection: "row", alignItems: "center", gap: 8 }}>
            <Text numberOfLines={1} style={{ flex: 1, fontSize: 15, lineHeight: 20, fontWeight: nuevo ? "600" : "500", color: nuevo ? t.t1 : t.t2 }}>
              {e.quien}
            </Text>
            {nuevo ? <View style={{ width: 8, height: 8, borderRadius: 4, backgroundColor: t.t1 }} /> : null}
            {fecha.lado ? <Text style={{ minWidth: 38, textAlign: "right", fontSize: 13, lineHeight: 20, color: t.t2, fontVariant: ["tabular-nums"] }}>{fecha.lado}</Text> : null}
          </View>
          <Text numberOfLines={1} style={{ fontSize: 15, lineHeight: 20, color: nuevo ? t.t1 : t.t2 }}>
            {e.asunto}
          </Text>
          {e.detalle && !e.importante ? (
            <Text numberOfLines={1} style={{ fontSize: 13, lineHeight: 18, color: t.t2, marginTop: 1 }}>
              {e.detalle}
            </Text>
          ) : null}
          {fecha.debajo ? <Text style={{ fontSize: 13, lineHeight: 18, color: t.t2, marginTop: 1 }}>{fecha.debajo}</Text> : null}
        </View>
      </Pressable>
    </Deslizable>
  );
});

function CabeceraGrupo({ titulo, derecha, arriba = 16, accion }: { titulo: string; derecha?: string; arriba?: number; accion?: { texto: string; hacer: () => void } }) {
  const t = useTema();
  return (
    <View style={{ flexDirection: "row", justifyContent: "space-between", alignItems: "center", paddingTop: arriba, paddingBottom: 8, paddingHorizontal: 20 }}>
      <Text accessibilityRole="header" style={{ fontSize: 13, lineHeight: 18, fontWeight: "600", color: t.t2 }}>
        {titulo}
      </Text>
      {accion ? (
        <Pressable accessibilityRole="button" onPress={accion.hacer} hitSlop={10}>
          <Text style={{ fontSize: 13, lineHeight: 18, fontWeight: "600", color: t.t1 }}>{accion.texto}</Text>
        </Pressable>
      ) : derecha ? (
        <Text style={{ fontSize: 13, lineHeight: 18, fontWeight: "600", color: t.t2 }}>{derecha}</Text>
      ) : null}
    </View>
  );
}

/* ---------- «Por tema» ---------- */

function BloqueTemaVista({
  tema,
  meta,
  caliente,
  filas,
  mas,
  abierto,
  ahora,
  abrir,
  alternar,
}: {
  tema: string;
  meta: string;
  caliente: boolean;
  filas: Elemento[];
  mas: number;
  abierto: boolean;
  ahora: Date;
  abrir: (e: Elemento) => void;
  alternar: () => void;
}) {
  const t = useTema();
  const fila = (k: string, primera: boolean, hijos: ReactNode, onPress: () => void, label: string) => (
    <Pressable key={k} accessibilityRole="button" accessibilityLabel={label} onPress={onPress} style={({ pressed }) => ({ minHeight: 44, flexDirection: "row", alignItems: "center", gap: 12, paddingHorizontal: 16, opacity: pressed ? 0.6 : 1 })}>
      {primera ? null : <View style={{ position: "absolute", left: 46, right: 0, top: 0, height: StyleSheet.hairlineWidth * 2, backgroundColor: t.sep }} />}
      {hijos}
    </Pressable>
  );
  return (
    <Animated.View layout={RECOLOCA} style={{ marginBottom: 12 }}>
      <Caja style={{ overflow: "hidden" }}>
        <View style={{ flexDirection: "row", alignItems: "center", gap: 8, paddingTop: 13, paddingBottom: 5, paddingHorizontal: 16 }}>
          <Text accessibilityRole="header" numberOfLines={1} style={{ flex: 1, fontSize: 17, lineHeight: 22, fontWeight: "600", color: t.t1 }}>
            {tema}
          </Text>
          {meta ? (
            <View style={{ flexDirection: "row", alignItems: "center", gap: 6 }}>
              {caliente ? <View style={{ width: 7, height: 7, borderRadius: 4, backgroundColor: t.hot }} /> : null}
              <Text style={{ fontSize: 13, lineHeight: 18, color: t.t2 }}>{meta}</Text>
            </View>
          ) : null}
        </View>
        {filas.map((e, i) => {
          const fecha = fechaFila(e.cuando, ahora);
          return fila(
            e.id,
            i === 0,
            <>
              <Icono n={ICONO_ORIGEN[e.origen]} size={18} color={t.t2} />
              <View style={{ flex: 1, minWidth: 0 }}>
                <Text numberOfLines={1} style={{ fontSize: 15, lineHeight: 20, color: e.leido ? t.t2 : t.t1, fontWeight: e.leido ? "400" : "500" }}>
                  {e.asunto}
                </Text>
                {fecha.debajo ? <Text style={{ fontSize: 13, lineHeight: 18, color: t.t2 }}>{fecha.debajo}</Text> : null}
              </View>
              <Text style={{ fontSize: 13, lineHeight: 18, color: t.t2, fontVariant: ["tabular-nums"] }}>{fecha.lado}</Text>
            </>,
            () => abrir(e),
            [e.leido ? null : "Sin leer", e.asunto].filter(Boolean).join(". "),
          );
        })}
        {mas > 0 || abierto
          ? fila(
              "mas",
              false,
              <>
                <View style={{ width: 18 }} />
                <Text style={{ flex: 1, fontSize: 15, lineHeight: 20, fontWeight: "500", color: t.t1 }}>{abierto ? "Ver menos" : "Ver más"}</Text>
                {abierto ? null : <Text style={{ fontSize: 13, color: t.t2, fontVariant: ["tabular-nums"] }}>{mas}</Text>}
                <View style={{ transform: [{ rotate: abierto ? "-90deg" : "0deg" }] }}>
                  <Icono n="chev" size={15} color={t.t3} />
                </View>
              </>,
              () => {
                toque();
                alternar();
              },
              abierto ? `Ver menos de ${tema}` : `Ver ${mas} más de ${tema}`,
            )
          : null}
      </Caja>
    </Animated.View>
  );
}

/* ---------- campo de búsqueda (fijo arriba) ---------- */

function CampoBusqueda({ alAbrir, alFiltros, filtrando }: { alAbrir: () => void; alFiltros: () => void; filtrando: boolean }) {
  const t = useTema();
  const x = extraBandeja(t);
  return (
    <View style={[{ height: 48, borderRadius: 24, backgroundColor: t.chip, borderWidth: 1, borderColor: x.borde, flexDirection: "row", alignItems: "center" }, x.sombra]}>
      <Pressable
        accessibilityRole="search"
        accessibilityLabel="Busca o pregúntale a la secre"
        onPress={alAbrir}
        style={{ flex: 1, height: 48, flexDirection: "row", alignItems: "center", gap: 9, paddingLeft: 12 }}
      >
        <SecreFija pose="reposo" size={26} />
        <Text numberOfLines={1} style={{ flex: 1, fontSize: 17, color: t.t2 }}>
          Busca o pregúntale a la secre
        </Text>
      </Pressable>
      <View style={{ width: 1, height: 22, backgroundColor: t.sep }} />
      <Pressable
        accessibilityRole="button"
        accessibilityLabel={filtrando ? "Filtros, hay filtros puestos" : "Filtros"}
        onPress={() => {
          toque();
          alFiltros();
        }}
        style={{ width: 52, height: 48, alignItems: "center", justifyContent: "center" }}
      >
        <Icono n="filtros" size={22} color={t.t1} />
        {filtrando ? <View style={{ position: "absolute", top: 11, right: 13, width: 8, height: 8, borderRadius: 4, backgroundColor: t.btn1, borderWidth: 1.5, borderColor: t.chip }} /> : null}
      </Pressable>
    </View>
  );
}

/* ---------- la búsqueda abierta: resultados mientras escribes y pregunta a la secre ---------- */

function FilaResultado({ r, q, ahora, primera, onPress }: { r: Resultado; q: string; ahora: Date; primera: boolean; onPress: () => void }) {
  const t = useTema();
  const icono: NombreIcono = r.tipo === "plazo" ? "book" : ICONO_ORIGEN[(r.origen as Origen) in ICONO_ORIGEN ? (r.origen as Origen) : "otro"];
  const fecha = r.tipo === "plazo" ? fechaFila(r.cuando, ahora) : { lado: "", debajo: "" };
  const vence = fecha.lado;
  const meta = r.tipo === "aviso" && r.cuando ? `${r.meta} · ${horaCorta(r.cuando.toISOString(), ahora).replace(/^El /, "el ")}` : r.meta;
  return (
    <Pressable accessibilityRole="button" onPress={onPress} style={({ pressed }) => ({ flexDirection: "row", gap: 12, alignItems: "flex-start", paddingVertical: 12, paddingHorizontal: 14, opacity: pressed ? 0.6 : 1 })}>
      {primera ? null : <View style={{ position: "absolute", left: 44, right: 0, top: 0, height: StyleSheet.hairlineWidth * 2, backgroundColor: t.sep }} />}
      <View style={{ width: 18, height: 20, alignItems: "center", justifyContent: "center" }}>
        <Icono n={icono} size={18} color={t.t2} />
      </View>
      <View style={{ flex: 1, minWidth: 0 }}>
        <Marcado texto={r.titulo} q={q} style={{ fontSize: 15, lineHeight: 20 }} color={t.t1} />
        <Marcado texto={meta} q={q} style={{ fontSize: 13, lineHeight: 18, marginTop: 1 }} color={t.t2} />
        {fecha.debajo ? <Text style={{ fontSize: 13, lineHeight: 18, color: t.t2, marginTop: 1 }}>{fecha.debajo.replace(/^El /, "Vence el ")}</Text> : null}
      </View>
      {vence ? <Text style={{ fontSize: 13, lineHeight: 20, color: t.t2 }}>{vence}</Text> : null}
    </Pressable>
  );
}

function TarjetaRespuesta({ r, alParar }: { r: Respuesta; alParar: () => void }) {
  const t = useTema();
  const bloques = useMemo(() => analizar(r.texto), [r.texto]);
  const vivo = r.estado === "pensando" || r.estado === "escribiendo";
  return (
    <Caja style={{ paddingTop: 12, paddingBottom: 14, paddingHorizontal: 16 }}>
      <View style={{ flexDirection: "row", alignItems: "center", gap: 8, marginBottom: 8 }}>
        <SecreFija pose={vivo ? "trabajando" : "reposo"} size={24} />
        <Text style={{ flex: 1, fontSize: 13, lineHeight: 18, fontWeight: "600", color: t.t2 }}>{vivo && !r.texto ? "La secre está mirando…" : "La secre"}</Text>
        {vivo ? (
          <Pressable accessibilityRole="button" accessibilityLabel="Parar la respuesta" onPress={alParar} style={{ height: 28, paddingLeft: 7, paddingRight: 10, borderRadius: 14, backgroundColor: t.btn2, flexDirection: "row", alignItems: "center", gap: 4 }}>
            <Icono n="stop" size={14} color={t.t1} />
            <Text style={{ fontSize: 13, fontWeight: "600", color: t.t1 }}>Parar</Text>
          </Pressable>
        ) : null}
      </View>
      {r.texto ? (
        <Animated.View entering={FadeIn.duration(220)} accessibilityLiveRegion="polite">
          <Markdown bloques={bloques} color={t.t1} />
        </Animated.View>
      ) : (
        <ActivityIndicator color={t.t2} style={{ alignSelf: "flex-start", marginVertical: 4 }} />
      )}
      {r.estado === "parada" ? <Text style={{ fontSize: 13, color: t.t2, marginTop: 6 }}>Parada.</Text> : null}
      {r.estado === "error" ? <Text style={{ fontSize: 14, color: t.hot, marginTop: 6 }}>{r.error}</Text> : null}
    </Caja>
  );
}

function Busqueda({
  visible,
  alCerrar,
  elementos,
  plazos,
  ahora,
  pastillas,
  alPastilla,
  abrir,
  abrirPlazo,
  preguntar,
  hoja,
}: {
  visible: boolean;
  alCerrar: () => void;
  elementos: readonly Elemento[];
  plazos: readonly PlazoApi[];
  ahora: Date;
  pastillas: { id: string; nombre: string; cuenta: number }[];
  alPastilla: (id: string) => void;
  abrir: (e: Elemento) => void;
  abrirPlazo: () => void;
  preguntar: Fuente["preguntar"];
  /** la hoja del aviso abierto desde la búsqueda: va dentro de su modal para subir encima */
  hoja?: ReactNode;
}) {
  const t = useTema();
  const x = extraBandeja(t);
  const ins = useSafeAreaInsets();
  const [q, setQ] = useState("");
  const [recientes, setRecientes] = useState<string[]>([]);
  const [resp, setResp] = useState<Respuesta | null>(null);
  const parar = useRef<(() => void) | null>(null);
  const campo = useRef<React.ComponentRef<typeof TextInput>>(null);
  useEffect(() => {
    AsyncStorage.getItem(CLAVE_RECIENTES)
      .then((v) => setRecientes(leerRecientes(v)))
      .catch(() => {});
  }, []);
  useEffect(() => {
    if (!visible) {
      parar.current?.();
      parar.current = null;
      setResp(null);
      setQ("");
    }
  }, [visible]);
  const recordar = (texto: string) => {
    const n = recordarBusqueda(recientes, texto);
    setRecientes(n);
    AsyncStorage.setItem(CLAVE_RECIENTES, JSON.stringify(n)).catch(() => {});
  };
  const grupos = useMemo(() => buscar(elementos, plazos, q), [elementos, plazos, q]);
  const sug = useMemo(() => sugerencias(elementos), [elementos]);
  const porId = useMemo(() => {
    const m = new Map<string, Resultado>();
    for (const e of elementos) m.set(e.id, { id: e.id, tipo: "aviso", titulo: e.asunto, meta: e.quien, cuando: e.cuando, origen: e.origen, elemento: e });
    for (const p of plazos) m.set(p.id, { id: p.id, tipo: "plazo", titulo: p.titulo, meta: [p.fuente_nombre, p.asignatura_corta || p.asignatura, p.nota].filter(Boolean).join(" · "), cuando: p.fecha ? new Date(p.fecha) : null, origen: p.origen, plazo: p });
    return m;
  }, [elementos, plazos]);

  const lanzar = (pregunta: string) => {
    const pq = pregunta.trim();
    if (!pq) return;
    Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Medium).catch(() => {});
    parar.current?.();
    setQ(pq);
    recordar(pq);
    Keyboard.dismiss();
    setResp(nuevaRespuesta(pq));
    parar.current = preguntar(pq, (ev) => setResp((r) => (r ? reducirRespuesta(r, ev) : r)));
  };
  const pararYa = () => {
    parar.current?.();
    parar.current = null;
    setResp((r) => (r ? reducirRespuesta(r, { tipo: "parar" }) : r));
  };
  const tocar = (r: Resultado) => {
    if (q.trim()) recordar(q);
    // el aviso sube encima de la búsqueda, sin esperar a que se cierre (`hoja`); al cerrarlo vuelves a los resultados
    if (r.elemento) abrir(r.elemento);
    else {
      alCerrar();
      abrirPlazo();
    }
  };

  const fuentes = resp ? resp.fuentes.map((id) => porId.get(id)).filter((r): r is Resultado => !!r) : [];
  const fila = (texto: string, icono: ReactNode, onPress: () => void, primera: boolean, derecha?: ReactNode) => (
    <Pressable key={texto} accessibilityRole="button" onPress={onPress} style={({ pressed }) => ({ flexDirection: "row", alignItems: "center", gap: 12, paddingVertical: 12, paddingHorizontal: 14, opacity: pressed ? 0.6 : 1 })}>
      {primera ? null : <View style={{ position: "absolute", left: 44, right: 0, top: 0, height: StyleSheet.hairlineWidth * 2, backgroundColor: t.sep }} />}
      <View style={{ width: 20, alignItems: "center" }}>{icono}</View>
      <Text numberOfLines={1} style={{ flex: 1, fontSize: 15, lineHeight: 20, color: t.t1 }}>
        {texto}
      </Text>
      {derecha}
    </Pressable>
  );

  return (
    <Modal visible={visible} animationType="fade" presentationStyle="overFullScreen" transparent onRequestClose={alCerrar}>
      <TemaLocal tema={t}>
        <KeyboardAvoidingView behavior="padding" style={{ flex: 1, backgroundColor: t.bg, paddingTop: ins.top + 4 }}>
          <View style={{ flexDirection: "row", alignItems: "flex-start", gap: 12, paddingHorizontal: 16, paddingBottom: 10 }}>
            <View style={{ flex: 1, minHeight: 44, borderRadius: 22, backgroundColor: t.chip, borderWidth: 1.5, borderColor: extraBandeja(t).aroBusqueda, flexDirection: "row", alignItems: resp ? "flex-start" : "center", gap: 8, paddingLeft: 10, paddingRight: 8, paddingVertical: resp ? 10 : 0 }}>
              <SecreFija pose="reposo" size={24} />
              <TextInput
                ref={campo}
                autoFocus
                value={q}
                onChangeText={(v) => {
                  setQ(v);
                  if (resp) {
                    parar.current?.();
                    setResp(null);
                  }
                }}
                onFocus={() => {
                  if (resp && resp.estado !== "pensando" && resp.estado !== "escribiendo") setResp(null);
                }}
                placeholder="Busca o pregunta"
                placeholderTextColor={t.t2}
                returnKeyType="search"
                multiline={!!resp}
                submitBehavior="blurAndSubmit"
                onSubmitEditing={() => {
                  if (esPregunta(q)) lanzar(q);
                  else {
                    if (q.trim()) recordar(q);
                    Keyboard.dismiss();
                  }
                }}
                accessibilityLabel="Busca o pregúntale a la secre"
                style={{ flex: 1, fontSize: 17, lineHeight: 22, color: t.t1, paddingVertical: 0 }}
              />
              {q ? (
                <Pressable
                  accessibilityRole="button"
                  accessibilityLabel="Borrar"
                  hitSlop={10}
                  onPress={() => {
                    pararYa();
                    setResp(null);
                    setQ("");
                    campo.current?.focus();
                  }}
                >
                  <View style={{ width: 19, height: 19, borderRadius: 10, backgroundColor: t.t3, alignItems: "center", justifyContent: "center", marginTop: resp ? 2 : 0 }}>
                    <Icono n="close" size={12} trazo={2.4} color={t.bg} />
                  </View>
                </Pressable>
              ) : null}
            </View>
            <Pressable accessibilityRole="button" onPress={alCerrar} style={{ height: 44, justifyContent: "center" }}>
              <Text style={{ fontSize: 17, fontWeight: "600", color: t.t1 }}>Cancelar</Text>
            </Pressable>
          </View>

          <ScrollView keyboardShouldPersistTaps="handled" keyboardDismissMode="on-drag" contentContainerStyle={{ paddingBottom: 24 }}>
            {resp ? (
              <Animated.View entering={FadeIn.duration(220)}>
                <TarjetaRespuesta r={resp} alParar={pararYa} />
                {fuentes.length ? (
                  <>
                    <CabeceraGrupo titulo="Lo que he mirado" derecha={String(fuentes.length)} arriba={20} />
                    <Caja style={{ overflow: "hidden" }}>
                      {fuentes.map((r, i) => (
                        <FilaResultado key={r.id} r={r} q="" ahora={ahora} primera={i === 0} onPress={() => tocar(r)} />
                      ))}
                    </Caja>
                  </>
                ) : null}
              </Animated.View>
            ) : q.trim() ? (
              grupos.length ? (
                grupos.map((g, gi) => (
                  <View key={g.titulo}>
                    <CabeceraGrupo titulo={g.titulo} derecha={String(g.resultados.length)} arriba={gi === 0 ? 6 : 18} />
                    <Caja style={{ overflow: "hidden" }}>
                      {g.resultados.map((r, i) => (
                        <FilaResultado key={r.id} r={r} q={q} ahora={ahora} primera={i === 0} onPress={() => tocar(r)} />
                      ))}
                    </Caja>
                  </View>
                ))
              ) : (
                <Text style={{ fontSize: 15, lineHeight: 20, color: t.t2, paddingHorizontal: 20, paddingTop: 12 }}>
                  No encuentro nada con «{q.trim()}» aquí. Pregúntaselo a la secre: mira también en lo archivado.
                </Text>
              )
            ) : (
              <>
                <ScrollView horizontal showsHorizontalScrollIndicator={false} keyboardShouldPersistTaps="handled" contentContainerStyle={{ gap: 8, paddingHorizontal: 16, paddingVertical: 4 }}>
                  {pastillas.map((p) => (
                    <PastillaVista
                      key={p.id}
                      nombre={p.nombre}
                      cuenta={p.cuenta}
                      on={false}
                      icono={p.id === "vigilando" ? "eye" : undefined}
                      onPress={() => {
                        alCerrar();
                        alPastilla(p.id);
                      }}
                    />
                  ))}
                </ScrollView>
                {recientes.length ? (
                  <>
                    <CabeceraGrupo
                      titulo="Recientes"
                      accion={{
                        texto: "Borrar",
                        hacer: () => {
                          setRecientes([]);
                          AsyncStorage.removeItem(CLAVE_RECIENTES).catch(() => {});
                        },
                      }}
                    />
                    <Caja style={{ overflow: "hidden" }}>
                      {recientes.map((r, i) =>
                        fila(
                          r,
                          <Icono n="clock" size={18} color={t.t2} />,
                          () => (esPregunta(r) ? lanzar(r) : setQ(r)),
                          i === 0,
                          <Pressable accessibilityRole="button" accessibilityLabel={`Poner «${r}» en el campo`} hitSlop={8} onPress={() => setQ(r)}>
                            <View style={{ transform: [{ rotate: "-135deg" }] }}>
                              <Icono n="up" size={18} color={t.t3} />
                            </View>
                          </Pressable>,
                        ),
                      )}
                    </Caja>
                  </>
                ) : null}
                <CabeceraGrupo titulo="Pregúntale" arriba={18} />
                <Caja style={{ overflow: "hidden" }}>{sug.map((s, i) => fila(s, <SecreFija pose="reposo" size={20} />, () => lanzar(s), i === 0))}</Caja>
              </>
            )}
          </ScrollView>

          {q.trim() && !resp ? (
            <Animated.View entering={FadeIn.duration(180)} style={{ paddingHorizontal: 16, paddingVertical: 8 }}>
              <Pressable
                accessibilityRole="button"
                accessibilityHint="Le pregunta a la secre lo que has escrito"
                onPress={() => lanzar(q)}
                style={({ pressed }) => [
                  { height: 42, borderRadius: 21, backgroundColor: t.card, borderWidth: 1, borderColor: x.borde, flexDirection: "row", alignItems: "center", gap: 8, paddingLeft: 9, paddingRight: 14, opacity: pressed ? 0.8 : 1 },
                  { shadowColor: "#000", shadowOpacity: t.modo === "claro" ? 0.12 : 0.5, shadowRadius: 18, shadowOffset: { width: 0, height: 6 } },
                ]}
              >
                <SecreFija pose="reposo" size={22} />
                <Text numberOfLines={1} style={{ flex: 1, fontSize: 15, fontWeight: "600", color: t.t1 }}>
                  Preguntar a la secre
                </Text>
                <Icono n="chev" size={16} color={t.t3} />
              </Pressable>
            </Animated.View>
          ) : null}
        </KeyboardAvoidingView>
        {hoja}
      </TemaLocal>
    </Modal>
  );
}

/* ---------- hoja de filtros ---------- */

function Chip({ nombre, cuenta, on, onPress }: { nombre: string; cuenta?: number; on: boolean; onPress: () => void }) {
  const t = useTema();
  const x = extraBandeja(t);
  return (
    <Pressable
      accessibilityRole="checkbox"
      accessibilityState={{ checked: on }}
      accessibilityLabel={cuenta === undefined ? nombre : `${nombre}, ${cuenta}`}
      onPress={() => {
        toque();
        onPress();
      }}
      style={({ pressed }) => ({
        height: 38,
        paddingHorizontal: 13,
        borderRadius: 19,
        flexDirection: "row",
        alignItems: "center",
        gap: 5,
        backgroundColor: on ? t.btn1 : t.btn2,
        borderWidth: 1,
        borderColor: on ? t.btn1 : x.borde,
        opacity: pressed ? 0.8 : cuenta === 0 && !on ? 0.5 : 1,
      })}
    >
      {on ? <Icono n="ok" size={15} trazo={2.2} color={t.btn1T} /> : null}
      <Text style={{ fontSize: 15, fontWeight: "500", color: on ? t.btn1T : t.t1 }}>{nombre}</Text>
      {cuenta === undefined ? null : <Text style={{ fontSize: 15, color: on ? t.btn1T : t.t2, opacity: on ? 0.7 : 1, fontVariant: ["tabular-nums"] }}>{cuenta}</Text>}
    </Pressable>
  );
}

function HojaFiltrosV3({
  visible,
  elementos,
  ahora,
  inicial,
  alAplicar,
  alGuardar,
  alCerrar,
}: {
  visible: boolean;
  elementos: readonly Elemento[];
  ahora: Date;
  inicial: Seleccion;
  alAplicar: (s: Seleccion) => void;
  alGuardar: (s: Seleccion) => void;
  alCerrar: () => void;
}) {
  const t = useTema();
  const ins = useSafeAreaInsets();
  const [sel, setSel] = useState(inicial);
  useEffect(() => {
    if (visible) setSel(inicial);
  }, [visible, inicial]);
  const h = useMemo(() => hojaFiltros(elementos, sel, ahora), [elementos, sel, ahora]);
  const seccion = <K extends string>(titulo: string, ops: { clave: K; nombre: string; cuenta: number; on: boolean }[], s: keyof Seleccion) =>
    ops.length ? (
      <Caja style={{ paddingHorizontal: 12, paddingTop: 12, paddingBottom: 14, marginBottom: 10 }}>
        <Text accessibilityRole="header" style={{ fontSize: 13, lineHeight: 18, fontWeight: "600", color: t.t2, marginBottom: 10, marginLeft: 4 }}>
          {titulo}
        </Text>
        <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 8 }}>
          {ops.map((o) => (
            <Chip key={o.clave} nombre={o.nombre} cuenta={o.cuenta} on={o.on} onPress={() => setSel((x) => alternarEn(x, s, o.clave as never))} />
          ))}
        </View>
      </Caja>
    ) : null;
  return (
    <Modal visible={visible} animationType="slide" presentationStyle="pageSheet" onRequestClose={alCerrar}>
      <TemaLocal tema={t}>
        <View style={{ flex: 1, backgroundColor: t.bg }}>
          <View style={{ flexDirection: "row", alignItems: "center", justifyContent: "space-between", paddingHorizontal: 8, paddingTop: 8, paddingBottom: 6 }}>
            <Pressable accessibilityRole="button" onPress={() => setSel(SIN_FILTRO)} style={{ minHeight: 44, paddingHorizontal: 12, justifyContent: "center" }}>
              <Text style={{ fontSize: 17, color: t.t2 }}>Restablecer</Text>
            </Pressable>
            <Text accessibilityRole="header" style={{ fontSize: 17, fontWeight: "600", color: t.t1 }}>
              Filtros
            </Text>
            <Pressable
              accessibilityRole="button"
              onPress={() => {
                alAplicar(sel);
                alCerrar();
              }}
              style={{ minHeight: 44, paddingHorizontal: 12, justifyContent: "center" }}
            >
              <Text style={{ fontSize: 17, fontWeight: "600", color: t.t1 }}>Listo</Text>
            </Pressable>
          </View>
          <ScrollView contentContainerStyle={{ paddingTop: 6, paddingBottom: 20 }}>
            {seccion("Origen", h.origenes, "origenes")}
            {seccion("Tema", h.temas, "temas")}
            {seccion("Estado", h.estados, "estados")}
            {seccion("Cuándo", h.cuando, "cuando")}
            <Text accessibilityLiveRegion="polite" style={{ fontSize: 13, lineHeight: 18, color: t.t2, paddingHorizontal: 20, paddingTop: 4 }}>
              {h.resumen}
            </Text>
          </ScrollView>
          <View style={{ flexDirection: "row", gap: 10, paddingHorizontal: 16, paddingTop: 10, paddingBottom: Math.max(ins.bottom, 16) }}>
            <Pressable
              accessibilityRole="button"
              disabled={vacia(sel)}
              onPress={() => {
                alGuardar(sel);
                alCerrar();
              }}
              style={({ pressed }) => ({ flex: 1, height: 50, borderRadius: 25, backgroundColor: t.btn2, flexDirection: "row", alignItems: "center", justifyContent: "center", gap: 6, opacity: vacia(sel) ? 0.4 : pressed ? 0.8 : 1 })}
            >
              <Icono n="plus" size={20} color={t.t1} />
              <Text style={{ fontSize: 17, fontWeight: "600", color: t.t1 }}>Guardar como pastilla</Text>
            </Pressable>
            <Pressable
              accessibilityRole="button"
              onPress={() => {
                alAplicar(sel);
                alCerrar();
              }}
              style={({ pressed }) => ({ minWidth: 104, paddingHorizontal: 18, height: 50, borderRadius: 25, backgroundColor: t.btn1, alignItems: "center", justifyContent: "center", opacity: pressed ? 0.85 : 1 })}
            >
              <Text style={{ fontSize: 17, fontWeight: "600", color: t.btn1T }}>{`Ver ${h.total}`}</Text>
            </Pressable>
          </View>
        </View>
      </TemaLocal>
    </Modal>
  );
}

/* ---------- la pantalla ---------- */

function usePastillasPropias(): [Pastilla[], (p: Pastilla[]) => void] {
  const [propias, setPropias] = useState<Pastilla[]>([]);
  useEffect(() => {
    AsyncStorage.getItem(CLAVE_PASTILLAS)
      .then((v) => setPropias(leerPastillas(v)))
      .catch(() => {});
  }, []);
  const guardar = useCallback((p: Pastilla[]) => {
    setPropias(p);
    AsyncStorage.setItem(CLAVE_PASTILLAS, JSON.stringify(p)).catch(() => {});
  }, []);
  return [propias, guardar];
}

function BandejaV3({ f, toast, avisar }: { f: Fuente; toast: ReactNode; avisar: Avisar }) {
  const t = useTema();
  const ins = useSafeAreaInsets();
  const { setPestana } = useAccionesPestana();
  const { avisoPush } = usePestana();
  const { setAvisoPush } = useAccionesPestana();
  const [vista, setVista] = useState(0);
  const [sel, setSel] = useState<Seleccion>(SIN_FILTRO);
  const [pastilla, setPastilla] = useState<string | null>(null);
  const [temasAbiertos, setTemasAbiertos] = useState<ReadonlySet<string>>(new Set());
  const [buscando, setBuscando] = useState(false);
  const [filtrosAbiertos, setFiltrosAbiertos] = useState(false);
  const [abierto, setAbierto] = useState<string | null>(null);
  const [propias, setPropias] = usePastillasPropias();

  useEffect(() => {
    if (!avisoPush) return;
    void f.recargar?.();
    setAbierto(avisoPush);
    setAvisoPush(null);
  }, [avisoPush, f, setAvisoPush]);

  const todos = useMemo(() => f.avisos ?? [], [f.avisos]);
  const elementos = useMemo(() => todos.map((a) => elementoDeAviso(a, f.ahora)), [todos, f.ahora]);
  const filtrados = useMemo(() => filtrar(elementos, sel, f.ahora), [elementos, sel, f.ahora]);
  const conHechos = sel.estados.includes("hecho");
  const imp = useMemo(() => vistaImportancia(filtrados, f.ahora, conHechos), [filtrados, f.ahora, conHechos]);
  const temas = useMemo(() => vistaTemas(filtrados, f.ahora, temasAbiertos, conHechos), [filtrados, f.ahora, temasAbiertos, conHechos]);
  const chips = useMemo(() => pastillasVisibles(elementos, propias, f.ahora), [elementos, propias, f.ahora]);

  const abrir = useCallback(
    (e: Elemento) => {
      setAbierto(e.id);
      if (!e.leido) f.leer(e.id);
    },
    [f],
  );
  const elegirPastilla = useCallback(
    (id: string) => {
      if (pastilla === id) {
        setPastilla(null);
        setSel(SIN_FILTRO);
        return;
      }
      const p = chips.find((x) => x.id === id);
      if (!p) return;
      setPastilla(id);
      setSel(p.sel);
    },
    [pastilla, chips],
  );
  const quitarPropia = (p: Pastilla) =>
    Alert.alert(`Quitar «${p.nombre}»`, "La pastilla desaparece; los avisos se quedan como están.", [
      { text: "Cancelar", style: "cancel" },
      {
        text: "Quitar",
        style: "destructive",
        onPress: () => {
          const antes = propias;
          setPropias(propias.filter((x) => x.id !== p.id));
          if (pastilla === p.id) {
            setPastilla(null);
            setSel(SIN_FILTRO);
          }
          avisar(`He quitado «${p.nombre}».`, () => setPropias(antes));
        },
      },
    ]);

  // la pastilla activa siempre a la vista: si se acaba de guardar, está al final de la fila
  const filaPastillas = useRef<React.ComponentRef<typeof ScrollView>>(null);
  const posPastillas = useRef<Record<string, number>>({});
  const verPastilla = (x: number) => filaPastillas.current?.scrollTo({ x: Math.max(0, x - 16), animated: true });
  useEffect(() => {
    const x = pastilla ? posPastillas.current[pastilla] : undefined;
    if (x !== undefined) verPastilla(x);
  }, [pastilla]);

  /*
   * Con un filtro puesto, la pastilla activa no se pierde bajo el buscador al bajar: cuando la fila
   * de pastillas pasa por debajo, una copia se queda fija bajo el campo.
   */
  const [pastillasDebajo, setPastillasDebajo] = useState(false);
  const debajo = useSharedValue(false);
  const alScroll = useAnimatedScrollHandler({
    onScroll: (ev) => {
      const d = ev.contentOffset.y > 24;
      if (d !== debajo.value) {
        debajo.value = d;
        scheduleOnRN(setPastillasDebajo, d);
      }
    },
  });
  const refresco = useTirarParaRecargar(f.recargar, ins.top + CROMO.cabecera + 58);
  const arriba = ins.top + CROMO.cabecera + 8;
  const filtrandoHoja = !vacia(sel) && pastilla === null;
  const nombreActivo = pastilla ? chips.find((c) => c.id === pastilla)?.nombre : filtrandoHoja ? "Filtros" : null;

  const cabeceraLista = (
    <>
      <ScrollView ref={filaPastillas} horizontal showsHorizontalScrollIndicator={false} style={{ marginBottom: 12 }} contentContainerStyle={{ gap: 8, paddingHorizontal: 16, paddingVertical: 4 }}>
        {chips.map((c) => {
          const p = propias.find((x) => x.id === c.id);
          return (
            <PastillaVista
              key={c.id}
              alMedir={(x) => {
                const nueva = posPastillas.current[c.id] === undefined;
                posPastillas.current[c.id] = x;
                if (nueva && pastilla === c.id) verPastilla(x);
              }}
              nombre={c.nombre}
              cuenta={c.cuenta}
              on={pastilla === c.id}
              icono={c.id === "vigilando" ? "eye" : undefined}
              onPress={() => elegirPastilla(c.id)}
              onLongPress={p ? () => quitarPropia(p) : undefined}
            />
          );
        })}
      </ScrollView>
      <View style={{ flexDirection: "row", alignItems: "center", justifyContent: "space-between", paddingLeft: 20, paddingRight: 16, minHeight: 40 }}>
        <Text accessibilityRole="header" style={{ fontSize: 22, lineHeight: 28, fontWeight: "700", color: t.t1 }}>
          {vista === 0 ? "Para ti" : "Por tema"}
        </Text>
        <Segmento opciones={["Importancia", "Tema"]} sel={vista} alCambiar={setVista} />
      </View>
      <Text style={{ fontSize: 14, lineHeight: 19, color: t.t2, paddingHorizontal: 20, paddingTop: 4, paddingBottom: 14 }}>
        {nombreActivo ? `${nombreActivo}: ` : ""}
        {vista === 0 ? imp.subtitulo : subtituloTemas(temas, !!nombreActivo)}
      </Text>
      {f.error ? (
        <Caja style={{ flexDirection: "row", gap: 8, alignItems: "center", paddingHorizontal: 14, paddingVertical: 6, marginBottom: 10 }}>
          <Icono n="cloudoff" size={16} color={t.hot} />
          <Text style={{ fontSize: 14, color: t.t2, flex: 1 }}>{f.error}</Text>
          {f.recargar ? (
            <Pressable accessibilityRole="button" onPress={() => void f.recargar?.()} style={{ minHeight: 44, justifyContent: "center" }}>
              <Text style={{ color: t.t1, fontWeight: "600", fontSize: 15 }}>Reintentar</Text>
            </Pressable>
          ) : null}
        </Caja>
      ) : null}
      {!f.avisos && f.cargando ? <ActivityIndicator color={t.t2} style={{ marginTop: 24 }} /> : null}
    </>
  );

  const vacioTodo = f.avisos && !filtrados.length;
  const claveSeleccion = JSON.stringify(sel);
  const fija = pastillasDebajo ? nombreActivo : null;
  const hoja = <HojaAviso key={abierto ?? ""} a={todos.find((a) => a.id === abierto) ?? null} alCerrar={() => setAbierto(null)} actuar={f.actuar} />;

  return (
    <View style={{ flex: 1, backgroundColor: t.bg }}>
      <Animated.ScrollView onScroll={alScroll} scrollEventThrottle={16} refreshControl={refresco} showsVerticalScrollIndicator={false} contentContainerStyle={{ paddingTop: arriba + 58, paddingBottom: 140 }}>
        {cabeceraLista}
        <LayoutAnimationConfig key={`${vista}:${claveSeleccion}`} skipEntering skipExiting>
        {vacioTodo ? (
          <View style={{ paddingHorizontal: 16 }}>
            {vacia(sel) ? (
              <Vacio ilus="al-dia" titulo="Estás al día" texto="Te aviso cuando llegue algo." />
            ) : (
              <Vacio ilus="lupa" titulo="Nada con estos filtros" texto="Quita la pastilla o cambia los filtros." />
            )}
          </View>
        ) : vista === 0 ? (
          <>
            {imp.paraTi.map((e) => (
              <TarjetaParaTi key={e.id} e={e} ahora={f.ahora} abrir={abrir} actuar={f.actuar} />
            ))}
            {imp.resto.length ? (
              <Animated.View layout={RECOLOCA}>
                <CabeceraGrupo titulo="El resto" derecha={imp.restoSinLeer ? `${imp.restoSinLeer} sin leer` : undefined} arriba={imp.paraTi.length ? 14 : 0} />
                <Caja style={{ overflow: "hidden" }}>
                  {imp.resto.map((e, i) => (
                    <FilaResto key={e.id} e={e} ahora={f.ahora} primera={i === 0} abrir={abrir} actuar={f.actuar} />
                  ))}
                </Caja>
              </Animated.View>
            ) : null}
          </>
        ) : (
          temas.map((b) => (
            <BloqueTemaVista
              key={b.tema}
              {...b}
              abierto={temasAbiertos.has(b.tema)}
              ahora={f.ahora}
              abrir={abrir}
              alternar={() =>
                setTemasAbiertos((s) => {
                  const n = new Set(s);
                  if (n.has(b.tema)) n.delete(b.tema);
                  else n.add(b.tema);
                  return n;
                })
              }
            />
          ))
        )}
        </LayoutAnimationConfig>
      </Animated.ScrollView>

      {/* la búsqueda, siempre a la vista: fondo opaco hasta el campo y luego se funde, para que no se lea lo que pasa por debajo */}
      <VeloArriba alto={arriba + 48 + 28 + (fija ? 50 : 0)} opaco={arriba + 48 + 4 + (fija ? 50 : 0)} />
      <View style={{ position: "absolute", top: arriba, left: 16, right: 16, zIndex: 16 }}>
        <CampoBusqueda alAbrir={() => setBuscando(true)} alFiltros={() => setFiltrosAbiertos(true)} filtrando={filtrandoHoja} />
      </View>
      {fija ? (
        <Animated.View entering={FadeIn.duration(150)} exiting={FadeOut.duration(120)} style={{ position: "absolute", top: arriba + 48 + 8, left: 16, zIndex: 16, flexDirection: "row" }}>
          <PastillaVista
            nombre={fija}
            cuenta={filtrados.length}
            on
            icono={pastilla === "vigilando" ? "eye" : undefined}
            onPress={() => (pastilla ? elegirPastilla(pastilla) : setFiltrosAbiertos(true))}
          />
        </Animated.View>
      ) : null}
      <VeloAbajo alto={112} opaco={CROMO.tabsAbajo} />

      {buscando ? (
      <Busqueda
        visible
        alCerrar={() => setBuscando(false)}
        elementos={elementos}
        plazos={f.plazos}
        ahora={f.ahora}
        pastillas={chips}
        alPastilla={elegirPastilla}
        abrir={abrir}
        abrirPlazo={() => setPestana("plazos")}
        preguntar={f.preguntar}
        hoja={hoja}
      />
      ) : null}
      {filtrosAbiertos ? (
      <HojaFiltrosV3
        visible
        elementos={elementos}
        ahora={f.ahora}
        inicial={sel}
        alAplicar={(s) => {
          setSel(s);
          const fija = chips.find((p) => mismaSeleccion(p.sel, s));
          setPastilla(vacia(s) ? null : (fija?.id ?? null));
        }}
        alGuardar={(s) => {
          const p = nuevaPastilla(s, propias);
          setPropias([...propias, p]);
          setSel(s);
          setPastilla(p.id);
          Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success).catch(() => {});
          avisar(`Pastilla «${p.nombre}» guardada.`, () => {
            setPropias(propias);
            setPastilla(null);
            setSel(SIN_FILTRO);
          });
        }}
        alCerrar={() => setFiltrosAbiertos(false)}
      />
      ) : null}
      {buscando ? null : hoja}
      {toast}
    </View>
  );
}

/* ---------- de dónde salen los avisos ---------- */

function poner(set: (f: (s: ReadonlySet<string>) => ReadonlySet<string>) => void, id: string, on: boolean) {
  set((s) => {
    const n = new Set(s);
    if (on) n.add(id);
    else n.delete(id);
    return n;
  });
}

function useFuenteDemo(avisar: Avisar): Fuente {
  const { setPestana } = useAccionesPestana();
  const { vacios } = useDemo();
  const ahora = useMemo(() => new Date(), []);
  const base = useMemo(() => avisosDemo(ahora), [ahora]);
  const plazos = useMemo(() => plazosDemo(ahora), [ahora]);
  const [hechos, setHechos] = useState<ReadonlySet<string>>(new Set());
  const [leidos, setLeidos] = useState<ReadonlySet<string>>(new Set());
  const vacio = vacios.has("bandeja");
  // «La secre cambia algo» (pantalla Demo): sube «Bits semanales» a Para ti; «Deshacer» lo baja
  const [subidos, setSubidos] = useState<ReadonlySet<string>>(new Set());
  useEffect(() => {
    const ids = new Map<string, string>();
    const a = alCambioApp((c) => {
      if (!c.id.startsWith("demo-subir")) return;
      ids.set(c.id, "d-bits");
      poner(setSubidos, "d-bits", true);
    });
    const b = alDeshecho((id) => {
      const av = ids.get(id);
      if (av) poner(setSubidos, av, false);
    });
    return () => {
      a();
      b();
    };
  }, []);
  const avisos = useMemo(
    () =>
      vacio
        ? []
        : base.map((a) => ({
            ...a,
            resuelto: a.resuelto || hechos.has(a.id),
            leido: a.leido !== false || leidos.has(a.id),
            ...(subidos.has(a.id) ? { importante: true, motivo: "Me lo pediste tú" } : null),
          })),
    [base, hechos, leidos, vacio, subidos],
  );
  const actuar = useCallback<Actuar>(
    async (a, x) => {
      if (x === "naru" || x === "responder") {
        setPestana("chat");
        return;
      }
      if (x === "abrir" || x === "web") {
        avisar("En la demo no se abre el original.");
        return;
      }
      if (x === "silenciar") {
        avisar(textoHecho("silenciar"), () => {});
        return;
      }
      Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success).catch(() => {});
      poner(setHechos, a.id, true);
      avisar(textoHecho(x), () => poner(setHechos, a.id, false));
    },
    [avisar, setPestana],
  );
  const preguntar = useCallback<Fuente["preguntar"]>(
    (q, alEvento) => {
      const evs = respuestaDemo(q, ahora);
      let i = 0;
      let tm: ReturnType<typeof setTimeout> | null = null;
      const paso = () => {
        const ev = evs[i++];
        if (!ev) return;
        alEvento(ev);
        tm = setTimeout(paso, i === 1 ? 700 : 35);
      };
      tm = setTimeout(paso, 500);
      return () => {
        if (tm) clearTimeout(tm);
      };
    },
    [ahora],
  );
  return useMemo(
    () => ({ avisos, plazos, cargando: false, error: null, ahora, actuar, leer: (id: string) => poner(setLeidos, id, true), preguntar }),
    [avisos, plazos, ahora, actuar, preguntar],
  );
}

function useFuenteReal(avisar: Avisar): Fuente {
  const { datos, cargando, error, recargar } = useAvisos();
  const plazos = usePlazos();
  const cliente = useClienteReal();
  const { enviar } = useAccionesChatReal();
  const { setPestana } = useAccionesPestana();
  const actuar = useAccionesAviso(avisar);
  const [leidos, setLeidos] = useState<ReadonlySet<string>>(new Set());
  const [ahora, setAhora] = useState(() => new Date());
  useEffect(() => setAhora(new Date()), [datos]);
  const avisos = useMemo(() => (datos ? datos.map((a) => (leidos.has(a.id) ? { ...a, leido: true } : a)) : null), [datos, leidos]);
  const leer = useCallback(
    (id: string) => {
      setLeidos((s) => new Set(s).add(id));
      cliente?.marcarLeido(id, uid()).catch(() => {});
    },
    [cliente],
  );
  const preguntar = useCallback<Fuente["preguntar"]>(
    (q, alEvento) => {
      const corte = new AbortController();
      if (!cliente) {
        alEvento({ tipo: "error", mensaje: "No hay conexión con tu ordenador." });
        return () => {};
      }
      preguntarBandeja({ url: cliente.url, token: cliente.token, pregunta: q, uid: uid(), fetch: fetchExpo as unknown as FetchPost, alEvento, senal: corte.signal }).catch((e) => {
        if (corte.signal.aborted) return;
        if (e instanceof SinPreguntar) {
          // un enlace de antes: la pregunta va al chat, como siempre
          alEvento({ tipo: "error", mensaje: "Tu ordenador aún no responde aquí. Te lo pregunto en el chat." });
          void enviar(q);
          setTimeout(() => setPestana("chat"), 900);
          return;
        }
        alEvento({ tipo: "error", mensaje: "No he podido preguntar. Revisa la conexión y vuelve a probar." });
      });
      return () => corte.abort();
    },
    [cliente, enviar, setPestana],
  );
  return useMemo(
    () => ({ avisos, plazos: plazos.datos ?? [], cargando, error, recargar, ahora, actuar, leer, preguntar }),
    [avisos, plazos.datos, cargando, error, recargar, ahora, actuar, leer, preguntar],
  );
}

function BandejaDemo({ toast, avisar }: { toast: ReactNode; avisar: Avisar }) {
  return <BandejaV3 f={useFuenteDemo(avisar)} toast={toast} avisar={avisar} />;
}

function BandejaReal({ toast, avisar }: { toast: ReactNode; avisar: Avisar }) {
  return <BandejaV3 f={useFuenteReal(avisar)} toast={toast} avisar={avisar} />;
}

/** El tema de la Bandeja: en claro, fondo gris con tarjetas blancas (`FONDO_PANTALLA`). */
export function useTemaBandeja(): Tema {
  return useTemaPantalla("bandeja");
}

export function BandejaPantalla() {
  const { demo } = useModo();
  const tema = useTemaBandeja();
  const { version } = useDemo();
  return (
    <TemaLocal tema={tema}>
      <ConAviso>{(toast, avisar) => (demo ? <BandejaDemo key={`demo-${version}`} toast={toast} avisar={avisar} /> : <BandejaReal toast={toast} avisar={avisar} />)}</ConAviso>
    </TemaLocal>
  );
}

/** El aviso con «Deshacer» dentro del tema de la Bandeja. */
function ConAviso({ children }: { children: (toast: ReactNode, avisar: Avisar) => ReactNode }) {
  const [toast, avisar] = useAviso(CROMO.compositorAbajo);
  return <>{children(toast, avisar)}</>;
}
