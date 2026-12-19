import AsyncStorage from "@react-native-async-storage/async-storage";
import { DarkTheme, DefaultTheme, NavigationContainer, type Theme } from "@react-navigation/native";
import { createNativeStackNavigator } from "@react-navigation/native-stack";
import { StatusBar } from "expo-status-bar";
import * as SystemUI from "expo-system-ui";
import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";
import { ActivityIndicator, Linking, View } from "react-native";
import { GestureHandlerRootView } from "react-native-gesture-handler";
import { SafeAreaProvider } from "react-native-safe-area-context";

import { Actualizaciones } from "./actualizar/Actualizaciones";
import { analizarEnlace } from "./api/sesion";
import { Principal } from "./cromo/Principal";
import { CLAVE_BIENVENIDA, quePintar } from "./estado/bienvenida";
import { ChatProvider, ChatRealProvider } from "./estado/chat";
import { FallosProvider, HojasBurbujaProvider } from "./pantallas/chat/Fallo";
import { DemoProvider, useDemo } from "./estado/demo";
import { ModoProvider, useModo } from "./estado/modo";
import { PestanaProvider } from "./estado/pestana";
import { NavegadorProvider, NavegadorRealProvider, useAccionesNavegador } from "./estado/navegador";
import { ConexionProvider, useInstancia, useSesion } from "./estado/real";
import type { Rutas } from "./navegacion";
import { AparienciaPantalla, DemoPantalla } from "./pantallas/Apariencia";
import { Bienvenida, BienvenidaPantalla } from "./pantallas/Bienvenida";
import { ConfiguracionPantalla, DispositivosPantalla } from "./pantallas/Configuracion";
import { EmparejarPantalla } from "./pantallas/Emparejar";
import { ConexionesPantalla, FichaPantalla, OrdenadorPantalla, SecretoHoja } from "./pantallas/Conexiones";
import { ActividadHoja, EditorHoja } from "./pantallas/Hojas";
import { LiveActivityPantalla } from "./pantallas/LiveActivity";
import { LlamadaPantalla, PreviaPantalla } from "./pantallas/Llamada";
import { NavegadorPantalla } from "./pantallas/Navegador";
import { OnboardingPantalla } from "./pantallas/Onboarding";
import { ActualizarPantalla } from "./pantallas/Actualizar";
import { InformesPantalla } from "./pantallas/Informes";
import { AparienciaProvider, useApariencia } from "./tema/apariencia";
import { MenuProvider } from "./ui/menu";

const Pila = createNativeStackNavigator<Rutas>();

