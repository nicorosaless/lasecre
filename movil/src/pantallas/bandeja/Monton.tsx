/** Un montón abierto: todo lo suyo por días, y archivarlo de una vez (con «Deshacer»). */
import { useRef, type ReactNode } from "react";
import { FlatList, Modal, Pressable, Text, View } from "react-native";
import { GestureHandlerRootView } from "react-native-gesture-handler";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import type { AvisoApi } from "../../api/tipos";
import { enFilas, esNuevo, porDias, type Elemento, type Monton } from "../../estado/bandejaVista";
import { useTema } from "../../tema/apariencia";
import { Boton } from "../../ui/base";
import { Icono } from "../../ui/Icono";
import { CabeceraSeccion, FilaAviso } from "./piezas";

type Item = { k: string; titulo: string } | { k: string; e: Elemento };

export function MontonAbierto({
  m,
  ahora,
  visto,
  alSalir,
  alAbrir,
  alCerrar,
  alCerrarTodo,
  hoja,
  toast,
}: {
  m: Monton | null;
  ahora: Date;
  visto: number;
  alSalir: () => void;
  alAbrir: (e: Elemento) => void;
  alCerrar: (e: Elemento) => void;
  alCerrarTodo: (as: AvisoApi[]) => void;
  /** el detalle y el aviso con «Deshacer» van dentro de su modal, para quedar encima */
  hoja: ReactNode;
  toast: ReactNode;
}) {
  const t = useTema();
  const ins = useSafeAreaInsets();
  // al vaciarlo o cerrarlo se sigue viendo lo último mientras baja
  const ultimo = useRef(m);
  if (m) ultimo.current = m;
  const v = ultimo.current;
  if (!v) return null;
  const items: Item[] = porDias(enFilas(v.elementos), ahora).flatMap((s) => [
    { k: `s:${s.titulo}`, titulo: s.titulo },
    ...s.filas.flatMap((f) => (f.tipo === "uno" ? [{ k: f.clave, e: f.e }] : [])),
  ]);
  return (
    <Modal visible={!!m} animationType="slide" presentationStyle="pageSheet" onRequestClose={alSalir}>
      <GestureHandlerRootView style={{ flex: 1, backgroundColor: t.bg }}>
        <View style={{ flexDirection: "row", alignItems: "center", gap: 12, paddingLeft: 20, paddingRight: 16, paddingTop: 18, paddingBottom: 4 }}>
          <Text accessibilityRole="header" numberOfLines={1} style={{ flex: 1, fontSize: 28, lineHeight: 34, fontWeight: "600", color: t.t1 }}>
            {v.nombre}
          </Text>
          <Pressable accessibilityRole="button" accessibilityLabel="Cerrar" hitSlop={8} onPress={alSalir} style={{ width: 36, height: 36, borderRadius: 18, backgroundColor: t.chip, alignItems: "center", justifyContent: "center" }}>
            <Icono n="close" size={18} color={t.t1} />
          </Pressable>
        </View>
        <FlatList
          data={items}
          keyExtractor={(i) => i.k}
          renderItem={({ item, index }) =>
            "titulo" in item ? (
              <CabeceraSeccion titulo={item.titulo} arriba={index ? 24 : 12} />
            ) : (
              <FilaAviso e={item.e} nuevo={esNuevo(item.e.aviso, visto)} fondo={t.bg} ahora={ahora} alAbrir={alAbrir} alCerrar={alCerrar} />
            )
          }
          showsVerticalScrollIndicator={false}
          contentContainerStyle={{ paddingBottom: ins.bottom + 96 }}
          initialNumToRender={14}
        />
        <View pointerEvents="box-none" style={{ position: "absolute", left: 0, right: 0, bottom: Math.max(ins.bottom, 16) + 4, alignItems: "center" }}>
          <Boton tipo="pri" icono="ok" style={{ flex: 0, paddingHorizontal: 22 }} onPress={() => alCerrarTodo(v.elementos.map((e) => e.aviso))}>
            {`Archivar ${v.elementos.length === 1 ? "este" : `los ${v.elementos.length}`}`}
          </Boton>
        </View>
        {hoja}
        {toast}
      </GestureHandlerRootView>
    </Modal>
  );
}
