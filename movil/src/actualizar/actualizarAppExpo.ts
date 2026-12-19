/**
 * `actualizarApp.ts` con lo de verdad: `expo-updates`, `AppState` y una alerta de iOS.
 *
 * OTA por EAS Update (decisión del martes 15 de diciembre de 2026; plan-instalar.md §1): la
 * build de TestFlight lleva `updates.url` del proyecto de Expo y la política de huella nativa
 * (`runtimeVersion: fingerprint`), así que un JS solo llega a los binarios con la misma parte
 * nativa. El canal (`nightly` o `estable`) va fijo en la build (app.config.ts): no se cambia en
 * tiempo de ejecución, ni la URL ni las cabeceras, y las protecciones antibloqueo de Expo siguen.
 */
import * as Updates from "expo-updates";
import { Alert, AppState } from "react-native";

import {
  comprobar,
  crearAplazada,
  disponible,
  PREGUNTAR_TRAS_MS,
  volverAMirar,
  type EntornoActualizacion,
  type EstadoActualizacionApp,
} from "./actualizarApp";

declare const __DEV__: boolean | undefined;
const desarrollo = typeof __DEV__ !== "undefined" && __DEV__ === true;
const aplazada = crearAplazada();

/** El chat se guarda en el disco medio segundo después del último cambio (estado/real.tsx). */
const ESPERA_GUARDADO_MS = 700;
const guardados = new Set<() => Promise<void>>();

/** Lo que haya que dejar en el disco antes de reiniciar: quien lo tenga, se apunta aquí. */
export function alGuardarAntesDeReiniciar(f: () => Promise<void>): () => void {
  guardados.add(f);
  return () => guardados.delete(f);
}

const entorno: EntornoActualizacion = {
  confirmarAhora: () =>
    new Promise<boolean>((resolver) => {
      Alert.alert(
        "Versión nueva de la app",
        "Ya está descargada y se instala sola la próxima vez que salgas de la app. ¿La instalo ahora?",
        [
          { text: "Luego", style: "cancel", onPress: () => resolver(false) },
          { text: "Instalar ahora", onPress: () => resolver(true) },
        ],
        { cancelable: true, onDismiss: () => resolver(false) },
      );
    }),
  guardarPendiente: async () => {
    await new Promise((r) => setTimeout(r, ESPERA_GUARDADO_MS));
    const r = await Promise.allSettled([...guardados].map((f) => f()));
    const fallo = r.find((x): x is PromiseRejectedResult => x.status === "rejected");
    if (fallo) throw fallo.reason;
  },
  sePuedeReiniciar: async () => AppState.currentState === "background",
  alSiguienteFondo: (aplicar, incluirActual) => {
    const sub = AppState.addEventListener("change", (e) => {
      if (e !== "background") return;
      sub.remove();
      aplicar();
    });
    if (incluirActual && AppState.currentState === "background") {
      sub.remove();
      aplicar();
    }
  },
  alQuedarseDelante: (aplicar) => {
    let t: ReturnType<typeof setTimeout> | undefined;
    const armar = () => {
      t ??= setTimeout(() => {
        sub.remove();
        aplicar();
      }, PREGUNTAR_TRAS_MS);
    };
    const desarmar = () => {
      if (t !== undefined) clearTimeout(t);
      t = undefined;
    };
    const sub = AppState.addEventListener("change", (e) => {
      if (e === "active") armar();
      else if (e === "background") desarmar();
    });
    if (AppState.currentState === "active") armar();
  },
};

export function otaDisponible(): boolean {
  return disponible(Updates, desarrollo);
}

export function comprobarApp(o: { ya?: boolean; alCambiar?: (e: EstadoActualizacionApp) => void; alFallar?: (m: string) => void } = {}) {
  return comprobar({ cliente: Updates, entorno, aplazada, desarrollo, modo: o.ya ? "ya" : "en_fondo", alCambiar: o.alCambiar, alFallar: o.alFallar });
}

let vigilando = false;
/** Al abrir, y al volver a primer plano tras 15 min o más. Idempotente. */
export function vigilarActualizacionesApp(): void {
  if (vigilando || !otaDisponible()) return;
  vigilando = true;
  void comprobarApp();
  let fondoDesde: number | null = null;
  AppState.addEventListener("change", (e) => {
    if (e === "background") {
      fondoDesde = Date.now();
      return;
    }
    if (e !== "active") return;
    const mirar = volverAMirar(fondoDesde, Date.now(), aplazada.pendiente);
    fondoDesde = null;
    if (mirar) void comprobarApp();
  });
}

/** ¿Hay un JS nuevo para la huella nativa de este iPhone? (para decidir entre OTA y TestFlight) */
export async function hayOtaParaEstaApp(): Promise<boolean> {
  if (!otaDisponible()) return false;
  try {
    const r = await Updates.checkForUpdateAsync();
    return r.isAvailable;
  } catch {
    return false;
  }
}

/** Lo que enseña «Acerca de»: huella nativa, canal y el id del JS que corre. */
export function infoApp() {
  return {
    activado: Updates.isEnabled,
    huella: Updates.runtimeVersion,
    canal: Updates.channel,
    jsId: Updates.updateId,
    embebido: Updates.isEmbeddedLaunch,
  };
}
