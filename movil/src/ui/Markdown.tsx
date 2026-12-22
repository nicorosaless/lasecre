/**
 * Las burbujas de Naru con su Markdown (`ui/markdown`) y enlaces que se pueden tocar:
 * http(s) en el navegador dentro de la app, correo y teléfono con el sistema, `secre://`
 * dentro de Naru. Una pulsación larga sobre un enlace deja abrirlo o copiarlo.
 */
import * as Clipboard from "expo-clipboard";
import * as WebBrowser from "expo-web-browser";
import { useCallback } from "react";
import { ActionSheetIOS, Alert, Linking, Platform, Text, View, type TextStyle } from "react-native";

import { useAccionesPestana } from "../estado/pestana";
import { useNav } from "../navegacion";
import { useTema } from "../tema/apariencia";
import { R } from "../tema/tokens";
import { alSoltar, F } from "./base";
import { destinoEnlace } from "./enlaces";
import type { Bloque, Trozo } from "./markdown";

const MONO: TextStyle = { fontFamily: Platform.select({ ios: "Menlo", default: "monospace" }), fontSize: 15 };

const NO_ABRE = "No puedo abrir este enlace";

/** Abrir y copiar enlaces del chat. */
export function useEnlaces() {
  const t = useTema();
  const nav = useNav();
  const { setPestana } = useAccionesPestana();

  const abrir = useCallback(
    async (url: string) => {
      const d = destinoEnlace(url);
      try {
        if (d.tipo === "web") {
          alSoltar("suave");
          await WebBrowser.openBrowserAsync(d.url, { controlsColor: t.acc, dismissButtonStyle: "close", enableBarCollapsing: true });
        } else if (d.tipo === "sistema") {
          await Linking.openURL(d.url);
        } else if (d.tipo === "app") {
          alSoltar("suave");
          if ("pestana" in d.a) setPestana(d.a.pestana);
          else nav.navigate(d.a.pantalla);
        } else if (d.tipo === "local") {
          Alert.alert("Este enlace solo funciona en tu ordenador", "El iPhone no llega a él. Pídele a la secre que te lo enseñe de otra forma.");
        }
      } catch {
        Alert.alert(NO_ABRE, "Mantén el dedo encima para copiarlo y abrirlo en otra app.");
      }
    },
    [t.acc, nav, setPestana],
  );

  const copiar = useCallback(async (url: string) => {
    await Clipboard.setStringAsync(url);
    alSoltar("firme");
  }, []);

  const menu = useCallback(
    (url: string) => {
      alSoltar("firme");
      if (Platform.OS !== "ios") return void copiar(url);
      const local = destinoEnlace(url).tipo === "local";
      const opciones = local ? ["Copiar enlace", "Cancelar"] : ["Abrir", "Copiar enlace", "Cancelar"];
      ActionSheetIOS.showActionSheetWithOptions({ title: url, options: opciones, cancelButtonIndex: opciones.length - 1 }, (i) => {
        if (opciones[i] === "Abrir") void abrir(url);
        else if (opciones[i] === "Copiar enlace") void copiar(url);
      });
    },
    [abrir, copiar],
  );

  return { abrir, menu };
}

function TrozoVista({ x, color, enlaces }: { x: Trozo; color: string; enlaces: ReturnType<typeof useEnlaces> }) {
  const t = useTema();
  const tocable = x.url && destinoEnlace(x.url).tipo !== "no" ? x.url : undefined;
  const estilo: TextStyle[] = [];
  if (x.negrita) estilo.push({ fontWeight: "600" });
  if (x.cursiva) estilo.push({ fontStyle: "italic" });
  if (x.codigo) estilo.push(MONO, { backgroundColor: t.quote });
  if (tocable) estilo.push({ color: t.acc, textDecorationLine: "underline" });
  if (x.tenue) estilo.push({ color: `${tocable ? t.acc : color}8C` });
  if (!tocable) return <Text style={estilo}>{x.t}</Text>;
  return (
    <Text
      accessibilityRole="link"
      accessibilityHint="Mantén pulsado para copiarlo"
      suppressHighlighting={false}
      onPress={() => void enlaces.abrir(tocable)}
      onLongPress={() => enlaces.menu(tocable)}
      style={estilo}
    >
      {x.t}
    </Text>
  );
}

/** El texto formateado de una burbuja. `color`: el del texto normal. */
export function Markdown({ bloques, color }: { bloques: readonly Bloque[]; color: string }) {
  const t = useTema();
  const enlaces = useEnlaces();
  const linea = (ts: readonly Trozo[]) => ts.map((x, i) => <TrozoVista key={i} x={x} color={color} enlaces={enlaces} />);
  return (
    <View>
      {bloques.map((b, i) => {
        const cita = b.cita ? { borderLeftWidth: 3, borderLeftColor: t.t3, paddingLeft: 10 } : null;
        const arriba = i === 0 ? 0 : b.junto ? (b.k === "item" && bloques[i - 1]?.k === "item" ? 4 : 6) : 12;
        if (b.k === "codigo")
          return (
            <View key={i} style={{ marginTop: arriba, padding: 10, borderRadius: R.baldosa, backgroundColor: t.quote }}>
              <Text selectable style={[MONO, { lineHeight: 20, color }]}>
                {b.t}
              </Text>
            </View>
          );
        if (b.k === "item")
          return (
            <View key={i} style={[{ marginTop: cita ? 0 : arriba, paddingTop: cita ? arriba : 0, flexDirection: "row", gap: 6 }, cita]}>
              <Text style={[F.cuerpo, { color, minWidth: b.marca === "•" ? 10 : 18, fontVariant: ["tabular-nums"] }]}>{b.marca}</Text>
              <Text style={[F.cuerpo, { color, flexShrink: 1 }]}>{linea(b.trozos)}</Text>
            </View>
          );
        const parrafo = (
          <Text key={i} style={[F.cuerpo, { color, marginTop: cita ? 0 : arriba }]}>
            {linea(b.trozos)}
          </Text>
        );
        if (!cita) return parrafo;
        // La raya sigue entre los párrafos de la misma cita: el hueco va por dentro.
        const sigue = !!bloques[i - 1]?.cita;
        return (
          <View key={i} style={[cita, { marginTop: sigue ? 0 : arriba, paddingTop: sigue ? arriba : 0 }]}>
            {parrafo}
          </View>
        );
      })}
    </View>
  );
}
