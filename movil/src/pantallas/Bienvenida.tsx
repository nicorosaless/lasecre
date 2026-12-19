import * as Clipboard from "expo-clipboard";
import { useRef, useState } from "react";
import { Modal, Pressable, ScrollView, Text, useWindowDimensions, View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import { COMANDO_INSTALAR, pasosBienvenida } from "../estado/bienvenida";
import { useNav } from "../navegacion";
import { useTema } from "../tema/apariencia";
import { R } from "../tema/tokens";
import { Boton, Enlace, F, Ilus, toque } from "../ui/base";
import { Fondo } from "../ui/fondo";

/**
 * Bienvenida de 5 pasos (revisión Naru real §2.3): páginas deslizables con puntos, «Saltar» y
 * «Siguiente», y Miga quieta arriba. Sin sesión, el quinto paso conecta; con sesión (tras
 * emparejar por enlace o desde Configuración), son cuatro y acaba en «Listo».
 */
export function Bienvenida({
  conConectar,
  alAcabar,
  alEscanear,
  alCodigo,
}: {
  conConectar: boolean;
  /** «Listo» o «Saltar» sin paso de conectar */
  alAcabar: () => void;
  /** «Escanear el QR»: se escanea con la cámara del iPhone, así que va a Emparejar con la explicación */
  alEscanear?: () => void;
  /** «Tengo un código»: a Emparejar */
  alCodigo?: () => void;
}) {
  const t = useTema();
  const ins = useSafeAreaInsets();
  const { width } = useWindowDimensions();
  const pasos = pasosBienvenida(conConectar);
  const [i, setI] = useState(0);
  const [instalar, setInstalar] = useState(false);
  const pager = useRef<React.ComponentRef<typeof ScrollView>>(null);
  const ultimo = i === pasos.length - 1;

  const ir = (n: number) => {
    pager.current?.scrollTo({ x: n * width, animated: true });
    setI(n);
  };
  const saltar = () => (conConectar ? ir(pasos.length - 1) : alAcabar());

  return (
    <View style={{ flex: 1, backgroundColor: t.bg }}>
      <Fondo />
      <View style={{ height: ins.top + 52, paddingTop: ins.top, paddingHorizontal: 10, flexDirection: "row", justifyContent: "flex-end", alignItems: "center" }}>
        {ultimo ? null : (
          <Pressable accessibilityRole="button" onPress={saltar} hitSlop={6} style={{ minHeight: 44, paddingHorizontal: 10, justifyContent: "center" }}>
            <Text style={[F.apoyoM, { color: t.t2 }]}>Saltar</Text>
          </Pressable>
        )}
      </View>
      {/* Miga quieta en reposo (La persona, 2026-12-10): una imagen fija, sin animar */}
      <View style={{ alignItems: "center" }} accessibilityElementsHidden importantForAccessibility="no-hide-descendants">
        <Ilus n="miga-entera" size={168} />
      </View>
      <ScrollView
        ref={pager}
        horizontal
        pagingEnabled
        showsHorizontalScrollIndicator={false}
        onMomentumScrollEnd={(e) => setI(Math.round(e.nativeEvent.contentOffset.x / width))}
        style={{ flex: 1 }}
      >
        {pasos.map((p) => (
          <View key={p.id} style={{ width, paddingHorizontal: 32, paddingTop: 20, alignItems: "center" }}>
            <Ilus n={p.ilus} size={64} />
            <Text accessibilityRole="header" style={{ fontSize: 28, lineHeight: 34, fontWeight: "600", color: t.t1, textAlign: "center", marginTop: 16 }}>
              {p.titulo}
            </Text>
            <Text style={[F.cuerpo, { color: t.t2, textAlign: "center", marginTop: 10, maxWidth: 320 }]}>{p.texto}</Text>
          </View>
        ))}
      </ScrollView>
      <View style={{ paddingHorizontal: 20, paddingBottom: Math.max(ins.bottom, 20) + 8, gap: 10 }}>
        <View
          accessible
          accessibilityLabel={`Paso ${i + 1} de ${pasos.length}`}
          style={{ flexDirection: "row", gap: 8, justifyContent: "center", marginBottom: 14 }}
        >
          {pasos.map((p, n) => (
            <View key={p.id} style={{ width: n === i ? 20 : 8, height: 8, borderRadius: 4, backgroundColor: n === i ? t.acc : t.t3 }} />
          ))}
        </View>
        {!ultimo ? (
          <View style={{ flexDirection: "row" }}>
            <Boton tipo="pri" onPress={() => ir(i + 1)}>
              Siguiente
            </Boton>
          </View>
        ) : conConectar ? (
          <>
            <View style={{ flexDirection: "row" }}>
              <Boton tipo="pri" icono="cam" onPress={alEscanear}>
                Escanear el QR
              </Boton>
            </View>
            <View style={{ flexDirection: "row" }}>
              <Boton tipo="sec" icono="key" onPress={alCodigo}>
                Tengo un código
              </Boton>
            </View>
            <Enlace onPress={() => setInstalar(true)} style={{ alignSelf: "center" }}>
              Aún no lo he instalado
            </Enlace>
          </>
        ) : (
          <View style={{ flexDirection: "row" }}>
            <Boton tipo="pri" onPress={alAcabar}>
              Listo
            </Boton>
          </View>
        )}
      </View>
      {instalar ? <HojaInstalar alCerrar={() => setInstalar(false)} /> : null}
    </View>
  );
}

/** «Aún no lo he instalado»: el paso de `INSTALL.md` («A mano»), con el comando para copiar. */
function HojaInstalar({ alCerrar }: { alCerrar: () => void }) {
  const t = useTema();
  const [copiado, setCopiado] = useState(false);
  const paso = (n: number, texto: string) => (
    <View style={{ flexDirection: "row", gap: 10 }}>
      <Text style={[F.apoyoM, { color: t.t2, width: 18 }]}>{n}.</Text>
      <Text style={[F.apoyo, { color: t.t1, flex: 1 }]}>{texto}</Text>
    </View>
  );
  return (
    <Modal visible animationType="slide" presentationStyle="pageSheet" onRequestClose={alCerrar}>
      <View style={{ flex: 1, backgroundColor: t.bg }}>
        <View style={{ flexDirection: "row", justifyContent: "flex-end", padding: 8 }}>
          <Pressable accessibilityRole="button" onPress={alCerrar} style={{ minHeight: 44, paddingHorizontal: 12, justifyContent: "center" }}>
            <Text style={{ color: t.acc, fontWeight: "600", fontSize: 17 }}>Cerrar</Text>
          </Pressable>
        </View>
        <ScrollView contentContainerStyle={{ paddingHorizontal: 20, paddingBottom: 40, gap: 14 }}>
          <Ilus n="servidor" size={64} />
          <Text accessibilityRole="header" style={{ fontSize: 22, lineHeight: 28, fontWeight: "700", color: t.t1 }}>
            Instálame en tu ordenador
          </Text>
          <Text style={[F.apoyo, { color: t.t2 }]}>
            Necesitas un ordenador con Linux o macOS siempre encendido y Tailscale en él y en este iPhone. La secre se instala desde su repositorio
            público.
          </Text>
          {paso(1, "En tu ordenador, abre una terminal y pega esto:")}
          <View style={{ backgroundColor: t.btn2, borderRadius: R.campo, padding: 14, gap: 8 }}>
            <Text selectable style={{ fontFamily: "Menlo", fontSize: 13, lineHeight: 19, color: t.t1 }}>
              {COMANDO_INSTALAR}
            </Text>
            <Enlace
              icono={copiado ? "ok" : undefined}
              style={{ alignSelf: "flex-end" }}
              onPress={() => {
                toque();
                Clipboard.setStringAsync(COMANDO_INSTALAR)
                  .then(() => setCopiado(true))
                  .catch(() => {});
              }}
            >
              {copiado ? "Copiado" : "Copiar"}
            </Enlace>
          </View>
          {paso(2, "Si te lo pide, entra en Tailscale con tu cuenta.")}
          {paso(3, "Al acabar te da una dirección y un QR. Abre la dirección, sigue sus pasos y escanea el QR con la cámara de este iPhone.")}
          {paso(4, "Si algo se queda a medias, «secre setup estado» te dice qué falta.")}
        </ScrollView>
      </View>
    </Modal>
  );
}

/** Configuración › «Cómo funciona Naru»: los cuatro primeros pasos, a pantalla completa. */
export function BienvenidaPantalla() {
  const nav = useNav();
  return <Bienvenida conConectar={false} alAcabar={() => nav.goBack()} />;
}
