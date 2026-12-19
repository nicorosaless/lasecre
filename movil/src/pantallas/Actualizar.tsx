/**
 * «Actualizar» (contratos-app §6): la versión de tu ordenador, buscar, instalar y el canal (estable
 * o nightly). El ordenador se actualiza solo cada noche; aquí se ve y se puede adelantar. La OTA
 * de la app y la compatibilidad (§6.6) son del frente 2 (`movil/src/actualizar/`): esta pantalla
 * solo pinta sus avisos con `TarjetaCompat`, que también puede usar su tarjeta de arriba.
 */
import { useEffect, useState } from "react";
import { ActivityIndicator, Linking, Text, View } from "react-native";
import Animated, { FadeIn, LinearTransition } from "react-native-reanimated";

import { comprobarApp, hayOtaParaEstaApp } from "../actualizar/actualizarAppExpo";
import { urlTestflight } from "../actualizar/compat";
import { avisoCompat, enMarcha, lineaVersion, tarjetaActualizacion, textoUltimo, type CasoCompat } from "../estado/actualizar";
import { useModo } from "../estado/modo";
import { ponerCompatDemo, useActualizacion, useDemoOrdenador } from "../estado/ordenadorVivo";
import { useInstancia } from "../estado/real";
import { useTema } from "../tema/apariencia";
import { MUELLE } from "../tema/tokens";
import { Boton, F, Interruptor, Lista, SeccionH, Segmentado, Sep, Tarjeta, Titulo, Vacio } from "../ui/base";
import { Icono } from "../ui/Icono";
import { PaginaEmpujada } from "./comun";

const RESORTE = LinearTransition.springify().damping(MUELLE.suave.damping).stiffness(MUELLE.suave.stiffness);

/** Los avisos de §6.6: «Tu ordenador tiene que actualizarse», «Hay que actualizar la app» y TestFlight. */
export function TarjetaCompat({ caso, alPulsar }: { caso: CasoCompat; alPulsar?: () => void }) {
  const t = useTema();
  const a = avisoCompat(caso);
  return (
    <Animated.View entering={FadeIn.duration(260)} layout={RESORTE}>
      <Tarjeta style={{ padding: 16, gap: 8, borderWidth: 1.5, borderColor: t.warn }}>
        <View style={{ flexDirection: "row", gap: 10, alignItems: "center" }}>
          <Icono n={caso === "actualizar_ordenador" ? "srv" : "movil"} size={20} color={t.t1} />
          <Text accessibilityRole="header" style={[F.cuerpoM, { color: t.t1, flex: 1 }]}>
            {a.titulo}
          </Text>
        </View>
        <Text style={[F.p14, { color: t.t2 }]}>{a.texto}</Text>
        {alPulsar ? (
          <Boton pequeno tipo="pri" onPress={alPulsar} style={{ alignSelf: "flex-start", marginTop: 4 }}>
            {a.boton}
          </Boton>
        ) : null}
      </Tarjeta>
    </Animated.View>
  );
}

function Fila({ titulo, valor }: { titulo: string; valor: string }) {
  const t = useTema();
  return (
    <View accessible style={{ flexDirection: "row", gap: 12, paddingVertical: 12, paddingHorizontal: 16, alignItems: "flex-start" }}>
      <Text style={[F.fila, { color: t.t1, width: 96 }]}>{titulo}</Text>
      <Text style={[F.p14, { color: t.t2, flex: 1, textAlign: "right" }]}>{valor}</Text>
    </View>
  );
}

