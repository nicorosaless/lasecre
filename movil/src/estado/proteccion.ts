import * as LocalAuthentication from "expo-local-authentication";
import * as SecureStore from "expo-secure-store";
import { Alert } from "react-native";

const clave = "naru.protegerAprobaciones";
export async function protegida() {
  return (await SecureStore.getItemAsync(clave)) !== "no";
}

async function identificar(motivo: string) {
  const r = await LocalAuthentication.authenticateAsync({
    promptMessage: motivo, cancelLabel: "Cancelar", fallbackLabel: "Usar código del iPhone",
  });
  return r.success;
}

export async function cambiarProteccion(valor: boolean) {
  if (!valor && !(await identificar("Desactivar Face ID en las aprobaciones de la secre"))) return false;
  await SecureStore.setItemAsync(clave, valor ? "sí" : "no", {
    keychainAccessible: SecureStore.WHEN_UNLOCKED_THIS_DEVICE_ONLY,
  });
  return true;
}

export async function confirmarAccion(texto: string, titulo = "Confirmar acción irreversible") {
  const acepta = await new Promise<boolean>(resolve => Alert.alert(
    titulo, texto,
    [{ text: "Cancelar", style: "cancel", onPress: () => resolve(false) },
     { text: "Confirmar", style: "destructive", onPress: () => resolve(true) }],
    { cancelable: true, onDismiss: () => resolve(false) },
  ));
  if (!acepta) return false;
  return !(await protegida()) || identificar("Confirmar esta acción de la secre");
}
