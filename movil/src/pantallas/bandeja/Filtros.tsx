/** Los filtros de la Bandeja. Dentro de una sección basta con uno; entre secciones, todos. */
import { useEffect, useMemo, useState } from "react";
import { Pressable, Text, View } from "react-native";

import { alternarEn, hojaFiltros, SIN_FILTRO, vacia, type Elemento, type Seleccion } from "../../estado/bandejaVista";
import { useTema } from "../../tema/apariencia";
import { extraBandeja } from "../../tema/tokens";
import { Boton, toque } from "../../ui/base";
import { Hoja } from "../../ui/Hoja";
import { Icono } from "../../ui/Icono";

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

export function Filtros({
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
  const [sel, setSel] = useState(inicial);
  useEffect(() => {
    if (visible) setSel(inicial);
  }, [visible, inicial]);
  const h = useMemo(() => hojaFiltros(elementos, sel, ahora), [elementos, sel, ahora]);
  const seccion = <K extends string>(titulo: string, ops: { clave: K; nombre: string; cuenta: number; on: boolean }[], s: keyof Seleccion) =>
    ops.length ? (
      <View style={{ marginBottom: 22 }}>
        <Text accessibilityRole="header" style={{ fontSize: 17, lineHeight: 22, fontWeight: "600", color: t.t1, marginBottom: 10 }}>
          {titulo}
        </Text>
        <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 8 }}>
          {ops.map((o) => (
            <Chip key={o.clave} nombre={o.nombre} cuenta={o.cuenta} on={o.on} onPress={() => setSel((x) => alternarEn(x, s, o.clave as never))} />
          ))}
        </View>
      </View>
    ) : null;
  return (
    <Hoja
      visible={visible}
      alCerrar={alCerrar}
      cabecera={
        <View style={{ flexDirection: "row", alignItems: "center", justifyContent: "space-between" }}>
          <Text accessibilityRole="header" style={{ fontSize: 24, lineHeight: 30, fontWeight: "600", color: t.t1 }}>
            Filtrar
          </Text>
          {vacia(sel) ? null : (
            <Pressable accessibilityRole="button" hitSlop={12} onPress={() => setSel(SIN_FILTRO)}>
              <Text style={{ fontSize: 16, lineHeight: 21, fontWeight: "500", color: t.t2 }}>Quitar todos</Text>
            </Pressable>
          )}
        </View>
      }
      pie={
        <View style={{ gap: 4 }}>
          <Boton
            tipo="pri"
            style={{ flex: 0 }}
            onPress={() => {
              alAplicar(sel);
              alCerrar();
            }}
          >
            {h.total === 1 ? "Ver 1 aviso" : `Ver ${h.total} avisos`}
          </Boton>
          <Boton
            tipo="llano"
            style={{ flex: 0 }}
            disabled={vacia(sel)}
            onPress={() => {
              alGuardar(sel);
              alCerrar();
            }}
          >
            Guardar este filtro
          </Boton>
        </View>
      }
    >
      <View style={{ paddingTop: 8 }}>
        {seccion("De dónde", h.origenes, "origenes")}
        {seccion("Estado", h.estados, "estados")}
        {seccion("Cuándo", h.cuando, "cuando")}
        {seccion("Tema", h.temas, "temas")}
      </View>
    </Hoja>
  );
}