function Navegacion() {
  const { tema: t, listo } = useApariencia();
  useEffect(() => {
    SystemUI.setBackgroundColorAsync(t.bg).catch(() => {});
  }, [t.bg]);
  const tema = useMemo<Theme>(() => {
    const base = t.modo === "oscuro" ? DarkTheme : DefaultTheme;
    return { ...base, colors: { ...base.colors, background: t.bg, card: t.bg, text: t.t1, primary: t.acc, border: t.sep } };
  }, [t]);
  if (!listo) return null;
  return (
    <NavigationContainer theme={tema}>
      <StatusBar style={t.modo === "oscuro" ? "light" : "dark"} />
      <Pila.Navigator screenOptions={{ headerShown: false, contentStyle: { backgroundColor: t.bg } }}>
        <Pila.Screen name="Principal" component={Principal} />
        <Pila.Screen name="Conexiones" component={ConexionesPantalla} />
        <Pila.Screen name="Ficha">{({ route }) => <FichaPantalla params={route.params} />}</Pila.Screen>
        <Pila.Screen name="Ordenador" component={OrdenadorPantalla} />
        <Pila.Screen name="Secreto" options={{ presentation: "formSheet", sheetAllowedDetents: [0.62, 1], contentStyle: { backgroundColor: t.sheet } }}>
          {({ route }) => <SecretoHoja params={route.params} />}
        </Pila.Screen>
        <Pila.Screen name="Configuracion" component={ConfiguracionPantalla} />
        <Pila.Screen name="Dispositivos" component={DispositivosPantalla} />
        <Pila.Screen name="Apariencia" component={AparienciaPantalla} />
        <Pila.Screen name="Bienvenida" component={BienvenidaPantalla} options={{ presentation: "fullScreenModal" }} />
        <Pila.Screen name="Demo" component={DemoPantalla} />
        <Pila.Screen name="Onboarding" component={OnboardingPantalla} options={{ presentation: "fullScreenModal", gestureEnabled: false }} />
        <Pila.Screen name="Actualizar" component={ActualizarPantalla} />
        <Pila.Screen name="Informes" component={InformesPantalla} />
        <Pila.Screen name="Previa" component={PreviaPantalla} />
        <Pila.Screen name="LiveActivity" component={LiveActivityPantalla} options={{ animation: "fade" }} />
        <Pila.Screen name="Llamada" component={LlamadaPantalla} options={{ presentation: "fullScreenModal", animation: "fade" }} />
        <Pila.Screen name="Navegador" options={{ presentation: "fullScreenModal", contentStyle: { backgroundColor: t.bg } }}>
          {({ route }) => <NavegadorPantalla params={route.params} />}
        </Pila.Screen>
        <Pila.Screen
          name="Actividad"
          component={ActividadHoja}
          options={{ presentation: "modal", contentStyle: { backgroundColor: t.sheet } }}
        />
        <Pila.Screen
          name="Editor"
          options={{ presentation: "modal", gestureEnabled: false, contentStyle: { backgroundColor: t.sheet } }}
        >
          {({ route }) => <EditorHoja params={route.params} />}
        </Pila.Screen>
      </Pila.Navigator>
    </NavigationContainer>
  );
}

/** Fuera del navegador de pantallas (espera y Emparejar): el fondo y la barra de estado del tema. */
function Marco({ children }: { children?: ReactNode }) {
  const { tema: t, listo } = useApariencia();
  useEffect(() => {
    SystemUI.setBackgroundColorAsync(t.bg).catch(() => {});
  }, [t.bg]);
  if (!listo) return null;
  return (
    <View style={{ flex: 1, backgroundColor: t.bg }}>
      <StatusBar style={t.modo === "oscuro" ? "light" : "dark"} />
      {children}
    </View>
  );
}

function Esperando() {
  const { tema: t } = useApariencia();
  return (
    <Marco>
      <View style={{ flex: 1, alignItems: "center", justifyContent: "center" }}>
        <ActivityIndicator color={t.t2} />
      </View>
    </Marco>
  );
}

/** v1: sin navegador en vivo, lo del navegador queda en «Pronto». Al volver a la demo, como estaba. */
function NavegadorSegunInstancia() {
  const { navegadorEnVivo } = useInstancia();
  const { setNavegadorEnVivo } = useAccionesNavegador();
  useEffect(() => {
    setNavegadorEnVivo(navegadorEnVivo);
  }, [navegadorEnVivo, setNavegadorEnVivo]);
  useEffect(() => () => setNavegadorEnVivo(true), [setNavegadorEnVivo]);
  return null;
}

/** La marca `naru.bienvenida.v1`: `null` mientras se lee. Si el almacenamiento falla, la app sigue. */
function useMarcaBienvenida() {
  const [vista, setVista] = useState<boolean | null>(null);
  useEffect(() => {
    AsyncStorage.getItem(CLAVE_BIENVENIDA)
      .then((v) => setVista(v === "1"))
      .catch(() => setVista(false));
  }, []);
  const marcar = useCallback(() => {
    setVista(true);
    AsyncStorage.setItem(CLAVE_BIENVENIDA, "1").catch(() => {});
  }, []);
  return { vista, marcar };
}

type Oferta = { url: string; codigo: string };

/**
 * El enlace `secre://emparejar…` (QR o toque), al arrancar o con la app abierta. Vive aquí y no
 * en Emparejar para decidir si va antes la bienvenida. `hubo`: llegó uno en esta ejecución.
 * Con sesión no se usa (como antes): se descarta para que no reaparezca al desemparejar.
 */
