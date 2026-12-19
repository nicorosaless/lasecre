import { useRef, useState } from "react";
import { KeyboardAvoidingView, Modal, Text, TextInput, View } from "react-native";

import { useTema } from "../tema/apariencia";
import { Boton, F } from "../ui/base";

/** La sesión y el dominio los fija la pestaña. Los campos no pasan por el chat. */
export function CuentaWeb({ sitio, guardar }: {
  sitio: string;
  guardar: (usuario: string, clave: string) => Promise<void>;
}) {
  const t = useTema();
  const usuario = useRef("");
  const clave = useRef("");
  const [abierta, abrir] = useState(false);
  const [ocupada, ocupar] = useState(false);
  const [error, avisar] = useState("");
  const [version, renovar] = useState(0);
  const estilo = { color: t.t1, backgroundColor: t.quote, borderRadius: 12, padding: 14, fontSize: 17 };

  function limpiar() {
    usuario.current = clave.current = "";
    renovar(v => v + 1);
  }
  function cerrar() {
    if (ocupada) return;
    limpiar();
    avisar("");
    abrir(false);
  }
  async function enviar() {
    if (ocupada) return;
    if (!usuario.current.trim() || !clave.current) {
      avisar("Introduce el usuario y la contraseña.");
      return;
    }
    ocupar(true);
    avisar("");
    try {
      const peticion = guardar(usuario.current.trim(), clave.current);
      limpiar();
      await peticion;
      abrir(false);
    } catch (e) {
      avisar(e instanceof Error ? e.message : "No se pudo confirmar el guardado.");
    } finally { ocupar(false); }
  }
  return <>
    <Boton compacto onPress={() => abrir(true)}>Usar Contraseñas del iPhone</Boton>
    <Modal transparent animationType="fade" visible={abierta} onRequestClose={cerrar}>
      <KeyboardAvoidingView behavior="padding" style={{ flex: 1, justifyContent: "center", backgroundColor: "#0008", padding: 18 }}>
        <View style={{ backgroundColor: t.card, borderRadius: 22, padding: 18, gap: 12 }}>
          <Text style={[F.cuerpoM, { color: t.t1 }]}>Nueva cuenta para {sitio}</Text>
          <Text style={[F.apoyo, { color: t.t2 }]}>Toca Usuario y elige Contraseñas en el teclado para usar el Llavero o tu gestor. Comprueba el dominio. Al guardar, la secre recibirá una copia cifrada en pw para iniciar sesión.</Text>
          <View key={version} style={{ gap: 10 }}>
            <TextInput accessibilityLabel="Usuario" placeholder="Usuario o correo" textContentType="username" editable={!ocupada}
              autoCorrect={false} autoCapitalize="none" style={estilo} placeholderTextColor={t.t3} onChangeText={v => { usuario.current = v; }} />
            <TextInput accessibilityLabel="Contraseña" placeholder="Contraseña" textContentType="password" secureTextEntry editable={!ocupada}
              autoCorrect={false} autoCapitalize="none" style={estilo} placeholderTextColor={t.t3} onChangeText={v => { clave.current = v; }} />
          </View>
          {error ? <Text accessibilityRole="alert" style={[F.apoyo, { color: t.hot }]}>{error}</Text> : null}
          <Boton tipo="pri" disabled={ocupada} onPress={() => void enviar()}>{ocupada ? "Guardando…" : "Guardar en pw"}</Boton>
          <Boton compacto disabled={ocupada} onPress={cerrar}>Cancelar</Boton>
        </View>
      </KeyboardAvoidingView>
    </Modal>
  </>;
}