export function ActualizarPantalla() {
  const t = useTema();
  const { demo } = useModo();
  const u = useActualizacion(demo);
  const d = useDemoOrdenador();
  const { instancia } = useInstancia();
  const ahora = new Date();
  const a = u.estado;
  // «Hay que actualizar la app» en real: por OTA si hay un JS para esta huella; si no, TestFlight.
  const [ota, setOta] = useState<boolean | null>(null);
  const [errorApp, setErrorApp] = useState<string | null>(null);
  const pideApp = !demo && a?.queHacer === "actualizar_app";
  useEffect(() => {
    if (pideApp) void hayOtaParaEstaApp().then(setOta).catch(() => setOta(false));
  }, [pideApp]);

  if (!u.existe)
    return (
      <PaginaEmpujada>
        <Titulo>Actualizar</Titulo>
        <Vacio ilus="portatil" titulo="Tu ordenador aún no sabe actualizarse desde aquí" texto="Es de una versión anterior. Actualízalo una vez desde el propio ordenador y esta pantalla se activa." />
      </PaginaEmpujada>
    );
  if (!a)
    return (
      <PaginaEmpujada>
        <Titulo>Actualizar</Titulo>
        {u.cargando ? <ActivityIndicator color={t.t2} style={{ marginTop: 24 }} /> : <Vacio ilus="portatil" titulo="No he podido ver la versión" texto={u.error ?? "Vuelve a intentarlo en un momento."} />}
      </PaginaEmpujada>
    );

  const tarjeta = tarjetaActualizacion(a, ahora);
  const corriendo = enMarcha(a);
  const compat: CasoCompat | null = demo ? d.compat : a.queHacer === "actualizar_app" && ota === false ? "testflight" : a.queHacer;
  const testflight = urlTestflight(instancia?.api);
  const ultimo = textoUltimo(a, ahora);
  const accionCompat = (c: CasoCompat) => {
    if (c === "testflight") {
      if (demo) return () => void Linking.openURL("itms-beta://").catch(() => {});
      // sin enlace público de TestFlight en el ordenador, no hay botón que no lleve a nada
      return testflight ? () => void Linking.openURL(testflight).catch(() => setErrorApp("No he podido abrir TestFlight.")) : undefined;
    }
    if (c === "actualizar_ordenador")
      return () => {
        u.instalar();
        if (demo) ponerCompatDemo(null);
      };
    // actualizar_app: en la demo se da por hecha; en real, baja el JS nuevo y reinicia (frente 2)
    if (demo) return () => ponerCompatDemo(null);
    if (ota !== true) return undefined;
    return () => {
      setErrorApp(null);
      void comprobarApp({ ya: true, alFallar: setErrorApp });
    };
  };

  return (
    <PaginaEmpujada>
      <Titulo>Actualizar</Titulo>
      <View style={{ gap: 10 }}>
        {compat ? <TarjetaCompat caso={compat} alPulsar={accionCompat(compat)} /> : null}
        {compat && errorApp ? <Text style={[F.p14, { color: t.hot }]}>{errorApp}</Text> : null}
        <Animated.View layout={RESORTE}>
          <Tarjeta style={{ padding: 16, gap: 6 }}>
            <View style={{ flexDirection: "row", gap: 10, alignItems: "center" }}>
              {corriendo ? <ActivityIndicator color={t.t1} /> : <Icono n={tarjeta.tono === "bien" ? "ok" : tarjeta.tono === "mal" ? "alert" : "download"} size={20} color={tarjeta.tono === "mal" ? t.hot : t.t1} />}
              <Text accessibilityRole="header" accessibilityLiveRegion="polite" style={[F.cuerpoM, { color: t.t1, flex: 1 }]}>
                {tarjeta.titulo}
              </Text>
            </View>
            {tarjeta.texto ? <Text style={[F.p14, { color: t.t2 }]}>{tarjeta.texto}</Text> : null}
            {u.error ? <Text style={[F.p14, { color: t.hot }]}>{u.error}</Text> : null}
            {tarjeta.boton ? (
              <View style={{ flexDirection: "row", gap: 10, alignItems: "center", marginTop: 6 }}>
                <Boton pequeno tipo={tarjeta.boton === "instalar" ? "pri" : "sec"} disabled={u.trabajando} onPress={tarjeta.boton === "instalar" ? u.instalar : u.buscar}>
                  {tarjeta.boton === "instalar" ? "Actualizar ahora" : u.trabajando ? "Buscando…" : "Buscar ahora"}
                </Boton>
                {u.trabajando ? <ActivityIndicator color={t.t2} /> : null}
              </View>
            ) : null}
          </Tarjeta>
        </Animated.View>
      </View>

      <SeccionH>Tu ordenador</SeccionH>
      <Lista>
        <Fila titulo="Versión" valor={lineaVersion(a)} />
        {ultimo ? (
          <>
            <Sep izq={16} />
            <Fila titulo="La última" valor={ultimo} />
          </>
        ) : null}
        {a.anterior ? (
          <>
            <Sep izq={16} />
            <Fila titulo="La de antes" valor={`${a.anterior}. Si una nueva no va bien, vuelvo sola a ella.`} />
          </>
        ) : null}
      </Lista>

      <SeccionH>Canal</SeccionH>
      <Segmentado opciones={["Estable", "Nightly"]} sel={a.canal === "nightly" ? 1 : 0} onChange={(i) => u.cambiar({ canal: i === 1 ? "nightly" : "estable" })} />
      <Text style={[F.nota, { color: t.t2, marginHorizontal: 4, marginTop: 6 }]}>
        {a.canal === "nightly"
          ? "Lo más nuevo, cada noche. Puede fallar más; si una versión no arranca, vuelvo sola a la de antes."
          : "Versiones probadas. Si vienes de nightly, no bajo de versión: espero a que estable tenga una más nueva."}
      </Text>

      <SeccionH>Cuándo</SeccionH>
      <Lista>
        <View style={{ flexDirection: "row", alignItems: "center", gap: 12, paddingVertical: 10, paddingHorizontal: 16, minHeight: 52 }}>
          <Text style={[F.fila, { flex: 1, color: t.t1 }]}>Actualizarme sola cada noche</Text>
          <Interruptor label="Actualizarme sola cada noche" on={a.automatico} onChange={(v) => u.cambiar({ automatico: v })} />
        </View>
      </Lista>
      <Text style={[F.nota, { color: t.t2, marginHorizontal: 4, marginTop: 6 }]}>
        De madrugada, y solo si no estás hablando conmigo. «Actualizar ahora» no espera.
      </Text>
    </PaginaEmpujada>
  );
}
