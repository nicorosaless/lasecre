import { View } from "react-native";

import type { EstadoPieza } from "../../estado/onboarding";
import { useTema } from "../../tema/apariencia";
import { R } from "../../tema/tokens";
import { Boton, Tx } from "../../ui/base";
import { Hoja, Linea } from "./piezas";

/** El código que pide la página de ChatGPT o de GitHub: ya copiado, y se espera aquí a que lo acepten. */
export function HojaCodigo({ nombre, codigo, estado, alAbrir, alPedirOtro, alCerrar }: { nombre: string; codigo: string; estado: EstadoPieza | undefined; alAbrir: () => void; alPedirOtro: () => void; alCerrar: () => void }) {
  const t = useTema();
  const caducado = estado === "apagado" || estado === "error";
  return (
    <Hoja titulo={`Tu código para ${nombre}`} alCerrar={alCerrar}>
      <Tx c="t2">{`Ya lo he copiado. Entra en ${nombre} y pégalo en la página que se abre.`}</Tx>
      <View style={{ backgroundColor: t.btn2, borderRadius: R.tarjeta, borderCurve: "continuous", paddingVertical: 24, paddingHorizontal: 12 }}>
        <Tx
          selectable
          adjustsFontSizeToFit
          numberOfLines={1}
          accessibilityLabel={`Código ${codigo.split("").join(" ")}`}
          style={{ fontSize: 34, lineHeight: 41, fontWeight: "700", letterSpacing: 2, fontVariant: ["tabular-nums"], textAlign: "center", opacity: caducado ? 0.45 : 1 }}
        >
          {codigo}
        </Tx>
      </View>
      {caducado ? <Linea tipo="error">Ese código ya no vale. Pide otro.</Linea> : <Linea tipo="espera">{`Espero a que lo aceptes en ${nombre}. Esto se cierra solo.`}</Linea>}
      <View style={{ flexDirection: "row" }}>
        <Boton tipo="pri" icono={caducado ? "retry" : "globe"} onPress={caducado ? alPedirOtro : alAbrir}>
          {caducado ? "Pedir otro código" : `Copiar y abrir ${nombre}`}
        </Boton>
      </View>
    </Hoja>
  );
}
