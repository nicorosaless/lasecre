import * as Clipboard from "expo-clipboard";
import * as WebBrowser from "expo-web-browser";
import { useEffect, useState } from "react";
import { TextInput, View } from "react-native";

import { useTema } from "../../tema/apariencia";
import { R } from "../../tema/tokens";
import { Boton, Tx } from "../../ui/base";
import { Hoja, Linea } from "./piezas";

/** Los segundos que lleva algo en marcha. */
function useSegundos(activo: boolean): number {
  const [s, setS] = useState(0);
  useEffect(() => {
    if (!activo) return;
    setS(0);
    const id = setInterval(() => setS((v) => v + 1), 1000);
    return () => clearInterval(id);
  }, [activo]);
  return s;
}

/**
 * La hoja de un solo campo: una clave (oculta, con «Pegar») o la dirección del modelo local. El
 * valor solo vive aquí y va directo al servidor: no se guarda en el iPhone.
 */
export function HojaClave({
  titulo,
  texto,
  pasos,
  web,
  campo,
  ejemplo,
  oculto,
  nota,
  progreso,
  alGuardar,
  alCerrar,
}: {
  titulo: string;
  texto?: string;
  pasos?: string[];
  /** dónde se saca la clave */
  web?: { texto: string; url: string };
  campo: string;
  ejemplo: string;
  oculto: boolean;
  nota: string;
  progreso: (segundos: number) => string;
  /** `null` si ha ido bien; si no, qué decir */
  alGuardar: (valor: string) => Promise<string | null>;
  alCerrar: () => void;
}) {
  const t = useTema();
  const [valor, setValor] = useState("");
  const [guardando, setGuardando] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const segundos = useSegundos(guardando);

  const pegar = async () => {
    const v = (await Clipboard.getStringAsync().catch(() => "")).trim();
    if (!v) return setError("No tienes nada copiado.");
    setError(null);
    setValor(v);
  };
  const guardar = async () => {
    const v = valor.trim();
    if (!v || guardando) return;
    setError(null);
    setGuardando(true);
    const fallo = await alGuardar(v);
    setGuardando(false);
    setError(fallo);
  };

  return (
    <Hoja titulo={titulo} ocupada={guardando} alCerrar={alCerrar}>
      {texto ? <Tx c="t2">{texto}</Tx> : null}
      {pasos ? (
        <View style={{ gap: 10 }}>
          {pasos.map((p, i) => (
            <View key={p} accessible style={{ flexDirection: "row", gap: 10 }}>
              <Tx v="cuerpoM" c="t2">{`${i + 1}.`}</Tx>
              <Tx style={{ flex: 1 }}>{p}</Tx>
            </View>
          ))}
        </View>
      ) : null}
      {web ? (
        <View style={{ flexDirection: "row" }}>
          <Boton icono="globe" disabled={guardando} onPress={() => void WebBrowser.openBrowserAsync(web.url, { presentationStyle: WebBrowser.WebBrowserPresentationStyle.PAGE_SHEET }).catch(() => {})}>
            {web.texto}
          </Boton>
        </View>
      ) : null}
      <View style={{ flexDirection: "row", alignItems: "center", gap: 8 }}>
        <TextInput
          value={valor}
          onChangeText={(v) => {
            setValor(v);
            setError(null);
          }}
          editable={!guardando}
          secureTextEntry={oculto}
          keyboardType={oculto ? "default" : "url"}
          autoCapitalize="none"
          autoCorrect={false}
          autoComplete="off"
          textContentType="none"
          returnKeyType="done"
          onSubmitEditing={() => void guardar()}
          accessibilityLabel={campo}
          placeholder={ejemplo}
          placeholderTextColor={t.t3}
          style={{ flex: 1, minHeight: 50, borderRadius: R.campo, backgroundColor: t.btn2, paddingHorizontal: 14, fontSize: 17, color: t.t1 }}
        />
        <Boton pequeno icono="pegar" disabled={guardando} onPress={() => void pegar()} style={{ alignSelf: "center" }}>
          Pegar
        </Boton>
      </View>
      {guardando ? <Linea tipo="espera">{progreso(segundos)}</Linea> : error ? <Linea tipo="error">{error}</Linea> : <Tx v="nota" c="t2">{nota}</Tx>}
      <View style={{ flexDirection: "row" }}>
        <Boton tipo="pri" disabled={!valor.trim() || guardando} onPress={() => void guardar()}>
          {guardando ? "Guardando…" : "Guardar"}
        </Boton>
      </View>
    </Hoja>
  );
}
