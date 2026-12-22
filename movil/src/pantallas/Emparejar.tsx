import { useState } from "react";
import { ScrollView, TextInput, View, type TextInputProps } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import { analizarEnlace, normalizarCodigoCorto, normalizarUrl, type Oferta } from "../api/enlace";
import { escribirCodigo } from "../estado/emparejar";
import { useTema } from "../tema/apariencia";
import { R } from "../tema/tokens";
import { Boton, Pulsable, SeccionH, Tarjeta, Titulo, Tx } from "../ui/base";
import { Fondo } from "../ui/fondo";
import { Icono } from "../ui/Icono";

/** Emparejar sin cámara: la dirección y el código corto `XXXX-XXXX` del servidor, o su enlace. */
export function Emparejar({ ocupado, alEmparejar, alCerrar }: { ocupado: boolean; alEmparejar: (o: Oferta) => void; alCerrar: () => void }) {
  const t = useTema();
  const ins = useSafeAreaInsets();
  const [enlace, setEnlace] = useState("");
  const [direccion, setDireccion] = useState("");
  const [codigo, setCodigo] = useState("");
  const [error, setError] = useState<{ en: "codigo" | "enlace"; texto: string } | null>(null);

  const conCodigo = () => {
    const url = normalizarUrl(direccion);
    const cod = normalizarCodigoCorto(codigo);
    if (!url) return setError({ en: "codigo", texto: "Revisa la dirección. Es como tu-servidor.ts.net:8469" });
    if (!cod) return setError({ en: "codigo", texto: "El código son 8 letras y números, como ABCD-EFGH" });
    setError(null);
    alEmparejar({ url, codigo: cod });
  };
  const conEnlace = () => {
    const oferta = analizarEnlace(enlace);
    if (!oferta) return setError({ en: "enlace", texto: "Ese enlace no es de emparejar. Empieza por secre://emparejar" });
    setError(null);
    alEmparejar(oferta);
  };

  const campo: TextInputProps = {
    placeholderTextColor: t.t3,
    autoCapitalize: "none",
    autoCorrect: false,
    editable: !ocupado,
    style: { fontSize: 17, color: t.t1, backgroundColor: t.btn2, borderRadius: R.campo, paddingHorizontal: 14, paddingVertical: 12, minHeight: 48 },
  };
  const fallo = (en: "codigo" | "enlace") =>
    error?.en === en ? (
      <Tx v="apoyo" c="hot">
        {error.texto}
      </Tx>
    ) : null;

  return (
    <View style={{ flex: 1, backgroundColor: t.bg }}>
      <Fondo />
      <ScrollView
        keyboardShouldPersistTaps="handled"
        automaticallyAdjustKeyboardInsets
        showsVerticalScrollIndicator={false}
        contentContainerStyle={{ paddingTop: ins.top + 8, paddingBottom: Math.max(ins.bottom, 20) + 20, paddingHorizontal: 16 }}
      >
        <Pulsable label="Atrás" onPress={alCerrar} radio={22} style={{ width: 44, height: 44, borderRadius: 22, backgroundColor: t.btn2, alignItems: "center", justifyContent: "center", marginBottom: 12 }}>
          <Icono n="back" size={22} color={t.t1} />
        </Pulsable>
        <Titulo>Tengo un código</Titulo>
        <Tx v="apoyo" c="t2" style={{ marginHorizontal: 4 }}>
          Tu servidor te lo da con el QR, junto a su dirección.
        </Tx>

        <SeccionH icono="key">Con el código</SeccionH>
        <Tarjeta style={{ gap: 12 }}>
          <TextInput {...campo} value={direccion} onChangeText={setDireccion} accessibilityLabel="Dirección de tu servidor" placeholder="tu-servidor.ts.net:8469" keyboardType="url" returnKeyType="next" />
          <TextInput {...campo} value={codigo} onChangeText={(v) => setCodigo(escribirCodigo(v))} accessibilityLabel="Código" placeholder="ABCD-EFGH" autoCapitalize="characters" maxLength={9} returnKeyType="go" onSubmitEditing={conCodigo} />
          {fallo("codigo")}
          <View style={{ flexDirection: "row" }}>
            <Boton tipo="pri" onPress={conCodigo} disabled={ocupado || !direccion.trim() || codigo.length < 9}>
              Emparejar
            </Boton>
          </View>
        </Tarjeta>

        <SeccionH icono="conn">Con el enlace</SeccionH>
        <Tarjeta style={{ gap: 12 }}>
          <TextInput {...campo} value={enlace} onChangeText={setEnlace} accessibilityLabel="Enlace para emparejar" placeholder="secre://emparejar…" keyboardType="url" returnKeyType="go" onSubmitEditing={conEnlace} />
          {fallo("enlace")}
          <View style={{ flexDirection: "row" }}>
            <Boton onPress={conEnlace} disabled={ocupado || !enlace.trim()}>
              Emparejar con el enlace
            </Boton>
          </View>
        </Tarjeta>
      </ScrollView>
    </View>
  );
}