function useEnlaceEmparejar(fase: "cargando" | "sin" | "lista") {
  const [oferta, setOferta] = useState<Oferta | null>(null);
  const [hubo, setHubo] = useState(false);
  useEffect(() => {
    const abrir = (url: string | null | undefined) => {
      const o = url ? analizarEnlace(url) : null;
      if (!o) return;
      setOferta({ url: o.url, codigo: o.codigo });
      setHubo(true);
    };
    Linking.getInitialURL().then(abrir).catch(() => {});
    const sub = Linking.addEventListener("url", (e) => abrir(e.url));
    return () => sub.remove();
  }, []);
  useEffect(() => {
    if (fase === "lista" && oferta) setOferta(null);
  }, [fase, oferta]);
  const usar = useCallback(() => setOferta(null), []);
  return { oferta, hubo, usar };
}

/**
 * Qué se pinta: la demo si está encendida («Datos de demostración»); si no, `quePintar`:
 * esperando el Keychain, la bienvenida la primera vez, Emparejar (también tras revocar, con su
 * aviso), los pasos 1–4 tras emparejar por enlace sin haberla visto, o la app contra el backend.
 */
function Puerta() {
  const { demo, listo } = useModo();
  const { fase } = useSesion();
  const { vista, marcar } = useMarcaBienvenida();
  const enlace = useEnlaceEmparejar(fase);
  const [explicarQr, setExplicarQr] = useState(false);
  if (!listo) return <Esperando />;
  if (demo) return <Navegacion />;
  const pintar = quePintar({ vista, sesion: fase, enlace: enlace.hubo });
  if (pintar === "esperando") return <Esperando />;
  if (pintar === "bienvenida" || pintar === "bienvenida-corta")
    return (
      <Marco>
        <Bienvenida
          conConectar={pintar === "bienvenida"}
          alAcabar={marcar}
          alEscanear={() => {
            setExplicarQr(true);
            marcar();
          }}
          alCodigo={marcar}
        />
      </Marco>
    );
  if (pintar === "emparejar")
    return (
      <Marco>
        <EmparejarPantalla oferta={enlace.oferta} alUsarOferta={enlace.usar} explicarQr={explicarQr} />
      </Marco>
    );
  return (
    <ChatRealProvider>
      <FallosProvider>
        <NavegadorSegunInstancia />
        <NavegadorRealProvider>
          <Navegacion />
        </NavegadorRealProvider>
      </FallosProvider>
      {/* OTA de la app y si encaja con el ordenador (contratos-app §6): encima de todo */}
      <Actualizaciones />
    </ChatRealProvider>
  );
}

function ConexionSegunModo({ children }: { children: ReactNode }) {
  const { demo, listo } = useModo();
  return <ConexionProvider apagado={demo || !listo}>{children}</ConexionProvider>;
}

/**
 * Reiniciar la demo vuelve a montar el chat y el navegador con su estado inicial. Debajo cuelga
 * toda la app: en modo real la clave no cambia, así que «Volver al principio» no remonta las
 * pantallas (ni repite sus peticiones).
 */
function ChatConVersion({ children }: { children: ReactNode }) {
  const { version } = useDemo();
  const { demo } = useModo();
  return (
    <ChatProvider key={demo ? `demo-${version}` : "real"}>
      <NavegadorProvider>{children}</NavegadorProvider>
    </ChatProvider>
  );
}

export default function App() {
  return (
    <GestureHandlerRootView style={{ flex: 1 }}>
      <SafeAreaProvider>
        <AparienciaProvider>
          <ModoProvider>
            <ConexionSegunModo>
              <DemoProvider>
                <PestanaProvider>
                  <ChatConVersion>
                    <MenuProvider>
                      <HojasBurbujaProvider>
                        <Puerta />
                      </HojasBurbujaProvider>
                    </MenuProvider>
                  </ChatConVersion>
                </PestanaProvider>
              </DemoProvider>
            </ConexionSegunModo>
          </ModoProvider>
        </AparienciaProvider>
      </SafeAreaProvider>
    </GestureHandlerRootView>
  );
}
