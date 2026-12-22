import { DarkTheme, DefaultTheme, NavigationContainer, type Theme } from "@react-navigation/native";
import { createNativeStackNavigator } from "@react-navigation/native-stack";
import { StatusBar } from "expo-status-bar";
import * as SystemUI from "expo-system-ui";
import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";
import { ActivityIndicator, Linking, View } from "react-native";
import { GestureHandlerRootView } from "react-native-gesture-handler";
import { SafeAreaProvider } from "react-native-safe-area-context";

import { Actualizaciones } from "./actualizar/Actualizaciones";
import { analizarEnlace, type Oferta } from "./api/enlace";
import { Principal } from "./cromo/Principal";
import { ChatProvider, ChatRealProvider } from "./estado/chat";
import { FallosProvider, HojasBurbujaProvider } from "./pantallas/chat/Fallo";
import { DemoProvider, useDemo } from "./estado/demo";
import { ModoProvider, useModo } from "./estado/modo";
import { ensenarOnboarding, leerOnboarding } from "./estado/onboarding";
import { PestanaProvider } from "./estado/pestana";
import { NavegadorProvider, NavegadorRealProvider, useAccionesNavegador } from "./estado/navegador";
import { ConexionProvider, useClienteReal, useInstancia, useSesion, type FaseSesion } from "./estado/real";
import type { Rutas } from "./navegacion";
import { AparienciaPantalla, DemoPantalla } from "./pantallas/Apariencia";
import { BienvenidaPantalla } from "./pantallas/Bienvenida";
import { ConfiguracionPantalla, DispositivosPantalla } from "./pantallas/Configuracion";
import { Entrada, EntradaPantalla } from "./pantallas/Entrada";
import { ConexionesPantalla, FichaPantalla, OrdenadorPantalla, SecretoHoja } from "./pantallas/Conexiones";
import { ActividadHoja, EditorHoja } from "./pantallas/Hojas";
import { LiveActivityPantalla } from "./pantallas/LiveActivity";
import { LlamadaPantalla, PreviaPantalla } from "./pantallas/Llamada";
import { NavegadorPantalla } from "./pantallas/Navegador";
import { OnboardingPantalla } from "./pantallas/onboarding/Onboarding";
import { ActualizarPantalla } from "./pantallas/Actualizar";
import { InformesPantalla } from "./pantallas/Informes";
import { AparienciaProvider, useApariencia } from "./tema/apariencia";
import { MenuProvider } from "./ui/menu";

const Pila = createNativeStackNavigator<Rutas>();

/** Recién emparejado: el onboarding ya abierto encima del chat, sin que se vea el chat antes. */
const CON_ONBOARDING = { index: 1, routes: [{ name: "Principal" }, { name: "Onboarding" }] };

function Navegacion({ conOnboarding = false }: { conOnboarding?: boolean }) {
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
    <NavigationContainer theme={tema} initialState={conOnboarding ? CON_ONBOARDING : undefined}>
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
        <Pila.Screen name="Entrada">{({ route }) => <EntradaPantalla escena={route.params.escena} />}</Pila.Screen>
        <Pila.Screen name="Onboarding" options={{ presentation: "fullScreenModal", gestureEnabled: false }}>
          {({ route }) => <OnboardingPantalla escena={route.params?.escena} />}
        </Pila.Screen>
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

/** Fuera del navegador de pantallas (espera y Entrada): el fondo y la barra de estado del tema. */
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

/**
 * El enlace `secre://emparejar…` (QR o toque), al arrancar o con la app abierta. Con sesión no se
 * usa: se descarta para que no reaparezca al desemparejar.
 */
function useEnlaceEmparejar(fase: FaseSesion) {
  const [oferta, setOferta] = useState<Oferta | null>(null);
  useEffect(() => {
    const abrir = (url: string | null | undefined) => {
      const o = url ? analizarEnlace(url) : null;
      if (o) setOferta(o);
    };
    Linking.getInitialURL().then(abrir).catch(() => {});
    const sub = Linking.addEventListener("url", (e) => abrir(e.url));
    return () => sub.remove();
  }, []);
  useEffect(() => {
    if (fase === "lista" && oferta) setOferta(null);
  }, [fase, oferta]);
  const usar = useCallback(() => setOferta(null), []);
  return { oferta, usar };
}

/** Lo que se espera al servidor recién emparejado antes de enseñar el chat igualmente. */
const ESPERA_ONBOARDING_MS = 5000;

/**
 * Si al emparejar en esta ejecución toca el onboarding: `null` mientras se pregunta. Quien ya tenía
 * sesión entra directo y, si le falta acabarlo, se lo abre `Principal`.
 */
function useOnboardingTrasEmparejar(fase: FaseSesion): boolean | null {
  const cliente = useClienteReal();
  const [toca, setToca] = useState<boolean | null>(false);
  useEffect(() => {
    if (fase === "sin") setToca(null);
  }, [fase]);
  useEffect(() => {
    if (fase !== "lista" || toca !== null || !cliente) return;
    let vivo = true;
    const decidir = (v: boolean) => {
      if (vivo) setToca(v);
    };
    const tope = setTimeout(() => decidir(false), ESPERA_ONBOARDING_MS);
    cliente.onboarding().then((r) => decidir(ensenarOnboarding(leerOnboarding(r))), () => decidir(false));
    return () => {
      vivo = false;
      clearTimeout(tope);
    };
  }, [fase, toca, cliente]);
  return toca;
}

/**
 * Qué se pinta: la demo si está encendida («Datos de demostración»); si no, esperando el Keychain,
 * la entrada (bienvenida, escáner o código) sin sesión, o la app contra el servidor.
 */
function Puerta() {
  const { demo, listo } = useModo();
  const { fase } = useSesion();
  const enlace = useEnlaceEmparejar(fase);
  const onboarding = useOnboardingTrasEmparejar(fase);
  if (!listo) return <Esperando />;
  if (demo) return <Navegacion />;
  if (fase === "sin")
    return (
      <Marco>
        <Entrada oferta={enlace.oferta} alUsarOferta={enlace.usar} />
      </Marco>
    );
  if (fase === "cargando" || onboarding === null) return <Esperando />;
  return (
    <ChatRealProvider>
      <FallosProvider>
        <NavegadorSegunInstancia />
        <NavegadorRealProvider>
          <Navegacion conOnboarding={onboarding} />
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
