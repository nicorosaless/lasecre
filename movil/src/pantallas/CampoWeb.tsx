import { useState } from "react";
import { KeyboardAvoidingView, Modal, Pressable, ScrollView, Text, TextInput, View } from "react-native";

import type { EdicionWeb } from "../api/cliente";
import { useTema } from "../tema/apariencia";
import { Boton, F } from "../ui/base";

/** El borrador vive solo hasta cancelar, aplicar o perder el control. */
export function CampoWeb({ edicion, cancelar, aplicar }: {
  edicion: EdicionWeb; cancelar: () => void; aplicar: (valor: string) => void;
}) {
  const t = useTema();
  const { campo, sitio } = edicion;
  const [valor, cambiar] = useState("");
  const lista = campo.tipo === "select";
  const alternar = campo.tipo === "checkbox" || campo.tipo === "radio";
  const teclado = campo.tipo === "email" ? "email-address" : campo.tipo === "tel" ? "phone-pad"
    : campo.tipo === "number" ? "numbers-and-punctuation" : campo.tipo === "url" ? "url" : "default";
  return <Modal transparent animationType="fade" onRequestClose={cancelar}>
    <KeyboardAvoidingView behavior="padding" style={{ flex: 1, justifyContent: "center", backgroundColor: "#0008", padding: 18 }}>
      <View style={{ maxHeight: "90%", backgroundColor: t.card, borderRadius: 22, padding: 18, gap: 12 }}>
        <Text style={[F.nota, { color: t.t2 }]}>{sitio}</Text>
        <Text style={[F.cuerpoM, { color: t.t1 }]}>{campo.etiqueta}</Text>
        {lista ? <ScrollView keyboardShouldPersistTaps="handled">
          {campo.opciones?.map((opcion, i) => <Pressable key={i} accessibilityRole="button"
            accessibilityState={{ selected: i === campo.indice }} disabled={campo.deshabilitadas?.includes(i)}
            onPress={() => aplicar(String(i))} style={{ padding: 14, borderRadius: 12, backgroundColor: i === campo.indice ? t.quote : t.card }}>
            <Text style={[F.apoyo, { color: campo.deshabilitadas?.includes(i) ? t.t3 : t.t1 }]}>{i === campo.indice ? "✓ " : ""}{opcion}</Text>
          </Pressable>)}
        </ScrollView> : alternar ?
          <Boton tipo="pri" onPress={() => aplicar("")}>{campo.marcado && campo.tipo === "checkbox" ? "Desmarcar" : "Seleccionar"}</Boton> :
          <>
            <TextInput autoFocus accessibilityLabel={campo.etiqueta} keyboardType={teclado} autoCapitalize="none" autoCorrect={false}
              multiline={campo.tipo === "textarea"} maxLength={campo.maximo} value={valor} onChangeText={cambiar}
              placeholder={campo.tipo === "date" ? "AAAA-MM-DD" : campo.tipo === "time" ? "HH:MM" : "Nuevo valor"}
              placeholderTextColor={t.t3} style={{ color: t.t1, backgroundColor: t.quote, borderRadius: 12, padding: 14, fontSize: 17, maxHeight: 140 }} />
            <Text style={[F.nota, { color: t.t2 }]}>El sitio recibirá el valor al aplicarlo. No escribas contraseñas, códigos ni tarjetas.</Text>
            <Boton tipo="pri" onPress={() => aplicar(valor)}>{valor ? "Aplicar" : "Vaciar campo"}</Boton>
          </>}
        <Boton compacto onPress={cancelar}>Cancelar</Boton>
      </View>
    </KeyboardAvoidingView>
  </Modal>;
}
