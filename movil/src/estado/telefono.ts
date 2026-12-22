import { StackActions } from "@react-navigation/native";
import { getRecordingPermissionsAsync } from "expo-audio";
import { useEffect, useRef } from "react";
import { Alert, AppState, Linking } from "react-native";
import { telefono } from "../api/telefono";
import { useNav } from "../navegacion";
import { useAccionesPestana } from "./pestana";
import { vozDisponible } from "./capacidades";
import { useClienteReal, useInstancia } from "./real";

export { telefono };

/**
 * El teléfono de la cabecera, el control «Llamar» y `secre://llamar`: la llamada real (M-15).
 * Si iOS aún no ha preguntado por el micro, antes la pantalla de las tres promesas; si ya dijo que
 * no, la llamada misma explica cómo darlo en Ajustes.
 */
export async function abrirLlamada(nav: ReturnType<typeof useNav>) {
  const permiso = await getRecordingPermissionsAsync().catch(() => null);
  nav.navigate(permiso && permiso.status !== "undetermined" ? "Llamada" : "Previa");
}

export function useTelefono() {
  const cliente = useClienteReal();
  const { setPestana, setCajon, setAvisoPush } = useAccionesPestana();
  const nav = useNav();
  const { instancia } = useInstancia();
  // El control «Llamar» y `secre://llamar` existen aunque el ordenador no tenga voz: entonces se dice.
  const hayVoz = useRef(false);
  hayVoz.current = vozDisponible({ demo: false, telefono: !!telefono, instancia });
  useEffect(() => {
    if (!cliente || !telefono) return;
    const movil = telefono;
    const abrir = (destino: "chat" | "bandeja") => {
      if (nav.canGoBack()) nav.dispatch(StackActions.popToTop());
      setCajon(false);
      setPestana(destino);
    };
    const enlace = ({ url }: { url: string }) => {
      if (url === "secre://nuevo") abrir("chat");
      if (url === "secre://llamar") {
        if (hayVoz.current) void abrirLlamada(nav);
        else Alert.alert("Tu ordenador no tiene la voz", "La llamada necesita el módulo de voz activo en tu ordenador.");
      }
    };
    const push = movil.addListener("abrir", ({ id }) => {
      if (id === "actividad") return nav.navigate("Actividad");
      if (id === "chat" || id.startsWith("chat:")) return abrir("chat");
      setAvisoPush(id || null);
      abrir("bandeja");
    });
    let activo = true;
    const reintentar = async () => {
      if (!activo || AppState.currentState !== "active") return;
      if (await movil.reintentar() > 0 && activo) {
        Alert.alert("Envío pendiente rechazado o caducado", "Revisa la bandeja y el chat antes de volver a enviarlo.");
      }
    };
    const configurar = async () => {
      await movil.sesion(cliente.url, cliente.token);
      if (!activo) return;
      void reintentar().catch(() => {});
      const estado = await movil.activar(false);
      // `activar` espera al aviso de permisos: entretanto la sesión puede haber cambiado
      if (activo && estado.includes("Ajustes de iOS")) await cliente.desactivarAvisos();
    };
    void configurar().then(async () => {
      const url = await Linking.getInitialURL();
      if (activo && url) enlace({ url });
    }).catch(() => {});
    const vuelta = AppState.addEventListener("change", (v) => {
      if (v === "active") void configurar().catch(() => {});
    });
    const intervalo = setInterval(() => void reintentar().catch(() => {}), 30000);
    const urls = Linking.addEventListener("url", enlace);
    return () => { activo = false; clearInterval(intervalo); push.remove(); vuelta.remove(); urls.remove(); };
  }, [cliente, nav, setAvisoPush, setCajon, setPestana]);
}
