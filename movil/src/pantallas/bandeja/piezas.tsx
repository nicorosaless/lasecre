/** Las piezas de la Bandeja v4: la fila, el montón, la marca de la izquierda y deslizar para cerrar. */
import { memo, useRef, type ReactNode } from "react";
import { Pressable, Text, View } from "react-native";
import { GestureDetector, usePanGesture } from "react-native-gesture-handler";
import Animated, { Easing, useAnimatedStyle, useSharedValue, withSpring, withTiming } from "react-native-reanimated";
import { scheduleOnRN } from "react-native-worklets";

import { principalAviso } from "../../estado/bandeja";
import { fechaFila, marcaDeElemento, type Elemento, type Monton } from "../../estado/bandejaVista";
import { marcar } from "../../estado/busqueda";
import type { Marca } from "../../estado/conexiones";
import { useTema } from "../../tema/apariencia";
import { conAlfa, extraBandeja, MUELLE } from "../../tema/tokens";
import { toque } from "../../ui/base";
import { deslizamientoFila, resuelveAlSoltar } from "../../ui/geometria";
import { Icono } from "../../ui/Icono";
import { MarcaVista } from "../../ui/Logo";
import type { VistaRef } from "../../ui/menu";

export const LADO = 42;
const SUAVE = Easing.bezier(0.25, 0.1, 0.25, 1);

/** El logo o la ilustración; la inicial de una persona, en círculo. */
export function MarcaFila({ marca, size = LADO }: { marca: Marca; size?: number }) {
  const t = useTema();
  if (marca.tipo !== "inicial") return <MarcaVista marca={marca} size={size} />;
  return (
    <View accessible={false} style={{ width: size, height: size, borderRadius: size / 2, backgroundColor: conAlfa(marca.tono, t.modo === "claro" ? 0.13 : 0.45), alignItems: "center", justifyContent: "center" }}>
      <Text allowFontScaling={false} style={{ color: t.modo === "claro" ? marca.tono : "#FFFFFF", fontSize: Math.round(size * 0.42), fontWeight: "600" }}>
        {marca.letra}
      </Text>
    </View>
  );
}

/** Deslizar a la izquierda para «Hecho» o «Archivar»; corre en el hilo de UI. */
export function Deslizable({ etiqueta, alCerrar, fondo, children }: { etiqueta: string | null; alCerrar: () => void; fondo: string; children: ReactNode }) {
  const t = useTema();
  const x = useSharedValue(0);
  const pasado = useSharedValue(0);
  const pan = usePanGesture({
    activeOffsetX: -12,
    failOffsetY: [-10, 10],
    enabled: !!etiqueta,
    onUpdate: (ev) => {
      x.value = deslizamientoFila(ev.translationX);
      const pasa = resuelveAlSoltar(ev.translationX) ? 1 : 0;
      if (pasa !== pasado.value) {
        pasado.value = pasa;
        if (pasa) scheduleOnRN(toque);
      }
    },
    onDeactivate: (ev) => {
      if (resuelveAlSoltar(ev.translationX)) {
        x.value = withTiming(-440, { duration: 200, easing: SUAVE });
        scheduleOnRN(alCerrar);
      } else x.value = withSpring(0, MUELLE.suave);
    },
  });
  const frente = useAnimatedStyle(() => ({ transform: [{ translateX: x.value }] }));
  const detras = useAnimatedStyle(() => ({ opacity: Math.min(1, -x.value / 40) }));
  if (!etiqueta) return <>{children}</>;
  return (
    <View style={{ overflow: "hidden" }}>
      <Animated.View pointerEvents="none" style={[{ position: "absolute", inset: 0, backgroundColor: t.btn1, flexDirection: "row", justifyContent: "flex-end", alignItems: "center", gap: 6, paddingRight: 20 }, detras]}>
        <Icono n={etiqueta === "Hecho" ? "ok" : "eyeoff"} size={20} color={t.btn1T} />
        <Text style={{ color: t.btn1T, fontWeight: "600", fontSize: 15 }}>{etiqueta}</Text>
      </Animated.View>
      <GestureDetector gesture={pan}>
        <Animated.View style={[{ backgroundColor: fondo }, frente]}>{children}</Animated.View>
      </GestureDetector>
    </View>
  );
}

export const etiquetaRapida = (e: Elemento) => {
  const p = principalAviso(e.aviso);
  return p === "hecho" ? "Hecho" : p === "archivar" ? "Archivar" : null;
};

