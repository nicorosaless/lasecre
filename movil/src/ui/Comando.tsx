import * as Clipboard from "expo-clipboard";
import { useState } from "react";
import { Text, View } from "react-native";

import { useTema } from "../tema/apariencia";
import { R } from "../tema/tokens";
import { Enlace } from "./base";

/** Algo que se escribe en la terminal del servidor, con «Copiar». */
export function Comando({ texto }: { texto: string }) {
  const t = useTema();
  const [copiado, setCopiado] = useState(false);
  return (
    <View style={{ backgroundColor: t.btn2, borderRadius: R.campo, borderCurve: "continuous", paddingTop: 12, paddingHorizontal: 14 }}>
      <Text selectable style={{ fontFamily: "Menlo", fontSize: 13, lineHeight: 19, color: t.t1 }}>
        {texto}
      </Text>
      <Enlace
        icono={copiado ? "ok" : "copiar"}
        style={{ alignSelf: "flex-end" }}
        onPress={() => {
          Clipboard.setStringAsync(texto)
            .then(() => setCopiado(true))
            .catch(() => {});
        }}
      >
        {copiado ? "Copiado" : "Copiar"}
      </Enlace>
    </View>
  );
}
