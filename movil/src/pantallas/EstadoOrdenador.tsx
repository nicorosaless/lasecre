/**
 * El estado de lo de dentro del ordenador (contratos-app §5), bajo la tarjeta del ordenador en
 * Configuración: la secre, el modelo y las conexiones, con un punto y una frase cada uno, y
 * «Reconectar» cuando algo está mal. Si el ordenador no contesta, esto no sale: ya lo dice la
 * tarjeta («Tu ordenador no responde»). Con un ordenador viejo (sin `servicios`), tampoco.
 */
import { ActivityIndicator, Text, View } from "react-native";
import Animated, { FadeIn, FadeOut, LinearTransition } from "react-native-reanimated";

import { resumenServicios, textoDormida, type Tono } from "../estado/caidas";
import type { EstadoOrdenador } from "../estado/ordenadorVivo";
import { useTema } from "../tema/apariencia";
import { MUELLE } from "../tema/tokens";
import { Boton, F, Tarjeta } from "../ui/base";

function Punto({ tono }: { tono: Tono }) {
  const t = useTema();
  const color = tono === "bien" ? t.acc : tono === "aviso" ? t.warn : t.hot;
  return <View style={{ width: 8, height: 8, borderRadius: 4, backgroundColor: color, marginTop: 7 }} />;
}

/** `porArreglar`: la lista de conexiones, la misma que la fila «Conexiones» (`null` si no se tiene). */
export function EstadoOrdenadorVista({ e, ahora, porArreglar = null }: { e: EstadoOrdenador; ahora: Date; porArreglar?: number | null }) {
  const t = useTema();
  if (!e.servicios) return null;
  const r = resumenServicios(e.servicios, ahora, porArreglar);
  return (
    <Animated.View layout={LinearTransition.springify().damping(MUELLE.suave.damping).stiffness(MUELLE.suave.stiffness)}>
      <Tarjeta style={{ paddingVertical: 14, paddingHorizontal: 16, marginTop: 10, gap: 10 }}>
        <View accessible accessibilityRole="header" style={{ flexDirection: "row", gap: 8, alignItems: "center" }}>
          <Text style={[F.cuerpoM, { color: r.tono === "mal" ? t.hot : t.t1, flex: 1 }]}>{r.titulo}</Text>
        </View>
        {r.filas.map((f) => (
          <View key={f.id} accessible accessibilityLabel={`${f.nombre}: ${f.detalle}`} style={{ flexDirection: "row", gap: 10, alignItems: "flex-start" }}>
            <Punto tono={f.tono} />
            <View style={{ flex: 1, minWidth: 0 }}>
              <Text style={[F.p14, { color: t.t1, fontWeight: "600" }]}>{f.nombre}</Text>
              <Text style={[F.p14, { color: t.t2 }]}>{f.detalle}</Text>
            </View>
          </View>
        ))}
        {e.dormida ? <Text style={[F.nota, { color: t.t2 }]}>{`${textoDormida(e.dormida, ahora)}. Lo que pasó mientras, te lo dejé en la Bandeja.`}</Text> : null}
        {e.mensaje ? (
          <Animated.Text entering={FadeIn.duration(220)} exiting={FadeOut.duration(160)} accessibilityLiveRegion="polite" style={[F.p14, { color: t.t1 }]}>
            {e.mensaje}
          </Animated.Text>
        ) : null}
        {r.reconectable && e.sePuedeReconectar ? (
          <View style={{ flexDirection: "row", alignItems: "center", gap: 10 }}>
            <Boton pequeno icono="retry" disabled={e.reconectando} onPress={e.reconectar}>
              {e.reconectando ? "Reconectando…" : "Reconectar"}
            </Boton>
            {e.reconectando ? <ActivityIndicator color={t.t2} /> : null}
          </View>
        ) : null}
      </Tarjeta>
    </Animated.View>
  );
}