export function Marcado({ texto, q, style, lineas = 1 }: { texto: string; q: string; style: object; lineas?: number }) {
  const t = useTema();
  const x = extraBandeja(t);
  return (
    <Text numberOfLines={lineas} style={style}>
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

type Comun = { ahora: Date; alAbrir: (e: Elemento) => void; alCerrar: (e: Elemento) => void; alMenu?: (e: Elemento, ancla: React.RefObject<VistaRef | null>) => void };

/**
 * Un aviso. Quién y cuándo en una línea; de qué va, entero en dos. `destacada` es la de «Te toca»:
 * más grande y con el porqué debajo.
 */
export const FilaAviso = memo(function FilaAviso({
  e,
  nuevo,
  destacada,
  fondo,
  margen = 20,
  q = "",
  sinDeslizar,
  ahora,
  alAbrir,
  alCerrar,
  alMenu,
}: Comun & { e: Elemento; nuevo?: boolean; destacada?: boolean; sinDeslizar?: boolean; fondo: string; margen?: number; q?: string }) {
  const t = useTema();
  const ancla = useRef<VistaRef>(null);
  const fecha = fechaFila(e.cuando, ahora, !destacada && !sinDeslizar);
  const rapida = e.resuelto || sinDeslizar ? null : etiquetaRapida(e);
  const pronto = !!e.vence && e.vence.getTime() - ahora.getTime() < 24 * 3_600_000;
  const apagado = e.leido && !destacada;
  return (
    <Deslizable etiqueta={rapida} fondo={fondo} alCerrar={() => alCerrar(e)}>
      <Pressable
        ref={ancla}
        accessibilityRole="button"
        accessibilityLabel={[nuevo ? "Nuevo" : null, e.quien, e.asunto, destacada ? e.motivo : null, fecha].filter(Boolean).join(". ")}
        accessibilityHint={alMenu ? "Mantén pulsado para ver qué puedes hacer." : undefined}
        accessibilityActions={rapida ? [{ name: "cerrar", label: rapida }] : undefined}
        onAccessibilityAction={() => alCerrar(e)}
        onPress={() => alAbrir(e)}
        onLongPress={alMenu ? () => alMenu(e, ancla) : undefined}
        delayLongPress={350}
        style={({ pressed }) => ({ flexDirection: "row", gap: 12, paddingVertical: destacada ? 14 : 11, paddingHorizontal: margen, backgroundColor: pressed ? t.sep : "transparent" })}
      >
        <MarcaFila marca={marcaDeElemento(e)} />
        <View style={{ flex: 1, minWidth: 0 }}>
          <View style={{ flexDirection: "row", alignItems: "center", gap: 8 }}>
            <Marcado texto={e.quien} q={q} style={{ flex: 1, fontSize: 14, lineHeight: 19, fontWeight: destacada ? "500" : "600", color: destacada || apagado ? t.t2 : t.t1 }} />
            <Text style={{ fontSize: 13, lineHeight: 19, color: t.t2, fontVariant: ["tabular-nums"] }}>{fecha}</Text>
            {nuevo ? <View style={{ width: 8, height: 8, borderRadius: 4, backgroundColor: t.acc }} /> : null}
          </View>
          <Marcado
            texto={e.asunto}
            q={q}
            lineas={destacada ? 3 : 2}
            style={destacada ? { fontSize: 17, lineHeight: 22, fontWeight: "600", color: t.t1, marginTop: 1 } : { fontSize: 15, lineHeight: 20, color: apagado ? t.t2 : t.t1, marginTop: 1 }}
          />
          {destacada && e.motivo ? <Text style={{ fontSize: 14, lineHeight: 19, fontWeight: "500", color: pronto ? t.hot : t.t2, marginTop: 4 }}>{e.motivo}</Text> : null}
        </View>
      </Pressable>
    </Deslizable>
  );
});

/** Un montón: lo que se repite de un mismo sitio, en una fila. Tocarla lo abre aparte. */
export const FilaMonton = memo(function FilaMonton({ m, nuevos, ahora, alAbrir }: { m: Monton; nuevos: number; ahora: Date; alAbrir: (clave: string) => void }) {
  const t = useTema();
  const x = extraBandeja(t);
  const ultimo = m.elementos[0]!;
  const fecha = fechaFila(ultimo.cuando, ahora, true);
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={`${m.nombre}, ${m.elementos.length} avisos${nuevos ? `, ${nuevos} nuevos` : ""}. El último: ${ultimo.asunto}. ${fecha}`}
      onPress={() => {
        toque();
        alAbrir(m.clave);
      }}
      style={({ pressed }) => ({ flexDirection: "row", gap: 12, paddingVertical: 11, paddingHorizontal: 20, backgroundColor: pressed ? t.sep : "transparent" })}
    >
      <MarcaFila marca={m.marca} />
      <View style={{ flex: 1, minWidth: 0 }}>
        <View style={{ flexDirection: "row", alignItems: "center", gap: 8 }}>
          <View style={{ flex: 1, flexDirection: "row", alignItems: "center", gap: 6 }}>
            <Text numberOfLines={1} style={{ flexShrink: 1, fontSize: 14, lineHeight: 19, fontWeight: "600", color: t.t1 }}>
              {m.nombre}
            </Text>
            <View style={{ minWidth: 22, height: 19, paddingHorizontal: 6, borderRadius: 10, backgroundColor: x.carril, alignItems: "center", justifyContent: "center" }}>
              <Text style={{ fontSize: 12, lineHeight: 16, fontWeight: "600", color: t.t2, fontVariant: ["tabular-nums"] }}>{m.elementos.length}</Text>
            </View>
          </View>
          <Text style={{ fontSize: 13, lineHeight: 19, color: t.t2, fontVariant: ["tabular-nums"] }}>{fecha}</Text>
          {nuevos ? <View style={{ width: 8, height: 8, borderRadius: 4, backgroundColor: t.acc }} /> : null}
        </View>
        <Text numberOfLines={2} style={{ fontSize: 15, lineHeight: 20, color: t.t2, marginTop: 1 }}>
          {ultimo.asunto}
        </Text>
      </View>
    </Pressable>
  );
});

export function CabeceraSeccion({ titulo, arriba = 24, accion }: { titulo: string; arriba?: number; accion?: { texto: string; hacer: () => void } }) {
  const t = useTema();
  return (
    <View style={{ flexDirection: "row", justifyContent: "space-between", alignItems: "center", paddingTop: arriba, paddingBottom: 6, paddingHorizontal: 20 }}>
      <Text accessibilityRole="header" style={{ fontSize: 20, lineHeight: 26, fontWeight: "600", color: t.t1 }}>
        {titulo}
      </Text>
      {accion ? (
        <Pressable accessibilityRole="button" onPress={accion.hacer} hitSlop={12}>
          <Text style={{ fontSize: 15, lineHeight: 20, fontWeight: "500", color: t.t2 }}>{accion.texto}</Text>
        </Pressable>
      ) : null}
    </View>
  );
}
