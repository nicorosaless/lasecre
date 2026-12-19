import { useCallback, useState, type ReactNode } from "react";
import { FlatList, Pressable, RefreshControl, ScrollView, Text, View, type ListRenderItem } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import { CabeceraEmpujada } from "../cromo/Cabecera";
import { useTema } from "../tema/apariencia";
import { CROMO } from "../tema/tokens";
import { toque, VeloAbajo } from "../ui/base";
import { Fondo } from "../ui/fondo";
import { Icono } from "../ui/Icono";

/** «Tirar para recargar»: el indicador nativo mientras dura `alRecargar`; sin `alRecargar`, nada. */
export function useTirarParaRecargar(alRecargar: (() => Promise<void>) | undefined, arriba: number) {
  const t = useTema();
  const [recargando, setRecargando] = useState(false);
  const onRefresh = useCallback(() => {
    if (!alRecargar) return;
    setRecargando(true);
    alRecargar().finally(() => setRecargando(false));
  }, [alRecargar]);
  return alRecargar ? <RefreshControl refreshing={recargando} onRefresh={onRefresh} tintColor={t.t2} progressViewOffset={arriba} /> : undefined;
}

/** Pantalla de pestaña: contenido que pasa bajo la cabecera (la única, en `Principal`) y sobre la barra flotante. */
export function PaginaPestana({ children, encima, alRecargar }: { children: ReactNode; encima?: ReactNode; alRecargar?: () => Promise<void> }) {
  const ins = useSafeAreaInsets();
  const refresco = useTirarParaRecargar(alRecargar, ins.top + CROMO.cabecera);
  return (
    <View style={{ flex: 1 }}>
      <ScrollView
        refreshControl={refresco}
        showsVerticalScrollIndicator={false}
        contentContainerStyle={{ paddingTop: ins.top + CROMO.cabecera, paddingBottom: 130, paddingHorizontal: 16 }}
      >
        {children}
      </ScrollView>
      <VeloAbajo alto={112} opaco={CROMO.tabsAbajo} />
      {encima}
    </View>
  );
}

/**
 * `PaginaPestana` virtualizada (FlatList) para listas largas: la Bandeja real llega con ~100 avisos.
 * Mismos márgenes, velo y «tirar para recargar». `fila` y `clave` deben ser estables (useCallback).
 */
export function PaginaLista<T>({
  datos,
  clave,
  fila,
  cabecera,
  vacio,
  alRecargar,
  encima,
}: {
  datos: readonly T[];
  clave: (item: T) => string;
  fila: ListRenderItem<T>;
  cabecera?: ReactNode;
  vacio?: ReactNode;
  alRecargar?: () => Promise<void>;
  encima?: ReactNode;
}) {
  const ins = useSafeAreaInsets();
  const refresco = useTirarParaRecargar(alRecargar, ins.top + CROMO.cabecera);
  return (
    <View style={{ flex: 1 }}>
      <FlatList
        data={datos}
        keyExtractor={clave}
        renderItem={fila}
        ListHeaderComponent={<>{cabecera}</>}
        ListEmptyComponent={vacio ? <>{vacio}</> : undefined}
        refreshControl={refresco}
        showsVerticalScrollIndicator={false}
        contentContainerStyle={{ paddingTop: ins.top + CROMO.cabecera, paddingBottom: 130, paddingHorizontal: 16 }}
        initialNumToRender={12}
        maxToRenderPerBatch={10}
        windowSize={7}
      />
      <VeloAbajo alto={112} opaco={CROMO.tabsAbajo} />
      {encima}
    </View>
  );
}

/** Pantalla empujada desde el cajón: «‹», sin cara ni pestañas (I-15). */
export function PaginaEmpujada({ children, encima, alRecargar }: { children: ReactNode; encima?: ReactNode; alRecargar?: () => Promise<void> }) {
  const t = useTema();
  const ins = useSafeAreaInsets();
  const refresco = useTirarParaRecargar(alRecargar, ins.top + CROMO.cabecera);
  return (
    <View style={{ flex: 1, backgroundColor: t.bg }}>
      <Fondo />
      <ScrollView
        refreshControl={refresco}
        showsVerticalScrollIndicator={false}
        contentContainerStyle={{ paddingTop: ins.top + CROMO.cabecera, paddingBottom: Math.max(ins.bottom, 20) + 40, paddingHorizontal: 16 }}
      >
        {children}
      </ScrollView>
      <VeloAbajo alto={40} opaco={0} />
      <CabeceraEmpujada />
      {encima}
    </View>
  );
}

export type OpcionChip<K extends string> = { clave: K; etiqueta: string; cuenta?: number };

/** Filtros de una lista: una fila deslizable de píldoras; la activa, rellena. */
export function FilaChips<K extends string>({
  opciones,
  activa,
  alElegir,
  etiqueta,
  alEditar,
}: {
  opciones: readonly OpcionChip<K>[];
  activa: K;
  alElegir: (k: K) => void;
  etiqueta: string;
  /** con él, una píldora más al final: «Editar» (qué filtros se ven y en qué orden) */
  alEditar?: () => void;
}) {
  const t = useTema();
  return (
    <ScrollView
      horizontal
      accessibilityLabel={etiqueta}
      showsHorizontalScrollIndicator={false}
      style={{ marginHorizontal: -16, marginBottom: 6 }}
      contentContainerStyle={{ paddingHorizontal: 16, gap: 8, paddingVertical: 5 }}
    >
      {opciones.map((o) => {
        const on = o.clave === activa;
        return (
          <Pressable
            key={o.clave}
            accessibilityRole="button"
            accessibilityState={{ selected: on }}
            accessibilityLabel={o.cuenta === undefined ? o.etiqueta : `${o.etiqueta}, ${o.cuenta}`}
            onPress={() => {
              if (on) return;
              toque();
              alElegir(o.clave);
            }}
            hitSlop={{ top: 5, bottom: 5 }}
            style={{ height: 34, paddingHorizontal: 14, borderRadius: 17, backgroundColor: on ? t.btn1 : t.btn2, flexDirection: "row", alignItems: "center", gap: 6 }}
          >
            <Text style={{ fontSize: 15, lineHeight: 20, fontWeight: "600", color: on ? t.btn1T : t.t1 }}>{o.etiqueta}</Text>
            {o.cuenta === undefined ? null : (
              <Text style={{ fontSize: 13, lineHeight: 18, fontWeight: "500", color: on ? t.btn1T : t.t2, fontVariant: ["tabular-nums"] }}>{o.cuenta}</Text>
            )}
          </Pressable>
        );
      })}
      {alEditar ? (
        <Pressable
          accessibilityRole="button"
          accessibilityLabel="Editar filtros"
          accessibilityHint="Elige qué filtros se ven y en qué orden"
          onPress={() => {
            toque();
            alEditar();
          }}
          hitSlop={{ top: 5, bottom: 5 }}
          style={{ height: 34, paddingHorizontal: 12, borderRadius: 17, borderWidth: 1, borderColor: t.sep, flexDirection: "row", alignItems: "center", gap: 6 }}
        >
          <Icono n="edit" size={16} color={t.t2} />
          <Text style={{ fontSize: 15, lineHeight: 20, fontWeight: "600", color: t.t2 }}>Editar</Text>
        </Pressable>
      ) : null}
    </ScrollView>
  );
}
