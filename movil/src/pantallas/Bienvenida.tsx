import { Linking, ScrollView, View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import { COMANDO_INSTALAR, COMO_FUNCIONA } from "../estado/bienvenida";
import { useNav } from "../navegacion";
import { TemaLocal, useApariencia, useTema, useTemaPantalla } from "../tema/apariencia";
import { Atenta } from "../ui/Atenta";
import { Baldosa, Boton, Enlace, Tarjeta, Tx } from "../ui/base";
import { Comando } from "../ui/Comando";
import { Fondo } from "../ui/fondo";
import { Logo } from "../ui/Logo";
import { TAILSCALE_APP_STORE } from "../ui/tailscale";

/**
 * Lo primero que se ve sin emparejar (docs/lasecre/onboarding-v2.md, paso 2): una sola pantalla con
 * qué soy, las dos cosas que hacen falta y «Escanear el QR».
 */
export function Bienvenida({ revocada, alEscanear, alCodigo, alMantener }: { revocada: boolean; alEscanear: () => void; alCodigo: () => void; alMantener?: () => void }) {
  const t = useTema();
  const ins = useSafeAreaInsets();
  const { cuerpo, cara } = useApariencia().colorSecre;
  return (
    <View style={{ flex: 1, backgroundColor: t.bg }}>
      <Fondo />
      <ScrollView showsVerticalScrollIndicator={false} contentContainerStyle={{ paddingTop: ins.top + 24, paddingHorizontal: 16, paddingBottom: 20 }}>
        <View style={{ alignItems: "center" }}>
          <Atenta gesto="bienvenida" size={88} cuerpo={cuerpo} cara={cara} />
          {/* pulsación larga: «Datos de demostración», como el título de Apariencia abre el menú de demo */}
          <Tx accessibilityRole="header" onLongPress={alMantener} style={{ fontSize: 28, lineHeight: 34, fontWeight: "600", textAlign: "center", marginTop: 14 }}>
            Hola, soy tu secre
          </Tx>
          <Tx c="t2" style={{ textAlign: "center", marginTop: 6, maxWidth: 330 }}>
            Leo tu correo, tu calendario y tus plazos, y te aviso de lo que importa.
          </Tx>
        </View>

        {revocada ? (
          <Tarjeta style={{ marginTop: 20 }}>
            <Tx v="apoyoM" c="warn">
              Este iPhone ya no está emparejado. Escanea un QR nuevo para volver.
            </Tx>
          </Tarjeta>
        ) : null}

        <Tx v="nota" c="t2" accessibilityRole="header" style={{ fontWeight: "500", marginTop: 24, marginBottom: 8, marginHorizontal: 4 }}>
          Necesitas dos cosas
        </Tx>
        <Tarjeta style={{ gap: 4 }}>
          <View style={{ flexDirection: "row", gap: 12 }}>
            <Logo slug="tailscale" />
            <View style={{ flex: 1 }}>
              <Tx v="fila">Tailscale en este iPhone</Tx>
              <Tx v="p14" c="t2">
                Con la misma cuenta que en tu servidor. Que sea personal, no la de la uni.
              </Tx>
              <Enlace onPress={() => void Linking.openURL(TAILSCALE_APP_STORE).catch(() => {})} style={{ alignSelf: "flex-start", paddingHorizontal: 0 }}>
                Ver en la App Store
              </Enlace>
            </View>
          </View>
        </Tarjeta>
        <Tarjeta style={{ gap: 12, marginTop: 12 }}>
          <View style={{ flexDirection: "row", gap: 12 }}>
            <Baldosa n="srv" />
            <View style={{ flex: 1 }}>
              <Tx v="fila">Tu servidor Linux, siempre encendido</Tx>
              <Tx v="p14" c="t2">
                Pega esto en su terminal. Al acabar te enseña un QR.
              </Tx>
            </View>
          </View>
          <Comando texto={COMANDO_INSTALAR} />
        </Tarjeta>
      </ScrollView>
      <View style={{ paddingHorizontal: 16, paddingTop: 8, paddingBottom: Math.max(ins.bottom, 12), gap: 4 }}>
        <View style={{ flexDirection: "row" }}>
          <Boton tipo="pri" icono="cam" onPress={alEscanear}>
            Escanear el QR
          </Boton>
        </View>
        <View style={{ flexDirection: "row" }}>
          <Boton tipo="llano" onPress={alCodigo}>
            Tengo un código
          </Boton>
        </View>
      </View>
    </View>
  );
}

/** Configuración › «Cómo funciona la secre»: qué hago y qué no, en una pantalla. */
export function BienvenidaPantalla() {
  return (
    <TemaLocal tema={useTemaPantalla("configuracion")}>
      <ComoFunciona />
    </TemaLocal>
  );
}

function ComoFunciona() {
  const t = useTema();
  const nav = useNav();
  const ins = useSafeAreaInsets();
  const { cuerpo, cara } = useApariencia().colorSecre;
  return (
    <View style={{ flex: 1, backgroundColor: t.bg }}>
      <Fondo />
      <ScrollView showsVerticalScrollIndicator={false} contentContainerStyle={{ paddingTop: ins.top + 24, paddingHorizontal: 16, paddingBottom: 20 }}>
        <View style={{ alignItems: "center", marginBottom: 20 }}>
          <Atenta gesto="bienvenida" size={88} cuerpo={cuerpo} cara={cara} />
          <Tx accessibilityRole="header" style={{ fontSize: 28, lineHeight: 34, fontWeight: "600", textAlign: "center", marginTop: 14 }}>
            Cómo funciono
          </Tx>
        </View>
        <Tarjeta style={{ gap: 18 }}>
          {COMO_FUNCIONA.map((p) => (
            <View key={p.titulo} accessible style={{ flexDirection: "row", gap: 12 }}>
              <Baldosa n={p.icono} />
              <View style={{ flex: 1 }}>
                <Tx v="fila">{p.titulo}</Tx>
                <Tx v="p14" c="t2">
                  {p.texto}
                </Tx>
              </View>
            </View>
          ))}
        </Tarjeta>
      </ScrollView>
      <View style={{ flexDirection: "row", paddingHorizontal: 16, paddingTop: 8, paddingBottom: Math.max(ins.bottom, 16) }}>
        <Boton tipo="pri" onPress={() => nav.goBack()}>
          Listo
        </Boton>
      </View>
    </View>
  );
}
